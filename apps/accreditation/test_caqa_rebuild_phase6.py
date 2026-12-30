from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    AccreditationAgreement,
    SelfStudyReport,
    InitialReadinessCheck,
    ReviewerDeskReport,
    ExternalReviewReport,
    FinalExternalEvaluationReport,
)
from apps.decisions.models import (
    CouncilMeeting,
    CouncilBallot,
    CouncilEvaluationDossier,
    AccreditationDecision,
    AccreditationCertificate,
)
from apps.institutions.models import Institution
from apps.operations.models import Invoice
from apps.operations.fee_service import ensure_default_caqa_fee_schedules, is_certificate_financially_cleared
from apps.standards.models import AccreditationTrackType


class CAQARebuildPhase6Tests(TestCase):
    """اختبارات المرحلة 6: الملف الجامع، جلسة القرار النهائي والتصويت الخماسي، الدفعة 3 (30%) وبراءة الذمة، وقفل الشهادة والسجل الوطني."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.institution = Institution.objects.create(
            name='جامعة الحديدة الاختبارية',
            code='HU-P6-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.uni_qo = User.objects.create_user(
            username='p6_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='p6_chairman', password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_1 = User.objects.create_user(
            username='p6_board1', password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_2 = User.objects.create_user(
            username='p6_board2', password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='p6_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='p6_dg_fin', password='password123',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.client = Client()

    def _make_final_report_ready_app(self, app_num):
        app = AccreditationApplication.objects.create(
            application_number=app_num,
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_5,
            status=ApplicationStatus.FINAL_REPORT_READY,
            installment_1_cleared=True,
            installment_2_cleared=True,
        )
        AccreditationAgreement.objects.create(
            application=app,
            agreement_number=f'AGR-{app_num}',
            agreement_text='اتفاقية نافذة',
            status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
        )
        SelfStudyReport.objects.create(
            application=app,
            executive_summary='ملخص التقييم الذاتي',
            internal_committee_names='لجنة الجودة',
            is_locked=True,
        )
        InitialReadinessCheck.objects.create(
            application=app,
            checked_by=self.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.READY,
            report_summary='جاهز ومستوفٍ',
        )
        ReviewerDeskReport.objects.create(
            application=app,
            author=self.dg_acc,
            scope_and_basic_data='نطاق المراجعة',
            received_documents_analysis='الوثائق كافية',
            desk_findings='نتائج المراجعة المكتبية',
            status=ReviewerDeskReport.ReportStatus.SUBMITTED,
        )
        ExternalReviewReport.objects.create(
            application=app,
            draft_executive_summary='ملخص المسودة',
            draft_findings_per_standard='نتائج المعايير',
            final_report_text='التقرير النهائي للزيارة الميدانية',
            final_recommendation=ExternalReviewReport.FinalRecommendation.FULL_ACCREDITATION,
        )
        FinalExternalEvaluationReport.objects.create(
            application=app,
            cover_title=f'تقرير نهائي {app_num}',
            executive_summary='خلاصة نهائية',
            team_composition_and_expertise='فريق الخبراء',
            evaluation_methodology='المنهجية',
            standards_evaluation_results='النتائج',
            evidence_analysis='تحليل الشواهد',
            key_strengths='نقاط القوة',
            deficiencies_and_gaps='نقاط التطوير',
            actionable_recommendations='التوصيات',
            technical_opinion='توصية بالاعتماد الذهبي',
            final_recommendation=FinalExternalEvaluationReport.RecommendationType.FULL_ACCREDITATION,
            is_signed_by_chair=True,
            workflow_stage=FinalExternalEvaluationReport.WorkflowStep.SUBMITTED_TO_DG,
        )
        return app

    def test_01_full_phase6_dossier_gold_vote_installment3_hard_gate_and_certificate(self):
        app = self._make_final_report_ready_app('CAQA-P6-2026-GOLD')

        # 1. مدير عام الاعتماد يجمع الملف الجامع (6 مكونات) ويرسله لرئيس المجلس
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase6_console', args=[app.pk])).status_code, 200)
        self.client.post(reverse('accreditation:phase6_dg_compile_dossier', args=[app.pk]), {
            'comprehensive_dossier_notes': 'اكتملت المكونات الستة للملف الجامع.',
        })
        app.refresh_from_db()
        self.assertEqual(app.current_stage, StageChoices.STAGE_6)
        self.assertEqual(app.status, ApplicationStatus.COMPREHENSIVE_DOSSIER_READY)
        self.assertTrue(CouncilEvaluationDossier.objects.filter(application=app).exists())

        # 2. رئيس المجلس ينشئ جلسة القرار النهائي + التحقق من النصاب + التصويت الذهبي
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_chairman_open_session', args=[app.pk]))
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.IN_COUNCIL_REVIEW)

        ballot = CouncilBallot.objects.get(application=app)
        meeting = ballot.meeting

        # محاولة بدء الجلسة قبل النصاب (1 من 3) -> محظور!
        self.client.post(reverse('accreditation:phase6_final_session_action', args=[app.pk]), {'session_action': 'START_SESSION'})
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, CouncilMeeting.MeetingStatus.INVITATIONS_SENT)

        # تأكيد الحضور واكتمال النصاب -> بدء الجلسة -> التصويت الذهبي
        for bm in (self.board_1, self.board_2):
            self.client.force_login(bm)
            self.client.post(reverse('accreditation:phase6_final_session_action', args=[app.pk]), {'session_action': 'CONFIRM_ATTENDANCE'})

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_final_session_action', args=[app.pk]), {'session_action': 'START_SESSION'})
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, CouncilMeeting.MeetingStatus.IN_SESSION)

        for voter in (self.chairman, self.board_1, self.board_2):
            self.client.force_login(voter)
            self.client.post(reverse('accreditation:phase6_board_cast_vote', args=[app.pk]), {
                'vote_choice': 'GOLD',
                'voter_notes': 'أداء مؤسسي متميز.',
            })

        # 3. إنهاء الجلسة -> صدور قرار الاعتماد الذهبي + الإصدار الآلي للدفعة الثالثة (30%) بدون إصدار شهادة بعد!
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_chairman_finalize_decision', args=[app.pk]), {
            'legal_justifications': 'إجماع أعضاء المجلس على منح الاعتماد الذهبي.',
        })
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT)
        decision = AccreditationDecision.objects.get(application=app)
        self.assertEqual(decision.decision_type, AccreditationDecision.DecisionType.FULL_ACCREDITATION)
        self.assertEqual(decision.accreditation_tier, 'GOLD')
        self.assertFalse(AccreditationCertificate.objects.filter(decision=decision).exists())

        inv3 = Invoice.objects.get(application=app, installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
        self.assertEqual(inv3.installment_percentage, 30)
        self.assertTrue(inv3.is_auto_calculated)

        # 4. اختبار القفل المالي الصارم: محاولة رئيس المجلس إصدار الشهادة قبل سداد وبراءة ذمة الدفعة 3 -> محظورة!
        self.assertFalse(is_certificate_financially_cleared(app))
        self.client.post(reverse('accreditation:phase6_issue_certificate', args=[app.pk]))
        self.assertFalse(AccreditationCertificate.objects.filter(decision=decision).exists())

        # 5. الجامعة ترفع سند الدفعة الثالثة (30%) -> المالية تؤكد وتُصدر إشعار براءة الذمة النهائية (FIN-CLR-...)
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase6_upload_inst3', args=[app.pk]), {
            'payment_reference': 'BNK-INST3-2026-9900',
        })
        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:phase6_finance_verify_inst3', args=[app.pk]), {
            'finance_notes': 'إغلاق الذمة المالية وإصدار براءة الذمة النهائية.',
        })
        app.refresh_from_db()
        inv3.refresh_from_db()
        self.assertTrue(inv3.financial_clearance_issued)
        self.assertTrue(inv3.financial_clearance_number.startswith('FIN-CLR-'))
        self.assertTrue(is_certificate_financially_cleared(app))

        # 6. الآن ينجح إصدار وتوقيع الشهادة الرسمية ونشرها تلقائياً في السجل الوطني ورمز QR!
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_issue_certificate', args=[app.pk]))
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.FULL_ACCREDITATION)
        cert = AccreditationCertificate.objects.get(decision=decision)
        self.assertTrue(cert.is_published_in_registry)
        self.assertEqual(cert.chairman_signed_by, self.chairman)
        self.assertTrue(cert.national_registry_code.startswith('CAQA-YE-'))

    def test_02_denied_decision_issues_no_installment_3_and_no_certificate(self):
        app = self._make_final_report_ready_app('CAQA-P6-2026-DENY')
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase6_dg_compile_dossier', args=[app.pk]))

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_chairman_open_session', args=[app.pk]))
        for bm in (self.board_1, self.board_2):
            self.client.force_login(bm)
            self.client.post(reverse('accreditation:phase6_final_session_action', args=[app.pk]), {'session_action': 'CONFIRM_ATTENDANCE'})
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_final_session_action', args=[app.pk]), {'session_action': 'START_SESSION'})

        for voter in (self.chairman, self.board_1, self.board_2):
            self.client.force_login(voter)
            self.client.post(reverse('accreditation:phase6_board_cast_vote', args=[app.pk]), {
                'vote_choice': 'REJECT',
            })

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase6_chairman_finalize_decision', args=[app.pk]))
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.DENIED)
        self.assertFalse(Invoice.objects.filter(application=app, installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE).exists())
        self.assertFalse(AccreditationCertificate.objects.filter(decision__application=app).exists())
