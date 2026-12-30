"""
Phase 2 Tests — Upgraded Sysadmin Navigation, Modern Dashboard Pillars,
Dynamic All-Model Storage & Orphan Cleanup, and Multi-Cycle Workflow Monitor.
"""
import io
import os
import tempfile

from django.core.files.base import ContentFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import AuditLog, User, UserProfileDocument
from apps.accounts.permissions import seed_default_permissions
from apps.institutions.models import Institution, OpeningRequest


class SysadminPhase2Tests(TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self._tmpdir.name)
        self.media_override.enable()

        seed_default_permissions()
        self.inst = Institution.objects.create(
            name='جامعة عدن المرحلة الثانية',
            code='ADN-SYS-P2',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='عدن',
        )
        self.sysadmin = User.objects.create_user(
            username='p2_sysadmin',
            email='p2_sysadmin@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.ADMIN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
            is_superuser=True,
        )
        self.it_dir = User.objects.create_user(
            username='p2_itdir',
            email='p2_itdir@caqa.gov.ye',
            password='Password123!',
            role=User.Roles.IT_DIRECTOR,
            approval_status=User.ApprovalStatus.APPROVED,
            is_staff=True,
        )

    def tearDown(self):
        self.media_override.disable()
        self._tmpdir.cleanup()

    def test_01_dashboard_modern_stats_and_16_module_nav(self):
        OpeningRequest.objects.create(
            request_number='OPEN-P2-001',
            institution=self.inst,
            submitted_by=self.sysadmin,
            entity_type=OpeningRequest.EntityType.BACHELOR_PROGRAM,
            proposed_name='بكالوريوس علوم الحاسوب الاختباري',
        )

        c = Client()
        c.login(username='p2_sysadmin', password='Password123!')
        res = c.get(reverse('accounts:sysadmin_dashboard'))
        self.assertEqual(res.status_code, 200)
        self.assertIn('modern_stats', res.context)
        self.assertEqual(res.context['modern_stats']['opening_requests_total'], 1)
        self.assertContains(res, '15. المساعد الذكي AI')
        self.assertContains(res, '16. الشعارات الرسمية')

    def test_02_files_storage_scans_all_models_and_cleans_only_true_orphans(self):
        # Save a real user avatar & CV & profile document (MUST NOT be flagged orphaned!)
        buf = io.BytesIO()
        Image.new('RGB', (120, 120), (10, 100, 70)).save(buf, format='PNG')
        self.sysadmin.profile_photo.save('real_avatar.png', ContentFile(buf.getvalue()), save=False)
        self.sysadmin.cv_file.save('real_cv.pdf', ContentFile(b'%PDF-1.4\n%%EOF'), save=False)
        self.sysadmin.save()

        pdoc = UserProfileDocument.objects.create(
            user=self.sysadmin,
            category=UserProfileDocument.DocumentCategory.CV,
            title='وثيقة شهادة',
            file=ContentFile(b'%PDF-1.4\n%%EOF', name='real_doc.pdf'),
            original_filename='real_doc.pdf',
            file_size_bytes=14,
        )

        # Drop one genuine unreferenced orphan file on disk
        orphan_dir = os.path.join(self._tmpdir.name, 'temp_orphans')
        os.makedirs(orphan_dir, exist_ok=True)
        orphan_path = os.path.join(orphan_dir, 'stray_junk.tmp')
        with open(orphan_path, 'wb') as f:
            f.write(b'orphan bytes')

        c = Client()
        c.login(username='p2_sysadmin', password='Password123!')
        res = c.get(reverse('accounts:sysadmin_files_storage'))
        self.assertEqual(res.status_code, 200)
        self.assertGreater(res.context['scanned_fields_count'], 20)
        orphans = res.context['orphaned_files']
        self.assertEqual(len(orphans), 1)
        self.assertIn('stray_junk.tmp', orphans[0]['rel_path'])

        # IT_DIRECTOR cannot execute orphan cleanup (403)
        c_it = Client()
        c_it.login(username='p2_itdir', password='Password123!')
        self.assertEqual(
            c_it.post(reverse('accounts:sysadmin_files_storage'), {'action': 'cleanup_orphans'}).status_code,
            403,
        )

        # ADMIN executes cleanup -> deletes ONLY true orphan; real avatar/CV/doc remain untouched!
        clean_res = c.post(reverse('accounts:sysadmin_files_storage'), {'action': 'cleanup_orphans'})
        self.assertEqual(clean_res.status_code, 302)
        self.assertFalse(os.path.exists(orphan_path))
        self.assertTrue(os.path.isfile(self.sysadmin.profile_photo.path))
        self.assertTrue(os.path.isfile(self.sysadmin.cv_file.path))
        self.assertTrue(os.path.isfile(pdoc.file.path))
        self.assertTrue(AuditLog.objects.filter(action='ORPHAN_MEDIA_CLEANED').exists())

    def test_03_workflow_monitor_includes_modern_cycles_and_remains_read_only(self):
        OpeningRequest.objects.create(
            request_number='OPEN-MON-002',
            institution=self.inst,
            submitted_by=self.sysadmin,
            entity_type=OpeningRequest.EntityType.BACHELOR_PROGRAM,
            proposed_name='بكالوريوس الأمن السيبراني',
        )

        c = Client()
        c.login(username='p2_sysadmin', password='Password123!')
        res = c.get(reverse('accounts:sysadmin_workflow_monitor'))
        self.assertEqual(res.status_code, 200)
        self.assertEqual(len(res.context['checkpoints_20']), 20)
        self.assertContains(res, 'OPEN-MON-002')
        self.assertIn('opening_workflows', res.context)
        self.assertIn('grievance_workflows', res.context)
        self.assertIn('improvement_workflows', res.context)
        self.assertIn('joint_order_workflows', res.context)

        # Strictly read-only: POST -> 403
        self.assertEqual(c.post(reverse('accounts:sysadmin_workflow_monitor'), {'x': '1'}).status_code, 403)
