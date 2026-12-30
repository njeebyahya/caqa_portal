from decimal import Decimal
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, RolePermissionAssignment
from apps.accounts.permissions import DEFAULT_ROLE_PERMISSIONS
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    AccreditationAgreement,
    TechnicalSupportEngagement,
    TechnicalSupportMember,
    TechnicalSupportActivity,
    InitialReadinessCheck,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    PanelMemberBoardVote,
)
from apps.decisions.models import CouncilMeeting, CouncilAgendaItem
from apps.institutions.models import Institution
from apps.operations.models import FeeSchedule, Invoice, FinancialDisbursement
from apps.operations.fee_service import (
    ensure_default_caqa_fee_schedules,
    get_application_fee_breakdown,
    issue_installment_invoice,
    confirm_invoice_payment,
    is_certificate_financially_cleared,
)
from apps.standards.models import AccreditationTrackType


class CAQARebuildPhase1Tests(TestCase):
    """اختبارات المرحلة 1: حذف DG_EVALUATION ودمجه، اللائحة المالية الآلية 30/40/30، والنماذج الجديدة."""

    def setUp(self):
        self.institution = Institution.objects.create(
            name='جامعة صنعاء الاختبارية',
            code='SU-P1-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.dg_acc = User.objects.create_user(
            username='p1_dg_acc',
            password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='p1_dg_fin',
            password='password123',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='p1_chairman',
            password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.board_member = User.objects.create_user(
            username='p1_board',
            password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.uni_officer = User.objects.create_user(
            username='p1_uni_officer',
            password='password123',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.reviewer_a = User.objects.create_user(
            username='p1_rev_a',
            password='password123',
            role=User.Roles.EXTERNAL_REVIEWER,
            is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.reviewer_b = User.objects.create_user(
            username='p1_rev_b',
            password='password123',
            role=User.Roles.EXTERNAL_REVIEWER,
            is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-P1-2026-0001',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_officer,
            current_stage=StageChoices.STAGE_1,
            status=ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
            has_valid_final_license_confirmed=True,
        )
        ensure_default_caqa_fee_schedules()

    def test_01_dg_evaluation_removed_and_consolidated_into_dg_accreditation(self):
        self.assertFalse(hasattr(User.Roles, 'DG_EVALUATION'))
        self.assertNotIn('DG_EVALUATION', dict(User.Roles.choices))
        self.assertEqual(User.objects.filter(role='DG_EVALUATION').count(), 0)
        self.assertEqual(RolePermissionAssignment.objects.filter(role='DG_EVALUATION').count(), 0)

        dg_acc_perms = set(DEFAULT_ROLE_PERMISSIONS[User.Roles.DG_ACCREDITATION])
        for required_perm in (
            'can_conduct_desk_review',
            'can_nominate_reviewers',
            'can_schedule_site_visit',
            'can_generate_comparison',
            'can_view_field_surveillance_audits',
        ):
            self.assertIn(required_perm, dg_acc_perms)

    def test_02_legacy_dg_evaluation_hub_redirects_dg_accreditation_and_blocks_others(self):
        client = Client()
        client.force_login(self.dg_acc)
        resp = client.get(reverse('accreditation:dg_evaluation_hub'))
        self.assertEqual(resp.status_code, 302)
        self.assertIn(reverse('accreditation:dg_accreditation_hub'), resp['Location'])

        client.force_login(self.uni_officer)
        resp_denied = client.get(reverse('accreditation:dg_evaluation_hub'))
        self.assertEqual(resp_denied.status_code, 403)

    def test_03_auto_fee_30_40_30_split_and_hard_certificate_gate(self):
        breakdown = get_application_fee_breakdown(self.app)
        total = breakdown['total_amount']
        self.assertEqual(breakdown['installment_1']['pct'], 30)
        self.assertEqual(breakdown['installment_2']['pct'], 40)
        self.assertEqual(breakdown['installment_3']['pct'], 30)
        self.assertEqual(
            breakdown['installment_1']['amount']
            + breakdown['installment_2']['amount']
            + breakdown['installment_3']['amount'],
            total,
        )

        # إصدار الدفعة الأولى (30%) آلياً
        inv1 = issue_installment_invoice(self.app, Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
        self.assertTrue(inv1.is_auto_calculated)
        self.assertEqual(inv1.installment_percentage, 30)
        self.assertEqual(inv1.total_amount, breakdown['installment_1']['amount'])
        # Idempotency check
        inv1_again = issue_installment_invoice(self.app, Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
        self.assertEqual(inv1.pk, inv1_again.pk)

        confirm_invoice_payment(inv1, self.dg_fin, notes='تمت المطابقة البنكية للدفعة الأولى')
        self.app.refresh_from_db()
        self.assertTrue(self.app.installment_1_cleared)
        self.assertTrue(inv1.receipt_voucher_number.startswith('RV-'))
        self.assertFalse(is_certificate_financially_cleared(self.app))

        # إصدار وتأكيد الدفعة الثانية (40%) + أمر صرف لمستحقات المراجعين
        inv2 = issue_installment_invoice(self.app, Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)
        self.assertEqual(inv2.installment_percentage, 40)
        confirm_invoice_payment(inv2, self.dg_fin)
        self.app.refresh_from_db()
        self.assertTrue(self.app.installment_2_cleared)
        self.assertFalse(is_certificate_financially_cleared(self.app))

        disb = FinancialDisbursement.objects.create(
            disbursement_number='DISB-2026-0001',
            application=self.app,
            linked_invoice=inv2,
            disbursement_type=FinancialDisbursement.DisbursementType.REVIEWER_ALLOWANCE,
            recipient_user=self.reviewer_a,
            recipient_name='د. مقيم خارجي',
            amount_yer=Decimal('250000.00'),
            status=FinancialDisbursement.DisbursementStatus.APPROVED,
            approved_by=self.dg_fin,
        )
        self.assertEqual(disb.application_id, self.app.pk)

        # إصدار وتأكيد الدفعة الثالثة (30%) -> فتح القفل الصارم لإصدار الشهادة
        inv3 = issue_installment_invoice(self.app, Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
        self.assertEqual(inv3.installment_percentage, 30)
        self.assertFalse(is_certificate_financially_cleared(self.app))
        confirm_invoice_payment(inv3, self.dg_fin)
        inv3.refresh_from_db()
        self.app.refresh_from_db()
        self.assertTrue(inv3.financial_clearance_issued)
        self.assertTrue(inv3.financial_clearance_number.startswith('FIN-CLR-'))
        self.assertTrue(self.app.installment_3_cleared)
        self.assertTrue(is_certificate_financially_cleared(self.app))

    def test_04_technical_support_fixed_fee_and_coi_firewall(self):
        inv_ts = issue_installment_invoice(self.app, Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE)
        self.assertEqual(inv_ts.fee_schedule.fee_category, FeeSchedule.FeeCategory.TECHNICAL_SUPPORT)
        self.assertEqual(inv_ts.installment_percentage, 100)

        engagement = TechnicalSupportEngagement.objects.create(
            application=self.app,
            engagement_number='TS-2026-0001',
            request_letter_text='نطلب دعماً فنياً لتأهيل الجامعة لإعداد التقييم الذاتي والشواهد.',
            requested_by=self.uni_officer,
            fee_invoice=inv_ts,
            team_chair=self.board_member,
            status=TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS,
        )
        TechnicalSupportMember.objects.create(engagement=engagement, user=self.reviewer_a)
        TechnicalSupportActivity.objects.create(
            engagement=engagement,
            activity_type=TechnicalSupportActivity.ActivityType.TRAINING_WORKSHOP,
            title='ورشة إعداد الدراسة الذاتية وربط الشواهد',
            activity_date=timezone.localdate(),
            summary='تدريب أعضاء مركز الجودة والأقسام الأكاديمية.',
            recorded_by=self.board_member,
        )

        # التحقق من جدار تضارب المصالح: حظر رئيس وأعضاء فريق الدعم الفني من التقييم الخارجي
        conflicted = TechnicalSupportEngagement.get_conflicted_user_ids(self.app)
        self.assertIn(self.board_member.id, conflicted)
        self.assertIn(self.reviewer_a.id, conflicted)
        self.assertNotIn(self.reviewer_b.id, conflicted)

    def test_05_agreement_readiness_and_panel_proposal_board_voting_models(self):
        agreement = AccreditationAgreement.objects.create(
            application=self.app,
            agreement_number='AGR-2026-0001',
            agreement_text='اتفاقية التقييم والاعتماد الرسمية المعتمدة من مجلس الاعتماد الأكاديمي اليمني.',
            prepared_by=self.dg_acc,
            status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
            chairman_signed_by=self.chairman,
            chairman_signed_at=timezone.now(),
        )
        self.assertEqual(agreement.application, self.app)

        check = InitialReadinessCheck.objects.create(
            application=self.app,
            checked_by=self.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED,
            report_summary='توجد نواقص شكلية في مرفقات المعيار الثالث.',
            deficiency_notes='يرجى استكمال محاضر مجالس الأقسام.',
            recommend_technical_support=True,
            completion_deadline_days=10,
        )
        self.assertTrue(check.recommend_technical_support)

        meeting = CouncilMeeting.objects.create(
            meeting_number='CM-PANEL-2026-01',
            meeting_date=timezone.localdate(),
            chairperson_name='أ.د. رئيس المجلس',
            chairperson_user=self.chairman,
        )
        proposal = ExternalPanelProposal.objects.create(
            application=self.app,
            proposal_number='PNL-2026-0001',
            proposed_by=self.dg_acc,
            council_meeting=meeting,
            status=ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING,
        )
        member_row = ExternalPanelProposalMember.objects.create(
            proposal=proposal,
            user=self.reviewer_b,
            is_chair=True,
            specialization_note='أستاذ جودة واعتماد مؤسسي',
        )
        vote = PanelMemberBoardVote.objects.create(
            proposal_member=member_row,
            voter=self.board_member,
            vote=PanelMemberBoardVote.VoteChoice.APPROVE,
        )
        agenda = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number='1',
            title='اعتماد مقترح فريق التقييم الخارجي',
            item_category=CouncilAgendaItem.ItemCategory.EXTERNAL_PANEL_APPROVAL,
            description='التصويت على أسماء أعضاء الفريق المقترح.',
            application=self.app,
            panel_proposal=proposal,
        )
        self.assertEqual(vote.vote, PanelMemberBoardVote.VoteChoice.APPROVE)
        self.assertEqual(agenda.panel_proposal, proposal)
