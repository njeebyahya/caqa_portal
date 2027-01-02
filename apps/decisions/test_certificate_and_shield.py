import io
from datetime import timedelta

from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone
from PIL import Image

from apps.accounts.models import User, SystemConfiguration
from apps.institutions.models import Institution, College, AcademicProgram
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import AccreditationApplication, ApplicationStatus
from apps.decisions.models import (
    CouncilMeeting,
    AccreditationDecision,
    AccreditationCertificate,
)
from apps.decisions.tier_utils import OFFICIAL_GUIDE_TIERS


def _make_png_bytes(color=(14, 86, 168, 255), size=(64, 64)) -> bytes:
    img = Image.new('RGBA', size, color)
    buf = io.BytesIO()
    img.save(buf, format='PNG')
    return buf.getvalue()


class BilingualCertificateAndShieldTests(TestCase):
    def setUp(self):
        self.chairman = User.objects.create_user(
            username='cert_test_chairman',
            password='TestPassword123!',
            first_name='أ.د. أحمد غالب',
            last_name='الحبوب',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.inst = Institution.objects.create(
            name='جامعة العلوم والتكنولوجيا',
            name_en='University of Science and Technology',
            code='UST-CERT-01',
            governorate='صنعاء',
            city='صنعاء',
            official_email='info@ust-test.edu.ye',
            official_phone='01400000',
            president_name='أ.د. رئيس الجامعة',
        )
        self.college = College.objects.create(institution=self.inst, name='كلية الصيدلة')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='بكالوريوس الصيدلة',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )
        self.meeting = CouncilMeeting.objects.create(
            meeting_number='جلسة اختبار الشهادات (1)',
            meeting_date=timezone.now().date(),
            location='مقر المجلس — صنعاء',
            chairperson_name='أ.د. أحمد غالب الحبوب',
            meeting_agenda='اعتماد الشهادات',
        )

    def _create_cert(self, idx, tier, published=True, status='ACTIVE', programmatic=True):
        app = AccreditationApplication.objects.create(
            application_number=f'CAQA-TEST-CERT-{idx}',
            track=AccreditationTrackType.PROGRAMMATIC if programmatic else AccreditationTrackType.INSTITUTIONAL,
            institution=self.inst,
            college=self.college if programmatic else None,
            program=self.program if programmatic else None,
            applicant_user=self.chairman,
            status=ApplicationStatus.CERTIFICATE_ISSUED,
        )
        today = timezone.now().date()
        is_cond = tier in ('SILVER', 'BRONZE')
        years = 7 if tier in ('DIAMOND', 'GOLD') else (4 if tier == 'SILVER' else 2)
        dec = AccreditationDecision.objects.create(
            application=app,
            meeting=self.meeting,
            decree_number=f'قرار رقم ({idx}) لسنة 2026',
            decision_type=(
                AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION
                if is_cond
                else AccreditationDecision.DecisionType.FULL_ACCREDITATION
            ),
            accreditation_tier=tier,
            validity_years=years,
            decision_date=today,
            start_date=today,
            expiry_date=today + timedelta(days=365 * years),
        )
        return AccreditationCertificate.objects.create(
            decision=dec,
            national_registry_code=f'CAQA-YE-TEST-{idx:05d}',
            issue_date=today,
            status=status,
            is_published_in_registry=published,
            chairman_signed_by=self.chairman,
        )

    def test_all_four_tiers_render_certificate_shield_and_pdf(self):
        c = Client()
        c.force_login(self.chairman)

        for idx, tier in enumerate(OFFICIAL_GUIDE_TIERS, start=1):
            cert = self._create_cert(idx, tier=tier, published=True, programmatic=(idx % 2 == 1))

            r_cert = c.get(reverse('decisions:certificate_detail', kwargs={'pk': cert.pk}))
            self.assertEqual(r_cert.status_code, 200)
            html = r_cert.content.decode('utf-8')
            self.assertIn(f'data-cert-tier="{tier}"', html)
            self.assertIn('Accreditation Certificate', html)
            self.assertIn('شهادة اعتماد', html)
            self.assertIn(cert.national_registry_code, html)

            r_shield = c.get(reverse('decisions:certificate_shield', kwargs={'pk': cert.pk}))
            self.assertEqual(r_shield.status_code, 200)
            sh_html = r_shield.content.decode('utf-8')
            self.assertIn(f'data-shield-tier="{tier}"', sh_html)
            self.assertIn('Council for Accreditation &amp; Quality Assurance', sh_html)

            r_pdf = c.get(reverse('decisions:certificate_pdf_export', kwargs={'pk': cert.pk}))
            self.assertEqual(r_pdf.status_code, 200)
            self.assertTrue(r_pdf.content.startswith(b'%PDF-'))

    def test_revoked_and_unpublished_rbac_guards(self):
        revoked_cert = self._create_cert(
            10, tier='GOLD', published=True, status=AccreditationCertificate.CertificateStatus.REVOKED
        )
        unpub_cert = self._create_cert(11, tier='SILVER', published=False)

        c = Client()
        c.force_login(self.chairman)
        r_rev = c.get(reverse('decisions:certificate_detail', kwargs={'pk': revoked_cert.pk}))
        self.assertEqual(r_rev.status_code, 200)
        self.assertIn('REVOKED', r_rev.content.decode('utf-8'))

        # Anonymous cannot open unpublished shield or PDF
        anon = Client()
        self.assertEqual(
            anon.get(reverse('decisions:verify_certificate_shield_public', kwargs={'uuid': unpub_cert.certificate_uuid})).status_code,
            403,
        )
        self.assertEqual(
            anon.get(reverse('decisions:verify_certificate_pdf_public', kwargs={'uuid': unpub_cert.certificate_uuid})).status_code,
            403,
        )
        # Published shield is publicly viewable
        self.assertEqual(
            anon.get(reverse('decisions:verify_certificate_shield_public', kwargs={'uuid': revoked_cert.certificate_uuid})).status_code,
            200,
        )

    def test_branding_hub_png_assets_upload_and_certificate_rendering(self):
        cert = self._create_cert(20, tier='GOLD', published=True)
        c = Client()
        c.force_login(self.chairman)

        for scope in ('REPUBLIC_EMBLEM', 'COUNCIL_STAMP', 'CHAIRMAN_SIGNATURE'):
            png_file = SimpleUploadedFile(f'{scope.lower()}.png', _make_png_bytes(), content_type='image/png')
            resp = c.post(reverse('accounts:save_entity_logo'), {
                'entity_scope': scope,
                'entity_id': '0',
                'logo_mode': 'UPLOAD',
                'logo_file': png_file,
            })
            self.assertEqual(resp.status_code, 302)

        # Save English Chairman name
        resp_en = c.post(reverse('accounts:save_entity_logo'), {
            'entity_scope': 'CHAIRMAN_SIGNATURE',
            'entity_id': '0',
            'logo_mode': 'META_ONLY',
            'chairman_name_en': 'Prof. Ahmed Ghaleb Al-Haboob',
        })
        self.assertEqual(resp_en.status_code, 302)

        cfg = SystemConfiguration.get_solo()
        self.assertTrue(bool(cfg.republic_emblem_url))
        self.assertTrue(bool(cfg.official_council_stamp_url))
        self.assertTrue(bool(cfg.official_chairman_signature_url))
        self.assertEqual(cfg.chairman_name_en, 'Prof. Ahmed Ghaleb Al-Haboob')

        # Certificate HTML & PDF render uploaded PNGs cleanly
        r_cert = c.get(reverse('decisions:certificate_detail', kwargs={'pk': cert.pk}))
        html = r_cert.content.decode('utf-8')
        self.assertIn(cfg.republic_emblem_url, html)
        self.assertIn(cfg.official_council_stamp_url, html)
        self.assertIn(cfg.official_chairman_signature_url, html)
        self.assertIn('Prof. Ahmed Ghaleb Al-Haboob', html)

        r_pdf = c.get(reverse('decisions:certificate_pdf_export', kwargs={'pk': cert.pk}))
        self.assertEqual(r_pdf.status_code, 200)
        self.assertTrue(r_pdf.content.startswith(b'%PDF-'))

        # Clean up uploaded test files
        for scope in ('REPUBLIC_EMBLEM', 'COUNCIL_STAMP', 'CHAIRMAN_SIGNATURE'):
            c.post(reverse('accounts:delete_entity_logo'), {'entity_scope': scope, 'entity_id': '0'})
