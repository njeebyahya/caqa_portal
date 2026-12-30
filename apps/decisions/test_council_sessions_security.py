"""
اختبارات أمان وحوكمة جلسات مجلس الإدارة وإدراج الملفات (القسم الثاني + غرفة الجلسة)
====================================================================================
يتحقق من إغلاق كافة الثغرات الـ 11 المرصودة في:
  1. منع إنشاء جلسة فارغة ومنع quorum_required < 2 (المادة 6) + دعم النصاب الديناميكي وأمين السر بدون تصويت.
  2. منع IDOR / State Bypass في إدراج ملفات تقييم غير جاهزة أو مبتوت فيها (DECIDED / COLLECTING_REPORTS).
  3. إدراج الملفات الجديدة: مقترحات فرق التقييم الخارجي (م3)، الشكاوى الرسمية (ص64–65)، واللوائح.
  4. قفل دعوة الأعضاء بعد بدء أو انتهاء أو إلغاء الجلسة (403) وعدم تكرار الإشعارات للمدعوين مسبقاً.
  5. اعتذار عضو المجلس عن الحضور (APOLOGIZED) وتحديث النصاب تلقائياً + إلغاء الجلسة وفك ارتباط جميع الملفات تلقائياً.
  6. التصويت بالدرجة الماسية (DIAMOND — ≥85% / 7 سنوات) وعدم حدوث KeyError: 'GOOD' عند استخلاص المحضر.
  7. فك تعادل الأصوات (TIE_PENDING_CHAIRPERSON) بصوت رئيس المجلس المرجّح (المادة 6) وتحديث المحضر.
  8. حجب نموذج التصويت وعرض تنبيه تضارب المصالح (COI) لعضو المجلس المنتمي للجامعة محل التصويت.
"""
from datetime import timedelta
from django.test import TestCase, Client
from django.utils import timezone

from apps.accounts.models import User, Notification
from apps.institutions.models import Institution
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    ExternalPanelProposal,
    TechnicalReportReviewCommittee,
)
from apps.decisions.models import (
    CouncilEvaluationDossier,
    CouncilMeeting,
    CouncilMeetingAttendance,
    CouncilBallot,
    CouncilPolicy,
)
from apps.grievances.models import InstitutionComplaint


class CouncilSessionsSecurityAndLifecycleTests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.inst = Institution.objects.create(
            name='جامعة عدن الاختبارية',
            code='AU-SEC-2026',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        cls.other_inst = Institution.objects.create(
            name='جامعة تعز الاختبارية',
            code='TU-SEC-2026',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )

        def _mk(username, role, inst=None):
            return User.objects.create_user(
                username=username,
                password='password123',
                role=role,
                institution=inst,
                is_active=True,
                approval_status=User.ApprovalStatus.APPROVED,
            )

        cls.chairman = _mk('sess_chair', User.Roles.COUNCIL_CHAIRMAN)
        cls.bm1 = _mk('sess_bm1', User.Roles.BOARD_MEMBER)
        cls.bm2 = _mk('sess_bm2', User.Roles.BOARD_MEMBER)
        cls.bm_conflicted = _mk('sess_bm_coi', User.Roles.BOARD_MEMBER, inst=cls.inst)
        cls.secgen = _mk('sess_secgen', User.Roles.COUNCIL_SECRETARY_GENERAL)
        cls.dg_acc = _mk('sess_dg_acc', User.Roles.DG_ACCREDITATION)
        cls.uni_qa = _mk('sess_uni_qa', User.Roles.INSTITUTION_OFFICER, inst=cls.inst)

        # App 1: Ready dossier (SENT_TO_CHAIRMAN) + TechnicalReportReviewCommittee
        cls.app_ready = AccreditationApplication.objects.create(
            application_number='CAQA-INST-2026-7701',
            institution=cls.inst,
            applicant_user=cls.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2026/2027',
            status=ApplicationStatus.IN_COUNCIL_REVIEW,
        )
        cls.dossier_ready = CouncilEvaluationDossier.objects.create(
            application=cls.app_ready,
            dossier_number='DOSS-SEC-7701',
            title='ملف جاهز للاختبار',
            status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
            compiled_by=cls.secgen,
        )
        TechnicalReportReviewCommittee.objects.create(
            application=cls.app_ready,
            chair_member=cls.bm1,
            formed_by=cls.chairman,
            status=TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY,
        )

        # App 2: NOT ready (DECIDED) — must be rejected if someone tries IDOR docketing
        cls.app_decided = AccreditationApplication.objects.create(
            application_number='CAQA-INST-2026-7702',
            institution=cls.other_inst,
            applicant_user=cls.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2026/2027',
            status=ApplicationStatus.FULL_ACCREDITATION,
        )
        cls.dossier_decided = CouncilEvaluationDossier.objects.create(
            application=cls.app_decided,
            dossier_number='DOSS-SEC-7702',
            title='ملف مبتوت فيه لا يجوز إعادة إدراجه',
            status=CouncilEvaluationDossier.DossierStatus.DECIDED,
            compiled_by=cls.secgen,
        )

        # Panel Proposal + Official Complaint + Policy
        cls.panel_prop = ExternalPanelProposal.objects.create(
            application=cls.app_ready,
            proposal_number='PROP-SEC-7701',
            proposed_by=cls.dg_acc,
            status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
        )
        cls.complaint = InstitutionComplaint.objects.create(
            complaint_number='COMP-SEC-7701',
            institution=cls.inst,
            complainant_full_name='د. شاكي اختباري',
            complainant_contact_phone='777000111',
            subject='شكوى اختبارية للجلسة',
            description='وصف الشكوى',
            evidence_summary='شاهد موثق',
            status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
            investigation_chair=cls.dg_acc,
            council_decision_deadline=timezone.localdate() + timedelta(days=30),
        )
        cls.policy = CouncilPolicy.objects.create(
            title='لائحة ضبط الجودة الداخلية',
            version_number='2.0',
            status=CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
            proposed_by=cls.secgen,
        )

    def setUp(self):
        self.client = Client()

    def test_01_blocks_empty_meeting_quorum_one_and_idor_decided_dossier(self):
        self.client.force_login(self.chairman)

        # Empty meeting blocked
        r_empty = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'جلسة-فارغة-1',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '3',
        })
        self.assertEqual(r_empty.status_code, 200)
        self.assertFalse(CouncilMeeting.objects.filter(meeting_number='جلسة-فارغة-1').exists())

        # Quorum = 1 blocked (Chairman alone cannot satisfy quorum)
        r_q1 = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'جلسة-نصاب-1',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '1',
            'dossier_ids': [str(self.dossier_ready.pk)],
        })
        self.assertEqual(r_q1.status_code, 200)
        self.assertFalse(CouncilMeeting.objects.filter(meeting_number='جلسة-نصاب-1').exists())

        # IDOR attempt: trying to docket a DECIDED dossier must fail and roll back
        r_idor = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'جلسة-تجاوز-1',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'dossier_ids': [str(self.dossier_decided.pk)],
        })
        self.assertEqual(r_idor.status_code, 200)
        self.assertFalse(CouncilMeeting.objects.filter(meeting_number='جلسة-تجاوز-1').exists())
        self.dossier_decided.refresh_from_db()
        self.assertEqual(self.dossier_decided.status, CouncilEvaluationDossier.DossierStatus.DECIDED)

    def test_02_create_invite_apologize_cancel_undocket_and_lock_invitations(self):
        self.client.force_login(self.chairman)
        r = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'جلسة-إلغاء-2026',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'secretary_user_id': str(self.secgen.pk),
            'dossier_ids': [str(self.dossier_ready.pk)],
            'panel_proposal_ids': [str(self.panel_prop.pk)],
            'complaint_ids': [str(self.complaint.pk)],
            'policy_ids': [str(self.policy.pk)],
        })
        self.assertEqual(r.status_code, 302)
        m = CouncilMeeting.objects.get(meeting_number='جلسة-إلغاء-2026')
        self.assertEqual(m.agenda_items.count(), 4)
        self.assertEqual(m.secretary_user_id, self.secgen.pk)
        # Secretary is non-voting so confirmed voting count is ONLY 1 (Chairman), NOT 2!
        self.assertEqual(m.confirmed_attendance_count(), 1)
        self.assertFalse(m.is_quorum_met())

        # Invite bm1 twice -> second invite should NOT spam duplicate notification
        before_cnt = Notification.objects.filter(recipient=self.bm1).count()
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm1.pk)]})
        self.assertEqual(Notification.objects.filter(recipient=self.bm1).count(), before_cnt + 1)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm1.pk)]})
        self.assertEqual(Notification.objects.filter(recipient=self.bm1).count(), before_cnt + 1)

        # bm1 accepts -> quorum becomes 2/2, then bm1 apologizes -> quorum drops back to 1/2!
        self.client.force_login(self.bm1)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/')
        self.assertTrue(m.is_quorum_met())
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/apologize/', {'apology_reason': 'سفر طارئ'})
        self.assertFalse(m.is_quorum_met())
        att = CouncilMeetingAttendance.objects.get(meeting=m, member=self.bm1)
        self.assertEqual(att.status, CouncilMeetingAttendance.RSVPStatus.APOLOGIZED)

        # Chairman cancels meeting -> dossier & panel proposal cleanly un-docketed!
        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/cancel/', {'cancellation_reason': 'تأجيل للخميس'})
        m.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.CANCELLED)
        self.dossier_ready.refresh_from_db()
        self.assertEqual(self.dossier_ready.status, CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN)
        self.assertIsNone(self.dossier_ready.docketed_meeting)
        self.panel_prop.refresh_from_db()
        self.assertEqual(self.panel_prop.status, ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN)
        self.assertIsNone(self.panel_prop.council_meeting)

        # Inviting members to a CANCELLED meeting MUST return 403!
        r_inv_cancelled = self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm2.pk)]})
        self.assertEqual(r_inv_cancelled.status_code, 403)

    def test_03_diamond_vote_coi_guard_tie_break_and_minutes_no_keyerror(self):
        self.client.force_login(self.chairman)
        r = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'جلسة-ماسي-وتعادل-2026',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'dossier_ids': [str(self.dossier_ready.pk)],
        })
        self.assertEqual(r.status_code, 302)
        m = CouncilMeeting.objects.get(meeting_number='جلسة-ماسي-وتعادل-2026')

        # Invite bm1, bm2, and conflicted member
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {
            'member_ids': [str(self.bm1.pk), str(self.bm2.pk), str(self.bm_conflicted.pk)],
        })
        for bm in [self.bm1, self.bm2, self.bm_conflicted]:
            self.client.force_login(bm)
            self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/')

        # Start session
        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/start/')
        m.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.IN_SESSION)

        # Inviting after IN_SESSION MUST return 403
        self.assertEqual(
            self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm1.pk)]}).status_code,
            403,
        )
        # Cancelling after IN_SESSION MUST return 403
        self.assertEqual(
            self.client.post(f'/decisions/phase3/meetings/{m.pk}/cancel/').status_code,
            403,
        )

        # Conflicted member sees COI warning in meeting room (NOT voting form)
        self.client.force_login(self.bm_conflicted)
        r_coi = self.client.get(f'/decisions/phase3/meetings/{m.pk}/')
        self.assertEqual(r_coi.status_code, 200)
        self.assertIn('حظر تضارب المصالح (COI)', r_coi.content.decode('utf-8'))

        # Verify DIAMOND button appears in meeting room for bm1
        self.client.force_login(self.bm1)
        r_bm1 = self.client.get(f'/decisions/phase3/meetings/{m.pk}/')
        self.assertIn('value="DIAMOND"', r_bm1.content.decode('utf-8'))

        # Cast tied votes: bm1 votes DIAMOND (approve), bm2 votes DENIED (reject) -> 1 vs 1 TIE!
        ballot = CouncilBallot.objects.get(meeting=m)
        self.client.post(f'/decisions/phase3/ballots/{ballot.pk}/vote/', {'vote_choice': 'DIAMOND'})
        self.client.force_login(self.bm2)
        self.client.post(f'/decisions/phase3/ballots/{ballot.pk}/vote/', {'vote_choice': 'DENIED'})

        # Chairman ends session -> NO KeyError: 'GOOD', minutes include 'ماسي', ballot is TIE_PENDING_CHAIRPERSON
        self.client.force_login(self.chairman)
        r_end = self.client.post(f'/decisions/phase3/meetings/{m.pk}/end/')
        self.assertEqual(r_end.status_code, 302)
        ballot.refresh_from_db()
        m.refresh_from_db()
        self.assertEqual(ballot.final_result, 'TIE_PENDING_CHAIRPERSON')
        self.assertIn('ماسي', m.minutes_summary)

        # Meeting room shows tie-break form for Chairman
        r_room = self.client.get(f'/decisions/phase3/meetings/{m.pk}/')
        self.assertIn('اعتماد ترجيح رئيس المجلس (المادة 6)', r_room.content.decode('utf-8'))

        # Chairman resolves tie in favor of DIAMOND -> deadlock broken & minutes updated!
        r_tie = self.client.post(f'/decisions/phase3/ballots/{ballot.pk}/resolve-tie/', {
            'chairperson_tie_break': 'DIAMOND',
        })
        self.assertEqual(r_tie.status_code, 302)
        ballot.refresh_from_db()
        m.refresh_from_db()
        self.assertEqual(ballot.final_result, 'APPROVED_BY_CHAIR_TIEBREAK')
        self.assertEqual(ballot.winning_tier, 'DIAMOND')
        self.assertIn('[ترجيح رئيس المجلس — المادة 6]', m.minutes_summary)

    def test_04_phase1_legacy_lock_and_phase6_secret_voting_coi_guard(self):
        """Phase 1: Legacy session views return 403 for non-Chairman; Phase 6 uses SECRET voting + COI 403 + dossier link."""
        from apps.decisions.models import CouncilSecretVote
        # 1. Legacy create / transition / invite blocked (403) for Secretary General & Board Member
        self.client.force_login(self.secgen)
        self.assertEqual(self.client.get('/decisions/meetings/create/').status_code, 403)
        self.assertEqual(self.client.post('/decisions/meetings/create/', {'meeting_number': 'LEG-1'}).status_code, 403)
        self.client.force_login(self.bm1)
        self.assertEqual(self.client.get('/decisions/meetings/create/').status_code, 403)

        # Chairman redirected cleanly from legacy create to unified phase3_meeting_create
        self.client.force_login(self.chairman)
        r_leg_ch = self.client.get('/decisions/meetings/create/')
        self.assertEqual(r_leg_ch.status_code, 302)
        self.assertIn('/decisions/phase3/meetings/create/', r_leg_ch['Location'])

        # 2. Phase 6 open final session -> links dossier.docketed_meeting + creates SECRET ballot + COI 403
        self.app_ready.status = ApplicationStatus.COMPREHENSIVE_DOSSIER_READY
        self.app_ready.save(update_fields=['status'])
        r_open = self.client.post(f'/accreditation/{self.app_ready.pk}/phase6/open-session/', {
            'meeting_number': 'P6-SEC-2026-01',
            'meeting_date': str(timezone.localdate()),
            'member_ids': [str(self.bm1.pk), str(self.bm2.pk), str(self.bm_conflicted.pk)],
        })
        self.assertEqual(r_open.status_code, 302)
        self.dossier_ready.refresh_from_db()
        self.assertIsNotNone(self.dossier_ready.docketed_meeting)
        m = self.dossier_ready.docketed_meeting
        ballot = CouncilBallot.objects.get(meeting=m)
        self.assertEqual(ballot.voting_mode, CouncilBallot.VotingMode.SECRET)

        # Confirm attendance for quorum & start Phase 6 session
        for bm in (self.bm1, self.bm2, self.bm_conflicted):
            self.client.force_login(bm)
            self.client.post(f'/accreditation/{self.app_ready.pk}/phase6/session-action/', {'session_action': 'CONFIRM_ATTENDANCE'})
        self.client.force_login(self.chairman)
        self.client.post(f'/accreditation/{self.app_ready.pk}/phase6/session-action/', {'session_action': 'START_SESSION'})

        # Conflicted member gets 403 on Phase 6 vote
        self.client.force_login(self.bm_conflicted)
        self.assertEqual(
            self.client.post(f'/accreditation/{self.app_ready.pk}/phase6/cast-vote/', {'vote_choice': 'DIAMOND'}).status_code,
            403,
        )

        # Non-conflicted member casts encrypted SECRET vote
        self.client.force_login(self.bm1)
        self.assertEqual(
            self.client.post(f'/accreditation/{self.app_ready.pk}/phase6/cast-vote/', {'vote_choice': 'GOLD'}).status_code,
            302,
        )
        self.assertEqual(CouncilSecretVote.objects.filter(ballot=ballot, vote_choice='GOLD').count(), 1)

    def test_05_phase2_panel_proposal_no_duplicate_ballot_and_opening_no_premature_ballot(self):
        """Phase 2: PanelProposal creates ZERO generic ballots & cancel reverts app.status; OpeningRequest defers ballot until start."""
        from django.urls import reverse
        from apps.institutions.models import OpeningRequest

        self.client.force_login(self.chairman)
        self.app_ready.status = ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN
        self.app_ready.save(update_fields=['status'])

        # Docket & cancel panel proposal -> app.status reverts to PANEL_PROPOSED_TO_CHAIRMAN
        self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'P2-PROP-CANCEL',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'panel_proposal_ids': [str(self.panel_prop.pk)],
        })
        m1 = CouncilMeeting.objects.get(meeting_number='P2-PROP-CANCEL')
        self.app_ready.refresh_from_db()
        self.assertEqual(self.app_ready.status, ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL)
        self.client.post(f'/decisions/phase3/meetings/{m1.pk}/cancel/', {'cancellation_reason': 'تأجيل'})
        self.app_ready.refresh_from_db()
        self.assertEqual(self.app_ready.status, ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN)

        # Docket & start session with panel proposal -> ZERO duplicate CouncilBallot created!
        self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'P2-PROP-START',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'panel_proposal_ids': [str(self.panel_prop.pk)],
            'auto_invite_all': '1',
        })
        m2 = CouncilMeeting.objects.get(meeting_number='P2-PROP-START')
        self.assertEqual(m2.status, CouncilMeeting.MeetingStatus.INVITATIONS_SENT)
        self.client.force_login(self.bm1)
        self.client.post(f'/decisions/phase3/meetings/{m2.pk}/accept/')
        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{m2.pk}/start/')
        self.assertEqual(CouncilBallot.objects.filter(meeting=m2).count(), 0)

        # OpeningRequest docketed via opening_docket_board -> NO OPEN ballot before session starts!
        op = OpeningRequest.objects.create(
            request_number='EST-SEC-2026-91',
            institution=self.inst,
            entity_type=OpeningRequest.EntityType.BACHELOR_PROGRAM,
            proposed_name='بكالوريوس هندسة البرمجيات',
            stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
            dg_technical_reviewed_by=self.dg_acc,
            dg_technical_review_notes='توصية فنية من مدير عام الاعتماد.',
        )
        r_op = self.client.post(reverse('institutions:opening_docket_board', args=[op.pk]), {
            'meeting_date': str(timezone.localdate()),
            'location': 'قاعة المجلس',
            'member_ids': [str(self.bm1.pk)],
        })
        self.assertEqual(r_op.status_code, 302)
        op.refresh_from_db()
        self.assertIsNone(op.docketed_ballot)
        self.assertEqual(CouncilBallot.objects.filter(meeting=op.docketed_meeting, status=CouncilBallot.BallotStatus.OPEN).count(), 0)

        # After quorum & start_session -> SECRET OPEN ballot auto-created & linked
        self.client.force_login(self.bm1)
        self.client.post(f'/decisions/phase3/meetings/{op.docketed_meeting.pk}/accept/')
        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{op.docketed_meeting.pk}/start/')
        op.refresh_from_db()
        self.assertIsNotNone(op.docketed_ballot)
        self.assertEqual(op.docketed_ballot.voting_mode, CouncilBallot.VotingMode.SECRET)

    def test_06_phase3_and_phase4_complaints_policies_and_hub_guards(self):
        """Phase 3 & 4: Block DRAFT policy & duplicate complaint; COI on complaint; Board Member RSVP guard & Study Library; Chairman filter."""
        # 1. DRAFT policy MUST NOT be docketable
        draft_pol = CouncilPolicy.objects.create(
            title='مسودة لائحة غير جاهزة',
            version_number='0.1',
            status=CouncilPolicy.RatificationStatus.DRAFT,
            proposed_by=self.secgen,
        )
        self.client.force_login(self.chairman)
        self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'P3-BLOCK-DRAFT',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'policy_ids': [str(draft_pol.pk)],
        })
        self.assertFalse(CouncilMeeting.objects.filter(meeting_number='P3-BLOCK-DRAFT').exists())

        # 2. Docket complaint + policy with auto_invite_all -> verify FK link & duplicate prevention
        r_m = self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'P3-COMP-HUB-2026',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'complaint_ids': [str(self.complaint.pk)],
            'policy_ids': [str(self.policy.pk)],
            'auto_invite_all': '1',
        })
        self.assertEqual(r_m.status_code, 302)
        m = CouncilMeeting.objects.get(meeting_number='P3-COMP-HUB-2026')
        self.complaint.refresh_from_db()
        self.assertEqual(self.complaint.docketed_meeting_id, m.pk)

        # Duplicate docketing of same complaint/policy MUST roll back
        self.client.post('/decisions/phase3/meetings/create/', {
            'meeting_number': 'P3-DUP-BLOCKED',
            'meeting_date': str(timezone.localdate()),
            'quorum_required': '2',
            'complaint_ids': [str(self.complaint.pk)],
            'policy_ids': [str(self.policy.pk)],
        })
        self.assertFalse(CouncilMeeting.objects.filter(meeting_number='P3-DUP-BLOCKED').exists())

        # Board Member Study Library shows docketed complaint!
        self.client.force_login(self.bm1)
        r_bm3 = self.client.get('/decisions/board-member-hub/?section=3')
        self.assertEqual(r_bm3.status_code, 200)
        self.assertIn(self.complaint.complaint_number, r_bm3.content.decode('utf-8'))

        # Accept & start session -> COI blocks bm_conflicted on complaint ballot; bm2 (still INVITED) does NOT see Accept button in hub sec 1!
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/')
        self.client.force_login(self.bm_conflicted)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/')
        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/start/')

        comp_ballot = m.agenda_items.get(complaint=self.complaint).ballots.first()
        self.client.force_login(self.bm_conflicted)
        self.assertEqual(
            self.client.post(f'/decisions/phase3/ballots/{comp_ballot.pk}/vote/', {'vote_choice': 'DENIED'}).status_code,
            403,
        )

        # bm2 did not accept before session started -> IN_SESSION hub sec 1 MUST NOT show Accept RSVP button!
        self.client.force_login(self.bm2)
        r_bm2_sec1 = self.client.get('/decisions/board-member-hub/?section=1')
        self.assertEqual(r_bm2_sec1.status_code, 200)
        self.assertNotIn('الموافقة على حضور الجلسة (احتساب النصاب', r_bm2_sec1.content.decode('utf-8'))

        # Chairman Hub Section 1 Sub 4 (In Session) displays the live session & Sub 6 (Archive) does not
        self.client.force_login(self.chairman)
        r_ch_in = self.client.get('/decisions/chairman-hub/?section=1&sub=4')
        self.assertEqual(r_ch_in.status_code, 200)
        self.assertIn('P3-COMP-HUB-2026', r_ch_in.content.decode('utf-8'))
        r_ch_arch = self.client.get('/decisions/chairman-hub/?section=1&sub=6')
        self.assertEqual(r_ch_arch.status_code, 200)
        self.assertNotIn('P3-COMP-HUB-2026', r_ch_arch.content.decode('utf-8'))

    def test_07_unified_sessions_pipeline_6_subs_board_3_subs_return_and_legacy_redirects(self):
        """Phase 1–4 Unified Pipeline: Draft->Edit->Attach->Sub3->COI Hint->Invite->Accept->Sub4->Vote->End->Sub5->Return & Legacy Redirects."""
        from apps.institutions.models import OpeningRequest
        from apps.standards.models import StandardVersion

        # 1. Non-Chairman gets 403 on all pipeline endpoints
        self.client.force_login(self.secgen)
        self.assertEqual(self.client.post('/decisions/pipeline/meetings/create-draft/', {'meeting_number': 'NO-1'}).status_code, 403)
        self.assertEqual(self.client.post('/decisions/pipeline/attach-file/', {'meeting_id': '1', 'file_type': 'policy', 'file_id': '1'}).status_code, 403)
        self.assertEqual(self.client.post('/decisions/pipeline/return-file/', {'file_type': 'policy', 'file_id': '1', 'return_reason': 'x'}).status_code, 403)

        # 2. Create saved DRAFT meeting in Sub 2 & edit it
        self.client.force_login(self.chairman)
        r_draft = self.client.post('/decisions/pipeline/meetings/create-draft/', {
            'meeting_number': 'PIPE-FULL-2026',
            'title': 'جلسة استحداث البرامج الموحّدة',
            'session_scope': CouncilMeeting.SessionScope.ESTABLISHMENT,
            'quorum_required': '2',
            'meeting_date': str(timezone.localdate()),
            'secretary_user_id': str(self.secgen.pk),
        })
        self.assertEqual(r_draft.status_code, 302)
        m = CouncilMeeting.objects.get(meeting_number='PIPE-FULL-2026')
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.DRAFT)

        # Edit saved draft metadata
        self.client.post(f'/decisions/pipeline/meetings/{m.pk}/update/', {
            'title': 'جلسة استحداث البرامج الموحّدة — معدلة',
            'meeting_number': 'PIPE-FULL-2026',
            'session_scope': CouncilMeeting.SessionScope.ESTABLISHMENT,
            'quorum_required': '2',
            'meeting_date': str(timezone.localdate()),
        })
        m.refresh_from_db()
        self.assertEqual(m.title, 'جلسة استحداث البرامج الموحّدة — معدلة')

        # Scope mismatch blocked: attaching a POLICY to an ESTABLISHMENT meeting MUST NOT attach
        self.client.post('/decisions/pipeline/attach-file/', {
            'meeting_id': str(m.pk),
            'file_type': 'policy',
            'file_id': str(self.policy.pk),
        })
        m.refresh_from_db()
        self.assertEqual(m.agenda_items.count(), 0)
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.DRAFT)

        # Attach matching OpeningRequest -> auto-moves DRAFT (Sub 2) -> UNDER_PREPARATION (Sub 3)!
        op = OpeningRequest.objects.create(
            request_number='PIPE-OP-77',
            institution=self.inst,
            entity_type=OpeningRequest.EntityType.BACHELOR_PROGRAM,
            proposed_name='بكالوريوس هندسة الروبوتات',
            stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
            dg_technical_reviewed_by=self.dg_acc,
            dg_technical_review_notes='توصية فنية ممتازة.',
        )
        self.client.post('/decisions/pipeline/attach-file/', {
            'meeting_id': str(m.pk),
            'file_type': 'opening',
            'file_id': str(op.pk),
        })
        m.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.UNDER_PREPARATION)
        ag_item = m.agenda_items.first()
        self.assertIsNotNone(ag_item)

        # Detach last item -> returns file to Sub 1 AND reverts meeting back to DRAFT (Sub 2)!
        self.client.post(f'/decisions/pipeline/meetings/{m.pk}/detach/{ag_item.pk}/')
        m.refresh_from_db(); op.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.DRAFT)
        self.assertIsNone(op.docketed_meeting)

        # Re-attach -> Sub 3 shows COI hint for bm_conflicted -> invite bm1 -> bm1 sees Sub 1 & accepts -> Chairman Sub 4a -> Start -> bm1 Sub 2 votes -> End -> Chairman Sub 5 + bm1 Sub 3!
        self.client.post('/decisions/pipeline/attach-file/', {
            'meeting_id': str(m.pk),
            'file_type': 'opening',
            'file_id': str(op.pk),
        })
        r_s3 = self.client.get('/decisions/chairman-hub/?section=1&sub=3')
        self.assertIn('تنبيه COI', r_s3.content.decode('utf-8'))

        self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm1.pk)], 'from_hub': '1'})
        self.client.force_login(self.bm1)
        r_bm1 = self.client.get('/decisions/board-member-hub/?section=1&sub=1')
        self.assertIn('PIPE-FULL-2026', r_bm1.content.decode('utf-8'))
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/', {'from_hub': '1'})

        self.client.force_login(self.chairman)
        r_s4a = self.client.get('/decisions/chairman-hub/?section=1&sub=4')
        self.assertIn('بدء الجلسة وفتح التصويت السري الآن', r_s4a.content.decode('utf-8'))
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/start/', {'from_hub': '1'})

        self.client.force_login(self.bm1)
        r_bm2 = self.client.get('/decisions/board-member-hub/?section=1&sub=2')
        self.assertIn('PIPE-FULL-2026', r_bm2.content.decode('utf-8'))
        ballot = CouncilBallot.objects.get(meeting=m)
        self.client.post(f'/decisions/phase3/ballots/{ballot.pk}/vote/', {'vote_choice': 'FULL', 'from_hub': '1'})

        self.client.force_login(self.chairman)
        r_end = self.client.post(f'/decisions/phase3/meetings/{m.pk}/end/', {'from_hub': '1'})
        self.assertEqual(r_end.status_code, 302)
        self.assertIn('sub=5', r_end['Location'])
        r_s5 = self.client.get('/decisions/chairman-hub/?section=1&sub=5&scope=ESTABLISHMENT')
        self.assertIn('PIPE-OP-77', r_s5.content.decode('utf-8'))

        # Board Member Sub 3 shows concluded session report
        self.client.force_login(self.bm1)
        r_bm3 = self.client.get('/decisions/board-member-hub/?section=1&sub=3')
        self.assertIn('PIPE-FULL-2026', r_bm3.content.decode('utf-8'))

        # 3. Return incoming file to sender + StandardVersion final decision
        self.client.force_login(self.chairman)
        sv = StandardVersion.objects.create(
            track=AccreditationTrackType.PROGRAMMATIC,
            title='دليل المعايير البرامجية المحدّث',
            version_number='3.0',
            status=StandardVersion.VersionStatus.UNDER_REVIEW,
        )
        r_ret = self.client.post('/decisions/pipeline/return-file/', {
            'file_type': 'standard_version',
            'file_id': str(sv.pk),
            'return_reason': 'يرجى استكمال جدول الأوزان.',
        })
        self.assertEqual(r_ret.status_code, 302)
        sv.refresh_from_db()
        self.assertEqual(sv.status, StandardVersion.VersionStatus.DRAFT)

        # Re-submit & activate via pipeline_decide_standard_version
        sv.status = StandardVersion.VersionStatus.UNDER_REVIEW
        sv.save(update_fields=['status'])
        self.client.post(f'/decisions/pipeline/standards/{sv.pk}/decide/', {
            'standard_action': 'ACTIVATE',
            'adoption_decree': 'قرار-معايير-2026-99',
        })
        sv.refresh_from_db()
        self.assertEqual(sv.status, StandardVersion.VersionStatus.ACTIVE)

        # 4. Legacy routes redirect cleanly to unified hubs & unified room
        r_ws = self.client.get('/decisions/workspace/')
        self.assertEqual(r_ws.status_code, 302)
        self.assertIn('/decisions/chairman-hub/', r_ws['Location'])
        r_md = self.client.get(f'/decisions/meetings/{m.pk}/')
        self.assertEqual(r_md.status_code, 302)
        self.assertIn(f'/decisions/phase3/meetings/{m.pk}/', r_md['Location'])

        self.client.force_login(self.bm1)
        r_ws_bm = self.client.get('/decisions/workspace/')
        self.assertEqual(r_ws_bm.status_code, 302)
        self.assertIn('/decisions/board-member-hub/', r_ws_bm['Location'])

    def test_external_panel_completed_session_results_and_finalize(self):
        """
        Regression test for:
        1) Finalizing ExternalPanelProposal AFTER ending the council session (meeting.status == COMPLETED)
           MUST succeed when quorum is met and all candidates have votes (never fail with 'قبل اكتمال النصاب وبدء الجلسة').
        2) Session Results Report, Chairman Hub Sub 5, Meeting Minutes Print, and Sub 4-b live progress
           MUST display detailed per-member ExternalPanelProposal voting tallies and percentages.
        """
        from apps.accreditation.models import (
            ExternalPanelProposal,
            ExternalPanelProposalMember,
            PanelMemberBoardVote,
        )
        from apps.decisions.models import CouncilAgendaItem, CouncilMeetingMinutes

        rev1 = User.objects.create_user(
            username='ext_rev_reg1', password='p', role=User.Roles.EXTERNAL_REVIEWER,
            first_name='أ.د. صالح', last_name='المرشح الأول',
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        rev2 = User.objects.create_user(
            username='ext_rev_reg2', password='p', role=User.Roles.EXTERNAL_REVIEWER,
            first_name='د. منى', last_name='المرشح الثاني',
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        app = AccreditationApplication.objects.create(
            application_number='CAQA-PNL-REG-001',
            institution=self.inst,
            track=AccreditationTrackType.INSTITUTIONAL,
            status=ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN,
            applicant_user=self.dg_acc,
        )
        prop = ExternalPanelProposal.objects.create(
            application=app,
            proposal_number='PNL-REG-2026-01',
            proposed_by=self.dg_acc,
            status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
            proposal_rationale='فريق تقييم خارجي متكامل للتأكد من استيفاء المعايير.',
        )
        pm1 = ExternalPanelProposalMember.objects.create(
            proposal=prop, user=rev1, is_chair=True, specialization_note='إدارة أكاديمية',
        )
        pm2 = ExternalPanelProposalMember.objects.create(
            proposal=prop, user=rev2, is_chair=False, specialization_note='ضمان جودة',
        )

        # 1. Create EXTERNAL_PANEL session, attach proposal, invite bm1, bm1 accepts, Chairman starts
        self.client.force_login(self.chairman)
        r_cd = self.client.post('/decisions/pipeline/meetings/create-draft/', {
            'title': 'جلسة اعتماد فريق المراجعة الخارجية',
            'meeting_number': 'PNL-SESS-2026',
            'session_scope': CouncilMeeting.SessionScope.EXTERNAL_PANEL,
            'quorum_required': '2',
            'meeting_date': str(timezone.localdate()),
        })
        self.assertEqual(r_cd.status_code, 302)
        m = CouncilMeeting.objects.get(meeting_number='PNL-SESS-2026')
        self.client.post('/decisions/pipeline/attach-file/', {
            'meeting_id': str(m.pk),
            'file_type': 'panel_proposal',
            'file_id': str(prop.pk),
        })
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/invite/', {'member_ids': [str(self.bm1.pk)], 'from_hub': '1'})
        self.client.force_login(self.bm1)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/accept/', {'from_hub': '1'})

        self.client.force_login(self.chairman)
        self.client.post(f'/decisions/phase3/meetings/{m.pk}/start/', {'from_hub': '1'})
        m.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.IN_SESSION)

        # 2. Both Chairman and bm1 vote APPROVE on all candidates
        self.client.post(f'/accreditation/phase3/proposal/{prop.pk}/vote/', {
            f'vote_{pm1.pk}': 'APPROVE',
            f'vote_{pm2.pk}': 'APPROVE',
        })
        self.client.force_login(self.bm1)
        self.client.post(f'/accreditation/phase3/proposal/{prop.pk}/vote/', {
            f'vote_{pm1.pk}': 'APPROVE',
            f'vote_{pm2.pk}': 'APPROVE',
        })
        self.assertEqual(PanelMemberBoardVote.objects.filter(proposal_member=pm1).count(), 2)

        # Sub 4-b live progress shows distinct panel voters
        self.client.force_login(self.chairman)
        r_s4 = self.client.get('/decisions/chairman-hub/?section=1&sub=4')
        html_s4 = r_s4.content.decode('utf-8')
        self.assertIn('PNL-REG-2026-01', html_s4)
        self.assertIn('صوّت 2 من 2', html_s4)

        # 3. Chairman ends session BEFORE finalizing panel vote -> meeting becomes COMPLETED
        r_end = self.client.post(f'/decisions/phase3/meetings/{m.pk}/end/', {'from_hub': '1'})
        self.assertEqual(r_end.status_code, 302)
        m.refresh_from_db()
        self.assertEqual(m.status, CouncilMeeting.MeetingStatus.COMPLETED)

        # Minutes contain candidate tallies & agenda item is no longer stuck on VOTING_OPEN
        mins = CouncilMeetingMinutes.objects.get(meeting=m)
        self.assertIn('أ.د. صالح', mins.decisions_record)
        self.assertIn('موافق (2', mins.decisions_record)
        ag_item = CouncilAgendaItem.objects.get(meeting=m, panel_proposal=prop)
        self.assertNotEqual(ag_item.status, CouncilAgendaItem.ItemStatus.VOTING_OPEN)

        # 4. Session Results Report & Sub 5 & Minutes Print ALL display panel voting results!
        r_rep = self.client.get(f'/decisions/phase3/meetings/{m.pk}/results-report/')
        self.assertEqual(r_rep.status_code, 200)
        html_rep = r_rep.content.decode('utf-8')
        self.assertNotIn('لم يُفتح أو يُفرز اقتراع لهذا البند بعد.', html_rep)
        self.assertIn('أ.د. صالح', html_rep)
        self.assertIn('100.0%', html_rep)
        self.assertIn('اعتماد النتيجة النهائية للفريق وإرسالها لمدير عام الاعتماد', html_rep)

        r_sub5 = self.client.get('/decisions/chairman-hub/?section=1&sub=5&scope=EXTERNAL_PANEL')
        self.assertEqual(r_sub5.status_code, 200)
        html_sub5 = r_sub5.content.decode('utf-8')
        self.assertIn('أ.د. صالح', html_sub5)
        self.assertIn('اعتماد النتيجة النهائية للفريق وإرسالها لمدير عام الاعتماد', html_sub5)

        r_min = self.client.get(f'/decisions/meetings/{m.pk}/minutes/print/')
        self.assertEqual(r_min.status_code, 200)
        self.assertIn('أ.د. صالح', r_min.content.decode('utf-8'))

        # 5. Finalizing panel vote AFTER session COMPLETED succeeds cleanly!
        r_fin = self.client.post(f'/accreditation/phase3/proposal/{prop.pk}/finalize-voting/', {'from_report': '1'})
        self.assertEqual(r_fin.status_code, 302)
        prop.refresh_from_db()
        app.refresh_from_db()
        ag_item.refresh_from_db()
        mins.refresh_from_db()
        self.assertEqual(prop.status, ExternalPanelProposal.ProposalStatus.APPROVED)
        self.assertEqual(app.status, ApplicationStatus.PANEL_PENDING_COI)
        self.assertEqual(ag_item.status, CouncilAgendaItem.ItemStatus.DECIDED)
        self.assertIn('نتيجة الفرز النهائي لفريق التقييم الخارجي', mins.decisions_record)
