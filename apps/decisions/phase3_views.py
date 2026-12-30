"""
Phase 3 Strict Council Governance & Decision Cycle Views (المرحلة الثالثة)
==========================================================================
Strict stakeholder chain:
1. DG_EVALUATION ONLY -> sends Final External Evaluation Report -> notifies COUNCIL_SECRETARY_GENERAL ONLY.
2. DG_ACCREDITATION ONLY -> sends Application Report (with signatures & cost) + Self-Study & Evidences (modified or original) ->
   sends TWO SEPARATE NOTIFICATIONS to COUNCIL_SECRETARY_GENERAL ONLY.
3. COUNCIL_SECRETARY_GENERAL ONLY -> reviews all reports + financial clearance -> compiles unified CouncilEvaluationDossier ->
   sends Comprehensive Evaluation Dossier -> notifies COUNCIL_CHAIRMAN ONLY.
4. COUNCIL_CHAIRMAN ONLY -> reviews Comprehensive Dossier -> creates CouncilMeeting embedding the full Dossier
   (plus optional Grievances or other reports requiring voting) -> meeting preserves the embedded Dossier.
5. COUNCIL_CHAIRMAN ONLY -> selects meeting -> invites selected Board Members -> notifies each invited Member ONLY.
6. Invited Board Members ONLY -> open meeting, review embedded Comprehensive Dossier, accept invitation ->
   notifies COUNCIL_CHAIRMAN ONLY on each acceptance until quorum is reached.
7. COUNCIL_CHAIRMAN ONLY -> starts session (STRICTLY blocked until quorum is met) -> opens ballots ->
   notifies all invited/confirmed Board Members that session has started.
8. Invited/Confirmed Board Members ONLY -> cast votes while session is IN_SESSION ->
   COUNCIL_CHAIRMAN ONLY ends session & tallies results.
9. COUNCIL_CHAIRMAN ONLY -> reviews voting results -> issues official Final AccreditationDecision (+ Digital Certificate) ->
   notifies University & Secretary General.
"""
import hashlib
import uuid
from datetime import timedelta
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.http import HttpResponseForbidden

from apps.accounts.models import User, record_audit_log, send_notification
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    FinalExternalEvaluationReport,
    GrievanceAppeal,
)
from apps.accreditation.phase1_views import _dedupe_users, get_university_decision_trio
from .models import (
    CouncilMeeting,
    CouncilMeetingAttendance,
    CouncilAgendaItem,
    CouncilMeetingAttachment,
    CouncilBallot,
    CouncilBallotVoterRecord,
    CouncilSecretVote,
    AccreditationTier,
    AccreditationDecision,
    AccreditationCertificate,
    CouncilEvaluationDossier,
)


# ==============================================================================
# 1. STRICT ROLE & RECIPIENT HELPERS
# ==============================================================================

def get_secgen_users():
    return _dedupe_users(
        User.objects.filter(
            role=User.Roles.COUNCIL_SECRETARY_GENERAL,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def get_chairman_users():
    return _dedupe_users(
        User.objects.filter(
            role=User.Roles.COUNCIL_CHAIRMAN,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def is_dg_evaluation(user):
    """تم دمج مهام التقييم والمراجعة الخارجية ضمن مدير عام الاعتماد والترخيص."""
    return bool(user and user.is_authenticated and user.role == User.Roles.DG_ACCREDITATION)


def is_dg_accreditation(user):
    return bool(user and user.is_authenticated and user.role == User.Roles.DG_ACCREDITATION)


def is_secgen(user):
    return bool(user and user.is_authenticated and user.role == User.Roles.COUNCIL_SECRETARY_GENERAL)


def is_chairman(user):
    return bool(
        user and user.is_authenticated and (
            user.role == User.Roles.COUNCIL_CHAIRMAN or user.is_superuser
        )
    )


def _get_or_create_dossier(application):
    dossier = getattr(application, 'council_dossier', None)
    if dossier:
        return dossier
    count = CouncilEvaluationDossier.objects.count() + 1
    dossier_num = f"DOSS-2026-{count:04d}"
    while CouncilEvaluationDossier.objects.filter(dossier_number=dossier_num).exists():
        count += 1
        dossier_num = f"DOSS-2026-{count:04d}"
    return CouncilEvaluationDossier.objects.create(
        application=application,
        dossier_number=dossier_num,
        title=f"ملف التقييم الجامع — {application.institution.name} ({application.application_number})",
    )


# ==============================================================================
# 2. STEP 3.1: DG EVALUATION SENDS FINAL EXTERNAL REPORT -> SECRETARY GENERAL ONLY
# ==============================================================================

@login_required
def dg_eval_send_final_to_secgen(request, app_pk):
    """
    ONLY DG_EVALUATION sends the Final External Evaluation Report to COUNCIL_SECRETARY_GENERAL.
    Notifies EXCLUSIVELY COUNCIL_SECRETARY_GENERAL ONLY.
    """
    if not is_dg_evaluation(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إرسال التقرير النهائي للتقييم الخارجي والملف الجامع مخصص حصراً لمدير عام الاعتماد والترخيص."
        )

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=app_pk,
    )
    final_report = getattr(application, 'final_evaluation_report', None)
    if not final_report:
        messages.error(request, "لا يوجد تقرير نهائي للتقييم الخارجي مستلم من رئيس الفريق لهذا الطلب بعد.")
        return redirect('accreditation:final_external_report_detail', pk=app_pk)

    if request.method == 'POST':
        notes = request.POST.get('dg_eval_notes', '').strip()
        with transaction.atomic():
            dossier = _get_or_create_dossier(application)
            dossier.dg_eval_sent = True
            dossier.dg_eval_sent_by = request.user
            dossier.dg_eval_sent_at = timezone.now()
            dossier.dg_eval_notes = notes
            if dossier.dg_acc_sent and dossier.status == CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS:
                dossier.status = CouncilEvaluationDossier.DossierStatus.READY_FOR_COMPILATION
            dossier.save()

            final_report.workflow_stage = FinalExternalEvaluationReport.WorkflowStep.REGISTERED_AND_REFERRED
            final_report.registered_by_dg_at = timezone.now()
            final_report.save(update_fields=['workflow_stage', 'registered_by_dg_at'])

            record_audit_log(
                user=request.user,
                action='PHASE3_DG_EVAL_SENT_TO_SECGEN',
                target_model='CouncilEvaluationDossier',
                target_id=dossier.pk,
                details=f"إرسال التقرير النهائي للتقييم الخارجي للطلب ({application.application_number}) إلى أمين عام المجلس.",
                request=request,
            )

            # STRICT NOTIFICATION: EXCLUSIVELY to COUNCIL_SECRETARY_GENERAL ONLY
            for sg in get_secgen_users():
                send_notification(
                    user=sg,
                    title=f"تقرير التقييم الخارجي النهائي من مدير عام التقييم ({application.application_number})",
                    message=(
                        f"أرسل مدير عام التقييم والمراجعة الخارجية التقرير النهائي للتقييم الخارجي "
                        f"لمؤسسة ({application.institution.name}) رقم ({application.application_number}). "
                        f"اضغط للاطلاع وتجميع ملف التقييم الجامع."
                    ),
                    url=f"/decisions/phase3/dossier/{application.pk}/",
                )

        messages.success(request, "تم إرسال التقرير النهائي للتقييم الخارجي بنجاح إلى أمين عام الأمانة الفنية.")

    return redirect('decisions:phase3_dossier_detail', app_pk=app_pk)


# ==============================================================================
# 3. STEP 3.2: DG ACCREDITATION SENDS APP REPORT + SSR & EVIDENCES -> SECGEN (2 NOTIFS)
# ==============================================================================

@login_required
def dg_acc_send_reports_to_secgen(request, app_pk):
    """
    ONLY DG_ACCREDITATION sends BOTH:
    (1) Official Application Report (with signatures & cost)
    (2) Self-Study Report & Evidences (modified or original)
    to COUNCIL_SECRETARY_GENERAL, dispatching TWO SEPARATE NOTIFICATIONS EXCLUSIVELY to COUNCIL_SECRETARY_GENERAL.
    """
    if not is_dg_accreditation(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إرسال تقرير الطلب والتقييم الذاتي والشواهد إلى أمين عام المجلس مخصص حصراً لمدير عام الاعتماد والتراخيص."
        )

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=app_pk,
    )

    if request.method == 'POST':
        notes = request.POST.get('dg_acc_notes', '').strip()
        with transaction.atomic():
            dossier = _get_or_create_dossier(application)
            dossier.dg_acc_sent = True
            dossier.dg_acc_sent_by = request.user
            dossier.dg_acc_sent_at = timezone.now()
            dossier.dg_acc_notes = notes
            if dossier.dg_eval_sent and dossier.status == CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS:
                dossier.status = CouncilEvaluationDossier.DossierStatus.READY_FOR_COMPILATION
            dossier.save()

            record_audit_log(
                user=request.user,
                action='PHASE3_DG_ACC_SENT_TO_SECGEN',
                target_model='CouncilEvaluationDossier',
                target_id=dossier.pk,
                details=f"إرسال تقرير الطلب (بالتوقيعات والتكلفة) والتقييم الذاتي والشواهد للطلب ({application.application_number}) إلى أمين عام المجلس.",
                request=request,
            )

            # STRICT NOTIFICATIONS: TWO SEPARATE NOTIFICATIONS EXCLUSIVELY to COUNCIL_SECRETARY_GENERAL ONLY
            for sg in get_secgen_users():
                # Notification 1: Application Report (with Signatures & Cost)
                send_notification(
                    user=sg,
                    title=f"تقرير طلب الاعتماد (التوقيعات والتكلفة) من مدير عام الاعتماد ({application.application_number})",
                    message=(
                        f"أرسل مدير عام الاعتماد والتراخيص تقرير طلب الاعتماد الرسمي بالتوقيعات والتكلفة "
                        f"لمؤسسة ({application.institution.name}) رقم ({application.application_number})."
                    ),
                    url=f"/accreditation/{application.pk}/report/",
                )
                # Notification 2: Self-Study Report & Evidences (Modified or Original)
                send_notification(
                    user=sg,
                    title=f"تقرير التقييم الذاتي والأدلة والشواهد من مدير عام الاعتماد ({application.application_number})",
                    message=(
                        f"أرسل مدير عام الاعتماد والتراخيص ملف التقييم الذاتي والأدلة والشواهد "
                        f"({application.evidences.count()} شاهد — أحدث نسخة) لمؤسسة ({application.institution.name}) "
                        f"رقم ({application.application_number}) لتجميعه ضمن ملف التقييم الجامع."
                    ),
                    url=f"/accreditation/{application.pk}/self-study/report/",
                )

        messages.success(
            request,
            "تم إرسال تقرير طلب الاعتماد وتقرير التقييم الذاتي والشواهد (إشعاران منفصلان) بنجاح إلى أمين عام المجلس."
        )

    return redirect('decisions:phase3_dossier_detail', app_pk=app_pk)


# ==============================================================================
# 4. STEP 3.3: COMPREHENSIVE DOSSIER VIEW & SECRETARY GENERAL COMPILATION -> CHAIRMAN
# ==============================================================================

def _can_view_phase3_dossier(user, application, dossier):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.role in [
        User.Roles.ADMIN,
        User.Roles.DG_ACCREDITATION,
        User.Roles.DG_ACCREDITATION,
        User.Roles.COUNCIL_SECRETARY,
        User.Roles.COUNCIL_SECRETARY_GENERAL,
        User.Roles.COUNCIL_CHAIRMAN,
        User.Roles.COUNCIL_VICE_CHAIRMAN,
    ]:
        return True
    # Invited Board Members may view ONLY when the dossier is docketed in a meeting they are invited to!
    if dossier and dossier.docketed_meeting_id:
        return CouncilMeetingAttendance.objects.filter(
            meeting_id=dossier.docketed_meeting_id,
            member=user,
        ).exists()
    return False


@login_required
def phase3_dossier_detail(request, app_pk):
    """
    Unified Comprehensive Evaluation Dossier View (ملف التقييم الجامع) showing all 4 bundled reports:
    1. Application Report (Signatures + Cost)
    2. Self-Study Report & Evidences (Latest version)
    3. Final External Evaluation Report
    4. Financial Clearance Notice / Invoice
    With strict role-conditioned action controls for DG Eval, DG Acc, Secretary General, and Council Chairman.
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college',
            'dean_endorsed_by', 'president_endorsed_by', 'finance_estimated_by', 'reviewed_by',
        ),
        pk=app_pk,
    )
    dossier = CouncilEvaluationDossier.objects.filter(application=application).first()

    if not _can_view_phase3_dossier(request.user, application, dossier):
        return HttpResponseForbidden(
            "غير مصرح لك بالاطلاع على ملف التقييم الجامع في هذه المرحلة؛ الصلاحية محصورة بالمستهدفين المعنيين فقط."
        )
    if not dossier:
        dossier = _get_or_create_dossier(application)

    final_report = getattr(application, 'final_evaluation_report', None)
    ssr = getattr(application, 'self_study_report', None)
    latest_invoice = dossier.latest_invoice
    evidences_count = application.evidences.count()
    submitted_tasks = application.reviewer_tasks.select_related('assigned_to', 'standard_category').all()

    from apps.accreditation.views import _is_rebuilt_6phase_application
    from apps.accreditation.caqa_phase6_views import _get_six_dossier_components
    is_rebuilt_app = _is_rebuilt_6phase_application(application)
    seven_components = _get_six_dossier_components(application)
    tech_review_committee = getattr(application, 'technical_report_review', None)
    desk_report = getattr(application, 'reviewer_desk_report', None)
    prelim_team = getattr(application, 'preliminary_desk_team', None)
    agreement = getattr(application, 'agreement', None)
    latest_readiness = application.initial_readiness_checks.filter(is_draft=False).order_by('-checked_at').first()

    can_dg_eval_send = (not is_rebuilt_app) and is_dg_evaluation(request.user) and bool(final_report) and not dossier.dg_eval_sent
    can_dg_acc_send = (not is_rebuilt_app) and is_dg_accreditation(request.user) and not dossier.dg_acc_sent
    can_secgen_compile = (
        (not is_rebuilt_app) and
        is_secgen(request.user) and
        dossier.is_ready_for_secgen_compilation and
        dossier.status in [
            CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS,
            CouncilEvaluationDossier.DossierStatus.READY_FOR_COMPILATION,
        ]
    )
    can_chairman_create_meeting = (
        is_chairman(request.user) and
        dossier.status == CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
    )

    return render(request, 'decisions/phase3_dossier_detail.html', {
        'app': application,
        'dossier': dossier,
        'is_rebuilt_app': is_rebuilt_app,
        'seven_components': seven_components,
        'agreement': agreement,
        'latest_readiness': latest_readiness,
        'prelim_team': prelim_team,
        'desk_report': desk_report,
        'tech_review_committee': tech_review_committee,
        'final_report': final_report,
        'ssr': ssr,
        'latest_invoice': latest_invoice,
        'evidences_count': evidences_count,
        'submitted_tasks': submitted_tasks,
        'can_dg_eval_send': can_dg_eval_send,
        'can_dg_acc_send': can_dg_acc_send,
        'can_secgen_compile': can_secgen_compile,
        'can_chairman_create_meeting': can_chairman_create_meeting,
    })


@login_required
def secgen_compile_and_send_dossier(request, app_pk):
    """
    ONLY COUNCIL_SECRETARY_GENERAL compiles the unified CouncilEvaluationDossier
    (requiring BOTH DG Evaluation and DG Accreditation submissions + financial clearance summary)
    and sends it EXCLUSIVELY to COUNCIL_CHAIRMAN ONLY.
    """
    if not is_secgen(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: تجميع ملف التقييم الجامع وإرساله إلى رئيس مجلس الاعتماد مخصص حصراً لأمين عام المجلس."
        )

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=app_pk)
    dossier = _get_or_create_dossier(application)

    # GS-1: Terminal & Post-Docketing Lock — never roll back docketed or decided dossiers/applications
    if dossier.status in [
        CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
        CouncilEvaluationDossier.DossierStatus.DECIDED,
    ] or application.status in [
        ApplicationStatus.FULL_ACCREDITATION,
        ApplicationStatus.CONDITIONAL_ACCREDITATION,
        ApplicationStatus.DENIED,
        ApplicationStatus.REJECTED,
    ]:
        return HttpResponseForbidden("ملف التقييم الجامع مدرج مسبقاً في جلسة مجلس الإدارة أو صدر بشأنه قرار نهائي ولا يمكن إعادة تجميعه.")

    if not dossier.is_ready_for_secgen_compilation:
        messages.error(
            request,
            "لا يمكن تجميع الملف الجامع قبل استلام تقارير كلٍ من مدير عام التقييم والمراجعة الخارجية ومدير عام الاعتماد والتراخيص."
        )
        return redirect('decisions:phase3_dossier_detail', app_pk=app_pk)

    if request.method == 'POST':
        memo = request.POST.get('secgen_executive_memo', '').strip()
        inv = dossier.latest_invoice
        fin_summary = request.POST.get('financial_clearance_summary', '').strip()
        if not fin_summary:
            if inv:
                fin_summary = (
                    f"المطالبة رقم ({inv.invoice_number}) بمبلغ ({inv.total_amount:,.2f}) — "
                    f"الحالة: {inv.get_status_display()} | رقم السند: {inv.payment_reference or 'مسجل'}"
                )
            else:
                fin_summary = "تم التحقق من الموقف المالي والإخلاء المالي."

        with transaction.atomic():
            dossier.compiled_by = request.user
            dossier.compiled_at = timezone.now()
            dossier.sent_to_chairman_at = timezone.now()
            dossier.secgen_executive_memo = memo or f"نرفع لمعالي رئيس مجلس الاعتماد ملف التقييم الجامع المكتمل لـ ({application.institution.name}) للعرض والتصويت."
            dossier.financial_clearance_summary = fin_summary
            dossier.application_report_included = True
            dossier.self_study_included = True
            dossier.final_external_report_included = True
            dossier.financial_clearance_included = True
            dossier.status = CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
            dossier.save()

            application.status = ApplicationStatus.IN_COUNCIL_REVIEW
            application.current_stage = StageChoices.STAGE_6
            application.save(update_fields=['status', 'current_stage'])

            record_audit_log(
                user=request.user,
                action='PHASE3_SECGEN_COMPILED_AND_SENT_DOSSIER',
                target_model='CouncilEvaluationDossier',
                target_id=dossier.pk,
                details=f"تجميع ملف التقييم الجامع ({dossier.dossier_number}) وإرساله إلى رئيس مجلس الاعتماد.",
                request=request,
            )

            # STRICT NOTIFICATION: EXCLUSIVELY to COUNCIL_CHAIRMAN ONLY
            for chair in get_chairman_users():
                send_notification(
                    user=chair,
                    title=f"وصول ملف التقييم الجامع من أمين عام المجلس — {application.institution.name}",
                    message=(
                        f"أعدّ وأرسل أمين عام المجلس ملف التقييم الجامع رقم ({dossier.dossier_number}) "
                        f"لـ ({application.institution.name}) رقم ({application.application_number}) "
                        f"شاملاً: تقرير الطلب بالتوقيعات والتكلفة، التقييم الذاتي والشواهد، التقرير النهائي للتقييم الخارجي، "
                        f"وإشعار الإخلاء المالي. اضغط للاطلاع وإنشاء جلسة وإدراج الملف فيها."
                    ),
                    url=f"/decisions/phase3/dossier/{application.pk}/",
                )

        messages.success(
            request,
            f"تم تجميع ملف التقييم الجامع ({dossier.dossier_number}) وإرساله مع إشعار رسمي إلى رئيس مجلس الاعتماد بنجاح."
        )

    if request.POST.get('from_hub'):
        return redirect('/accreditation/secgen-hub/?section=1')
    return redirect('decisions:phase3_dossier_detail', app_pk=app_pk)


# ==============================================================================
# 5. STEP 3.4: CHAIRMAN CREATES SESSION & DOCKETS COMPREHENSIVE DOSSIER (+ EXTRAS)
# ==============================================================================

@login_required
def chairman_create_meeting_with_dossier(request):
    """
    ONLY COUNCIL_CHAIRMAN creates a CouncilMeeting, defines session details & statutory quorum (>= 2 or dynamic majority),
    and embeds one or more Comprehensive Evaluation Dossiers, External Panel Proposals (Phase 3),
    Official Complaints (pp. 64–65), Opening Requests, Registry Grievances (with Financial Clearance Gate),
    Council Policies, 6-Stage Improvement Cycles, or Extra Reports requiring Board voting.
    Enforces strict state & un-docketed guards (prevents IDOR/re-docketing) and non-empty agenda rule.
    """
    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إنشاء جلسات مجلس الإدارة وإدراج ملفات التقييم الجامعة فيها مخصص حصراً لرئيس مجلس الاعتماد."
        )

    from apps.institutions.models import OpeningRequest
    from apps.grievances.models import (
        GrievanceAppeal as RegistryGrievanceAppeal,
        InstitutionComplaint,
    )
    from apps.grievances.services import transition_grievance_status
    from apps.accreditation.models import ExternalPanelProposal
    from apps.surveillance.models import ImprovementSurveillanceCycle
    from .models import CouncilPolicy

    available_dossiers = CouncilEvaluationDossier.objects.filter(
        status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
        docketed_meeting__isnull=True,
    ).select_related(
        'application__institution',
        'application__program',
        'application__technical_report_review__chair_member',
    ).order_by('-sent_to_chairman_at', '-updated_at')

    available_panel_proposals = ExternalPanelProposal.objects.filter(
        status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
        council_meeting__isnull=True,
    ).select_related('application__institution', 'proposed_by').prefetch_related('proposed_members').order_by('-proposed_at')

    available_complaints = InstitutionComplaint.objects.filter(
        status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
        docketed_meeting__isnull=True,
    ).select_related('institution', 'program', 'investigation_chair').order_by('council_decision_deadline', '-submitted_at')

    from apps.institutions.establishment_2023_engine import compute_program_establishment_2023_summary
    available_openings_qs = OpeningRequest.objects.filter(
        stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
        docketed_meeting__isnull=True,
    ).select_related(
        'institution', 'target_college', 'dg_technical_reviewed_by', 'committee_chair'
    ).order_by('-dg_technical_reviewed_at', '-updated_at')
    available_openings = []
    for _op in available_openings_qs:
        _op.eval_2023 = compute_program_establishment_2023_summary(_op, persist=False)
        available_openings.append(_op)

    available_registry_grievances = RegistryGrievanceAppeal.objects.filter(
        status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
        docketed_meeting__isnull=True,
    ).select_related(
        'institution',
        'decision__application',
        'committee__chairperson',
        'committee__legal_signed_by',
        'finance_cleared_by',
    ).order_by('-updated_at')

    active_meeting_statuses = [
        CouncilMeeting.MeetingStatus.DRAFT,
        CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
        CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
        CouncilMeeting.MeetingStatus.IN_SESSION,
    ]
    available_policies = CouncilPolicy.objects.filter(
        status__in=[
            CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
            CouncilPolicy.RatificationStatus.LEGAL_CLEARED,
        ]
    ).exclude(
        agenda_items__meeting__status__in=active_meeting_statuses
    ).distinct().order_by('-updated_at')[:20]

    available_surv_cycles = ImprovementSurveillanceCycle.objects.filter(
        current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING,
        docketed_meeting__isnull=True,
    ).select_related('decision__application__institution', 'decision__application__program').order_by('-updated_at')

    available_secretaries = User.objects.filter(
        role__in=[User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).order_by('role', 'first_name', 'username')

    today_date = timezone.localdate()
    suggested_num = f"جلسة-{today_date.year}-{CouncilMeeting.objects.count() + 1:02d}"
    while CouncilMeeting.objects.filter(meeting_number=suggested_num).exists():
        suggested_num = f"جلسة-{today_date.year}-{CouncilMeeting.objects.count() + 1:02d}-{uuid.uuid4().hex[:3].upper()}"

    preselected_dossier_id = request.GET.get('dossier_id', '')
    preselected_opening_id = request.GET.get('opening_id', '')
    preselected_registry_grievance_id = request.GET.get('registry_grievance_id', '')
    preselected_proposal_id = request.GET.get('proposal_id', '')
    preselected_complaint_id = request.GET.get('complaint_id', '')

    base_ctx = {
        'available_dossiers': available_dossiers,
        'available_panel_proposals': available_panel_proposals,
        'available_complaints': available_complaints,
        'available_openings': available_openings,
        'available_registry_grievances': available_registry_grievances,
        'available_policies': available_policies,
        'available_surv_cycles': available_surv_cycles,
        'available_secretaries': available_secretaries,
        'suggested_meeting_number': suggested_num,
        'today_date': today_date,
        'preselected_dossier_id': preselected_dossier_id,
        'preselected_opening_id': preselected_opening_id,
        'preselected_registry_grievance_id': preselected_registry_grievance_id,
        'preselected_proposal_id': preselected_proposal_id,
        'preselected_complaint_id': preselected_complaint_id,
    }

    if request.method == 'POST':
        meeting_number = request.POST.get('meeting_number', '').strip() or suggested_num
        meeting_type = request.POST.get('meeting_type', CouncilMeeting.MeetingType.ORDINARY)
        if meeting_type not in dict(CouncilMeeting.MeetingType.choices):
            meeting_type = CouncilMeeting.MeetingType.ORDINARY
        meeting_date = request.POST.get('meeting_date') or today_date
        meeting_time = request.POST.get('meeting_time') or None
        location = request.POST.get('location', '').strip() or 'مقر مجلس الاعتماد الأكاديمي - صنعاء'
        meeting_link = request.POST.get('meeting_link', '').strip()
        secretary_user_id = request.POST.get('secretary_user_id', '').strip()
        use_dynamic_quorum = request.POST.get('use_dynamic_quorum') == '1'
        quorum_str = request.POST.get('quorum_required', '3').strip()
        agenda_text = request.POST.get('meeting_agenda', '').strip() or 'مناقشة والتصويت على ملفات التقييم والفرق والشكاوى والتظلمات وطلبات الافتتاح المدرجة.'
        dossier_ids = request.POST.getlist('dossier_ids')
        panel_proposal_ids = request.POST.getlist('panel_proposal_ids')
        complaint_ids = request.POST.getlist('complaint_ids')
        opening_ids = request.POST.getlist('opening_ids')
        registry_grievance_ids = request.POST.getlist('registry_grievance_ids')
        policy_ids = request.POST.getlist('policy_ids')
        surv_cycle_ids = request.POST.getlist('surv_cycle_ids')
        extra_title = request.POST.get('extra_item_title', '').strip()
        extra_desc = request.POST.get('extra_item_description', '').strip()
        extra_file = request.FILES.get('extra_item_attachment')

        # 1) منع تكرار رقم الجلسة
        if CouncilMeeting.objects.filter(meeting_number=meeting_number).exists():
            messages.error(request, f"رقم الجلسة ({meeting_number}) مستخدم مسبقاً؛ يرجى اختيار رقم جلسة فريد.")
            return render(request, 'decisions/phase3_meeting_create.html', base_ctx)

        # 2) منع إنشاء جلسة فارغة بلا أي بند أو ملف
        has_any_item = any([
            dossier_ids, panel_proposal_ids, complaint_ids, opening_ids,
            registry_grievance_ids, policy_ids, surv_cycle_ids, extra_title,
        ])
        if not has_any_item:
            messages.error(
                request,
                "لا يمكن إنشاء جلسة فارغة بدون أي ملف أو بند! يرجى تحديد ملف واحد على الأقل (ملف تقييم جامع، مقترح فريق، شكوى، طلب افتتاح، تظلم، لائحة، دورة تحسين، أو بند إضافي)."
            )
            return render(request, 'decisions/phase3_meeting_create.html', base_ctx)

        # 3) ضابط النصاب القانوني الصارم (المادة 6): لا يقل النصاب الثابت عن عضوين (حتى لا ينفرد الرئيس بالجلسة وحده)
        try:
            quorum_val = int(quorum_str)
        except ValueError:
            quorum_val = 3
        if not use_dynamic_quorum and quorum_val < 2:
            messages.error(
                request,
                "مخالفة للنصاب القانوني (المادة 6): لا يجوز أن يقل النصاب المطلوب لانعقاد الجلسة عن عضوين (2) على الأقل، أو تفعيل خيار النصاب الديناميكي (50% + 1)."
            )
            return render(request, 'decisions/phase3_meeting_create.html', base_ctx)
        quorum_val = max(2, quorum_val)

        # 4) التحقق الصارم من بوابة الإخلاء المالي للتظلمات الرسمية
        selected_reg_grievances = []
        if registry_grievance_ids:
            selected_reg_grievances = list(
                RegistryGrievanceAppeal.objects.filter(
                    pk__in=registry_grievance_ids,
                    status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
                    docketed_meeting__isnull=True,
                ).select_related('institution', 'decision__application', 'committee', 'finance_cleared_by')
            )
            uncleared = [
                g for g in selected_reg_grievances
                if g.finance_clearance_status != RegistryGrievanceAppeal.FinanceClearanceStatus.CLEARED
            ]
            if uncleared:
                nums = '، '.join(g.grievance_number for g in uncleared)
                messages.error(
                    request,
                    f"لا يمكن إدراج التظلم ({nums}) في جلسة التصويت قبل صدور سند الإخلاء المالي المعتمد من مدير عام الشؤون المالية."
                )
                return render(request, 'decisions/phase3_meeting_create.html', base_ctx)

        secretary_user = None
        if secretary_user_id:
            secretary_user = available_secretaries.filter(pk=secretary_user_id).first()

        with transaction.atomic():
            meeting = CouncilMeeting.objects.create(
                meeting_number=meeting_number,
                meeting_type=meeting_type,
                meeting_date=meeting_date,
                meeting_time=meeting_time,
                location=location,
                meeting_link=meeting_link,
                status=CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
                chairperson_name=request.user.get_full_name() or request.user.username,
                chairperson_user=request.user,
                secretary_user=secretary_user,
                secretary_name=(secretary_user.get_full_name() or secretary_user.username) if secretary_user else '',
                quorum_required=quorum_val,
                use_dynamic_quorum=use_dynamic_quorum,
                meeting_agenda=agenda_text,
            )

            # CB-3: Automatically enroll presiding Chairman in attendance so Chairman counts toward quorum & can vote
            CouncilMeetingAttendance.objects.get_or_create(
                meeting=meeting,
                member=request.user,
                defaults={
                    'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                    'status': CouncilMeetingAttendance.RSVPStatus.ATTENDED,
                    'is_currently_present': True,
                    'invitation_sent_at': timezone.now(),
                    'sent_by': request.user,
                    'created_by': request.user,
                },
            )
            if secretary_user and secretary_user.pk != request.user.pk:
                CouncilMeetingAttendance.objects.get_or_create(
                    meeting=meeting,
                    member=secretary_user,
                    defaults={
                        'attendee_category': CouncilMeetingAttendance.AttendeeCategory.INVITED_EXPERT,
                        'status': CouncilMeetingAttendance.RSVPStatus.CONFIRMED,
                        'is_currently_present': True,
                        'invitation_sent_at': timezone.now(),
                        'sent_by': request.user,
                        'created_by': request.user,
                        'remarks': 'أمين سر الجلسة (بدون حق تصويت — المادة 6)',
                    },
                )

            pos = 1
            # 1. Embed selected Comprehensive Evaluation Dossiers (STRICT state & un-docketed guard!)
            for did in dossier_ids:
                d_obj = CouncilEvaluationDossier.objects.select_related(
                    'application__institution', 'application__program'
                ).filter(
                    pk=did,
                    status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
                    docketed_meeting__isnull=True,
                ).first()
                if not d_obj:
                    continue
                app = d_obj.application
                cat = (
                    CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION
                    if app.is_institutional
                    else CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION
                )
                item = CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"البت والتصويت على ملف التقييم الجامع: {app.institution.name} ({app.application_number})",
                    item_category=cat,
                    referring_entity="أمين عام مجلس الاعتماد الأكاديمي / الإدارة العامة للاعتماد والترخيص",
                    presenter_name=d_obj.compiled_by.get_full_name() if d_obj.compiled_by else "أمين عام المجلس",
                    description=d_obj.secgen_executive_memo or d_obj.title,
                    initial_recommendation=(
                        app.final_evaluation_report.get_final_recommendation_display()
                        if hasattr(app, 'final_evaluation_report') else ''
                    ),
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    application=app,
                    evaluation_dossier=d_obj,
                )
                CouncilMeetingAttachment.objects.create(
                    meeting=meeting, agenda_item=item, uploaded_by=request.user,
                    title=f"ملف التقييم الجامع ذو الـ 6 مكونات ({d_obj.dossier_number}): الطلب + الاتفاقية + التقييم الذاتي والشواهد + الفحص الأولي (2024م) + المراجعة المكتبية + التقرير النهائي ومحضر اللجنة الفنية",
                    document_type='COMPREHENSIVE_EVALUATION_DOSSIER',
                )
                d_obj.status = CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING
                d_obj.docketed_meeting = meeting
                d_obj.save(update_fields=['status', 'docketed_meeting', 'updated_at'])

                if app.status == ApplicationStatus.COMPREHENSIVE_DOSSIER_READY:
                    app.status = ApplicationStatus.IN_COUNCIL_REVIEW
                    app.save(update_fields=['status', 'updated_at'])

                final_rep = getattr(app, 'final_evaluation_report', None)
                if final_rep:
                    final_rep.workflow_stage = FinalExternalEvaluationReport.WorkflowStep.PREPARED_FOR_COUNCIL
                    final_rep.docketed_for_council_at = timezone.now()
                    final_rep.save(update_fields=['workflow_stage', 'docketed_for_council_at'])
                pos += 1

            # 1a-bis. Embed External Panel Proposals (المرحلة 3: اعتماد فرق التقييم الخارجي)
            for ppid in panel_proposal_ids:
                prop = ExternalPanelProposal.objects.select_related('application__institution', 'proposed_by').filter(
                    pk=ppid,
                    status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
                    council_meeting__isnull=True,
                ).first()
                if not prop:
                    continue
                pp_item = CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"اعتماد مقترح فريق التقييم الخارجي ({prop.proposal_number}) — {prop.application.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.EXTERNAL_PANEL_APPROVAL,
                    referring_entity="مدير عام الاعتماد والترخيص (المرحلة 3)",
                    presenter_name=prop.proposed_by.get_full_name() if prop.proposed_by else "مدير عام الاعتماد والترخيص",
                    description=prop.proposal_rationale or f"مقترح تشكيل فريق المراجعين الخارجيين للطلب ({prop.application.application_number}).",
                    initial_recommendation="التصويت على اعتماد رئيس وأعضاء فريق التقييم الخارجي المقترح",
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
                pos += 1

            # 1a-ter. Embed Official Complaints Ready for Council Decision (ص64–65 — مهلة 60 يوماً + منع التكرار وربط FK)
            for cid in complaint_ids:
                comp = InstitutionComplaint.objects.select_related('institution', 'program', 'investigation_chair').filter(
                    pk=cid,
                    status=InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
                    docketed_meeting__isnull=True,
                ).first()
                if not comp:
                    continue
                CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"البت في الشكوى الرسمية ({comp.complaint_number}) ضد {comp.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.GRIEVANCE_APPEAL,
                    referring_entity="لجنة التحقيق في الشكاوى (برئاسة مدير عام الاعتماد والترخيص — ص65)",
                    presenter_name=comp.investigation_chair.get_full_name() if comp.investigation_chair else "رئيس لجنة التحقيق",
                    description=f"موضوع الشكوى: {comp.subject} | توصية لجنة التحقيق: {comp.get_committee_recommendation_display() or '—'} | {comp.committee_findings_report[:300]}",
                    initial_recommendation=comp.get_committee_recommendation_display() or "البت في الشكوى الرسمية خلال 60 يوماً",
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    complaint=comp,
                )
                comp.docketed_meeting = meeting
                comp.save(update_fields=['docketed_meeting'])
                pos += 1

            # 1b. Embed selected Opening Requests elevated from DG Accreditation (2023 Guide + STRICT un-docketed guard!)
            for oid in opening_ids:
                op_obj = OpeningRequest.objects.select_related(
                    'institution', 'target_college', 'dg_technical_reviewed_by', 'committee_chair'
                ).filter(
                    pk=oid,
                    stage=OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
                    docketed_meeting__isnull=True,
                ).first()
                if not op_obj:
                    continue
                eval_summary = compute_program_establishment_2023_summary(op_obj, persist=True)
                veto_txt = "مفعّل — مانع للافتتاح!" if eval_summary['critical_faculty_veto_triggered'] else "مستوفٍ (لا يوجد فيتو)"
                rec_cap = op_obj.field_recommended_capacity or eval_summary['capacity']['recommended_cap'] or op_obj.proposed_capacity
                dg_notes = (op_obj.dg_technical_review_notes or op_obj.secretariat_final_memo or '').strip()
                op_item = CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"التوصية الفنية لاستحداث برنامج ({op_obj.request_number}): {op_obj.proposed_name} — {op_obj.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.ACCREDITATION_COMMITTEE_REPORT,
                    referring_entity="مدير عام الاعتماد والترخيص (دليل استحداث البرامج 2023م)",
                    presenter_name=(
                        op_obj.dg_technical_reviewed_by.get_full_name()
                        if op_obj.dg_technical_reviewed_by else "مدير عام الاعتماد والترخيص"
                    ),
                    description=(
                        f"مراجعة مدير عام الاعتماد والتقرير الميداني لطلب استحداث برنامج ({op_obj.get_entity_type_display()}): "
                        f"«{op_obj.proposed_name}» — النتيجة الموزونة (8 معايير / 100%): ({eval_summary['weighted_total_score']}%) "
                        f"| عتبة 80%: ({'مستوفاة' if eval_summary['passed_80_threshold'] else 'غير مستوفاة'}) "
                        f"| الفيتو الحرج لأعضاء هيئة التدريس (معيار 4): ({veto_txt}) "
                        f"| الطاقة الاستيعابية المقترحة ميدانياً: ({rec_cap} مقعداً)."
                        + (f" — ملاحظات المراجعة الفنية: {dg_notes[:240]}" if dg_notes else "")
                    ),
                    initial_recommendation=(
                        f"[{eval_summary['verdict_label']}] "
                        + (dg_notes[:320] if dg_notes else "إصدار التوصية الفنية للافتتاح")
                    ),
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                )
                CouncilMeetingAttachment.objects.create(
                    meeting=meeting,
                    agenda_item=op_item,
                    uploaded_by=request.user,
                    title=f"ملف استحداث البرنامج ({op_obj.request_number}): التقييم الميداني 2023م + مراجعة مدير عام الاعتماد",
                    document_type='OPENING_READINESS_DOSSIER',
                )
                op_obj.docketed_meeting = meeting
                op_obj.docketed_agenda_item = op_item
                op_obj.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'updated_at'])
                pos += 1

            # 2a. Embed Rebuilt Registry Grievances (with all 5 statutory files including Financial Clearance Certificate)
            for grv in selected_reg_grievances:
                committee = getattr(grv, 'committee', None)
                rec_display = committee.get_committee_recommendation_display() if committee else ''
                grv_app = grv.decision.application if grv.decision_id else None
                grv_item = CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"البت والتصويت على التظلم ({grv.grievance_number}) — {grv.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.GRIEVANCE_APPEAL,
                    referring_entity="لجنة التظلم (موقّع من مدير عام الشؤون القانونية)",
                    presenter_name=(
                        committee.chairperson.get_full_name() or committee.chairperson.username
                        if committee and committee.chairperson_id else "رئيس لجنة التظلم"
                    ),
                    description=(
                        f"تظلم رقم ({grv.grievance_number}) — {grv.get_ground_category_display()} | "
                        f"سند الإخلاء المالي: ({grv.finance_clearance_number or 'معتمد'}). "
                        f"{grv.petition_summary[:300]}"
                    ),
                    initial_recommendation=rec_display,
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    application=grv_app,
                    registry_grievance=grv,
                )
                CouncilMeetingAttachment.objects.create(
                    meeting=meeting,
                    agenda_item=grv_item,
                    uploaded_by=request.user,
                    title=(
                        f"حزمة ملفات التظلم الخمسة ({grv.grievance_number}): "
                        f"1) ملف التظلم | 2) التقييم الذاتي والشواهد | 3) التقرير النهائي للمقيم الخارجي | "
                        f"4) تقرير لجنة التظلم الموقع قانونياً | 5) سند الإخلاء المالي ({grv.finance_clearance_number})"
                    ),
                    document_type='GRIEVANCE_FIVE_FILE_DOSSIER',
                )
                grv.docketed_meeting = meeting
                grv.docketed_agenda_item = grv_item
                grv.save(update_fields=['docketed_meeting', 'docketed_agenda_item'])
                transition_grievance_status(
                    grievance=grv,
                    new_status=RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL,
                    actor=request.user,
                    notes=f"إدراج التظلم بكامل تقاريره الـ 5 وسند الإخلاء المالي في جلسة المجلس ({meeting.meeting_number}).",
                )
                pos += 1

            # 2c. Embed Council Policies & Regulations (block DRAFT & prevent duplicate docketing in active meetings)
            for pid in policy_ids:
                pol = CouncilPolicy.objects.filter(
                    pk=pid,
                    status__in=[
                        CouncilPolicy.RatificationStatus.SUBMITTED_TO_COUNCIL,
                        CouncilPolicy.RatificationStatus.LEGAL_CLEARED,
                    ],
                ).exclude(
                    agenda_items__meeting__status__in=active_meeting_statuses
                ).first()
                if not pol:
                    continue
                CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"إقرار واعتماد اللائحة/السياسة: {pol.title} (v{pol.version_number})",
                    item_category=CouncilAgendaItem.ItemCategory.REGULATIONS_BYLAWS,
                    referring_entity=pol.proposing_department or "الأمانة العامة للمجلس",
                    description=pol.summary or pol.title,
                    initial_recommendation="التصويت على إقرار اللائحة ورفعها للوزير",
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    policy=pol,
                )
                pos += 1

            # 2d. Embed 6-Stage Improvement & Surveillance Cycles ready for Board Vote
            for cyc_id in surv_cycle_ids:
                cyc = ImprovementSurveillanceCycle.objects.select_related('decision__application__institution').filter(
                    pk=cyc_id,
                    current_stage=ImprovementSurveillanceCycle.Stage.STAGE_6_BOARD_VOTING,
                    docketed_meeting__isnull=True,
                ).first()
                if not cyc:
                    continue
                cyc_item = CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=f"التصويت على إغلاق دورة التحسين والمتابعة ({cyc.cycle_number}) — {cyc.decision.application.institution.name}",
                    item_category=CouncilAgendaItem.ItemCategory.SURVEILLANCE_FOLLOWUP,
                    referring_entity="الإدارة العامة لضمان الجودة والأمين العام",
                    description=f"نسبة الإغلاق: {cyc.completion_percentage}% — ملف دورة التحسين والمتابعة السداسية.",
                    initial_recommendation="اعتماد استمرار سريان الاعتماد أو توجيه إجراء تصحيحي",
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    application=cyc.decision.application,
                )
                cyc.docketed_meeting = meeting
                cyc.docketed_agenda_item = cyc_item
                cyc.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'updated_at'])
                pos += 1

            # 3. Embed optional extra report/topic requiring voting
            if extra_title:
                CouncilAgendaItem.objects.create(
                    meeting=meeting,
                    item_number=f"بند-{pos}",
                    position=pos,
                    title=extra_title,
                    item_category=CouncilAgendaItem.ItemCategory.OTHER_TOPIC,
                    referring_entity="رئيس مجلس الاعتماد",
                    description=extra_desc or extra_title,
                    required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                    status=CouncilAgendaItem.ItemStatus.SCHEDULED,
                    attachment=extra_file,
                )
                pos += 1

            rolled_back_empty = False
            if pos == 1:
                # حالة احترازية: إذا كانت كل المعرّفات المرسلة غير صالحة أو محجوزة مسبقاً نمنع إنشاء جلسة فارغة
                transaction.set_rollback(True)
                rolled_back_empty = True
            else:
                record_audit_log(
                    user=request.user,
                    action='PHASE3_CHAIRMAN_CREATED_MEETING',
                    target_model='CouncilMeeting',
                    target_id=meeting.pk,
                    details=f"إنشاء الجلسة ({meeting.meeting_number}) بنصاب ({meeting.effective_quorum_required()}) وإدراج ({pos - 1}) بنود/ملفات فيها.",
                    request=request,
                )

                # خيار اختياري: دعوة جميع أعضاء مجلس الإدارة المعتمدين تلقائياً فور إنشاء الجلسة
                auto_invited_count = 0
                if request.POST.get('auto_invite_all') == '1':
                    all_bms = list(
                        User.objects.filter(
                            role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
                            is_active=True,
                            approval_status=User.ApprovalStatus.APPROVED,
                        ).exclude(pk=request.user.pk)
                    )
                    for bm in all_bms:
                        att, created = CouncilMeetingAttendance.objects.get_or_create(
                            meeting=meeting,
                            member=bm,
                            defaults={
                                'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                                'status': CouncilMeetingAttendance.RSVPStatus.INVITED,
                                'is_currently_present': False,
                                'created_by': request.user,
                                'sent_by': request.user,
                                'invitation_sent_at': timezone.now(),
                            },
                        )
                        if created:
                            auto_invited_count += 1
                            send_notification(
                                user=bm,
                                title=f"دعوة حضور جلسة مجلس الاعتماد رقم ({meeting.meeting_number})",
                                message=(
                                    f"دعاكم رئيس مجلس الاعتماد الأكاديمي لحضور الجلسة رقم ({meeting.meeting_number}) "
                                    f"بتاريخ ({meeting.meeting_date}) في ({meeting.location}) بعدد ({pos - 1}) بنود مدرجة. "
                                    f"يرجى فتح الجلسة وتأكيد الحضور لاحتساب النصاب القانوني."
                                ),
                                url=f"/decisions/phase3/meetings/{meeting.pk}/",
                            )
                    if all_bms:
                        meeting.status = CouncilMeeting.MeetingStatus.INVITATIONS_SENT
                        meeting.save(update_fields=['status'])

        if rolled_back_empty:
            messages.error(request, "لم يتم العثور على أي ملفات صالحة أو غير مدرجة مسبقاً لإدراجها في الجلسة.")
            return render(request, 'decisions/phase3_meeting_create.html', base_ctx)

        if request.POST.get('auto_invite_all') == '1':
            messages.success(
                request,
                f"تم إنشاء الجلسة ({meeting.meeting_number}) وإدراج ({pos - 1}) بنود/ملفات فيها، وتوجيه الدعوة تلقائياً إلى ({auto_invited_count}) من أعضاء مجلس الإدارة."
            )
        else:
            messages.success(
                request,
                f"تم إنشاء الجلسة ({meeting.meeting_number}) وإدراج ({pos - 1}) بنود/ملفات فيها بنجاح. يمكنك الآن دعوة أعضاء مجلس الإدارة للجلسة."
            )
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    return render(request, 'decisions/phase3_meeting_create.html', base_ctx)


# ==============================================================================
# 6. STEP 3.5: CHAIRMAN INVITES SELECTED BOARD MEMBERS TO MEETING
# ==============================================================================

@login_required
def chairman_invite_board_members(request, meeting_pk):
    """
    ONLY COUNCIL_CHAIRMAN invites Board Members to the chosen meeting.
    Notifies EXCLUSIVELY the invited Board Members with direct link to the meeting & embedded Dossier.
    """
    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: دعوة أعضاء مجلس الإدارة لحضور الجلسة مخصصة حصراً لرئيس مجلس الاعتماد."
        )

    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)

    # قفل أمني: يُمنع إرسال دعوات لجلسة منعقدة أو منتهية أو ملغاة
    if meeting.status not in [
        CouncilMeeting.MeetingStatus.DRAFT,
        CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
        CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
    ]:
        return HttpResponseForbidden(
            f"لا يمكن دعوة أعضاء جدد لهذه الجلسة لأن حالتها الحالية ({meeting.get_status_display()}) مغلقة أمام الدعوات."
        )

    if request.method == 'POST':
        member_ids = request.POST.getlist('member_ids')
        if not member_ids:
            messages.error(request, "يرجى اختيار أعضاء مجلس الإدارة المراد دعوتهم للجلسة.")
            if request.POST.get('from_hub'):
                return redirect('/decisions/chairman-hub/?section=2')
            return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

        valid_members = list(
            User.objects.filter(
                pk__in=member_ids,
                role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
                is_active=True,
                approval_status=User.ApprovalStatus.APPROVED,
            )
        )
        if not valid_members:
            messages.error(request, "لم يتم العثور على أعضاء مجلس إدارة صالحين ومعتمدين ضمن الاختيار.")
            if request.POST.get('from_hub'):
                return redirect('/decisions/chairman-hub/?section=2')
            return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

        dossiers_titles = [
            item.title for item in meeting.agenda_items.all()[:3]
        ]
        dossiers_summary = " | ".join(dossiers_titles) if dossiers_titles else meeting.meeting_agenda[:100]

        newly_invited = []
        with transaction.atomic():
            for member in valid_members:
                att, created = CouncilMeetingAttendance.objects.get_or_create(
                    meeting=meeting,
                    member=member,
                    defaults={
                        'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                        'status': CouncilMeetingAttendance.RSVPStatus.INVITED,
                        'created_by': request.user,
                        'sent_by': request.user,
                        'invitation_sent_at': timezone.now(),
                    }
                )
                if created:
                    newly_invited.append(member)

            if meeting.status in [CouncilMeeting.MeetingStatus.DRAFT, CouncilMeeting.MeetingStatus.UNDER_PREPARATION]:
                meeting.status = CouncilMeeting.MeetingStatus.INVITATIONS_SENT
                meeting.save(update_fields=['status'])

            if newly_invited:
                record_audit_log(
                    user=request.user,
                    action='PHASE3_CHAIRMAN_INVITED_BOARD_MEMBERS',
                    target_model='CouncilMeeting',
                    target_id=meeting.pk,
                    details=f"دعوة عدد ({len(newly_invited)}) من أعضاء مجلس الإدارة للجلسة ({meeting.meeting_number}).",
                    request=request,
                )

                # STRICT NOTIFICATION: EXCLUSIVELY to the newly invited Board Members ONLY (no duplicate spam!)
                for member in newly_invited:
                    send_notification(
                        user=member,
                        title=f"دعوة حضور جلسة مجلس الاعتماد رقم ({meeting.meeting_number})",
                        message=(
                            f"دعاكم رئيس مجلس الاعتماد الأكاديمي لحضور الجلسة رقم ({meeting.meeting_number}) "
                            f"بتاريخ ({meeting.meeting_date}) في ({meeting.location}). "
                            f"الملفات المدرجة للاطلاع والتصويت: ({dossiers_summary}). "
                            f"يرجى فتح الجلسة والاطلاع على ملف التقييم الجامع وإبداء موافقتكم على الحضور."
                        ),
                        url=f"/decisions/phase3/meetings/{meeting.pk}/",
                    )

        if newly_invited:
            messages.success(
                request,
                f"تم إرسال دعوات حضور الجلسة ({meeting.meeting_number}) بنجاح إلى عدد ({len(newly_invited)}) من أعضاء مجلس الإدارة."
            )
        else:
            messages.info(request, "جميع الأعضاء المختارين سبق توجيه الدعوة إليهم لهذه الجلسة.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/chairman-hub/?section=1&sub=4' if meeting.is_quorum_met() else '/decisions/chairman-hub/?section=1&sub=3')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


# ==============================================================================
# 7. STEP 3.6: PHASE 3 MEETING ROOM & BOARD MEMBER ACCEPTANCE (RSVP -> CHAIRMAN)
# ==============================================================================

@login_required
def phase3_meeting_room(request, meeting_pk):
    """
    The unified Phase 3 Council Session Room:
    STRICTLY restricted to COUNCIL_CHAIRMAN and invited Board Members of this meeting ONLY!
    Shows meeting details, quorum progress, embedded Comprehensive Evaluation Dossiers (with all 4 reports),
    RSVP acceptance for Members, Session Start/End for Chairman, Live Voting Ballots, and Final Decision issuance!
    """
    meeting = get_object_or_404(CouncilMeeting.objects.select_related('chairperson_user'), pk=meeting_pk)
    user = request.user
    user_is_chairman = is_chairman(user)
    my_attendance = CouncilMeetingAttendance.objects.filter(meeting=meeting, member=user).first()

    if not (user_is_chairman or my_attendance):
        return HttpResponseForbidden(
            "غير مصرح لك بدخول هذه الجلسة؛ الوصول محصور برئيس مجلس الاعتماد وأعضاء المجلس المدعوين لهذه الجلسة فقط."
        )

    if my_attendance and not my_attendance.invitation_read:
        my_attendance.invitation_read = True
        my_attendance.invitation_read_at = timezone.now()
        my_attendance.save(update_fields=['invitation_read', 'invitation_read_at'])

    agenda_items = meeting.agenda_items.select_related(
        'application__institution', 'application__program',
        'application__agreement',
        'application__technical_report_review__chair_member',
        'evaluation_dossier', 'grievance', 'policy', 'standard_version',
        'improvement_plan__decision__application__institution',
        'panel_proposal__proposed_by',
        'complaint__institution', 'complaint__program', 'complaint__investigation_chair',
        'registry_grievance__institution',
        'registry_grievance__decision__application',
        'registry_grievance__committee__chairperson',
        'registry_grievance__committee__legal_signed_by',
        'registry_grievance__finance_cleared_by',
    ).prefetch_related('ballots', 'attachments', 'panel_proposal__proposed_members__user').all()

    attendances = meeting.attendances.select_related('member').all()
    confirmed_count = meeting.confirmed_attendance_count()
    required_quorum = meeting.effective_quorum_required()
    quorum_met = meeting.is_quorum_met()

    # Board members available to invite (if Chairman)
    invited_ids = set(attendances.values_list('member_id', flat=True))
    available_board_members = (
        User.objects.filter(
            role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).exclude(pk__in=invited_ids)
        if user_is_chairman else User.objects.none()
    )

    # Enrich agenda items with their active/closed ballot, 6-component dossier metadata, COI status, and tie-break flag
    from apps.institutions.models import OpeningRequest
    from apps.institutions.establishment_2023_engine import compute_program_establishment_2023_summary
    from .session_pipeline_service import build_panel_proposal_vote_analytics
    enriched_items = []
    for item in agenda_items:
        ballot = item.ballots.order_by('-opened_at').first()
        panel_analytics = (
            build_panel_proposal_vote_analytics(item.panel_proposal, meeting=meeting)
            if item.panel_proposal_id else None
        )
        has_voted = False
        is_conflicted = False
        if ballot:
            has_voted = CouncilBallotVoterRecord.objects.filter(ballot=ballot, voter=user).exists()
            is_conflicted = ballot.is_member_conflicted(user)
        reg_grv = item.registry_grievance
        opening_req = item.opening_requests.select_related(
            'institution', 'target_college', 'dg_technical_reviewed_by', 'committee_chair',
            'secretariat_memo_by', 'secgen_endorsed_by', 'field_report_submitted_by'
        ).first()
        opening_eval_2023 = (
            compute_program_establishment_2023_summary(opening_req, persist=False)
            if opening_req else None
        )
        surv_cycle = (
            item.surveillance_cycles.select_related(
                'decision__application__institution', 'decision__application__program'
            ).first()
            if hasattr(item, 'surveillance_cycles') else None
        )
        # Only attach accreditation decision display if this agenda item is an actual accreditation dossier/app item
        decision_obj = (
            getattr(item.application, 'council_decision', None)
            if (
                item.application_id
                and not reg_grv
                and not item.panel_proposal_id
                and not surv_cycle
                and not item.complaint_id
                and not item.policy_id
                and not item.improvement_plan_id
                and not item.standard_version_id
            )
            else None
        )
        is_tiered_eval_item = bool(
            (item.evaluation_dossier_id or (item.application_id and item.item_category in [
                CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION,
                CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION,
                CouncilAgendaItem.ItemCategory.EXTERNAL_EVALUATION_REPORT,
            ]))
            and not reg_grv
            and not opening_req
            and not surv_cycle
            and not item.panel_proposal_id
            and not item.complaint_id
            and not item.policy_id
            and not item.improvement_plan_id
            and not item.standard_version_id
        )
        ballot_analytics = ballot.get_tier_analytics() if ballot else None
        can_resolve_tie = bool(
            user_is_chairman
            and ballot
            and ballot.status == CouncilBallot.BallotStatus.CLOSED
            and ballot.final_result == 'TIE_PENDING_CHAIRPERSON'
        )
        tech_review_committee = getattr(item.application, 'technical_report_review', None) if item.application_id else None
        agreement_obj = getattr(item.application, 'agreement', None) if item.application_id else None
        readiness_obj = item.application.initial_readiness_checks.order_by('-checked_at').first() if item.application_id else None
        enriched_items.append({
            'item': item,
            'dossier': item.evaluation_dossier,
            'panel_proposal': item.panel_proposal,
            'panel_analytics': panel_analytics,
            'complaint': item.complaint,
            'policy': item.policy,
            'standard_version': item.standard_version,
            'improvement_plan': item.improvement_plan,
            'opening_request': opening_req,
            'opening_eval_2023': opening_eval_2023,
            'registry_grievance': reg_grv,
            'surveillance_cycle': surv_cycle,
            'tech_review_committee': tech_review_committee,
            'agreement': agreement_obj,
            'readiness_check': readiness_obj,
            'is_tiered_eval_item': is_tiered_eval_item,
            'ballot': ballot,
            'analytics': ballot_analytics,
            'has_voted': has_voted,
            'is_conflicted': is_conflicted,
            'can_resolve_tie': can_resolve_tie,
            'decision': decision_obj,
        })

    official_minutes = getattr(meeting, 'official_minutes', None)

    can_accept_invite = bool(
        my_attendance and
        my_attendance.attendee_category == CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER and
        my_attendance.status in [CouncilMeetingAttendance.RSVPStatus.INVITED, CouncilMeetingAttendance.RSVPStatus.APOLOGIZED] and
        meeting.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT
    )
    can_apologize_invite = bool(
        my_attendance and
        my_attendance.attendee_category == CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER and
        my_attendance.status in [CouncilMeetingAttendance.RSVPStatus.INVITED, CouncilMeetingAttendance.RSVPStatus.CONFIRMED] and
        meeting.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT and
        not user_is_chairman
    )
    can_start_session = bool(
        user_is_chairman and
        meeting.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT and
        quorum_met and
        len(enriched_items) > 0
    )
    can_cancel_meeting = bool(
        user_is_chairman and
        meeting.status in [
            CouncilMeeting.MeetingStatus.DRAFT,
            CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
            CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
        ]
    )
    can_end_session = bool(
        user_is_chairman and
        meeting.status == CouncilMeeting.MeetingStatus.IN_SESSION
    )
    can_vote_in_session = bool(
        meeting.status == CouncilMeeting.MeetingStatus.IN_SESSION and
        my_attendance and
        my_attendance.is_eligible_voter()
    )
    can_issue_decisions = bool(
        user_is_chairman and
        meeting.status in [
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ]
    )

    from .session_comparison_views import discover_meeting_comparable_files
    comparable_file_groups, comparable_registry = discover_meeting_comparable_files(meeting)

    return render(request, 'decisions/phase3_meeting_room.html', {
        'meeting': meeting,
        'enriched_items': enriched_items,
        'attendances': attendances,
        'confirmed_count': confirmed_count,
        'required_quorum': required_quorum,
        'quorum_met': quorum_met,
        'available_board_members': available_board_members,
        'my_attendance': my_attendance,
        'user_is_chairman': user_is_chairman,
        'can_accept_invite': can_accept_invite,
        'can_apologize_invite': can_apologize_invite,
        'can_start_session': can_start_session,
        'can_cancel_meeting': can_cancel_meeting,
        'can_end_session': can_end_session,
        'can_vote_in_session': can_vote_in_session,
        'can_issue_decisions': can_issue_decisions,
        'official_minutes': official_minutes,
        'opening_board_rec_choices': OpeningRequest.BoardRecommendation.choices,
        'accreditation_tiers': AccreditationTier.choices,
        'comparable_file_groups': comparable_file_groups,
        'comparable_files_count': len(comparable_registry),
    })


@login_required
def board_member_accept_invitation(request, meeting_pk):
    """
    ONLY an invited voting Board Member accepts their invitation to the meeting.
    Notifies EXCLUSIVELY COUNCIL_CHAIRMAN ONLY with updated quorum count.
    """
    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    attendance = CouncilMeetingAttendance.objects.filter(
        meeting=meeting,
        member=request.user,
        attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
    ).first()

    if not attendance:
        return HttpResponseForbidden(
            "غير مصرح لك: قبول دعوة حضور الجلسة مخصص حصراً لأعضاء مجلس الإدارة المدعوين لهذه الجلسة."
        )

    if meeting.status != CouncilMeeting.MeetingStatus.INVITATIONS_SENT:
        messages.warning(request, "لا يمكن تعديل حالة قبول الدعوة في المرحلة الحالية للجلسة.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if request.method == 'POST':
        with transaction.atomic():
            attendance.status = CouncilMeetingAttendance.RSVPStatus.CONFIRMED
            attendance.confirmed_at = timezone.now()
            attendance.is_currently_present = True
            attendance.save(update_fields=['status', 'confirmed_at', 'is_currently_present'])
            meeting.attendees.add(request.user)

            confirmed_count = meeting.confirmed_attendance_count()
            required_quorum = meeting.effective_quorum_required()
            quorum_text = "اكتمل النصاب القانوني ويمكنكم بدء الجلسة الآن!" if meeting.is_quorum_met() else "بانتظار استكمال النصاب"
            member_name = request.user.get_full_name() or request.user.username

            record_audit_log(
                user=request.user,
                action='PHASE3_BOARD_MEMBER_ACCEPTED_MEETING',
                target_model='CouncilMeetingAttendance',
                target_id=attendance.pk,
                details=f"موافقة عضو المجلس ({member_name}) على حضور الجلسة ({meeting.meeting_number}). النصاب: {confirmed_count}/{required_quorum}",
                request=request,
            )

            # STRICT NOTIFICATION: EXCLUSIVELY to COUNCIL_CHAIRMAN ONLY
            for chair in get_chairman_users():
                send_notification(
                    user=chair,
                    title=f"قبول دعوة الجلسة ({meeting.meeting_number}) من العضو {member_name}",
                    message=(
                        f"وافق عضو مجلس الإدارة ({member_name}) على حضور الجلسة رقم ({meeting.meeting_number}). "
                        f"النصاب الحالي: ({confirmed_count} من {required_quorum}) — {quorum_text}."
                    ),
                    url=f"/decisions/phase3/meetings/{meeting.pk}/",
                )

        messages.success(request, "تم تسجيل موافقتك على حضور الجلسة وإرسال إشعار القبول إلى رئيس مجلس الاعتماد.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/board-member-hub/?section=1')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


@login_required
def board_member_apologize_invitation(request, meeting_pk):
    """
    اعتذار عضو مجلس الإدارة المدعو عن حضور الجلسة مع ذكر السبب (قبل بدء الجلسة فقط)
    وتحديث النصاب وإشعار رئيس المجلس فوراً.
    """
    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    attendance = CouncilMeetingAttendance.objects.filter(
        meeting=meeting,
        member=request.user,
        attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
    ).first()

    if not attendance:
        return HttpResponseForbidden(
            "غير مصرح لك: الاعتذار عن حضور الجلسة مخصص حصراً لأعضاء مجلس الإدارة المدعوين لهذه الجلسة."
        )

    if meeting.status != CouncilMeeting.MeetingStatus.INVITATIONS_SENT:
        messages.warning(request, "لا يمكن تسجيل الاعتذار في المرحلة الحالية للجلسة.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if request.method == 'POST':
        apology_reason = request.POST.get('apology_reason', '').strip() or 'اعتذار رسمي عن الحضور'
        with transaction.atomic():
            attendance.status = CouncilMeetingAttendance.RSVPStatus.APOLOGIZED
            attendance.is_currently_present = False
            attendance.confirmed_at = timezone.now()
            attendance.remarks = apology_reason[:250]
            attendance.save(update_fields=['status', 'is_currently_present', 'confirmed_at', 'remarks'])
            meeting.attendees.remove(request.user)

            confirmed_count = meeting.confirmed_attendance_count()
            required_quorum = meeting.effective_quorum_required()
            member_name = request.user.get_full_name() or request.user.username

            record_audit_log(
                user=request.user,
                action='PHASE3_BOARD_MEMBER_APOLOGIZED_MEETING',
                target_model='CouncilMeetingAttendance',
                target_id=attendance.pk,
                details=f"اعتذار عضو المجلس ({member_name}) عن حضور الجلسة ({meeting.meeting_number}): {apology_reason}. النصاب: {confirmed_count}/{required_quorum}",
                request=request,
            )
            for chair in get_chairman_users():
                send_notification(
                    user=chair,
                    title=f"اعتذار عن حضور الجلسة ({meeting.meeting_number}) من العضو {member_name}",
                    message=(
                        f"اعتذر عضو مجلس الإدارة ({member_name}) عن حضور الجلسة ({meeting.meeting_number}). "
                        f"السبب: {apology_reason}. النصاب الحالي: ({confirmed_count} من {required_quorum})."
                    ),
                    url=f"/decisions/phase3/meetings/{meeting.pk}/",
                )
        messages.info(request, "تم تسجيل اعتذارك الرسمي عن حضور الجلسة وإشعار رئيس المجلس.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/board-member-hub/?section=1')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


@login_required
def chairman_cancel_meeting(request, meeting_pk):
    """
    إلغاء جلسة مجلس الإدارة قبل بدئها حصراً (بواسطة رئيس المجلس فقط) مع فك الارتباط التلقائي
    وإرجاع كافة الملفات المدرجة (ملفات التقييم الجامعة، مقترحات الفرق، طلبات الافتتاح، التظلمات، ودورات التحسين)
    إلى طوابير الانتظار لإعادة إدراجها في جلسة لاحقة دون ضياع أي ملف!
    """
    if not is_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إلغاء جلسات مجلس الإدارة مخصص حصراً لرئيس مجلس الاعتماد.")

    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    if meeting.status not in [
        CouncilMeeting.MeetingStatus.DRAFT,
        CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
        CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
    ]:
        return HttpResponseForbidden("لا يمكن إلغاء جلسة بعد بدئها أو إنهائها.")

    if request.method == 'POST':
        reason = request.POST.get('cancellation_reason', '').strip() or 'إلغاء الجلسة وإعادة جدولة البنود بقرار رئيس المجلس.'
        from apps.institutions.models import OpeningRequest
        from apps.grievances.models import GrievanceAppeal as RegistryGrievanceAppeal, InstitutionComplaint
        from apps.grievances.services import transition_grievance_status
        from apps.accreditation.models import ExternalPanelProposal
        from apps.surveillance.models import ImprovementSurveillanceCycle

        with transaction.atomic():
            # فك ارتباط كافة الملفات المدرجة وإعادتها تلقائياً لطوابير الانتظار
            InstitutionComplaint.objects.filter(docketed_meeting=meeting).update(docketed_meeting=None)
            for d_obj in CouncilEvaluationDossier.objects.select_related('application').filter(
                docketed_meeting=meeting,
                status=CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
            ):
                d_obj.status = CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
                d_obj.docketed_meeting = None
                d_obj.save(update_fields=['status', 'docketed_meeting', 'updated_at'])
                if d_obj.application_id and d_obj.application.status == ApplicationStatus.IN_COUNCIL_REVIEW:
                    if not AccreditationDecision.objects.filter(application=d_obj.application).exists():
                        d_obj.application.status = ApplicationStatus.COMPREHENSIVE_DOSSIER_READY
                        d_obj.application.save(update_fields=['status', 'updated_at'])
            OpeningRequest.objects.filter(docketed_meeting=meeting).update(
                docketed_meeting=None,
                docketed_agenda_item=None,
                docketed_ballot=None,
            )
            for grv in RegistryGrievanceAppeal.objects.filter(docketed_meeting=meeting):
                grv.docketed_meeting = None
                grv.docketed_agenda_item = None
                grv.docketed_ballot = None
                grv.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'docketed_ballot'])
                if grv.status == RegistryGrievanceAppeal.AppealStatus.REFERRED_TO_COUNCIL:
                    transition_grievance_status(
                        grievance=grv,
                        new_status=RegistryGrievanceAppeal.AppealStatus.COMMITTEE_REPORT_SUBMITTED,
                        actor=request.user,
                        notes=f"إعادة التظلم لقائمة الانتظار عقب إلغاء الجلسة ({meeting.meeting_number}).",
                    )
            for prop in ExternalPanelProposal.objects.select_related('application').filter(council_meeting=meeting):
                if prop.status == ExternalPanelProposal.ProposalStatus.IN_BOARD_VOTING:
                    prop.status = ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN
                prop.council_meeting = None
                prop.save(update_fields=['status', 'council_meeting'])
                if prop.application_id and prop.application.status == ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL:
                    prop.application.status = ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN
                    prop.application.save(update_fields=['status', 'updated_at'])
            ImprovementSurveillanceCycle.objects.filter(docketed_meeting=meeting).update(
                docketed_meeting=None,
                docketed_agenda_item=None,
            )

            meeting.status = CouncilMeeting.MeetingStatus.CANCELLED
            meeting.cancellation_reason = reason
            meeting.save(update_fields=['status', 'cancellation_reason'])

            record_audit_log(
                user=request.user,
                action='PHASE3_CHAIRMAN_CANCELLED_MEETING',
                target_model='CouncilMeeting',
                target_id=meeting.pk,
                details=f"إلغاء الجلسة ({meeting.meeting_number}) وفك ارتباط كافة الملفات المدرجة: {reason}",
                request=request,
            )
            invited_members = _dedupe_users([
                att.member for att in meeting.attendances.exclude(member_id=request.user.pk).select_related('member')
            ])
            for member in invited_members:
                send_notification(
                    user=member,
                    title=f"إلغاء جلسة مجلس الاعتماد رقم ({meeting.meeting_number})",
                    message=f"أصدر رئيس المجلس قراراً بإلغاء الجلسة رقم ({meeting.meeting_number}) المقررة بتاريخ ({meeting.meeting_date}). السبب: {reason}",
                    url=f"/decisions/phase3/meetings/{meeting.pk}/",
                )
        messages.warning(request, f"تم إلغاء الجلسة ({meeting.meeting_number}) وإعادة كافة الملفات المدرجة فيها تلقائياً إلى قوائم الانتظار.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/chairman-hub/?section=1&sub=4' if meeting.is_quorum_met() else '/decisions/chairman-hub/?section=1&sub=3')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


# ==============================================================================
# 8. STEP 3.7: CHAIRMAN STARTS SESSION (STRICT QUORUM & NON-EMPTY AGENDA GUARD)
# ==============================================================================

@login_required
def chairman_start_session(request, meeting_pk):
    """
    ONLY COUNCIL_CHAIRMAN starts the session — STRICTLY blocked until quorum is met and at least 1 agenda item exists!
    Opens ballots for all agenda items and notifies EXCLUSIVELY invited/confirmed Board Members.
    """
    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: بدء جلسة مجلس الإدارة مخصص حصراً لرئيس مجلس الاعتماد."
        )

    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)

    if meeting.status != CouncilMeeting.MeetingStatus.INVITATIONS_SENT:
        messages.warning(request, "يجب إرسال الدعوات للأعضاء أولاً قبل بدء الجلسة.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if not meeting.agenda_items.exists():
        messages.error(request, "لا يمكن بدء جلسة فارغة بدون بنود أو ملفات مدرجة في جدول الأعمال.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if not meeting.is_quorum_met():
        messages.error(
            request,
            f"لا يمكن بدء الجلسة قبل اكتمال النصاب القانوني! الموافقون حالياً: ({meeting.confirmed_attendance_count()}) من أصل النصاب المطلوب ({meeting.effective_quorum_required()})."
        )
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if request.method == 'POST':
        with transaction.atomic():
            meeting.status = CouncilMeeting.MeetingStatus.IN_SESSION
            meeting.meeting_time = meeting.meeting_time or timezone.now().time()
            meeting.save(update_fields=['status', 'meeting_time'])

            # Mark confirmed members as ATTENDED
            meeting.attendances.filter(
                status=CouncilMeetingAttendance.RSVPStatus.CONFIRMED
            ).update(status=CouncilMeetingAttendance.RSVPStatus.ATTENDED, arrival_time=timezone.now().time())

            # Open voting ballots for all docketed agenda items (skip ExternalPanelProposal which uses per-member PanelMemberBoardVote!)
            for item in meeting.agenda_items.all():
                if item.panel_proposal_id:
                    item.status = CouncilAgendaItem.ItemStatus.VOTING_OPEN
                    item.save(update_fields=['status'])
                    continue
                open_ballot = item.ballots.filter(status=CouncilBallot.BallotStatus.OPEN).first()
                if not open_ballot:
                    is_eval_tiered = bool(
                        (
                            item.evaluation_dossier_id
                            or (
                                item.application_id
                                and item.item_category in [
                                    CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION,
                                    CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION,
                                    CouncilAgendaItem.ItemCategory.EXTERNAL_EVALUATION_REPORT,
                                ]
                            )
                        )
                        and not item.registry_grievance_id
                        and not item.grievance_id
                        and not item.complaint_id
                        and not item.policy_id
                        and not item.improvement_plan_id
                        and not item.standard_version_id
                        and not item.opening_requests.exists()
                        and not (hasattr(item, 'surveillance_cycles') and item.surveillance_cycles.exists())
                    )
                    open_ballot = CouncilBallot.objects.create(
                        meeting=meeting,
                        agenda_item=item,
                        application=item.application,
                        title=f"تصويت على: {item.title}",
                        proposed_decision_text=item.initial_recommendation or item.title,
                        voting_mode=CouncilBallot.VotingMode.SECRET,
                        ballot_scheme=(
                            CouncilBallot.BallotScheme.TIERED_ACCREDITATION
                            if is_eval_tiered
                            else CouncilBallot.BallotScheme.STANDARD
                        ),
                        status=CouncilBallot.BallotStatus.OPEN,
                        opened_by=request.user,
                    )
                item.opening_requests.filter(docketed_ballot__isnull=True).update(docketed_ballot=open_ballot)
                item.docketed_grievances.filter(docketed_ballot__isnull=True).update(docketed_ballot=open_ballot)
                item.status = CouncilAgendaItem.ItemStatus.VOTING_OPEN
                item.save(update_fields=['status'])

            record_audit_log(
                user=request.user,
                action='PHASE3_CHAIRMAN_STARTED_SESSION',
                target_model='CouncilMeeting',
                target_id=meeting.pk,
                details=f"بدء جلسة مجلس الاعتماد ({meeting.meeting_number}) بعد اكتمال النصاب ({meeting.confirmed_attendance_count()}/{meeting.effective_quorum_required()}).",
                request=request,
            )

            # STRICT NOTIFICATION: EXCLUSIVELY to the invited/confirmed Board Members (excluding the presiding Chairman who just started the session)
            invited_members = _dedupe_users([
                att.member for att in meeting.attendances.filter(
                    attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER
                ).exclude(member_id=request.user.pk).select_related('member')
            ])
            for member in invited_members:
                send_notification(
                    user=member,
                    title=f"بدأت الآن جلسة مجلس الاعتماد رقم ({meeting.meeting_number})",
                    message=(
                        f"أعلن رئيس مجلس الاعتماد الأكاديمي بدء الجلسة رقم ({meeting.meeting_number}) "
                        f"بعد اكتمال النصاب القانوني وفتح باب التصويت على البنود والملفات المدرجة. "
                        f"اضغط للدخول إلى الجلسة والإدلاء بصوتك الآن."
                    ),
                    url=f"/decisions/phase3/meetings/{meeting.pk}/",
                )

        messages.success(request, f"تم بدء الجلسة ({meeting.meeting_number}) وفتح باب التصويت وإشعار أعضاء المجلس بنجاح.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/chairman-hub/?section=1&sub=4' if meeting.is_quorum_met() else '/decisions/chairman-hub/?section=1&sub=3')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


# ==============================================================================
# 9. STEP 3.8: BOARD MEMBER CASTS VOTE & CHAIRMAN ENDS SESSION
# ==============================================================================

@login_required
def board_member_cast_vote(request, ballot_pk):
    """
    ONLY eligible invited/attending voting Board Members (including Council Chairman) cast their vote
    while session is IN_SESSION and quorum is met. Supports BOTH PUBLIC and SECRET voting modes.
    """
    from django.http import HttpResponseNotAllowed
    from .models import CouncilPublicVote

    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    ballot = get_object_or_404(CouncilBallot.objects.select_related('meeting', 'agenda_item', 'application'), pk=ballot_pk)
    meeting = ballot.meeting

    attendance = CouncilMeetingAttendance.objects.filter(meeting=meeting, member=request.user).first()
    is_presiding_chair = (
        request.user.role == User.Roles.COUNCIL_CHAIRMAN
        or (meeting.chairperson_user_id and meeting.chairperson_user_id == request.user.pk)
    )
    if is_presiding_chair and not attendance:
        attendance = CouncilMeetingAttendance.objects.create(
            meeting=meeting,
            member=request.user,
            attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
            status=CouncilMeetingAttendance.RSVPStatus.ATTENDED,
            is_currently_present=True,
        )

    if not (attendance and attendance.is_eligible_voter()):
        return HttpResponseForbidden(
            "غير مصرح لك بالتصويت: حق التصويت مخصص حصراً لأعضاء مجلس الإدارة المدعوين والحاضرين في هذه الجلسة."
        )

    if meeting.status != CouncilMeeting.MeetingStatus.IN_SESSION or ballot.status != CouncilBallot.BallotStatus.OPEN:
        return HttpResponseForbidden("التصويت مغلق حالياً؛ لا يمكن التصويت إلا أثناء انعقاد الجلسة.")

    if not meeting.is_quorum_met():
        return HttpResponseForbidden("تعذر قبول الصوت: النصاب القانوني للجلسة غير مكتمل حالياً.")

    if ballot.is_member_conflicted(request.user):
        return HttpResponseForbidden("يُحظر تصويتك على هذا البند لوجود تعارض مصالح مسجل.")

    if CouncilBallotVoterRecord.objects.filter(ballot=ballot, voter=request.user).exists():
        messages.warning(request, "لقد أدليت بصوتك مسبقاً في هذا البند.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    choice = request.POST.get('vote_choice', '').strip()
    abstain_reason = (
        request.POST.get('abstain_justification', '').strip()
        or request.POST.get('voter_notes', '').strip()
    )
    voter_recs = request.POST.get('voter_recommendations', '').strip()
    valid_choices = dict(CouncilSecretVote.VoteChoice.choices)
    if choice not in valid_choices:
        messages.error(request, "يرجى اختيار خيار تصويت صحيح.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    with transaction.atomic():
        CouncilBallotVoterRecord.objects.create(ballot=ballot, voter=request.user)
        if ballot.voting_mode == CouncilBallot.VotingMode.PUBLIC:
            CouncilPublicVote.objects.create(
                ballot=ballot,
                voter=request.user,
                vote_choice=choice,
                justification=abstain_reason,
                recommendations=voter_recs,
            )
        else:
            vote_hash = hashlib.sha256(f"{ballot.pk}:{choice}:{uuid.uuid4()}".encode()).hexdigest()
            CouncilSecretVote.objects.create(
                ballot=ballot,
                vote_choice=choice,
                abstain_justification=abstain_reason,
                voter_recommendations=voter_recs,
                cast_hash=vote_hash,
            )
        record_audit_log(
            user=request.user,
            action='PHASE3_BOARD_MEMBER_VOTED',
            target_model='CouncilBallot',
            target_id=ballot.pk,
            details=f"مشاركة عضو المجلس بالتصويت ({ballot.get_voting_mode_display()}) في الجلسة ({meeting.meeting_number}).",
            request=request,
        )

    messages.success(request, "تم تسجيل صوتك وملاحظاتك بنجاح في سجل الاقتراع.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/board-member-hub/?section=1&sub=2')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


@login_required
def chairman_end_session(request, meeting_pk):
    """
    ONLY COUNCIL_CHAIRMAN concludes the session and tallies all voting ballots.
    Generates complete tiered percentage breakdown + anonymized member notes/recommendations
    in the extracted CouncilMeetingMinutes.
    """
    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إنهاء الجلسة وفرز نتائج التصويت مخصص حصراً لرئيس مجلس الاعتماد."
        )

    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    if meeting.status != CouncilMeeting.MeetingStatus.IN_SESSION:
        messages.warning(request, "الجلسة ليست منعقدة حالياً.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    if request.method == 'POST':
        tie_break = request.POST.get('chairperson_tie_break', '').strip() or None
        with transaction.atomic():
            from .models import CouncilMeetingMinutes
            ballot_lines = []
            for ballot in meeting.ballots.filter(status=CouncilBallot.BallotStatus.OPEN):
                ballot.closed_by = request.user
                ballot.tally_results(chairperson_tie_break=tie_break)
                analytics = ballot.get_tier_analytics()
                if analytics['is_tiered']:
                    pct_map = {t['code']: f"{t['count']} ({t['percentage']}%)" for t in analytics['tiers']}
                    line = (
                        f"- {ballot.title}:\n"
                        f"  ماسي (≥85%): {pct_map.get('DIAMOND', '0 (0.0%)')} | ذهبي (70–84%): {pct_map.get('GOLD', '0 (0.0%)')} | "
                        f"فضي (55–69%): {pct_map.get('SILVER', '0 (0.0%)')} | برونزي (40–54%): {pct_map.get('BRONZE', '0 (0.0%)')} | "
                        f"لا يوافق/مرفوض (<40%): {pct_map.get('DENIED', '0 (0.0%)')}\n"
                        f"  النتيجة المعتمدة: {analytics['final_result_ar']}"
                    )
                    if analytics['member_notes']:
                        notes_str = "؛ ".join(
                            (n['notes'] + (" — توصية: " + n['recommendations'] if n['recommendations'] else "")).strip(" —")
                            for n in analytics['member_notes']
                        )
                        line += f"\n  ملاحظات وتوصيات الأعضاء: {notes_str}"
                    ballot_lines.append(line)
                else:
                    ballot_lines.append(
                        f"- {ballot.title}: موافق/كامل ({ballot.votes_full_count}) | "
                        f"مشروط/إعادة تقييم ({ballot.votes_conditional_count}) | "
                        f"رفض/تأييد ({ballot.votes_denied_count}) | "
                        f"امتناع ({ballot.votes_abstain_count}) — النتيجة: {analytics['final_result_ar']}"
                    )

            from .session_pipeline_service import build_panel_proposal_vote_analytics
            for p_item in meeting.agenda_items.select_related('panel_proposal').filter(panel_proposal__isnull=False):
                prop = p_item.panel_proposal
                pa = build_panel_proposal_vote_analytics(prop, meeting=meeting)
                if pa and pa['summary_lines']:
                    ballot_lines.append(
                        f"- {p_item.title} ({prop.proposal_number}) — المشاركون بالتصويت: "
                        f"({pa['unique_voters_count']} / {pa['eligible_voters_count']} — {pa['turnout_pct_str']}%) | "
                        f"الخلاصة: {pa['headline_result_ar']}\n"
                        + "\n".join(pa['summary_lines'])
                    )
                else:
                    ballot_lines.append(
                        f"- {p_item.title}: تصويت فردي على مرشحي الفريق ({prop.proposal_number}) — الحالة: {prop.get_status_display()}"
                    )
                if p_item.status == CouncilAgendaItem.ItemStatus.VOTING_OPEN:
                    p_item.status = (
                        CouncilAgendaItem.ItemStatus.DECIDED
                        if (pa and pa['is_decided'])
                        else CouncilAgendaItem.ItemStatus.VOTING_CLOSED
                    )
                    p_item.save(update_fields=['status'])

            extracted_summary = (
                f"خلاصة محضر وتقرير نتائج الجلسة رقم ({meeting.meeting_number}) بتاريخ ({meeting.meeting_date}):\n"
                f"عدد الحاضرين المؤهلين: ({meeting.confirmed_attendance_count()}) من النصاب المطلوب ({meeting.effective_quorum_required()}).\n"
                + ("\n".join(ballot_lines) if ballot_lines else "لا توجد صناديق اقتراع مفتوحة.")
            )
            meeting.status = CouncilMeeting.MeetingStatus.COMPLETED
            meeting.end_time = timezone.now().time()
            meeting.minutes_summary = extracted_summary
            meeting.save(update_fields=['status', 'end_time', 'minutes_summary'])

            # Auto-extract official CouncilMeetingMinutes record for immediate reporting & printing
            CouncilMeetingMinutes.objects.update_or_create(
                meeting=meeting,
                defaults={
                    'minutes_number': f"MIN-{meeting.meeting_date.year}-{meeting.pk:04d}",
                    'opening_statement': (
                        f"افتُتحت جلسة مجلس الاعتماد الأكاديمي رقم ({meeting.meeting_number}) برئاسة "
                        f"{meeting.chairperson_name} بتاريخ {meeting.meeting_date} بعد اكتمال النصاب القانوني "
                        f"({meeting.confirmed_attendance_count()}/{meeting.effective_quorum_required()})."
                    ),
                    'discussions_record': meeting.meeting_agenda,
                    'decisions_record': extracted_summary,
                    'closing_statement': f"اختُتمت الجلسة رسمياً الساعة {meeting.end_time.strftime('%H:%M')} وتم فرز نتائج الاقتراع السري واستخلاص النسب والتوصيات.",
                    'prepared_by': request.user,
                },
            )

            record_audit_log(
                user=request.user,
                action='PHASE3_CHAIRMAN_ENDED_SESSION',
                target_model='CouncilMeeting',
                target_id=meeting.pk,
                details=f"إنهاء الجلسة ({meeting.meeting_number}) واستخلاص تقرير ومحضر الجلسة وفرز نتائج التصويت والنسب.",
                request=request,
            )

        messages.success(request, f"تم إنهاء الجلسة ({meeting.meeting_number}) وفرز النتائج والنسب المئوية واستخلاص تقرير الجلسة بنجاح. يمكنك الآن مراجعة التقرير وإصدار القرار النهائي.")

    if request.POST.get('from_hub'):
        return redirect('/decisions/chairman-hub/?section=1&sub=5')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


@login_required
def chairman_resolve_ballot_tie(request, ballot_pk):
    """
    حل تعادل الأصوات (المادة 6 — الصوت المرجّح لرئيس مجلس الاعتماد):
    يفك الجمود عندما يُغلق صندوق اقتراع بنتيجة TIE_PENDING_CHAIRPERSON، ويعيد الفرز بترجيح رئيس المجلس
    ويحدّث محضر الجلسة الرسمي وسجل التدقيق تلقائياً.
    """
    from django.http import HttpResponseNotAllowed
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: استخدام الصوت المرجّح عند تعادل الأصوات مخصص حصراً لرئيس مجلس الاعتماد (المادة 6)."
        )

    ballot = get_object_or_404(CouncilBallot.objects.select_related('meeting', 'agenda_item'), pk=ballot_pk)
    meeting = ballot.meeting

    if ballot.status != CouncilBallot.BallotStatus.CLOSED or ballot.final_result != 'TIE_PENDING_CHAIRPERSON':
        messages.warning(request, "هذا الصندوق ليس في حالة تعادل بانتظار ترجيح رئيس المجلس.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    tie_choice = request.POST.get('chairperson_tie_break', '').strip().upper()
    valid_tie_choices = {'APPROVE', 'REJECT', 'DIAMOND', 'GOLD', 'SILVER', 'BRONZE', 'DENIED'}
    if tie_choice not in valid_tie_choices:
        messages.error(request, "يرجى اختيار قرار الترجيح الصحيح.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    with transaction.atomic():
        # تمرير الترجيح إلى محرك الفرز (تحويل الدرجة إلى APPROVE مع تثبيت winning_tier إذا كانت درجة اعتماد)
        if tie_choice in ('DIAMOND', 'GOLD', 'SILVER', 'BRONZE'):
            ballot.tally_results(chairperson_tie_break=tie_choice)
            if ballot.final_result == 'TIE_PENDING_CHAIRPERSON':
                ballot.tally_results(chairperson_tie_break='APPROVE')
                ballot.winning_tier = tie_choice
                ballot.final_result = 'APPROVED_BY_CHAIR_TIEBREAK'
                ballot.save(update_fields=['winning_tier', 'final_result'])
        elif tie_choice == 'DENIED':
            ballot.tally_results(chairperson_tie_break='REJECT')
        else:
            ballot.tally_results(chairperson_tie_break=tie_choice)

        tie_note = f"\n[ترجيح رئيس المجلس — المادة 6]: البند ({ballot.title}) -> {ballot.get_final_result_display_ar()}"
        meeting.minutes_summary = (meeting.minutes_summary or '') + tie_note
        meeting.save(update_fields=['minutes_summary'])

        official_minutes = getattr(meeting, 'official_minutes', None)
        if official_minutes:
            official_minutes.decisions_record = (official_minutes.decisions_record or '') + tie_note
            official_minutes.save(update_fields=['decisions_record'])

        record_audit_log(
            user=request.user,
            action='PHASE3_CHAIRMAN_RESOLVED_BALLOT_TIE',
            target_model='CouncilBallot',
            target_id=ballot.pk,
            details=f"استخدام الصوت المرجّح لرئيس المجلس في الجلسة ({meeting.meeting_number}) للبند ({ballot.title}): {ballot.get_final_result_display_ar()}",
            request=request,
        )

    messages.success(request, f"تم اعتماد ترجيح رئيس المجلس بنجاح: {ballot.get_final_result_display_ar()}.")
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


# ==============================================================================
# 10. STEP 3.9: CHAIRMAN ISSUES OFFICIAL FINAL ACCREDITATION DECISION
# ==============================================================================

@login_required
def chairman_issue_final_decision(request, app_pk):
    """
    ONLY COUNCIL_CHAIRMAN issues the official Final Accreditation Decision after reviewing
    the concluded session's voting results. Generates Digital Certificate if accredited.
    CB-3 / CB-6:
      - Enforces immutable terminal lock (cannot overwrite an already-issued decision).
      - Enforces ballot outcome alignment when a ballot exists for (meeting, application).
      - Uses absolute QR verification URL, calendar-anniversary expiry, and records status history.
    """
    from apps.operations.deadline_engine import calculate_calendar_anniversary
    from apps.accreditation.models import ApplicationStatusHistory
    from .views import allowed_decision_types_for_ballot

    if not is_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إصدار القرار النهائي للاعتماد بناءً على نتائج التصويت مخصص حصراً لرئيس مجلس الاعتماد."
        )

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=app_pk,
    )
    dossier = getattr(application, 'council_dossier', None)
    if not dossier or not dossier.docketed_meeting:
        messages.error(request, "هذا الملف غير مدرج في جلسة لمجلس الإدارة بعد.")
        return redirect('decisions:phase3_dossier_detail', app_pk=app_pk)

    # CB-3: Immutable Decision Lock — finalized accreditation decrees cannot be overwritten silently
    if dossier.status == CouncilEvaluationDossier.DossierStatus.DECIDED or AccreditationDecision.objects.filter(application=application).exists():
        return HttpResponseForbidden(
            "تم إصدار القرار النهائي لمجلس الاعتماد لهذا الطلب مسبقاً وهو مقفل قانونياً؛ لا يجوز تعديله إلا عبر مسار التظلم والطعن الرسمي."
        )

    meeting = dossier.docketed_meeting
    if meeting.status not in [
        CouncilMeeting.MeetingStatus.ADJOURNED,
        CouncilMeeting.MeetingStatus.COMPLETED,
        CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
    ]:
        messages.error(request, "لا يمكن إصدار القرار النهائي قبل إنهاء الجلسة وفرز نتائج التصويت.")
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    ballot = CouncilBallot.objects.filter(meeting=meeting, application=application).order_by('-closed_at').first()

    if request.method == 'POST':
        decision_type = request.POST.get('decision_type', '').strip()
        accreditation_tier = request.POST.get('accreditation_tier', '').strip()
        decree_number = request.POST.get('decree_number', '').strip() or f"قرار-مجلس-{timezone.now().year}-{application.pk:04d}"
        validity_years_str = request.POST.get('validity_years', '5').strip()
        justifications = request.POST.get('legal_justifications', '').strip()
        corrective = request.POST.get('corrective_requirements', '').strip()

        if decision_type not in dict(AccreditationDecision.DecisionType.choices):
            messages.error(request, "يرجى اختيار نوع قرار اعتماد صحيح.")
            return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

        # CB-3: Strict Ballot Outcome Integrity Check whenever a ballot exists for this application
        if ballot is not None:
            if ballot.status != CouncilBallot.BallotStatus.CLOSED:
                return HttpResponseForbidden("لا يمكن إصدار القرار قبل إغلاق الاقتراع وفرز الأصوات.")
            if ballot.final_result == 'TIE_PENDING_CHAIRPERSON':
                return HttpResponseForbidden("نتيجة الاقتراع متعادلة وتنتظر ترجيح رئيس المجلس قبل إصدار القرار.")
            allowed_types = allowed_decision_types_for_ballot(ballot)
            if allowed_types and decision_type not in allowed_types:
                return HttpResponseForbidden(
                    f"مخالفة لنتيجة تصويت المجلس: نوع القرار المطلوب ({decision_type}) لا يتطابق مع نتيجة الاقتراع المفرزة ({ballot.final_result})."
                )

        if AccreditationDecision.objects.filter(decree_number=decree_number).exists():
            messages.error(request, f"رقم القرار ({decree_number}) مسجل مسبقاً؛ يرجى إدخال رقم قرار فريد.")
            return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

        # Resolve Accreditation Tier (defaults to ballot.winning_tier when accredited)
        if decision_type in [
            AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
        ]:
            if accreditation_tier not in dict(AccreditationTier.choices):
                accreditation_tier = (ballot.winning_tier if ballot else '') or ''
        else:
            accreditation_tier = ''

        from datetime import timedelta
        from .tier_utils import get_official_validity_and_decision
        _, default_official_years = get_official_validity_and_decision(accreditation_tier)
        if not validity_years_str or validity_years_str == '5':
            if decision_type in (
                AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
            ):
                validity_years = default_official_years if accreditation_tier else (
                    7 if decision_type == AccreditationDecision.DecisionType.FULL_ACCREDITATION else 4
                )
            else:
                validity_years = 0
        else:
            try:
                validity_years = max(0, int(validity_years_str))
            except ValueError:
                validity_years = default_official_years if accreditation_tier else (
                    7 if decision_type == AccreditationDecision.DecisionType.FULL_ACCREDITATION else 4
                )

        deficit_severity = request.POST.get('deficit_severity', '').strip().upper()
        if deficit_severity not in ('SEVERE', 'MODERATE'):
            deficit_severity = ''
        unmet_standards = request.POST.get('unmet_standards_summary', '').strip()
        required_actions = request.POST.get('required_actions_for_accreditation', '').strip()

        today = timezone.now().date()
        is_denied_dec = (decision_type == AccreditationDecision.DecisionType.DENIED)
        start_dt = today if decision_type in [
            AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
        ] else None
        expiry_dt = calculate_calendar_anniversary(start_dt, validity_years) if (start_dt and validity_years > 0) else None

        votes_for = ballot.votes_approve_count if ballot else 0
        votes_against = ballot.votes_reject_count if ballot else 0
        tier_display = dict(AccreditationTier.choices).get(accreditation_tier, '')
        tier_clause = f" — الدرجة الممنوحة: [{tier_display}]" if tier_display else ""

        with transaction.atomic():
            decision = AccreditationDecision.objects.create(
                application=application,
                meeting=meeting,
                decision_type=decision_type,
                accreditation_tier=accreditation_tier,
                decree_number=decree_number,
                decision_date=today,
                validity_years=validity_years,
                start_date=start_dt,
                expiry_date=expiry_dt,
                legal_justifications=justifications or f"بناءً على نتائج التصويت في الجلسة ({meeting.meeting_number}) (مؤيد: {votes_for} / معارض: {votes_against}){tier_clause}.",
                corrective_requirements=corrective,
                deficit_severity=(deficit_severity or AccreditationDecision.DeficitSeverity.MODERATE) if is_denied_dec else '',
                unmet_standards_summary=unmet_standards if is_denied_dec else '',
                required_actions_for_accreditation=required_actions if is_denied_dec else '',
                referred_to_minister_at=timezone.now() if is_denied_dec else None,
                reapplication_blocked_until=(today + timedelta(days=365)) if is_denied_dec else None,
                votes_in_favor=votes_for,
                votes_against=votes_against,
            )

            # Generate official Digital Certificate & AUTOMATICALLY publish to National Registry + QR
            # القفل المالي الصارم للدفعة الثالثة (30%): للطلبات الخاضعة لدورة الدفعات الثلاث الآلية
            cert = None
            cert_blocked_for_inst3 = False
            if decision_type in [
                AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
            ]:
                from apps.operations.models import Invoice as OpInvoice
                from apps.operations.fee_service import is_certificate_financially_cleared, issue_installment_invoice
                uses_installment_cycle = (
                    application.status == ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
                    or application.invoices.filter(
                        installment_stage__in=[
                            OpInvoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
                            OpInvoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT,
                            OpInvoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
                        ]
                    ).exists()
                )
                if uses_installment_cycle and not is_certificate_financially_cleared(application):
                    cert_blocked_for_inst3 = True
                    issue_installment_invoice(application, OpInvoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
                    application.status = ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
                    application.current_stage = StageChoices.STAGE_6
                    application.save(update_fields=['status', 'current_stage', 'updated_at'])
                    messages.warning(
                        request,
                        "تم إصدار قرار المجلس ومطالبة الدفعة الثالثة (30%) آلياً — إصدار الشهادة الرسمية مقفل "
                        "حتى تأكيد براءة الذمة النهائية من مدير عام الشؤون المالية."
                    )
                else:
                    now_ts = timezone.now()
                    cert, created_cert = AccreditationCertificate.objects.get_or_create(
                        decision=decision,
                        defaults={
                            'national_registry_code': f"CAQA-CERT-{now_ts.year}-{application.pk:04d}",
                            'issue_date': today,
                            'status': AccreditationCertificate.CertificateStatus.ACTIVE,
                            'chairman_signed_by': request.user,
                            'chairman_signed_at': now_ts,
                            'is_published_in_registry': True,
                            'published_in_registry_at': now_ts,
                            'published_in_registry_by': request.user,
                            'registry_verification_notes': (
                                f"تم الإدراج والتنفيذ التلقائي الفوري في السجل الوطني للاعتماد ورمز QR "
                                f"بموجب قرار مجلس الإدارة رقم ({decree_number}){tier_clause}."
                            ),
                        }
                    )
                    if not created_cert:
                        cert.chairman_signed_by = request.user
                        cert.chairman_signed_at = now_ts
                        cert.is_published_in_registry = True
                        cert.published_in_registry_at = cert.published_in_registry_at or now_ts
                        cert.published_in_registry_by = cert.published_in_registry_by or request.user
                    cert.generate_qr_code(request.build_absolute_uri(f"/decisions/verify/{cert.certificate_uuid}/"))
                    cert.save()

                    record_audit_log(
                        user=request.user,
                        action='CERTIFICATE_AUTO_PUBLISHED_TO_NATIONAL_REGISTRY',
                        target_model='AccreditationCertificate',
                        target_id=cert.pk,
                        details=(
                            f"تنفيذ تلقائي فوري في السجل الوطني ورمز QR للشهادة ({cert.national_registry_code}) "
                            f"لـ ({application.institution.name}){tier_clause}."
                        ),
                        request=request,
                    )

                    # Instantly synchronize newly issued tiered certificate into My Library (مكتبتي)
                    try:
                        from apps.accounts.library_service import sync_system_assets_to_library
                        sync_system_assets_to_library()
                    except Exception:
                        pass

                    # Auto-draft External Track Notices (Ministry of Higher Education + Medical Council if medical track)
                    from apps.decisions.models import AccreditationExternalNotice
                    from apps.accreditation.models import AccreditationTrackType

                    target_label = (
                        f"برنامج ({application.program.name}) بجامعة ({application.institution.name})"
                        if application.program else f"مؤسسة ({application.institution.name})"
                    )
                    ministry_notice_num = f"EXT-MOHE-{now_ts.year}-{application.pk:04d}"
                    AccreditationExternalNotice.objects.get_or_create(
                        decision=decision,
                        target_authority_type=AccreditationExternalNotice.AuthorityType.MINISTRY_HIGHER_ED,
                        defaults={
                            'certificate': cert,
                            'notice_number': ministry_notice_num,
                            'target_authority_name': 'معالي وزير التعليم العالي والبحث العلمي',
                            'memo_subject': f"إخطار رسمي بصدور قرار الاعتماد الأكاديمي لـ {target_label}",
                            'memo_body': (
                                f"معالي وزير التعليم العالي والبحث العلمي المحترم،\n"
                                f"تحية طيبة وبعد،\n"
                                f"نرفق لمعاليكم صورة طبق الأصل من قرار مجلس الاعتماد الأكاديمي رقم ({decree_number}) "
                                f"بتاريخ ({today}) وشهادة الاعتماد رقم ({cert.national_registry_code}) القاضي بمنح "
                                f"[{decision.get_decision_type_display()}] لـ {target_label} لمدة ({validity_years}) سنوات "
                                f"(من {start_dt} حتى {expiry_dt})؛ وذلك للتكرم بالتوجيه بإدراجه ضمن قوائم التعليم العالي المعتمد رسمياً وتحديث بيانات التنسيق والقبول."
                            ),
                            'status': AccreditationExternalNotice.NoticeStatus.DRAFT_BY_SECGEN,
                        }
                    )

                    if application.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
                        med_notice_num = f"EXT-MED-{now_ts.year}-{application.pk:04d}"
                        AccreditationExternalNotice.objects.get_or_create(
                            decision=decision,
                            target_authority_type=AccreditationExternalNotice.AuthorityType.SUPREME_MEDICAL_COUNCIL,
                            defaults={
                                'certificate': cert,
                                'notice_number': med_notice_num,
                                'target_authority_name': 'رئيس المجلس الطبي الأعلى',
                                'memo_subject': f"إخطار رسمي بالاعتماد البرامجي الطبي لـ {target_label}",
                                'memo_body': (
                                    f"الأخ/ رئيس المجلس الطبي الأعلى المحترم،\n"
                                    f"نحيطكم علماً بصدور قرار مجلس الاعتماد الأكاديمي رقم ({decree_number}) "
                                    f"بمنح [{decision.get_decision_type_display()}] لـ {target_label} بموجب الشهادة رقم ({cert.national_registry_code}) "
                                    f"السارية حتى ({expiry_dt})؛ وذلك للاعتماد والعمل بموجبه في سجلاتكم المهنية."
                                ),
                                'status': AccreditationExternalNotice.NoticeStatus.DRAFT_BY_SECGEN,
                            }
                        )

            # Map final ApplicationStatus (إبقاء الطلب بانتظار الدفعة الثالثة إن لم تكتمل براءة الذمة المالية)
            if not cert_blocked_for_inst3:
                status_map = {
                    AccreditationDecision.DecisionType.FULL_ACCREDITATION: ApplicationStatus.FULL_ACCREDITATION,
                    AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION: ApplicationStatus.CONDITIONAL_ACCREDITATION,
                    AccreditationDecision.DecisionType.POSTPONED: ApplicationStatus.DENIED,
                    AccreditationDecision.DecisionType.DENIED: ApplicationStatus.DENIED,
                }
                application.status = status_map[decision_type]
                application.current_stage = StageChoices.STAGE_7 if decision_type in [
                    AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                    AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
                ] else StageChoices.STAGE_6
                application.save(update_fields=['status', 'current_stage'])

            dossier.status = CouncilEvaluationDossier.DossierStatus.DECIDED
            dossier.save(update_fields=['status', 'updated_at'])

            CouncilAgendaItem.objects.filter(meeting=meeting, application=application).update(
                status=CouncilAgendaItem.ItemStatus.DECIDED
            )

            final_rep = getattr(application, 'final_evaluation_report', None)
            if final_rep:
                final_rep.workflow_stage = FinalExternalEvaluationReport.WorkflowStep.DISCUSSED_IN_COUNCIL
                final_rep.council_discussion_date = today
                final_rep.save(update_fields=['workflow_stage', 'council_discussion_date'])

            record_audit_log(
                user=request.user,
                action='PHASE3_FINAL_DECISION_ISSUED',
                target_model='AccreditationDecision',
                target_id=decision.pk,
                details=f"إصدار القرار النهائي ({decision.get_decision_type_display()}) برقم ({decree_number}) للطلب ({application.application_number}).",
                request=request,
            )

            # Parallel Track Notifications (Execution & Public Promulgation)
            # 1) University Trio: Certificate signed & ready for download
            uni_url = f"/decisions/certificate/{cert.pk}/" if cert else f"/accreditation/{application.pk}/"
            for recip in _dedupe_users(get_university_decision_trio(application)):
                send_notification(
                    user=recip,
                    title=f"صدور وتوقيع قرار وشهادة الاعتماد الأكاديمي ({decree_number})",
                    message=(
                        f"وقع رئيس مجلس الاعتماد الأكاديمي القرار النهائي رقم ({decree_number}) "
                        f"لـ ({application.institution.name}): [{decision.get_decision_type_display()}]. "
                        + (f"الشهادة رقم ({cert.national_registry_code}) جاهزة للعرض والتحميل، وجارٍ تفعيل نشرها في السجل الوطني عبر الأمانة العامة." if cert else "")
                    ),
                    url=uni_url,
                )

            # 2) General Secretariat (SecGen + DG Accreditation + Secretariat): Execute Registry Publication & External Ministry Notice
            sec_roles = [
                User.Roles.COUNCIL_SECRETARY_GENERAL,
                User.Roles.DG_ACCREDITATION,
                User.Roles.COUNCIL_SECRETARY,
            ]
            sec_users = list(User.objects.filter(role__in=sec_roles, is_active=True, approval_status=User.ApprovalStatus.APPROVED))
            for s_user in _dedupe_users(sec_users):
                s_url = (
                    "/accreditation/secgen-hub/?section=4"
                    if s_user.role == User.Roles.COUNCIL_SECRETARY_GENERAL
                    else ("/accreditation/dg-accreditation-hub/?section=3" if s_user.role == User.Roles.DG_ACCREDITATION else "/accreditation/secretariat-hub/?section=7")
                )
                send_notification(
                    user=s_user,
                    title=f"تكليف بالتنفيذ والإشهار: قرار الاعتماد ({decree_number})",
                    message=(
                        f"وقع رئيس المجلس القرار النهائي رقم ({decree_number}) لـ ({application.institution.name}) "
                        f"[{decision.get_decision_type_display()}]. يرجى مراجعة بيانات الشهادة وتفعيل النشر في السجل الوطني ورمز QR، "
                        f"واستكمال مسودة مذكرة الإخطار لوزارة التعليم العالي والجهات السيادية."
                    ),
                    url=s_url,
                )

            # Auto-activate Stage 1 of the 6-Stage Continuous Improvement & Surveillance Cycle (A1)
            if decision_type in [
                AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
            ]:
                from apps.surveillance.cycle_service import auto_activate_improvement_cycle
                auto_activate_improvement_cycle(decision, actor=request.user, request=request, notify=True)

            # 3) Media Director: Heads-up to track prerequisites before public press release
            if cert:
                media_users = list(User.objects.filter(role=User.Roles.MEDIA_DIRECTOR, is_active=True, approval_status=User.ApprovalStatus.APPROVED))
                for m_user in media_users:
                    send_notification(
                        user=m_user,
                        title=f"قرار اعتماد جديد بانتظار استكمال شروط الإعلان العام ({decree_number})",
                        message=(
                            f"صدر القرار رقم ({decree_number}) وشهادة ({cert.national_registry_code}) لـ ({application.institution.name}). "
                            f"سيتم تفعيل زر نشر البيان الصحفي تلقائياً فور استكمال النشر في السجل الوطني وإخطار وزارة التعليم العالي."
                        ),
                        url="/decisions/media-hub/?section=1",
                    )

        messages.success(
            request,
            f"تم توقيع وإصدار القرار النهائي ({decision.get_decision_type_display()}) برقم ({decree_number}) بنجاح، وبدأت مرحلة التنفيذ والإشهار في المسارين الداخلي والخارجي."
        )

    if request.POST.get('from_hub'):
        return redirect('/decisions/chairman-hub/?section=1&sub=5')
    return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)


# ==============================================================================
# 11. OFFICIAL PRINTABLE SESSION VOTING RESULTS & ANALYTICS REPORT
# ==============================================================================

@login_required
def phase3_session_results_report(request, meeting_pk):
    """
    Official Printable Council Session Voting Results Report (تقرير نتائج التصويت ومداولات الجلسة):
    Shows exact counts & percentages (%) for Gold, Silver, Bronze, Good, and Denied votes,
    the winning accreditation tier, anonymized member observations & recommendations,
    and direct decision issuance status/actions for the Council Chairman.
    """
    meeting = get_object_or_404(
        CouncilMeeting.objects.select_related('chairperson_user', 'secretary_user'),
        pk=meeting_pk,
    )
    user = request.user
    is_invited_or_attendee = CouncilMeetingAttendance.objects.filter(meeting=meeting, member=user).exists()
    is_authorized = bool(
        user.is_superuser
        or is_invited_or_attendee
        or user.role in [
            User.Roles.COUNCIL_CHAIRMAN,
            User.Roles.COUNCIL_VICE_CHAIRMAN,
            User.Roles.COUNCIL_SECRETARY_GENERAL,
            User.Roles.COUNCIL_SECRETARY,
            User.Roles.ADMIN,
        ]
    )
    if not is_authorized:
        return HttpResponseForbidden(
            "غير مصرح لك بالاطلاع على تقرير نتائج التصويت لهذه الجلسة."
        )

    from .session_pipeline_service import build_panel_proposal_vote_analytics

    attendances = list(meeting.attendances.select_related('member').all())
    agenda_items = meeting.agenda_items.select_related(
        'application__institution',
        'application__program__college',
        'evaluation_dossier',
        'panel_proposal__application__institution',
        'panel_proposal__application__program',
        'registry_grievance__institution',
    ).prefetch_related(
        'ballots',
        'discussions__speaker',
        'panel_proposal__proposed_members__user',
        'panel_proposal__proposed_members__board_votes__voter',
    ).all()

    report_items = []
    for item in agenda_items:
        ballot = item.ballots.order_by('-closed_at', '-opened_at').first()
        analytics = ballot.get_tier_analytics() if ballot else None
        panel_analytics = (
            build_panel_proposal_vote_analytics(item.panel_proposal, meeting=meeting)
            if item.panel_proposal_id else None
        )
        decision_obj = (
            getattr(item.application, 'council_decision', None)
            if (item.application_id and not item.registry_grievance_id and not item.panel_proposal_id)
            else None
        )
        cert_obj = getattr(decision_obj, 'certificate', None) if decision_obj else None
        report_items.append({
            'item': item,
            'ballot': ballot,
            'analytics': analytics,
            'panel_proposal': item.panel_proposal,
            'panel_analytics': panel_analytics,
            'decision': decision_obj,
            'certificate': cert_obj,
            'discussions': list(item.discussions.all()),
        })

    sec_general_user = User.objects.filter(
        role=User.Roles.COUNCIL_SECRETARY_GENERAL, is_active=True
    ).first()
    chairman_user = meeting.chairperson_user or User.objects.filter(
        role=User.Roles.COUNCIL_CHAIRMAN, is_active=True
    ).first()

    can_issue_decisions = bool(
        is_chairman(user)
        and meeting.status in [
            CouncilMeeting.MeetingStatus.ADJOURNED,
            CouncilMeeting.MeetingStatus.COMPLETED,
            CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
        ]
    )

    return render(request, 'decisions/phase3_session_results_report.html', {
        'meeting': meeting,
        'attendances': attendances,
        'confirmed_count': meeting.confirmed_attendance_count(),
        'required_quorum': meeting.effective_quorum_required(),
        'quorum_met': meeting.is_quorum_met(),
        'report_items': report_items,
        'chairman_user': chairman_user,
        'sec_general_user': sec_general_user,
        'can_issue_decisions': can_issue_decisions,
        'accreditation_tiers': AccreditationTier.choices,
        'official_minutes': getattr(meeting, 'official_minutes', None),
    })
