"""
مسار المرحلة الثالثة المحدّث لدورة الاعتماد الأكاديمي (مجلس الاعتماد الأكاديمي اليمني):
==================================================================================
1. الفحص الإداري الأولي للجاهزية واستيفاء الشكل والمرفقات بواسطة مدير عام الاعتماد والترخيص
   (مع خيار القبول أو الإعادة للجامعة لاستكمال النواقص خلال مهلة + توصية اختيارية بالدعم الفني).
2. اقتراح رئيس وأعضاء فريق التقييم (المراجعين) الخارجي بواسطة مدير عام الاعتماد والترخيص
   مع فرض «جدار تضارب المصالح الصارم» (حظر مشاركة أعضاء الدعم الفني ومنسوبي الجامعة نفسها).
3. اعتماد الفريق في جلسة مجلس الإدارة مكتملة النصاب (أو التصويت بالتمرير للبدلاء) بتصويت فردي
   (موافق / معترض) لكل عضو، واستبدال المرفوضين وإعادة التصويت حتى الاعتماد النهائي.
4. إرسال خطابات التكليف من مدير عام الاعتماد -> قبول وتوقيع «إقرار النزاهة» من جميع أعضاء الفريق
   -> إطلاق وإرسال ملفات التقييم الذاتي والشواهد للفريق لبدء المرحلة الرابعة (المراجعة المكتبية الفنية).
"""
from datetime import timedelta
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.core.exceptions import ValidationError

from apps.accounts.models import User, record_audit_log, send_notification
from apps.decisions.models import CouncilMeeting, CouncilMeetingAttendance, CouncilAgendaItem
from apps.standards.models import AccreditationTrackType
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    InitialReadinessCheck,
    ReadinessVerificationCommittee,
    PreliminaryDeskReviewTeam,
    ReviewerDeskReport,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    PanelMemberBoardVote,
    TechnicalSupportEngagement,
    ReviewTeam,
    ReviewTeamMember,
    ConflictOfInterestDeclaration,
)
from .workflow import WorkflowEngine
from .phase1_views import (
    is_authorized_quality_officer,
    is_authorized_university_president,
    is_authorized_dg_accreditation,
    get_university_presidents_for_app,
    get_quality_officers_for_app,
    get_dg_accreditation_users,
)
from .caqa_phase1_views import (
    _dedupe,
    is_authorized_chairman,
    get_council_chairman_users,
    get_secretary_general_users,
)


VOTING_BOARD_ROLES = [
    User.Roles.COUNCIL_CHAIRMAN,
    User.Roles.COUNCIL_VICE_CHAIRMAN,
    User.Roles.BOARD_MEMBER,
]


def _get_active_voting_board_members():
    return list(
        User.objects.filter(
            role__in=VOTING_BOARD_ROLES,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('id')
    )


def _is_voting_board_member(user):
    return bool(
        user and user.is_authenticated
        and user.role in VOTING_BOARD_ROLES
        and user.approval_status == User.ApprovalStatus.APPROVED
    )


def _is_readiness_committee_member(user, application):
    """
    فصل صلاحيات صارم للمرحلة (ب — دليل 2022م ص58):
    تقتصر صلاحية تعبئة استمارة التحقق من الجاهزية (أكتوبر 2024م) ورفع التوصية لرئيس المجلس حصراً
    على أعضاء «لجنة التحقق من الجاهزية» المشكّلة من رئيس المجلس (بعد اجتياز جدار COI Firewall)،
    ويُحظر تماماً على «مدير عام الاعتماد والترخيص» التعديل أو الرفع (للاطلاع والمتابعة فقط).
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if user.role == User.Roles.DG_ACCREDITATION:
        return False
    comm = getattr(application, 'readiness_verification_committee', None)
    if not comm or not comm.is_member(user):
        return False
    if user.id in TechnicalSupportEngagement.get_conflicted_user_ids(application):
        return False
    if user.institution_id and user.institution_id == application.institution_id:
        return False
    return True


def _can_view_phase3(user, application):
    if not user or not user.is_authenticated:
        return False
    if user.role == User.Roles.GRIEVANCE_COMMITTEE_MEMBER and not user.is_superuser:
        return False
    if user.is_superuser:
        return True
    if user.role in [
        User.Roles.COUNCIL_CHAIRMAN,
        User.Roles.COUNCIL_VICE_CHAIRMAN,
        User.Roles.BOARD_MEMBER,
        User.Roles.COUNCIL_SECRETARY_GENERAL,
        User.Roles.COUNCIL_SECRETARY,
        User.Roles.DG_ACCREDITATION,
        User.Roles.DG_QUALITY,
        User.Roles.LEGAL_DIRECTOR,
        User.Roles.ADMIN,
    ]:
        return True
    if (
        is_authorized_quality_officer(user, application)
        or is_authorized_university_president(user, application)
    ):
        return True
    readiness_comm = getattr(application, 'readiness_verification_committee', None)
    if readiness_comm and readiness_comm.is_member(user):
        return True
    if ExternalPanelProposalMember.objects.filter(proposal__application=application, user=user).exists():
        return True
    prelim_team = getattr(application, 'preliminary_desk_team', None)
    if prelim_team and prelim_team.is_member(user):
        return True
    if application.council_coordinator_id and application.council_coordinator_id == user.id:
        return True
    return False


def _validate_external_candidate(application, candidate_user, conflicted_ts_ids, require_certified=True):
    """يتحقق من أهلية المرشح للفريق الخارجي واعتماده كـمقيم معتمد وخلوّه من تضارب المصالح (دليل 2022م ص59)."""
    if not candidate_user or not candidate_user.is_active:
        return False, "حساب المرشح غير مفعّل."
    if candidate_user.id in conflicted_ts_ids:
        return (
            False,
            f"حظر تضارب مصالح (COI Firewall): لا يجوز ترشيح ({candidate_user.get_full_name() or candidate_user.username}) "
            "في فريق التقييم الخارجي لمشاركته السابقة في فريق الدعم الفني لنفس الطلب."
        )
    if candidate_user.institution_id and candidate_user.institution_id == application.institution_id:
        return (
            False,
            f"حظر تضارب مصالح: ({candidate_user.get_full_name() or candidate_user.username}) من منسوبي نفس الجامعة المتقدمة للاعتماد."
        )
    if (
        require_certified
        and candidate_user.role == User.Roles.EXTERNAL_REVIEWER
        and not getattr(candidate_user, 'is_certified_evaluator', False)
    ):
        return (
            False,
            f"ضابط اعتماد المقيم الخارجي (دليل 2022م ص59): المرشح ({candidate_user.get_full_name() or candidate_user.username}) "
            "غير مسجّل كـ«مقيم خارجي معتمد» في سجل المجلس (`is_certified_evaluator=True`)."
        )
    return True, ""


def _sync_approved_proposal_to_review_team(proposal):
    """يزامن أعضاء الفريق المعتمد من مجلس الإدارة إلى ReviewTeam/ReviewTeamMember لتوافق المراحل التالية."""
    app = proposal.application
    approved_members = list(
        proposal.proposed_members.filter(
            status=ExternalPanelProposalMember.MemberStatus.APPROVED
        ).select_related('user')
    )
    chair_row = next((m for m in approved_members if m.is_chair), None)
    if not chair_row:
        return None

    team, created = ReviewTeam.objects.get_or_create(
        application=app,
        defaults={
            'decree_number': proposal.proposal_number,
            'formation_date': timezone.localdate(),
            'chairperson': chair_row.user,
        },
    )
    if not created:
        team.decree_number = proposal.proposal_number
        team.formation_date = timezone.localdate()
        team.chairperson = chair_row.user
        team.save(update_fields=['decree_number', 'formation_date', 'chairperson'])

    team.members.all().delete()
    for m in approved_members:
        ReviewTeamMember.objects.create(
            team=team,
            user=m.user,
            role_in_team=(
                ReviewTeamMember.PanelRole.CHAIRPERSON
                if m.is_chair
                else ReviewTeamMember.PanelRole.SUBJECT_SPECIALIST
            ),
            conflict_of_interest_signed=bool(m.coi_signed_at),
        )
    return team


@login_required
def caqa_phase3_console(request, pk):
    """
    الواجهة الموحدة للمرحلة الثالثة:
    1. الفحص الإداري الأولي للجاهزية (مدير عام الاعتماد والترخيص)
    2. اقتراح فريق التقييم الخارجي مع جدار حظر أعضاء الدعم الفني
    3. جلسة مجلس الإدارة المكتملة النصاب (أو التمرير) والتصويت الفردي + الاستبدال
    4. خطابات التكليف، توقيع إقرار النزاهة، وإطلاق التقييم الذاتي والشواهد للفريق.
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=pk,
    )
    if not _can_view_phase3(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على مسار المرحلة الثالثة لهذا الطلب.")

    all_readiness = list(application.initial_readiness_checks.select_related('checked_by', 'chairman_approved_by').order_by('-checked_at'))
    draft_readiness = next((c for c in all_readiness if c.is_draft), None)
    readiness_checks = [c for c in all_readiness if not c.is_draft]
    latest_readiness = readiness_checks[0] if readiness_checks else None
    readiness_passed = bool(
        latest_readiness
        and latest_readiness.result == InitialReadinessCheck.ReadinessResult.READY
        and latest_readiness.chairman_approval_status == 'APPROVED'
    )
    readiness_pending_chairman = bool(
        latest_readiness
        and (
            latest_readiness.chairman_approval_status == 'PENDING'
            or application.status == ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL
        )
    )
    # مهلة الـ 30 يوماً النظامية للجنة التحقق من الجاهزية (دليل 2022م ص58)
    readiness_committee = getattr(application, 'readiness_verification_committee', None)
    ssr_obj = getattr(application, 'self_study_report', None)
    readiness_30d_deadline = None
    readiness_days_remaining = None
    if readiness_committee and readiness_committee.due_date:
        readiness_30d_deadline = readiness_committee.due_date
        readiness_days_remaining = (readiness_30d_deadline - timezone.localdate()).days
    elif ssr_obj:
        base_dt = (ssr_obj.ssr_submitted_at or ssr_obj.updated_at)
        if base_dt:
            readiness_30d_deadline = base_dt.date() + timedelta(days=30)
            readiness_days_remaining = (readiness_30d_deadline - timezone.localdate()).days

    proposal = (
        application.panel_proposals.select_related('proposed_by', 'council_meeting')
        .prefetch_related('proposed_members__user', 'proposed_members__board_votes__voter')
        .order_by('-proposed_at')
        .first()
    )

    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    # قائمة المحكمين/الخبراء المؤهلين مع استبعاد أعضاء الدعم الفني ومنسوبي الجامعة
    all_reviewers = list(
        User.objects.filter(
            role=User.Roles.EXTERNAL_REVIEWER,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('first_name', 'username')
    )
    eligible_reviewers = [
        u for u in all_reviewers
        if (u.id not in conflicted_ts_ids) and (u.institution_id != application.institution_id)
    ]
    blocked_reviewers = [
        u for u in all_reviewers
        if (u.id in conflicted_ts_ids) or (u.institution_id == application.institution_id)
    ]

    user = request.user
    is_dg_acc = is_authorized_dg_accreditation(user)
    is_chair = is_authorized_chairman(user)
    is_board_voter = _is_voting_board_member(user)

    preliminary_team = getattr(application, 'preliminary_desk_team', None)
    desk_report = getattr(application, 'reviewer_desk_report', None)
    prelim_report_chairman_received = bool(desk_report and desk_report.chairman_reviewed_at)
    coordinator_candidates = list(
        User.objects.filter(
            role__in=[
                User.Roles.COUNCIL_SECRETARY,
                User.Roles.COUNCIL_SECRETARY_GENERAL,
                User.Roles.DG_QUALITY,
                User.Roles.BOARD_MEMBER,
                User.Roles.COUNCIL_CHAIRMAN,
            ],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('role', 'first_name')
    )

    from .readiness_2024_service import get_eligible_readiness_committee_users
    eligible_readiness_committee_users = (
        get_eligible_readiness_committee_users(application)
        if is_chair and application.status in (
            ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
            ApplicationStatus.INITIAL_READINESS_CHECK,
        )
        else []
    )
    # قائمة المرشحين لفريق المراجعة المكتبية الأولية (المرحلة ت): المحكمون المعتمدون + أعضاء المجلس/نائب الرئيس/مدير الجودة
    # مع استبعاد مدير عام الاعتماد ومنسوبي الجامعة وفريق الدعم الفني (COI Firewall)
    eligible_prelim_team_users = []
    if is_chair and application.status == ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION:
        prelim_candidates_qs = User.objects.filter(
            role__in=[
                User.Roles.EXTERNAL_REVIEWER,
                User.Roles.BOARD_MEMBER,
                User.Roles.COUNCIL_VICE_CHAIRMAN,
                User.Roles.DG_QUALITY,
            ],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('role', 'first_name', 'username')
        for cand in prelim_candidates_qs:
            if cand.id in conflicted_ts_ids:
                continue
            if cand.institution_id and cand.institution_id == application.institution_id:
                continue
            if cand.role == User.Roles.EXTERNAL_REVIEWER and not getattr(cand, 'is_certified_evaluator', False):
                continue
            eligible_prelim_team_users.append(cand)
    is_readiness_committee_member = _is_readiness_committee_member(user, application)
    can_chairman_form_readiness_committee = (
        is_chair
        and application.status in (
            ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
            ApplicationStatus.INITIAL_READINESS_CHECK,
        )
        and not readiness_passed
    )
    can_run_readiness_check = (
        is_readiness_committee_member
        and application.status == ApplicationStatus.INITIAL_READINESS_CHECK
        and not readiness_passed
    )
    can_chairman_approve_readiness = (
        is_chair
        and readiness_pending_chairman
        and bool(latest_readiness)
        and application.status == ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL
    )
    can_chairman_form_prelim_team = (
        is_chair
        and application.status == ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION
    )
    can_chairman_receive_prelim_report = (
        is_chair
        and application.status == ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN
        and bool(desk_report)
        and not prelim_report_chairman_received
    )
    # اقتراح فريق المراجعة الخارجية (المرحلة ث): بعد اعتماد الجاهزية (وإذا كان هناك مسار مرحلة ت فيُشترط استلام رئيس المجلس للتقرير الأولي أولاً)
    can_propose_panel = (
        is_dg_acc
        and readiness_passed
        and proposal is None
        and (
            (application.status == ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN and prelim_report_chairman_received)
            or (application.status == ApplicationStatus.INITIAL_READINESS_CHECK and preliminary_team is None)
        )
    )
    can_chairman_open_voting = (
        is_chair
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN
    )

    meeting = proposal.council_meeting if proposal else None
    meeting_quorum_required = meeting.effective_quorum_required() if meeting else 0
    meeting_confirmed_count = meeting.confirmed_attendance_count() if meeting else 0
    meeting_quorum_met = meeting.is_quorum_met() if meeting else False
    my_attendance = (
        CouncilMeetingAttendance.objects.filter(meeting=meeting, member=user).first()
        if (meeting and is_board_voter) else None
    )

    can_confirm_attendance = (
        bool(meeting)
        and proposal
        and proposal.voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION
        and proposal.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
        and is_board_voter
        and meeting.status in [CouncilMeeting.MeetingStatus.INVITATIONS_SENT, CouncilMeeting.MeetingStatus.IN_SESSION]
    )
    can_start_meeting = (
        is_chair
        and bool(meeting)
        and proposal
        and proposal.voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION
        and proposal.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
        and meeting.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT
    )

    can_vote_members = False
    if proposal and proposal.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING and is_board_voter:
        if proposal.voting_mode == ExternalPanelProposal.VotingMode.CIRCULATION_VOTE:
            can_vote_members = True
        elif meeting and meeting.status == CouncilMeeting.MeetingStatus.IN_SESSION and meeting_quorum_met:
            if my_attendance and my_attendance.is_eligible_voter():
                can_vote_members = True

    can_finalize_voting = (
        is_chair
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
    )
    # تطبيق قاعدة الموافقة الضمنية للجامعة تلقائياً عند انقضاء مهلة الأسبوع (7 أيام — دليل 2022 ص59)
    if (
        proposal
        and proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.PENDING
        and proposal.university_objection_deadline
        and timezone.localdate() > proposal.university_objection_deadline
    ):
        proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.DEEMED_APPROVED
        proposal.save(update_fields=['university_response_status'])

    can_dg_replace = (
        is_dg_acc
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT
    )
    can_notify_university_panel = (
        (is_dg_acc or is_chair)
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.APPROVED
        and proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.NOT_NOTIFIED
    )
    is_uni_rep = (
        is_authorized_university_president(user, application)
        or is_authorized_quality_officer(user, application)
        or user.is_superuser
    )
    can_university_respond_panel = (
        is_uni_rep
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.APPROVED
        and proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.PENDING
        and not proposal.is_university_cleared_for_appointment
    )
    can_chairman_decide_objection = (
        is_chair
        and bool(proposal)
        and proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.OBJECTED
        and proposal.objection_council_decision == 'PENDING'
    )
    # إخطار المؤسسة بأسماء الفريق (7 أيام) خطوة إلزامية قبل إرسال خطابات التكليف (دليل 2022م ص58–59)
    can_dg_send_appointments = (
        is_dg_acc
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.APPROVED
        and proposal.is_university_cleared_for_appointment
    )

    my_member_row = None
    approved_members = []
    all_coi_signed = False
    if proposal:
        approved_members = list(
            proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED)
        )
        all_coi_signed = bool(approved_members) and all(bool(m.coi_signed_at) for m in approved_members)
        my_member_row = next((m for m in approved_members if m.user_id == user.id), None)

    can_sign_my_coi = (
        bool(my_member_row)
        and proposal.status == ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT
        and not my_member_row.coi_signed_at
    )
    can_dg_release_ssr = (
        is_dg_acc
        and bool(proposal)
        and proposal.status == ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT
        and all_coi_signed
    )

    # تجهيز صفوف الأعضاء مع إحصاءات التصويت لكل عضو
    member_rows = []
    if proposal:
        for m in proposal.proposed_members.all():
            votes = list(m.board_votes.all())
            approves = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.APPROVE)
            objects = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.OBJECT)
            my_vote = next((v for v in votes if v.voter_id == user.id), None)
            member_rows.append({
                'member': m,
                'approves': approves,
                'objects': objects,
                'my_vote': my_vote,
            })

    from .internal_qa_bridge import build_internal_qa_snapshot
    internal_qa_snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )

    context = {
        'app': application,
        'internal_qa_snapshot': internal_qa_snapshot,
        'readiness_checks': readiness_checks,
        'draft_readiness': draft_readiness,
        'latest_readiness': latest_readiness,
        'readiness_passed': readiness_passed,
        'proposal': proposal,
        'member_rows': member_rows,
        'eligible_reviewers': eligible_reviewers,
        'blocked_reviewers': blocked_reviewers,
        'meeting': meeting,
        'meeting_quorum_required': meeting_quorum_required,
        'meeting_confirmed_count': meeting_confirmed_count,
        'meeting_quorum_met': meeting_quorum_met,
        'my_attendance': my_attendance,
        'can_run_readiness_check': can_run_readiness_check,
        'readiness_committee': readiness_committee,
        'eligible_readiness_committee_users': eligible_readiness_committee_users,
        'is_readiness_committee_member': is_readiness_committee_member,
        'can_chairman_form_readiness_committee': can_chairman_form_readiness_committee,
        'is_dg_acc': is_dg_acc,
        'readiness_pending_chairman': readiness_pending_chairman,
        'can_chairman_approve_readiness': can_chairman_approve_readiness,
        'readiness_30d_deadline': readiness_30d_deadline,
        'readiness_days_remaining': readiness_days_remaining,
        'readiness_result_choices': InitialReadinessCheck.ReadinessResult.choices,
        'preliminary_team': preliminary_team,
        'eligible_prelim_team_users': eligible_prelim_team_users,
        'desk_report': desk_report,
        'prelim_report_chairman_received': prelim_report_chairman_received,
        'coordinator_candidates': coordinator_candidates,
        'can_chairman_form_prelim_team': can_chairman_form_prelim_team,
        'can_chairman_receive_prelim_report': can_chairman_receive_prelim_report,
        'can_chairman_decide_objection': can_chairman_decide_objection,
        'can_propose_panel': can_propose_panel,
        'can_chairman_open_voting': can_chairman_open_voting,
        'can_confirm_attendance': can_confirm_attendance,
        'can_start_meeting': can_start_meeting,
        'can_vote_members': can_vote_members,
        'can_finalize_voting': can_finalize_voting,
        'can_dg_replace': can_dg_replace,
        'can_notify_university_panel': can_notify_university_panel,
        'can_university_respond_panel': can_university_respond_panel,
        'can_dg_send_appointments': can_dg_send_appointments,
        'my_member_row': my_member_row,
        'can_sign_my_coi': can_sign_my_coi,
        'all_coi_signed': all_coi_signed,
        'can_dg_release_ssr': can_dg_release_ssr,
        # 2024 Readiness Verification Form & Committee schema
        'readiness_foundational_items': _get_readiness_2024_ctx()['foundational'],
        'readiness_legal_items': _get_readiness_2024_ctx()['legal'],
        'readiness_ssr_18_items': _get_readiness_2024_ctx()['ssr_18'],
        'tri_scale_choices': _get_readiness_2024_ctx()['tri_scale'],
        'ssr_progress_stages': InitialReadinessCheck.SSRProgressStage.choices,
        'seven_letter_stepper': WorkflowEngine.get_seven_letter_stepper(application),
    }
    return render(request, 'accreditation/caqa_phase3_console.html', context)


def _get_readiness_2024_ctx():
    from .readiness_2024_schema import (
        READINESS_FOUNDATIONAL_6_ITEMS,
        READINESS_LEGAL_3_ITEMS,
        READINESS_SSR_18_ITEMS,
        TRI_SCALE_CHOICES,
    )
    return {
        'foundational': READINESS_FOUNDATIONAL_6_ITEMS,
        'legal': READINESS_LEGAL_3_ITEMS,
        'ssr_18': READINESS_SSR_18_ITEMS,
        'tri_scale': TRI_SCALE_CHOICES,
    }


@login_required
def phase3_chairman_form_readiness_committee(request, pk):
    """
    المرحلة (ب — دليل 2022م ص58 + فصل الصلاحيات الصارم):
    يشكّل «رئيس المجلس» حصراً «لجنة التحقق من الجاهزية» (ReadinessVerificationCommittee)
    من المحكمين المعتمدين أو أعضاء المجلس أو مدير عام الجودة، مع فرض جدار تضارب المصالح (COI Firewall)
    واستبعاد مدير عام الاعتماد والترخيص ومنسوبي الجامعة المتقدمة.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: تشكيل لجنة التحقق من الجاهزية (المرحلة ب) مخصص حصراً لرئيس المجلس."
        )

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status not in (
        ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
        ApplicationStatus.INITIAL_READINESS_CHECK,
    ):
        messages.warning(request, "هذا الطلب ليس في مرحلة تشكيل لجنة التحقق من الجاهزية (ب) حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    chair_id = request.POST.get('readiness_chair_user_id', '').strip()
    member_ids = request.POST.getlist('readiness_member_user_ids')
    formation_notes = request.POST.get('formation_notes', '').strip()

    if not chair_id.isdigit():
        messages.error(request, "يرجى اختيار رئيس لجنة التحقق من الجاهزية.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    chair_user = get_object_or_404(User, pk=int(chair_id))
    if chair_user.role == User.Roles.DG_ACCREDITATION:
        messages.error(request, "فصل صلاحيات صارم (المرحلة ب): لا يجوز تعيين مدير عام الاعتماد والترخيص في لجنة التحقق من الجاهزية.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)
    if chair_user.id in conflicted_ts_ids:
        messages.error(
            request,
            f"حظر تضارب المصالح (COI Firewall): ({chair_user.get_full_name() or chair_user.username}) شارك في فريق الدعم الفني لهذا الطلب."
        )
        return redirect('accreditation:caqa_phase3_console', pk=pk)
    if chair_user.institution_id and chair_user.institution_id == application.institution_id:
        messages.error(
            request,
            f"حظر تضارب المصالح: ({chair_user.get_full_name() or chair_user.username}) من منسوبي نفس الجامعة المتقدمة."
        )
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    valid_members = []
    for mid in member_ids:
        if not mid.isdigit() or int(mid) == chair_user.id:
            continue
        m_user = User.objects.filter(pk=int(mid), is_active=True).first()
        if not m_user:
            continue
        if m_user.role == User.Roles.DG_ACCREDITATION:
            messages.error(request, "فصل صلاحيات صارم (المرحلة ب): لا يجوز إشراك مدير عام الاعتماد والترخيص في لجنة التحقق من الجاهزية.")
            return redirect('accreditation:caqa_phase3_console', pk=pk)
        if m_user.id in conflicted_ts_ids:
            messages.error(
                request,
                f"حظر تضارب المصالح (COI Firewall): ({m_user.get_full_name() or m_user.username}) شارك في فريق الدعم الفني لهذا الطلب."
            )
            return redirect('accreditation:caqa_phase3_console', pk=pk)
        if m_user.institution_id and m_user.institution_id == application.institution_id:
            messages.error(
                request,
                f"حظر تضارب المصالح: ({m_user.get_full_name() or m_user.username}) من منسوبي نفس الجامعة المتقدمة."
            )
            return redirect('accreditation:caqa_phase3_console', pk=pk)
        valid_members.append(m_user)

    with transaction.atomic():
        due_date = timezone.localdate() + timedelta(days=30)
        committee, _ = ReadinessVerificationCommittee.objects.update_or_create(
            application=application,
            defaults={
                'formed_by': request.user,
                'chair_user': chair_user,
                'due_date': due_date,
                'formation_notes': formation_notes,
            },
        )
        committee.members.set(valid_members)

        if application.status == ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN:
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.INITIAL_READINESS_CHECK,
                user=request.user,
                reason=formation_notes or "إحالة رئيس المجلس لملف التقييم الذاتي وتشكيل لجنة التحقق من الجاهزية (المرحلة ب)",
                request=request,
            )

        for member in committee.get_all_users():
            send_notification(
                user=member,
                title=f"تكليف في لجنة التحقق من الجاهزية (المرحلة ب — ≤ 30ي) — {application.application_number}",
                message=(
                    f"شكّل رئيس المجلس «لجنة التحقق من الجاهزية» للطلب ({application.application_number} — {application.institution.name}) "
                    f"وكلفكم ضمن أعضائها (الموعد الأقصى: {due_date}). يرجى تعبئة استمارة التحقق (نموذج أكتوبر 2024م) ورفع التوصية لرئيس المجلس."
                ),
                url=f"/accreditation/{application.pk}/phase3/readiness-form/",
            )

        for dg in get_dg_accreditation_users():
            send_notification(
                user=dg,
                title=f"إشعار متابعة: تشكيل لجنة التحقق من الجاهزية (ب) — {application.application_number}",
                message=(
                    f"شكّل رئيس المجلس لجنة التحقق من الجاهزية لملف ({application.institution.name}) "
                    f"برئاسة ({chair_user.get_full_name() or chair_user.username}) وعضوية ({len(valid_members)}) أعضاء (للاطلاع والمتابعة)."
                ),
                url=f"/accreditation/{application.pk}/phase3/",
            )

        record_audit_log(
            user=request.user,
            action='CHAIRMAN_FORMED_READINESS_COMMITTEE',
            target_model='ReadinessVerificationCommittee',
            target_id=committee.pk,
            details=(
                f"شكّل رئيس المجلس لجنة التحقق من الجاهزية للطلب ({application.application_number}) "
                f"برئاسة ({chair_user.username}) وعضوية ({len(valid_members)}) أعضاء حتى ({due_date})."
            ),
            request=request,
        )

    messages.success(
        request,
        f"تم تشكيل «لجنة التحقق من الجاهزية» برئاسة ({chair_user.get_full_name() or chair_user.username}) "
        f"وعضوية ({len(valid_members)}) أعضاء بنجاح (المهلة النظامية: {due_date})."
    )
    return redirect('accreditation:caqa_phase3_console', pk=pk)


@login_required
def phase3_initial_readiness_check(request, pk):
    """
    الخطوة 1 من المرحلة الثالثة (نهاية المرحلة ب — دليل 2022م ص58):
    تقديم تقرير وتوصية «لجنة التحقق من الجاهزية» المشكّلة من رئيس المجلس حصراً
    (مفصول تماماً عن مدير عام الاعتماد والترخيص).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_readiness_committee_member(request.user, application):
        return HttpResponseForbidden(
            "غير مصرح لك: الفحص المكتبي والميداني للجاهزية (المرحلة ب) مخصص حصراً لأعضاء «لجنة التحقق من الجاهزية» "
            "المشكّلة من رئيس المجلس، ولا يملك مدير عام الاعتماد والترخيص صلاحية التعديل أو الرفع."
        )
    if application.status != ApplicationStatus.INITIAL_READINESS_CHECK:
        messages.warning(request, "هذا الطلب ليس في مرحلة الفحص الأولي للجاهزية حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    result = request.POST.get('result', InitialReadinessCheck.ReadinessResult.READY).strip()
    if result not in dict(InitialReadinessCheck.ReadinessResult.choices):
        result = InitialReadinessCheck.ReadinessResult.READY
    report_summary = request.POST.get('report_summary', '').strip()
    deficiency_notes = request.POST.get('deficiency_notes', '').strip()
    recommend_ts = bool(request.POST.get('recommend_technical_support'))
    try:
        deadline_days = max(1, min(90, int(request.POST.get('completion_deadline_days', 14))))
    except (ValueError, TypeError):
        deadline_days = 14

    if not report_summary:
        messages.error(request, "يرجى كتابة ملخص تقرير الفحص الأولي للجاهزية.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    if result in (
        InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED,
        InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
        InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y,
    ) and not deficiency_notes:
        messages.error(request, "يجب توضيح تفاصيل النواقص أو أسباب عدم الأهلية/التأجيل في التقرير المرسل للجامعة.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    from datetime import date as _date
    from .readiness_2024_schema import (
        READINESS_FOUNDATIONAL_6_ITEMS,
        READINESS_LEGAL_3_ITEMS,
        READINESS_SSR_18_ITEMS,
    )

    today = timezone.localdate()
    ssr = getattr(application, 'self_study_report', None)
    base_ssr_date = ssr.updated_at.date() if (ssr and ssr.updated_at) else today
    check_deadline_date = base_ssr_date + timedelta(days=30)
    deferral_until_date = (
        today + timedelta(days=deadline_days)
        if result == InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED
        else None
    )
    reverify_until_date = (
        today + timedelta(days=180)
        if result == InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY
        else None
    )
    ineligible_until_date = (
        today + timedelta(days=365)
        if result == InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y
        else None
    )
    if result == InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y:
        recommend_ts = True

    # استخراج بيانات نموذج ولجنة التحقق الميداني (أكتوبر 2024م)
    visit_date_raw = request.POST.get('readiness_visit_date', '').strip()
    readiness_visit_date = None
    if visit_date_raw:
        try:
            readiness_visit_date = _date.fromisoformat(visit_date_raw)
        except ValueError:
            readiness_visit_date = None

    is_second_visit = bool(request.POST.get('is_second_verification_visit'))
    readiness_comm = getattr(application, 'readiness_verification_committee', None)
    committee_chair_name = request.POST.get('committee_chair_name', '').strip()
    if not committee_chair_name and readiness_comm and readiness_comm.chair_user_id:
        committee_chair_name = readiness_comm.chair_user.get_full_name() or readiness_comm.chair_user.username
    committee_members = []
    if committee_chair_name:
        committee_members.append({'name': committee_chair_name, 'role': 'رئيس اللجنة'})
    for idx in (1, 2, 3):
        m_name = request.POST.get(f'committee_member_{idx}_name', '').strip()
        if m_name:
            committee_members.append({
                'name': m_name,
                'role': request.POST.get(f'committee_member_{idx}_role', 'عضو اللجنة').strip() or 'عضو اللجنة',
            })
    if len(committee_members) <= 1 and readiness_comm:
        for mu in readiness_comm.members.all():
            if mu.pk != readiness_comm.chair_user_id:
                committee_members.append({
                    'name': mu.get_full_name() or mu.username,
                    'role': mu.get_role_display(),
                })

    try:
        ssr_stage = int(request.POST.get('ssr_progress_stage', 4))
        if ssr_stage not in (1, 2, 3, 4):
            ssr_stage = 4
    except (ValueError, TypeError):
        ssr_stage = 4

    legal_checklist = {}
    for l_key, _ in READINESS_LEGAL_3_ITEMS:
        val = request.POST.get(f'legal_{l_key}', '').strip()
        if val in ('AVAILABLE', 'PARTIALLY_AVAILABLE', 'NOT_AVAILABLE'):
            legal_checklist[l_key] = val

    ssr_18_checklist = {}
    for s_key, _ in READINESS_SSR_18_ITEMS:
        val = request.POST.get(f'ssr18_{s_key}', '').strip()
        if val in ('AVAILABLE', 'PARTIALLY_AVAILABLE', 'NOT_AVAILABLE'):
            ssr_18_checklist[s_key] = val

    foundational_check = {}
    for f_code, _, _, _ in READINESS_FOUNDATIONAL_6_ITEMS:
        val = request.POST.get(f'found_{f_code}', '').strip()
        if val in ('AVAILABLE', 'NOT_AVAILABLE'):
            foundational_check[f_code] = val

    with transaction.atomic():
        chk = InitialReadinessCheck.objects.create(
            application=application,
            checked_by=request.user,
            docs_complete=bool(request.POST.get('docs_complete')),
            standards_formally_linked=bool(request.POST.get('standards_formally_linked')),
            attachments_verified=bool(request.POST.get('attachments_verified')),
            result=result,
            chairman_approval_status='PENDING',
            report_summary=report_summary,
            deficiency_notes=deficiency_notes,
            recommend_technical_support=recommend_ts,
            completion_deadline_days=deadline_days,
            check_deadline_date=check_deadline_date,
            deferral_until_date=deferral_until_date,
            reverify_until_date=reverify_until_date,
            ineligible_until_date=ineligible_until_date,
            readiness_visit_date=readiness_visit_date,
            is_second_verification_visit=is_second_visit,
            committee_chair_name=committee_chair_name,
            committee_members_list=committee_members,
            ssr_progress_stage=ssr_stage,
            legal_status_checklist=legal_checklist,
            ssr_readiness_18_items=ssr_18_checklist,
            foundational_attachments_check=foundational_check,
        )

        # توثيق زيارة لجنة التحقق تلقائياً في سجل الزيارات الـ 7 الرسمية عند تحديد تاريخ زيارة
        if readiness_visit_date:
            from apps.site_visits.models import AccreditationVisitRecord
            v_seq = AccreditationVisitRecord.objects.count() + 1
            members_str = ', '.join(f"{m['name']} ({m['role']})" for m in committee_members)
            AccreditationVisitRecord.objects.create(
                visit_code=f"VIS-VER-{application.pk}-{v_seq:03d}",
                application=application,
                institution=application.institution,
                visit_type=AccreditationVisitRecord.OfficialVisitType.VERIFICATION_TEAM,
                status=AccreditationVisitRecord.RecordStatus.COMPLETED,
                start_date=readiness_visit_date,
                end_date=readiness_visit_date,
                visit_location=(
                    f"{application.institution.name}"
                    + (f" — {application.college.name}" if application.college_id else "")
                ),
                objectives_and_scope=(
                    f"زيارة لجنة التحقق الميداني من الجاهزية {'(المرة الثانية) ' if is_second_visit else ''}"
                    f"— أعضاء اللجنة: {members_str or (request.user.get_full_name() or request.user.username)}"
                ),
                findings_report=report_summary,
                recommendations=deficiency_notes,
                ordered_by=request.user,
            )

        # وفق دليل 2022م (ص58): ترفع لجنة التحقق توصيتها إلى رئيس المجلس للاعتماد النهائي
        WorkflowEngine.execute_transition(
            application=application,
            target_status=ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL,
            user=request.user,
            reason=f"رفع توصية لجنة التحقق من الجاهزية ({chk.get_result_display()}) إلى رئيس المجلس للاعتماد النهائي (دليل 2022م ص58)",
            request=request,
        )

        for ch in get_council_chairman_users():
            send_notification(
                user=ch,
                title=f"توصية لجنة التحقق من الجاهزية بانتظار قرار رئيس المجلس — {application.application_number}",
                message=(
                    f"رفعت لجنة التحقق من الجاهزية تقريرها وتوصيتها ({chk.get_result_display()}) لجامعة ({application.institution.name}). "
                    f"يرجى الاطلاع واعتماد القرار النهائي (السير للمرحلة ت / التأجيل / عدم الأهلية عام كامل)."
                ),
                url=f"/accreditation/{application.pk}/phase3/",
            )

        messages.success(
            request,
            f"تم رفع تقرير وتوصية لجنة التحقق من الجاهزية ({chk.get_result_display()}) إلى رئيس المجلس للاعتماد النهائي وفق دليل 2022م (ص58)."
        )

        record_audit_log(
            user=request.user,
            action=f'INITIAL_READINESS_{result}',
            target_model='InitialReadinessCheck',
            target_id=chk.pk,
            details=f"رفع توصية الفحص الأولي للجاهزية للطلب ({application.application_number}) لرئيس المجلس: {result}",
            request=request,
        )

    return redirect('accreditation:caqa_phase3_console', pk=pk)


@login_required
def phase3_chairman_approve_readiness(request, pk, check_pk):
    """
    القرار السيادي لرئيس المجلس على توصية لجنة التحقق من الجاهزية (المرحلة ب — دليل 2022م ص58):
    - APPROVE + READY -> انتقال للطلب إلى المرحلة (ت) PENDING_DESK_REVIEW_TEAM_FORMATION (لتشكيل فريق المراجعة المكتبية من رئيس المجلس).
    - APPROVE + DEFICIENCY_RETURNED / DEFER_6M_REVERIFY -> فك قفل التقييم الذاتي وإرجاعه للجامعة للتأجيل ≤ 3 أو 6 أشهر.
    - APPROVE + INELIGIBLE_1Y -> انتقال الطلب إلى INELIGIBLE_1Y_COOLDOWN (حظر إعادة التقدم لمدة عام كامل).
    - RETURN_TO_COMMITTEE -> إرجاع التقرير للجنة التحقق لمزيد من التدقيق (INITIAL_READINESS_CHECK).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: اعتماد توصية لجنة التحقق من الجاهزية مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    chk = get_object_or_404(InitialReadinessCheck, pk=check_pk, application=application, is_draft=False)
    if application.status != ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار قرار رئيس المجلس على توصية لجنة التحقق حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    action = request.POST.get('chairman_action', 'APPROVE').strip().upper()
    chairman_notes = request.POST.get('chairman_notes', '').strip()
    override_result = request.POST.get('override_result', '').strip()
    final_result = (
        override_result
        if override_result in dict(InitialReadinessCheck.ReadinessResult.choices)
        else chk.result
    )

    ssr = getattr(application, 'self_study_report', None)
    today = timezone.localdate()

    with transaction.atomic():
        if action == 'RETURN_TO_COMMITTEE':
            chk.chairman_approval_status = 'RETURNED'
            chk.chairman_approved_by = request.user
            chk.chairman_approved_at = timezone.now()
            chk.chairman_approval_notes = chairman_notes or 'إرجاع التقرير للجنة التحقق لمزيد من الفحص.'
            chk.save(update_fields=[
                'chairman_approval_status', 'chairman_approved_by', 'chairman_approved_at',
                'chairman_approval_notes', 'updated_at',
            ])
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.INITIAL_READINESS_CHECK,
                user=request.user,
                reason=f"إرجاع تقرير الجاهزية من رئيس المجلس للجنة التحقق لمزيد من التدقيق: {chairman_notes}",
                request=request,
            )
            readiness_comm = getattr(application, 'readiness_verification_committee', None)
            if readiness_comm:
                for member in readiness_comm.get_all_users():
                    send_notification(
                        user=member,
                        title=f"إرجاع تقرير الجاهزية من رئيس المجلس للتدقيق — {application.application_number}",
                        message=f"أعاد رئيس المجلس تقرير الجاهزية للطلب ({application.application_number}) إلى لجنة التحقق لمزيد من التدقيق. الملاحظات: {chairman_notes}",
                        url=f"/accreditation/{application.pk}/phase3/readiness-form/",
                    )
            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"إشعار متابعة: إرجاع تقرير الجاهزية للجنة التحقق — {application.application_number}",
                    message=f"أعاد رئيس المجلس تقرير الجاهزية للطلب ({application.application_number}) إلى لجنة التحقق من الجاهزية لمزيد من التدقيق.",
                    url=f"/accreditation/{application.pk}/phase3/",
                )
            messages.info(request, "تم إرجاع تقرير الجاهزية إلى لجنة التحقق لمزيد من التدقيق.")
        else:
            chk.result = final_result
            chk.chairman_approval_status = 'APPROVED'
            chk.chairman_approved_by = request.user
            chk.chairman_approved_at = timezone.now()
            chk.chairman_approval_notes = chairman_notes
            if final_result == InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y and not chk.ineligible_until_date:
                chk.ineligible_until_date = today + timedelta(days=365)
            chk.save(update_fields=[
                'result', 'chairman_approval_status', 'chairman_approved_by',
                'chairman_approved_at', 'chairman_approval_notes', 'ineligible_until_date', 'updated_at',
            ])

            uni_recs = _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application)))

            if final_result == InitialReadinessCheck.ReadinessResult.READY:
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION,
                    user=request.user,
                    reason=(
                        f"اعتماد رئيس المجلس لتوصية لجنة التحقق بالسير في استكمال إجراءات الاعتماد "
                        f"والانتقال للمرحلة (ت) لتشكيل فريق المراجعة المكتبية الأولية (دليل 2022م ص58)"
                    ),
                    request=request,
                )
                for rec in uni_recs:
                    send_notification(
                        user=rec,
                        title=f"اعتماد رئيس المجلس للجاهزية والانتقال للمرحلة (ت) — {application.application_number}",
                        message=(
                            f"اعتمد رئيس المجلس توصية لجنة التحقق بالسير في استكمال إجراءات الاعتماد للطلب ({application.application_number}) "
                            f"والانتقال إلى المرحلة (ت): المراجعة المكتبية الفنية والتقرير الأولي."
                        ),
                        url=f"/accreditation/{application.pk}/phase3/",
                    )
                for staff in _dedupe(list(get_dg_accreditation_users()) + list(get_secretary_general_users())):
                    send_notification(
                        user=staff,
                        title=f"اعتماد رئيس المجلس للجاهزية (بدء المرحلة ت) — {application.application_number}",
                        message=f"اعتمد رئيس المجلس جاهزية ملف ({application.institution.name}) ودخل الطلب المرحلة (ت).",
                        url=f"/accreditation/{application.pk}/phase3/",
                    )
                messages.success(
                    request,
                    "تم اعتماد جاهزية المؤسسة/البرنامج وانتقال الطلب رسمياً إلى المرحلة (ت): تشكيل فريق المراجعة المكتبية الأولية."
                )
            elif final_result in (
                InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED,
                InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
            ):
                if ssr:
                    ssr.is_locked = False
                    ssr.save(update_fields=['is_locked', 'updated_at'])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
                    user=request.user,
                    reason=f"اعتماد رئيس المجلس لتأجيل السير ({chk.get_result_display()}) — {chairman_notes or chk.deficiency_notes}",
                    request=request,
                )
                for rec in uni_recs:
                    send_notification(
                        user=rec,
                        title=f"قرار رئيس المجلس بتأجيل السير لاستكمال الجاهزية — {application.application_number}",
                        message=(
                            f"اعتمد رئيس المجلس توصية لجنة التحقق ({chk.get_result_display()}) للطلب ({application.application_number}) "
                            f"وتم فتح ملف التقييم الذاتي لاستكمال الملاحظات: {chairman_notes or chk.deficiency_notes}"
                        ),
                        url=f"/accreditation/{application.pk}/phase2/",
                    )
                messages.warning(request, f"تم اعتماد قرار التأجيل ({chk.get_result_display()}) وإعادة فتح ملف التقييم الذاتي للجامعة.")
            else:
                # INELIGIBLE_1Y -> strict 1-year cooldown (Guide 2022 p.58)
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.INELIGIBLE_1Y_COOLDOWN,
                    user=request.user,
                    reason=(
                        f"اعتماد رئيس المجلس لقرار عدم أهلية المؤسسة للاعتماد في الوقت الراهن "
                        f"ومنع إعادة التقدم لمدة عام كامل حتى ({chk.ineligible_until_date}) — دليل 2022م ص58"
                    ),
                    request=request,
                )
                for rec in uni_recs:
                    send_notification(
                        user=rec,
                        title=f"قرار رئيس المجلس بعدم الأهلية حالياً (حظر إعادة التقدم عام كامل) — {application.application_number}",
                        message=(
                            f"اعتمد رئيس المجلس قرار عدم أهلية المؤسسة/البرنامج للاعتماد حالياً وفق دليل 2022م (ص58)، "
                            f"ومُنحت فرصة عام كامل حتى ({chk.ineligible_until_date}) للاستعداد قبل إعادة التقدم لعقد اتفاقية دعم فني من جديد. "
                            f"الملاحظات: {chairman_notes or chk.deficiency_notes}"
                        ),
                        url=f"/accreditation/{application.pk}/phase1/",
                    )
                messages.error(
                    request,
                    f"تم اعتماد قرار عدم الأهلية وإغلاق الطلب مع تفعيل الحظر النظامي لمدة عام كامل حتى ({chk.ineligible_until_date})."
                )

        record_audit_log(
            user=request.user,
            action=f'CHAIRMAN_READINESS_DECISION_{action}_{final_result}',
            target_model='InitialReadinessCheck',
            target_id=chk.pk,
            details=f"قرار رئيس المجلس على توصية الجاهزية للطلب ({application.application_number}): {action} -> {final_result}. {chairman_notes}",
            request=request,
        )

    return redirect('accreditation:caqa_phase3_console', pk=pk)



@login_required
def phase3_chairman_form_preliminary_team(request, pk):
    """
    المرحلة (ت — دليل 2022م ص58 + توجيه المستخدم الصارم):
    بعد اجتياز المرحلة (ب) واعتماد رئيس المجلس للجاهزية:
    يشكّل «رئيس المجلس» حصراً «فريق المراجعة المكتبية الأولية» (PreliminaryDeskReviewTeam)
    ويعيّن «منسّق المجلس مع المؤسسة» (council_coordinator) بمهلة تسليم التقرير الأولي ≤ 30 يوماً.
    ضابط صارم: مدير عام الاعتماد والترخيص غير مخوّل بتشكيل هذا الفريق أو تنفيذ الفحص الأولي في المرحلة (ت).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: تشكيل فريق المراجعة المكتبية الأولية (المرحلة ت) مخصص حصراً لرئيس المجلس."
        )

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION:
        messages.warning(request, "هذا الطلب ليس في مرحلة تشكيل فريق المراجعة المكتبية الأولية (المرحلة ت) حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    chair_id = request.POST.get('prelim_chair_user_id', '').strip()
    member_ids = request.POST.getlist('prelim_member_user_ids')
    coord_id = request.POST.get('council_coordinator_id', '').strip()
    formation_notes = request.POST.get('formation_notes', '').strip()

    if not chair_id.isdigit():
        messages.error(request, "يرجى اختيار رئيس فريق المراجعة المكتبية الأولية.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    chair_user = get_object_or_404(User, pk=int(chair_id))
    if chair_user.role == User.Roles.DG_ACCREDITATION:
        messages.error(request, "فصل صلاحيات صارم: لا يجوز تعيين مدير عام الاعتماد والترخيص في فريق المراجعة المكتبية الأولية (المرحلة ت).")
        return redirect('accreditation:caqa_phase3_console', pk=pk)
    ok, err = _validate_external_candidate(application, chair_user, conflicted_ts_ids, require_certified=True)
    if not ok:
        messages.error(request, err)
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    member_users = []
    seen = {chair_user.id}
    for mid in member_ids:
        if mid.isdigit() and int(mid) not in seen:
            u = get_object_or_404(User, pk=int(mid))
            if u.role == User.Roles.DG_ACCREDITATION:
                messages.error(request, "فصل صلاحيات صارم: لا يجوز تعيين مدير عام الاعتماد والترخيص في فريق المراجعة المكتبية الأولية (المرحلة ت).")
                return redirect('accreditation:caqa_phase3_console', pk=pk)
            ok, err = _validate_external_candidate(application, u, conflicted_ts_ids, require_certified=True)
            if not ok:
                messages.error(request, err)
                return redirect('accreditation:caqa_phase3_console', pk=pk)
            seen.add(u.id)
            member_users.append(u)

    coord_user = None
    if coord_id.isdigit():
        coord_user = User.objects.filter(pk=int(coord_id), is_active=True).first()
    if not coord_user:
        coord_user = request.user

    try:
        with transaction.atomic():
            now = timezone.now()
            due_date = timezone.localdate() + timedelta(days=30)
            team_code = f"CAQA-DESK-{now.year}-{application.pk:04d}"
            prelim_team, created = PreliminaryDeskReviewTeam.objects.update_or_create(
                application=application,
                defaults={
                    'formed_by': request.user,
                    'chair_user': chair_user,
                    'council_coordinator': coord_user,
                    'ssr_received_at': now,
                    'preliminary_due_date': due_date,
                    'formation_notes': formation_notes,
                },
            )
            prelim_team.members.set(member_users)

            application.council_coordinator = coord_user
            application.save(update_fields=['council_coordinator', 'updated_at'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
                user=request.user,
                reason=(
                    f"تشكيل فريق المراجعة المكتبية الأولية ({team_code}) من قِبل رئيس المجلس برئاسة "
                    f"({chair_user.get_full_name() or chair_user.username}) ومنسّق المجلس ({coord_user.get_full_name() or coord_user.username}) "
                    f"— موعد تسليم التقرير الأولي: {due_date} (≤ 30 يوماً — دليل 2022م ص58)"
                ),
                request=request,
            )

            all_team = _dedupe([chair_user] + member_users)
            for m_u in all_team:
                send_notification(
                    user=m_u,
                    title=f"تكليف في فريق المراجعة المكتبية الأولية (المرحلة ت) — {application.application_number}",
                    message=(
                        f"شكّل رئيس المجلس فريق المراجعة المكتبية الأولية ({team_code}) لجامعة ({application.institution.name}) "
                        f"وكلّفكم بفحص تقرير التقييم الذاتي والشواهد وطلب أي شواهد إضافية عبر منسّق المجلس "
                        f"({coord_user.get_full_name() or coord_user.username})، وتسليم التقرير الأولي لرئيس المجلس قبل ({due_date})."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
            if coord_user and coord_user.id != request.user.id:
                send_notification(
                    user=coord_user,
                    title=f"تعيينكم منسّقاً للمجلس في المرحلة (ت) — {application.application_number}",
                    message=(
                        f"عيّنكم رئيس المجلس منسّقاً بين فريق المراجعة المكتبية الأولية ({team_code}) وجامعة ({application.institution.name}) "
                        f"لمتابعة طلبات الشواهد والأدلة الإضافية."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"بدء المرحلة (ت): المراجعة المكتبية الأولية — {application.application_number}",
                    message=(
                        f"شكّل رئيس المجلس فريق المراجعة المكتبية الأولية لملف مؤسستكم؛ وسيكون التواصل حول أي شواهد "
                        f"إضافية عبر منسّق المجلس ({coord_user.get_full_name() or coord_user.username})."
                    ),
                    url=f"/accreditation/{application.pk}/phase3/",
                )

            record_audit_log(
                user=request.user,
                action='STAGE_T_PRELIMINARY_DESK_TEAM_FORMED',
                target_model='PreliminaryDeskReviewTeam',
                target_id=prelim_team.pk,
                details=(
                    f"شكّل رئيس المجلس فريق المراجعة المكتبية الأولية ({team_code}) للطلب ({application.application_number}) "
                    f"بعدد ({len(all_team)}) مقيمين معتمدين، ومنسّق المجلس ({coord_user.username})، وموعد تسليم ({due_date})."
                ),
                request=request,
            )
        messages.success(
            request,
            f"تم تشكيل فريق المراجعة المكتبية الأولية ({team_code}) وتعيين منسّق المجلس وبدأت مهلة التقرير الأولي (≤ 30 يوماً حتى {due_date})."
        )
    except ValidationError as e:
        messages.error(request, f"تعذر تشكيل فريق المراجعة المكتبية الأولية: {e.message}")

    return redirect('accreditation:caqa_phase3_console', pk=pk)


@login_required
def phase3_chairman_receive_preliminary_report(request, pk):
    """
    المرحلة (ت -> ث):
    رئيس المجلس يستلم التقرير الأولي من فريق المراجعة المكتبية الأولية،
    ويعتمده للضم التلقائي في الملف الجامع (المرحلة خ) ويوجّه بفتح المرحلة (ث) لاقتراح فريق المراجعة الخارجية
    (أو يعيده لفريق المراجعة الأولية لاستكمال ملاحظات).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: استلام واعتماد التقرير الأولي وتوجيه فتح المرحلة (ث) مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار استلام رئيس المجلس للتقرير الأولي حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    desk_report = getattr(application, 'reviewer_desk_report', None)
    prelim_team = getattr(application, 'preliminary_desk_team', None)
    if not desk_report:
        messages.error(request, "لا يوجد تقرير أولي مرفوع من فريق المراجعة المكتبية الأولية بعد.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    action = request.POST.get('prelim_chairman_action', 'ACCEPT_AND_OPEN_STAGE_TH').strip().upper()
    notes = request.POST.get('chairman_review_notes', '').strip()

    with transaction.atomic():
        now = timezone.now()
        if action == 'RETURN_TO_TEAM':
            desk_report.chairman_reviewed_by = request.user
            desk_report.chairman_review_notes = notes or 'إعادة التقرير الأولي لفريق المراجعة لاستكمال الملاحظات.'
            desk_report.save(update_fields=['chairman_reviewed_by', 'chairman_review_notes', 'updated_at'])
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
                user=request.user,
                reason=f"إرجاع التقرير الأولي من رئيس المجلس لفريق المراجعة المكتبية الأولية لاستكمال الملاحظات: {notes}",
                request=request,
            )
            if prelim_team:
                for m_u in _dedupe([prelim_team.chair_user] + list(prelim_team.members.all())):
                    send_notification(
                        user=m_u,
                        title=f"ملاحظات رئيس المجلس على التقرير الأولي — {application.application_number}",
                        message=f"أعاد رئيس المجلس التقرير الأولي لاستكمال الملاحظات التالية: {notes}",
                        url=f"/accreditation/{application.pk}/phase4-5/",
                    )
            messages.warning(request, "تم إرجاع التقرير الأولي إلى فريق المراجعة المكتبية الأولية لاستكمال الملاحظات.")
        else:
            desk_report.chairman_reviewed_by = request.user
            desk_report.chairman_reviewed_at = now
            desk_report.chairman_review_notes = notes or 'تم استلام واعتماد التقرير الأولي للضم في الملف الجامع وفتح المرحلة (ث).'
            desk_report.save(update_fields=['chairman_reviewed_by', 'chairman_reviewed_at', 'chairman_review_notes', 'updated_at'])

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"بدء المرحلة (ث): توجيه رئيس المجلس برفع مقترح فريق المراجعين الخارجيين — {application.application_number}",
                    message=(
                        f"استلم رئيس المجلس التقرير الأولي للمراجعة المكتبية لجامعة ({application.institution.name}) "
                        f"ووجّه برفع مقترح تشكيل فريق المراجعة الخارجية (مشفوعاً بتقرير الملفات) لعرضه على مجلس الإدارة للتصويت."
                    ),
                    url=f"/accreditation/{application.pk}/phase3/",
                )
            record_audit_log(
                user=request.user,
                action='STAGE_T_PRELIMINARY_REPORT_ACCEPTED_BY_CHAIRMAN',
                target_model='ReviewerDeskReport',
                target_id=desk_report.pk,
                details=f"استلم رئيس المجلس التقرير الأولي للطلب ({application.application_number}) وفتح المرحلة (ث) مع حفظه للملف الجامع (خ).",
                request=request,
            )
            messages.success(
                request,
                "تم استلام التقرير الأولي وحفظه تلقائياً للملف الجامع (المرحلة خ)، وتم فتح المرحلة (ث) لمدير عام الاعتماد لرفع مقترح فريق المراجعين الخارجيين."
            )

    return redirect('accreditation:caqa_phase3_console', pk=pk)


@login_required
def phase3_propose_panel(request, pk):
    """
    المرحلة (ث — دليل 2022م ص58–59):
    مدير عام الاعتماد والترخيص يرفع مقترح تشكيل فريق المراجعين الخارجيين (مشفوعاً بتقرير مضمون الملفات)
    مع التحقق من: ≥ 3 مقيمين للبرامجي / ≥ 5 للمؤسسي + اعتماد المقيم + خبرة ≥ 5 سنوات + جدار تضارب المصالح.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: اقتراح فريق التقييم الخارجي مخصص حصراً لمدير عام الاعتماد والترخيص.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status not in (
        ApplicationStatus.INITIAL_READINESS_CHECK,
        ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
    ):
        messages.warning(request, "الطلب ليس في مرحلة اقتراح فريق التقييم الخارجي (المرحلة ث) حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    latest_readiness = application.initial_readiness_checks.filter(is_draft=False).order_by('-checked_at').first()
    if not latest_readiness or latest_readiness.result != InitialReadinessCheck.ReadinessResult.READY or latest_readiness.chairman_approval_status != 'APPROVED':
        messages.error(request, "يجب اعتماد تقرير لجنة التحقق من الجاهزية بنتيجة (جاهز ومستوفٍ) من رئيس المجلس قبل اقتراح فريق المراجعة الخارجية.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    prelim_team = getattr(application, 'preliminary_desk_team', None)
    desk_report = getattr(application, 'reviewer_desk_report', None)
    if prelim_team and not (desk_report and desk_report.chairman_reviewed_at):
        messages.error(request, "ضابط المرحلة (ت): يجب تسليم التقرير الأولي من فريق المراجعة المكتبية واستلامه من رئيس المجلس أولاً قبل فتح المرحلة (ث).")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    chair_id = request.POST.get('chair_user_id', '').strip()
    member_ids = request.POST.getlist('member_user_ids')
    rationale = request.POST.get('proposal_rationale', '').strip()

    # ضوابط أهلية المراجعين الخارجيين وفق دليل أبريل 2022 (ص59): خبرة ≥ 5 سنوات + منصب قيادي حكومي لرئيس الفريق
    chair_exp_raw = request.POST.get('chair_experience_years', '').strip()
    members_exp_raw = request.POST.get('members_min_experience_years', '').strip()
    chair_leadership_raw = request.POST.get('chair_public_leadership', '').strip()
    try:
        chair_exp_years = int(chair_exp_raw) if chair_exp_raw else 5
    except ValueError:
        chair_exp_years = 0
    try:
        members_exp_years = int(members_exp_raw) if members_exp_raw else 5
    except ValueError:
        members_exp_years = 0
    chair_held_public_leadership = (chair_leadership_raw != '0')

    if chair_exp_years < 5 or members_exp_years < 5:
        messages.error(request, "ضابط الأهلية (دليل 2022 ص59): يجب ألا تقل خبرة رئيس وأعضاء فريق المراجعة الخارجية في العمل الأكاديمي عن (5) سنوات.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)

    if not chair_held_public_leadership:
        messages.error(request, "ضابط رئاسة الفريق (دليل 2022 ص59): يُشترط في رئيس فريق المراجعة الخارجية أن يكون قد شغل منصباً قيادياً حكومياً لا يقل عن رئيس قسم.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    if not chair_id.isdigit():
        messages.error(request, "يرجى اختيار رئيس فريق التقييم الخارجي.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    chair_user = get_object_or_404(User, pk=int(chair_id))
    ok, err = _validate_external_candidate(application, chair_user, conflicted_ts_ids)
    if not ok:
        messages.error(request, err)
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    member_users = []
    seen_ids = {chair_user.id}
    for mid in member_ids:
        if mid.isdigit() and int(mid) not in seen_ids:
            u = get_object_or_404(User, pk=int(mid))
            ok, err = _validate_external_candidate(application, u, conflicted_ts_ids)
            if not ok:
                messages.error(request, err)
                return redirect('accreditation:caqa_phase3_console', pk=pk)

            seen_ids.add(u.id)
            member_users.append(u)

    if not member_users:
        messages.error(request, "يرجى اختيار عضو واحد على الأقل إلى جانب رئيس فريق التقييم الخارجي.")
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    # ضوابط تشكيل فريق المراجعين الخارجيين (دليل 2022م ص59 ودليل المؤسسي ص13):
    # - الاعتماد المؤسسي: لا يقل العدد عن 5 مقيمين معتمدين (رئيس + 4 أعضاء)
    # - الاعتماد البرامجي / الطبي: لا يقل العدد عن 3 مقيمين معتمدين (رئيس + عضوين)
    total_proposed_reviewers = 1 + len(member_users)
    if application.track == AccreditationTrackType.INSTITUTIONAL and total_proposed_reviewers < 5:
        messages.error(
            request,
            f"ضابط الاعتماد المؤسسي (دليل مارس 2022م ص13): يجب ألا يقل عدد أعضاء فريق المقيمين الخارجيين عن (5) مقيمين "
            f"(رئيس + 4 أعضاء على الأقل). العدد المختار حالياً: ({total_proposed_reviewers})."
        )
        return redirect('accreditation:caqa_phase3_console', pk=pk)
    if application.track in (
        AccreditationTrackType.PROGRAMMATIC,
        AccreditationTrackType.MEDICAL_PROGRAMMATIC,
    ) and total_proposed_reviewers < 3:
        messages.error(
            request,
            f"ضابط الاعتماد البرامجي (دليل أبريل 2022م ص59): يجب ألا يقل عدد أعضاء فريق المراجعة الخارجية عن (3) مقيمين "
            f"(رئيس + عضوين على الأقل). العدد المختار حالياً: ({total_proposed_reviewers})."
        )
        return redirect('accreditation:caqa_phase3_console', pk=pk)


    try:
        with transaction.atomic():
            year = timezone.now().year
            cnt = ExternalPanelProposal.objects.count() + 1
            prop_num = f"CAQA-PNL-{year}-{cnt:04d}"
            while ExternalPanelProposal.objects.filter(proposal_number=prop_num).exists():
                cnt += 1
                prop_num = f"CAQA-PNL-{year}-{cnt:04d}"

            proposal = ExternalPanelProposal.objects.create(
                application=application,
                proposal_number=prop_num,
                proposed_by=request.user,
                voting_mode=ExternalPanelProposal.VotingMode.BOARD_SESSION,
                status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
                proposal_rationale=rationale or 'فريق خبراء متخصصين خالٍ من تضارب المصالح ومستوفٍ للشروط الأكاديمية.',
            )
            ExternalPanelProposalMember.objects.create(
                proposal=proposal,
                user=chair_user,
                is_chair=True,
                specialization_note=chair_user.specialization or chair_user.academic_title or 'رئيس فريق التقييم الخارجي',
                academic_experience_years=chair_exp_years,
                held_public_dept_head_or_higher=chair_held_public_leadership,
                certified_evaluator_verified=bool(getattr(chair_user, 'is_certified_evaluator', False)),
                status=ExternalPanelProposalMember.MemberStatus.PROPOSED,
            )
            for mu in member_users:
                ExternalPanelProposalMember.objects.create(
                    proposal=proposal,
                    user=mu,
                    is_chair=False,
                    specialization_note=mu.specialization or mu.academic_title or 'خبير ومحكّم تقييم خارجي',
                    academic_experience_years=members_exp_years,
                    held_public_dept_head_or_higher=False,
                    certified_evaluator_verified=bool(getattr(mu, 'is_certified_evaluator', False)),
                    status=ExternalPanelProposalMember.MemberStatus.PROPOSED,
                )

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN,
                user=request.user,
                reason=f"رفع مقترح تشكيل فريق التقييم الخارجي ({prop_num}) إلى رئيس المجلس",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"مقترح تشكيل فريق تقييم خارجي ({prop_num}) بانتظار الإدراج في جلسة المجلس",
                    message=(
                        f"رفع مدير عام الاعتماد والترخيص مقترح تشكيل فريق التقييم الخارجي ({prop_num}) "
                        f"لجامعة ({application.institution.name}) بعدد ({1 + len(member_users)}) أعضاء. "
                        f"يرجى إدراج المقترح في جدول أعمال جلسة مجلس الإدارة للتصويت على الأعضاء."
                    ),
                    url=f"/accreditation/{application.pk}/phase3/",
                )

            record_audit_log(
                user=request.user,
                action='EXTERNAL_PANEL_PROPOSED_TO_CHAIRMAN',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"رفع مقترح الفريق الخارجي ({prop_num}) للطلب ({application.application_number}) لرئيس المجلس.",
                request=request,
            )
        messages.success(request, f"تم رفع مقترح فريق التقييم الخارجي ({proposal.proposal_number}) إلى رئيس المجلس بنجاح.")
    except ValidationError as e:
        messages.error(request, f"تعذر رفع المقترح: {e.message}")

    return redirect('accreditation:caqa_phase3_console', pk=pk)



@login_required
def phase3_chairman_open_panel_voting(request, proposal_pk):
    """
    الخطوة 3أ: رئيس المجلس يُدرج مقترح الفريق في جدول أعمال جلسة ينشئها ويدعو أعضاء المجلس
    (أو يفتح التصويت بالتمرير للبدلاء وفق اللائحة).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: فتح جلسة أو تصويت اعتماد الفريق مخصص حصراً لرئيس المجلس.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN:
        messages.warning(request, "مقترح الفريق ليس في حالة انتظار الإدراج للتصويت حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    voting_mode = request.POST.get('voting_mode', ExternalPanelProposal.VotingMode.BOARD_SESSION).strip()
    if voting_mode not in dict(ExternalPanelProposal.VotingMode.choices):
        voting_mode = ExternalPanelProposal.VotingMode.BOARD_SESSION

    board_members = _get_active_voting_board_members()

    try:
        with transaction.atomic():
            meeting = None
            if voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION:
                year = timezone.now().year
                m_cnt = CouncilMeeting.objects.count() + 1
                m_num = f"CM-PNL-{year}-{m_cnt:04d}"
                while CouncilMeeting.objects.filter(meeting_number=m_num).exists():
                    m_cnt += 1
                    m_num = f"CM-PNL-{year}-{m_cnt:04d}"

                meeting = CouncilMeeting.objects.create(
                    meeting_number=m_num,
                    meeting_type=CouncilMeeting.MeetingType.EXTRAORDINARY,
                    meeting_date=timezone.localdate(),
                    status=CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
                    chairperson_name=request.user.get_full_name() or request.user.username,
                    chairperson_user=request.user,
                    use_dynamic_quorum=True,
                    meeting_agenda=f"اعتماد مقترح تشكيل فريق التقييم الخارجي ({proposal.proposal_number}) لجامعة {app.institution.name}",
                )
                for bm in board_members:
                    is_me = (bm.id == request.user.id)
                    CouncilMeetingAttendance.objects.create(
                        meeting=meeting,
                        member=bm,
                        attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                        status=(
                            CouncilMeetingAttendance.RSVPStatus.CONFIRMED
                            if is_me
                            else CouncilMeetingAttendance.RSVPStatus.INVITED
                        ),
                        created_by=request.user,
                        sent_by=request.user,
                        invitation_sent_at=timezone.now(),
                        confirmed_at=timezone.now() if is_me else None,
                    )
                CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number='1',
                    position=1,
                    title=f"اعتماد مقترح فريق التقييم الخارجي ({proposal.proposal_number}) — {app.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.EXTERNAL_PANEL_APPROVAL,
                    referring_entity='الإدارة العامة للاعتماد والترخيص',
                    description=proposal.proposal_rationale or 'التصويت الفردي على رئيس وأعضاء فريق التقييم الخارجي المقترح.',
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    application=app,
                    panel_proposal=proposal,
                )
                proposal.council_meeting = meeting

            proposal.voting_mode = voting_mode
            proposal.status = ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
            proposal.save(update_fields=['voting_mode', 'council_meeting', 'status'])

            WorkflowEngine.execute_transition(
                application=app,
                target_status=ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL,
                user=request.user,
                reason=f"إدراج مقترح فريق التقييم الخارجي ({proposal.proposal_number}) للتصويت ({proposal.get_voting_mode_display()})",
                request=request,
            )

            mode_label = "التصويت بالتمرير" if voting_mode == ExternalPanelProposal.VotingMode.CIRCULATION_VOTE else f"جلسة المجلس ({meeting.meeting_number})"
            for bm in board_members:
                send_notification(
                    user=bm,
                    title=f"دعوة للتصويت على فريق التقييم الخارجي — {proposal.proposal_number}",
                    message=(
                        f"دعاكم رئيس المجلس للمشاركة والتصويت على أعضاء فريق التقييم الخارجي ({proposal.proposal_number}) "
                        f"لجامعة ({app.institution.name}) عبر ({mode_label})."
                    ),
                    url=f"/accreditation/{app.pk}/phase3/",
                )

            record_audit_log(
                user=request.user,
                action='PANEL_PROPOSAL_OPENED_FOR_BOARD_VOTE',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"فتح التصويت على مقترح الفريق ({proposal.proposal_number}) بآلية ({voting_mode}).",
                request=request,
            )
        messages.success(request, f"تم فتح التصويت لأعضاء المجلس على مقترح الفريق ({proposal.proposal_number}) عبر ({mode_label}).")
    except ValidationError as e:
        messages.error(request, f"تعذر فتح التصويت: {e.message}")

    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_board_session_action(request, proposal_pk):
    """تأكيد حضور عضو المجلس للجلسة، أو بدء الجلسة من رئيس المجلس بعد التحقق من اكتمال النصاب القانوني."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application', 'council_meeting'), pk=proposal_pk)
    app = proposal.application
    action = request.POST.get('session_action', '').strip().upper()
    if action == 'CONFIRM_ATTENDANCE':
        if not _is_voting_board_member(request.user):
            return HttpResponseForbidden("تأكيد الحضور مخصص لأعضاء مجلس الإدارة المصوّتين.")
    elif action == 'START_SESSION':
        if not is_authorized_chairman(request.user):
            return HttpResponseForbidden("بدء الجلسة مخصص حصراً لرئيس المجلس.")
    else:
        return HttpResponseForbidden("إجراء جلسة غير مصرح به أو غير معروف.")

    meeting = proposal.council_meeting
    if not meeting:
        messages.warning(request, "لا توجد جلسة مجلس مرتبطة بهذا المقترح (ربما يعمل بآلية التصويت بالتمرير).")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    if action == 'CONFIRM_ATTENDANCE':
        att, _ = CouncilMeetingAttendance.objects.get_or_create(
            meeting=meeting,
            member=request.user,
            defaults={'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER},
        )
        att.status = CouncilMeetingAttendance.RSVPStatus.CONFIRMED
        att.confirmed_at = timezone.now()
        att.is_currently_present = True
        att.save(update_fields=['status', 'confirmed_at', 'is_currently_present'])
        messages.success(request, "تم تسجيل تأكيد حضوركم في جلسة اعتماد الفريق بنجاح.")
    elif action == 'START_SESSION':
        if not meeting.is_quorum_met():
            messages.error(
                request,
                f"لم يكتمل النصاب القانوني بعد ({meeting.confirmed_attendance_count()} من أصل {meeting.effective_quorum_required()} مطلوبين)."
            )
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)
        meeting.status = CouncilMeeting.MeetingStatus.IN_SESSION
        meeting.save(update_fields=['status'])
        messages.success(request, f"اكتمل النصاب القانوني وتم بدء الجلسة ({meeting.meeting_number}) وفتح باب التصويت على أعضاء الفريق.")
    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_board_vote_members(request, proposal_pk):
    """تصويت عضو مجلس الإدارة (موافق / معترض) على كل عضو مرشح في فريق التقييم الخارجي."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _is_voting_board_member(request.user):
        return HttpResponseForbidden("غير مصرح لك: التصويت على أعضاء فريق التقييم مخصص لأعضاء مجلس الإدارة فقط.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application', 'council_meeting'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING:
        messages.warning(request, "باب التصويت غير مفتوح حالياً لهذا المقترح.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    if proposal.voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION:
        meeting = proposal.council_meeting
        if not meeting or meeting.status != CouncilMeeting.MeetingStatus.IN_SESSION or not meeting.is_quorum_met():
            messages.error(request, "لا يمكن التصويت قبل اكتمال النصاب وبدء جلسة المجلس رسمياً.")
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)
        att = CouncilMeetingAttendance.objects.filter(meeting=meeting, member=request.user).first()
        if not att or not att.is_eligible_voter():
            return HttpResponseForbidden("يجب تأكيد حضوركم بالجلسة لتفعيل حق التصويت.")

    proposed_members = list(
        proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.PROPOSED)
    )
    voted_count = 0
    with transaction.atomic():
        for m in proposed_members:
            choice = request.POST.get(f'vote_{m.pk}', '').strip().upper()
            reason = request.POST.get(f'reason_{m.pk}', '').strip()
            if choice in (PanelMemberBoardVote.VoteChoice.APPROVE, PanelMemberBoardVote.VoteChoice.OBJECT):
                PanelMemberBoardVote.objects.update_or_create(
                    proposal_member=m,
                    voter=request.user,
                    defaults={'vote': choice, 'reason': reason},
                )
                voted_count += 1

    if voted_count:
        messages.success(request, f"تم تسجيل تصويتكم على ({voted_count}) مرشح/مرشحين بنجاح.")
    else:
        messages.warning(request, "يرجى اختيار (موافق / معترض) لعضو واحد على الأقل.")
    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_chairman_finalize_panel_vote(request, proposal_pk):
    """
    رئيس المجلس ينهي الجلسة/التصويت ويُصدر تقرير النتائج والقرار ويرسله إلى مدير عام الاعتماد والترخيص:
    - إذا تمت الموافقة على الجميع -> اعتماد الفريق ومزامنة ReviewTeam والانتقال لإرسال خطابات التكليف.
    - إذا رُفض أي عضو -> انتقال لحالة استبدال الأعضاء المرفوضين وإشعار مدير عام الاعتماد.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إنهاء الجلسة واعتماد نتائج التصويت مخصص حصراً لرئيس المجلس.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution', 'council_meeting'), pk=proposal_pk)
    app = proposal.application
    from apps.decisions.models import CouncilAgendaItem, CouncilMeetingMinutes

    def _finalize_redirect():
        if request.POST.get('from_hub'):
            return redirect('/decisions/chairman-hub/?section=1&sub=5')
        if request.POST.get('from_report') and proposal.council_meeting_id:
            return redirect('decisions:phase3_session_results_report', meeting_pk=proposal.council_meeting_id)
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    if proposal.status != ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING:
        messages.warning(request, "هذا المقترح ليس قيد التصويت حالياً.")
        return _finalize_redirect()

    if proposal.voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION:
        meeting = proposal.council_meeting
        valid_meeting_statuses = {
            CouncilMeeting.MeetingStatus.IN_SESSION,
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        }
        if not meeting or meeting.status not in valid_meeting_statuses or not meeting.is_quorum_met():
            messages.error(
                request,
                "لا يمكن إنهاء التصويت واعتماد النتيجة قبل اكتمال النصاب القانوني وبدء جلسة المجلس رسمياً.",
            )
            return _finalize_redirect()

    proposed_members = list(
        proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.PROPOSED).select_related('user')
    )
    if not proposed_members:
        messages.error(request, "لا يوجد مرشحون جدد للتصويت عليهم.")
        return _finalize_redirect()

    unvoted_members = [m for m in proposed_members if not m.board_votes.exists()]
    if unvoted_members:
        messages.error(
            request,
            f"لا يمكن إنهاء التصويت قبل تسجيل صوت واحد على الأقل لكل مرشح (يوجد {len(unvoted_members)} مرشح بلا أصوات).",
        )
        return _finalize_redirect()

    try:
        with transaction.atomic():
            summary_lines = []
            for m in proposed_members:
                votes = list(m.board_votes.all())
                approves = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.APPROVE)
                objects = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.OBJECT)
                total_v = approves + objects
                app_pct = round((approves / total_v) * 100.0, 1) if total_v else 0.0
                if approves > objects:
                    m.status = ExternalPanelProposalMember.MemberStatus.APPROVED
                    verdict = f"معتمد ({approves} موافق [{app_pct:.1f}%] / {objects} معترض)"
                else:
                    m.status = ExternalPanelProposalMember.MemberStatus.REJECTED
                    verdict = f"مرفوض - مطلوب بديل ({approves} موافق [{app_pct:.1f}%] / {objects} معترض)"
                m.save(update_fields=['status'])
                role_lbl = 'رئيس الفريق' if m.is_chair else 'عضو فريق'
                summary_lines.append(f"- {m.user.get_full_name() or m.user.username} ({role_lbl}): {verdict}")

            if proposal.council_meeting:
                mt = proposal.council_meeting
                if mt.status == CouncilMeeting.MeetingStatus.IN_SESSION:
                    mt.status = CouncilMeeting.MeetingStatus.COMPLETED
                    mt.end_time = mt.end_time or timezone.now().time()
                    mt.save(update_fields=['status', 'end_time'])
                CouncilAgendaItem.objects.filter(
                    meeting=mt, panel_proposal=proposal
                ).update(status=CouncilAgendaItem.ItemStatus.DECIDED)

            active_members = list(
                proposal.proposed_members.exclude(status=ExternalPanelProposalMember.MemberStatus.REPLACED)
            )
            has_rejected = any(m.status == ExternalPanelProposalMember.MemberStatus.REJECTED for m in active_members)
            all_approved = bool(active_members) and all(
                m.status == ExternalPanelProposalMember.MemberStatus.APPROVED for m in active_members
            )

            proposal.decision_summary = "\n".join(summary_lines)
            if all_approved and not has_rejected:
                proposal.status = ExternalPanelProposal.ProposalStatus.APPROVED
                proposal.approved_at = timezone.now()
                proposal.save(update_fields=['decision_summary', 'status', 'approved_at'])
                _sync_approved_proposal_to_review_team(proposal)
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PANEL_PENDING_COI,
                    user=request.user,
                    reason=f"اعتماد مجلس الإدارة النهائي لفريق التقييم الخارجي ({proposal.proposal_number})",
                    request=request,
                )
                for dg in get_dg_accreditation_users():
                    send_notification(
                        user=dg,
                        title=f"اعتماد مجلس الإدارة لفريق التقييم الخارجي ({proposal.proposal_number})",
                        message=(
                            f"أقرّ مجلس الإدارة نهائياً أعضاء فريق التقييم الخارجي لجامعة ({app.institution.name}). "
                            f"يرجى إرسال خطابات التكليف الرسمية لأعضاء الفريق لتوقيع إقرار النزاهة."
                        ),
                        url=f"/accreditation/{app.pk}/phase3/",
                    )
                outcome_line = f"قرار مجلس الإدارة النهائي: اعتماد تشكيل فريق التقييم الخارجي ({proposal.proposal_number}) نهائياً."
                messages.success(request, "تم إنهاء التصويت واعتماد فريق التقييم الخارجي نهائياً وإرسال القرار لمدير عام الاعتماد والترخيص.")
            else:
                proposal.status = ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT
                proposal.save(update_fields=['decision_summary', 'status'])
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PANEL_REPLACEMENT_REQUIRED,
                    user=request.user,
                    reason=f"رفض/اعتراض المجلس على عضو أو أكثر في مقترح الفريق ({proposal.proposal_number}) — مطلوب استبدال",
                    request=request,
                )
                for dg in get_dg_accreditation_users():
                    send_notification(
                        user=dg,
                        title=f"مطلوب استبدال عضو مرفوض في فريق التقييم الخارجي ({proposal.proposal_number})",
                        message=(
                            f"أسفر تصويت مجلس الإدارة عن الاعتراض على عضو/أعضاء في الفريق المقترح لجامعة ({app.institution.name}). "
                            f"يرجى ترشيح البديل ورفعه لرئيس المجلس لإدراجه في بند عاجل أو بالتمرير."
                        ),
                        url=f"/accreditation/{app.pk}/phase3/",
                    )
                outcome_line = f"قرار مجلس الإدارة: الاعتراض على عضو أو أكثر في الفريق ({proposal.proposal_number}) وطلب ترشيح بديل."
                messages.warning(request, "أظهر التصويت رفض عضو أو أكثر؛ تم إشعار مدير عام الاعتماد والترخيص لترشيح بديل.")

            # مزامنة نتيجة الفرز النهائي في محضر الجلسة الرسمي إن كانت مرتبطة بجلسة
            if proposal.council_meeting:
                mt = proposal.council_meeting
                final_block = f"\n[نتيجة الفرز النهائي لفريق التقييم الخارجي — {proposal.proposal_number}]:\n" + "\n".join(summary_lines) + f"\n{outcome_line}"
                if f"[نتيجة الفرز النهائي لفريق التقييم الخارجي — {proposal.proposal_number}]" not in (mt.minutes_summary or ''):
                    mt.minutes_summary = ((mt.minutes_summary or '') + final_block).strip()
                    mt.save(update_fields=['minutes_summary'])
                official_minutes = CouncilMeetingMinutes.objects.filter(meeting=mt).first()
                if official_minutes and f"[نتيجة الفرز النهائي لفريق التقييم الخارجي — {proposal.proposal_number}]" not in (official_minutes.decisions_record or ''):
                    official_minutes.decisions_record = ((official_minutes.decisions_record or '') + final_block).strip()
                    official_minutes.save(update_fields=['decisions_record'])

            record_audit_log(
                user=request.user,
                action='PANEL_BOARD_VOTE_FINALIZED',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"نتائج تصويت المجلس على مقترح الفريق ({proposal.proposal_number}): {proposal.status}",
                request=request,
            )
    except ValidationError as e:
        messages.error(request, f"تعذر اعتماد نتيجة التصويت: {e.message}")

    return _finalize_redirect()


@login_required
def phase3_dg_replace_rejected_member(request, proposal_pk):
    """مدير عام الاعتماد والترخيص يستبدل العضو المرفوض ويرفع اسم البديل لرئيس المجلس (بالتمرير أو بجلسة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: استبدال الأعضاء المرفوضين مخصص لمدير عام الاعتماد والترخيص.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT:
        messages.warning(request, "لا توجد حالة استبدال مفتوحة حالياً لهذا المقترح.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    rejected_member_id = request.POST.get('rejected_member_id', '').strip()
    replacement_user_id = request.POST.get('replacement_user_id', '').strip()
    preferred_mode = request.POST.get('voting_mode', ExternalPanelProposal.VotingMode.CIRCULATION_VOTE).strip()

    if not rejected_member_id.isdigit() or not replacement_user_id.isdigit():
        messages.error(request, "يرجى تحديد العضو المرفوض والمرشح البديل.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    old_member = get_object_or_404(
        ExternalPanelProposalMember,
        pk=int(rejected_member_id),
        proposal=proposal,
        status=ExternalPanelProposalMember.MemberStatus.REJECTED,
    )
    new_user = get_object_or_404(User, pk=int(replacement_user_id))

    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(app)
    ok, err = _validate_external_candidate(app, new_user, conflicted_ts_ids)
    if not ok:
        messages.error(request, err)
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    if proposal.proposed_members.exclude(status=ExternalPanelProposalMember.MemberStatus.REPLACED).filter(user=new_user).exists():
        messages.error(request, "المرشح البديل مدرج بالفعل في هذا المقترح.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    try:
        with transaction.atomic():
            old_member.status = ExternalPanelProposalMember.MemberStatus.REPLACED
            old_member.save(update_fields=['status'])

            ExternalPanelProposalMember.objects.create(
                proposal=proposal,
                user=new_user,
                is_chair=old_member.is_chair,
                specialization_note=new_user.specialization or new_user.academic_title or 'مرشح بديل معتمد',
                status=ExternalPanelProposalMember.MemberStatus.PROPOSED,
                is_replacement=True,
                replaces_member=old_member,
            )

            still_rejected = proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.REJECTED).exists()
            if not still_rejected:
                proposal.voting_mode = (
                    preferred_mode
                    if preferred_mode in dict(ExternalPanelProposal.VotingMode.choices)
                    else ExternalPanelProposal.VotingMode.CIRCULATION_VOTE
                )
                proposal.status = ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN
                proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.NOT_NOTIFIED
                proposal.objection_council_decision = ''
                proposal.re_notification_count = (proposal.re_notification_count or 0) + 1
                proposal.save(update_fields=[
                    'voting_mode', 'status', 'university_response_status',
                    'objection_council_decision', 're_notification_count',
                ])

                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN,
                    user=request.user,
                    reason=f"رفع اسم البديل ({new_user.get_full_name() or new_user.username}) إلى رئيس المجلس للاعتماد",
                    request=request,
                )
                for chair in get_council_chairman_users():
                    send_notification(
                        user=chair,
                        title=f"رفع مرشح بديل لفريق التقييم الخارجي ({proposal.proposal_number})",
                        message=(
                            f"رشّح مدير عام الاعتماد بديلاً للعضو المرفوض ({new_user.get_full_name() or new_user.username}) "
                            f"للطلب ({app.application_number}). يرجى فتح التصويت بالتمرير أو في بند عاجل."
                        ),
                        url=f"/accreditation/{app.pk}/phase3/",
                    )
        messages.success(request, f"تم استبدال العضو المرفوض بـ ({new_user.get_full_name() or new_user.username}) ورفع المقترح لرئيس المجلس.")
    except ValidationError as e:
        messages.error(request, f"تعذر رفع البديل: {e.message}")

    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_dg_send_appointments(request, proposal_pk):
    """الخطوة 4أ: مدير عام الاعتماد والترخيص يرسل خطابات التكليف الرسمية لأعضاء الفريق المعتمدين."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: إرسال خطابات التكليف مخصص لمدير عام الاعتماد والترخيص.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.APPROVED:
        messages.warning(request, "لم يصدر الاعتماد النهائي للفريق بعد أو تم إرسال خطابات التكليف مسبقاً.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    # تطبيق بوابة إخطار الجامعة الإلزامي ومهلة الاعتراض المسبب (7 أيام — دليل أبريل 2022 ص58–59)
    if proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.NOT_NOTIFIED:
        messages.error(
            request,
            "حظر إجرائي إلزامي (دليل 2022م ص58–59): يجب إخطار المؤسسة التعليمية بأسماء فريق المراجعة الخارجية أولاً "
            "ومنحها مهلة أسبوع (7 أيام) لتوقيع سياسة عدم تضارب المصالح أو الاعتراض المسبب قبل إرسال خطابات التكليف."
        )
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)
    if proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.OBJECTED:
        messages.error(request, "حظر إجرائي (ص59): قدّمت الجامعة اعتراضاً مسبباً على تشكيل الفريق؛ بانتظار بتّ المجلس في الاعتراض واستبدال العضو وإعادة الإخطار.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)
    if proposal.university_response_status == ExternalPanelProposal.UniversityResponseStatus.PENDING:
        if proposal.is_university_cleared_for_appointment:
            proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.DEEMED_APPROVED
            proposal.save(update_fields=['university_response_status'])
        else:
            messages.error(
                request,
                f"حظر إجرائي (ص59): تم إخطار الجامعة بأسماء الفريق وبانتظار موافقتها وتوقيع سياسة تضارب المصالح أو انقضاء مهلة الـ 7 أيام في ({proposal.university_objection_deadline})."
            )
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    now = timezone.now()
    with transaction.atomic():
        approved_members = list(
            proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED).select_related('user')
        )
        for m in approved_members:
            m.appointment_sent_at = now
            m.save(update_fields=['appointment_sent_at'])
            role_txt = 'رئيس فريق التقييم الخارجي' if m.is_chair else 'عضو فريق التقييم الخارجي'
            send_notification(
                user=m.user,
                title=f"خطاب تكليف بالمراجعة الخارجية — {app.application_number}",
                message=(
                    f"تم تكليفكم بصفة ({role_txt}) لمراجعة طلب اعتماد جامعة ({app.institution.name}) "
                    f"بناءً على اعتماد مجلس الإدارة ({proposal.proposal_number}). "
                    f"يرجى قبول التكليف وتوقيع «إقرار النزاهة» لفتح ملفات التقييم الذاتي والشواهد."
                ),
                url=f"/accreditation/{app.pk}/phase3/",
            )

        proposal.status = ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT
        proposal.save(update_fields=['status'])

        record_audit_log(
            user=request.user,
            action='PANEL_APPOINTMENT_LETTERS_SENT',
            target_model='ExternalPanelProposal',
            target_id=proposal.pk,
            details=f"إرسال خطابات التكليف لـ ({len(approved_members)}) من أعضاء فريق التقييم الخارجي ({proposal.proposal_number}).",
            request=request,
        )
    messages.success(request, "تم إرسال خطابات التكليف الرسمية لجميع أعضاء الفريق بانتظار قبولهم وتوقيع إقرار النزاهة.")
    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_notify_university_panel(request, proposal_pk):
    """
    دليل أبريل 2022 (ص55، 58–59):
    إخطار المؤسسة التعليمية بأسماء فريق المراجعة الخارجية المعتمد لمنحها مهلة (7 أيام)
    للموافقة وتوقيع سياسة عدم تضارب المصالح أو الاعتراض المسبب على أي عضو.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not (is_authorized_dg_accreditation(request.user) or is_authorized_chairman(request.user)):
        return HttpResponseForbidden("غير مصرح لك: إخطار الجامعة بأسماء فريق المراجعة مخصص لمدير عام الاعتماد أو رئيس المجلس.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.APPROVED:
        messages.warning(request, "يجب اعتماد أعضاء الفريق من مجلس الإدارة أولاً قبل إخطار الجامعة بأسمائهم.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    now = timezone.now()
    deadline = timezone.localdate() + timedelta(days=7)
    with transaction.atomic():
        proposal.university_notified_at = now
        proposal.university_objection_deadline = deadline
        proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.PENDING
        proposal.university_coi_policy_signed = False
        proposal.university_objection_reason = ''
        proposal.save(update_fields=[
            'university_notified_at', 'university_objection_deadline',
            'university_response_status', 'university_coi_policy_signed', 'university_objection_reason',
        ])

        approved_names = "، ".join(
            m.user.get_full_name() or m.user.username
            for m in proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED).select_related('user')
        )
        for rec in _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app))):
            send_notification(
                user=rec,
                title=f"إخطار بأسماء فريق المراجعة الخارجية (مهلة الرد والاعتراض 7 أيام) — {proposal.proposal_number}",
                message=(
                    f"يُخطركم مجلس الاعتماد الأكاديمي بأسماء فريق المراجعة الخارجية المعتمد لطلب ({app.application_number}): "
                    f"({approved_names}). يرجى الموافقة وتوقيع سياسة عدم تضارب المصالح أو تقديم اعتراض مسبب خلال أسبوع واحد حتى ({deadline})؛ "
                    f"وفي حال عدم الرد خلال المدة يُعدّ ذلك موافقة ضمنية وفق دليل 2022 (ص59)."
                ),
                url=f"/accreditation/{app.pk}/phase3/",
            )
        record_audit_log(
            user=request.user,
            action='PANEL_NAMES_NOTIFIED_TO_UNIVERSITY',
            target_model='ExternalPanelProposal',
            target_id=proposal.pk,
            details=f"إخطار جامعة ({app.institution.name}) بأسماء الفريق ({proposal.proposal_number}) بمهلة 7 أيام حتى ({deadline}).",
            request=request,
        )

    messages.success(request, f"تم إخطار الجامعة بأسماء فريق المراجعة الخارجية وبدأت مهلة الـ 7 أيام للموافقة أو الاعتراض حتى ({deadline}).")
    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_university_panel_response(request, proposal_pk):
    """
    دليل أبريل 2022 (ص58–59):
    رد المؤسسة التعليمية خلال 7 أيام على أسماء فريق المراجعة الخارجية:
    - موافقة وتوقيع سياسة عدم تضارب المصالح (APPROVE) -> فتح إرسال خطابات التكليف.
    - اعتراض مسبب على عضو (OBJECT) -> فتح الاستبدال لدى مدير عام الاعتماد وإشعار رئيس المجلس.
    - انقضاء 7 أيام دون رد -> موافقة ضمنية (DEEMED_APPROVED).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if not (
        is_authorized_university_president(request.user, app)
        or is_authorized_quality_officer(request.user, app)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: الرد أو الاعتراض على أسماء فريق المراجعة مخصص لممثلي الجامعة المعنية فقط.")

    if proposal.university_response_status != ExternalPanelProposal.UniversityResponseStatus.PENDING:
        messages.warning(request, "نافذة رد الجامعة على أسماء فريق المراجعة غير مفتوحة حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    # التحقق من عدم فوات مهلة الأسبوع (الموافقة الضمنية — ص59)
    if proposal.university_objection_deadline and timezone.localdate() > proposal.university_objection_deadline:
        proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.DEEMED_APPROVED
        proposal.save(update_fields=['university_response_status'])
        messages.info(request, "انقضت مهلة الأسبوع (7 أيام) المحددة للرد، وقد أصبحت موافقة الجامعة ضمنية وفق دليل أبريل 2022 (ص59).")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    decision = request.POST.get('uni_panel_decision', 'APPROVE').strip().upper()
    reason = request.POST.get('university_objection_reason', '').strip()
    objected_member_id = request.POST.get('objected_member_id', '').strip()

    with transaction.atomic():
        if decision == 'APPROVE':
            if not request.POST.get('confirm_coi_policy'):
                messages.error(request, "يجب توقيع وإقرار «سياسة عدم تضارب المصالح» من قِبل الجامعة عند الموافقة على فريق المراجعة (ص59).")
                return redirect('accreditation:caqa_phase3_console', pk=app.pk)
            proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.APPROVED
            proposal.university_coi_policy_signed = True
            proposal.university_responded_by = request.user
            proposal.university_responded_at = timezone.now()
            proposal.save(update_fields=[
                'university_response_status', 'university_coi_policy_signed',
                'university_responded_by', 'university_responded_at',
            ])
            for staff in _dedupe(list(get_dg_accreditation_users()) + list(get_council_chairman_users())):
                send_notification(
                    user=staff,
                    title=f"موافقة الجامعة وتوقيع سياسة النزاهة لفريق المراجعة — {proposal.proposal_number}",
                    message=f"وافقت جامعة ({app.institution.name}) على أسماء فريق المراجعة الخارجية ووقّعت سياسة عدم تضارب المصالح. يمكن الآن إرسال خطابات التكليف.",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            record_audit_log(
                user=request.user,
                action='UNIVERSITY_APPROVED_EXTERNAL_PANEL',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"موافقة جامعة ({app.institution.name}) وتوقيع سياسة عدم تضارب المصالح للفريق ({proposal.proposal_number}).",
                request=request,
            )
            messages.success(request, "تم تسجيل موافقة الجامعة وتوقيع سياسة عدم تضارب المصالح بنجاح.")
        elif decision == 'OBJECT':
            if not reason:
                messages.error(request, "يجب تقديم مبررات موضوعية واضحة عند الاعتراض على أحد أعضاء فريق المراجعة (ص59).")
                return redirect('accreditation:caqa_phase3_console', pk=app.pk)

            # وفق دليل 2022م (ص59): يُرفع الاعتراض المسبب للنظر والبتّ فيه من قِبل المجلس (رئيس المجلس)
            target_member = None
            approved_qs = proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED)
            if objected_member_id.isdigit():
                target_member = approved_qs.filter(pk=int(objected_member_id)).first()
            if not target_member:
                target_member = approved_qs.order_by('is_chair', 'id').first()

            proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.OBJECTED
            proposal.university_objection_reason = reason
            proposal.university_responded_by = request.user
            proposal.university_responded_at = timezone.now()
            proposal.objected_member_id_snapshot = target_member.pk if target_member else None
            proposal.objection_council_decision = 'PENDING'
            proposal.save(update_fields=[
                'university_response_status', 'university_objection_reason',
                'university_responded_by', 'university_responded_at',
                'objected_member_id_snapshot', 'objection_council_decision',
            ])

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"اعتراض مسبب من الجامعة على فريق المراجعة (للبتّ من المجلس — ص59) — {proposal.proposal_number}",
                    message=(
                        f"قدّمت جامعة ({app.institution.name}) اعتراضاً مسبباً خلال مهلة الـ 7 أيام على العضو "
                        f"({(target_member.user.get_full_name() or target_member.user.username) if target_member else 'غير محدد'}) "
                        f"بالمبرر: {reason}. يرجى البتّ في الاعتراض (قبول الاعتراض واستبدال العضو / أو رفضه وتثبيت الفريق)."
                    ),
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"اعتراض مسبب من الجامعة على فريق المراجعة (بانتظار بتّ المجلس) — {proposal.proposal_number}",
                    message=f"قدّمت جامعة ({app.institution.name}) اعتراضاً مسبباً بانتظار بتّ رئيس المجلس: {reason}",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            record_audit_log(
                user=request.user,
                action='UNIVERSITY_OBJECTED_EXTERNAL_PANEL',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"اعتراض مسبب من جامعة ({app.institution.name}) على الفريق ({proposal.proposal_number}) بانتظار بتّ المجلس: {reason}",
                request=request,
            )
            messages.warning(request, "تم تسجيل اعتراض الجامعة المسبب ورفعه إلى رئيس المجلس للنظر والبتّ فيه وفق دليل 2022م (ص59).")
        else:
            messages.error(request, "يرجى اختيار قرار صحيح (الموافقة أو الاعتراض المسبب).")

    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_council_decide_uni_objection(request, proposal_pk):
    """
    دليل 2022م (ص59 — المرحلة ث):
    بتّ رئيس/مجلس الاعتماد في الاعتراض المسبب المقدّم من المؤسسة التعليمية على أحد أعضاء فريق المراجعة:
    - ACCEPT_OBJECTION (قبول الاعتراض): استبعاد العضو المعترض عليه وإحالة المقترح لمدير عام الاعتماد لترشيح بديل،
      وبعد اعتماد البديل يُعاد إخطار المؤسسة بأسماء الفريق مجدداً (7 أيام).
    - REJECT_OBJECTION (رفض الاعتراض): تثبيت الفريق ورفع الحظر لإرسال خطابات التكليف.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: البتّ في اعتراض المؤسسة على فريق المراجعة الخارجية مخصص حصراً لرئيس المجلس.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.university_response_status != ExternalPanelProposal.UniversityResponseStatus.OBJECTED:
        messages.warning(request, "لا يوجد اعتراض معلق من المؤسسة على هذا المقترح حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    ruling = request.POST.get('objection_ruling', '').strip().upper()
    ruling_notes = request.POST.get('objection_ruling_notes', '').strip()
    if ruling not in ('ACCEPT_OBJECTION', 'REJECT_OBJECTION'):
        messages.error(request, "يرجى اختيار قرار صحيح (قبول الاعتراض واستبدال العضو | أو رفض الاعتراض وتثبيت الفريق).")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    with transaction.atomic():
        now = timezone.now()
        proposal.objection_decided_by = request.user
        proposal.objection_decided_at = now
        proposal.objection_decision_notes = ruling_notes

        uni_recs = _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app)))

        if ruling == 'ACCEPT_OBJECTION':
            target_member = None
            if proposal.objected_member_id_snapshot:
                target_member = proposal.proposed_members.filter(pk=proposal.objected_member_id_snapshot).first()
            if not target_member:
                target_member = proposal.proposed_members.filter(
                    status=ExternalPanelProposalMember.MemberStatus.APPROVED
                ).order_by('is_chair', 'id').first()
            if target_member:
                target_member.status = ExternalPanelProposalMember.MemberStatus.REJECTED
                target_member.save(update_fields=['status'])

            proposal.objection_council_decision = 'ACCEPTED'
            proposal.status = ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT
            proposal.save(update_fields=[
                'objection_council_decision', 'objection_decided_by', 'objection_decided_at',
                'objection_decision_notes', 'status',
            ])
            try:
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PANEL_REPLACEMENT_REQUIRED,
                    user=request.user,
                    reason=f"قبول المجلس لاعتراض المؤسسة على عضو في فريق المراجعة الخارجية وإحالته للاستبدال وإعادة الإخطار: {ruling_notes}",
                    request=request,
                )
            except ValidationError:
                app.status = ApplicationStatus.PANEL_REPLACEMENT_REQUIRED
                app.save(update_fields=['status', 'updated_at'])

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"قرار المجلس بقبول اعتراض الجامعة — مطلوب ترشيح بديل ({proposal.proposal_number})",
                    message=(
                        f"قبل رئيس المجلس اعتراض جامعة ({app.institution.name}) واستبعد العضو المعترض عليه. "
                        f"يرجى ترشيح بديل لاعتماده وإعادة إخطار الجامعة بأسماء الفريق. {ruling_notes}"
                    ),
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            for rec in uni_recs:
                send_notification(
                    user=rec,
                    title=f"قرار المجلس بقبول اعتراضكم واستبدال العضو — {proposal.proposal_number}",
                    message=f"قبل المجلس اعتراضكم المسبب وسيتم استبدال العضو وإعادة إخطاركم بالتشكيل المحدّث. {ruling_notes}",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            messages.success(request, "تم قبول اعتراض الجامعة واستبعاد العضو، وأُحيل المقترح لمدير عام الاعتماد لترشيح بديل وإعادة الإخطار.")
        else:
            proposal.objection_council_decision = 'REJECTED'
            proposal.university_response_status = ExternalPanelProposal.UniversityResponseStatus.APPROVED
            proposal.save(update_fields=[
                'objection_council_decision', 'objection_decided_by', 'objection_decided_at',
                'objection_decision_notes', 'university_response_status',
            ])
            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"قرار المجلس برفض اعتراض الجامعة وتثبيت الفريق — {proposal.proposal_number}",
                    message=f"رفض المجلس اعتراض جامعة ({app.institution.name}) وثبّت تشكيل الفريق؛ يمكن الآن إرسال خطابات التكليف. {ruling_notes}",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            for rec in uni_recs:
                send_notification(
                    user=rec,
                    title=f"قرار المجلس بتثبيت فريق المراجعة الخارجية — {proposal.proposal_number}",
                    message=f"نظر المجلس في اعتراضكم وقرر عدم كفاية المبررات وتثبيت تشكيل فريق المراجعة الخارجية. {ruling_notes}",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            messages.info(request, "تم رفض اعتراض الجامعة لعدم كفاية المبررات وتثبيت الفريق، وأصبح متاحاً لمدير عام الاعتماد إرسال خطابات التكليف.")

        record_audit_log(
            user=request.user,
            action=f'COUNCIL_PANEL_OBJECTION_{ruling}',
            target_model='ExternalPanelProposal',
            target_id=proposal.pk,
            details=f"بتّ رئيس المجلس في اعتراض الجامعة على الفريق ({proposal.proposal_number}): {ruling}. {ruling_notes}",
            request=request,
        )

    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_reviewer_accept_and_sign_coi(request, member_pk):
    """الخطوة 4ب: عضو فريق التقييم الخارجي يقبل التكليف ويوقّع إقرار النزاهة (أو يعتذر لوجود تعارض مصالح)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    member = get_object_or_404(
        ExternalPanelProposalMember.objects.select_related('proposal__application__institution', 'user'),
        pk=member_pk,
    )
    proposal = member.proposal
    app = proposal.application
    if member.user_id != request.user.id and not request.user.is_superuser:
        return HttpResponseForbidden("غير مصرح لك: قبول التكليف وتوقيع إقرار النزاهة شخصي للعضو المكلّف فقط.")

    if proposal.status != ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT:
        messages.warning(request, "خطاب التكليف غير مفتوح للقبول حالياً.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    decision = request.POST.get('coi_decision', 'ACCEPT_CLEAN').strip().upper()
    conflict_details = request.POST.get('conflict_details', '').strip()

    with transaction.atomic():
        if decision == 'DECLARE_CONFLICT':
            ConflictOfInterestDeclaration.objects.update_or_create(
                application=app,
                reviewer=member.user,
                defaults={
                    'is_conflict_acknowledged': True,
                    'other_conflict_details': conflict_details or 'تعارض مصالح معلن من العضو.',
                },
            )
            member.status = ExternalPanelProposalMember.MemberStatus.REJECTED
            member.save(update_fields=['status'])
            proposal.status = ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT
            proposal.save(update_fields=['status'])
            try:
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PANEL_REPLACEMENT_REQUIRED,
                    user=request.user,
                    reason=f"اعتذار المحكم ({member.user.get_full_name() or member.user.username}) لوجود تعارض مصالح",
                    request=request,
                )
            except ValidationError:
                app.status = ApplicationStatus.PANEL_REPLACEMENT_REQUIRED
                app.save(update_fields=['status', 'updated_at'])

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"اعتذار عضو لوجود تعارض مصالح — مطلوب بديل ({proposal.proposal_number})",
                    message=f"أقرّ العضو ({member.user.get_full_name() or member.user.username}) بوجود تعارض مصالح واعتذر عن التكليف. يرجى ترشيح بديل.",
                    url=f"/accreditation/{app.pk}/phase3/",
                )
            messages.warning(request, "تم تسجيل اعتذاركم وإقرار تضارب المصالح وإشعار مدير عام الاعتماد والترخيص لترشيح بديل.")
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)

        if not request.POST.get('confirm_coi_clean'):
            messages.error(request, "يرجى تأكيد الموافقة على نص إقرار النزاهة وعدم تضارب المصالح.")
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)

        if request.POST.get('obligations_8_gate_present') and not request.POST.get('obligations_8_acknowledged'):
            messages.error(
                request,
                "ضابط دليل 2022م (ص59–60): يجب التعهد بالالتزامات الثمانية لعضو فريق المراجعة الخارجية قبل قبول التكليف."
            )
            return redirect('accreditation:caqa_phase3_console', pk=app.pk)

        now = timezone.now()
        member.accepted_at = now
        member.coi_signed_at = now
        member.obligations_8_acknowledged = True
        if request.POST.get('refresher_training_completed'):
            member.refresher_training_completed = True
        if request.POST.get('logistics_support_confirmed'):
            member.logistics_support_confirmed = True
        member.save(update_fields=[
            'accepted_at', 'coi_signed_at', 'obligations_8_acknowledged',
            'refresher_training_completed', 'logistics_support_confirmed',
        ])

        ConflictOfInterestDeclaration.objects.update_or_create(
            application=app,
            reviewer=member.user,
            defaults={
                'has_taught_in_institution': False,
                'has_relatives_or_graduates': False,
                'has_financial_or_consulting': False,
                'is_conflict_acknowledged': False,
                'other_conflict_details': '',
            },
        )
        team = getattr(app, 'review_team', None)
        if team:
            ReviewTeamMember.objects.filter(team=team, user=member.user).update(conflict_of_interest_signed=True)

        # التحقق هل اكتملت إقرارات النزاهة لجميع الأعضاء المعتمدين
        approved_members = list(proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED))
        all_signed = all(bool(m.coi_signed_at) for m in approved_members)
        for dg in get_dg_accreditation_users():
            send_notification(
                user=dg,
                title=(
                    f"اكتمال إقرارات النزاهة لكامل الفريق — جاهز لإرسال ملفات التقييم الذاتي ({proposal.proposal_number})"
                    if all_signed
                    else f"توقيع إقرار النزاهة من ({member.user.get_full_name() or member.user.username})"
                ),
                message=(
                    f"أكمل جميع أعضاء فريق التقييم الخارجي توقيع إقرارات النزاهة للطلب ({app.application_number}). "
                    f"يرجى إرسال ملفات التقييم الذاتي والشواهد للفريق لبدء المراجعة المكتبية الفنية."
                    if all_signed
                    else f"قبل العضو ({member.user.get_full_name() or member.user.username}) التكليف ووقّع إقرار النزاهة للطلب ({app.application_number})."
                ),
                url=f"/accreditation/{app.pk}/phase3/",
            )

        record_audit_log(
            user=request.user,
            action='PANEL_MEMBER_COI_SIGNED',
            target_model='ExternalPanelProposalMember',
            target_id=member.pk,
            details=f"قبول التكليف وتوقيع إقرار النزاهة من ({member.user.username}) للطلب ({app.application_number}).",
            request=request,
        )

    messages.success(request, "تم قبول التكليف وتوقيع إقرار النزاهة وعدم تضارب المصالح بنجاح.")
    return redirect('accreditation:caqa_phase3_console', pk=app.pk)


@login_required
def phase3_dg_release_ssr_to_panel(request, proposal_pk):
    """
    الخطوة 4ج: فور استكمال إقرارات النزاهة لجميع أعضاء الفريق، يرسل مدير عام الاعتماد والترخيص
    ملفات التقييم الذاتي والشواهد لفريق التقييم الخارجي لبدء المرحلة الرابعة (المراجعة المكتبية الفنية).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: إرسال ملفات التقييم الذاتي للفريق مخصص لمدير عام الاعتماد والترخيص.")

    proposal = get_object_or_404(ExternalPanelProposal.objects.select_related('application__institution'), pk=proposal_pk)
    app = proposal.application
    if proposal.status != ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT:
        messages.warning(request, "لا يمكن إطلاق الملفات قبل إرسال خطابات التكليف واستكمال إقرارات النزاهة.")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    approved_members = list(
        proposal.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.APPROVED).select_related('user')
    )
    unsigned = [m for m in approved_members if not m.coi_signed_at]
    if unsigned:
        names = "، ".join(m.user.get_full_name() or m.user.username for m in unsigned)
        messages.error(request, f"حظر إجرائي: لا يجوز إرسال ملفات التقييم الذاتي قبل توقيع إقرار النزاهة من جميع الأعضاء. لم يوقّع بعد: {names}")
        return redirect('accreditation:caqa_phase3_console', pk=app.pk)

    try:
        with transaction.atomic():
            team = _sync_approved_proposal_to_review_team(proposal)
            if team:
                team.dossier_dispatched_to_team = True
                team.dossier_dispatched_at = timezone.now()
                team.dossier_dispatched_by = request.user
                team.save(update_fields=['dossier_dispatched_to_team', 'dossier_dispatched_at', 'dossier_dispatched_by'])

            proposal.status = ExternalPanelProposal.ProposalStatus.RELEASED_TO_PANEL
            proposal.save(update_fields=['status'])

            # إذا كانت المرحلة (ت) قد أُنجزت مسبقاً بالتقرير الأولي المعتمد من رئيس المجلس، ننتقل مباشرةً للمرحلة (ج): الدفعة 2 (40%) والزيارة الميدانية!
            prelim_team = getattr(app, 'preliminary_desk_team', None)
            desk_report = getattr(app, 'reviewer_desk_report', None)
            stage_t_completed = bool(prelim_team and desk_report and desk_report.chairman_reviewed_at)

            if stage_t_completed:
                from apps.operations.models import Invoice as OpInvoice
                from apps.operations.fee_service import issue_installment_invoice
                inv2 = issue_installment_invoice(app, OpInvoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT,
                    user=request.user,
                    reason=(
                        f"إطلاق ملفات التقييم الذاتي والتقرير الأولي (المرحلة ت) لفريق المراجعة الخارجية المعتمد ({proposal.proposal_number}) "
                        f"والإصدار الآلي لمطالبة الدفعة الثانية (40%) لبدء المرحلة (ج: الزيارة الميدانية)"
                    ),
                    request=request,
                )
                for m in approved_members:
                    send_notification(
                        user=m.user,
                        title=f"إطلاق ملفات التقييم الذاتي والتقرير الأولي — الاستعداد للزيارة الميدانية ({app.application_number})",
                        message=(
                            f"أُطلقت لكم ملفات التقييم الذاتي والشواهد والتقرير الأولي للمرحلة (ت) لجامعة ({app.institution.name}) "
                            f"استعداداً للزيارة الميدانية (المرحلة ج) فور سداد الدفعة الثانية (40%)."
                        ),
                        url=f"/accreditation/{app.pk}/phase4-5/",
                    )
                for rec in _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app))):
                    send_notification(
                        user=rec,
                        title=f"الانتقال للمرحلة (ج): سداد الدفعة الثانية (40%) للزيارة الميدانية — {app.application_number}",
                        message=(
                            f"اكتمل اعتماد فريق المراجعة الخارجية وإقرارات النزاهة والالتزامات الـ 8، وأصدر النظام آلياً مطالبة "
                            f"الدفعة الثانية (40%) بمبلغ ({inv2.total_amount:,.0f} ر.ي) لجدولة الزيارة الميدانية."
                        ),
                        url=f"/accreditation/{app.pk}/phase4-5/",
                    )
                messages.success(
                    request,
                    f"تم إطلاق ملفات التقييم الذاتي والتقرير الأولي للفريق الخارجي وإصدار مطالبة الدفعة الثانية (40% — {inv2.total_amount:,.0f} ر.ي) لبدء المرحلة (ج: الزيارة الميدانية)."
                )
            else:
                WorkflowEngine.execute_transition(
                    application=app,
                    target_status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
                    user=request.user,
                    reason=f"استكمال إقرارات النزاهة وإرسال ملفات التقييم الذاتي والشواهد لفريق التقييم الخارجي ({proposal.proposal_number})",
                    request=request,
                )

                for m in approved_members:
                    send_notification(
                        user=m.user,
                        title=f"وصول ملفات التقييم الذاتي والشواهد — بدء المراجعة المكتبية ({app.application_number})",
                        message=(
                            f"أرسل مدير عام الاعتماد والترخيص ملفات التقييم الذاتي والشواهد لجامعة ({app.institution.name}) "
                            f"بعد اكتمال إقرارات النزاهة. يمكنكم الآن مباشرة المرحلة الرابعة (الفحص والمراجعة المكتبية الفنية)."
                        ),
                        url=f"/accreditation/{app.pk}/phase4-5/",
                    )

                for rec in _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app))):
                    send_notification(
                        user=rec,
                        title=f"بدء المراجعة المكتبية الفنية من فريق التقييم الخارجي — {app.application_number}",
                        message="اكتمل تشكيل واعتماد فريق التقييم الخارجي وتوقيع إقرارات النزاهة، وبدأت المرحلة الرابعة (المراجعة المكتبية الفنية).",
                        url=f"/accreditation/{app.pk}/phase3/",
                    )
                messages.success(request, "تم إرسال ملفات التقييم الذاتي والشواهد لفريق التقييم الخارجي وبدأت رسمياً المراجعة المكتبية الفنية.")

            record_audit_log(
                user=request.user,
                action='SSR_RELEASED_TO_EXTERNAL_PANEL',
                target_model='ExternalPanelProposal',
                target_id=proposal.pk,
                details=f"إطلاق وإرسال ملفات التقييم الذاتي والشواهد لفريق التقييم الخارجي ({proposal.proposal_number}).",
                request=request,
            )
    except ValidationError as e:
        messages.error(request, f"تعذر إرسال الملفات للفريق: {e.message}")

    return redirect('accreditation:caqa_phase3_console', pk=app.pk)

@login_required
def phase3_readiness_workspace(request, pk):
    """
    صفحة استمارة الفحص الأولي الشاملة للجاهزية (نموذج أكتوبر 2024م — معياراً بمعيار ومؤشراً بمؤشر وشاهداً بشاهد):
    - GET: عرض الصفحة الواسعة الكاملة (T2 المعلومات الأساسية + T3 الوضع القانوني + T8 المرفقات أ–و + T4 الـ 18 بنداً
      + نماذج المعايير 1–9 للمؤسسي أو 1–8 للبرامجي بكل مؤشر وشاهد وروابط ملفات الجامعة + اللجنة الثلاثية + التوصية).
    - POST: حفظ الكل دفعة واحدة:
      * save_mode == 'DRAFT' -> حفظ مسودة الفحص الأولي كاملة دفعة واحدة والبقاء بالصفحة.
      * save_mode == 'FINALIZE' -> اعتماد وإصدار التقرير الرسمي وتنفيذ التوصية والانتقال.
    """
    from .readiness_2024_service import (
        build_readiness_workspace_context,
        save_readiness_form_submission,
    )

    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'standard_version', 'agreement'
        ),
        pk=pk,
    )
    if not _can_view_phase3(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على استمارة الفحص الأولي للجاهزية لهذا الطلب.")

    is_readiness_member = _is_readiness_committee_member(request.user, application)
    readiness_committee = getattr(application, 'readiness_verification_committee', None)
    draft_chk = application.initial_readiness_checks.filter(is_draft=True).order_by('-updated_at').first()
    final_checks = list(application.initial_readiness_checks.filter(is_draft=False).order_by('-checked_at'))
    latest_final = final_checks[0] if final_checks else None
    readiness_passed = bool(
        latest_final
        and latest_final.result == InitialReadinessCheck.ReadinessResult.READY
        and latest_final.chairman_approval_status == 'APPROVED'
    )

    can_edit_readiness = (
        is_readiness_member
        and application.status == ApplicationStatus.INITIAL_READINESS_CHECK
        and not readiness_passed
    )

    if request.method == 'POST':
        if not can_edit_readiness:
            return HttpResponseForbidden(
                "غير مصرح لك: تعبئة أو اعتماد استمارة التحقق من الجاهزية (المرحلة ب) مخصصة حصراً "
                "لأعضاء «لجنة التحقق من الجاهزية» المشكّلة من رئيس المجلس، ولا يملك مدير عام الاعتماد والترخيص صلاحية التعديل أو الرفع."
            )
        save_mode = request.POST.get('save_mode', 'DRAFT').strip().upper()
        finalize = (save_mode == 'FINALIZE')
        chk, err = save_readiness_form_submission(
            application=application,
            user=request.user,
            post_data=request.POST,
            finalize=finalize,
            request=request,
        )
        if err:
            messages.error(request, err)
            return redirect('accreditation:phase3_readiness_workspace', pk=pk)
        if finalize:
            messages.success(
                request,
                f"تم اعتماد وإصدار تقرير الفحص الأولي الرسمي للجاهزية بنجاح ({chk.get_result_display()}) — "
                f"نسبة الجاهزية المحققة: {(chk.computed_readiness_summary or {}).get('composite_pct', 0)}%."
            )
            return redirect('accreditation:phase3_readiness_report_document', pk=pk, check_pk=chk.pk)
        messages.success(
            request,
            f"تم حفظ جميع بيانات استمارة الفحص الأولي للجاهزية (مسودة) دفعة واحدة بنجاح "
            f"— نسبة الجاهزية التجميعية الحالية: {(chk.computed_readiness_summary or {}).get('composite_pct', 0)}%."
        )
        return redirect('accreditation:phase3_readiness_workspace', pk=pk)

    active_chk = draft_chk or latest_final
    previous_chk = latest_final if draft_chk else (final_checks[1] if len(final_checks) > 1 else None)

    ws_ctx = build_readiness_workspace_context(
        application,
        readiness_check=active_chk,
        previous_check=previous_chk,
    )
    from .internal_qa_bridge import build_internal_qa_snapshot
    internal_qa_snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )

    context = {
        'app': application,
        'active_chk': active_chk,
        'draft_chk': draft_chk,
        'previous_chk': previous_chk,
        'final_checks': final_checks,
        'readiness_passed': readiness_passed,
        'can_edit_readiness': can_edit_readiness,
        'readiness_committee': readiness_committee,
        'is_readiness_member': is_readiness_member,
        'internal_qa_snapshot': internal_qa_snapshot,
        **ws_ctx,
    }
    return render(request, 'accreditation/caqa_phase3_readiness_form.html', context)


@login_required
def phase3_readiness_report_document(request, pk, check_pk=None):
    """
    ملف وتقرير الفحص الأولي للجاهزية الرسمي (A4 للطباعة و Word للتصدير)
    مطابق لاستمارة التحقق الميداني (أكتوبر 2024م) ودليل أبريل 2022م:
    الغلاف والترويسة + T2 المعلومات الأساسية + T3 الوضع القانوني + T8 المرفقات أ–و + T4 الـ 18 بنداً
    + جداول النماذج 1–9 (أو 1–8 للبرامجي) + نسب الجاهزية المحسوبة + التوصيات الثلاث T5 + توقيعات اللجنة T6.
    """
    from django.template.loader import render_to_string
    from django.http import HttpResponse
    from .readiness_2024_service import build_readiness_workspace_context

    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'standard_version', 'agreement'
        ),
        pk=pk,
    )
    if not _can_view_phase3(request.user, application):
        return HttpResponseForbidden("غير مصرح لك باستعراض تقرير الفحص الأولي للجاهزية لهذا الطلب.")

    if check_pk is not None:
        chk = get_object_or_404(InitialReadinessCheck, pk=check_pk, application=application)
    else:
        chk = (
            application.initial_readiness_checks.filter(is_draft=False).order_by('-checked_at').first()
            or application.initial_readiness_checks.order_by('-updated_at').first()
        )
        if chk is None:
            messages.warning(request, "لم يتم إعداد تقرير فحص أولي للجاهزية لهذا الطلب بعد.")
            return redirect('accreditation:phase3_readiness_workspace', pk=pk)

    previous_chk = (
        application.initial_readiness_checks.filter(is_draft=False, checked_at__lt=chk.checked_at)
        .order_by('-checked_at')
        .first()
    )
    ws_ctx = build_readiness_workspace_context(application, readiness_check=chk, previous_check=previous_chk)

    from apps.accounts.models import SystemConfiguration
    sys_config = SystemConfiguration.objects.first()

    context = {
        'app': application,
        'chk': chk,
        'previous_chk': previous_chk,
        'sys_config': sys_config,
        'is_word_export': request.GET.get('download', '').lower() == 'doc',
        **ws_ctx,
    }

    if request.GET.get('download', '').lower() == 'doc':
        html_doc = render_to_string('accreditation/caqa_phase3_readiness_report.html', context, request=request)
        resp = HttpResponse(html_doc, content_type='application/msword; charset=utf-8')
        resp['Content-Disposition'] = f'attachment; filename="Readiness_Report_{application.application_number}_v{chk.pk}.doc"'
        return resp

    return render(request, 'accreditation/caqa_phase3_readiness_report.html', context)
