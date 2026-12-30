"""
Phase 1 Tests — System Administrator Security & Operational Hardening:
  1. Immediate session revocation when an account is locked or deactivated (middleware + session purge).
  2. Real inactivity session timeout driven by SystemConfiguration.session_timeout_minutes.
  3. Automatic unlock after account_lockout_minutes for failed-attempt locks (while keeping manual locks permanent).
  4. Real Maintenance Mode gate (HTTP 503 for non-admins, 200 OK for ADMIN/IT_DIRECTOR & /accounts/login/).
  5. Real strong-password enforcement (letters + digits) across admin create/reset, profile password change, and register.
  6. One-time display of auto-generated random reset password (never stored in AuditLog).
  7. Strict IT_DIRECTOR vs ADMIN user-mutation boundary (403 on mutations for IT_DIRECTOR).
  8. Malformed inputs on sysadmin_settings / workflow_monitor / toggle_role_permission never crash (500) or corrupt DB.
  9. Backup download (ADMIN only) and safe delete protection (cannot delete only verified backup).
"""
import os
import time
from datetime import timedelta

from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import (
    AuditLog,
    DynamicPermission,
    RolePermissionAssignment,
    SystemBackupRecord,
    SystemConfiguration,
    User,
)
from apps.accounts.permissions import seed_default_permissions


class SysadminPhase1SecurityTests(TestCase):
    def setUp(self):
        seed_default_permissions()
        self.sysadmin = User.objects.create_user(
            username='p1_admin',
            email='p1_admin@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.ADMIN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
            is_superuser=True,
        )
        self.it_dir = User.objects.create_user(
            username='p1_itdir',
            email='p1_itdir@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.IT_DIRECTOR,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
        )
        self.member = User.objects.create_user(
            username='p1_member',
            email='p1_member@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

    def test_01_locking_user_terminates_active_session_immediately(self):
        # Member logs in and accesses profile
        c_mem = Client()
        c_mem.login(username='p1_member', password='Password123!')
        self.assertEqual(c_mem.get(reverse('accounts:profile')).status_code, 200)

        # Admin locks member -> active sessions terminated immediately
        c_adm = Client()
        c_adm.login(username='p1_admin', password='Password123!')
        c_adm.post(reverse('accounts:admin_toggle_user_lock', args=[self.member.pk]), {
            'lock_reason': 'قفل أمني فوري',
        })
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_locked)

        # Member's existing session is immediately rejected and redirected to login
        res = c_mem.get(reverse('accounts:profile'))
        self.assertEqual(res.status_code, 302)
        self.assertIn('/accounts/login/', res.url)

    def test_02_inactivity_session_timeout_enforced_by_middleware(self):
        cfg = SystemConfiguration.get_solo()
        cfg.session_timeout_minutes = 10
        cfg.save()

        c = Client()
        c.login(username='p1_member', password='Password123!')
        self.assertEqual(c.get(reverse('accounts:profile')).status_code, 200)

        # Simulate 20 minutes of inactivity in the session
        sess = c.session
        sess['_caqa_last_activity_ts'] = int(time.time()) - (20 * 60)
        sess.save()

        res = c.get(reverse('accounts:profile'))
        self.assertEqual(res.status_code, 302)
        self.assertIn('/accounts/login/', res.url)
        self.assertTrue(AuditLog.objects.filter(user=self.member, action='SESSION_EXPIRED_INACTIVITY').exists())

    def test_03_auto_unlock_after_lockout_minutes_while_manual_lock_persists(self):
        cfg = SystemConfiguration.get_solo()
        cfg.account_lockout_minutes = 15
        cfg.save()

        # Auto-locked 20 minutes ago -> automatically unlocks on next login
        self.member.is_locked = True
        self.member.locked_at = timezone.now() - timedelta(minutes=20)
        self.member.lock_reason = 'تجاوز الحد الأقصى لمحاولات الدخول الفاشلة (5)'
        self.member.failed_login_attempts = 5
        self.member.save()

        c = Client()
        res = c.post(reverse('accounts:login'), {'username': 'p1_member', 'password': 'Password123!'})
        self.assertEqual(res.status_code, 302)
        self.member.refresh_from_db()
        self.assertFalse(self.member.is_locked)
        self.assertTrue(AuditLog.objects.filter(user=self.member, action='USER_ACCOUNT_AUTO_UNLOCKED').exists())

        # Manual admin lock 60 minutes ago -> MUST STAY LOCKED!
        self.member.is_locked = True
        self.member.locked_at = timezone.now() - timedelta(minutes=60)
        self.member.lock_reason = 'إجراء أمني إداري'
        self.member.save()

        c2 = Client()
        res2 = c2.post(reverse('accounts:login'), {'username': 'p1_member', 'password': 'Password123!'})
        self.assertEqual(res2.status_code, 200)
        self.member.refresh_from_db()
        self.assertTrue(self.member.is_locked)

    def test_04_maintenance_mode_blocks_non_admins_with_503_and_allows_admin(self):
        cfg = SystemConfiguration.get_solo()
        cfg.maintenance_mode = True
        cfg.maintenance_message = 'صيانة طارئة للنظام'
        cfg.save()

        # Anonymous user on / -> 503
        anon = Client()
        r_anon = anon.get('/')
        self.assertEqual(r_anon.status_code, 503)
        self.assertContains(r_anon, 'صيانة طارئة للنظام', status_code=503)
        # Login page remains accessible (200)
        self.assertEqual(anon.get(reverse('accounts:login')).status_code, 200)

        # Regular logged-in user -> 503
        c_mem = Client()
        c_mem.login(username='p1_member', password='Password123!')
        self.assertEqual(c_mem.get(reverse('accounts:profile')).status_code, 503)

        # System Admin retains full access (200)
        c_adm = Client()
        c_adm.login(username='p1_admin', password='Password123!')
        self.assertEqual(c_adm.get(reverse('accounts:sysadmin_dashboard')).status_code, 200)

    def test_05_strong_password_policy_and_one_time_auto_reset_display(self):
        c_adm = Client()
        c_adm.login(username='p1_admin', password='Password123!')

        # Weak all-digits password rejected when creating user
        c_adm.post(reverse('accounts:admin_create_user'), {
            'username': 'weak_user',
            'email': 'weak@caqa.gov.ye',
            'full_name': 'مستخدم ضعيف',
            'password': '12345678',
            'role': User.Roles.EXTERNAL_REVIEWER,
        })
        self.assertFalse(User.objects.filter(username='weak_user').exists())

        # Auto-generated reset password displays once in flash message, never in AuditLog
        res = c_adm.post(
            reverse('accounts:admin_reset_user_password', args=[self.member.pk]),
            {'new_password': ''},
            follow=True,
        )
        self.assertEqual(res.status_code, 200)
        msgs = [str(m) for m in res.context['messages']]
        self.assertTrue(any('كلمة المرور المؤقتة (تُعرض لمرة واحدة فقط' in m for m in msgs))
        audit = AuditLog.objects.filter(action='USER_PASSWORD_RESET_INITIATED', target_id=str(self.member.pk)).first()
        self.assertIn('[REDACTED]', audit.details)

    def test_06_it_director_blocked_from_user_account_mutations(self):
        c_it = Client()
        c_it.login(username='p1_itdir', password='Password123!')
        self.assertEqual(c_it.post(reverse('accounts:admin_create_user'), {'username': 'x'}).status_code, 403)
        self.assertEqual(c_it.post(reverse('accounts:admin_edit_user', args=[self.member.pk]), {}).status_code, 403)
        self.assertEqual(c_it.post(reverse('accounts:admin_toggle_user_lock', args=[self.member.pk]), {}).status_code, 403)
        self.assertEqual(c_it.post(reverse('accounts:admin_toggle_user_active', args=[self.member.pk]), {}).status_code, 403)
        self.assertEqual(c_it.post(reverse('accounts:admin_reset_user_password', args=[self.member.pk]), {}).status_code, 403)

    def test_07_malformed_inputs_handled_safely_without_500_or_corrupt_roles(self):
        c_adm = Client()
        c_adm.login(username='p1_admin', password='Password123!')

        # Malformed numbers in settings do not crash with 500
        res_set = c_adm.post(reverse('accounts:sysadmin_settings'), {
            'action': 'save_settings',
            'max_upload_size_mb': 'not_a_number',
            'smtp_port': 'abc',
            'session_timeout_minutes': 'xyz',
            'pagination_size': 'bad',
        })
        self.assertEqual(res_set.status_code, 302)

        # Malformed query params on workflow monitor and audit logs do not crash with 500
        self.assertEqual(c_adm.get(reverse('accounts:sysadmin_workflow_monitor'), {'institution': 'bad'}).status_code, 200)
        self.assertEqual(c_adm.get(reverse('accounts:sysadmin_audit_logs'), {'date_from': 'not-a-date', 'date_to': '99-99'}).status_code, 200)

        # Invalid role in toggle_role_permission is rejected and creates no corrupt DB rows
        perm = DynamicPermission.objects.first()
        c_adm.post(reverse('accounts:toggle_role_permission'), {
            'permission_id': perm.pk,
            'role': 'FAKE_NONEXISTENT_ROLE',
            'action': 'grant',
            'reason': 'اختبار أمني',
        })
        self.assertFalse(RolePermissionAssignment.objects.filter(role='FAKE_NONEXISTENT_ROLE').exists())

    def test_08_backup_download_and_safe_delete_guard(self):
        c_adm = Client()
        c_adm.login(username='p1_admin', password='Password123!')

        # Create two backups
        c_adm.post(reverse('accounts:sysadmin_backups'), {'action': 'create_backup', 'notes': 'نسخة 1'})
        time.sleep(1.1)
        c_adm.post(reverse('accounts:sysadmin_backups'), {'action': 'create_backup', 'notes': 'نسخة 2'})
        backups = list(SystemBackupRecord.objects.order_by('id'))
        self.assertEqual(len(backups), 2)

        # Download succeeds for ADMIN, blocked (403) for IT_DIRECTOR
        dl_url = reverse('accounts:sysadmin_download_backup', args=[backups[0].pk])
        dl_res = c_adm.get(dl_url)
        self.assertEqual(dl_res.status_code, 200)
        dl_res.close()

        c_it = Client()
        c_it.login(username='p1_itdir', password='Password123!')
        self.assertEqual(c_it.get(dl_url).status_code, 403)

        # Deleting first backup succeeds (one verified backup still remains)
        c_adm.post(reverse('accounts:sysadmin_backups'), {'action': 'delete_backup', 'backup_id': backups[0].pk})
        self.assertFalse(SystemBackupRecord.objects.filter(pk=backups[0].pk).exists())

        # Deleting the ONLY remaining verified backup is strictly blocked!
        c_adm.post(reverse('accounts:sysadmin_backups'), {'action': 'delete_backup', 'backup_id': backups[1].pk})
        self.assertTrue(SystemBackupRecord.objects.filter(pk=backups[1].pk).exists())

        # Clean up test backup file on disk
        if os.path.isfile(backups[1].file_path):
            try:
                os.remove(backups[1].file_path)
            except OSError:
                pass
