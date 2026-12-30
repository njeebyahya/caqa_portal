from django.apps import AppConfig


def _configure_sqlite_pragmas(sender, connection, **kwargs):
    """Enable WAL journaling, foreign keys, and safe busy timeout for SQLite concurrency."""
    if connection.vendor != 'sqlite':
        return
    try:
        with connection.cursor() as cursor:
            cursor.execute('PRAGMA foreign_keys = ON;')
            cursor.execute('PRAGMA busy_timeout = 20000;')
            db_name = str(connection.settings_dict.get('NAME', ''))
            if db_name and db_name != ':memory:' and 'mode=memory' not in db_name:
                cursor.execute('PRAGMA journal_mode = WAL;')
                cursor.execute('PRAGMA synchronous = NORMAL;')
    except Exception:
        pass


class AccountsConfig(AppConfig):
    default_auto_field = 'django.db.models.BigAutoField'
    name = 'apps.accounts'
    verbose_name = 'إدارة الحسابات والمستخدمين'

    def ready(self):
        from django.db.backends.signals import connection_created
        connection_created.connect(_configure_sqlite_pragmas)
