import io
import tempfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from django.urls import reverse
from PIL import Image

from apps.accounts.models import AuditLog, User, UserProfileDocument
from apps.institutions.models import College, Institution


def _png_file(name='avatar.png'):
    buf = io.BytesIO()
    Image.new('RGB', (480, 320), (11, 104, 72)).save(buf, format='PNG')
    return SimpleUploadedFile(name, buf.getvalue(), content_type='image/png')


def _pdf_file(name='cv.pdf'):
    return SimpleUploadedFile(
        name,
        b'%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF',
        content_type='application/pdf',
    )


class ProfilePhase2ViewsTests(TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self._tmpdir.name)
        self.media_override.enable()

        self.univ_a = Institution.objects.create(
            name='جامعة صنعاء المرحلة الثانية',
            code='SU-P2-A',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.univ_b = Institution.objects.create(
            name='جامعة تعز المرحلة الثانية',
            code='TZ-P2-B',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.col_a = College.objects.create(institution=self.univ_a, name='كلية الهندسة')

        self.user = self._mk('p2_user', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.univ_a, col=self.col_a)
        self.peer = self._mk('p2_peer', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.univ_a, col=self.col_a)
        self.pres_a = self._mk('p2_pres_a', User.Roles.UNIVERSITY_PRESIDENT, inst=self.univ_a)
        self.pres_b = self._mk('p2_pres_b', User.Roles.UNIVERSITY_PRESIDENT, inst=self.univ_b)
        self.chairman = self._mk('p2_chair', User.Roles.COUNCIL_CHAIRMAN)
        self.dg_eval = self._mk('p2_dgeval', User.Roles.DG_EVALUATION)

    def tearDown(self):
        self.media_override.disable()
        self._tmpdir.cleanup()

    def _mk(self, username, role, inst=None, col=None):
        return User.objects.create_user(
            username=username,
            email=f'{username}@caqa.gov.ye',
            password='password123',
            first_name='د. أحمد',
            last_name=username,
            role=role,
            institution=inst,
            college=col,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

    def test_update_info_saves_whitelisted_fields_and_blocks_sovereign_tampering(self):
        c = Client()
        c.force_login(self.user)
        res = c.post(reverse('accounts:profile_update_info'), {
            'first_name': 'د. سالم',
            'last_name': 'الحكيمي',
            'email': 'salem.hakimi@su.edu.ye',
            'phone': '777999888',
            'national_id': '01010998877',
            'academic_title': 'أ.د.',
            'job_title': 'رئيس وحدة ضمان الجودة',
            'highest_degree': User.AcademicQualification.PHD,
            'specialization': 'هندسة البرمجيات وضمان الجودة',
            'years_of_experience': '14',
            'city': 'صنعاء',
            'bio': 'خبرة أكاديمية في الاعتماد البرامجي.',
            'academic_profile_url': 'https://orcid.org/0000-0001-2345-6789',
            # Tampering attempts MUST be ignored!
            'role': User.Roles.ADMIN,
            'is_superuser': '1',
            'is_certified_evaluator': '1',
            'institution': str(self.univ_b.pk),
        })
        self.assertEqual(res.status_code, 302)
        self.user.refresh_from_db()
        self.assertEqual(self.user.first_name, 'د. سالم')
        self.assertEqual(self.user.highest_degree, User.AcademicQualification.PHD)
        self.assertEqual(self.user.years_of_experience, 14)
        self.assertEqual(self.user.city, 'صنعاء')
        # Sovereign fields untouched
        self.assertEqual(self.user.role, User.Roles.COLLEGE_QUALITY_OFFICER)
        self.assertFalse(self.user.is_superuser)
        self.assertFalse(self.user.is_certified_evaluator)
        self.assertEqual(self.user.institution_id, self.univ_a.pk)
        self.assertTrue(AuditLog.objects.filter(user=self.user, action='PROFILE_INFO_UPDATED').exists())

    def test_avatar_upload_and_delete(self):
        c = Client()
        c.force_login(self.user)
        res = c.post(reverse('accounts:profile_upload_avatar'), {'profile_photo': _png_file()})
        self.assertEqual(res.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_profile_photo)

        del_res = c.post(reverse('accounts:profile_delete_avatar'))
        self.assertEqual(del_res.status_code, 302)
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_profile_photo)

    def test_cv_and_documents_vault_and_ownership_isolation(self):
        c = Client()
        c.force_login(self.user)

        # Upload CV
        res = c.post(reverse('accounts:profile_upload_cv'), {
            'cv_file': _pdf_file('official_cv.pdf'),
            'cv_visibility': User.ProfileVisibility.AUTHORIZED_LEADERS,
        })
        self.assertEqual(res.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.has_cv)
        self.assertEqual(self.user.cv_original_filename, 'official_cv.pdf')

        # Upload shared academic degree
        res2 = c.post(reverse('accounts:profile_upload_document'), {
            'title': 'شهادة الدكتوراه الرسمية',
            'category': UserProfileDocument.DocumentCategory.ACADEMIC_DEGREE,
            'issuing_authority': 'جامعة صنعاء',
            'issue_date': '2018-06-15',
            'visibility': User.ProfileVisibility.AUTHORIZED_LEADERS,
            'document_file': _pdf_file('phd.pdf'),
        })
        self.assertEqual(res2.status_code, 302)

        # Upload private ID doc (default PRIVATE when visibility omitted)
        res3 = c.post(reverse('accounts:profile_upload_document'), {
            'title': 'بطاقة الهوية السرية',
            'category': UserProfileDocument.DocumentCategory.IDENTITY_DOC,
            'document_file': _pdf_file('id_card.pdf'),
        })
        self.assertEqual(res3.status_code, 302)

        shared_doc = UserProfileDocument.objects.get(user=self.user, title='شهادة الدكتوراه الرسمية')
        private_doc = UserProfileDocument.objects.get(user=self.user, title='بطاقة الهوية السرية')
        self.assertEqual(private_doc.visibility, User.ProfileVisibility.PRIVATE)

        # Peer CANNOT toggle visibility or delete owner's document (404)
        c_peer = Client()
        c_peer.force_login(self.peer)
        self.assertEqual(
            c_peer.post(reverse('accounts:profile_toggle_document_visibility', args=[shared_doc.pk])).status_code,
            404,
        )
        self.assertEqual(
            c_peer.post(reverse('accounts:profile_delete_document', args=[shared_doc.pk])).status_code,
            404,
        )

        # Leadership official dossier & printable CV checks
        dossier_url = reverse('accounts:user_official_dossier', args=[self.user.pk])
        print_url = reverse('accounts:user_printable_cv', args=[self.user.pk])

        # Authorized leaders see shared doc + CV, NEVER see private doc title
        for leader in (self.chairman, self.dg_eval, self.pres_a):
            cl = Client()
            cl.force_login(leader)
            r_dos = cl.get(dossier_url)
            self.assertEqual(r_dos.status_code, 200)
            self.assertContains(r_dos, 'شهادة الدكتوراه الرسمية')
            self.assertContains(r_dos, 'official_cv.pdf')
            self.assertNotContains(r_dos, 'بطاقة الهوية السرية')

            r_pr = cl.get(print_url)
            self.assertEqual(r_pr.status_code, 200)
            self.assertContains(r_pr, 'شهادة الدكتوراه الرسمية')
            self.assertNotContains(r_pr, 'بطاقة الهوية السرية')

        # Unauthorized users (peer, other-university president) -> 403
        for outsider in (self.peer, self.pres_b):
            co = Client()
            co.force_login(outsider)
            self.assertEqual(co.get(dossier_url).status_code, 403)
            self.assertEqual(co.get(print_url).status_code, 403)

        # Owner can view own printable CV including private docs, and delete CV
        r_self_cv = c.get(reverse('accounts:profile_printable_cv'))
        self.assertEqual(r_self_cv.status_code, 200)
        self.assertContains(r_self_cv, 'بطاقة الهوية السرية')

        c.post(reverse('accounts:profile_delete_cv'))
        self.user.refresh_from_db()
        self.assertFalse(self.user.has_cv)

    def test_change_password_updates_password_and_preserves_session(self):
        c = Client()
        c.force_login(self.user)

        # Wrong current password rejected
        c.post(reverse('accounts:profile_change_password'), {
            'current_password': 'wrongpassword',
            'new_password': 'NewStrongPass!2026',
            'confirm_password': 'NewStrongPass!2026',
        })
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('password123'))

        # Correct current password succeeds and keeps user logged in
        res = c.post(reverse('accounts:profile_change_password'), {
            'current_password': 'password123',
            'new_password': 'NewStrongPass!2026',
            'confirm_password': 'NewStrongPass!2026',
        })
        self.assertEqual(res.status_code, 302)
        self.user.refresh_from_db()
        self.assertTrue(self.user.check_password('NewStrongPass!2026'))

        # Session stays authenticated (profile returns 200, not redirect to login)
        prof_res = c.get(reverse('accounts:profile'))
        self.assertEqual(prof_res.status_code, 200)
