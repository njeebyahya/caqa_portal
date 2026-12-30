from datetime import timedelta
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import SystemConfiguration, User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    InitialReadinessCheck,
    SelfStudyReport,
    StageChoices,
)
from apps.accreditation.readiness_2024_schema import (
    INSTITUTIONAL_ATTACHMENT_TO_INDICATOR,
    READINESS_FOUNDATIONAL_6_ITEMS,
    READINESS_LEGAL_3_ITEMS,
    READINESS_SSR_18_ITEMS,
)
from apps.institutions.models import College, Institution
from apps.site_visits.models import AccreditationVisitRecord
from apps.standards.models import (
    AccreditationTrackType,
    StandardRequiredEvidence,
    StandardVersion,
)


class ReadinessVerification2024Tests(TestCase):
    """اختبارات نموذج ولجنة التحقق الميداني من الجاهزية (أكتوبر 2024م) + الترويسة 2024 + الاعتماد المؤسسي للكلية."""

    def setUp(self):
        from apps.accounts.permissions import seed_default_permissions
        seed_default_permissions()
        call_command('seed_official_caqa_standards', quiet=True)
        self.client = Client()

        self.inst = Institution.objects.create(
            name='جامعة صنعاء الاختبارية',
            code='SU-2024-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(institution=self.inst, name='كلية الحاسوب')

        self.qo = User.objects.create_user(
            username='r24_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='r24_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.admin = User.objects.create_user(
            username='r24_admin', password='password123',
            role=User.Roles.ADMIN, is_staff=True, is_superuser=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

    def test_299_attachments_mapped_to_indicators_and_6_foundational_items_seeded(self):
        self.assertEqual(len(INSTITUTIONAL_ATTACHMENT_TO_INDICATOR), 299)
        self.assertNotIn(110, INSTITUTIONAL_ATTACHMENT_TO_INDICATOR)
        v_inst = StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL)
        evs = StandardRequiredEvidence.objects.filter(category__version=v_inst)
        self.assertEqual(evs.filter(is_foundational=True).count(), 6)
        self.assertEqual(evs.filter(is_foundational=False).count(), 299)
        self.assertEqual(evs.filter(is_foundational=False, indicator_code='').count(), 0)
        self.assertEqual(evs.get(code='ATT-001').indicator_code, '1-1-1')
        self.assertEqual(evs.get(code='ATT-111').indicator_code, '4-4-3')
        self.assertEqual(evs.get(code='ATT-300').indicator_code, '6-2-9')

    def test_college_level_institutional_accreditation_and_2024_readiness_form_6m_reverify(self):
        # 1) التقدم بطلب اعتماد مؤسسي على مستوى كلية (كلية الحاسوب / جامعة صنعاء)
        self.client.force_login(self.qo)
        r_create = self.client.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'college': str(self.college.id),
            'academic_year': '2024/2025',
        })
        self.assertEqual(r_create.status_code, 302)
        app = AccreditationApplication.objects.get(institution=self.inst, college=self.college)
        self.assertEqual(app.track, AccreditationTrackType.INSTITUTIONAL)

        # نقل الطلب للمرحلة 3 (فحص الجاهزية)
        app.current_stage = StageChoices.STAGE_3
        app.status = ApplicationStatus.INITIAL_READINESS_CHECK
        app.installment_1_cleared = True
        app.save()
        ssr, _ = SelfStudyReport.objects.update_or_create(
            application=app,
            defaults={
                'executive_summary': 'ملخص دراسة التقييم الذاتي لكلية الحاسوب',
                'internal_committee_names': 'لجنة الجودة بالكلية',
                'is_locked': True,
            },
        )

        # 2) تعبئة نموذج ولجنة التحقق الميداني (أكتوبر 2024م) مع قرار التأجيل ≤ 6 أشهر وزيارة تحقق ثانية
        self.client.force_login(self.dg_acc)
        visit_dt = timezone.localdate().isoformat()
        post_data = {
            'docs_complete': '1',
            'standards_formally_linked': '1',
            'attachments_verified': '1',
            'result': InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
            'report_summary': 'تقرير لجنة التحقق الميداني لكلية الحاسوب — جامعة صنعاء.',
            'deficiency_notes': 'استكمال غرفة الأدلة وبعض مرفقات المعيار السادس قبل الزيارة الثانية.',
            'readiness_visit_date': visit_dt,
            'ssr_progress_stage': '4',
            'committee_chair_name': 'أ.د. نعمان فيروز',
            'committee_member_1_name': 'د. عبد العزيز المقدشي',
            'committee_member_2_name': 'د. حسين الحنش',
        }
        for f_code, _, _, _ in READINESS_FOUNDATIONAL_6_ITEMS:
            post_data[f'found_{f_code}'] = 'AVAILABLE'
        for l_key, _ in READINESS_LEGAL_3_ITEMS:
            post_data[f'legal_{l_key}'] = 'AVAILABLE'
        for s_key, _ in READINESS_SSR_18_ITEMS:
            post_data[f'ssr18_{s_key}'] = 'PARTIALLY_AVAILABLE'

        r_chk = self.client.post(reverse('accreditation:phase3_initial_readiness_check', args=[app.pk]), post_data)
        self.assertEqual(r_chk.status_code, 302)

        chk = InitialReadinessCheck.objects.get(application=app)
        self.assertEqual(chk.result, InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY)
        self.assertEqual(chk.reverify_until_date, timezone.localdate() + timedelta(days=180))
        self.assertEqual(chk.committee_chair_name, 'أ.د. نعمان فيروز')
        self.assertEqual(len(chk.committee_members_list), 3)
        self.assertEqual(len(chk.legal_status_checklist), 3)
        self.assertEqual(len(chk.ssr_readiness_18_items), 18)
        self.assertEqual(len(chk.foundational_attachments_check), 6)

        # فتح قفل الدراسة الذاتية وإعادتها للاستكمال + قيد زيارة التحقق تلقائياً بسجل الزيارات الـ 7
        ssr.refresh_from_db()
        app.refresh_from_db()
        self.assertFalse(ssr.is_locked)
        self.assertEqual(app.status, ApplicationStatus.READINESS_DEFICIENCY_RETURNED)
        self.assertTrue(
            AccreditationVisitRecord.objects.filter(
                application=app,
                visit_type=AccreditationVisitRecord.OfficialVisitType.VERIFICATION_TEAM,
            ).exists()
        )

    def test_2024_official_header_defaults_and_sysadmin_editability(self):
        cfg = SystemConfiguration.get_solo()
        self.assertEqual(cfg.ministry_name_ar, 'وزارة التربية والتعليم والبحث العلمي')
        self.assertIn('مجلس الاعتماد الأكاديمي وضمان جودة التعليم', cfg.portal_name_ar)

        self.client.force_login(self.admin)
        r = self.client.post(reverse('accounts:sysadmin_settings'), {
            'ministry_name_ar': 'وزارة التربية والتعليم والبحث العلمي — اليمن',
            'ministry_name_en': 'Ministry of Education & Scientific Research',
            'portal_name_ar': 'مجلس الاعتماد الأكاديمي وضمان جودة التعليم',
            'portal_name_en': 'CAQA Yemen',
            'contact_email': 'info@caqa-yemen.gov.ye',
            'contact_phone': '+967-1-234567',
            'default_language': 'ar',
            'date_format': 'Y-m-d H:i',
            'timezone_name': 'Asia/Aden',
            'pagination_size': '25',
            'smtp_host': 'smtp.caqa-yemen.gov.ye',
            'smtp_port': '587',
            'sender_name': 'CAQA',
            'sender_email': 'noreply@caqa-yemen.gov.ye',
            'max_upload_size_mb': '25',
            'allowed_extensions': 'pdf,docx,jpg,png',
            'allowed_mime_types': 'application/pdf',
            'session_timeout_minutes': '60',
            'max_login_attempts': '5',
            'account_lockout_minutes': '30',
        })
        self.assertEqual(r.status_code, 302)
        cfg.refresh_from_db()
        self.assertEqual(cfg.ministry_name_ar, 'وزارة التربية والتعليم والبحث العلمي — اليمن')
