from decimal import Decimal
from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    ConflictOfInterestDeclaration,
    ExternalPanelProposal,
    IndicatorEvaluationScore,
    InitialReadinessCheck,
    ReviewTeam,
    ReviewTeamMember,
    SelfStudyEvidenceChecklistItem,
    SelfStudyReport,
    StageChoices,
    StandardCategoryEvaluationSummary,
)
from apps.institutions.models import Institution
from apps.standards.models import (
    AccreditationTrackType,
    StandardIndicator,
    StandardRequiredEvidence,
    StandardVersion,
)
from apps.standards.scoring_engine import compute_application_weighted_scores


class SSRGuidesStage3Tests(TestCase):
    """
    اختبارات المرحلة 3:
    1. ضابط ≥ 5 مقيمين خارجيين للاعتماد المؤسسي (دليل مارس 2022 ص13).
    2. تقييم المؤشرات بالدرجة المستحقة الرقمية وأدوات التحقق الأربع (وثائق/ملاحظة/مقابلة فردية/جماعية).
    3. مطابقة الشواهد المرجعية الرسمية (مطابق ✓ / غير مطابق ✗).
    4. خلاصة كل معيار رئيسي + جدول النتائج الموزون في المرحلتين 4–5 والملف الجامع المرحلة 6.
    """

    def setUp(self):
        call_command('seed_official_caqa_standards', quiet=True)
        self.client = Client()

        self.inst = Institution.objects.create(
            name='جامعة اختبار المرحلة الثالثة للأدلة',
            code='SSR-STG3-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.qo = User.objects.create_user(
            username='ssr3_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='ssr3_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chair = User.objects.create_user(
            username='ssr3_chair', password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.reviewers = [
            User.objects.create_user(
                username=f'ssr3_rev_{i}', password='password123',
                role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
                approval_status=User.ApprovalStatus.APPROVED, is_active=True,
            )
            for i in range(1, 6)
        ]
        self.v_inst = StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL)

    def test_institutional_panel_requires_at_least_five_reviewers(self):
        app = AccreditationApplication.objects.create(
            application_number='CAQA-SSR3-MIN5',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.inst,
            applicant_user=self.qo,
            standard_version=self.v_inst,
            current_stage=StageChoices.STAGE_3,
            status=ApplicationStatus.INITIAL_READINESS_CHECK,
            installment_1_cleared=True,
        )
        InitialReadinessCheck.objects.create(
            application=app, checked_by=self.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.READY,
            report_summary='جاهز',
        )
        self.client.force_login(self.dg_acc)

        # اقتراح 4 مقيمين فقط (رئيس + 3 أعضاء) -> يجب رفضه في الاعتماد المؤسسي!
        self.client.post(reverse('accreditation:phase3_propose_panel', args=[app.pk]), {
            'chair_user_id': self.reviewers[0].pk,
            'member_user_ids': [self.reviewers[1].pk, self.reviewers[2].pk, self.reviewers[3].pk],
            'chair_experience_years': 8,
            'members_min_experience_years': 5,
            'chair_public_leadership': '1',
        })
        self.assertFalse(ExternalPanelProposal.objects.filter(application=app).exists())

        # اقتراح 5 مقيمين (رئيس + 4 أعضاء) -> يُقبل بنجاح!
        self.client.post(reverse('accreditation:phase3_propose_panel', args=[app.pk]), {
            'chair_user_id': self.reviewers[0].pk,
            'member_user_ids': [u.pk for u in self.reviewers[1:5]],
            'chair_experience_years': 8,
            'members_min_experience_years': 5,
            'chair_public_leadership': '1',
        })
        proposal = ExternalPanelProposal.objects.get(application=app)
        self.assertEqual(proposal.proposed_members.count(), 5)

    def test_external_4tools_scoring_evidence_match_category_summary_and_phase6_weighted_table(self):
        app = AccreditationApplication.objects.create(
            application_number='CAQA-SSR3-EVAL',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.inst,
            applicant_user=self.qo,
            standard_version=self.v_inst,
            current_stage=StageChoices.STAGE_4,
            status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
            installment_1_cleared=True,
        )
        SelfStudyReport.objects.create(
            application=app,
            executive_summary='ملخص تجريبي',
            internal_committee_names='لجنة الجودة',
            is_locked=True,
        )
        team = ReviewTeam.objects.create(
            application=app,
            chairperson=self.reviewers[0],
            formation_date=timezone.localdate(),
            dossier_dispatched_to_team=True,
        )
        for u in self.reviewers[1:]:
            ReviewTeamMember.objects.create(team=team, user=u, conflict_of_interest_signed=True)
        ConflictOfInterestDeclaration.objects.create(
            application=app, reviewer=self.reviewers[0], is_conflict_acknowledged=False,
        )

        # 1) منع غير عضو الفريق من التقييم (403)
        self.client.force_login(self.qo)
        ind_first = StandardIndicator.objects.get(category__version=self.v_inst, code='1-1-1')
        r_forbid = self.client.post(
            reverse('accreditation:phase4_save_indicator_eval', args=[app.pk]),
            {'indicator_id': ind_first.id, 'awarded_score': '10'},
        )
        self.assertEqual(r_forbid.status_code, 403)

        # 2) تقييم جميع مؤشرات المعيار الأول بدرجات كاملة (100% للمعيار 1 -> وزن 10% -> 10.00 موزون) مع أدوات التحقق الأربع
        self.client.force_login(self.reviewers[0])
        cat1 = self.v_inst.categories.get(code='INST-2022-01')
        for ind in cat1.indicators.all():
            resp = self.client.post(
                reverse('accreditation:phase4_save_indicator_eval', args=[app.pk]),
                {
                    'indicator_id': ind.id,
                    'awarded_score': str(ind.max_score),
                    'source_document_review': '1',
                    'source_observation': '1',
                    'source_individual_interview': '1',
                    'source_group_interview': '1',
                    'attachment_ref': 'مرفق رقم (1)',
                    'evidence_verification_notes': 'تم التحقق الميداني والمكتبي بالكامل.',
                },
            )
            self.assertEqual(resp.status_code, 302)

        sc1 = IndicatorEvaluationScore.objects.get(application=app, indicator=ind_first, evaluator=self.reviewers[0])
        self.assertEqual(sc1.awarded_score, Decimal('10.00'))
        self.assertTrue(sc1.source_document_review)
        self.assertTrue(sc1.source_observation)
        self.assertTrue(sc1.source_individual_interview)
        self.assertTrue(sc1.source_group_interview)
        self.assertEqual(sc1.attachment_ref, 'مرفق رقم (1)')

        # التحقق من رفض درجة تتجاوز الدرجة العظمى للمؤشر
        self.client.post(
            reverse('accreditation:phase4_save_indicator_eval', args=[app.pk]),
            {'indicator_id': ind_first.id, 'awarded_score': '99'},
        )
        sc1.refresh_from_db()
        self.assertEqual(sc1.awarded_score, Decimal('10.00'))

        # 3) مطابقة شاهد مرجعي مرقّم (ATT-001 -> مطابق ✓)
        att1 = StandardRequiredEvidence.objects.get(category=cat1, code='ATT-001')
        r_match = self.client.post(
            reverse('accreditation:phase4_verify_checklist', args=[app.pk]),
            {
                'required_evidence_id': att1.id,
                'reviewer_match': SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED,
                'reviewer_notes': 'الوثيقة مطابقة للأصل المعتمد.',
            },
        )
        self.assertEqual(r_match.status_code, 302)
        chk = SelfStudyEvidenceChecklistItem.objects.get(application=app, required_evidence=att1)
        self.assertEqual(chk.reviewer_match, SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED)
        self.assertEqual(chk.verified_by, self.reviewers[0])

        # 4) حفظ خلاصة المعيار الرئيسي (الحكم اللفظي + القوة + الضعف + مقترحات التحسين)
        r_sum = self.client.post(
            reverse('accreditation:phase4_save_category_summary', args=[app.pk]),
            {
                'category_id': cat1.id,
                'verbal_judgment': StandardCategoryEvaluationSummary.VerbalJudgment.MET,
                'strengths': 'خطة استراتيجية شاملة بمشاركة الشركاء.',
                'weaknesses': 'حاجة لتحديث خطة المخاطر سنوياً.',
                'improvement_suggestions': 'مؤشرات قياس ربع سنوية.',
            },
        )
        self.assertEqual(r_sum.status_code, 302)
        cat_sum = StandardCategoryEvaluationSummary.objects.get(application=app, category=cat1)
        self.assertEqual(cat_sum.verbal_judgment, StandardCategoryEvaluationSummary.VerbalJudgment.MET)

        # 5) التحقق من الحساب الموزون (100% في المعيار الأول × 10% = 10.00) وعرضه في المرحلتين 4–5 والمرحلة 6
        weighted = compute_application_weighted_scores(app)
        cat1_w = next(c for c in weighted['categories'] if c['code'] == 'INST-2022-01')
        self.assertEqual(cat1_w['category_score_100'], Decimal('100.00'))
        self.assertEqual(cat1_w['weighted_score'], Decimal('10.00'))
        self.assertEqual(cat1_w['verbal_code'], 'MET')
        self.assertEqual(weighted['grand_weighted_score'], Decimal('10.00'))

        r_p45 = self.client.get(reverse('accreditation:caqa_phase4_5_console', args=[app.pk]))
        self.assertEqual(r_p45.status_code, 200)
        self.assertIn('جدول النتائج الختامي الموزون للمعايير', r_p45.content.decode('utf-8'))

        self.client.force_login(self.chair)
        r_p6 = self.client.get(reverse('accreditation:caqa_phase6_console', args=[app.pk]))
        self.assertEqual(r_p6.status_code, 200)
        self.assertIn('خلاصة النتائج الموزونة للمعايير', r_p6.content.decode('utf-8'))
