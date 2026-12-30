"""
Phase 3 & 4 Comprehensive Tests — Active Sessions Console, Force Logout,
Emergency Terminate All, Demo Panel & Maintenance Toggles, Reference Data Editing,
Users Pagination, UTF-8 BOM CSV Exports (Users & Audit Logs), and Production Health Checks.
"""
from django.test import Client, TestCase, override_settings
from django.urls import reverse

from apps.accounts.models import AuditLog, SystemConfiguration, User
from apps.accounts.permissions import seed_default_permissions
from apps.accounts.views import is_demo_panel_unlocked, lock_demo_panel
from apps.institutions.models import AcademicProgram, College, Institution


class SysadminPhase3And4Tests(TestCase):
    def setUp(self):
        lock_demo_panel()
        seed_default_permissions()
        self.inst = Institution.objects.create(
            name='جامعة تعز الاختبارية',
            code='TZ-P3-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='تعز',
            official_email='info@taiz.edu.ye',
            official_phone='04-211111',
            president_name='أ.د. رئيس الجامعة',
        )
        self.college = College.objects.create(institution=self.inst, name='كلية العلوم')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='بكالوريوس علوم الحاسوب',
            code='CS-101',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )
        self.sysadmin = User.objects.create_user(
            username='p3_admin',
            email='p3_admin@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.ADMIN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
            is_superuser=True,
        )
        self.it_dir = User.objects.create_user(
            username='p3_itdir',
            email='p3_itdir@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.IT_DIRECTOR,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
        )
        self.user_a = User.objects.create_user(
            username='p3_user_a',
            email='p3_a@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.user_b = User.objects.create_user(
            username='p3_user_b',
            email='p3_b@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
        )

    def tearDown(self):
        lock_demo_panel()

    def test_01_active_sessions_force_terminate_and_emergency_controls(self):
        # Two users log in
        c_a = Client()
        c_a.login(username='p3_user_a', password='Password123!')
        self.assertEqual(c_a.get(reverse('accounts:profile')).status_code, 200)

        c_b = Client()
        c_b.login(username='p3_user_b', password='Password123!')
        self.assertEqual(c_b.get(reverse('accounts:profile')).status_code, 200)

        # Admin opens Active Sessions console
        c_adm = Client()
        c_adm.login(username='p3_admin', password='Password123!')
        sessions_url = reverse('accounts:sysadmin_sessions')
        res = c_adm.get(sessions_url)
        self.assertEqual(res.status_code, 200)
        self.assertGreaterEqual(res.context['active_sessions_count'], 3)

        # Force-terminate user_a's specific session
        sess_a_key = c_a.session.session_key
        c_adm.post(sessions_url, {'action': 'terminate_session', 'session_key': sess_a_key})
        self.assertTrue(AuditLog.objects.filter(action='SESSION_FORCE_TERMINATED').exists())
        # user_a is immediately logged out (redirect to login)
        self.assertEqual(c_a.get(reverse('accounts:profile')).status_code, 302)
        # user_b is still logged in
        self.assertEqual(c_b.get(reverse('accounts:profile')).status_code, 200)

        # Emergency terminate all other sessions -> kills user_b while keeping admin logged in!
        c_adm.post(sessions_url, {'action': 'terminate_all_others'})
        self.assertTrue(AuditLog.objects.filter(action='ALL_OTHER_SESSIONS_TERMINATED').exists())
        self.assertEqual(c_b.get(reverse('accounts:profile')).status_code, 302)
        self.assertEqual(c_adm.get(sessions_url).status_code, 200)

        # Toggle Demo Panel Lock & Maintenance Mode directly from console
        self.assertFalse(is_demo_panel_unlocked())
        c_adm.post(sessions_url, {'action': 'toggle_demo_panel'})
        self.assertTrue(is_demo_panel_unlocked())
        c_adm.post(sessions_url, {'action': 'toggle_demo_panel'})
        self.assertFalse(is_demo_panel_unlocked())

        c_adm.post(sessions_url, {'action': 'toggle_maintenance'})
        self.assertTrue(SystemConfiguration.get_solo().maintenance_mode)
        c_adm.post(sessions_url, {'action': 'toggle_maintenance'})
        self.assertFalse(SystemConfiguration.get_solo().maintenance_mode)

        # IT_DIRECTOR can view sessions (200) but CANNOT execute POST controls (403)
        c_it = Client()
        c_it.login(username='p3_itdir', password='Password123!')
        self.assertEqual(c_it.get(sessions_url).status_code, 200)
        self.assertEqual(c_it.post(sessions_url, {'action': 'terminate_all_others'}).status_code, 403)

    def test_02_reference_data_editing_for_institution_college_and_program(self):
        c_adm = Client()
        c_adm.login(username='p3_admin', password='Password123!')
        ref_url = reverse('accounts:sysadmin_reference_data')

        # Edit institution
        c_adm.post(ref_url, {
            'action': 'edit_institution',
            'institution_id': self.inst.pk,
            'name': 'جامعة تعز الحكومية المحدّثة',
            'governorate': 'تعز - الحوبان',
            'president_name': 'أ.د. محمد الشعيبي',
            'official_email': 'pres@taiz.edu.ye',
            'official_phone': '04-222333',
        })
        self.inst.refresh_from_db()
        self.assertEqual(self.inst.name, 'جامعة تعز الحكومية المحدّثة')
        self.assertTrue(AuditLog.objects.filter(action='REFERENCE_INSTITUTION_UPDATED').exists())

        # Edit college
        c_adm.post(ref_url, {
            'action': 'edit_college',
            'college_id': self.college.pk,
            'name': 'كلية العلوم وتقنية المعلومات',
            'dean_name': 'د. عميد العلوم',
        })
        self.college.refresh_from_db()
        self.assertEqual(self.college.name, 'كلية العلوم وتقنية المعلومات')

        # Edit program
        c_adm.post(ref_url, {
            'action': 'edit_program',
            'program_id': self.program.pk,
            'name': 'بكالوريوس علوم الحاسوب والذكاء الاصطناعي',
            'code': 'CS-AI-2026',
            'approved_seat_capacity': '120',
        })
        self.program.refresh_from_db()
        self.assertEqual(self.program.code, 'CS-AI-2026')
        self.assertEqual(self.program.approved_seat_capacity, 120)

    def test_03_users_pagination_and_utf8_bom_csv_exports(self):
        c_adm = Client()
        c_adm.login(username='p3_admin', password='Password123!')

        # Users dashboard provides page_obj
        dash_r = c_adm.get(reverse('accounts:admin_users_dashboard'))
        self.assertEqual(dash_r.status_code, 200)
        self.assertIn('page_obj', dash_r.context)

        # Users CSV export (UTF-8 BOM, contains usernames, NEVER password hashes)
        csv_u = c_adm.get(reverse('accounts:sysadmin_export_users_csv'))
        self.assertEqual(csv_u.status_code, 200)
        self.assertTrue(csv_u.content.startswith(b'\xef\xbb\xbf'))
        decoded_u = csv_u.content.decode('utf-8-sig')
        self.assertIn('p3_user_a', decoded_u)
        self.assertNotIn('pbkdf2_sha256$', decoded_u)
        self.assertTrue(AuditLog.objects.filter(action='USERS_CSV_EXPORTED').exists())

        # Audit Logs CSV export
        csv_a = c_adm.get(reverse('accounts:sysadmin_export_audit_logs_csv'), {'action': 'USERS_CSV_EXPORTED'})
        self.assertEqual(csv_a.status_code, 200)
        self.assertTrue(csv_a.content.startswith(b'\xef\xbb\xbf'))
        decoded_a = csv_a.content.decode('utf-8-sig')
        self.assertIn('USERS_CSV_EXPORTED', decoded_a)
        self.assertTrue(AuditLog.objects.filter(action='AUDIT_LOGS_CSV_EXPORTED').exists())

        # Unauthorized user blocked (403)
        c_u = Client()
        c_u.login(username='p3_user_a', password='Password123!')
        self.assertEqual(c_u.get(reverse('accounts:sysadmin_export_users_csv')).status_code, 403)
        self.assertEqual(c_u.get(reverse('accounts:sysadmin_export_audit_logs_csv')).status_code, 403)

    @override_settings(DEBUG=True, SECRET_KEY='django-insecure-test-key', ALLOWED_HOSTS=['*'])
    def test_04_system_health_reports_production_security_warnings(self):
        c_adm = Client()
        c_adm.login(username='p3_admin', password='Password123!')
        res = c_adm.get(reverse('accounts:sysadmin_system_health'))
        self.assertEqual(res.status_code, 200)
        warnings_list = res.context['missing_configs']
        self.assertTrue(any('DEBUG=True' in w for w in warnings_list))
        self.assertTrue(any('SECRET_KEY' in w for w in warnings_list))
        self.assertTrue(any('ALLOWED_HOSTS' in w for w in warnings_list))
