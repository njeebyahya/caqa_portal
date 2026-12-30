from decimal import Decimal
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accreditation.models import AccreditationApplication, ApplicationStatus, StageChoices
from apps.institutions.models import Institution
from apps.standards.models import (
    AcademicSector,
    AccreditationTrackType,
    StandardIndicator,
    StandardVersion,
)


class OfficialCAQAStandardsAlignmentTests(TestCase):
    """التحقق الكامل من تطابق النظام مع وثيقة الاعتماد المؤسسي (يناير 2022) ووثيقة الاعتماد البرامجي (يناير 2021)."""

    def setUp(self):
        call_command('seed_official_caqa_standards', quiet=True)
        # اختبار إعادة التشغيل الآمنة (Idempotency)
        call_command('seed_official_caqa_standards', quiet=True)
        self.client = Client()

    def test_institutional_2022_exact_9_categories_30_substandards_155_indicators(self):
        v = StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL)
        self.assertIsNotNone(v)
        self.assertEqual(v.version_number, '2022.1')
        self.assertEqual(v.status, StandardVersion.VersionStatus.ACTIVE)
        self.assertEqual(v.total_weight, Decimal('100.00'))
        self.assertTrue(v.is_weight_balanced)

        cats = list(v.categories.order_by('order'))
        self.assertEqual(len(cats), 9)
        self.assertEqual([c.title for c in cats], [
            'التخطيط الاستراتيجي',
            'القيادة والحوكمة',
            'البرامج الأكاديمية',
            'الطلبة',
            'الموارد البشرية',
            'الموارد المالية والبنية التحتية',
            'البحث العلمي',
            'الشراكة والخدمة المجتمعية',
            'ضمان الجودة والتحسين المستمر',
        ])

        inds = StandardIndicator.objects.filter(category__version=v)
        self.assertEqual(inds.count(), 155)
        distinct_subs = set(inds.values_list('category__code', 'sub_standard_code'))
        self.assertEqual(len(distinct_subs), 30)

    def test_programmatic_2021_exact_8_categories_42_substandards_135_indicators_and_sectors(self):
        v = StandardVersion.resolve_active_for(AccreditationTrackType.PROGRAMMATIC)
        self.assertIsNotNone(v)
        self.assertEqual(v.version_number, '2021.1')
        self.assertEqual(v.status, StandardVersion.VersionStatus.ACTIVE)
        self.assertEqual(v.total_weight, Decimal('100.00'))
        self.assertTrue(v.is_weight_balanced)

        cats = list(v.categories.order_by('order'))
        self.assertEqual(len(cats), 8)
        self.assertEqual([c.title for c in cats], [
            'رسالة البرنامج وأهدافه ومخرجات التعلم',
            'البرنامج الأكاديمي والمقررات الدراسية',
            'إدارة البرنامج الأكاديمي',
            'أعضاء هيئة التدريس',
            'الطلبة',
            'مرافق ومنشآت البرنامج الأكاديمي',
            'موارد البرنامج الأكاديمي المالية',
            'ضمان الجودة والتحسين المستمر',
        ])

        inds = StandardIndicator.objects.filter(category__version=v)
        self.assertEqual(inds.count(), 135)
        distinct_subs = set(inds.values_list('category__code', 'sub_standard_code'))
        self.assertEqual(len(distinct_subs), 42)

        # التحقق من ربط المعايير التخصصية الاختيارية بقطاعاتها الصحيحة
        self.assertEqual(inds.filter(sub_standard_code='4-6', applicable_sector=AcademicSector.ENGINEERING_TECH).count(), 1)
        self.assertEqual(inds.filter(sub_standard_code='9-6', applicable_sector=AcademicSector.BASIC_SCIENCES).count(), 4)
        self.assertEqual(inds.filter(sub_standard_code='10-6', applicable_sector=AcademicSector.MEDICAL_HEALTH).count(), 4)

    def test_public_guide_and_phase2_workspace_render_substandards_200(self):
        r_inst = self.client.get(reverse('standards:guide') + '?track=INSTITUTIONAL')
        self.assertEqual(r_inst.status_code, 200)
        html_inst = r_inst.content.decode('utf-8')
        self.assertIn('2022.1', html_inst)
        self.assertIn('155 مؤشراً', html_inst)
        self.assertIn('المعيار الفرعي: التوجهات الاستراتيجية', html_inst)

        r_prog = self.client.get(reverse('standards:guide') + '?track=PROGRAMMATIC')
        self.assertEqual(r_prog.status_code, 200)
        html_prog = r_prog.content.decode('utf-8')
        self.assertIn('2021.1', html_prog)
        self.assertIn('135 مؤشراً', html_prog)
        self.assertIn('مرافق ومنشآت البرنامج الأكاديمي', html_prog)

        # اختبار عرض المعايير الفرعية داخل مساحة التقييم الذاتي (المرحلة 2)
        inst = Institution.objects.create(
            name='جامعة اختبار المعايير الرسمية',
            code='STD-OFF-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        qo = User.objects.create_user(
            username='std_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        app = AccreditationApplication.objects.create(
            application_number='CAQA-STD-2026-01',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=inst,
            applicant_user=qo,
            standard_version=StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL),
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
            installment_1_cleared=True,
        )
        self.client.force_login(qo)
        r_p2 = self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[app.pk]))
        self.assertEqual(r_p2.status_code, 200)
        html_p2 = r_p2.content.decode('utf-8')
        self.assertIn('المعيار الفرعي: التوجهات الاستراتيجية', html_p2)
        self.assertIn('ضمان الجودة والتحسين المستمر', html_p2)

    def test_medical_2022_8_categories_22_substandards_and_criticality_levels(self):
        v = StandardVersion.resolve_active_for(AccreditationTrackType.MEDICAL_PROGRAMMATIC, AcademicSector.MEDICAL_HEALTH)
        self.assertIsNotNone(v)
        self.assertEqual(v.version_number, '2022.2')
        self.assertEqual(v.status, StandardVersion.VersionStatus.ACTIVE)
        self.assertEqual(v.total_weight, Decimal('100.00'))
        cats = list(v.categories.order_by('order'))
        self.assertEqual(len(cats), 8)
        inds = StandardIndicator.objects.filter(category__version=v)
        distinct_subs = set(inds.values_list('category__code', 'sub_standard_code'))
        self.assertEqual(len(distinct_subs), 22)
        self.assertGreater(inds.filter(criticality_level=StandardIndicator.CriticalityLevel.VERY_CRITICAL).count(), 0)
        self.assertGreater(inds.filter(criticality_level=StandardIndicator.CriticalityLevel.CRITICAL).count(), 0)

        r_med = self.client.get(reverse('standards:guide') + '?track=MEDICAL_PROGRAMMATIC')
        self.assertEqual(r_med.status_code, 200)
        html_med = r_med.content.decode('utf-8')
        self.assertIn('2022.2', html_med)
        self.assertIn('حرج جداً', html_med)

    def test_official_2022_tier_scale_7_4_2_years_and_1year_denial_cooldown(self):
        from datetime import timedelta
        from django.utils import timezone
        from apps.decisions.models import AccreditationDecision, CouncilMeeting
        from apps.decisions.tier_utils import (
            classify_score_to_official_tier,
            get_official_validity_and_decision,
        )

        # سلم الدرجات والمدد والعتبات وفق ص 62-63
        self.assertEqual(classify_score_to_official_tier(90), ('DIAMOND', 'FULL_ACCREDITATION', 7))
        self.assertEqual(classify_score_to_official_tier(75), ('GOLD', 'FULL_ACCREDITATION', 7))
        self.assertEqual(classify_score_to_official_tier(60), ('SILVER', 'CONDITIONAL_ACCREDITATION', 4))
        self.assertEqual(classify_score_to_official_tier(45), ('BRONZE', 'CONDITIONAL_ACCREDITATION', 2))
        self.assertEqual(classify_score_to_official_tier(35), ('', 'DENIED', 0))

        self.assertEqual(get_official_validity_and_decision('DIAMOND'), ('FULL_ACCREDITATION', 7))
        self.assertEqual(get_official_validity_and_decision('GOLD'), ('FULL_ACCREDITATION', 7))
        self.assertEqual(get_official_validity_and_decision('SILVER'), ('CONDITIONAL_ACCREDITATION', 4))
        self.assertEqual(get_official_validity_and_decision('BRONZE'), ('CONDITIONAL_ACCREDITATION', 2))

        # اختبار قفل حظر إعادة التقدم عاماً كاملاً بعد الرفض (ص 63)
        inst = Institution.objects.create(
            name='جامعة اختبار حظر العام',
            code='COOL-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        qo = User.objects.create_user(
            username='cool_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        app = AccreditationApplication.objects.create(
            application_number='CAQA-COOL-2026-01',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=inst,
            applicant_user=qo,
            current_stage=StageChoices.STAGE_6,
            status=ApplicationStatus.DENIED,
        )
        today = timezone.localdate()
        mtg = CouncilMeeting.objects.create(
            meeting_number='MTG-COOL-1',
            meeting_date=today,
            chairperson_name='رئيس المجلس',
            meeting_agenda='جدول اختباري',
        )
        AccreditationDecision.objects.create(
            meeting=mtg,
            application=app,
            decision_type=AccreditationDecision.DecisionType.DENIED,
            decree_number='DEC-COOL-01',
            decision_date=today,
            validity_years=0,
            legal_justifications='عجز شديد',
            deficit_severity=AccreditationDecision.DeficitSeverity.SEVERE,
            reapplication_blocked_until=today + timedelta(days=365),
        )
        self.client.force_login(qo)
        resp = self.client.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'academic_year': '2026/2027',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(AccreditationApplication.objects.filter(institution=inst).count(), 1)

    def test_stage1_exact_official_weights_max_scores_evidences_and_std6_redistribution(self):
        from apps.standards.models import StandardRequiredEvidence
        from apps.standards.scoring_engine import (
            compute_application_weighted_scores,
            get_effective_indicator_max_scores,
        )

        # 1) أوزان الاعتماد المؤسسي الرسمية (10/10/10/10/14/18/9/9/10 = 100%) + 299 شاهداً مرجعياً مرقماً
        v_inst = StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL)
        inst_weights = [c.weight_percentage for c in v_inst.categories.order_by('order')]
        self.assertEqual(inst_weights, [
            Decimal('10.00'), Decimal('10.00'), Decimal('10.00'), Decimal('10.00'),
            Decimal('14.00'), Decimal('18.00'), Decimal('9.00'), Decimal('9.00'), Decimal('10.00'),
        ])
        self.assertEqual(
            StandardIndicator.objects.get(category__version=v_inst, code='1-2-1').max_score,
            Decimal('15.00'),
        )
        self.assertEqual(
            StandardIndicator.objects.get(category__version=v_inst, code='2-4-2').max_score,
            Decimal('5.00'),
        )
        inst_evs = StandardRequiredEvidence.objects.filter(category__version=v_inst)
        self.assertEqual(inst_evs.count(), 305)
        self.assertEqual(inst_evs.filter(is_foundational=True).count(), 6)
        self.assertEqual(inst_evs.filter(is_foundational=False).count(), 299)
        self.assertEqual(inst_evs.get(attachment_number=1).indicator_code, '1-1-1')
        self.assertEqual(inst_evs.get(attachment_number=300).indicator_code, '6-2-9')

        # 2) أوزان الاعتماد البرامجي الرسمية (12/16/10/20/10/12/8/12 = 100%) + 187 شاهداً مرجعياً
        v_prog = StandardVersion.resolve_active_for(AccreditationTrackType.PROGRAMMATIC)
        prog_weights = [c.weight_percentage for c in v_prog.categories.order_by('order')]
        self.assertEqual(prog_weights, [
            Decimal('12.00'), Decimal('16.00'), Decimal('10.00'), Decimal('20.00'),
            Decimal('10.00'), Decimal('12.00'), Decimal('8.00'), Decimal('12.00'),
        ])
        self.assertEqual(
            StandardIndicator.objects.get(category__version=v_prog, code='1.1.1').max_score,
            Decimal('20.00'),
        )
        self.assertEqual(
            StandardIndicator.objects.get(category__version=v_prog, code='1.13.6').max_score,
            Decimal('1.50'),
        )
        prog_evs = StandardRequiredEvidence.objects.filter(category__version=v_prog)
        self.assertEqual(prog_evs.count(), 187)

        # 3) اختبار قاعدة إعادة توزيع المعيار السادس البرامجي
        cat6 = v_prog.categories.get(code='PROG-2021-06')
        eff_eng = get_effective_indicator_max_scores(cat6, academic_sector=AcademicSector.ENGINEERING_TECH, has_labs=True)
        self.assertEqual(sum(eff_eng.values(), Decimal('0.00')), Decimal('100.00'))

        eff_hum = get_effective_indicator_max_scores(cat6, academic_sector=AcademicSector.HUMANITIES_ADMIN, has_labs=True)
        self.assertEqual(sum(eff_hum.values(), Decimal('0.00')), Decimal('100.00'))
        cls_ids = list(cat6.indicators.filter(sub_standard_code='2-6').values_list('id', flat=True))
        self.assertEqual(sum((eff_hum[i] for i in cls_ids), Decimal('0.00')), Decimal('35.00'))

        eff_no_labs = get_effective_indicator_max_scores(cat6, academic_sector=AcademicSector.HUMANITIES_ADMIN, has_labs=False)
        self.assertEqual(sum(eff_no_labs.values(), Decimal('0.00')), Decimal('100.00'))
        lab_ids = set(cat6.indicators.filter(sub_standard_code='3-6').values_list('id', flat=True))
        self.assertFalse(any(lid in eff_no_labs for lid in lab_ids))

        # 4) اختبار محرك الحساب الموزون الكامل مع الدرجات الرسمية
        inst = Institution.objects.create(
            name='جامعة اختبار المحرك الموزون',
            code='SCOR-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        qo = User.objects.create_user(
            username='scor_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        app = AccreditationApplication.objects.create(
            application_number='CAQA-SCOR-2026-01',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=inst,
            applicant_user=qo,
            standard_version=v_inst,
            current_stage=StageChoices.STAGE_4,
            status=ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
            installment_1_cleared=True,
        )
        res = compute_application_weighted_scores(app)
        self.assertEqual(len(res['categories']), 9)
        self.assertEqual(res['total_applicable_indicators'], 155)
        self.assertEqual(res['grand_weighted_score'], Decimal('0.00'))
        self.assertEqual(res['decision_type'], 'DENIED')
