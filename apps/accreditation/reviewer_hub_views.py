"""
Reviewer Hub Views (بوابة الخبراء والمحكمين الخارجيين — 6 أقسام منظّمة حسب نوع المهمة والمرحلة)
==================================================================================================
محصورة حصراً بدور EXTERNAL_REVIEWER (أو مدير النظام)، وتفصل بوضوح كل مهمة دون تعارض تبديل رئيس/عضو:
  1. القسم الأول: لجان التحقق من الجاهزية (المرحلة ب — نموذج أكتوبر 2024م — ≤ 30 يوماً).
  2. القسم الثاني: فرق المراجعة المكتبية الأولية وقناة منسّق المجلس (المرحلة ت — ≤ 30 يوماً).
  3. القسم الثالث: تكليفات فرق التقييم الخارجي، إقرار النزاهة (COI)، والالتزامات الـ 8 (المرحلة ث).
  4. القسم الرابع: الزيارات الميدانية، الزيارات الـ 7 الرسمية، وتوزيع/تسليم المهام (المرحلة ج).
  5. القسم الخامس: المسودة، حق الرد، التقرير النهائي (≤ 14ي)، والمحضر المشترك (المرحلة ح).
  6. القسم السادس: فرق الدعم الفني الاختياري (مع تنبيه COI)، لجان الشكاوى (ص65)، ولجان الافتتاح (2023م).
"""
from django.shortcuts import render
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden
from django.utils import timezone

from apps.accounts.models import User
from apps.standards.models import StandardIndicator, AccreditationTrackType, RubricEvaluationLevel
from apps.site_visits.models import SiteVisitSchedule, AccreditationVisitRecord
from apps.grievances.models import InstitutionComplaint
from apps.institutions.models import OpeningRequest
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    ConflictOfInterestDeclaration,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    IndicatorEvaluationScore,
    InitialReadinessCheck,
    PreliminaryDeskReviewTeam,
    ReadinessVerificationCommittee,
    ReviewerClarificationRequest,
    ReviewerTaskAssignment,
    SecretariatHubState,
    TechnicalSupportEngagement,
)
from apps.standards.scoring_engine import compute_application_weighted_scores


def _is_reviewer_operator(user):
    """Strictly ONLY EXTERNAL_REVIEWER (or system superuser)."""
    return bool(
        user and user.is_authenticated and (
            user.role == User.Roles.EXTERNAL_REVIEWER or user.is_superuser
        )
    )


def _is_visible_to_reviewer(app):
    """Secretariat Central Broker Gate: hidden while TEAM_ASSIGNED_AT_SEC in legacy apps."""
    hub = getattr(app, 'secretariat_hub', None)
    if hub and hub.desk_status == SecretariatHubState.DeskReviewFlowStatus.TEAM_ASSIGNED_AT_SEC:
        return False
    return app is not None


def _build_reviewer_dossier_entry(app, user, is_chair, track_indicator_counts):
    coi = ConflictOfInterestDeclaration.objects.filter(application=app, reviewer=user).first()
    if not coi:
        coi_status = 'PENDING'
    elif coi.is_conflict_acknowledged:
        coi_status = 'CONFLICT'
    else:
        coi_status = 'CLEAN'

    team = getattr(app, 'review_team', None)
    prelim_team = getattr(app, 'preliminary_desk_team', None)
    readiness_comm = getattr(app, 'readiness_verification_committee', None)
    is_prelim_member = bool(prelim_team and prelim_team.is_member(user))
    is_prelim_chair = bool(prelim_team and prelim_team.chair_user_id == user.id)
    is_readiness_member = bool(readiness_comm and readiness_comm.is_member(user))
    is_readiness_chair = bool(readiness_comm and readiness_comm.chair_user_id == user.id)
    is_panel_chair = bool(team and team.chairperson_id == user.id)
    dossier_dispatched = bool(team and team.dossier_dispatched_to_team)
    is_ts_conflicted = user.id in TechnicalSupportEngagement.get_conflicted_user_ids(app)
    member_coi_signed = bool(team and team.members.filter(user=user, conflict_of_interest_signed=True).exists())
    effective_coi_clean = (coi_status == 'CLEAN' or (coi_status != 'CONFLICT' and member_coi_signed)) and not is_ts_conflicted
    if effective_coi_clean and coi_status == 'PENDING':
        coi_status = 'CLEAN'
    readiness_access = bool(is_readiness_member and not is_ts_conflicted)
    prelim_access = bool(is_prelim_member and not is_ts_conflicted)
    if (prelim_access or readiness_access) and coi_status == 'PENDING' and not team:
        coi_status = 'CLEAN'
    can_access_files = bool((effective_coi_clean and dossier_dispatched) or prelim_access or readiness_access)

    today = timezone.localdate()
    readiness_days_remaining = (
        (readiness_comm.due_date - today).days
        if (readiness_comm and readiness_comm.due_date) else None
    )
    prelim_days_remaining = (
        (prelim_team.preliminary_due_date - today).days
        if (prelim_team and prelim_team.preliminary_due_date) else None
    )

    visit = SiteVisitSchedule.objects.filter(application=app).first()
    visit_sent_to_team = bool(visit and (app.installment_2_cleared or visit.status in [
        SiteVisitSchedule.VisitStatus.SCHEDULED,
        SiteVisitSchedule.VisitStatus.IN_PROGRESS,
        SiteVisitSchedule.VisitStatus.COMPLETED,
    ]))
    desk_report = getattr(app, 'reviewer_desk_report', None)
    ext_report = getattr(app, 'external_report', None)
    final_eval_report = getattr(app, 'final_evaluation_report', None)
    tech_review_committee = getattr(app, 'technical_report_review', None)
    final_report_due_date = getattr(final_eval_report, 'final_report_due_date', None) if final_eval_report else None
    proposal_member = ExternalPanelProposalMember.objects.filter(
        proposal__application=app,
        user=user,
        status=ExternalPanelProposalMember.MemberStatus.APPROVED,
    ).select_related('proposal').order_by('-id').first()
    obligations_accepted = bool(proposal_member and getattr(proposal_member, 'obligations_accepted_at', None))

    total_inds = track_indicator_counts.get(app.track, 0)
    eval_inds = IndicatorEvaluationScore.objects.filter(application=app, evaluator=user).count()
    progress_pct = int((eval_inds / total_inds) * 100) if total_inds > 0 else 0

    weighted_summary = None
    if eval_inds > 0 or can_access_files:
        try:
            weighted_summary = compute_application_weighted_scores(app)
        except Exception:
            weighted_summary = None

    tasks_qs = ReviewerTaskAssignment.objects.filter(application=app).select_related('assigned_to', 'standard_category')
    my_tasks = list(tasks_qs.filter(assigned_to=user))
    all_team_tasks = list(tasks_qs) if is_panel_chair else []
    submitted_tasks_count = sum(
        1 for t in all_team_tasks
        if t.status in [ReviewerTaskAssignment.TaskStatus.SUBMITTED, ReviewerTaskAssignment.TaskStatus.ACCEPTED]
    )
    clarifications_count = ReviewerClarificationRequest.objects.filter(application=app).count()
    latest_readiness = InitialReadinessCheck.objects.filter(application=app, is_draft=False).order_by('-checked_at').first()

    return {
        'app': app,
        'team': team,
        'readiness_comm': readiness_comm,
        'latest_readiness': latest_readiness,
        'is_readiness_member': is_readiness_member,
        'is_readiness_chair': is_readiness_chair,
        'readiness_days_remaining': readiness_days_remaining,
        'prelim_team': prelim_team,
        'is_prelim_member': is_prelim_member,
        'is_prelim_chair': is_prelim_chair,
        'prelim_days_remaining': prelim_days_remaining,
        'clarifications_count': clarifications_count,
        'final_report_due_date': final_report_due_date,
        'obligations_accepted': obligations_accepted,
        'is_chair': is_chair,
        'is_panel_chair': is_panel_chair,
        'coi': coi,
        'coi_status': coi_status,
        'is_ts_conflicted': is_ts_conflicted,
        'proposal_member': proposal_member,
        'dossier_dispatched': dossier_dispatched,
        'can_access_files': can_access_files,
        'visit': visit,
        'visit_sent_to_team': visit_sent_to_team,
        'desk_report': desk_report,
        'ext_report': ext_report,
        'final_eval_report': final_eval_report,
        'tech_review_committee': tech_review_committee,
        'weighted_summary': weighted_summary,
        'total_inds': total_inds,
        'eval_inds': eval_inds,
        'progress_pct': progress_pct,
        'my_tasks': my_tasks,
        'all_team_tasks': all_team_tasks,
        'submitted_tasks_count': submitted_tasks_count,
        'evidences_count': app.evidences.count(),
    }


@login_required
def reviewer_hub_dashboard(request):
    """
    بوابة الخبراء والمحكمين الخارجيين الموحّدة (6 أقسام حسب نوع المهمة والمرحلة).
    محصورة حصراً بدور EXTERNAL_REVIEWER (أو مدير النظام).
    """
    if not _is_reviewer_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: بوابة فريق الخبراء والمحكمين الخارجيين مخصصة حصراً للمحكمين والخبراء الخارجيين."
        )

    user = request.user
    prog_ind_cnt = StandardIndicator.objects.filter(category__track=AccreditationTrackType.PROGRAMMATIC).count()
    med_ind_cnt = StandardIndicator.objects.filter(category__track=AccreditationTrackType.MEDICAL_PROGRAMMATIC).count()
    track_indicator_counts = {
        AccreditationTrackType.INSTITUTIONAL: StandardIndicator.objects.filter(category__track=AccreditationTrackType.INSTITUTIONAL).count(),
        AccreditationTrackType.PROGRAMMATIC: prog_ind_cnt,
        AccreditationTrackType.MEDICAL_PROGRAMMATIC: med_ind_cnt or prog_ind_cnt,
    }

    base_app_qs = AccreditationApplication.objects.select_related(
        'institution', 'college', 'program__college', 'review_team__chairperson',
        'preliminary_desk_team__chair_user', 'preliminary_desk_team__council_coordinator',
        'readiness_verification_committee__chair_user',
        'site_visit', 'technical_report_review__chair_member'
    ).prefetch_related(
        'review_team__members__user', 'preliminary_desk_team__members',
        'readiness_verification_committee__members', 'evidences'
    ).order_by('-updated_at')

    # 1) لجان التحقق من الجاهزية (المرحلة ب — ≤ 30ي)
    readiness_apps = list(
        base_app_qs.filter(
            Q(readiness_verification_committee__chair_user=user)
            | Q(readiness_verification_committee__members=user)
        ).distinct()
    )
    readiness_entries = [
        _build_reviewer_dossier_entry(
            a, user,
            bool(getattr(a, 'readiness_verification_committee', None) and a.readiness_verification_committee.chair_user_id == user.id),
            track_indicator_counts,
        )
        for a in readiness_apps if _is_visible_to_reviewer(a)
    ]
    pending_readiness_badge = sum(
        1 for e in readiness_entries if e['app'].status == ApplicationStatus.INITIAL_READINESS_CHECK
    )

    # 2) فرق المراجعة المكتبية الأولية (المرحلة ت — ≤ 30ي)
    prelim_apps = list(
        base_app_qs.filter(
            Q(preliminary_desk_team__chair_user=user)
            | Q(preliminary_desk_team__members=user)
        ).distinct()
    )
    prelim_entries = [
        _build_reviewer_dossier_entry(
            a, user,
            bool(getattr(a, 'preliminary_desk_team', None) and a.preliminary_desk_team.chair_user_id == user.id),
            track_indicator_counts,
        )
        for a in prelim_apps if _is_visible_to_reviewer(a)
    ]
    pending_prelim_badge = sum(
        1 for e in prelim_entries if e['app'].status == ApplicationStatus.TECHNICAL_DESK_REVIEW
    )

    # 3–5) فرق التقييم الخارجي المعتمد (المراحل ث–ج–ح) + خطابات التكليف بانتظار COI والالتزامات الـ 8
    panel_apps = list(
        base_app_qs.filter(
            Q(review_team__chairperson=user)
            | Q(review_team__members__user=user)
        ).distinct()
    )
    panel_entries = [
        _build_reviewer_dossier_entry(
            a, user,
            bool(getattr(a, 'review_team', None) and a.review_team.chairperson_id == user.id),
            track_indicator_counts,
        )
        for a in panel_apps if _is_visible_to_reviewer(a)
    ]

    pending_phase3_appointments = list(
        ExternalPanelProposalMember.objects.filter(
            user=user,
            status=ExternalPanelProposalMember.MemberStatus.APPROVED,
            proposal__status=ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT,
            coi_signed_at__isnull=True,
        ).select_related('proposal__application__institution').order_by('-appointment_sent_at')
    )
    pending_panel_coi_badge = (
        sum(1 for e in panel_entries if e['coi_status'] == 'PENDING')
        + len(pending_phase3_appointments)
    )

    # مهامي المسندة من رئيس الفريق + سجل الزيارات الـ 7 الرسمية والمفاجئة (ص66–68)
    all_my_member_tasks = list(
        ReviewerTaskAssignment.objects.filter(assigned_to=user)
        .select_related('application__institution', 'assigned_by', 'standard_category')
        .prefetch_related('standard_categories', 'assigned_indicators')
        .order_by('-created_at')
    )
    for mt in all_my_member_tasks:
        mt.target_indicators_list = list(mt.get_target_indicators())
        mt.works_list = mt.get_works_list()
    pending_tasks_badge = sum(
        1 for t in all_my_member_tasks
        if t.status in [ReviewerTaskAssignment.TaskStatus.ASSIGNED, ReviewerTaskAssignment.TaskStatus.IN_PROGRESS]
    )

    my_official_visits = list(
        AccreditationVisitRecord.objects.filter(
            assigned_visitors=user
        ).select_related('institution', 'application').order_by('-start_date', '-created_at')[:20]
    )

    # 6) فرق الدعم الفني الاختياري (COI Firewall) + لجان التحقيق في الشكاوى (ص65) + لجان الافتتاح (2023م)
    my_tech_support_engagements = list(
        TechnicalSupportEngagement.objects.filter(
            Q(team_chair=user) | Q(members__user=user)
        ).select_related('application__institution', 'application__program', 'team_chair').distinct().order_by('-requested_at')[:20]
    )
    active_ts_count = sum(
        1 for ts in my_tech_support_engagements
        if ts.status == TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS
    )

    my_complaint_investigations = list(
        InstitutionComplaint.objects.filter(
            investigation_reviewers=user
        ).select_related('institution', 'program', 'investigation_chair').order_by('-submitted_at')[:20]
    )
    active_complaint_inv_count = sum(
        1 for c in my_complaint_investigations
        if c.status == InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
    )

    my_opening_committees = list(
        OpeningRequest.objects.filter(
            Q(committee_chair=user) | Q(technical_committee=user)
        ).select_related('institution', 'target_college', 'committee_chair').distinct().order_by('-updated_at')[:20]
    )
    active_opening_count = sum(
        1 for op in my_opening_committees
        if op.stage in (
            OpeningRequest.Stage.STAGE_4_COI_PENDING,
            OpeningRequest.Stage.STAGE_4_VISIT_PLAN,
            OpeningRequest.Stage.STAGE_4_SITE_VISIT,
            OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION,
        )
    )

    # اختيار القسم النشط: إذا لم يُحدَّد ?section= نفتح تلقائياً أول قسم يحتوي على مهام للمستخدم
    raw_section = request.GET.get('section', '').strip()
    if raw_section:
        try:
            active_section = int(raw_section)
            if active_section < 1 or active_section > 6:
                active_section = 1
        except (ValueError, TypeError):
            active_section = 1
    else:
        if readiness_entries:
            active_section = 1
        elif prelim_entries:
            active_section = 2
        elif pending_phase3_appointments or panel_entries:
            active_section = 3
        elif my_tech_support_engagements or my_complaint_investigations or my_opening_committees:
            active_section = 6
        else:
            active_section = 1

    panel_accessible_count = sum(1 for e in panel_entries if e['can_access_files'])
    sec6_badge = active_ts_count + active_complaint_inv_count + active_opening_count
    sec6_total = len(my_tech_support_engagements) + len(my_complaint_investigations) + len(my_opening_committees)

    sections_meta = [
        {
            'num': 1,
            'title': '1. لجان التحقق من الجاهزية (المرحلة ب — 2024م)',
            'icon': 'fa-clipboard-check',
            'badge': pending_readiness_badge,
            'total': len(readiness_entries),
        },
        {
            'num': 2,
            'title': '2. المراجعة المكتبية الأولية وقناة المنسّق (المرحلة ت)',
            'icon': 'fa-magnifying-glass-chart',
            'badge': pending_prelim_badge,
            'total': len(prelim_entries),
        },
        {
            'num': 3,
            'title': '3. فرق التقييم الخارجي والنزاهة والالتزامات (ث)',
            'icon': 'fa-file-signature',
            'badge': pending_panel_coi_badge,
            'total': len(panel_entries) + len(pending_phase3_appointments),
        },
        {
            'num': 4,
            'title': '4. الزيارات الميدانية والـ 7 الرسمية ومهامي (ج)',
            'icon': 'fa-route',
            'badge': pending_tasks_badge,
            'total': panel_accessible_count + len(all_my_member_tasks) + len(my_official_visits),
        },
        {
            'num': 5,
            'title': '5. المسودة، حق الرد، النهائي، والمحضر المشترك (ح)',
            'icon': 'fa-file-shield',
            'badge': 0,
            'total': panel_accessible_count,
        },
        {
            'num': 6,
            'title': '6. الدعم الفني (COI)، الشكاوى (ص65)، والافتتاح',
            'icon': 'fa-hands-helping',
            'badge': sec6_badge,
            'total': sec6_total,
        },
    ]

    total_pending_all = (
        pending_readiness_badge
        + pending_prelim_badge
        + pending_panel_coi_badge
        + pending_tasks_badge
        + sec6_badge
    )

    from .hub_queues import get_caqa_6phase_queues_for_user
    caqa_6phase = get_caqa_6phase_queues_for_user(request.user)

    # توافق عكسي مع القوالب والاختبارات التي تتوقع entries / mode_phase3_appts / active_mode
    all_entries = readiness_entries + [e for e in prelim_entries if e['app'].pk not in {x['app'].pk for x in readiness_entries}]
    existing_ids = {x['app'].pk for x in all_entries}
    all_entries += [e for e in panel_entries if e['app'].pk not in existing_ids]
    has_any_chair = any(e['is_chair'] for e in all_entries) or any(pm.is_chair for pm in pending_phase3_appointments)

    context = {
        'active_mode': 'chair' if has_any_chair else 'member',
        'active_section': active_section,
        'caqa_6phase': caqa_6phase,
        'sections_meta': sections_meta,
        'total_pending_all': total_pending_all,
        'readiness_entries': readiness_entries,
        'prelim_entries': prelim_entries,
        'panel_entries': panel_entries,
        'entries': all_entries,
        'mode_phase3_appts': pending_phase3_appointments,
        'all_my_member_tasks': all_my_member_tasks,
        'my_official_visits': my_official_visits,
        'my_tech_support_engagements': my_tech_support_engagements,
        'active_ts_count': active_ts_count,
        'my_complaint_investigations': my_complaint_investigations,
        'active_complaint_inv_count': active_complaint_inv_count,
        'my_opening_committees': my_opening_committees,
        'active_opening_count': active_opening_count,
        'score_levels': RubricEvaluationLevel.choices,
    }
    return render(request, 'dashboard/roles/reviewer_hub.html', context)
