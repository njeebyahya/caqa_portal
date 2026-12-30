from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Notification
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    ReviewTeam,
    ReviewTeamMember,
    ReviewerDeskReport,
    ExternalReviewReport,
    FinalExternalEvaluationReport,
)
from apps.institutions.models import Institution
from apps.operations.models import Invoice, FinancialDisbursement
from apps.operations.fee_service import ensure_default_caqa_fee_schedules
from apps.site_visits.models import SiteVisitSchedule, FacilityInspection, StakeholderInterview
from apps.standards.models import AccreditationTrackType


class CAQARebuildPhase5Tests(TestCase):
    """اختبارات المرحلة 5: المراجعة المكتبية الموحدة، التقرير الأولي، الدفعة 2 (40%)، خطة وتنفيذ الزيارة، وحق الرد والتقرير النهائي."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.institution = Institution.objects.create(
            name='جامعة ذمار الاختبارية',
            code='THU-P5-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.uni_qo = User.objects.create_user(
            username='p5_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='p5_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='p5_dg_fin', password='password123',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_chair = User.objects.create_user(
            username='p5_chair', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_member = User.objects.create_user(
            username='p5_member', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-P5-2026-0001',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_4,
            status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
            installment_1_cleared=True,
        )
        self.ssr = SelfStudyReport.objects.create(
            application=self.app,
            executive_summary='تقرير التقييم الذاتي',
            internal_committee_names='لجنة الجودة',
            is_locked=True,
        )
        self.team = ReviewTeam.objects.create(
            application=self.app,
            decree_number='CAQA-PNL-2026-0001',
            formation_date=timezone.localdate(),
            chairperson=self.rev_chair,
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(team=self.team, user=self.rev_chair, role_in_team=ReviewTeamMember.PanelRole.CHAIRPERSON, conflict_of_interest_signed=True)
        ReviewTeamMember.objects.create(team=self.team, user=self.rev_member, role_in_team=ReviewTeamMember.PanelRole.SUBJECT_SPECIALIST, conflict_of_interest_signed=True)
        self.client = Client()

    def test_01_full_phase4_and_phase5_e2e_with_financial_gate_and_right_of_reply(self):
        # 1. فتح صفحة المراجعة المكتبية الموحدة + إصدار التقرير الأولي
        self.client.force_login(self.rev_chair)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk])).status_code, 200)

        self.client.post(reverse('accreditation:phase4_issue_preliminary', args=[self.app.pk]), {
            'desk_findings': 'نتائج المراجعة المكتبية الفنية للمعايير الثمانية.',
            'identified_deficiencies': 'يُستكمل ملف توصيف المقررات قبل الزيارة الميدانية.',
            'revision_days': 5,
        })
        self.app.refresh_from_db()
        self.ssr.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.PRELIMINARY_REPORT_ISSUED)
        self.assertIsNotNone(self.app.desk_revision_deadline)
        self.assertFalse(self.ssr.is_locked)
        self.assertTrue(ReviewerDeskReport.objects.filter(application=self.app).exists())

        # 2. إغلاق مهلة الاستكمال وتثبيت النسخة + الإصدار الآلي للدفعة الثانية (40%)
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase4_lock_and_issue_inst2', args=[self.app.pk]))
        self.app.refresh_from_db()
        self.ssr.refresh_from_db()
        self.assertTrue(self.ssr.is_locked)
        self.assertIsNotNone(self.app.desk_revision_locked_at)
        self.assertEqual(self.app.current_stage, StageChoices.STAGE_5)
        self.assertEqual(self.app.status, ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT)

        inv2 = Invoice.objects.get(application=self.app, installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)
        self.assertEqual(inv2.installment_percentage, 40)
        self.assertTrue(inv2.is_auto_calculated)

        # 3. القفل المالي الصارم: منع خطة الزيارة ومنع أوامر الصرف قبل سداد الدفعة الثانية (40%)
        self.client.post(reverse('accreditation:phase5_dg_send_visit_plan', args=[self.app.pk]), {
            'agenda_details': 'محاولة إرسال قبل الدفعة 2',
        })
        self.assertFalse(SiteVisitSchedule.objects.filter(application=self.app).exists())

        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:phase5_finance_disbursement', args=[self.app.pk]), {
            'recipient_name': 'رئيس الفريق',
            'amount_yer': '200000',
        })
        self.assertEqual(FinancialDisbursement.objects.filter(application=self.app).count(), 0)

        # 4. سداد الدفعة الثانية (40%) + مطابقة المالية + صرف مستحقات الفريق
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase5_upload_inst2', args=[self.app.pk]), {
            'payment_reference': 'BNK-INST2-2026-8844',
        })
        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:phase5_finance_verify_inst2', args=[self.app.pk]), {
            'finance_notes': 'مطابقة الدفعة الثانية (40%) بنجاح.',
        })
        self.app.refresh_from_db()
        self.assertTrue(self.app.installment_2_cleared)
        self.assertEqual(self.app.status, ApplicationStatus.PENDING_VISIT_PLAN)

        # الآن يُسمح بأمر الصرف المالي لمستحقات الفريق
        self.client.post(reverse('accreditation:phase5_finance_disbursement', args=[self.app.pk]), {
            'disbursement_type': FinancialDisbursement.DisbursementType.REVIEWER_ALLOWANCE,
            'recipient_user_id': self.rev_chair.pk,
            'amount_yer': '300000',
            'voucher_number': 'VCH-2026-01',
        })
        self.assertEqual(FinancialDisbursement.objects.filter(application=self.app).count(), 1)

        # 5. مدير عام الاعتماد يعد ويرسل خطة الزيارة الميدانية للفريق والجامعة
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase5_dg_send_visit_plan', args=[self.app.pk]), {
            'plan_title': 'خطة الزيارة الميدانية الرسمية',
            'agenda_details': 'اللقاء التحضيري، مطابقة الشواهد، مقابلات الطلبة والخريجين، ومعاينة المعامل.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SITE_VISIT_SCHEDULED)
        self.assertTrue(SiteVisitSchedule.objects.filter(application=self.app).exists())

        # 6. تنفيذ الزيارة الميدانية (معاينة معمل + مقابلة طلبة + إعلان اكتمال الزيارة)
        self.client.force_login(self.rev_member)
        self.client.post(reverse('accreditation:phase5_site_visit_activity', args=[self.app.pk]), {
            'record_kind': 'FACILITY',
            'category': FacilityInspection.FacilityCategory.LABS,
            'facility_name': 'معمل الشبكات والذكاء الاصطناعي',
            'adequacy_rating': FacilityInspection.AdequacyLevel.EXCELLENT,
            'safety_compliance': '1',
            'detailed_observations': 'المعمل مجهز بأحدث الأجهزة ومطابق للمعايير.',
        })
        self.client.post(reverse('accreditation:phase5_site_visit_activity', args=[self.app.pk]), {
            'record_kind': 'INTERVIEW',
            'target_group': StakeholderInterview.StakeholderGroup.CURRENT_STUDENTS,
            'attendees_count': 25,
            'key_findings': 'رضا مرتفع عن مخرجات التعلم والتدريب العملي.',
        })
        self.client.force_login(self.rev_chair)
        self.client.post(reverse('accreditation:phase5_site_visit_activity', args=[self.app.pk]), {
            'record_kind': 'COMPLETE_VISIT',
            'final_exit_meeting_notes': 'تم عقد اللقاء الختامي وتقديم الملاحظات التطويرية لقيادة الجامعة.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SITE_VISIT_COMPLETED)
        self.assertEqual(FacilityInspection.objects.filter(visit__application=self.app).count(), 1)
        self.assertEqual(StakeholderInterview.objects.filter(visit__application=self.app).count(), 1)

        # 7. مسودة التقرير -> حق الرد الميداني للجامعة -> التقرير النهائي للزيارة إلى مدير عام الاعتماد
        self.client.force_login(self.rev_chair)
        self.client.post(reverse('accreditation:phase5_issue_draft_report', args=[self.app.pk]), {
            'draft_executive_summary': 'خلاصة مسودة تقرير الزيارة الميدانية.',
            'draft_findings_per_standard': 'تحقق متميز في المعايير الأساسية.',
            'preliminary_strengths': 'كادر أكاديمي مؤهل ومختبرات حديثة.',
            'preliminary_gaps': 'تعزيز النشر العلمي الدولي.',
            'reply_days': 7,
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.WAITING_INSTITUTION_RESPONSE)

        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase5_uni_right_of_reply', args=[self.app.pk]), {
            'institution_reply_text': 'نثمن التوصيات التطويرية ونرفق توضيحاً حول عدد الأبحاث المنشورة لعام 2026.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.RESPONSE_SUBMITTED)

        self.client.force_login(self.rev_chair)
        self.client.post(reverse('accreditation:phase5_submit_final_report', args=[self.app.pk]), {
            'team_response_to_reply': 'تمت مراجعة توضيحات الجامعة وتحديث الإحصاءات.',
            'final_report_text': 'التقرير النهائي المعتمد للزيارة الميدانية مع توصية الاعتماد الكامل.',
            'actionable_recommendations': 'توسيع شراكات البحث العلمي.',
            'final_recommendation': ExternalReviewReport.FinalRecommendation.FULL_ACCREDITATION,
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.FINAL_REPORT_READY)
        final_doc = FinalExternalEvaluationReport.objects.get(application=self.app)
        self.assertEqual(final_doc.workflow_stage, FinalExternalEvaluationReport.WorkflowStep.SUBMITTED_TO_DG)
        self.assertTrue(Notification.objects.filter(recipient=self.dg_acc).exists())
