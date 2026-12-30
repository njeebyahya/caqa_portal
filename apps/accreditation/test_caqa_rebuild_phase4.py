from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    InitialReadinessCheck,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    PanelMemberBoardVote,
    TechnicalSupportEngagement,
    TechnicalSupportMember,
    ReviewTeam,
    ConflictOfInterestDeclaration,
)
from apps.decisions.models import CouncilMeeting
from apps.institutions.models import Institution
from apps.standards.models import AccreditationTrackType


class CAQARebuildPhase4Tests(TestCase):
    """اختبارات المرحلة 4: فحص الجاهزية، حظر أعضاء الدعم الفني، جلسة المجلس والتصويت الفردي والاستبدال بالتمرير، وإقرار النزاهة."""

    def setUp(self):
        self.institution = Institution.objects.create(
            name='جامعة إب الاختبارية',
            code='IU-P4-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.uni_qo = User.objects.create_user(
            username='p4_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='p4_chair', password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_1 = User.objects.create_user(
            username='p4_board1', password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_2 = User.objects.create_user(
            username='p4_board2', password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='p4_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_ts_conflicted = User.objects.create_user(
            username='p4_rev_ts', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_uni_affiliated = User.objects.create_user(
            username='p4_rev_uni', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, institution=self.institution,
            is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_chair = User.objects.create_user(
            username='p4_rev_chair', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_m1 = User.objects.create_user(
            username='p4_rev_m1', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_m2 = User.objects.create_user(
            username='p4_rev_m2', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-P4-2026-0001',
            track=AccreditationTrackType.PROGRAMMATIC,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_3,
            status=ApplicationStatus.INITIAL_READINESS_CHECK,
            installment_1_cleared=True,
        )
        self.ssr = SelfStudyReport.objects.create(
            application=self.app,
            executive_summary='ملخص التقييم الذاتي',
            internal_committee_names='لجنة الجودة',
            is_locked=True,
        )
        # مشاركة rev_ts_conflicted في الدعم الفني لنفس الطلب -> يُحظر تلقائياً من التقييم الخارجي
        ts = TechnicalSupportEngagement.objects.create(
            application=self.app,
            engagement_number='TS-P4-001',
            request_letter_text='دعم فني سابق',
            team_chair=self.board_1,
            status=TechnicalSupportEngagement.EngagementStatus.COMPLETED,
        )
        TechnicalSupportMember.objects.create(engagement=ts, user=self.rev_ts_conflicted)
        self.client = Client()

    def test_01_readiness_deficiency_return_and_recovery(self):
        self.client.force_login(self.dg_acc)
        resp = self.client.post(reverse('accreditation:phase3_initial_readiness_check', args=[self.app.pk]), {
            'result': InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED,
            'report_summary': 'توجد نواقص في مرفقات المعيار الثاني.',
            'deficiency_notes': 'يرجى إرفاق الخطة الاستراتيجية الموقعة.',
            'completion_deadline_days': 10,
            'recommend_technical_support': '1',
        })
        self.assertEqual(resp.status_code, 302)
        self.app.refresh_from_db()
        self.ssr.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.READINESS_DEFICIENCY_RETURNED)
        self.assertFalse(self.ssr.is_locked)

    def test_02_full_phase3_coi_firewall_board_session_rejection_replacement_and_coi_gate(self):
        # 1. اجتياز الفحص الأولي للجاهزية
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase3_initial_readiness_check', args=[self.app.pk]), {
            'docs_complete': '1',
            'standards_formally_linked': '1',
            'attachments_verified': '1',
            'result': InitialReadinessCheck.ReadinessResult.READY,
            'report_summary': 'الملف مستوفٍ وجاهز لتشكيل فريق التقييم الخارجي.',
        })

        # 2. اختبار جدار تضارب المصالح: حظر عضو الدعم الفني + حظر منتسب نفس الجامعة
        self.client.post(reverse('accreditation:phase3_propose_panel', args=[self.app.pk]), {
            'chair_user_id': self.rev_chair.pk,
            'member_user_ids': [self.rev_ts_conflicted.pk],
        })
        self.assertEqual(ExternalPanelProposal.objects.filter(application=self.app).count(), 0)

        self.client.post(reverse('accreditation:phase3_propose_panel', args=[self.app.pk]), {
            'chair_user_id': self.rev_chair.pk,
            'member_user_ids': [self.rev_uni_affiliated.pk],
        })
        self.assertEqual(ExternalPanelProposal.objects.filter(application=self.app).count(), 0)

        # اقتراح خبراء محايدين ينجح
        self.client.post(reverse('accreditation:phase3_propose_panel', args=[self.app.pk]), {
            'chair_user_id': self.rev_chair.pk,
            'member_user_ids': [self.rev_m1.pk],
            'proposal_rationale': 'خبراء مستقلون معتمدون',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN)
        proposal = ExternalPanelProposal.objects.get(application=self.app)
        m_chair = proposal.proposed_members.get(user=self.rev_chair)
        m_1 = proposal.proposed_members.get(user=self.rev_m1)

        # 3. رئيس المجلس ينشئ جلسة مجلس ويدعو الأعضاء
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase3_chairman_open_voting', args=[proposal.pk]), {
            'voting_mode': ExternalPanelProposal.VotingMode.BOARD_SESSION,
        })
        proposal.refresh_from_db()
        meeting = proposal.council_meeting
        self.assertIsNotNone(meeting)

        # محاولة بدء الجلسة قبل اكتمال النصاب (1 من 3 < 2) -> محظور!
        self.client.post(reverse('accreditation:phase3_board_session_action', args=[proposal.pk]), {
            'session_action': 'START_SESSION',
        })
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, CouncilMeeting.MeetingStatus.INVITATIONS_SENT)

        # تأكيد حضور board_1 و board_2 -> اكتمال النصاب (3/3 >= 2) -> بدء الجلسة
        self.client.force_login(self.board_1)
        self.client.post(reverse('accreditation:phase3_board_session_action', args=[proposal.pk]), {'session_action': 'CONFIRM_ATTENDANCE'})
        self.client.force_login(self.board_2)
        self.client.post(reverse('accreditation:phase3_board_session_action', args=[proposal.pk]), {'session_action': 'CONFIRM_ATTENDANCE'})

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase3_board_session_action', args=[proposal.pk]), {'session_action': 'START_SESSION'})
        meeting.refresh_from_db()
        self.assertEqual(meeting.status, CouncilMeeting.MeetingStatus.IN_SESSION)

        # 4. تصويت الأعضاء: موافقة على الرئيس + اعتراض على rev_m1
        for voter in (self.chairman, self.board_1, self.board_2):
            self.client.force_login(voter)
            self.client.post(reverse('accreditation:phase3_board_vote_members', args=[proposal.pk]), {
                f'vote_{m_chair.pk}': PanelMemberBoardVote.VoteChoice.APPROVE,
                f'vote_{m_1.pk}': PanelMemberBoardVote.VoteChoice.OBJECT,
                f'reason_{m_1.pk}': 'يفضل خبير بتخصص أدق',
            })

        # رئيس المجلس ينهي الجلسة -> rev_chair معتمد و rev_m1 مرفوض -> مطلوب بديل
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase3_chairman_finalize_voting', args=[proposal.pk]))
        proposal.refresh_from_db()
        m_chair.refresh_from_db()
        m_1.refresh_from_db()
        self.app.refresh_from_db()
        self.assertEqual(m_chair.status, ExternalPanelProposalMember.MemberStatus.APPROVED)
        self.assertEqual(m_1.status, ExternalPanelProposalMember.MemberStatus.REJECTED)
        self.assertEqual(proposal.status, ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT)
        self.assertEqual(self.app.status, ApplicationStatus.PANEL_REPLACEMENT_REQUIRED)

        # 5. مدير عام الاعتماد يستبدل rev_m1 بـ rev_m2 ويطلب التصويت بالتمرير
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase3_dg_replace_member', args=[proposal.pk]), {
            'rejected_member_id': m_1.pk,
            'replacement_user_id': self.rev_m2.pk,
            'voting_mode': ExternalPanelProposal.VotingMode.CIRCULATION_VOTE,
        })
        proposal.refresh_from_db()
        m_2 = proposal.proposed_members.get(user=self.rev_m2)
        self.assertTrue(m_2.is_replacement)
        self.assertEqual(proposal.status, ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN)

        # رئيس المجلس يفتح التصويت بالتمرير -> الأعضاء يصوتون بالموافقة -> اعتماد نهائي للفريق
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase3_chairman_open_voting', args=[proposal.pk]), {
            'voting_mode': ExternalPanelProposal.VotingMode.CIRCULATION_VOTE,
        })
        for voter in (self.chairman, self.board_1):
            self.client.force_login(voter)
            self.client.post(reverse('accreditation:phase3_board_vote_members', args=[proposal.pk]), {
                f'vote_{m_2.pk}': PanelMemberBoardVote.VoteChoice.APPROVE,
            })

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase3_chairman_finalize_voting', args=[proposal.pk]))
        proposal.refresh_from_db()
        self.app.refresh_from_db()
        self.assertEqual(proposal.status, ExternalPanelProposal.ProposalStatus.APPROVED)
        self.assertEqual(self.app.status, ApplicationStatus.PANEL_PENDING_COI)
        self.assertTrue(ReviewTeam.objects.filter(application=self.app, chairperson=self.rev_chair).exists())

        # 6. إرسال خطابات التكليف -> محاولة إطلاق الملفات قبل توقيع COI محظورة!
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase3_dg_send_appointments', args=[proposal.pk]))
        self.client.post(reverse('accreditation:phase3_dg_release_ssr', args=[proposal.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.PANEL_PENDING_COI)  # لم يُطلق بعد!

        # 7. الأعضاء يقبلون التكليف ويوقّعون إقرار النزاهة
        for reviewer, m_row in [(self.rev_chair, m_chair), (self.rev_m2, m_2)]:
            self.client.force_login(reviewer)
            self.client.post(reverse('accreditation:phase3_reviewer_sign_coi', args=[m_row.pk]), {
                'coi_decision': 'ACCEPT_CLEAN',
                'confirm_coi_clean': '1',
            })
        self.assertEqual(ConflictOfInterestDeclaration.objects.filter(application=self.app, is_conflict_acknowledged=False).count(), 2)

        # 8. مدير عام الاعتماد يطلق ملفات التقييم الذاتي والشواهد للفريق -> بدء المرحلة الرابعة
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase3_dg_release_ssr', args=[proposal.pk]))
        proposal.refresh_from_db()
        self.app.refresh_from_db()
        team = ReviewTeam.objects.get(application=self.app)
        self.assertEqual(proposal.status, ExternalPanelProposal.ProposalStatus.RELEASED_TO_PANEL)
        self.assertTrue(team.dossier_dispatched_to_team)
        self.assertEqual(self.app.current_stage, StageChoices.STAGE_4)
        self.assertEqual(self.app.status, ApplicationStatus.TECHNICAL_DESK_REVIEW)
