#!/usr/bin/env bash
set -o errexit

echo "==> Upgrading pip and installing Python dependencies..."
pip install --upgrade pip
pip install -r requirements.txt

echo "==> Collecting static files (WhiteNoise)..."
python manage.py collectstatic --no-input

echo "==> Applying database migrations..."
python manage.py migrate --no-input

if [ "${AUTO_SEED_ON_EMPTY_DB:-True}" = "True" ]; then
  echo "==> Checking whether initial CAQA seed data is needed..."
  python manage.py shell -c "
from django.core.management import call_command
from apps.accounts.models import User, SystemConfiguration

if User.objects.count() == 0:
    print('Empty database detected -> seeding official CAQA permissions, standards, colleges, and accounts...')
    for cmd in [
        'seed_permissions',
        'seed_official_caqa_standards',
        'seed_disciplinary_standards',
        'seed_nars_required_evidences',
        'seed_sanaa_university_colleges',
        'seed_demo_accounts',
        'seed_assistant_kb',
    ]:
        try:
            call_command(cmd)
            print(f'  [OK] {cmd}')
        except Exception as exc:
            print(f'  [WARN] {cmd}: {exc}')

    cfg, _ = SystemConfiguration.objects.get_or_create(pk=1)
    if not cfg.council_logo:
        cfg.council_logo = 'branding/council/caqa_official_shield_2009.png'
        cfg.save(update_fields=['council_logo'])
else:
    print(f'Database already populated ({User.objects.count()} users) -> skipping initial seed.')
"
fi

echo "==> CAQA Portal build completed successfully."
