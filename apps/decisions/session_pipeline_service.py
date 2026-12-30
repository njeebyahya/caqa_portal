"""
Unified Council Sessions, Voting & Decisions Pipeline Service Layer
===================================================================
طبقة الخدمات الموحّدة لمنظومة «إدارة الجلسات والتصويت والقرارات» (6 أقسام فرعية):
  1. الملفات الواصلة المحتاجة لجلسة تصويت (مصنّفة حسب النوع: اعتماد، استحداث 2023م، فرق تقييم م3،
     تظلمات، شكاوى ص64–65، دورات وخطط التحسين، لوائح وأدلة معايير) + إرجاع للمرسل + إدراج بجلسة محفوظة.
  2. الجلسات المُنشأة والمحفوظة (مسودات فارغة حسب النوع) + إضافة ملف + تعديل + حذف آمن.
  3. الجلسات الجاهزة (بها ملفات مدرجة وبانتظار الدعوة / اكتمال النصاب) + دعوة أعضاء مع كاشف COI + سحب ملف/إلغاء.
  4. الجلسات مكتملة النصاب (جاهزة للبدء) والمنعقدة حالياً (قيد التصويت السري مع عداد حي).
  5. ملفات وتقارير نتائج الجلسات واتخاذ القرار النهائي حسب النوع (بما فيها تغيير درجة/تعليق/سحب الشهادة).
  6. أرشيف الجلسات المختتمة والملغاة ومحاضرها الرسمية.
"""
import uuid
from datetime import timedelta

from django.core.exceptions import ValidationError
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, record_audit_log, send_notification
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    PanelMemberBoardVote,
)
from apps.grievances.models import (
    GrievanceAppeal as RegistryGrievanceAppeal,
    InstitutionComplaint,
)
from apps.grievances.services import transition_grievance_status
from apps.institutions.establishment_2023_engine import (
    compute_program_establishment_2023_summary,
)
from apps.institutions.models import OpeningRequest
from apps.standards.models import StandardVersion
from apps.surveillance.models import (
    ContinuousImprovementPlan,
    ImprovementSurveillanceCycle,
)
from .models import (
    AccreditationCertificate,
    AccreditationDecision,
    AccreditationTier,
    CouncilAgendaItem,
    CouncilBallot,
    CouncilBallotVoterRecord,
    CouncilEvaluationDossier,
    CouncilMeeting,
    CouncilMeetingAttachment,
    CouncilMeetingAttendance,
    CouncilPolicy,
)


ACTIVE_MEETING_STATUSES = [
    CouncilMeeting.MeetingStatus.DRAFT,
    CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
    CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
    CouncilMeeting.MeetingStatus.IN_SESSION,
]

CONCLUDED_MEETING_STATUSES = [
    CouncilMeeting.MeetingStatus.COMPLETED,
    CouncilMeeting.MeetingStatus.ADJOURNED,
    CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
]

EDITABLE_PRE_SESSION_STATUSES = [
    CouncilMeeting.MeetingStatus.DRAFT,
    CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
    CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
]

FILE_TYPE_TO_SCOPE = {
    'dossier': CouncilMeeting.SessionScope.ACCREDITATION,
    'opening': CouncilMeeting.SessionScope.ESTABLISHMENT,
    'panel_proposal': CouncilMeeting.SessionScope.EXTERNAL_PANEL,
    'grievance': CouncilMeeting.SessionScope.GRIEVANCE,
    'complaint': CouncilMeeting.SessionScope.COMPLAINT,
    'surveillance_cycle': CouncilMeeting.SessionScope.IMPROVEMENT,
    'improvement_plan': CouncilMeeting.SessionScope.IMPROVEMENT,
    'policy': CouncilMeeting.SessionScope.POLICIES_STANDARDS,
    'standard_version': CouncilMeeting.SessionScope.POLICIES_STANDARDS,
}

SCOPE_META = {
    CouncilMeeting.SessionScope.ACCREDITATION: {
        'label': 'الاعتماد المؤسسي والبرامجي',
        'short': 'اعتماد',
        'icon': 'fa-award',
        'badge_cls': 'bg-primary',
    },
    CouncilMeeting.SessionScope.ESTABLISHMENT: {
        'label': 'استحداث وافتتاح البرامج (2023م)',
        'short': 'استحداث/افتتاح',
        'icon': 'fa-door-open',
        'badge_cls': 'bg-success',
    },
    CouncilMeeting.SessionScope.EXTERNAL_PANEL: {
        'label': 'اعتماد فرق التقييم الخارجي (م3)',
        'short': 'فرق تقييم م3',
        'icon': 'fa-users-gear',
        'badge_cls': 'bg-info text-dark',
    },
    CouncilMeeting.SessionScope.GRIEVANCE: {
        'label': 'التظلمات والطعون الرسمية',
        'short': 'تظلمات',
        'icon': 'fa-scale-balanced',
        'badge_cls': 'bg-danger',
    },
    CouncilMeeting.SessionScope.COMPLAINT: {
        'label': 'الشكاوى الرسمية (ص64–65)',
        'short': 'شكاوى ص65',
        'icon': 'fa-envelope-open-text',
        'badge_cls': 'bg-dark',
    },
    CouncilMeeting.SessionScope.IMPROVEMENT: {
        'label': 'التحسين والمتابعة وتعديل الشهادات',
        'short': 'تحسين ومتابعة',
        'icon': 'fa-arrows-spin',
        'badge_cls': 'bg-warning text-dark',
    },
    CouncilMeeting.SessionScope.POLICIES_STANDARDS: {
        'label': 'اللوائح والسياسات وأدلة المعايير',
        'short': 'لوائح ومعايير',
        'icon': 'fa-book-bookmark',
        'badge_cls': 'bg-secondary',
    },
    CouncilMeeting.SessionScope.MIXED: {
        'label': 'جلسة عامة / متعددة البنود',
        'short': 'متعددة البنود',
        'icon': 'fa-layer-group',
        'badge_cls': 'bg-indigo text-white',
    },
}


def _notify_roles(roles, title, message, url, extra_users=None):
    users = list(
        User.objects.filter(
            role__in=roles,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )
    if extra_users:
        for u in extra_users:
            if u and u.is_active:
                users.append(u)
    seen = set()
    for u in users:
        if u.pk in seen:
            continue
        seen.add(u.pk)
        send_notification(user=u, title=title, message=message, url=url)


def _suggest_meeting_number():
    today = timezone.localdate()
    base = f"جلسة-{today.year}-{CouncilMeeting.objects.count() + 1:02d}"
    num = base
    while CouncilMeeting.objects.filter(meeting_number=num).exists():
        num = f"{base}-{uuid.uuid4().hex[:3].upper()}"
    return num


def _infer_agenda_item_file_type_and_scope(item):
    """Determines the normalized (file_type, scope) of an existing CouncilAgendaItem."""
    if item.evaluation_dossier_id:
        return 'dossier', CouncilMeeting.SessionScope.ACCREDITATION
    if item.panel_proposal_id:
        return 'panel_proposal', CouncilMeeting.SessionScope.EXTERNAL_PANEL
    if item.registry_grievance_id:
        return 'grievance', CouncilMeeting.SessionScope.GRIEVANCE
    if item.complaint_id:
        return 'complaint', CouncilMeeting.SessionScope.COMPLAINT
    if item.opening_requests.exists():
        return 'opening', CouncilMeeting.SessionScope.ESTABLISHMENT
    if hasattr(item, 'surveillance_cycles') and item.surveillance_cycles.exists():
        return 'surveillance_cycle', CouncilMeeting.SessionScope.IMPROVEMENT
    if item.improvement_plan_id:
        return 'improvement_plan', CouncilMeeting.SessionScope.IMPROVEMENT
    if item.policy_id:
        return 'policy', CouncilMeeting.SessionScope.POLICIES_STANDARDS
    if item.standard_version_id:
        return 'standard_version', CouncilMeeting.SessionScope.POLICIES_STANDARDS
    if item.application_id and item.item_category in [
        CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION,
        CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION,
        CouncilAgendaItem.ItemCategory.EXTERNAL_EVALUATION_REPORT,
    ]:
        return 'dossier', CouncilMeeting.SessionScope.ACCREDITATION
    return 'other', CouncilMeeting.SessionScope.MIXED


# ==============================================================================
# 1. SUBSECTION 1: INCOMING FILES NEEDING A BOARD VOTING SESSION
# ==============================================================================

def collect_incoming_files(scope_filter=None):
    """
    Collects ALL un-docketed files waiting for a Board voting session across every domain cycle.
    Returns dict with normalized `items`, `counts_by_scope`, and `total`.
    """
    items = []
    counts = {k: 0 for k in SCOPE_META if k != CouncilMeeting.SessionScope.MIXED}

    # 1. Comprehensive Evaluation Dossiers (Accreditation)
    dossiers = CouncilEvaluationDossier.objects.filter(
        status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
        docketed_meeting__isnull=True,
    ).select_related(
        'application__institution',
        'application__program',
        'application__technical_report_review',
        'compiled_by',
    ).order_by('-sent_to_chairman_at', '-updated_at')
    for d in dossiers:
        tr = getattr(d.application, 'technical_report_review', None)
        meta_badges = [d.application.get_track_display()]
        if d.application.is_renewal:
            meta_badges.append('تجديد اعتماد')
        if tr:
            meta_badges.append(f"لجنة فنية: {tr.get_status_display()}")
        items.append({
            'file_type': 'dossier',
            'file_id': d.pk,
            'scope': CouncilMeeting.SessionScope.ACCREDITATION,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.ACCREDITATION]['label'],
            'type_label': 'ملف تقييم جامع (دورة الاعتماد)',
            'badge_cls': 'bg-primary',
            'code': d.dossier_number,
            'title': f"{d.application.institution.name}" + (f" — {d.application.program.name}" if d.application.program else " (اعتماد مؤسسي)"),
            'institution_name': d.application.institution.name,
            'institution_id': d.application.institution_id,
            'sender_name': d.compiled_by.get_full_name() if d.compiled_by else 'الأمانة العامة / مدير عام الاعتماد',
            'summary': (d.secgen_executive_memo or d.title or '')[:220],
            'view_url': reverse('decisions:phase3_dossier_detail', args=[d.application.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': d.sent_to_chairman_at or d.updated_at,
            'meta_badges': meta_badges,
        })
        counts[CouncilMeeting.SessionScope.ACCREDITATION] += 1

    # 2. Program Establishment / Opening Requests (2023 Guide)
    openings = OpeningRequest.objects.filter(
        stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
        docketed_meeting__isnull=True,
    ).select_related('institution', 'target_college', 'dg_technical_reviewed_by').order_by('-dg_technical_reviewed_at', '-updated_at')
    for op in openings:
        ev23 = compute_program_establishment_2023_summary(op, persist=False)
        meta_badges = [
            f"نتيجة 2023م: {ev23['weighted_total_score']}%",
            f"السعة: {op.field_recommended_capacity or op.proposed_capacity} مقعداً",
        ]
        if ev23['critical_faculty_veto_triggered']:
            meta_badges.append('فيتو الكادر التدريسي (م4)')
        items.append({
            'file_type': 'opening',
            'file_id': op.pk,
            'scope': CouncilMeeting.SessionScope.ESTABLISHMENT,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.ESTABLISHMENT]['label'],
            'type_label': 'طلب استحداث برنامج (دليل 2023م)',
            'badge_cls': 'bg-success',
            'code': op.request_number,
            'title': f"{op.proposed_name} — {op.institution.name}",
            'institution_name': op.institution.name,
            'institution_id': op.institution_id,
            'sender_name': op.dg_technical_reviewed_by.get_full_name() if op.dg_technical_reviewed_by else 'مدير عام الاعتماد والترخيص',
            'summary': (op.dg_technical_review_notes or op.field_readiness_report or '')[:220],
            'view_url': reverse('institutions:opening_detail', args=[op.pk]),
            'extra_report_url': reverse('institutions:opening_report_2023', args=[op.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': op.dg_technical_reviewed_at or op.updated_at,
            'meta_badges': meta_badges,
        })
        counts[CouncilMeeting.SessionScope.ESTABLISHMENT] += 1

    # 3. External Panel Proposals (Phase 3)
    proposals = ExternalPanelProposal.objects.filter(
        status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
        council_meeting__isnull=True,
    ).select_related('application__institution', 'application__program', 'proposed_by').prefetch_related('proposed_members').order_by('-proposed_at')
    for prop in proposals:
        items.append({
            'file_type': 'panel_proposal',
            'file_id': prop.pk,
            'scope': CouncilMeeting.SessionScope.EXTERNAL_PANEL,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.EXTERNAL_PANEL]['label'],
            'type_label': 'مقترح فريق تقييم خارجي (المرحلة 3)',
            'badge_cls': 'bg-info text-dark',
            'code': prop.proposal_number,
            'title': f"فريق تقييم: {prop.application.institution.name}" + (f" — {prop.application.program.name}" if prop.application.program else ""),
            'institution_name': prop.application.institution.name,
            'institution_id': prop.application.institution_id,
            'sender_name': prop.proposed_by.get_full_name() if prop.proposed_by else 'مدير عام الاعتماد والترخيص',
            'summary': (prop.proposal_rationale or f"عدد المرشحين المقترحين: {prop.proposed_members.count()}")[:220],
            'view_url': reverse('accreditation:caqa_phase3_console', args=[prop.application.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': prop.proposed_at,
            'meta_badges': [f"{prop.proposed_members.count()} مرشحين", prop.application.application_number],
        })
        counts[CouncilMeeting.SessionScope.EXTERNAL_PANEL] += 1

    # 4. Official Registry Grievances (5 Files + Hard Finance Clearance Gate)
    grievances = RegistryGrievanceAppeal.objects.filter(
        status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
        docketed_meeting__isnull=True,
    ).select_related('institution', 'committee__chairperson', 'finance_cleared_by').order_by('-updated_at')
    for grv in grievances:
        cleared = grv.finance_clearance_status == RegistryGrievanceAppeal.FinanceClearanceStatus.CLEARED
        committee = getattr(grv, 'committee', None)
        meta_badges = [grv.get_ground_category_display()]
        if committee and committee.committee_recommendation:
            meta_badges.append(f"توصية اللجنة: {committee.get_committee_recommendation_display()}")
        if cleared:
            meta_badges.append(f"إخلاء مالي ✓ ({grv.finance_clearance_number or 'معتمد'})")
        else:
            meta_badges.append('بانتظار الإخلاء المالي ✗')
        items.append({
            'file_type': 'grievance',
            'file_id': grv.pk,
            'scope': CouncilMeeting.SessionScope.GRIEVANCE,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.GRIEVANCE]['label'],
            'type_label': 'تظلم رسمي (5 ملفات + إخلاء مالي)',
            'badge_cls': 'bg-danger',
            'code': grv.grievance_number,
            'title': f"تظلم: {grv.institution.name}",
            'institution_name': grv.institution.name,
            'institution_id': grv.institution_id,
            'sender_name': committee.chairperson.get_full_name() if (committee and committee.chairperson_id) else 'لجنة التظلمات والشؤون القانونية',
            'summary': (grv.petition_summary or '')[:220],
            'view_url': reverse('grievances:detail', args=[grv.pk]),
            'can_docket': cleared,
            'block_reason': '' if cleared else 'محجوب حتى إصدار سند الإخلاء المالي لرسوم التظلم.',
            'created_at': grv.updated_at,
            'meta_badges': meta_badges,
        })
        counts[CouncilMeeting.SessionScope.GRIEVANCE] += 1

    # 5. Official Complaints Against Accredited Institutions (p. 64–65)
    complaints = InstitutionComplaint.objects.filter(
        status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
        docketed_meeting__isnull=True,
    ).select_related('institution', 'program', 'investigation_chair').order_by('council_decision_deadline', '-submitted_at')
    for comp in complaints:
        meta_badges = []
        if comp.committee_recommendation:
            meta_badges.append(f"توصية التحقيق: {comp.get_committee_recommendation_display()}")
        if comp.council_decision_deadline:
            meta_badges.append(f"مهلة 60 يوماً: {comp.council_decision_deadline}")
        items.append({
            'file_type': 'complaint',
            'file_id': comp.pk,
            'scope': CouncilMeeting.SessionScope.COMPLAINT,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.COMPLAINT]['label'],
            'type_label': 'شكوى رسمية ضد مؤسسة معتمدة (ص65)',
            'badge_cls': 'bg-dark',
            'code': comp.complaint_number,
            'title': f"{comp.subject} — {comp.institution.name}",
            'institution_name': comp.institution.name,
            'institution_id': comp.institution_id,
            'sender_name': comp.investigation_chair.get_full_name() if comp.investigation_chair else 'لجنة التحقيق في الشكاوى',
            'summary': (comp.committee_findings_report or comp.description or '')[:220],
            'view_url': reverse('grievances:complaint_detail', args=[comp.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': comp.committee_reported_at or comp.submitted_at,
            'meta_badges': meta_badges,
        })
        counts[CouncilMeeting.SessionScope.COMPLAINT] += 1

    # 6a. 6-Stage Improvement & Surveillance Cycles (Stage 6 Board Voting)
    cycles = ImprovementSurveillanceCycle.objects.filter(
        current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING,
        docketed_meeting__isnull=True,
    ).select_related('decision__application__institution', 'decision__application__program').order_by('-updated_at')
    for cyc in cycles:
        app = cyc.decision.application
        items.append({
            'file_type': 'surveillance_cycle',
            'file_id': cyc.pk,
            'scope': CouncilMeeting.SessionScope.IMPROVEMENT,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.IMPROVEMENT]['label'],
            'type_label': 'دورة تحسين ومتابعة سداسية',
            'badge_cls': 'bg-warning text-dark',
            'code': cyc.cycle_number,
            'title': f"دورة تحسين: {app.institution.name}" + (f" — {app.program.name}" if app.program else ""),
            'institution_name': app.institution.name,
            'institution_id': app.institution_id,
            'sender_name': 'الإدارة العامة لضمان الجودة والمتابعة',
            'summary': (cyc.closure_summary or f"نسبة إغلاق الفجوات: {cyc.completion_percentage}%")[:220],
            'view_url': reverse('surveillance:cycle_detail', args=[cyc.decision.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': cyc.updated_at,
            'meta_badges': [f"نسبة الإغلاق: {cyc.completion_percentage}%", f"القرار: {cyc.decision.decree_number or '—'}"],
        })
        counts[CouncilMeeting.SessionScope.IMPROVEMENT] += 1

    # 6b. Continuous Improvement Plans referred to Council
    plans = ContinuousImprovementPlan.objects.filter(
        status__in=[
            ContinuousImprovementPlan.PlanStatus.REFERRED_TO_COUNCIL,
            ContinuousImprovementPlan.PlanStatus.TECHNICALLY_REVIEWED,
        ]
    ).exclude(
        meeting_agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
    ).select_related('decision__application__institution', 'reviewed_by').distinct().order_by('-reviewed_at', '-submission_date')
    for pl in plans:
        app = pl.decision.application
        items.append({
            'file_type': 'improvement_plan',
            'file_id': pl.pk,
            'scope': CouncilMeeting.SessionScope.IMPROVEMENT,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.IMPROVEMENT]['label'],
            'type_label': 'خطة تحسين مستمر (للاعتماد)',
            'badge_cls': 'bg-warning text-dark',
            'code': f"PLAN-{pl.pk}",
            'title': f"{pl.plan_title} — {app.institution.name}",
            'institution_name': app.institution.name,
            'institution_id': app.institution_id,
            'sender_name': pl.reviewed_by.get_full_name() if pl.reviewed_by else 'إدارة المتابعة وضمان الجودة',
            'summary': (pl.secretariat_review_notes or pl.corrective_actions_matrix or '')[:220],
            'view_url': reverse('surveillance:manage', args=[pl.decision.pk]),
            'can_docket': True,
            'block_reason': '',
            'created_at': pl.reviewed_at or timezone.now(),
            'meta_badges': [pl.get_status_display(), pl.implementation_timeframe],
        })
        counts[CouncilMeeting.SessionScope.IMPROVEMENT] += 1

    # 7a. Council Policies & Regulations (block DRAFT & already-active)
    policies = CouncilPolicy.objects.filter(
        status__in=[
            CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
            CouncilPolicy.RatificationStatus.LEGAL_CLEARED,
        ]
    ).exclude(
        agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
    ).select_related('proposed_by').distinct().order_by('-updated_at')
    for pol in policies:
        items.append({
            'file_type': 'policy',
            'file_id': pol.pk,
            'scope': CouncilMeeting.SessionScope.POLICIES_STANDARDS,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.POLICIES_STANDARDS]['label'],
            'type_label': 'لائحة / سياسة تنظيمية',
            'badge_cls': 'bg-secondary',
            'code': f"POL-v{pol.version_number}",
            'title': pol.title,
            'institution_name': pol.proposing_department or 'الأمانة العامة للمجلس',
            'institution_id': None,
            'sender_name': pol.proposed_by.get_full_name() if pol.proposed_by else (pol.proposing_department or 'الأمانة العامة'),
            'summary': (pol.summary or pol.title)[:220],
            'view_url': reverse('decisions:policies_registry'),
            'can_docket': True,
            'block_reason': '',
            'created_at': pol.updated_at,
            'meta_badges': [f"الإصدار v{pol.version_number}", pol.get_status_display()],
        })
        counts[CouncilMeeting.SessionScope.POLICIES_STANDARDS] += 1

    # 7b. Standard Versions under review (أدلة المعايير الوطنية)
    std_versions = StandardVersion.objects.filter(
        status=StandardVersion.VersionStatus.UNDER_REVIEW
    ).exclude(
        agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
    ).distinct().order_by('-id')
    for sv in std_versions:
        items.append({
            'file_type': 'standard_version',
            'file_id': sv.pk,
            'scope': CouncilMeeting.SessionScope.POLICIES_STANDARDS,
            'scope_label': SCOPE_META[CouncilMeeting.SessionScope.POLICIES_STANDARDS]['label'],
            'type_label': 'دليل معايير وطنية للاعتماد',
            'badge_cls': 'bg-secondary',
            'code': f"STD-v{sv.version_number}",
            'title': f"{sv.title} ({sv.get_track_display()})",
            'institution_name': 'لجنة إعداد وتطوير المعايير',
            'institution_id': None,
            'sender_name': 'الإدارة العامة للمعايير وضمان الجودة',
            'summary': (sv.changelog or sv.governing_regulation_ref or sv.title)[:220],
            'view_url': reverse('standards:manage_dashboard'),
            'can_docket': True,
            'block_reason': '',
            'created_at': timezone.now(),
            'meta_badges': [sv.get_track_display(), f"الإصدار {sv.version_number}"],
        })
        counts[CouncilMeeting.SessionScope.POLICIES_STANDARDS] += 1

    total = len(items)
    if scope_filter and scope_filter != 'all':
        items = [it for it in items if it['scope'] == scope_filter]

    return {
        'items': items,
        'counts_by_scope': counts,
        'total': total,
    }


# ==============================================================================
# 2. RETURN INCOMING FILE TO SENDER (WITH MANDATORY REASON + NOTIFICATION)
# ==============================================================================

@transaction.atomic
def return_incoming_file_to_sender(file_type, file_id, reason, actor, request=None):
    """
    Returns an incoming Subsection 1 file to its sender with a recorded reason,
    domain status reversion, notification, and AuditLog entry.
    """
    reason = (reason or '').strip()
    if not reason:
        raise ValidationError("يجب كتابة سبب الإرجاع والملاحظات المطلوب استكمالها قبل إرجاع الملف.")
    if file_type not in FILE_TYPE_TO_SCOPE:
        raise ValidationError("نوع الملف غير معروف.")

    stamp = timezone.localtime().strftime('%Y-%m-%d %H:%M')
    note_line = f"\n[إرجاع من رئيس المجلس بتاريخ {stamp}]: {reason}"

    if file_type == 'dossier':
        obj = CouncilEvaluationDossier.objects.select_related('application__institution', 'compiled_by').filter(
            pk=file_id,
            status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
            docketed_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("ملف التقييم الجامع غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        obj.status = CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS
        obj.secgen_executive_memo = (obj.secgen_executive_memo or '') + note_line
        obj.save(update_fields=['status', 'secgen_executive_memo', 'updated_at'])
        _notify_roles(
            [User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY_GENERAL],
            title=f"إرجاع ملف التقييم الجامع ({obj.dossier_number}) من رئيس المجلس للاستكمال",
            message=f"أعاد رئيس المجلس ملف التقييم الجامع ({obj.dossier_number} — {obj.application.institution.name}) للاستكمال. السبب: {reason}",
            url=reverse('decisions:phase3_dossier_detail', args=[obj.application.pk]),
            extra_users=[obj.compiled_by],
        )
        label = f"ملف التقييم ({obj.dossier_number})"

    elif file_type == 'opening':
        obj = OpeningRequest.objects.select_related('institution', 'dg_technical_reviewed_by').filter(
            pk=file_id,
            stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
            docketed_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("طلب الاستحداث غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        obj.stage = OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW
        obj.dg_technical_review_notes = (obj.dg_technical_review_notes or '') + note_line
        obj.save(update_fields=['stage', 'dg_technical_review_notes', 'updated_at'])
        _notify_roles(
            [User.Roles.DG_ACCREDITATION],
            title=f"إرجاع طلب استحداث برنامج ({obj.request_number}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس طلب الاستحداث «{obj.proposed_name}» ({obj.institution.name}) للمراجعة الفنية. السبب: {reason}",
            url=reverse('institutions:opening_detail', args=[obj.pk]),
            extra_users=[obj.dg_technical_reviewed_by],
        )
        label = f"طلب الاستحداث ({obj.request_number})"

    elif file_type == 'panel_proposal':
        obj = ExternalPanelProposal.objects.select_related('application__institution', 'proposed_by').filter(
            pk=file_id,
            status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
            council_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("مقترح فريق التقييم غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        obj.status = ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT
        obj.proposal_rationale = (obj.proposal_rationale or '') + note_line
        obj.save(update_fields=['status', 'proposal_rationale'])
        if obj.application.status == ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN:
            from apps.accreditation.workflow import WorkflowEngine
            WorkflowEngine.execute_transition(
                application=obj.application,
                target_status=ApplicationStatus.PANEL_REPLACEMENT_REQUIRED,
                user=actor,
                reason=f"إرجاع مقترح فريق التقييم الخارجي ({obj.proposal_number}) من رئيس المجلس للتعديل/الاستبدال: {reason}",
                request=request,
            )
        _notify_roles(
            [User.Roles.DG_ACCREDITATION],
            title=f"إرجاع مقترح فريق التقييم الخارجي ({obj.proposal_number}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس مقترح فريق التقييم الخارجي ({obj.proposal_number} — {obj.application.institution.name}) للتعديل/الاستبدال. السبب: {reason}",
            url=reverse('accreditation:caqa_phase3_console', args=[obj.application.pk]),
            extra_users=[obj.proposed_by],
        )
        label = f"مقترح فريق التقييم ({obj.proposal_number})"

    elif file_type == 'grievance':
        obj = RegistryGrievanceAppeal.objects.select_related('institution', 'committee__chairperson').filter(
            pk=file_id,
            status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
            docketed_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("ملف التظلم غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        transition_grievance_status(
            grievance=obj,
            new_status=RegistryGrievanceAppeal.AppealStatus.UNDER_COMMITTEE_REVIEW,
            actor=actor,
            notes=f"إرجاع من رئيس المجلس قبل الإدراج بجلسة: {reason}",
        )
        committee = getattr(obj, 'committee', None)
        _notify_roles(
            [User.Roles.LEGAL_DIRECTOR],
            title=f"إرجاع ملف التظلم ({obj.grievance_number}) من رئيس المجلس للاستكمال",
            message=f"أعاد رئيس المجلس ملف التظلم ({obj.grievance_number} — {obj.institution.name}) إلى لجنة التظلم والشؤون القانونية. السبب: {reason}",
            url=reverse('grievances:detail', args=[obj.pk]),
            extra_users=[committee.chairperson if committee else None],
        )
        label = f"ملف التظلم ({obj.grievance_number})"

    elif file_type == 'complaint':
        obj = InstitutionComplaint.objects.select_related('institution', 'investigation_chair').filter(
            pk=file_id,
            status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
            docketed_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("ملف الشكوى غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        obj.status = InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
        obj.committee_findings_report = (obj.committee_findings_report or '') + note_line
        obj.save(update_fields=['status', 'committee_findings_report'])
        _notify_roles(
            [User.Roles.DG_ACCREDITATION, User.Roles.LEGAL_DIRECTOR],
            title=f"إرجاع ملف الشكوى الرسمية ({obj.complaint_number}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس تقرير لجنة التحقيق في الشكوى ({obj.complaint_number} — {obj.institution.name}) لاستكمال التحقيق. السبب: {reason}",
            url=reverse('grievances:complaint_detail', args=[obj.pk]),
            extra_users=[obj.investigation_chair],
        )
        label = f"ملف الشكوى ({obj.complaint_number})"

    elif file_type == 'surveillance_cycle':
        obj = ImprovementSurveillanceCycle.objects.select_related('decision__application__institution').filter(
            pk=file_id,
            current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING,
            docketed_meeting__isnull=True,
        ).first()
        if not obj:
            raise ValidationError("ملف دورة التحسين غير متاح للإرجاع أو سبق إدراجه في جلسة.")
        obj.current_stage = ImprovementSurveillanceCycle.Stage.STAGE_5_COMPARATIVE_ANALYSIS
        obj.closure_summary = (obj.closure_summary or '') + note_line
        obj.save(update_fields=['current_stage', 'closure_summary', 'updated_at'])
        _notify_roles(
            [User.Roles.DG_QUALITY, User.Roles.COUNCIL_SECRETARY_GENERAL],
            title=f"إرجاع ملف دورة التحسين ({obj.cycle_number}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس ملف دورة التحسين ({obj.cycle_number} — {obj.decision.application.institution.name}) لاستكمال تقرير الإغلاق. السبب: {reason}",
            url=reverse('surveillance:cycle_detail', args=[obj.decision.pk]),
        )
        label = f"دورة التحسين ({obj.cycle_number})"

    elif file_type == 'improvement_plan':
        obj = ContinuousImprovementPlan.objects.select_related('decision__application__institution', 'reviewed_by', 'submitted_by').filter(
            pk=file_id,
            status__in=[
                ContinuousImprovementPlan.PlanStatus.REFERRED_TO_COUNCIL,
                ContinuousImprovementPlan.PlanStatus.TECHNICALLY_REVIEWED,
            ],
        ).first()
        if not obj:
            raise ValidationError("خطة التحسين غير متاحة للإرجاع.")
        obj.status = ContinuousImprovementPlan.PlanStatus.NEEDS_REVISION
        obj.approval_notes = (obj.approval_notes or '') + note_line
        obj.save(update_fields=['status', 'approval_notes'])
        _notify_roles(
            [User.Roles.DG_QUALITY],
            title=f"إرجاع خطة التحسين ({obj.plan_title}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس خطة التحسين المستمر ({obj.plan_title} — {obj.decision.application.institution.name}) للتعديل. السبب: {reason}",
            url=reverse('surveillance:manage', args=[obj.decision.pk]),
            extra_users=[obj.reviewed_by, obj.submitted_by],
        )
        label = f"خطة التحسين ({obj.plan_title})"

    elif file_type == 'policy':
        obj = CouncilPolicy.objects.select_related('proposed_by').filter(
            pk=file_id,
            status__in=[
                CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
                CouncilPolicy.RatificationStatus.LEGAL_CLEARED,
            ],
        ).first()
        if not obj:
            raise ValidationError("اللائحة/السياسة غير متاحة للإرجاع.")
        obj.status = CouncilPolicy.RatificationStatus.RETURNED_WITH_REMARKS
        obj.summary = (obj.summary or '') + note_line
        obj.save(update_fields=['status', 'summary', 'updated_at'])
        _notify_roles(
            [User.Roles.LEGAL_DIRECTOR, User.Roles.COUNCIL_SECRETARY_GENERAL],
            title=f"إرجاع مسودة اللائحة ({obj.title}) من رئيس المجلس بملاحظات",
            message=f"أعاد رئيس المجلس اللائحة ({obj.title} v{obj.version_number}) للتعديل قبل الإدراج بجلسة. السبب: {reason}",
            url=reverse('decisions:policies_registry'),
            extra_users=[obj.proposed_by],
        )
        label = f"اللائحة ({obj.title})"

    elif file_type == 'standard_version':
        obj = StandardVersion.objects.filter(
            pk=file_id,
            status=StandardVersion.VersionStatus.UNDER_REVIEW,
        ).first()
        if not obj:
            raise ValidationError("دليل المعايير غير متاح للإرجاع.")
        obj.status = StandardVersion.VersionStatus.DRAFT
        obj.changelog = (obj.changelog or '') + note_line
        obj.save(update_fields=['status', 'changelog'])
        _notify_roles(
            [User.Roles.DG_QUALITY, User.Roles.DG_ACCREDITATION],
            title=f"إرجاع دليل المعايير ({obj.title} v{obj.version_number}) من رئيس المجلس",
            message=f"أعاد رئيس المجلس دليل المعايير ({obj.title}) لاستكمال المراجعة الفنية. السبب: {reason}",
            url=reverse('standards:manage_dashboard'),
        )
        label = f"دليل المعايير ({obj.title})"

    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_FILE_RETURNED',
        target_model=file_type,
        target_id=file_id,
        details=f"إرجاع {label} إلى الجهة المرسلة من قسم الملفات الواصلة: {reason}",
        request=request,
    )
    return label


# ==============================================================================
# 3. SUBSECTION 2: SAVED DRAFT MEETINGS (CREATE / EDIT / DELETE)
# ==============================================================================

@transaction.atomic
def create_saved_draft_meeting(data, actor, request=None):
    """Creates a new saved (DRAFT) CouncilMeeting in Subsection 2 with its session_scope & metadata."""
    meeting_number = (data.get('meeting_number') or '').strip() or _suggest_meeting_number()
    title = (data.get('title') or '').strip()
    session_scope = (data.get('session_scope') or CouncilMeeting.SessionScope.MIXED).strip()
    if session_scope not in dict(CouncilMeeting.SessionScope.choices):
        session_scope = CouncilMeeting.SessionScope.MIXED

    meeting_type = (data.get('meeting_type') or CouncilMeeting.MeetingType.ORDINARY).strip()
    if meeting_type not in dict(CouncilMeeting.MeetingType.choices):
        meeting_type = CouncilMeeting.MeetingType.ORDINARY

    if CouncilMeeting.objects.filter(meeting_number=meeting_number).exists():
        raise ValidationError(f"رقم الجلسة ({meeting_number}) مستخدم مسبقاً؛ يرجى اختيار رقم فريد.")

    use_dynamic = str(data.get('use_dynamic_quorum', '')).lower() in ('1', 'true', 'on', 'yes')
    try:
        quorum_val = int(data.get('quorum_required') or 3)
    except (ValueError, TypeError):
        quorum_val = 3
    if not use_dynamic and quorum_val < 2:
        raise ValidationError("مخالفة للنصاب القانوني (المادة 6): لا يجوز أن يقل النصاب المطلوب عن عضوين (2) على الأقل.")
    quorum_val = max(2, quorum_val)

    meeting_date = data.get('meeting_date') or timezone.localdate()
    meeting_time = data.get('meeting_time') or None
    location = (data.get('location') or '').strip() or 'مقر مجلس الاعتماد الأكاديمي - قاعة الاجتماعات الرئيسية'
    meeting_link = (data.get('meeting_link') or '').strip()
    meeting_agenda = (data.get('meeting_agenda') or '').strip()

    secretary_user = None
    sec_id = str(data.get('secretary_user_id') or '').strip()
    if sec_id.isdigit():
        secretary_user = User.objects.filter(
            pk=int(sec_id),
            role__in=[User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY],
            is_active=True,
        ).first()

    meeting = CouncilMeeting.objects.create(
        meeting_number=meeting_number,
        title=title or f"{dict(CouncilMeeting.SessionScope.choices).get(session_scope, 'جلسة مجلس الإدارة')} — {meeting_number}",
        session_scope=session_scope,
        meeting_type=meeting_type,
        meeting_date=meeting_date,
        meeting_time=meeting_time,
        location=location,
        meeting_link=meeting_link,
        status=CouncilMeeting.MeetingStatus.DRAFT,
        chairperson_name=actor.get_full_name() or actor.username,
        chairperson_user=actor,
        secretary_user=secretary_user,
        secretary_name=(secretary_user.get_full_name() or secretary_user.username) if secretary_user else '',
        quorum_required=quorum_val,
        use_dynamic_quorum=use_dynamic,
        meeting_agenda=meeting_agenda,
    )

    # Register Chairman as presiding voting member automatically
    CouncilMeetingAttendance.objects.get_or_create(
        meeting=meeting,
        member=actor,
        defaults={
            'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
            'status': CouncilMeetingAttendance.RSVPStatus.CONFIRMED,
            'is_currently_present': True,
            'created_by': actor,
            'sent_by': actor,
            'invitation_sent_at': timezone.now(),
            'confirmed_at': timezone.now(),
        },
    )
    if secretary_user and secretary_user.pk != actor.pk:
        CouncilMeetingAttendance.objects.get_or_create(
            meeting=meeting,
            member=secretary_user,
            defaults={
                'attendee_category': CouncilMeetingAttendance.AttendeeCategory.INVITED_EXPERT,
                'status': CouncilMeetingAttendance.RSVPStatus.CONFIRMED,
                'is_currently_present': True,
                'remarks': 'أمين سر الجلسة (دون حق تصويت)',
                'created_by': actor,
                'sent_by': actor,
                'invitation_sent_at': timezone.now(),
                'confirmed_at': timezone.now(),
            },
        )

    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_DRAFT_CREATED',
        target_model='CouncilMeeting',
        target_id=meeting.pk,
        details=f"إنشاء وحفظ جلسة جديدة ({meeting.meeting_number} — {meeting.get_session_scope_display()}) بنصاب ({meeting.effective_quorum_required()}).",
        request=request,
    )
    return meeting


@transaction.atomic
def update_saved_meeting(meeting, data, actor, request=None):
    """Updates metadata (title, number, scope, date, time, quorum, location, link, secretary) before invitations/start."""
    if meeting.status not in [
        CouncilMeeting.MeetingStatus.DRAFT,
        CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
        CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
    ]:
        raise ValidationError("لا يمكن تعديل بيانات جلسة بعد بدئها أو إنهائها أو إلغائها.")

    new_number = (data.get('meeting_number') or meeting.meeting_number).strip()
    if new_number != meeting.meeting_number and CouncilMeeting.objects.filter(meeting_number=new_number).exclude(pk=meeting.pk).exists():
        raise ValidationError(f"رقم الجلسة ({new_number}) مستخدم مسبقاً.")

    new_scope = (data.get('session_scope') or meeting.session_scope).strip()
    if new_scope not in dict(CouncilMeeting.SessionScope.choices):
        new_scope = meeting.session_scope

    # If items already exist and scope changed to non-MIXED, validate all existing items match the new scope!
    if new_scope != CouncilMeeting.SessionScope.MIXED and meeting.agenda_items.exists():
        for ag in meeting.agenda_items.all():
            _, item_scope = _infer_agenda_item_file_type_and_scope(ag)
            if item_scope not in (new_scope, CouncilMeeting.SessionScope.MIXED):
                raise ValidationError(
                    "لا يمكن تغيير نوع الجلسة إلى نوع لا يتطابق مع الملفات المدرجة فيها حالياً؛ اسحب الملفات المخالفة أولاً أو اجعلها جلسة متعددة البنود."
                )

    use_dynamic = str(data.get('use_dynamic_quorum', '')).lower() in ('1', 'true', 'on', 'yes')
    try:
        quorum_val = int(data.get('quorum_required') or meeting.quorum_required)
    except (ValueError, TypeError):
        quorum_val = meeting.quorum_required
    if not use_dynamic and quorum_val < 2:
        raise ValidationError("مخالفة للنصاب القانوني (المادة 6): لا يجوز أن يقل النصاب المطلوب عن عضوين (2).")

    meeting_type = (data.get('meeting_type') or meeting.meeting_type).strip()
    if meeting_type not in dict(CouncilMeeting.MeetingType.choices):
        meeting_type = meeting.meeting_type

    meeting.meeting_number = new_number
    meeting.title = (data.get('title') or '').strip() or meeting.title
    meeting.session_scope = new_scope
    meeting.meeting_type = meeting_type
    if data.get('meeting_date'):
        meeting.meeting_date = data.get('meeting_date')
    if 'meeting_time' in data:
        meeting.meeting_time = data.get('meeting_time') or None
    if 'location' in data and (data.get('location') or '').strip():
        meeting.location = data.get('location').strip()
    if 'meeting_link' in data:
        meeting.meeting_link = (data.get('meeting_link') or '').strip()
    if 'meeting_agenda' in data:
        meeting.meeting_agenda = (data.get('meeting_agenda') or '').strip()
    meeting.use_dynamic_quorum = use_dynamic
    meeting.quorum_required = max(2, quorum_val)

    if 'secretary_user_id' in data:
        sec_id = str(data.get('secretary_user_id') or '').strip()
        if sec_id.isdigit():
            sec_u = User.objects.filter(
                pk=int(sec_id),
                role__in=[User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY],
                is_active=True,
            ).first()
            meeting.secretary_user = sec_u
            meeting.secretary_name = (sec_u.get_full_name() or sec_u.username) if sec_u else ''
        else:
            meeting.secretary_user = None
            meeting.secretary_name = ''

    meeting.save()
    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_MEETING_UPDATED',
        target_model='CouncilMeeting',
        target_id=meeting.pk,
        details=f"تعديل بيانات الجلسة ({meeting.meeting_number} — {meeting.get_session_scope_display()} — النصاب {meeting.effective_quorum_required()}).",
        request=request,
    )
    return meeting


@transaction.atomic
def delete_saved_meeting(meeting, actor, request=None):
    """Safely deletes an empty saved DRAFT meeting (Subsection 2 only)."""
    if meeting.status != CouncilMeeting.MeetingStatus.DRAFT:
        raise ValidationError("لا يُسمح بحذف الجلسة إلا وهي في قسم «الجلسات المحفوظة (مسودة فارغة)»؛ استخدم «إلغاء الجلسة» للجلسات الجاهزة.")
    if meeting.agenda_items.exists() or meeting.ballots.exists():
        raise ValidationError("لا يمكن حذف جلسة تحتوي على ملفات مدرجة أو صناديق اقتراع؛ اسحب الملفات أولاً أو استخدم إلغاء الجلسة.")
    m_num = meeting.meeting_number
    m_pk = meeting.pk
    meeting.delete()
    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_DRAFT_DELETED',
        target_model='CouncilMeeting',
        target_id=m_pk,
        details=f"حذف الجلسة المحفوظة الفارغة ({m_num}) من القسم الفرعي الثاني.",
        request=request,
    )
    return m_num


# ==============================================================================
# 4. ATTACH / DETACH FILE TO/FROM SAVED OR READY MEETING (AUTO SUB 2 <-> SUB 3)
# ==============================================================================

@transaction.atomic
def attach_file_to_meeting(meeting, file_type, file_id, actor, request=None):
    """
    Attaches a single Subsection 1 file to a saved/ready meeting matching its scope.
    Automatically moves meeting from DRAFT (Subsection 2) -> UNDER_PREPARATION (Subsection 3)!
    """
    if meeting.status not in EDITABLE_PRE_SESSION_STATUSES:
        raise ValidationError("لا يمكن إدراج ملفات جديدة في جلسة منعقدة أو منتهية أو ملغاة.")
    if file_type not in FILE_TYPE_TO_SCOPE:
        raise ValidationError("نوع الملف غير مدعوم.")

    required_scope = FILE_TYPE_TO_SCOPE[file_type]
    if not meeting.accepts_file_scope(required_scope):
        raise ValidationError(
            f"تعارض في نوع الجلسة: الجلسة ({meeting.meeting_number}) مخصصة لـ «{meeting.get_session_scope_display()}»، "
            f"بينما الملف من نوع «{SCOPE_META[required_scope]['label']}». اختر جلسة مطابقة أو جلسة متعددة البنود."
        )

    pos = meeting.agenda_items.count() + 1

    if file_type == 'dossier':
        d = CouncilEvaluationDossier.objects.select_related('application__institution', 'application__program', 'compiled_by').filter(
            pk=file_id,
            status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
            docketed_meeting__isnull=True,
        ).first()
        if not d:
            raise ValidationError("ملف التقييم الجامع غير متاح أو سبق إدراجه في جلسة.")
        cat = (
            CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION
            if d.application.is_institutional
            else CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION
        )
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"البت والتصويت على ملف التقييم الجامع ({d.dossier_number}) — {d.application.institution.name}",
            item_category=cat,
            referring_entity="أمين عام مجلس الاعتماد الأكاديمي",
            presenter_name=d.compiled_by.get_full_name() if d.compiled_by else "أمين عام المجلس",
            description=d.secgen_executive_memo or d.title,
            initial_recommendation=d.secgen_executive_memo[:400] if d.secgen_executive_memo else "إصدار قرار الاعتماد",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            application=d.application,
            evaluation_dossier=d,
        )
        CouncilMeetingAttachment.objects.create(
            meeting=meeting,
            agenda_item=ag_item,
            uploaded_by=actor,
            title=f"ملف التقييم الجامع ({d.dossier_number}): حزمة التقارير الكاملة",
            document_type='COMPREHENSIVE_EVALUATION_DOSSIER',
        )
        d.status = CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING
        d.docketed_meeting = meeting
        d.save(update_fields=['status', 'docketed_meeting', 'updated_at'])
        if d.application.status == ApplicationStatus.COMPREHENSIVE_DOSSIER_READY:
            d.application.status = ApplicationStatus.IN_COUNCIL_REVIEW
            d.application.save(update_fields=['status', 'updated_at'])

    elif file_type == 'opening':
        op = OpeningRequest.objects.select_related('institution', 'target_college', 'dg_technical_reviewed_by').filter(
            pk=file_id,
            stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
            docketed_meeting__isnull=True,
        ).first()
        if not op:
            raise ValidationError("طلب استحداث البرنامج غير متاح أو سبق إدراجه في جلسة.")
        ev23 = compute_program_establishment_2023_summary(op, persist=True)
        veto_txt = "مفعّل — مانع للافتتاح!" if ev23['critical_faculty_veto_triggered'] else "مستوفٍ (لا يوجد فيتو)"
        rec_cap = op.field_recommended_capacity or ev23['capacity']['recommended_cap'] or op.proposed_capacity
        dg_notes = (op.dg_technical_review_notes or op.secretariat_final_memo or '').strip()
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"التوصية الفنية لاستحداث برنامج ({op.request_number}): {op.proposed_name} — {op.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.ACCREDITATION_COMMITTEE_REPORT,
            referring_entity="مدير عام الاعتماد والترخيص (دليل استحداث البرامج 2023م)",
            presenter_name=op.dg_technical_reviewed_by.get_full_name() if op.dg_technical_reviewed_by else "مدير عام الاعتماد والترخيص",
            description=(
                f"طلب استحداث ({op.get_entity_type_display()}): «{op.proposed_name}» — "
                f"النتيجة الموزونة (8 معايير / 100%): ({ev23['weighted_total_score']}%) "
                f"| عتبة 80%: ({'مستوفاة' if ev23['passed_80_threshold'] else 'غير مستوفاة'}) "
                f"| الفيتو الحرج (معيار 4): ({veto_txt}) "
                f"| السعة المقترحة ميدانياً: ({rec_cap} مقعداً)."
                + (f" — {dg_notes[:220]}" if dg_notes else "")
            ),
            initial_recommendation=f"[{ev23['verdict_label']}] " + (dg_notes[:300] or "إصدار التوصية الفنية"),
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
        )
        CouncilMeetingAttachment.objects.create(
            meeting=meeting,
            agenda_item=ag_item,
            uploaded_by=actor,
            title=f"ملف استحداث البرنامج ({op.request_number}): التقييم الميداني 2023م + مراجعة مدير عام الاعتماد",
            document_type='OPENING_READINESS_DOSSIER',
        )
        op.docketed_meeting = meeting
        op.docketed_agenda_item = ag_item
        op.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'updated_at'])

    elif file_type == 'panel_proposal':
        prop = ExternalPanelProposal.objects.select_related('application__institution', 'proposed_by').filter(
            pk=file_id,
            status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
            council_meeting__isnull=True,
        ).first()
        if not prop:
            raise ValidationError("مقترح فريق التقييم الخارجي غير متاح أو سبق إدراجه في جلسة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"اعتماد مقترح فريق التقييم الخارجي ({prop.proposal_number}) — {prop.application.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.EXTERNAL_PANEL_APPROVAL,
            referring_entity="مدير عام الاعتماد والترخيص (المرحلة 3)",
            presenter_name=prop.proposed_by.get_full_name() if prop.proposed_by else "مدير عام الاعتماد والترخيص",
            description=prop.proposal_rationale or f"مقترح تشكيل فريق المراجعين الخارجيين للطلب ({prop.application.application_number}).",
            initial_recommendation="التصويت الفردي على اعتماد رئيس وأعضاء فريق التقييم الخارجي",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            application=prop.application,
            panel_proposal=prop,
        )
        prop.council_meeting = meeting
        prop.voting_mode = ExternalPanelProposal.VotingMode.BOARD_SESSION
        prop.status = ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
        prop.save(update_fields=['council_meeting', 'voting_mode', 'status'])
        prop.application.status = ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL
        prop.application.save(update_fields=['status', 'updated_at'])

    elif file_type == 'grievance':
        grv = RegistryGrievanceAppeal.objects.select_related('institution', 'decision__application', 'committee__chairperson').filter(
            pk=file_id,
            status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
            docketed_meeting__isnull=True,
        ).first()
        if not grv:
            raise ValidationError("ملف التظلم غير متاح أو سبق إدراجه في جلسة.")
        if grv.finance_clearance_status != RegistryGrievanceAppeal.FinanceClearanceStatus.CLEARED:
            raise ValidationError(f"قفل مالي إلزامي: لا يجوز إدراج التظلم ({grv.grievance_number}) قبل إصدار سند الإخلاء المالي.")
        committee = getattr(grv, 'committee', None)
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"البت والتصويت على التظلم ({grv.grievance_number}) — {grv.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.GRIEVANCE_APPEAL,
            referring_entity="لجنة التظلم (موقّع من مدير عام الشؤون القانونية)",
            presenter_name=committee.chairperson.get_full_name() if (committee and committee.chairperson_id) else "رئيس لجنة التظلم",
            description=f"تظلم ({grv.grievance_number}) — {grv.get_ground_category_display()} | إخلاء مالي: ({grv.finance_clearance_number or 'معتمد'}). {grv.petition_summary[:280]}",
            initial_recommendation=committee.get_committee_recommendation_display() if committee else '',
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            application=grv.decision.application if grv.decision_id else None,
            registry_grievance=grv,
        )
        grv.docketed_meeting = meeting
        grv.docketed_agenda_item = ag_item
        grv.save(update_fields=['docketed_meeting', 'docketed_agenda_item'])
        transition_grievance_status(
            grievance=grv,
            new_status=RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL,
            actor=actor,
            notes=f"إدراج التظلم بكامل تقاريره الـ 5 وسند الإخلاء المالي في الجلسة ({meeting.meeting_number}).",
        )

    elif file_type == 'complaint':
        comp = InstitutionComplaint.objects.select_related('institution', 'investigation_chair').filter(
            pk=file_id,
            status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
            docketed_meeting__isnull=True,
        ).first()
        if not comp:
            raise ValidationError("ملف الشكوى غير متاح أو سبق إدراجه في جلسة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"البت في الشكوى الرسمية ({comp.complaint_number}) ضد {comp.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.GRIEVANCE_APPEAL,
            referring_entity="لجنة التحقيق في الشكاوى (ص64–65)",
            presenter_name=comp.investigation_chair.get_full_name() if comp.investigation_chair else "رئيس لجنة التحقيق",
            description=f"موضوع الشكوى: {comp.subject} | توصية التحقيق: {comp.get_committee_recommendation_display() or '—'} | {comp.committee_findings_report[:280]}",
            initial_recommendation=comp.get_committee_recommendation_display() or "البت خلال 60 يوماً",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            complaint=comp,
        )
        comp.docketed_meeting = meeting
        comp.save(update_fields=['docketed_meeting'])

    elif file_type == 'surveillance_cycle':
        cyc = ImprovementSurveillanceCycle.objects.select_related('decision__application__institution').filter(
            pk=file_id,
            current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING,
            docketed_meeting__isnull=True,
        ).first()
        if not cyc:
            raise ValidationError("دورة التحسين غير متاحة أو سبق إدراجها في جلسة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"التصويت على إغلاق دورة التحسين والمتابعة ({cyc.cycle_number}) — {cyc.decision.application.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.SURVEILLANCE_FOLLOWUP,
            referring_entity="الإدارة العامة لضمان الجودة والأمين العام",
            description=f"نسبة الإغلاق: {cyc.completion_percentage}% — {cyc.closure_summary[:280]}",
            initial_recommendation="اعتماد استمرار سريان الاعتماد أو تعديل/تعليق الشهادة",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            application=cyc.decision.application,
        )
        cyc.docketed_meeting = meeting
        cyc.docketed_agenda_item = ag_item
        cyc.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'updated_at'])

    elif file_type == 'improvement_plan':
        pl = ContinuousImprovementPlan.objects.select_related('decision__application__institution', 'reviewed_by').filter(
            pk=file_id,
            status__in=[
                ContinuousImprovementPlan.PlanStatus.REFERRED_TO_COUNCIL,
                ContinuousImprovementPlan.PlanStatus.TECHNICALLY_REVIEWED,
            ],
        ).exclude(
            meeting_agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
        ).first()
        if not pl:
            raise ValidationError("خطة التحسين غير متاحة أو مدرجة فعلاً في جلسة نشطة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"اعتماد خطة التحسين المستمر: {pl.plan_title} — {pl.decision.application.institution.name}",
            item_category=CouncilAgendaItem.ItemCategory.SURVEILLANCE_FOLLOWUP,
            referring_entity="الإدارة العامة لضمان الجودة والمتابعة",
            presenter_name=pl.reviewed_by.get_full_name() if pl.reviewed_by else "إدارة المتابعة",
            description=pl.secretariat_review_notes or pl.corrective_actions_matrix[:300],
            initial_recommendation="اعتماد خطة التحسين أو توجيه تعديلات/تغيير حالة الشهادة",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            application=pl.decision.application,
            improvement_plan=pl,
        )

    elif file_type == 'policy':
        pol = CouncilPolicy.objects.filter(
            pk=file_id,
            status__in=[
                CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
                CouncilPolicy.RatificationStatus.LEGAL_CLEARED,
            ],
        ).exclude(
            agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
        ).first()
        if not pol:
            raise ValidationError("اللائحة غير متاحة أو مسودة غير جاهزة أو مدرجة فعلاً في جلسة نشطة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"إقرار واعتماد اللائحة/السياسة: {pol.title} (v{pol.version_number})",
            item_category=CouncilAgendaItem.ItemCategory.REGULATIONS_BYLAWS,
            referring_entity=pol.proposing_department or "الأمانة العامة للمجلس",
            description=pol.summary or pol.title,
            initial_recommendation="التصويت على المصادقة وإقرار اللائحة",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            policy=pol,
        )

    elif file_type == 'standard_version':
        sv = StandardVersion.objects.filter(
            pk=file_id,
            status=StandardVersion.VersionStatus.UNDER_REVIEW,
        ).exclude(
            agenda_items__meeting__status__in=ACTIVE_MEETING_STATUSES
        ).first()
        if not sv:
            raise ValidationError("دليل المعايير غير متاح أو مدرج فعلاً في جلسة نشطة.")
        ag_item = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number=f"بند-{pos}",
            position=pos,
            title=f"اعتماد دليل المعايير الوطنية: {sv.title} (الإصدار {sv.version_number})",
            item_category=CouncilAgendaItem.ItemCategory.STANDARDS_INDICATORS,
            referring_entity="الإدارة العامة للمعايير وضمان الجودة",
            description=sv.changelog or sv.governing_regulation_ref or sv.title,
            initial_recommendation="التصويت على اعتماد وتفعيل إصدار دليل المعايير",
            required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
            status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            standard_version=sv,
        )

    # Auto-transition DRAFT (Subsection 2) -> UNDER_PREPARATION (Subsection 3: Ready Sessions)
    meeting.sync_draft_readiness_status()

    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_FILE_ATTACHED',
        target_model='CouncilMeeting',
        target_id=meeting.pk,
        details=f"إدراج ({file_type}#{file_id}) في الجلسة ({meeting.meeting_number}) — حالة الجلسة: {meeting.get_status_display()}.",
        request=request,
    )
    return ag_item


@transaction.atomic
def detach_agenda_item_from_meeting(meeting, agenda_item_id, actor, request=None):
    """
    Removes an agenda item from a pre-session meeting and cleanly returns its domain file to Subsection 1.
    If it was the last file, auto-reverts UNDER_PREPARATION (Subsection 3) -> DRAFT (Subsection 2)!
    """
    if meeting.status not in EDITABLE_PRE_SESSION_STATUSES:
        raise ValidationError("لا يمكن سحب ملفات من جلسة بعد بدئها أو إنهائها.")
    item = meeting.agenda_items.select_related(
        'evaluation_dossier__application', 'panel_proposal__application', 'registry_grievance', 'complaint'
    ).filter(pk=agenda_item_id).first()
    if not item:
        raise ValidationError("البند غير موجود في هذه الجلسة.")

    # Un-docket linked domain record cleanly
    if item.evaluation_dossier_id:
        d = item.evaluation_dossier
        if d.status == CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING:
            d.status = CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
            d.docketed_meeting = None
            d.save(update_fields=['status', 'docketed_meeting', 'updated_at'])
        if d.application_id and d.application.status == ApplicationStatus.IN_COUNCIL_REVIEW:
            if not AccreditationDecision.objects.filter(application=d.application).exists():
                d.application.status = ApplicationStatus.COMPREHENSIVE_DOSSIER_READY
                d.application.save(update_fields=['status', 'updated_at'])

    if item.panel_proposal_id:
        prop = item.panel_proposal
        if prop.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING:
            prop.status = ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN
        prop.council_meeting = None
        prop.save(update_fields=['status', 'council_meeting'])
        if prop.application_id and prop.application.status == ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL:
            prop.application.status = ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN
            prop.application.save(update_fields=['status', 'updated_at'])

    if item.registry_grievance_id:
        grv = item.registry_grievance
        grv.docketed_meeting = None
        grv.docketed_agenda_item = None
        grv.docketed_ballot = None
        grv.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'docketed_ballot'])
        if grv.status == RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL:
            transition_grievance_status(
                grievance=grv,
                new_status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
                actor=actor,
                notes=f"سحب التظلم من الجلسة ({meeting.meeting_number}) وإعادته لقسم الملفات الواصلة.",
            )

    if item.complaint_id:
        InstitutionComplaint.objects.filter(pk=item.complaint_id, docketed_meeting=meeting).update(docketed_meeting=None)

    OpeningRequest.objects.filter(docketed_agenda_item=item).update(
        docketed_meeting=None, docketed_agenda_item=None, docketed_ballot=None
    )
    ImprovementSurveillanceCycle.objects.filter(docketed_agenda_item=item).update(
        docketed_meeting=None, docketed_agenda_item=None, docketed_ballot=None
    )

    title = item.title
    item.delete()
    meeting.sync_draft_readiness_status()

    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_FILE_DETACHED',
        target_model='CouncilMeeting',
        target_id=meeting.pk,
        details=f"سحب البند «{title}» من الجلسة ({meeting.meeting_number}) وإعادته للملفات الواصلة.",
        request=request,
    )
    return title


# ==============================================================================
# 5. PRE-INVITE COI HINT DETECTOR FOR BOARD MEMBERS
# ==============================================================================

def get_board_members_with_coi_hints(meeting):
    """
    Returns all approved Board Members / Vice Chairmen annotated with:
      - `is_invited`: already invited to this meeting
      - `rsvp_status`: current attendance status display
      - `coi_institutions`: list of institution names in this meeting matching member.institution_id
    """
    meeting_inst_map = {}
    for ag in meeting.agenda_items.select_related(
        'application__institution', 'evaluation_dossier__application__institution',
        'panel_proposal__application__institution', 'registry_grievance__institution',
        'complaint__institution', 'improvement_plan__decision__application__institution',
    ).all():
        for inst in [
            ag.application.institution if ag.application_id else None,
            ag.registry_grievance.institution if ag.registry_grievance_id else None,
            ag.complaint.institution if ag.complaint_id else None,
            ag.improvement_plan.decision.application.institution if ag.improvement_plan_id else None,
        ]:
            if inst:
                meeting_inst_map[inst.pk] = inst.name
    for op in OpeningRequest.objects.filter(docketed_meeting=meeting).select_related('institution'):
        meeting_inst_map[op.institution_id] = op.institution.name
    for cyc in ImprovementSurveillanceCycle.objects.filter(docketed_meeting=meeting).select_related('decision__application__institution'):
        inst = cyc.decision.application.institution
        meeting_inst_map[inst.pk] = inst.name

    att_map = {
        a.member_id: a
        for a in meeting.attendances.select_related('member').all()
    }
    members = User.objects.filter(
        role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).select_related('institution').order_by('first_name', 'username')

    result = []
    for bm in members:
        att = att_map.get(bm.pk)
        coi_inst = meeting_inst_map.get(bm.institution_id) if bm.institution_id else None
        result.append({
            'user': bm,
            'is_invited': att is not None,
            'rsvp_status': att.get_status_display() if att else '',
            'rsvp_code': att.status if att else '',
            'has_coi_hint': bool(coi_inst),
            'coi_institution_name': coi_inst or '',
        })
    return result


# ==============================================================================
# 6. SUBSECTION 5: SESSION RESULTS & FINAL DECISION QUEUE (BY TYPE)
# ==============================================================================

def build_panel_proposal_vote_analytics(proposal, meeting=None):
    """
    Unified voting analytics builder for ExternalPanelProposal (per-member PanelMemberBoardVote).
    Used across:
      - Phase 3 Session Results Report (phase3_session_results_report)
      - Chairman Hub Subsection 5 (تقارير النتائج والقرار النهائي)
      - Official Meeting Minutes (chairman_end_session & meeting_minutes_print)
      - Meeting Room (phase3_meeting_room)
    """
    if not proposal:
        return None
    mt = meeting or getattr(proposal, 'council_meeting', None)
    active_members = list(
        proposal.proposed_members.exclude(
            status=ExternalPanelProposalMember.MemberStatus.REPLACED
        ).select_related('user').prefetch_related('board_votes__voter').order_by('-is_chair', 'id')
    )

    member_rows = []
    unique_voter_ids = set()
    approved_projected = 0
    rejected_projected = 0
    unvoted_count = 0
    summary_lines = []

    for m in active_members:
        votes = list(m.board_votes.all())
        for v in votes:
            unique_voter_ids.add(v.voter_id)
        approves = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.APPROVE)
        objects = sum(1 for v in votes if v.vote == PanelMemberBoardVote.VoteChoice.OBJECT)
        total_v = approves + objects
        app_pct = round((approves / total_v) * 100.0, 1) if total_v else 0.0
        obj_pct = round((objects / total_v) * 100.0, 1) if total_v else 0.0
        reasons = [v.reason.strip() for v in votes if (v.reason or '').strip()]

        if total_v == 0:
            verdict_code = 'UNVOTED'
            verdict_label = 'لم يُسجّل تصويت بعد'
            unvoted_count += 1
        elif approves > objects:
            verdict_code = 'APPROVED'
            verdict_label = 'موافقة بالأغلبية ✓'
            approved_projected += 1
        else:
            verdict_code = 'REJECTED'
            verdict_label = 'اعتراض / مطلوب بديل ✗'
            rejected_projected += 1

        member_name = m.user.get_full_name() or m.user.username
        role_label = 'رئيس الفريق' if m.is_chair else 'عضو فريق'
        member_rows.append({
            'member': m,
            'name': member_name,
            'role_label': role_label,
            'specialization_note': m.specialization_note or '',
            'status': m.status,
            'status_display': m.get_status_display(),
            'approves': approves,
            'objects': objects,
            'total_votes': total_v,
            'approve_pct': app_pct,
            'approve_pct_str': f"{app_pct:.1f}",
            'object_pct': obj_pct,
            'object_pct_str': f"{obj_pct:.1f}",
            'verdict_code': verdict_code,
            'verdict_label': verdict_label,
            'objection_reasons': reasons,
        })
        summary_lines.append(
            f"  • {member_name} ({role_label}): موافق ({approves} — {app_pct:.1f}%) | معترض ({objects} — {obj_pct:.1f}%) ← {verdict_label}"
        )

    eligible_voters = mt.confirmed_attendance_count() if mt else len(unique_voter_ids)
    unique_voters_count = len(unique_voter_ids)
    turnout_pct = (
        min(100.0, round((unique_voters_count / eligible_voters) * 100.0, 1))
        if eligible_voters > 0 else 0.0
    )
    all_projected_approved = bool(active_members) and unvoted_count == 0 and rejected_projected == 0
    is_decided = proposal.status in [
        ExternalPanelProposal.ProposalStatus.APPROVED,
        ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT,
        ExternalPanelProposal.ProposalStatus.RELEASED_TO_PANEL,
    ]
    is_partially_rejected = proposal.status == ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT

    if is_decided:
        headline_result_ar = 'تم اعتماد تشكيل فريق التقييم الخارجي نهائياً'
        headline_ok = True
    elif is_partially_rejected:
        headline_result_ar = 'أظهر التصويت اعتراضاً على عضو أو أكثر — مطلوب استبدال'
        headline_ok = False
    elif unvoted_count == 0 and all_projected_approved:
        headline_result_ar = 'أغلبية بالموافقة على جميع المرشحين (جاهز لاعتماد النتيجة نهائياً)'
        headline_ok = True
    elif unvoted_count == 0 and active_members:
        headline_result_ar = 'يوجد اعتراض على مرشح أو أكثر (جاهز لاعتماد النتيجة وطلب بديل)'
        headline_ok = False
    else:
        headline_result_ar = 'بانتظار استكمال تصويت أعضاء المجلس على مرشحي الفريق'
        headline_ok = False

    valid_finalize_statuses = {
        CouncilMeeting.MeetingStatus.IN_SESSION,
        CouncilMeeting.MeetingStatus.COMPLETED,
        CouncilMeeting.MeetingStatus.ADJOURNED,
        CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
    }
    meeting_ok_for_finalize = True
    if proposal.voting_mode == ExternalPanelProposal.VotingMode.BOARD_SESSION:
        meeting_ok_for_finalize = bool(
            mt and mt.status in valid_finalize_statuses and mt.is_quorum_met()
        )

    can_finalize_now = bool(
        proposal.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING
        and active_members
        and unvoted_count == 0
        and meeting_ok_for_finalize
    )

    return {
        'proposal': proposal,
        'members': member_rows,
        'total_members': len(active_members),
        'voted_members_count': len(active_members) - unvoted_count,
        'unvoted_members_count': unvoted_count,
        'approved_projected_count': approved_projected,
        'rejected_projected_count': rejected_projected,
        'unique_voters_count': unique_voters_count,
        'eligible_voters_count': eligible_voters,
        'turnout_pct': turnout_pct,
        'turnout_pct_str': f"{turnout_pct:.1f}",
        'all_projected_approved': all_projected_approved,
        'has_any_votes': unique_voters_count > 0,
        'is_decided': is_decided,
        'is_partially_rejected': is_partially_rejected,
        'headline_result_ar': headline_result_ar,
        'headline_ok': headline_ok,
        'can_finalize_now': can_finalize_now,
        'summary_lines': summary_lines,
    }


def _is_agenda_item_decided(item, opening_req=None, surv_cycle=None):
    """Determines whether the final Chairman/Board decision has already been issued for an agenda item."""
    if item.registry_grievance_id:
        return item.registry_grievance.status in [
            RegistryGrievanceAppeal.AppealStatus.RULING_PENDING_LEGAL_SIGN,
            RegistryGrievanceAppeal.AppealStatus.ACCEPTED_RE_EVALUATE,
            RegistryGrievanceAppeal.AppealStatus.ACCEPTED_MODIFY_DECISION,
            RegistryGrievanceAppeal.AppealStatus.REJECTED_UPHOLD_DECISION,
        ]
    if item.panel_proposal_id:
        return item.panel_proposal.status in [
            ExternalPanelProposal.ProposalStatus.APPROVED,
            ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT,
            ExternalPanelProposal.ProposalStatus.RELEASED_TO_PANEL,
        ]
    if item.complaint_id:
        return item.complaint.status in [
            InstitutionComplaint.ComplaintStatus.DECIDED,
            InstitutionComplaint.ComplaintStatus.CLOSED,
        ]
    if opening_req is not None:
        return bool(opening_req.board_recommendation)
    if surv_cycle is not None:
        return surv_cycle.current_stage == ImprovementSurveillanceCycle.Stage.STAGE_6_DECIDED or bool(surv_cycle.final_outcome)
    if item.improvement_plan_id:
        return item.improvement_plan.status in [
            ContinuousImprovementPlan.PlanStatus.APPROVED_BY_COUNCIL,
            ContinuousImprovementPlan.PlanStatus.FOLLOWUP_REQUIRED,
            ContinuousImprovementPlan.PlanStatus.COMPLETED,
        ]
    if item.policy_id:
        return item.policy.status in [
            CouncilPolicy.RatificationStatus.COUNCIL_APPROVED,
            CouncilPolicy.RatificationStatus.PENDING_RATIFICATION,
            CouncilPolicy.RatificationStatus.RATIFIED,
            CouncilPolicy.RatificationStatus.EFFECTIVE,
            CouncilPolicy.RatificationStatus.REJECTED,
        ]
    if item.standard_version_id:
        return item.standard_version.status in [
            StandardVersion.VersionStatus.APPROVED,
            StandardVersion.VersionStatus.ACTIVE,
        ]
    if item.evaluation_dossier_id:
        return (
            item.evaluation_dossier.status == CouncilEvaluationDossier.DossierStatus.DECIDED
            or AccreditationDecision.objects.filter(application=item.evaluation_dossier.application).exists()
        )
    if item.application_id:
        return AccreditationDecision.objects.filter(application=item.application).exists()
    return item.status == CouncilAgendaItem.ItemStatus.DECIDED


def collect_session_results_for_decision(scope_filter=None, include_decided=False):
    """
    Collects voting result reports from all CONCLUDED meetings, categorized by SessionScope.
    Used by Subsection 5 (تقارير نتائج الجلسات واتخاذ القرار النهائي).
    """
    concluded_meetings = CouncilMeeting.objects.filter(
        status__in=CONCLUDED_MEETING_STATUSES
    ).prefetch_related(
        'agenda_items__application__institution',
        'agenda_items__application__program',
        'agenda_items__evaluation_dossier__application__institution',
        'agenda_items__panel_proposal__application__institution',
        'agenda_items__registry_grievance__institution',
        'agenda_items__complaint__institution',
        'agenda_items__improvement_plan__decision__application__institution',
        'agenda_items__policy',
        'agenda_items__standard_version',
        'agenda_items__ballots',
    ).order_by('-meeting_date', '-created_at')[:40]

    rows = []
    counts_by_scope = {k: 0 for k in SCOPE_META if k != CouncilMeeting.SessionScope.MIXED}
    decided_meeting_ids = set()
    pending_meeting_ids = set()

    for m in concluded_meetings:
        m_items = list(m.agenda_items.all())
        all_decided_for_m = True
        for ag in m_items:
            op = ag.opening_requests.select_related('institution').first()
            cyc = ag.surveillance_cycles.select_related('decision__application__institution').first() if hasattr(ag, 'surveillance_cycles') else None
            file_type, scope = _infer_agenda_item_file_type_and_scope(ag)
            ballot = ag.ballots.order_by('-closed_at', '-opened_at').first()
            analytics = ballot.get_tier_analytics() if ballot else None
            panel_analytics = (
                build_panel_proposal_vote_analytics(ag.panel_proposal, meeting=m)
                if ag.panel_proposal_id else None
            )
            decided = _is_agenda_item_decided(ag, opening_req=op, surv_cycle=cyc)
            if not decided:
                all_decided_for_m = False
                pending_meeting_ids.add(m.pk)
                if scope in counts_by_scope:
                    counts_by_scope[scope] += 1

            if decided and not include_decided:
                continue

            can_resolve_tie = bool(
                ballot
                and ballot.status == CouncilBallot.BallotStatus.CLOSED
                and ballot.final_result == 'TIE_PENDING_CHAIRPERSON'
            )

            rows.append({
                'meeting': m,
                'item': ag,
                'file_type': file_type,
                'scope': scope,
                'scope_meta': SCOPE_META.get(scope, SCOPE_META[CouncilMeeting.SessionScope.MIXED]),
                'ballot': ballot,
                'analytics': analytics,
                'panel_analytics': panel_analytics,
                'is_decided': decided,
                'can_resolve_tie': can_resolve_tie,
                'dossier': ag.evaluation_dossier,
                'opening_request': op,
                'panel_proposal': ag.panel_proposal,
                'registry_grievance': ag.registry_grievance,
                'complaint': ag.complaint,
                'surveillance_cycle': cyc,
                'improvement_plan': ag.improvement_plan,
                'policy': ag.policy,
                'standard_version': ag.standard_version,
                'results_report_url': reverse('decisions:phase3_session_results_report', args=[m.pk]),
                'minutes_print_url': reverse('decisions:meeting_minutes_print', args=[m.pk]),
                'room_url': reverse('decisions:phase3_meeting_room', args=[m.pk]),
            })
        if all_decided_for_m:
            decided_meeting_ids.add(m.pk)

    total_pending = sum(1 for r in rows if not r['is_decided'])
    if scope_filter and scope_filter != 'all':
        rows = [r for r in rows if r['scope'] == scope_filter]

    return {
        'rows': rows,
        'counts_by_scope': counts_by_scope,
        'total_pending': total_pending,
        'fully_decided_meeting_ids': decided_meeting_ids,
        'pending_meeting_ids': pending_meeting_ids,
    }


# ==============================================================================
# 7. CERTIFICATE TIER CHANGE / SUSPEND / REVOKE DECISION (FROM IMPROVEMENT/COMPLAINT)
# ==============================================================================

@transaction.atomic
def apply_certificate_status_or_tier_decision(
    decision_obj,
    action_type,
    new_tier='',
    decree_number='',
    notes='',
    actor=None,
    request=None,
):
    """
    Executes a Board decision from Subsection 5 to:
      - CHANGE_TIER: upgrade/downgrade accreditation certificate tier (DIAMOND/GOLD/SILVER/BRONZE)
      - SUSPEND: temporarily suspend certificate validity
      - REVOKE: revoke accreditation certificate
      - MAINTAIN: confirm continued validity of current certificate
    Updates AccreditationDecision + AccreditationCertificate + AuditLog + University notification.
    """
    cert = getattr(decision_obj, 'certificate', None)
    app = decision_obj.application
    decree = (decree_number or '').strip() or f"قرار-شهادة-{timezone.localdate().year}-{decision_obj.pk}"
    notes = (notes or '').strip()

    if action_type == 'CHANGE_TIER':
        valid_tiers = {
            AccreditationTier.DIAMOND: (AccreditationDecision.DecisionType.FULL_ACCREDITATION, 7),
            AccreditationTier.GOLD: (AccreditationDecision.DecisionType.FULL_ACCREDITATION, 7),
            AccreditationTier.SILVER: (AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION, 4),
            AccreditationTier.BRONZE: (AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION, 2),
        }
        if new_tier not in valid_tiers:
            raise ValidationError("يرجى اختيار درجة اعتماد صالحة (ماسي / ذهبي / فضي / برونزي).")
        dec_type, years = valid_tiers[new_tier]
        old_tier_disp = decision_obj.get_accreditation_tier_display() if decision_obj.accreditation_tier else 'غير محدد'
        decision_obj.accreditation_tier = new_tier
        decision_obj.decision_type = dec_type
        decision_obj.validity_years = years
        decision_obj.expiry_date = timezone.localdate() + timedelta(days=365 * years)
        decision_obj.legal_justifications = (decision_obj.legal_justifications or '') + f"\n[تعديل الدرجة بقرار {decree}]: {notes}"
        decision_obj.save()
        if cert and cert.is_revoked:
            cert.is_revoked = False
            cert.status = AccreditationCertificate.CertificateStatus.ACTIVE
            cert.save(update_fields=['is_revoked', 'status'])
        summary_msg = f"تغيير درجة الاعتماد من ({old_tier_disp}) إلى ({decision_obj.get_accreditation_tier_display()}) بقرار ({decree})."

    elif action_type == 'SUSPEND':
        if cert:
            cert.status = AccreditationCertificate.CertificateStatus.SUSPENDED
            cert.registry_verification_notes = (cert.registry_verification_notes or '') + f"\n[تعليق مؤقت — {decree}]: {notes}"
            cert.save(update_fields=['status', 'registry_verification_notes'])
        summary_msg = f"تعليق سريان شهادة الاعتماد مؤقتاً بقرار ({decree})."

    elif action_type == 'REVOKE':
        if cert:
            cert.is_revoked = True
            cert.status = AccreditationCertificate.CertificateStatus.REVOKED
            cert.revocation_date = timezone.localdate()
            cert.revocation_decree = decree
            cert.revocation_reason = notes or "سحب الاعتماد بقرار مجلس الإدارة"
            cert.revoked_by = actor
            cert.save()
        summary_msg = f"سحب وإلغاء شهادة الاعتماد نهائياً بقرار ({decree})."

    elif action_type == 'MAINTAIN':
        if cert and cert.status != AccreditationCertificate.CertificateStatus.ACTIVE and not cert.is_revoked:
            cert.status = AccreditationCertificate.CertificateStatus.ACTIVE
            cert.save(update_fields=['status'])
        summary_msg = f"تأكيد استمرار سريان شهادة الاعتماد الحالية بقرار ({decree})."
    else:
        raise ValidationError("نوع إجراء الشهادة غير صالح.")

    record_audit_log(
        user=actor,
        action='SESSION_PIPELINE_CERTIFICATE_DECISION',
        target_model='AccreditationDecision',
        target_id=decision_obj.pk,
        details=f"{summary_msg} — {app.institution.name}. {notes}",
        request=request,
    )
    _notify_roles(
        [User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER],
        title=f"قرار مجلس الإدارة بشأن شهادة الاعتماد ({decree})",
        message=f"{summary_msg} — {notes}",
        url=reverse('accreditation:application_detail', args=[app.pk]),
        extra_users=[app.applicant_user],
    )
    return summary_msg


# ==============================================================================
# 8. MASTER PIPELINE CONTEXT BUILDER (ALL 6 SUBSECTIONS FOR CHAIRMAN HUB)
# ==============================================================================

def build_chairman_sessions_pipeline_context(request):
    """
    Aggregates all 6 subsections of the unified Chairman
    «إدارة الجلسات والتصويت والقرارات» workspace:
      sub=1: الملفات الواصلة المحتاجة لجلسة تصويت
      sub=2: الجلسات المُنشأة والمحفوظة (مسودات فارغة حسب النوع)
      sub=3: الجلسات الجاهزة (بها ملفات مدرجة — للدعوة ومتابعة النصاب)
      sub=4: الجلسات مكتملة النصاب (للبدء) والمنعقدة حالياً (قيد التصويت)
      sub=5: ملفات وتقارير نتائج الجلسات واتخاذ القرار النهائي حسب النوع
      sub=6: الأرشيف (الجلسات المختتمة بالكامل والملغاة ومحاضرها)
    """
    sub_param = request.GET.get('sub', '1').strip()
    try:
        active_sub = int(sub_param)
        if active_sub < 1 or active_sub > 6:
            active_sub = 1
    except (ValueError, TypeError):
        active_sub = 1

    scope_filter = request.GET.get('scope', 'all').strip()

    # Sub 1: Incoming files
    incoming_data = collect_incoming_files(scope_filter=scope_filter if active_sub == 1 else None)
    all_incoming_data = (
        incoming_data if (active_sub != 1 or scope_filter == 'all')
        else collect_incoming_files(scope_filter=None)
    )

    # All meetings prefetched once cleanly
    all_meetings = list(
        CouncilMeeting.objects.select_related('chairperson_user', 'secretary_user').prefetch_related(
            'attendances__member',
            'agenda_items__evaluation_dossier__application__institution',
            'agenda_items__panel_proposal__application__institution',
            'agenda_items__registry_grievance__institution',
            'agenda_items__complaint__institution',
            'agenda_items__policy',
            'agenda_items__standard_version',
            'agenda_items__improvement_plan__decision__application__institution',
            'ballots',
        ).order_by('-created_at')[:80]
    )

    saved_draft_meetings = []      # Sub 2: DRAFT (empty saved meetings)
    ready_meetings = []            # Sub 3: UNDER_PREPARATION or INVITATIONS_SENT (quorum NOT yet met)
    quorum_met_meetings = []       # Sub 4a: INVITATIONS_SENT + quorum_met == True (ready to start!)
    in_session_meetings = []       # Sub 4b: IN_SESSION (live voting!)
    archived_meetings = []         # Sub 6: CANCELLED or CONCLUDED where all items are decided

    # Sub 5: Session Results awaiting Final Decision
    results_data = collect_session_results_for_decision(
        scope_filter=scope_filter if active_sub == 5 else None,
        include_decided=False,
    )
    fully_decided_ids = results_data['fully_decided_meeting_ids']

    for m in all_meetings:
        items_list = list(m.agenda_items.all())
        confirmed_c = m.confirmed_attendance_count()
        quorum_req = m.effective_quorum_required()
        quorum_ok = m.is_quorum_met()
        invited_voting_c = sum(
            1 for a in m.attendances.all()
            if a.attendee_category == CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER
        )
        apologized_c = sum(
            1 for a in m.attendances.all()
            if a.status == CouncilMeetingAttendance.RSVPStatus.APOLOGIZED
        )

        # Live voting progress for IN_SESSION meetings (anonymized count only!)
        live_vote_progress = []
        if m.status == CouncilMeeting.MeetingStatus.IN_SESSION:
            for b in m.ballots.all():
                if b.status == CouncilBallot.BallotStatus.OPEN:
                    voted_c = CouncilBallotVoterRecord.objects.filter(ballot=b).count()
                    elig_c = b.eligible_voters_count_live()
                    live_vote_progress.append({
                        'title': b.title,
                        'voted': voted_c,
                        'eligible': elig_c,
                        'pct': int(round((voted_c / elig_c) * 100)) if elig_c > 0 else 0,
                    })
            for ag in items_list:
                if ag.panel_proposal_id:
                    pa = build_panel_proposal_vote_analytics(ag.panel_proposal, meeting=m)
                    if pa:
                        elig_c = pa['eligible_voters_count']
                        voted_c = pa['unique_voters_count']
                        live_vote_progress.append({
                            'title': f"تصويت مرشحي الفريق ({ag.panel_proposal.proposal_number}) — {ag.title}",
                            'voted': voted_c,
                            'eligible': elig_c,
                            'pct': int(round((voted_c / elig_c) * 100)) if elig_c > 0 else 0,
                        })

        # Compatible incoming files for Sub 2 & Sub 3 "Add File" modal
        compatible_incoming = [
            it for it in all_incoming_data['items']
            if it['can_docket'] and m.accepts_file_scope(it['scope'])
        ]

        entry = {
            'meeting': m,
            'scope_meta': SCOPE_META.get(m.session_scope, SCOPE_META[CouncilMeeting.SessionScope.MIXED]),
            'items': items_list,
            'agenda_count': len(items_list),
            'confirmed_count': confirmed_c,
            'quorum_required': quorum_req,
            'quorum_met': quorum_ok,
            'invited_count': invited_voting_c,
            'apologized_count': apologized_c,
            'compatible_incoming': compatible_incoming,
            'live_vote_progress': live_vote_progress,
            'board_members_coi': (
                get_board_members_with_coi_hints(m)
                if m.status in [CouncilMeeting.MeetingStatus.UNDER_PREPARATION, CouncilMeeting.MeetingStatus.INVITATIONS_SENT]
                else []
            ),
        }

        if m.status == CouncilMeeting.MeetingStatus.DRAFT and len(items_list) == 0:
            saved_draft_meetings.append(entry)
        elif m.status in [CouncilMeeting.MeetingStatus.DRAFT, CouncilMeeting.MeetingStatus.UNDER_PREPARATION]:
            ready_meetings.append(entry)
        elif m.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT:
            if quorum_ok and len(items_list) > 0:
                quorum_met_meetings.append(entry)
            else:
                ready_meetings.append(entry)
        elif m.status == CouncilMeeting.MeetingStatus.IN_SESSION:
            in_session_meetings.append(entry)
        elif m.status == CouncilMeeting.MeetingStatus.CANCELLED or m.pk in fully_decided_ids:
            archived_meetings.append(entry)

    # All meetings eligible to receive files from Sub 1 (Sub 2 drafts + Sub 3 ready meetings)
    docketable_meetings = [e['meeting'] for e in (saved_draft_meetings + ready_meetings)]

    # Apply scope filter to Sub 2 if active
    saved_draft_filtered = (
        [e for e in saved_draft_meetings if e['meeting'].session_scope == scope_filter]
        if (active_sub == 2 and scope_filter and scope_filter != 'all')
        else saved_draft_meetings
    )

    available_secretaries = list(
        User.objects.filter(
            role__in=[User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('role', 'first_name', 'username')
    )

    sub_tabs = [
        {
            'num': 1,
            'title': '1. الملفات الواصلة للتصويت',
            'icon': 'fa-inbox',
            'badge': incoming_data['total'],
            'badge_cls': 'bg-danger' if incoming_data['total'] > 0 else 'bg-secondary',
        },
        {
            'num': 2,
            'title': '2. الجلسات المحفوظة (مسودات)',
            'icon': 'fa-folder-plus',
            'badge': len(saved_draft_meetings),
            'badge_cls': 'bg-primary' if saved_draft_meetings else 'bg-secondary',
        },
        {
            'num': 3,
            'title': '3. الجلسات الجاهزة (للدعوة)',
            'icon': 'fa-paper-plane',
            'badge': len(ready_meetings),
            'badge_cls': 'bg-info text-dark' if ready_meetings else 'bg-secondary',
        },
        {
            'num': 4,
            'title': '4. مكتملة النصاب والمنعقدة',
            'icon': 'fa-gavel',
            'badge': len(quorum_met_meetings) + len(in_session_meetings),
            'badge_cls': 'bg-success' if (quorum_met_meetings or in_session_meetings) else 'bg-secondary',
        },
        {
            'num': 5,
            'title': '5. تقارير النتائج والقرار النهائي',
            'icon': 'fa-stamp',
            'badge': results_data['total_pending'],
            'badge_cls': 'bg-warning text-dark' if results_data['total_pending'] > 0 else 'bg-secondary',
        },
        {
            'num': 6,
            'title': '6. الأرشيف والمحاضر والملغاة',
            'icon': 'fa-box-archive',
            'badge': len(archived_meetings),
            'badge_cls': 'bg-dark',
        },
    ]

    return {
        'active_sub': active_sub,
        'scope_filter': scope_filter,
        'sub_tabs': sub_tabs,
        'scope_choices': CouncilMeeting.SessionScope.choices,
        'scope_meta': SCOPE_META,
        'meeting_type_choices': CouncilMeeting.MeetingType.choices,
        'suggested_meeting_number': _suggest_meeting_number(),
        'today_date': timezone.localdate(),
        'available_secretaries': available_secretaries,
        # Sub 1
        'incoming_items': incoming_data['items'],
        'incoming_counts_by_scope': incoming_data['counts_by_scope'],
        'incoming_total': incoming_data['total'],
        'docketable_meetings': docketable_meetings,
        # Sub 2
        'saved_draft_meetings': saved_draft_filtered,
        'saved_draft_total': len(saved_draft_meetings),
        # Sub 3
        'ready_meetings': ready_meetings,
        # Sub 4
        'quorum_met_meetings': quorum_met_meetings,
        'in_session_meetings': in_session_meetings,
        # Sub 5
        'result_rows': results_data['rows'],
        'result_counts_by_scope': results_data['counts_by_scope'],
        'result_pending_total': results_data['total_pending'],
        # Sub 6
        'archived_meetings': archived_meetings,
        # Action choices for Sub 5 final decisions
        'opening_board_rec_choices': OpeningRequest.BoardRecommendation.choices,
        'accreditation_tiers': AccreditationTier.choices,
        'complaint_outcomes': InstitutionComplaint.CouncilOutcome.choices,
        'cycle_outcomes': ImprovementSurveillanceCycle.FinalOutcome.choices,
        'pipeline_total_pending': (
            incoming_data['total']
            + len(quorum_met_meetings)
            + len(in_session_meetings)
            + results_data['total_pending']
        ),
    }
