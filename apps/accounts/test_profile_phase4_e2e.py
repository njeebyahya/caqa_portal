import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import User, UserProfileDocument
from apps.institutions.models import College, Institution


def _png_upload(name='photo.png'):
    buf = io.BytesIO()
    Image.new('RGB', (600, 450), (14, 90, 65)).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _pdf_upload(name='resume.pdf'):
    return SimpleUploadedFile(
        name,
        b'%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF',
        content_type='application/pdf',
    )


class ProfilePhase4EndToEndTests(TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self._tmpdir.name)
        self.media_override.enable()

        self.univ = Institution.objects.create(
            name='جامعة إب الاختبارية الشاملة',
            code='IBB-P4-E2E',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(institution=self.univ, name='كلية العلوم الإدارية')

        self.reviewer = self._mk('e2e_reviewer', User.Roles.EXTERNAL_REVIEWER, certified=True)
        self.staff = self._mk('e2e_staff', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.univ, col=self.college)
        self.president = self._mk('e2e_president', User.Roles.UNIVERSITY_PRESIDENT, inst=self.univ)
        self.dg_eval = self._mk('e2e_dg_eval', User.Roles.DG_EVALUATION)
        self.sysadmin = self._mk('e2e_admin', User.Roles.ADMIN)
        self.public_u = self._mk('e2e_public', User.Roles.PUBLIC_VERIFIER)

    def tearDown(self):
        self.media_override.disable()
        self._tmpdir.cleanup()

    def _mk(self, username, role, inst=None, col=None, certified=False):
        return User.objects.create_user(
            username=username,
            email=f'{username}@caqa.gov.ye',
            password='password123',
            first_name='أ.د. اختبار',
            last_name=username,
            role=role,
            institution=inst,
            college=col,
            is_certified_evaluator=certified,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

    def test_all_five_profile_tabs_render_and_avatar_appears_in_navbar(self):
        c = Client()
        c.force_login(self.reviewer)

        for tab in ('info', 'avatar', 'cv', 'signing', 'security'):
            r = c.get(f"{reverse('accounts:profile')}?tab={tab}")
            self.assertEqual(r.status_code, 200)
            self.assertContains(r, 'main-pane-info')
            self.assertContains(r, 'main-pane-avatar')
            self.assertContains(r, 'main-pane-cv')
            self.assertContains(r, 'main-pane-signing')
            self.assertContains(r, 'main-pane-security')

        # Upload personal avatar and confirm navbar shows profile_photo_url
        c.post(reverse('accounts:profile_upload_avatar'), {'profile_photo': _png_upload()})
        self.reviewer.refresh_from_db()
        self.assertTrue(self.reviewer.has_profile_photo)

        after_resp = c.get(reverse('accounts:profile'))
        self.assertEqual(after_resp.status_code, 200)
        self.assertContains(after_resp, self.reviewer.profile_photo_url)

    def test_full_lifecycle_from_profile_completion_to_leadership_dossier_and_dynamic_privacy(self):
        c_rev = Client()
        c_rev.force_login(self.reviewer)

        # 1. Update academic/personal info
        c_rev.post(reverse('accounts:profile_update_info'), {
            'first_name': 'أ.د. طارق',
            'last_name': 'العنسي',
            'email': 'tariq.ansi@caqa.gov.ye',
            'phone': '777555444',
            'academic_title': 'أ.د.',
            'job_title': 'خبير مراجعة خارجية واعتماد برامجي',
            'highest_degree': User.AcademicQualification.FULL_PROF,
            'specialization': 'ضمان الجودة الأكاديمية',
            'years_of_experience': '18',
            'city': 'صنعاء',
            'bio': 'رئيس عدة فرق مراجعة خارجية.',
            'academic_profile_url': 'https://scholar.google.com/citations?user=demo',
        })
        # 2. Upload avatar
        c_rev.post(reverse('accounts:profile_upload_avatar'), {'profile_photo': _png_upload()})
        # 3. Upload CV (visible to authorized leaders)
        c_rev.post(reverse('accounts:profile_upload_cv'), {
            'cv_file': _pdf_upload('tariq_cv.pdf'),
            'cv_visibility': User.ProfileVisibility.AUTHORIZED_LEADERS,
        })
        # 4. Upload 1 shared certificate + 1 private passport
        c_rev.post(reverse('accounts:profile_upload_document'), {
            'title': 'شهادة خبير جودة دولي',
            'category': UserProfileDocument.DocumentCategory.EVALUATOR_CERT,
            'issuing_authority': 'مجلس الاعتماد الأكاديمي',
            'visibility': User.ProfileVisibility.AUTHORIZED_LEADERS,
            'document_file': _pdf_upload('cert.pdf'),
        })
        c_rev.post(reverse('accounts:profile_upload_document'), {
            'title': 'جواز السفر الشخصي',
            'category': UserProfileDocument.DocumentCategory.IDENTITY_DOC,
            'visibility': User.ProfileVisibility.PRIVATE,
            'document_file': _pdf_upload('passport.pdf'),
        })
        # 5. Save preset signature -> profile completion hits 100%
        c_rev.post(reverse('accounts:profile_save_signature'), {
            'sig_mode': 'PRESET',
            'preset_code': 'CALLIGRAPHY_FLOURISH',
            'sig_display_name': 'أ.د. طارق العنسي',
        })

        self.reviewer.refresh_from_db()
        self.assertEqual(self.reviewer.profile_completion['percent'], 100)

        shared_doc = UserProfileDocument.objects.get(user=self.reviewer, title='شهادة خبير جودة دولي')
        priv_doc = UserProfileDocument.objects.get(user=self.reviewer, title='جواز السفر الشخصي')

        # 6. DG Evaluation opens evaluators directory -> sees dossier link -> inspects dossier & downloads CV/shared doc
        c_dg = Client()
        c_dg.force_login(self.dg_eval)
        hub_r = c_dg.get(f"{reverse('accreditation:dg_evaluation_hub')}?section=4")
        self.assertEqual(hub_r.status_code, 200)
        dossier_url = reverse('accounts:user_official_dossier', args=[self.reviewer.pk])
        self.assertContains(hub_r, dossier_url)

        dos_r = c_dg.get(dossier_url)
        self.assertEqual(dos_r.status_code, 200)
        self.assertContains(dos_r, 'tariq_cv.pdf')
        self.assertContains(dos_r, 'شهادة خبير جودة دولي')
        self.assertNotContains(dos_r, 'جواز السفر الشخصي')

        cv_dl = c_dg.get(self.reviewer.cv_url)
        self.assertEqual(cv_dl.status_code, 200)
        cv_dl.close()

        sh_dl = c_dg.get(shared_doc.file.url)
        self.assertEqual(sh_dl.status_code, 200)
        sh_dl.close()

        pr_dl = c_dg.get(priv_doc.file.url)
        self.assertEqual(pr_dl.status_code, 403)

        # 7. Reviewer switches CV visibility to PRIVATE -> DG Evaluation is immediately blocked (403)
        c_rev.post(reverse('accounts:profile_update_cv_visibility'), {
            'cv_visibility': User.ProfileVisibility.PRIVATE,
        })
        cv_blocked = c_dg.get(self.reviewer.cv_url)
        self.assertEqual(cv_blocked.status_code, 403)

        # 8. Public verifier cannot open anyone else's dossier (403)
        c_pub = Client()
        c_pub.force_login(self.public_u)
        self.assertEqual(c_pub.get(dossier_url).status_code, 403)

    def test_leadership_directories_include_dossier_links_and_validation_rejects_bad_inputs(self):
        # University president sees dossier link for own university staff
        c_pres = Client()
        c_pres.force_login(self.president)
        um_r = c_pres.get(f"{reverse('institutions:university_management')}?tab=staff")
        self.assertEqual(um_r.status_code, 200)
        self.assertContains(um_r, reverse('accounts:user_official_dossier', args=[self.staff.pk]))

        # System admin users dashboard includes dossier links
        c_adm = Client()
        c_adm.force_login(self.sysadmin)
        adm_r = c_adm.get(reverse('accounts:admin_users_dashboard'))
        self.assertEqual(adm_r.status_code, 200)
        self.assertContains(adm_r, reverse('accounts:user_official_dossier', args=[self.reviewer.pk]))

        # Validation edge cases on profile_update_info
        c_st = Client()
        c_st.force_login(self.staff)
        # Duplicate email rejected
        c_st.post(reverse('accounts:profile_update_info'), {
            'first_name': 'اختبار',
            'email': self.reviewer.email,
        })
        self.staff.refresh_from_db()
        self.assertNotEqual(self.staff.email, self.reviewer.email)

        # Invalid URL scheme rejected (javascript:)
        c_st.post(reverse('accounts:profile_update_info'), {
            'first_name': 'اختبار',
            'academic_profile_url': 'javascript:alert(1)',
        })
        self.staff.refresh_from_db()
        self.assertEqual(self.staff.academic_profile_url, '')

        # Invalid experience years rejected
        c_st.post(reverse('accounts:profile_update_info'), {
            'first_name': 'اختبار',
            'years_of_experience': '250',
        })
        self.staff.refresh_from_db()
        self.assertIsNone(self.staff.years_of_experience)
