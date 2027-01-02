"""
Council Chairman (6 Sections) & Board Member (4 Sections) Dedicated Hubs (المرحلة الثامنة)
==========================================================================================
فصل تام وصارم للسلطات السيادية بين:

أولاً — بوابة رئيس مجلس الاعتماد الأكاديمي (COUNCIL_CHAIRMAN — 6 أقسام):
  1. ملفات التقييم الجامعة الواردة من أمين عام المجلس (إنشاء جلسة وإدراج الملف).
  2. إدارة جلسات المجلس، الدعوات، النصاب القانوني، والبدء/الإنهاء.
  3. إصدار القرارات النهائية للاعتماد والشهادات الرقمية (QR).
  4. التظلمات واللوائح والسياسات والترشيحات المرفوعة للمجلس.
  5. خطط التحسين المستمر وتقارير المتابعة السنوية وإصدار قرار المجلس بشأنها.
  6. سجل القرارات والشهادات ومحاضر الجلسات السيادية.

ثانياً — بوابة عضو مجلس الإدارة (BOARD_MEMBER / COUNCIL_VICE_CHAIRMAN — 4 أقسام):
  1. دعوات الجلسات وتأكيد الحضور (النصاب القانوني).
  2. قاعة التصويت السري المشفر (أثناء انعقاد الجلسة فقط).
  3. مكتبة دراسة ملفات التقييم الجامعة وخطط التحسين وتقارير المتابعة واللوائح والتظلمات.
  4. سجل حضوري ومشاركاتي والقرارات الصادرة.
"""
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.db.models import Q
from django.http import HttpResponseForbidden

from apps.accounts.models import User, record_audit_log, send_notification
from apps.accreditation.phase1_views import _dedupe_users, get_university_decision_trio
from apps.accreditation.phase2_views import get_council_secretary_users
from apps.accreditation.secretariat_hub_views import _log_sec_action
from apps.grievances.models import (
    GrievanceAppeal as RegistryGrievanceAppeal,
    GrievanceCommitteeMember,
    InstitutionComplaint,
)
from apps.surveillance.models import (
    ContinuousImprovementPlan,
    AnnualMonitoringReport,
    SurveillanceVisit,
    ImprovementSurveillanceCycle,
)
from .models import (
    CouncilEvaluationDossier,
    CouncilMeeting,
    CouncilMeetingAttendance,
    CouncilBallot,
    CouncilBallotVoterRecord,
    CouncilSecretVote,
    CouncilMeetingMinutes,
    AccreditationTier,
    AccreditationDecision,
    AccreditationCertificate,
    CouncilPolicy,
    BoardNomination,
    SovereignTransaction,
)


def _is_chairman_operator(user):
    """Strictly ONLY COUNCIL_CHAIRMAN (or system superuser)."""
    return bool(
        user and user.is_authenticated and (
            user.role == User.Roles.COUNCIL_CHAIRMAN or user.is_superuser
        )
    )


def _is_board_member_operator(user):
    """Strictly ONLY BOARD_MEMBER or COUNCIL_VICE_CHAIRMAN (or system superuser)."""
    return bool(
        user and user.is_authenticated and (
            user.role in [User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN]
            or user.is_superuser
        )
    )


def _get_secgen_users():
    return _dedupe_users(
        User.objects.filter(
            role=User.Roles.COUNCIL_SECRETARY_GENERAL,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


# ==============================================================================
# 1. بوابة رئيس مجلس الاعتماد الأكاديمي (COUNCIL_CHAIRMAN — 6 أقسام)
# ==============================================================================

@login_required
def chairman_hub_dashboard(request):
    """
    بوابة رئيس مجلس الاعتماد الأكاديمي (6 أقسام).
    محصورة حصراً بدور COUNCIL_CHAIRMAN (أو مدير النظام).
    """
    if not _is_chairman_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: بوابة رئيس مجلس الاعتماد الأكاديمي (6 أقسام) مخصصة حصراً لرئيس المجلس."
        )

    try:
        active_section = int(request.GET.get('section', 1))
        if active_section == 5:
            active_section = 4
        elif active_section == 6:
            active_section = 3
        elif active_section < 1 or active_section > 4:
            active_section = 1
    except (ValueError, TypeError):
        active_section = 1

    # التبويب الفرعي للقسم 2 (0 = عرض موحّد للكل، 1..6 = تبويب تخصصي لكل مرحلة/مسار)
    try:
        sec2_sub = int(request.GET.get('sub', 0)) if active_section == 2 else 0
        if sec2_sub < 0 or sec2_sub > 6:
            sec2_sub = 0
    except (ValueError, TypeError):
        sec2_sub = 0

    from .session_pipeline_service import build_chairman_sessions_pipeline_context
    sessions_pipeline = build_chairman_sessions_pipeline_context(request)

    # 1. القسم الأول: دورة الاعتماد المحدّثة (المراحل 1-3 و6) + ملفات وطلبات الافتتاح الواردة من الأمين العام
    from datetime import timedelta
    from apps.institutions.models import OpeningRequest
    from apps.accreditation.models import (
        AccreditationAgreement,
        AccreditationApplication,
        ApplicationStatus,
        TechnicalSupportEngagement,
        ExternalPanelProposal,
        TechnicalReportReviewCommittee,
    )
    # Top-level InstitutionComplaint imported at module level
    from apps.site_visits.models import AccreditationVisitRecord
    from apps.operations.models import Invoice as OpInvoice
    from apps.operations.fee_service import is_certificate_financially_cleared

    # مسارات رئيس المجلس الحصرية في دورة الاعتماد المحدّثة (المراحل 1، 2، 3، 6)
    ch_phase1_apps = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG,
                ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN,
                ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION,
                ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
                ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
            ]
        ).select_related('institution', 'program', 'agreement').order_by('-updated_at')[:30]
    )
    ch_phase2_ssr_apps = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN
        ).select_related('institution', 'program').order_by('-updated_at')[:30]
    )
    ch_phase2_need_readiness_committee = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.INITIAL_READINESS_CHECK,
            readiness_verification_committee__isnull=True,
        ).select_related('institution', 'program').order_by('-updated_at')[:30]
    )
    ch_phase2_readiness_pending_apps = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL
        ).select_related('institution', 'program').order_by('-updated_at')[:30]
    )
    ch_stage_t_team_formation = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION
        ).select_related('institution', 'program').order_by('-updated_at')[:30]
    )
    ch_stage_t_prelim_reports = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
            reviewer_desk_report__chairman_reviewed_at__isnull=True,
        ).select_related('institution', 'program', 'reviewer_desk_report', 'preliminary_desk_team__chair_user').order_by('-updated_at')[:30]
    )
    ch_stage_th_uni_objections = list(
        ExternalPanelProposal.objects.filter(
            university_response_status=ExternalPanelProposal.UniversityResponseStatus.OBJECTED,
            objection_council_decision='PENDING',
        ).select_related('application__institution', 'application__program').order_by('-university_responded_at', '-proposed_at')[:20]
    )
    ch_phase2_ts_pending = list(
        TechnicalSupportEngagement.objects.filter(
            fee_cleared=True,
            status__in=[
                TechnicalSupportEngagement.EngagementStatus.FEE_PENDING,
                TechnicalSupportEngagement.EngagementStatus.REQUESTED,
            ],
        ).select_related('application__institution', 'fee_invoice').order_by('-requested_at')[:20]
    )
    ch_phase3_proposals = list(
        ExternalPanelProposal.objects.filter(
            status__in=[
                ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
                ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING,
            ]
        ).select_related('application__institution', 'proposed_by', 'council_meeting').order_by('-proposed_at')[:25]
    )
    ch_phase6_ready_dossiers = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
                ApplicationStatus.IN_COUNCIL_REVIEW,
            ]
        ).select_related('institution', 'program', 'council_dossier').order_by('-updated_at')[:25]
    )
    ch_phase6_cert_queue_apps = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
        ).select_related('institution', 'program', 'council_decision').order_by('-updated_at')[:30]
    )
    ch_phase6_cert_queue = []
    for c_app in ch_phase6_cert_queue_apps:
        inst3 = OpInvoice.objects.filter(
            application=c_app,
            installment_stage=OpInvoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
        ).order_by('-issued_at').first()
        cleared = is_certificate_financially_cleared(c_app)
        ch_phase6_cert_queue.append({
            'app': c_app,
            'decision': getattr(c_app, 'council_decision', None),
            'inst3': inst3,
            'cleared': cleared,
        })

    sec1_incoming_dossiers = CouncilEvaluationDossier.objects.filter(
        status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
    ).select_related(
        'application__institution', 'application__program', 'compiled_by'
    ).order_by('-sent_to_chairman_at', '-updated_at')

    from apps.institutions.establishment_2023_engine import compute_program_establishment_2023_summary
    sec1_incoming_openings_qs = OpeningRequest.objects.filter(
        stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
        docketed_meeting__isnull=True,
    ).select_related(
        'institution', 'target_college', 'dg_technical_reviewed_by', 'committee_chair'
    ).order_by('-dg_technical_reviewed_at', '-updated_at')
    sec1_incoming_openings = []
    for _op in sec1_incoming_openings_qs:
        _op.eval_2023 = compute_program_establishment_2023_summary(_op, persist=False)
        sec1_incoming_openings.append(_op)

    sec1_docketed_openings = OpeningRequest.objects.filter(
        docketed_meeting__isnull=False,
    ).select_related('institution', 'docketed_meeting', 'docketed_ballot').order_by('-updated_at')[:20]

    sec1_docketed_dossiers = CouncilEvaluationDossier.objects.filter(
        status__in=[
            CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
            CouncilEvaluationDossier.DossierStatus.DECIDED,
        ]
    ).select_related('application__institution', 'docketed_meeting').order_by('-updated_at')[:20]

    # سجل اتفاقيات التقييم والاعتماد الرسمية (للطباعة A4/Word ومتابعة التمديد الوحيد ≤3 أشهر — ص56)
    today_date = timezone.localdate()
    expiring_threshold = today_date + timedelta(days=45)
    sec1_agreements = list(
        AccreditationAgreement.objects.select_related(
            'application__institution', 'application__program'
        ).order_by('-updated_at')[:20]
    )
    sec1_expiring_agreements_count = sum(
        1 for ag in sec1_agreements
        if ag.status == AccreditationAgreement.AgreementStatus.FULLY_EXECUTED
        and ag.expires_at
        and ag.expires_at <= expiring_threshold
    )

    # 2. القسم الثاني: إدارة جلسات المجلس، الدعوات، النصاب، والبدء/الإنهاء + لجان المراجعة الفنية (ص61–62)
    sec2_tech_review_committees = list(
        TechnicalReportReviewCommittee.objects.select_related(
            'application__institution', 'application__program', 'chair_member'
        ).order_by('-formed_at')[:20]
    )
    sec2_apps_needing_tech_committee = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING,
                ApplicationStatus.FINAL_REPORT_READY,
                ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
            ],
            technical_report_review__isnull=True,
        ).select_related('institution', 'program').order_by('-updated_at')[:15]
    )
    sec2_tech_pending_count = len(sec2_apps_needing_tech_committee) + sum(
        1 for tc in sec2_tech_review_committees
        if tc.status != TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
    )
    meeting_status_filter = request.GET.get('meeting_status', 'all').strip().lower()
    all_meetings_base = CouncilMeeting.objects.all()
    sec2_status_counts = {
        'all': all_meetings_base.count(),
        'upcoming': all_meetings_base.filter(status__in=[
            CouncilMeeting.MeetingStatus.DRAFT,
            CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
            CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
        ]).count(),
        'in_session': all_meetings_base.filter(status=CouncilMeeting.MeetingStatus.IN_SESSION).count(),
        'completed': all_meetings_base.filter(status__in=[
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ]).count(),
        'cancelled': all_meetings_base.filter(status=CouncilMeeting.MeetingStatus.CANCELLED).count(),
    }
    sec2_meetings_filtered = all_meetings_base
    if meeting_status_filter == 'upcoming':
        sec2_meetings_filtered = sec2_meetings_filtered.filter(status__in=[
            CouncilMeeting.MeetingStatus.DRAFT,
            CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
            CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
        ])
    elif meeting_status_filter == 'in_session':
        sec2_meetings_filtered = sec2_meetings_filtered.filter(status=CouncilMeeting.MeetingStatus.IN_SESSION)
    elif meeting_status_filter == 'completed':
        sec2_meetings_filtered = sec2_meetings_filtered.filter(status__in=[
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ])
    elif meeting_status_filter == 'cancelled':
        sec2_meetings_filtered = sec2_meetings_filtered.filter(status=CouncilMeeting.MeetingStatus.CANCELLED)

    sec2_meetings_qs = sec2_meetings_filtered.prefetch_related(
        'attendances__member',
        'docketed_dossiers__application__institution',
        'agenda_items__panel_proposal',
        'agenda_items__complaint',
        'agenda_items__policy',
        'agenda_items__registry_grievance',
        'ballots',
    ).order_by('-created_at')[:30]
    eligible_board_members = list(
        User.objects.filter(
            role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('first_name', 'username')
    )
    sec2_meetings = []
    for m in sec2_meetings_qs:
        invited_member_ids = set(m.attendances.values_list('member_id', flat=True))
        uninvited_members = [bm for bm in eligible_board_members if bm.pk not in invited_member_ids]
        m_items = list(m.agenda_items.all())
        agenda_count = len(m_items)
        item_badges = []
        doss_c = sum(1 for it in m_items if it.evaluation_dossier_id)
        prop_c = sum(1 for it in m_items if it.panel_proposal_id)
        comp_c = sum(1 for it in m_items if it.complaint_id)
        grv_c = sum(1 for it in m_items if it.registry_grievance_id)
        pol_c = sum(1 for it in m_items if it.policy_id)
        open_c = OpeningRequest.objects.filter(docketed_meeting=m).count()
        surv_c = ImprovementSurveillanceCycle.objects.filter(docketed_meeting=m).count()
        if doss_c:
            item_badges.append({'label': f'{doss_c} ملف تقييم', 'cls': 'bg-primary'})
        if prop_c:
            item_badges.append({'label': f'{prop_c} مقترح فريق م3', 'cls': 'bg-info text-dark'})
        if open_c:
            item_badges.append({'label': f'{open_c} استحداث برنامج', 'cls': 'bg-success'})
        if grv_c:
            item_badges.append({'label': f'{grv_c} تظلم رسمي', 'cls': 'bg-danger'})
        if comp_c:
            item_badges.append({'label': f'{comp_c} شكوى ص65', 'cls': 'bg-dark'})
        if pol_c:
            item_badges.append({'label': f'{pol_c} لائحة', 'cls': 'bg-secondary'})
        if surv_c:
            item_badges.append({'label': f'{surv_c} دورة تحسين', 'cls': 'bg-warning text-dark'})
        is_concluded = m.status in [
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ]
        sec2_meetings.append({
            'meeting': m,
            'confirmed_count': m.confirmed_attendance_count(),
            'quorum_required': m.effective_quorum_required(),
            'quorum_met': m.is_quorum_met(),
            'agenda_count': agenda_count,
            'item_badges': item_badges,
            'is_concluded': is_concluded,
            'uninvited_members': uninvited_members,
            'can_cancel': m.status in [
                CouncilMeeting.MeetingStatus.DRAFT,
                CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
                CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
            ],
            'invited_count': m.attendances.filter(
                attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER
            ).count(),
        })

    # 3. القسم الثالث: إصدار القرارات النهائية للاعتماد والشهادات الرقمية (QR)
    sec3_ready_for_decision = CouncilEvaluationDossier.objects.filter(
        status=CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
        docketed_meeting__status__in=[
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ]
    ).select_related(
        'application__institution', 'application__program', 'docketed_meeting'
    ).order_by('-updated_at')

    sec3_items = []
    for d in sec3_ready_for_decision:
        ballot = CouncilBallot.objects.filter(
            meeting=d.docketed_meeting, application=d.application
        ).order_by('-closed_at').first()
        sec3_items.append({
            'dossier': d,
            'ballot': ballot,
            'analytics': ballot.get_tier_analytics() if ballot else None,
        })

    sec3_opening_ready = OpeningRequest.objects.filter(
        stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
        docketed_meeting__status__in=[
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ],
        docketed_ballot__status=CouncilBallot.BallotStatus.CLOSED,
    ).select_related('institution', 'target_college', 'docketed_meeting', 'docketed_ballot').order_by('-updated_at')

    # 4. القسم الرابع: التظلمات واللوائح والسياسات والترشيحات المرفوعة للمجلس
    sec4_grievances_qs = RegistryGrievanceAppeal.objects.filter(
        status__in=[
            RegistryGrievanceAppeal.AppealStatus.SENT_TO_CHAIRMAN,
            RegistryGrievanceAppeal.AppealStatus.FORMALLY_ACCEPTED,
            RegistryGrievanceAppeal.AppealStatus.COMMITTEE_ASSIGNED,
            RegistryGrievanceAppeal.AppealStatus.COI_COMPLETED_AWAITING_DOSSIER,
            RegistryGrievanceAppeal.AppealStatus.UNDER_COMMITTEE_INVESTIGATION,
            RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_PENDING_LEGAL,
            RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
            RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL,
            RegistryGrievanceAppeal.AppealStatus.RULING_PENDING_LEGAL_SIGN,
        ]
    ).select_related('institution', 'decision__application', 'finance_cleared_by').order_by('-updated_at')
    sec4_policies = CouncilPolicy.objects.order_by('-updated_at')[:30]
    sec4_nominations = BoardNomination.objects.order_by('-updated_at')[:30]

    # نظام الشكاوى الرسمي ضد المؤسسات المعتمدة (دليل أبريل 2022 ص64–65 — مهل 14 / 10 / 60 يوماً)
    sec4_complaints_qs = InstitutionComplaint.objects.select_related(
        'institution', 'program', 'investigation_chair', 'investigation_legal_member'
    ).order_by('-submitted_at')
    sec4_complaints = list(sec4_complaints_qs[:30])
    sec4_complaints_pending_count = sec4_complaints_qs.filter(
        status__in=[
            InstitutionComplaint.ComplaintStatus.SUBMITTED,
            InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION,
            InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED,
            InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
            InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
        ]
    ).count()

    # 5. القسم الخامس (المضاف): خطط التحسين المستمر وتقارير المتابعة السنوية وإصدار قرار بشأنها
    sec5_improvement_plans = ContinuousImprovementPlan.objects.select_related(
        'decision__application__institution',
        'decision__application__program',
        'decided_by',
    ).prefetch_related('action_items').order_by('-submission_date', '-id')
    sec5_pending_plans_count = sec5_improvement_plans.filter(
        status__in=[
            ContinuousImprovementPlan.PlanStatus.SUBMITTED,
            ContinuousImprovementPlan.PlanStatus.UNDER_REVIEW,
            ContinuousImprovementPlan.PlanStatus.RESUBMITTED,
            ContinuousImprovementPlan.PlanStatus.TECHNICALLY_REVIEWED,
            ContinuousImprovementPlan.PlanStatus.REFERRED_TO_COUNCIL,
        ]
    ).count()

    sec5_annual_reports_qs = AnnualMonitoringReport.objects.select_related(
        'decision__application__institution',
        'decision__application__program',
    ).order_by('-submission_date', '-id')
    sec5_pending_reports_count = sec5_annual_reports_qs.filter(
        review_status__in=[
            AnnualMonitoringReport.ReviewStatus.SUBMITTED,
            AnnualMonitoringReport.ReviewStatus.UNDER_REVIEW,
            AnnualMonitoringReport.ReviewStatus.RESUBMITTED,
            AnnualMonitoringReport.ReviewStatus.TECHNICALLY_ACCEPTED,
            AnnualMonitoringReport.ReviewStatus.REFERRED_TO_COUNCIL,
        ]
    ).count()

    sec5_surveillance_visits = SurveillanceVisit.objects.select_related(
        'decision__application__institution'
    ).order_by('-visit_date')[:20]

    # سجل الزيارات الـ 7 الرسمية والزيارات المفاجئة غير المجدولة (دليل أبريل 2022 ص66–68)
    sec5_official_visits = list(
        AccreditationVisitRecord.objects.select_related(
            'institution', 'application', 'ordered_by'
        ).order_by('-start_date', '-created_at')[:25]
    )
    sec5_active_official_visits_count = AccreditationVisitRecord.objects.filter(
        status__in=[
            AccreditationVisitRecord.RecordStatus.SCHEDULED,
            AccreditationVisitRecord.RecordStatus.IN_PROGRESS,
        ]
    ).count()

    sec5_surveillance_cycles = ImprovementSurveillanceCycle.objects.select_related(
        'decision__application__institution',
        'decision__application__program',
        'closure_report',
        'docketed_meeting',
    ).order_by('-updated_at')[:30]
    sec5_pending_cycles_count = ImprovementSurveillanceCycle.objects.filter(
        current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING
    ).count()

    # 6. القسم السادس: سجل القرارات والشهادات ومذكرات الإخطار الخارجية ومحاضر الجلسات السيادية
    from apps.decisions.models import AccreditationExternalNotice
    sec6_decisions = AccreditationDecision.objects.select_related(
        'application__institution', 'application__program', 'meeting', 'certificate'
    ).order_by('-decision_date', '-created_at')[:40]
    sec6_certificates = AccreditationCertificate.objects.select_related(
        'decision__application__institution'
    ).order_by('-issue_date')[:30]
    sec6_minutes = CouncilMeetingMinutes.objects.select_related('meeting').order_by('-created_at')[:20]
    sec6_pending_notices = AccreditationExternalNotice.objects.select_related(
        'decision__application__institution', 'certificate', 'prepared_by'
    ).filter(
        status=AccreditationExternalNotice.NoticeStatus.SENT_FOR_CHAIRMAN_SIGN
    ).order_by('-updated_at')
    sec6_dispatched_notices = AccreditationExternalNotice.objects.select_related(
        'decision__application__institution', 'certificate', 'signed_by', 'acknowledged_by'
    ).filter(
        status__in=[
            AccreditationExternalNotice.NoticeStatus.SIGNED_AND_DISPATCHED,
            AccreditationExternalNotice.NoticeStatus.ACKNOWLEDGED_BY_MINISTRY,
        ]
    ).order_by('-dispatched_at')[:25]

    ch_eval_sec1_count = (
        len(ch_phase1_apps)
        + len(ch_phase2_ssr_apps)
        + len(ch_phase2_ts_pending)
        + len(ch_phase3_proposals)
        + len(ch_phase6_ready_dossiers)
    )
    ch_cert_cleared_ready_count = sum(1 for x in ch_phase6_cert_queue if x['cleared'])
    sec1_badge = sec1_incoming_dossiers.count() + len(sec1_incoming_openings) + ch_eval_sec1_count
    sec2_badge = CouncilMeeting.objects.filter(
        status__in=[
            CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
            CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
            CouncilMeeting.MeetingStatus.IN_SESSION,
        ]
    ).count() + sec2_tech_pending_count
    sec3_badge = len(sec3_items) + sec3_opening_ready.count() + ch_cert_cleared_ready_count
    sec4_badge = (
        sec4_grievances_qs.filter(status=RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL).count()
        + sec4_complaints_pending_count
    )
    sec5_badge = sec5_pending_plans_count + sec5_pending_reports_count + sec5_pending_cycles_count + sec5_active_official_visits_count
    sec6_badge = sec6_pending_notices.count()

    sec1_pipeline_badge = sessions_pipeline['pipeline_total_pending']
    sec2_exec_badge = (
        len(ch_phase1_apps)
        + len(ch_phase2_ssr_apps)
        + len(ch_phase2_need_readiness_committee)
        + len(ch_phase2_readiness_pending_apps)
        + len(ch_stage_t_team_formation)
        + len(ch_stage_t_prelim_reports)
        + len(ch_stage_th_uni_objections)
        + len(ch_phase2_ts_pending)
        + sec2_tech_pending_count
        + sec4_complaints_pending_count
        + sec5_active_official_visits_count
    )
    sec3_certs_badge = ch_cert_cleared_ready_count + sec6_pending_notices.count()
    sec4_oversight_badge = sec5_pending_plans_count + sec5_pending_reports_count

    sections_meta = [
        {
            'num': 1,
            'title': '1. إدارة الجلسات والتصويت والقرارات',
            'icon': 'fa-people-roof',
            'badge': sec1_pipeline_badge,
            'total': (
                sessions_pipeline['incoming_total']
                + sessions_pipeline['saved_draft_total']
                + len(sessions_pipeline['ready_meetings'])
                + len(sessions_pipeline['quorum_met_meetings'])
                + len(sessions_pipeline['in_session_meetings'])
                + sessions_pipeline['result_pending_total']
            ),
        },
        {
            'num': 2,
            'title': '2. المهام التنفيذية قبل الجلسات واللجان والزيارات الـ 7',
            'icon': 'fa-briefcase',
            'badge': sec2_exec_badge,
            'total': len(ch_phase1_apps) + len(sec1_agreements) + len(sec2_tech_review_committees) + len(sec4_complaints) + len(sec5_official_visits),
        },
        {
            'num': 3,
            'title': '3. الشهادات (QR)، قفل الدفعة 3، والإخطارات الخارجية',
            'icon': 'fa-award',
            'badge': sec3_certs_badge,
            'total': len(ch_phase6_cert_queue) + sec6_certificates.count() + sec6_pending_notices.count(),
        },
        {
            'num': 4,
            'title': '4. المتابعة والإشراف والسجلات العامة والترشيحات',
            'icon': 'fa-chart-line',
            'badge': sec4_oversight_badge,
            'total': sec5_improvement_plans.count() + sec5_annual_reports_qs.count() + sec6_decisions.count() + sec4_policies.count(),
        },
    ]

    from apps.accreditation.hub_queues import get_caqa_6phase_queues_for_user
    caqa_6phase = get_caqa_6phase_queues_for_user(request.user)

    ch_sec2_sub_tabs = [
        {'num': 0, 'title': 'الكل', 'icon': 'fa-layer-group', 'badge': sec2_exec_badge},
        {'num': 1, 'title': '1. أ: التأهل والاتفاقيات', 'icon': 'fa-file-signature', 'badge': len(ch_phase1_apps) + sec1_expiring_agreements_count},
        {'num': 2, 'title': '2. الدعم الفني (COI)', 'icon': 'fa-hands-helping', 'badge': len(ch_phase2_ts_pending)},
        {'num': 3, 'title': '3. ب: لجان الجاهزية (30ي)', 'icon': 'fa-clipboard-check', 'badge': len(ch_phase2_ssr_apps) + len(ch_phase2_need_readiness_committee) + len(ch_phase2_readiness_pending_apps)},
        {'num': 4, 'title': '4. ت: المراجعة الأولية والمنسّق', 'icon': 'fa-magnifying-glass-chart', 'badge': len(ch_stage_t_team_formation) + len(ch_stage_t_prelim_reports)},
        {'num': 5, 'title': '5. ث–ح: الاعتراضات، الفنية، والزيارات', 'icon': 'fa-route', 'badge': len(ch_stage_th_uni_objections) + len(sec2_apps_needing_tech_committee)},
        {'num': 6, 'title': '6. التظلمات والشكاوى (ص64–65)', 'icon': 'fa-scale-balanced', 'badge': sec4_grievances_qs.count() + sec4_complaints_pending_count},
    ]

    context = {
        'active_section': active_section,
        'sec2_sub': sec2_sub,
        'ch_sec2_sub_tabs': ch_sec2_sub_tabs,
        'sections_meta': sections_meta,
        'sessions_pipeline': sessions_pipeline,
        'caqa_6phase': caqa_6phase,
        'total_pending_all': sec1_pipeline_badge + sec2_exec_badge + sec3_certs_badge + sec4_oversight_badge,
        'ch_phase1_apps': ch_phase1_apps,
        'ch_phase2_ssr_apps': ch_phase2_ssr_apps,
        'ch_phase2_need_readiness_committee': ch_phase2_need_readiness_committee,
        'ch_phase2_readiness_pending_apps': ch_phase2_readiness_pending_apps,
        'ch_stage_t_team_formation': ch_stage_t_team_formation,
        'ch_stage_t_prelim_reports': ch_stage_t_prelim_reports,
        'ch_stage_th_uni_objections': ch_stage_th_uni_objections,
        'ch_phase2_ts_pending': ch_phase2_ts_pending,
        'ch_phase3_proposals': ch_phase3_proposals,
        'ch_phase6_ready_dossiers': ch_phase6_ready_dossiers,
        'ch_phase6_cert_queue': ch_phase6_cert_queue,
        'sec1_incoming_dossiers': sec1_incoming_dossiers,
        'sec1_incoming_openings': sec1_incoming_openings,
        'sec1_docketed_dossiers': sec1_docketed_dossiers,
        'sec1_docketed_openings': sec1_docketed_openings,
        'sec1_agreements': sec1_agreements,
        'sec1_expiring_agreements_count': sec1_expiring_agreements_count,
        'sec2_meetings': sec2_meetings,
        'meeting_status_filter': meeting_status_filter,
        'sec2_status_counts': sec2_status_counts,
        'sec2_tech_review_committees': sec2_tech_review_committees,
        'sec2_apps_needing_tech_committee': sec2_apps_needing_tech_committee,
        'eligible_board_members': eligible_board_members,
        'sec3_items': sec3_items,
        'sec3_opening_ready': sec3_opening_ready,
        'opening_board_rec_choices': OpeningRequest.BoardRecommendation.choices,
        'decision_types': AccreditationDecision.DecisionType.choices,
        'accreditation_tiers': AccreditationTier.choices,
        'sec4_grievances': sec4_grievances_qs[:30],
        'sec4_complaints': sec4_complaints,
        'sec4_complaints_pending_count': sec4_complaints_pending_count,
        'sec4_policies': sec4_policies,
        'sec4_nominations': sec4_nominations,
        'sec5_improvement_plans': sec5_improvement_plans[:40],
        'sec5_annual_reports': sec5_annual_reports_qs[:35],
        'sec5_surveillance_cycles': sec5_surveillance_cycles,
        'sec5_official_visits': sec5_official_visits,
        'sec5_active_official_visits_count': sec5_active_official_visits_count,
        'sec6_pending_notices': sec6_pending_notices,
        'sec6_dispatched_notices': sec6_dispatched_notices,
        'sec5_surveillance_visits': sec5_surveillance_visits,
        'sec6_decisions': sec6_decisions,
        'sec6_certificates': sec6_certificates,
        'sec6_minutes': sec6_minutes,
    }
    return render(request, 'dashboard/roles/chairman_hub.html', context)


@login_required
def chairman_decide_improvement_plan(request, plan_pk):
    """
    القسم 5 (رئيس المجلس فقط): إصدار قرار مجلس الإدارة بشأن خطة التحسين المستمر
    (اعتماد رسمي / طلب متابعة استطلاعية ميدانية / إعادة للتعديل / اعتماد اكتمال وإغلاق).
    """
    if not _is_chairman_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إصدار قرار المجلس بشأن خطط التحسين المستمر مخصص حصراً لرئيس مجلس الاعتماد."
        )

    plan = get_object_or_404(
        ContinuousImprovementPlan.objects.select_related('decision__application__institution'),
        pk=plan_pk,
    )
    app = plan.decision.application

    if request.method == 'POST':
        target_status = request.POST.get('plan_decision', '').strip()
        notes = request.POST.get('approval_notes', '').strip()
        allowed_decisions = {
            ContinuousImprovementPlan.PlanStatus.APPROVED_BY_COUNCIL,
            ContinuousImprovementPlan.PlanStatus.FOLLOWUP_REQUIRED,
            ContinuousImprovementPlan.PlanStatus.NEEDS_REVISION,
            ContinuousImprovementPlan.PlanStatus.COMPLETED,
        }
        if target_status not in allowed_decisions:
            messages.error(request, "يرجى اختيار قرار صحيح لخطة التحسين المستمر.")
            return redirect('/decisions/chairman-hub/?section=5')

        with transaction.atomic():
            plan.status = target_status
            plan.is_approved_by_council = target_status in [
                ContinuousImprovementPlan.PlanStatus.APPROVED_BY_COUNCIL,
                ContinuousImprovementPlan.PlanStatus.COMPLETED,
            ]
            plan.approval_notes = notes or plan.approval_notes
            plan.decided_by = request.user
            plan.decided_at = timezone.now()
            plan.save()

            _log_sec_action(
                section_number=5,
                action_code='CHAIRMAN_IMPROVEMENT_PLAN_DECIDED',
                title=f"قرار رئيس المجلس في خطة التحسين ({plan.plan_title}): {plan.get_status_display()}",
                actor=request.user,
                application=app,
                target_role='UNIVERSITY',
                notes=notes,
            )
            record_audit_log(
                user=request.user,
                action='COUNCIL_IMPROVEMENT_PLAN_DECISION',
                target_model='ContinuousImprovementPlan',
                target_id=plan.pk,
                details=f"قرار رئيس المجلس بشأن خطة التحسين ({plan.plan_title}) لـ ({app.institution.name}): {plan.get_status_display()}. {notes}",
                request=request,
            )

            recipients = _dedupe_users(
                get_university_decision_trio(app) + _get_secgen_users() + get_council_secretary_users()
            )
            for u in recipients:
                send_notification(
                    user=u,
                    title=f"صدور قرار مجلس الاعتماد بشأن خطة التحسين المستمر ({app.institution.name})",
                    message=(
                        f"أصدر رئيس مجلس الاعتماد الأكاديمي قراره بشأن خطة التحسين ({plan.plan_title}) "
                        f"للطلب ({app.application_number}): [{plan.get_status_display()}]. "
                        f"{f'توجيهات المجلس: {notes}' if notes else ''}"
                    ),
                    url=f"/surveillance/manage/{plan.decision.pk}/",
                )

        messages.success(request, f"تم إصدار قرار المجلس في خطة التحسين ({plan.plan_title}): {plan.get_status_display()}.")

    return redirect('/decisions/chairman-hub/?section=5')


@login_required
def chairman_decide_annual_report(request, report_pk):
    """
    القسم 5 (رئيس المجلس فقط): إصدار قرار مجلس الإدارة بشأن تقرير المتابعة السنوي
    (استمرار سريان الاعتماد / إقرار زيارة استطلاعية ميدانية / توجيه إنذار واشتراطات تصحيحية).
    """
    if not _is_chairman_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إصدار قرار المجلس بشأن تقارير المتابعة السنوية مخصص حصراً لرئيس مجلس الاعتماد."
        )

    report = get_object_or_404(
        AnnualMonitoringReport.objects.select_related('decision__application__institution'),
        pk=report_pk,
    )
    app = report.decision.application

    if request.method == 'POST':
        target_status = request.POST.get('report_decision', '').strip()
        feedback = request.POST.get('council_feedback_comments', '').strip()
        allowed_decisions = {
            AnnualMonitoringReport.ReviewStatus.SATISFACTORY,
            AnnualMonitoringReport.ReviewStatus.TRIGGER_SITE_AUDIT,
            AnnualMonitoringReport.ReviewStatus.ACTION_REQUIRED,
        }
        if target_status not in allowed_decisions:
            messages.error(request, "يرجى اختيار قرار صحيح لتقرير المتابعة السنوي.")
            return redirect('/decisions/chairman-hub/?section=5')

        with transaction.atomic():
            report.review_status = target_status
            report.council_feedback_comments = feedback or report.council_feedback_comments
            report.decided_at = timezone.now()
            report.save(update_fields=['review_status', 'council_feedback_comments', 'decided_at'])

            _log_sec_action(
                section_number=5,
                action_code='CHAIRMAN_ANNUAL_REPORT_DECIDED',
                title=f"قرار رئيس المجلس في تقرير المتابعة السنوي (السنة {report.year_number} — {app.institution.name}): {report.get_review_status_display()}",
                actor=request.user,
                application=app,
                target_role='UNIVERSITY',
                notes=feedback,
            )
            record_audit_log(
                user=request.user,
                action='COUNCIL_ANNUAL_REPORT_DECISION',
                target_model='AnnualMonitoringReport',
                target_id=report.pk,
                details=f"قرار رئيس المجلس في تقرير المتابعة السنوي ({report.reporting_period}) لـ ({app.institution.name}): {report.get_review_status_display()}. {feedback}",
                request=request,
            )

            recipients = _dedupe_users(
                get_university_decision_trio(app) + _get_secgen_users() + get_council_secretary_users()
            )
            for u in recipients:
                send_notification(
                    user=u,
                    title=f"قرار مجلس الاعتماد في تقرير المتابعة السنوي ({report.reporting_period}) — {app.institution.name}",
                    message=(
                        f"أصدر رئيس مجلس الاعتماد قراره بشأن تقرير المتابعة السنوي (السنة {report.year_number}): "
                        f"[{report.get_review_status_display()}]. {feedback}"
                    ),
                    url=f"/surveillance/manage/{report.decision.pk}/",
                )

        messages.success(request, f"تم إصدار قرار المجلس في تقرير المتابعة السنوي ({report.reporting_period}): {report.get_review_status_display()}.")

    return redirect('/decisions/chairman-hub/?section=5')


@login_required
def chairman_approve_policy(request, policy_pk):
    """القسم 4 (رئيس المجلس فقط): إقرار لائحة/سياسة بالمجلس ورفعها للمصادقة الوزارية."""
    if not _is_chairman_operator(request.user):
        return HttpResponseForbidden("غير مصرح لك: إقرار اللوائح والسياسات بالمجلس مخصص حصراً لرئيس مجلس الاعتماد.")

    policy = get_object_or_404(CouncilPolicy, pk=policy_pk)
    if policy.status in [
        CouncilPolicy.RatificationStatus.RATIFIED,
        CouncilPolicy.RatificationStatus.EFFECTIVE,
        CouncilPolicy.RatificationStatus.SUPERSEDED,
    ]:
        return HttpResponseForbidden("اللائحة مصادق عليها أو نافذة رسمياً ولا يمكن تعديل قرار المجلس بشأنها.")

    if request.method == 'POST':
        action = request.POST.get('policy_action', 'APPROVE').strip()
        notes = request.POST.get('notes', '').strip()
        with transaction.atomic():
            if action == 'APPROVE':
                policy.status = CouncilPolicy.RatificationStatus.PENDING_RATIFICATION
                policy.submission_date = timezone.now().date()
                if not policy.council_session_ref:
                    policy.council_session_ref = f"إقرار رئاسة المجلس بتاريخ {timezone.now().date()}"
                policy.save(update_fields=['status', 'submission_date', 'council_session_ref', 'updated_at'])
                msg_title = f"إقرار المجلس للسياسة/اللائحة ({policy.title}) ورفعها للمصادقة الوزارية"

                # تسجيل معاملة سيادية وإشعار معالي الوزير للمصادقة
                min_user = User.objects.filter(role=User.Roles.MINISTER, is_active=True).first()
                trx_ref = f"POL-REF-{timezone.now().year}-{policy.pk:04d}"
                SovereignTransaction.objects.get_or_create(
                    reference_number=trx_ref,
                    defaults={
                        'transaction_type': SovereignTransaction.TransactionType.POLICY_RATIFICATION,
                        'sender': request.user,
                        'recipient': min_user,
                        'sending_authority': "مجلس الاعتماد الأكاديمي - رئاسة المجلس",
                        'receiving_authority': "وزارة التعليم العالي والبحث العلمي - ديوان معالي الوزير",
                        'subject': f"إحالة ({policy.title}) للمصادقة الوزارية والنفاذ",
                        'description': f"وثيقة ({policy.get_policy_type_display()}) الإصدار ({policy.version_number}) — {policy.council_session_ref}",
                        'official_document': policy.document_file,
                        'status': SovereignTransaction.TransactionStatus.SUBMITTED,
                    },
                )
                for m_user in User.objects.filter(role=User.Roles.MINISTER, is_active=True):
                    send_notification(
                        user=m_user,
                        title=f"لائحة/سياسة مقرة من المجلس للمصادقة الوزارية: {policy.title}",
                        message=(
                            f"أقرّ مجلس الاعتماد الأكاديمي ({policy.get_policy_type_display()}): ({policy.title} v{policy.version_number}) "
                            f"وأحالها لمعاليكم للمصادقة الوزارية وإصدار القرار التنفيذي. {notes}"
                        ),
                        url="/decisions/minister/policies/",
                    )
            else:
                policy.status = CouncilPolicy.RatificationStatus.RETURNED_WITH_REMARKS
                policy.save(update_fields=['status', 'updated_at'])
                msg_title = f"إعادة اللائحة ({policy.title}) بملاحظات من رئيس المجلس"

            _log_sec_action(
                section_number=7,
                action_code='CHAIRMAN_POLICY_DECISION',
                title=msg_title,
                actor=request.user,
                target_role=User.Roles.COUNCIL_SECRETARY,
                notes=notes,
            )
            for sec in get_council_secretary_users():
                send_notification(
                    user=sec,
                    title=msg_title,
                    message=f"أصدر رئيس المجلس توجيهه بشأن ({policy.title}): {policy.get_status_display()}. {notes}",
                    url="/accreditation/secretariat-hub/?section=7",
                )
        messages.success(request, f"تم تحديث موقف اللائحة ({policy.title}) إلى: {policy.get_status_display()}.")

    return redirect('/decisions/chairman-hub/?section=4')


# ==============================================================================
# 2. بوابة عضو مجلس الإدارة (BOARD_MEMBER / COUNCIL_VICE_CHAIRMAN — 4 أقسام)
# ==============================================================================

@login_required
def board_member_hub_dashboard(request):
    """
    بوابة عضو مجلس الإدارة (4 أقسام) — معزولة تماماً عن صلاحيات رئيس المجلس.
    محصورة بأعضاء مجلس الإدارة ونائب الرئيس (أو مدير النظام).
    """
    if not _is_board_member_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: بوابة عضو مجلس الإدارة (4 أقسام) مخصصة حصراً لأعضاء مجلس إدارة الاعتماد."
        )

    user = request.user
    raw_sec = request.GET.get('section', '1')
    raw_sub = request.GET.get('sub', '')
    try:
        active_section = int(raw_sec)
    except (ValueError, TypeError):
        active_section = 1
    if active_section < 1 or active_section > 5:
        active_section = 1

    if active_section == 1:
        try:
            active_sub = int(raw_sub) if raw_sub else 1
        except (ValueError, TypeError):
            active_sub = 1
        if active_sub < 1 or active_sub > 3:
            active_sub = 1
    elif active_section == 2:
        try:
            active_sub = int(raw_sub) if raw_sub else 0
        except (ValueError, TypeError):
            active_sub = 0
        if active_sub < 0 or active_sub > 4:
            active_sub = 0
    else:
        active_sub = 1

    # 1. القسم الرئيسي الأول: «الجلسات» (دعوات الجلسات | الجلسات التي بدأت | قرارات الجلسات)
    my_attendances = CouncilMeetingAttendance.objects.filter(
        member=user
    ).select_related('meeting').prefetch_related(
        'meeting__docketed_dossiers__application__institution',
        'meeting__agenda_items__evaluation_dossier__application',
        'meeting__agenda_items__panel_proposal__application',
        'meeting__agenda_items__complaint',
        'meeting__agenda_items__registry_grievance',
        'meeting__agenda_items__policy',
        'meeting__agenda_items__standard_version',
        'meeting__agenda_items__improvement_plan',
        'meeting__ballots',
    ).order_by('-meeting__created_at')

    from .session_pipeline_service import SCOPE_META
    bm_invited_sessions = []     # الفرعي 1: دعوات الجلسات (القادمة / بانتظار القبول والنصاب)
    bm_active_sessions = []      # الفرعي 2: الجلسات التي بدأت (منعقدة حالياً قيد التصويت)
    bm_concluded_sessions = []   # الفرعي 3: قرارات وتقارير الجلسات المنتهية والملغاة

    pending_invitations_count = 0
    for att in my_attendances:
        m = att.meeting
        entry = {
            'att': att,
            'meeting': m,
            'scope_meta': SCOPE_META.get(m.session_scope, SCOPE_META[CouncilMeeting.SessionScope.MIXED]),
            'confirmed_count': m.confirmed_attendance_count(),
            'quorum_required': m.effective_quorum_required(),
            'quorum_met': m.is_quorum_met(),
            'agenda_items': list(m.agenda_items.all()),
        }
        if m.status in [
            CouncilMeeting.MeetingStatus.DRAFT,
            CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
            CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
        ]:
            if att.status == CouncilMeetingAttendance.RSVPStatus.INVITED and m.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT:
                pending_invitations_count += 1
            bm_invited_sessions.append(entry)
        elif m.status == CouncilMeeting.MeetingStatus.IN_SESSION:
            bm_active_sessions.append(entry)
        else:
            bm_concluded_sessions.append(entry)

    invited_meeting_ids = [att.meeting_id for att in my_attendances]

    # 2. القسم الثاني: قاعة التصويت السري المشفر (الجلسات المنعقدة حالياً فقط!)
    open_ballots_qs = CouncilBallot.objects.filter(
        meeting_id__in=invited_meeting_ids,
        meeting__status=CouncilMeeting.MeetingStatus.IN_SESSION,
        status=CouncilBallot.BallotStatus.OPEN,
    ).select_related('meeting', 'agenda_item', 'application__institution', 'application__program')

    my_ballots = []
    unvoted_count = 0
    for b in open_ballots_qs:
        att = my_attendances.filter(meeting=b.meeting).first()
        eligible = bool(att and att.is_eligible_voter())
        conflicted = b.is_member_conflicted(user)
        has_voted = CouncilBallotVoterRecord.objects.filter(ballot=b, voter=user).exists()
        if eligible and not conflicted and not has_voted:
            unvoted_count += 1
        my_ballots.append({
            'ballot': b,
            'eligible': eligible,
            'conflicted': conflicted,
            'has_voted': has_voted,
        })

    # 3. القسم الثالث: مكتبة دراسة ملفات التقييم الجامعة وطلبات الافتتاح وخطط التحسين وتقارير المتابعة واللوائح
    from apps.institutions.models import OpeningRequest
    study_dossiers = CouncilEvaluationDossier.objects.filter(
        docketed_meeting_id__in=invited_meeting_ids
    ).select_related('application__institution', 'application__program', 'docketed_meeting').order_by('-updated_at')
    study_openings = OpeningRequest.objects.filter(
        docketed_meeting_id__in=invited_meeting_ids
    ).select_related('institution', 'target_college', 'docketed_meeting').order_by('-updated_at')
    study_grievances = RegistryGrievanceAppeal.objects.filter(
        docketed_meeting_id__in=invited_meeting_ids
    ).select_related('institution', 'docketed_meeting', 'committee').order_by('-updated_at')
    study_complaints = InstitutionComplaint.objects.filter(
        docketed_meeting_id__in=invited_meeting_ids
    ).select_related('institution', 'program', 'docketed_meeting').order_by('-submitted_at')
    study_surveillance_cycles = ImprovementSurveillanceCycle.objects.filter(
        docketed_meeting_id__in=invited_meeting_ids
    ).select_related(
        'decision__application__institution', 'decision__application__program', 'docketed_meeting'
    ).order_by('-updated_at')
    study_improvement_plans = ContinuousImprovementPlan.objects.filter(
        status__in=[
            ContinuousImprovementPlan.PlanStatus.REFERRED_TO_COUNCIL,
            ContinuousImprovementPlan.PlanStatus.TECHNICALLY_REVIEWED,
            ContinuousImprovementPlan.PlanStatus.APPROVED_BY_COUNCIL,
            ContinuousImprovementPlan.PlanStatus.FOLLOWUP_REQUIRED,
        ]
    ).select_related('decision__application__institution').order_by('-submission_date')[:20]
    study_annual_reports = AnnualMonitoringReport.objects.filter(
        review_status__in=[
            AnnualMonitoringReport.ReviewStatus.REFERRED_TO_COUNCIL,
            AnnualMonitoringReport.ReviewStatus.TECHNICALLY_ACCEPTED,
            AnnualMonitoringReport.ReviewStatus.SATISFACTORY,
            AnnualMonitoringReport.ReviewStatus.TRIGGER_SITE_AUDIT,
        ]
    ).select_related('decision__application__institution').order_by('-submission_date')[:20]
    study_policies = CouncilPolicy.objects.order_by('-updated_at')[:15]

    # تكليفات عضو المجلس في لجان التظلم (المرحلة الثالثة)
    my_grievance_committees = GrievanceCommitteeMember.objects.filter(
        user=user
    ).select_related(
        'committee__grievance__institution',
        'committee__chairperson',
    ).order_by('-committee__formed_at')
    pending_coi_count = my_grievance_committees.filter(coi_signed=False).count()

    # 4. القسم الرابع: سجل حضوري ومشاركاتي والقرارات الصادرة
    from apps.accreditation.models import (
        ApplicationStatus,
        ExternalPanelProposal,
        ExternalPanelProposalMember,
        PanelMemberBoardVote,
        PreliminaryDeskReviewTeam,
        ReadinessVerificationCommittee,
        ReviewerClarificationRequest,
        TechnicalReportReviewCommittee,
        TechnicalSupportEngagement,
    )
    # مقترحات فرق التقييم الخارجي المفتوحة للتصويت الفردي (المرحلة 3: جلسة أو تمرير)
    bm_panel_proposals_raw = list(
        ExternalPanelProposal.objects.filter(
            status=ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
        ).select_related('application__institution', 'council_meeting').prefetch_related('proposed_members').order_by('-proposed_at')
    )
    bm_panel_proposals = []
    bm_panel_unvoted_count = 0
    for prop in bm_panel_proposals_raw:
        proposed_ids = list(
            prop.proposed_members.filter(status=ExternalPanelProposalMember.MemberStatus.PROPOSED).values_list('id', flat=True)
        )
        voted_ids = set(
            PanelMemberBoardVote.objects.filter(proposal_member_id__in=proposed_ids, voter=user).values_list('proposal_member_id', flat=True)
        )
        pending_for_me = max(0, len(proposed_ids) - len(voted_ids))
        if pending_for_me > 0:
            bm_panel_unvoted_count += 1
        bm_panel_proposals.append({
            'proposal': prop,
            'proposed_count': len(proposed_ids),
            'voted_count': len(voted_ids),
            'pending_for_me': pending_for_me,
        })

    # تكليفات عضو المجلس في فرق الدعم الفني الاختياري (المرحلة 2 — مع حظر COI على التقييم الخارجي)
    my_tech_support_engagements = list(
        TechnicalSupportEngagement.objects.filter(
            Q(team_chair=user) | Q(members__user=user)
        ).select_related('application__institution', 'team_chair').distinct().order_by('-requested_at')[:20]
    )

    # تكليفات عضو المجلس في لجان التحقق من الجاهزية (المرحلة ب — ≤ 30 يوماً — دليل 2022م ص58)
    my_readiness_committees = list(
        ReadinessVerificationCommittee.objects.filter(
            Q(chair_user=user) | Q(members=user)
        ).select_related(
            'application__institution', 'application__program', 'chair_user'
        ).distinct().order_by('-formed_at')[:20]
    )
    pending_readiness_committees_count = sum(
        1 for rc in my_readiness_committees
        if rc.application.status == ApplicationStatus.INITIAL_READINESS_CHECK
    )

    # تكليفات عضو المجلس في فرق المراجعة المكتبية الأولية (المرحلة ت — ≤ 30 يوماً — دليل 2022م ص58)
    my_prelim_desk_teams = list(
        PreliminaryDeskReviewTeam.objects.filter(
            Q(chair_user=user) | Q(members=user)
        ).select_related(
            'application__institution', 'application__program', 'chair_user', 'council_coordinator'
        ).distinct().order_by('-formed_at')[:20]
    )
    pending_prelim_desk_count = sum(
        1 for pt in my_prelim_desk_teams
        if pt.application.status == ApplicationStatus.TECHNICAL_DESK_REVIEW
    )

    # مهام عضو المجلس كـ«منسّق المجلس مع المؤسسة» في المرحلة (ت — دليل 2022م ص58)
    my_coordinator_teams_raw = list(
        PreliminaryDeskReviewTeam.objects.filter(
            Q(council_coordinator=user) | Q(application__council_coordinator=user)
        ).select_related(
            'application__institution', 'application__program', 'chair_user'
        ).distinct().order_by('-formed_at')[:20]
    )
    my_coordinator_teams = []
    pending_coordinator_count = 0
    for pt in my_coordinator_teams_raw:
        to_fwd = ReviewerClarificationRequest.objects.filter(
            application=pt.application,
            status=ReviewerClarificationRequest.RequestStatus.SUBMITTED_TO_COUNCIL,
        ).count()
        uni_rep = ReviewerClarificationRequest.objects.filter(
            application=pt.application,
            status=ReviewerClarificationRequest.RequestStatus.REPLIED,
        ).count()
        if pt.application.status == ApplicationStatus.TECHNICAL_DESK_REVIEW:
            pending_coordinator_count += (to_fwd + uni_rep)
        my_coordinator_teams.append({
            'team': pt,
            'to_forward': to_fwd,
            'uni_replied': uni_rep,
        })

    # تكليفات عضو المجلس في لجان المراجعة الفنية للتقارير النهائية والمحضر المشترك (دليل أبريل 2022 ص61–62)
    my_tech_review_committees = list(
        TechnicalReportReviewCommittee.objects.filter(
            Q(chair_member=user) | Q(committee_members=user)
        ).select_related(
            'application__institution', 'application__program', 'chair_member'
        ).distinct().order_by('-formed_at')[:20]
    )
    pending_tech_review_count = sum(
        1 for tc in my_tech_review_committees
        if tc.status != TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
    )

    my_votes_count = CouncilBallotVoterRecord.objects.filter(voter=user).count()
    my_panel_votes_count = PanelMemberBoardVote.objects.filter(voter=user).count()
    my_meetings_decisions = AccreditationDecision.objects.filter(
        meeting_id__in=invited_meeting_ids
    ).select_related('application__institution', 'meeting', 'certificate').order_by('-decision_date')[:30]

    bm_session_sub_tabs = [
        {
            'num': 1,
            'title': '1. دعوات الجلسات وتأكيد الحضور',
            'icon': 'fa-envelope-open-text',
            'badge': pending_invitations_count,
            'total': len(bm_invited_sessions),
            'badge_cls': 'bg-warning text-dark' if pending_invitations_count > 0 else 'bg-secondary',
        },
        {
            'num': 2,
            'title': '2. الجلسات التي بدأت (قيد التصويت السري)',
            'icon': 'fa-check-to-slot',
            'badge': unvoted_count + bm_panel_unvoted_count,
            'total': len(bm_active_sessions) + len(bm_panel_proposals),
            'badge_cls': 'bg-danger' if (unvoted_count + bm_panel_unvoted_count) > 0 else 'bg-success',
        },
        {
            'num': 3,
            'title': '3. قرارات وتقارير الجلسات',
            'icon': 'fa-gavel',
            'badge': 0,
            'total': len(bm_concluded_sessions),
            'badge_cls': 'bg-dark',
        },
    ]

    active_tech_support_count = sum(
        1 for ts in my_tech_support_engagements
        if ts.status == TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS
    )
    study_library_total = (
        study_dossiers.count() + study_openings.count() + study_grievances.count()
        + study_complaints.count() + study_surveillance_cycles.count()
        + study_improvement_plans.count()
    )

    bm_committee_sub_tabs = [
        {'num': 0, 'title': 'الكل', 'icon': 'fa-layer-group', 'badge': pending_readiness_committees_count + pending_prelim_desk_count + pending_coordinator_count + pending_tech_review_count, 'total': len(my_readiness_committees) + len(my_prelim_desk_teams) + len(my_coordinator_teams) + len(my_tech_review_committees)},
        {'num': 1, 'title': '1. لجان الجاهزية (ب)', 'icon': 'fa-clipboard-check', 'badge': pending_readiness_committees_count, 'total': len(my_readiness_committees)},
        {'num': 2, 'title': '2. المراجعة الأولية (ت)', 'icon': 'fa-magnifying-glass-chart', 'badge': pending_prelim_desk_count, 'total': len(my_prelim_desk_teams)},
        {'num': 3, 'title': '3. منسّق المجلس (ت)', 'icon': 'fa-handshake', 'badge': pending_coordinator_count, 'total': len(my_coordinator_teams)},
        {'num': 4, 'title': '4. المراجعة الفنية (ح ص61)', 'icon': 'fa-file-shield', 'badge': pending_tech_review_count, 'total': len(my_tech_review_committees)},
    ]

    sections_meta = [
        {
            'num': 1,
            'title': '1. الجلسات (الدعوات، التصويت، والقرارات)',
            'icon': 'fa-people-roof',
            'badge': pending_invitations_count + unvoted_count + bm_panel_unvoted_count,
            'total': len(bm_invited_sessions) + len(bm_active_sessions) + len(bm_concluded_sessions),
        },
        {
            'num': 2,
            'title': '2. لجان التقييم والتحقق ومنسّق المجلس (ب، ت، ح)',
            'icon': 'fa-clipboard-check',
            'badge': pending_readiness_committees_count + pending_prelim_desk_count + pending_coordinator_count + pending_tech_review_count,
            'total': len(my_readiness_committees) + len(my_prelim_desk_teams) + len(my_coordinator_teams) + len(my_tech_review_committees),
        },
        {
            'num': 3,
            'title': '3. مكتبة دراسة ملفات الجلسات',
            'icon': 'fa-book-open',
            'badge': 0,
            'total': study_library_total,
        },
        {
            'num': 4,
            'title': '4. فرق الدعم الفني الاختياري (مع COI)',
            'icon': 'fa-hands-helping',
            'badge': active_tech_support_count,
            'total': len(my_tech_support_engagements),
        },
        {
            'num': 5,
            'title': '5. لجان التظلم المستقلة (COI)',
            'icon': 'fa-scale-balanced',
            'badge': pending_coi_count,
            'total': my_grievance_committees.count(),
        },
    ]

    tiered_vote_choices = [
        ('DIAMOND', 'تصويت ماسي (الدرجة الماسية ≥85% — 7 سنوات)'),
        ('GOLD', 'تصويت ذهبي (الدرجة الذهبية 70–84% — 7 سنوات)'),
        ('SILVER', 'تصويت فضي (الدرجة الفضية 55–69% — 4 سنوات)'),
        ('BRONZE', 'تصويت برونزي (الدرجة البرونزية 40–54% — سنتان)'),
        ('DENIED', 'لا يوافق / رفض منح الاعتماد (<40% — حظر سنة)'),
    ]

    from apps.accreditation.hub_queues import get_caqa_6phase_queues_for_user
    caqa_6phase = get_caqa_6phase_queues_for_user(request.user)

    context = {
        'active_section': active_section,
        'active_sub': active_sub,
        'bm_session_sub_tabs': bm_session_sub_tabs,
        'bm_committee_sub_tabs': bm_committee_sub_tabs,
        'bm_invited_sessions': bm_invited_sessions,
        'bm_active_sessions': bm_active_sessions,
        'bm_concluded_sessions': bm_concluded_sessions,
        'sections_meta': sections_meta,
        'caqa_6phase': caqa_6phase,
        'total_pending_all': pending_invitations_count + unvoted_count + bm_panel_unvoted_count + pending_readiness_committees_count + pending_prelim_desk_count + pending_coordinator_count + pending_coi_count + pending_tech_review_count,
        'my_attendances': my_attendances,
        'my_ballots': my_ballots,
        'bm_panel_proposals': bm_panel_proposals,
        'my_readiness_committees': my_readiness_committees,
        'pending_readiness_committees_count': pending_readiness_committees_count,
        'my_prelim_desk_teams': my_prelim_desk_teams,
        'pending_prelim_desk_count': pending_prelim_desk_count,
        'my_coordinator_teams': my_coordinator_teams,
        'pending_coordinator_count': pending_coordinator_count,
        'my_tech_support_engagements': my_tech_support_engagements,
        'my_tech_review_committees': my_tech_review_committees,
        'pending_tech_review_count': pending_tech_review_count,
        'vote_choices': CouncilSecretVote.VoteChoice.choices,
        'tiered_vote_choices': tiered_vote_choices,
        'study_dossiers': study_dossiers,
        'study_openings': study_openings,
        'study_grievances': study_grievances,
        'study_complaints': study_complaints,
        'study_surveillance_cycles': study_surveillance_cycles,
        'my_grievance_committees': my_grievance_committees,
        'study_improvement_plans': study_improvement_plans,
        'study_annual_reports': study_annual_reports,
        'study_policies': study_policies,
        'my_votes_count': my_votes_count,
        'my_panel_votes_count': my_panel_votes_count,
        'my_meetings_decisions': my_meetings_decisions,
    }
    return render(request, 'dashboard/roles/board_member_hub.html', context)
