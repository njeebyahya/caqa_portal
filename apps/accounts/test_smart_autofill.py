import os
from django.conf import settings
from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User, SystemConfiguration, AuditLog
from apps.accounts.permissions import seed_default_permissions
from apps.institutions.models import Institution, College, Department, AcademicProgram
from apps.accreditation.models import AccreditationApplication, AccreditationTrackType


class SmartAutofillAssistantTests(TestCase):
    def setUp(self):
        seed_default_permissions()
        self.cfg = SystemConfiguration.get_solo()
        self.cfg.enable_smart_autofill = True
        self.cfg.save()

        self.inst1 = Institution.objects.create(name='جامعة صنعاء للاختبار', code='SU-AF-01', institution_type='PUBLIC')
        self.inst2 = Institution.objects.create(name='جامعة أخرى للاختبار', code='PU-AF-02', institution_type='PRIVATE')
        self.col1 = College.objects.create(institution=self.inst1, name='كلية الحاسوب')
        self.dept1 = Department.objects.create(college=self.col1, name='قسم علوم الحاسوب')
        self.prog1 = AcademicProgram.objects.create(
            college=self.col1, department=self.dept1, code='AI-AF-01', name='بكالوريوس الذكاء الاصطناعي'
        )

        self.admin = User.objects.create_superuser(
            username='admin_af', email='admin_af@caqa.edu.ye', password='password123',
            role=User.Roles.ADMIN, approval_status=User.ApprovalStatus.APPROVED,
        )
        self.qo1 = User.objects.create_user(
            username='qo_af_1', email='qo1@caqa.edu.ye', password='password123',
            role=User.Roles.COLLEGE_QUALITY_OFFICER, approval_status=User.ApprovalStatus.APPROVED,
            institution=self.inst1, college=self.col1,
        )
        self.qo2 = User.objects.create_user(
            username='qo_af_2', email='qo2@caqa.edu.ye', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, approval_status=User.ApprovalStatus.APPROVED,
            institution=self.inst2,
        )

        self.app1 = AccreditationApplication.objects.create(
            application_number='CAQA-PROG-2026-9991',
            institution=self.inst1,
            college=self.col1,
            program=self.prog1,
            track=AccreditationTrackType.PROGRAMMATIC,
            applicant_user=self.qo1,
            academic_year='2026/2027',
        )

    def test_unauthenticated_api_blocked_and_authenticated_context_returned(self):
        anon = Client()
        r_anon = anon.get(reverse('accounts:api_autofill_context'))
        self.assertEqual(r_anon.status_code, 302)

        c = Client()
        c.force_login(self.qo1)
        r = c.get(reverse('accounts:api_autofill_context') + f'?path=/accreditation/{self.app1.pk}/phase1/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data['enabled'])
        self.assertEqual(data['entity']['app_number'], 'CAQA-PROG-2026-9991')
        self.assertEqual(data['entity']['institution_name'], self.inst1.name)
        self.assertEqual(data['entity']['program_name'], self.prog1.name)

    def test_multi_tenant_isolation_on_autofill_context(self):
        c2 = Client()
        c2.force_login(self.qo2)
        r = c2.get(reverse('accounts:api_autofill_context') + f'?path=/accreditation/{self.app1.pk}/phase1/')
        self.assertEqual(r.status_code, 200)
        data = r.json()
        self.assertTrue(data['enabled'])
        self.assertEqual(data['entity']['app_number'], '')
        self.assertEqual(data['entity']['institution_name'], self.inst2.name)

    def test_sysadmin_master_toggle_disables_api_and_scripts(self):
        c_admin = Client()
        c_admin.force_login(self.admin)
        # Toggle OFF via SysAdmin Settings POST
        r_post = c_admin.post(
            reverse('accounts:sysadmin_settings'),
            {
                'action': 'save_settings',
                'maintenance_mode_submitted': '1',
                'max_upload_size_mb': '20',
                'allowed_extensions': 'pdf,png,jpg',
                # enable_smart_autofill omitted -> False
            },
            follow=True,
        )
        self.assertEqual(r_post.status_code, 200)
        self.cfg.refresh_from_db()
        self.assertFalse(self.cfg.enable_smart_autofill)
        self.assertTrue(AuditLog.objects.filter(action='SYSTEM_SETTINGS_UPDATED').exists())

        c_qo = Client()
        c_qo.force_login(self.qo1)
        self.assertEqual(c_qo.get(reverse('accounts:api_autofill_context')).json(), {'enabled': False})
        r_prof = c_qo.get(reverse('accounts:profile'))
        self.assertEqual(r_prof.status_code, 200)
        self.assertNotIn('smart_autofill.js', r_prof.content.decode('utf-8'))

        # Toggle back ON
        c_admin.post(
            reverse('accounts:sysadmin_settings'),
            {
                'action': 'save_settings',
                'maintenance_mode_submitted': '1',
                'enable_smart_autofill': 'on',
                'max_upload_size_mb': '20',
                'allowed_extensions': 'pdf,png,jpg',
            },
            follow=True,
        )
        self.cfg.refresh_from_db()
        self.assertTrue(self.cfg.enable_smart_autofill)
        r_prof_on = c_qo.get(reverse('accounts:profile'))
        html = r_prof_on.content.decode('utf-8')
        for js in ['smart_autofill.js', 'smart_autofill_phase2.js', 'smart_autofill_phase3.js', 'smart_autofill_phase4.js']:
            self.assertIn(js, html)

    def test_all_four_autofill_static_js_files_exist(self):
        js_dir = os.path.join(settings.BASE_DIR, 'static', 'js')
        for fname in [
            'smart_autofill.js',
            'smart_autofill_phase2.js',
            'smart_autofill_phase3.js',
            'smart_autofill_phase4.js',
        ]:
            self.assertTrue(os.path.exists(os.path.join(js_dir, fname)), f'Missing static file: {fname}')
