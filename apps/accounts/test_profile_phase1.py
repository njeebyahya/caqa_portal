import io
import tempfile
import zipfile

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase, override_settings
from PIL import Image

from apps.accounts.models import User, UserProfileDocument
from apps.accounts.profile_service import (
    ProfileValidationError,
    can_view_user_profile_assets,
    validate_and_prepare_avatar,
    validate_and_prepare_cv_file,
    validate_and_prepare_profile_document,
)
from apps.institutions.models import College, Institution


def _make_png_bytes(width=800, height=500, color=(15, 110, 75)):
    buf = io.BytesIO()
    Image.new('RGB', (width, height), color).save(buf, format='PNG')
    return buf.getvalue()


def _make_valid_docx_bytes():
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, 'w') as zf:
        zf.writestr('[Content_Types].xml', '<Types></Types>')
        zf.writestr('word/document.xml', '<w:document/>')
    return buf.getvalue()


def _make_valid_pdf_bytes():
    return b'%PDF-1.4\n1 0 obj << /Type /Catalog >> endobj\n%%EOF'


class ProfilePhase1SecurityAndModelTests(TestCase):
    def setUp(self):
        self._tmpdir = tempfile.TemporaryDirectory()
        self.media_override = override_settings(MEDIA_ROOT=self._tmpdir.name)
        self.media_override.enable()

        self.univ_a = Institution.objects.create(
            name='جامعة صنعاء الاختبارية',
            code='SU-PROF-A',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.univ_b = Institution.objects.create(
            name='جامعة عدن الاختبارية',
            code='AD-PROF-B',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.col_a = College.objects.create(institution=self.univ_a, name='كلية الطب')

        self.owner = self._mk('prof_owner', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.univ_a, col=self.col_a)
        self.peer = self._mk('prof_peer', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.univ_a, col=self.col_a)
        self.pres_a = self._mk('prof_pres_a', User.Roles.UNIVERSITY_PRESIDENT, inst=self.univ_a)
        self.pres_b = self._mk('prof_pres_b', User.Roles.UNIVERSITY_PRESIDENT, inst=self.univ_b)
        self.dean_a = self._mk('prof_dean_a', User.Roles.COLLEGE_DEAN, inst=self.univ_a, col=self.col_a)
        self.chairman = self._mk('prof_chairman', User.Roles.COUNCIL_CHAIRMAN)
        self.dg_eval = self._mk('prof_dg_eval', User.Roles.DG_EVALUATION)
        self.media_dir = self._mk('prof_media_dir', User.Roles.MEDIA_DIRECTOR)
        self.sysadmin = self._mk('prof_admin', User.Roles.ADMIN)

    def tearDown(self):
        self.media_override.disable()
        self._tmpdir.cleanup()

    def _mk(self, username, role, inst=None, col=None):
        return User.objects.create_user(
            username=username,
            email=f'{username}@caqa.gov.ye',
            password='password123',
            first_name='أ.د. اختبار',
            last_name=username,
            role=role,
            institution=inst,
            college=col,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

    def test_avatar_validation_crops_resizes_and_blocks_svg_or_fake_files(self):
        upload = SimpleUploadedFile('portrait.png', _make_png_bytes(800, 500), content_type='image/png')
        cleaned = validate_and_prepare_avatar(upload, user_id=self.owner.pk)
        with Image.open(io.BytesIO(cleaned.read())) as out_img:
            self.assertEqual(out_img.size, (400, 400))

        svg_attack = SimpleUploadedFile('evil.svg', b'<svg><script>alert(1)</script></svg>', content_type='image/svg+xml')
        with self.assertRaises(ProfileValidationError):
            validate_and_prepare_avatar(svg_attack, user_id=self.owner.pk)

        fake_jpg = SimpleUploadedFile('fake.jpg', b'<html>not an image</html>', content_type='image/jpeg')
        with self.assertRaises(ProfileValidationError):
            validate_and_prepare_avatar(fake_jpg, user_id=self.owner.pk)

    def test_cv_and_document_magic_byte_validation(self):
        pdf_up = SimpleUploadedFile('my_cv.pdf', _make_valid_pdf_bytes(), content_type='application/pdf')
        cf, orig, sz = validate_and_prepare_cv_file(pdf_up, user_id=self.owner.pk)
        self.assertEqual(orig, 'my_cv.pdf')
        self.assertGreater(sz, 10)
        self.assertTrue(cf.name.endswith('.pdf'))

        docx_up = SimpleUploadedFile('my_cv.docx', _make_valid_docx_bytes(), content_type='application/vnd.openxmlformats-officedocument.wordprocessingml.document')
        cf2, orig2, _ = validate_and_prepare_cv_file(docx_up, user_id=self.owner.pk)
        self.assertEqual(orig2, 'my_cv.docx')
        self.assertTrue(cf2.name.endswith('.docx'))

        fake_pdf = SimpleUploadedFile('evil.pdf', b'<script>alert(1)</script>', content_type='application/pdf')
        with self.assertRaises(ProfileValidationError):
            validate_and_prepare_cv_file(fake_pdf, user_id=self.owner.pk)

        html_doc = SimpleUploadedFile('evil.html', b'<html>hack</html>', content_type='text/html')
        with self.assertRaises(ProfileValidationError):
            validate_and_prepare_profile_document(html_doc, user_id=self.owner.pk)

        img_cert = SimpleUploadedFile('phd.png', _make_png_bytes(600, 400), content_type='image/png')
        cf3, orig3, _ = validate_and_prepare_profile_document(img_cert, user_id=self.owner.pk)
        self.assertEqual(orig3, 'phd.png')
        self.assertTrue(cf3.name.endswith('.png'))

    def test_profile_completion_and_media_access_privacy_isolation(self):
        # Save avatar + CV + two profile documents (one AUTHORIZED_LEADERS, one PRIVATE)
        avatar_cf = validate_and_prepare_avatar(
            SimpleUploadedFile('a.png', _make_png_bytes(500, 500), content_type='image/png'),
            user_id=self.owner.pk,
        )
        self.owner.profile_photo.save(avatar_cf.name, avatar_cf, save=False)

        cv_cf, orig_cv, sz_cv = validate_and_prepare_cv_file(
            SimpleUploadedFile('cv.pdf', _make_valid_pdf_bytes(), content_type='application/pdf'),
            user_id=self.owner.pk,
        )
        self.owner.cv_file.save(cv_cf.name, cv_cf, save=False)
        self.owner.cv_original_filename = orig_cv
        self.owner.cv_size_bytes = sz_cv
        self.owner.cv_visibility = User.ProfileVisibility.AUTHORIZED_LEADERS
        self.owner.phone = '777111222'
        self.owner.highest_degree = User.AcademicQualification.PHD
        self.owner.bio = 'أستاذ الجودة والتطوير الأكاديمي.'
        self.owner.save()

        doc_shared_cf, orig_s, sz_s = validate_and_prepare_profile_document(
            SimpleUploadedFile('phd_cert.pdf', _make_valid_pdf_bytes(), content_type='application/pdf'),
            user_id=self.owner.pk,
        )
        doc_shared = UserProfileDocument.objects.create(
            user=self.owner,
            category=UserProfileDocument.DocumentCategory.ACADEMIC_DEGREE,
            title='شهادة الدكتوراه',
            file=doc_shared_cf,
            original_filename=orig_s,
            file_size_bytes=sz_s,
            visibility=User.ProfileVisibility.AUTHORIZED_LEADERS,
        )

        doc_private_cf, orig_p, sz_p = validate_and_prepare_profile_document(
            SimpleUploadedFile('national_id.pdf', _make_valid_pdf_bytes(), content_type='application/pdf'),
            user_id=self.owner.pk,
        )
        doc_private = UserProfileDocument.objects.create(
            user=self.owner,
            category=UserProfileDocument.DocumentCategory.IDENTITY_DOC,
            title='البطاقة الشخصية',
            file=doc_private_cf,
            original_filename=orig_p,
            file_size_bytes=sz_p,
            visibility=User.ProfileVisibility.PRIVATE,
        )

        comp = self.owner.profile_completion
        self.assertGreaterEqual(comp['percent'], 80)

        # Policy checks
        self.assertTrue(can_view_user_profile_assets(self.owner, self.owner, 'PRIVATE'))
        self.assertTrue(can_view_user_profile_assets(self.sysadmin, self.owner, 'PRIVATE'))
        self.assertFalse(can_view_user_profile_assets(self.chairman, self.owner, 'PRIVATE'))
        self.assertFalse(can_view_user_profile_assets(self.pres_a, self.owner, 'PRIVATE'))
        self.assertTrue(can_view_user_profile_assets(self.chairman, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertTrue(can_view_user_profile_assets(self.dg_eval, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertTrue(can_view_user_profile_assets(self.pres_a, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertTrue(can_view_user_profile_assets(self.dean_a, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertFalse(can_view_user_profile_assets(self.pres_b, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertFalse(can_view_user_profile_assets(self.peer, self.owner, 'AUTHORIZED_LEADERS'))
        self.assertFalse(can_view_user_profile_assets(self.media_dir, self.owner, 'AUTHORIZED_LEADERS'))

        # HTTP protected_media enforcement
        anon = Client()
        self.assertEqual(anon.get(self.owner.profile_photo_url).status_code, 302)
        self.assertEqual(anon.get(self.owner.cv_url).status_code, 302)

        def _get_as(u, url):
            c = Client()
            c.force_login(u)
            resp = c.get(url)
            if hasattr(resp, 'close'):
                resp.close()
            return resp.status_code

        # Avatar: authenticated users can display it
        self.assertEqual(_get_as(self.peer, self.owner.profile_photo_url), 200)

        # Shared CV & shared doc: owner, chairman, dg_eval, same-univ president, same-college dean -> 200
        for allowed_u in (self.owner, self.chairman, self.dg_eval, self.pres_a, self.dean_a, self.sysadmin):
            self.assertEqual(_get_as(allowed_u, self.owner.cv_url), 200, f"Expected 200 for {allowed_u.username} on CV")
            self.assertEqual(_get_as(allowed_u, doc_shared.file.url), 200, f"Expected 200 for {allowed_u.username} on shared doc")

        # Shared CV & shared doc: peer, other-univ president, media director -> 403
        for denied_u in (self.peer, self.pres_b, self.media_dir):
            self.assertEqual(_get_as(denied_u, self.owner.cv_url), 403, f"Expected 403 for {denied_u.username} on CV")
            self.assertEqual(_get_as(denied_u, doc_shared.file.url), 403, f"Expected 403 for {denied_u.username} on shared doc")

        # PRIVATE document: ONLY owner & sysadmin -> 200; EVEN chairman / pres_a / dg_eval -> 403
        self.assertEqual(_get_as(self.owner, doc_private.file.url), 200)
        self.assertEqual(_get_as(self.sysadmin, doc_private.file.url), 200)
        for denied_priv in (self.chairman, self.dg_eval, self.pres_a, self.dean_a, self.peer, self.media_dir):
            self.assertEqual(_get_as(denied_priv, doc_private.file.url), 403, f"Expected 403 for {denied_priv.username} on PRIVATE doc")
