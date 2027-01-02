"""
One-time safe SQLite -> PostgreSQL bootstrap sync command for CAQA Portal.
Copies all data tables from bundled caqa_db.sqlite3 into the active PostgreSQL
database (e.g., Neon PostgreSQL on Render Frankfurt) when the cloud database has
not yet been populated with the full portal dataset.

Safety guard:
  With --only-if-unseeded (default in build.sh), the command does NOTHING if
  'najeebADMIN' and at least one Institution already exist in PostgreSQL, so
  future Render deploys NEVER overwrite live production data.
"""
import os
import sqlite3

from django.conf import settings
from django.core.management.base import BaseCommand
from django.db import connection, transaction

from apps.accounts.models import User
from apps.institutions.models import Institution


SKIP_TABLES = {
    'django_migrations',
    'django_content_type',
    'auth_permission',
    'django_session',
    'django_admin_log',
    'sqlite_sequence',
}


class Command(BaseCommand):
    help = "Safely copy bundled caqa_db.sqlite3 dataset into PostgreSQL on initial cloud bootstrap."

    def add_arguments(self, parser):
        parser.add_argument(
            '--only-if-unseeded',
            action='store_true',
            help='Skip automatically if najeebADMIN and at least 1 Institution already exist.',
        )
        parser.add_argument(
            '--force',
            action='store_true',
            help='Force full sync even if records already exist in PostgreSQL.',
        )
        parser.add_argument(
            '--sqlite-path',
            default=os.path.join(str(settings.BASE_DIR), 'caqa_db.sqlite3'),
            help='Path to source SQLite database file.',
        )

    def handle(self, *args, **options):
        if connection.vendor != 'postgresql':
            self.stdout.write("Active database is not PostgreSQL -> skipping SQLite-to-PostgreSQL sync.")
            return

        sqlite_path = options['sqlite_path']
        if not os.path.exists(sqlite_path):
            self.stdout.write(f"Source SQLite file not found at {sqlite_path} -> skipping.")
            return

        if options['only_if_unseeded'] and not options['force']:
            has_root = User.objects.filter(username='najeebADMIN').exists()
            has_inst = Institution.objects.exists()
            if has_root and has_inst:
                self.stdout.write(
                    f"PostgreSQL already populated ({User.objects.count()} users, "
                    f"{Institution.objects.count()} institutions) -> preserving live data."
                )
                return

        self.stdout.write(f"Starting fast SQLite -> PostgreSQL migration from {sqlite_path} ...")
        sq = sqlite3.connect(f"file:{sqlite_path}?mode=ro", uri=True)
        sq_cur = sq.cursor()

        sq_tables = {
            r[0]
            for r in sq_cur.execute(
                "SELECT name FROM sqlite_master WHERE type='table' AND name NOT LIKE 'sqlite_%'"
            ).fetchall()
        }

        with transaction.atomic():
            with connection.cursor() as cur:
                cur.execute(
                    "SELECT table_name FROM information_schema.tables "
                    "WHERE table_schema = 'public' AND table_type = 'BASE TABLE'"
                )
                pg_tables = {r[0] for r in cur.fetchall()}

                cur.execute(
                    "SELECT table_name, column_name, data_type, character_maximum_length "
                    "FROM information_schema.columns WHERE table_schema = 'public'"
                )
                pg_col_types = {}
                pg_col_maxlens = {}
                for tname, cname, dtype, maxlen in cur.fetchall():
                    pg_col_types.setdefault(tname, {})[cname] = dtype
                    if maxlen is not None:
                        pg_col_maxlens.setdefault(tname, {})[cname] = maxlen

                target_tables = sorted((sq_tables & pg_tables) - SKIP_TABLES)
                self.stdout.write(f"Found {len(target_tables)} shared tables to migrate.")

                cur.execute("SET CONSTRAINTS ALL DEFERRED")

                if target_tables:
                    quoted_tables = ", ".join(connection.ops.quote_name(t) for t in target_tables)
                    cur.execute(f"TRUNCATE TABLE {quoted_tables} RESTART IDENTITY CASCADE")

                total_rows = 0
                clipped_count = 0
                for table in target_tables:
                    sq_cols = [
                        r[1] for r in sq_cur.execute(f'PRAGMA table_info("{table}")').fetchall()
                    ]
                    pg_cols_map = pg_col_types.get(table, {})
                    maxlens_map = pg_col_maxlens.get(table, {})
                    common_cols = [c for c in sq_cols if c in pg_cols_map]
                    if not common_cols:
                        continue

                    col_list_sq = ", ".join(f'"{c}"' for c in common_cols)
                    rows = sq_cur.execute(f'SELECT {col_list_sq} FROM "{table}"').fetchall()
                    if not rows:
                        continue

                    bool_indices = [
                        idx for idx, c in enumerate(common_cols) if pg_cols_map[c] == 'boolean'
                    ]
                    maxlen_indices = [
                        (idx, maxlens_map[c])
                        for idx, c in enumerate(common_cols)
                        if c in maxlens_map
                    ]

                    converted = []
                    for r in rows:
                        vals = list(r)
                        for bi in bool_indices:
                            if vals[bi] is not None:
                                vals[bi] = bool(vals[bi])
                        for mi, mlen in maxlen_indices:
                            v = vals[mi]
                            if isinstance(v, str) and len(v) > mlen:
                                vals[mi] = v[:mlen]
                                clipped_count += 1
                        converted.append(tuple(vals))

                    quoted_cols = ", ".join(connection.ops.quote_name(c) for c in common_cols)
                    quoted_table = connection.ops.quote_name(table)
                    # Build multi-row VALUES chunks (250 rows per query -> ~60 total queries, ~2s inside Frankfurt)
                    row_ph = "(" + ", ".join(["%s"] * len(common_cols)) + ")"
                    chunk_size = 250
                    for start in range(0, len(converted), chunk_size):
                        chunk = converted[start:start + chunk_size]
                        values_sql = ", ".join([row_ph] * len(chunk))
                        flat_params = [v for row in chunk for v in row]
                        try:
                            cur.execute(
                                f"INSERT INTO {quoted_table} ({quoted_cols}) VALUES {values_sql}",
                                flat_params,
                            )
                        except Exception as exc:
                            self.stderr.write(f"FAILED inserting into {table} (chunk {start}): {exc}")
                            raise
                    total_rows += len(converted)

                # Reset all PostgreSQL serial/identity sequences cleanly (no %I placeholders for psycopg3 safety)
                cur.execute(
                    """
                    SELECT table_name, column_name,
                           pg_get_serial_sequence(quote_ident(table_schema) || '.' || quote_ident(table_name), column_name) AS seq_name
                    FROM information_schema.columns
                    WHERE table_schema = 'public'
                    """
                )
                for tname, cname, seq_name in cur.fetchall():
                    if seq_name and tname in target_tables:
                        qt = connection.ops.quote_name(tname)
                        qc = connection.ops.quote_name(cname)
                        cur.execute(
                            f"SELECT setval(%s, COALESCE((SELECT MAX({qc}) FROM {qt}), 1), "
                            f"EXISTS (SELECT 1 FROM {qt}))",
                            [seq_name],
                        )

        sq.close()
        self.stdout.write(
            self.style.SUCCESS(
                f"PostgreSQL bootstrap sync complete: {total_rows} rows across {len(target_tables)} tables "
                f"(clipped {clipped_count} over-length SQLite strings). "
                f"Users={User.objects.count()}, Institutions={Institution.objects.count()}."
            )
        )
