"""
مسار المرحلتين الرابعة والخامسة المحدّث لدورة الاعتماد الأكاديمي (مجلس الاعتماد الأكاديمي اليمني):
=================================================================================================
المرحلة الرابعة (الفحص والمراجعة المكتبية الفنية):
  1. صفحة موحّدة لعرض التقييم الذاتي والشواهد على مستوى كل معيار ومؤشر ودليل لفريق التقييم الخارجي.
  2. إصدار «التقرير الأولي للمراجعة الخارجية» ورفعه إلى مدير عام الاعتماد والترخيص، وإرسال ملاحظات
     الفريق للجامعة مع مهلة استكمال اختيارية تُغلق قبل الزيارة الميدانية لضمان استقرار النسخة.

المرحلة الخامسة (الدفعة الثانية 40% والزيارة الميدانية وحق الرد والتقرير النهائي):
  1. إصدار مطالبة «الدفعة الثانية (40%)» آلياً -> سداد الجامعة -> مطابقة مدير عام الشؤون المالية
     وإصدار السند المالي وإتاحة أوامر الصرف لمستحقات فريق التقييم والزيارة الميدانية.
  2. إعداد «خطة الزيارة الميدانية» بواسطة مدير عام الاعتماد والترخيص (مقفلة مالياً حتى سداد الدفعة 2)
     وإرسالها إلى كلٍّ من فريق التقييم الخارجي والجامعة.
  3. تنفيذ الزيارة الميدانية الموثّقة (اللقاء التحضيري، مطابقة الوثائق، مقابلات الطلبة والخريجين
     واللجان، معاينة المعامل والقاعات ومواقع التدريب السريري، والتوصيات التطويرية).
  4. إصدار مسودة تقرير الزيارة الميدانية -> ممارسة الجامعة «حق الرد الميداني» -> إصدار
     «التقرير النهائي للزيارة الميدانية» وإرساله إلى مدير عام الاعتماد والترخيص.
"""
from datetime import date as _date, timedelta
from decimal import Decimal, InvalidOperation
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.core.exceptions import ValidationError

from apps.accounts.models import User, record_audit_log, send_notification
from apps.operations.models import Invoice, FinancialDisbursement
from apps.operations.fee_service import (
    issue_installment_invoice,
    confirm_invoice_payment,
)
from apps.site_visits.models import (
    SiteVisitSchedule,
    FacilityInspection,
    StakeholderInterview,
    AccreditationVisitRecord,
)
from apps.standards.models import (
    AcademicSector,
    AccreditationTrackType,
    RubricEvaluationLevel,
    StandardCategory,
    StandardIndicator,
    StandardRequiredEvidence,
)
from apps.standards.scoring_engine import (
    compute_application_weighted_scores,
    get_effective_indicator_max_scores,
)
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    SelfStudyIndicatorResponse,
    SelfStudyEvidenceChecklistItem,
    IndicatorEvaluationScore,
    StandardCategoryEvaluationSummary,
    EvidenceDocument,
    PreliminaryDeskReviewTeam,
    ReviewerClarificationRequest,
    ReviewerDeskReport,
    ExternalReviewReport,
    FinalExternalEvaluationReport,
    TechnicalSupportEngagement,
    ConflictOfInterestDeclaration,
    TechnicalReportReviewCommittee,
)
from .workflow import WorkflowEngine
from .phase1_views import (
    is_authorized_quality_officer,
    is_authorized_university_president,
    is_authorized_dg_accreditation,
    is_authorized_dg_finance,
    get_university_presidents_for_app,
    get_quality_officers_for_app,
    get_dg_accreditation_users,
    get_dg_finance_users,
)
from .caqa_phase1_views import (
    _dedupe,
    is_authorized_chairman,
    get_council_chairman_users,
    get_secretary_general_users,
)
from .caqa_phase3_views import _get_active_voting_board_members


LOCKED_EVALUATION_STATUSES = {
    ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
    ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING,
    ApplicationStatus.FINAL_REPORT_READY,
    ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
    ApplicationStatus.IN_COUNCIL_REVIEW,
    ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT,
    ApplicationStatus.FULL_ACCREDITATION,
    ApplicationStatus.CONDITIONAL_ACCREDITATION,
    ApplicationStatus.CERTIFICATE_ISSUED,
    ApplicationStatus.DENIED,
    ApplicationStatus.REJECTED,
    ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED,
    ApplicationStatus.INELIGIBLE_1Y_COOLDOWN,
}


def _block_if_evaluation_locked(application):
    """قفل صارم يمنع تعديل درجات التقييم أو الشواهد أو معاينات الزيارة بعد تسليم التقرير أو إحالة الطلب للمجلس."""
    if application.status in LOCKED_EVALUATION_STATUSES:
        return HttpResponseForbidden(
            "ملف التقييم مقفل رسمياً: لا يمكن تعديل الدرجات أو الشواهد أو أعمال الزيارة بعد رفع التقرير "
            "أو انتقال الطلب لمرحلة المراجعة الفنية أو جلسة مجلس الإدارة."
        )
    return None


def _has_verified_clean_panel_access(user, application, team):
    """
    قفل النزاهة وتضارب المصالح الصارم للمرحلتين الرابعة والخامسة:
    - يجب أن يكون الملف قد أُطلق رسمياً للفريق (`dossier_dispatched_to_team=True`).
    - يُحظر أي عضو شارك في فريق الدعم الفني لنفس الطلب (`COI Firewall`).
    - يُحظر أي عضو أقرّ بوجود تعارض مصالح أو لم يوقّع إقرار النزاهة النظيف بعد.
    """
    if not team or not team.dossier_dispatched_to_team:
        return False
    if user.id in TechnicalSupportEngagement.get_conflicted_user_ids(application):
        return False
    if ConflictOfInterestDeclaration.objects.filter(
        application=application,
        reviewer=user,
        is_conflict_acknowledged=True,
    ).exists():
        return False
    has_clean_decl = ConflictOfInterestDeclaration.objects.filter(
        application=application,
        reviewer=user,
        is_conflict_acknowledged=False,
    ).exists()
    has_signed_member = team.members.filter(user=user, conflict_of_interest_signed=True).exists()
    return has_clean_decl or has_signed_member


def _is_prelim_desk_team_member(user, application):
    """
    المرحلة (ت): يتحقق هل المستخدم عضو في «فريق المراجعة المكتبية الأولية» الذي شكّله رئيس المجلس.
    ضابط صارم: مدير عام الاعتماد والترخيص لا يتولى الفحص المكتبي الأولي في المرحلة (ت).
    """
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if user.role == User.Roles.DG_ACCREDITATION:
        return False
    prelim = getattr(application, 'preliminary_desk_team', None)
    if not prelim:
        return False
    if user.id in TechnicalSupportEngagement.get_conflicted_user_ids(application):
        return False
    return prelim.is_member(user)


def _is_council_coordinator(user, application):
    """يتحقق هل المستخدم هو منسّق المجلس المعيّن للمرحلة (ت) مع المؤسسة."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    prelim = getattr(application, 'preliminary_desk_team', None)
    if prelim and prelim.council_coordinator_id == user.id:
        return True
    return bool(application.council_coordinator_id and application.council_coordinator_id == user.id)


def _is_stage_t_prelim_mode(application):
    """هل الطلب يعمل حالياً ضمن مسار المرحلة (ت) الرسمي بفريق المراجعة الأولية المشكّل من رئيس المجلس؟"""
    return bool(
        getattr(application, 'preliminary_desk_team', None) is not None
        and application.status in (
            ApplicationStatus.TECHNICAL_DESK_REVIEW,
            ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
        )
    )


def _is_panel_member(user, application):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    # في المرحلة (ت) يكون الفحص المكتبي والتقرير الأولي حصراً على فريق المراجعة الأولية المشكّل من رئيس المجلس
    if _is_stage_t_prelim_mode(application):
        return _is_prelim_desk_team_member(user, application)
    team = getattr(application, 'review_team', None)
    if not team:
        return False
    is_member = team.chairperson_id == user.id or team.members.filter(user=user).exists()
    if not is_member:
        return False
    return _has_verified_clean_panel_access(user, application, team)


def _is_panel_chair(user, application):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    team = getattr(application, 'review_team', None)
    if not team or team.chairperson_id != user.id:
        return False
    return _has_verified_clean_panel_access(user, application, team)


def _get_panel_users(application):
    team = getattr(application, 'review_team', None)
    if not team:
        return []
    users = [team.chairperson] if team.chairperson_id else []
    users.extend(m.user for m in team.members.select_related('user').all())
    return _dedupe(users)


def _can_view_phase4_5(user, application):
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
        User.Roles.DG_FINANCE_ADMIN,
        User.Roles.ADMIN,
    ]:
        return True
    if _is_panel_member(user, application) or _is_prelim_desk_team_member(user, application):
        return True
    if application.council_coordinator_id and application.council_coordinator_id == user.id:
        return True
    return (
        is_authorized_quality_officer(user, application)
        or is_authorized_university_president(user, application)
    )


@login_required
def caqa_phase4_5_console(request, pk):
    """
    الواجهة الموحدة للمرحلتين الرابعة والخامسة:
    - المراجعة المكتبية الموحدة لكل معيار ومؤشر ودليل + التقرير الأولي ومهلة استكمال الجامعة
    - الدفعة الثانية الآلية (40%) ومطابقة المالية وأوامر صرف المستحقات
    - خطة الزيارة الميدانية + تنفيذ المعاينة والمقابلات + مسودة التقرير + حق الرد + التقرير النهائي.
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'standard_version', 'review_team__chairperson'
        ),
        pk=pk,
    )
    if not _can_view_phase4_5(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على المرحلتين الرابعة والخامسة لهذا الطلب.")

    ssr = getattr(application, 'self_study_report', None)
    categories = application.get_applicable_categories()
    responses_map = (
        {r.indicator_id: r for r in SelfStudyIndicatorResponse.objects.filter(report=ssr)}
        if ssr else {}
    )
    evidences_by_ind = {}
    for ev in EvidenceDocument.objects.filter(application=application).select_related('indicator').order_by('code'):
        evidences_by_ind.setdefault(ev.indicator_id, []).append(ev)

    has_labs = ssr.has_program_labs if ssr else True
    weighted_results = compute_application_weighted_scores(application, has_labs=has_labs)
    weighted_by_cat = {c['category'].id: c for c in weighted_results['categories']}

    my_scores_map = {
        sc.indicator_id: sc
        for sc in IndicatorEvaluationScore.objects.filter(application=application, evaluator=request.user)
    }
    all_scores_by_ind = {}
    for sc in IndicatorEvaluationScore.objects.filter(application=application).select_related('evaluator'):
        all_scores_by_ind.setdefault(sc.indicator_id, []).append(sc)

    checklist_map = {
        c.required_evidence_id: c
        for c in SelfStudyEvidenceChecklistItem.objects.filter(application=application).select_related('required_evidence', 'verified_by')
    }
    cat_summaries_map = {
        s.category_id: s
        for s in StandardCategoryEvaluationSummary.objects.filter(application=application).select_related('updated_by')
    }

    prog_sector = AcademicSector.GENERAL
    if application.program_id and getattr(application.program, 'academic_sector', None):
        prog_sector = application.program.academic_sector
    elif application.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
        prog_sector = AcademicSector.MEDICAL_HEALTH

    unified_standards = []
    for cat in categories:
        eff_map = get_effective_indicator_max_scores(cat, academic_sector=prog_sector, has_labs=has_labs)
        rows = []
        for ind in cat.indicators.all().order_by('order', 'code'):
            if ind.id not in eff_map:
                continue
            rows.append({
                'indicator': ind,
                'effective_max_score': eff_map[ind.id],
                'response': responses_map.get(ind.id),
                'evidences': evidences_by_ind.get(ind.id, []),
                'my_score': my_scores_map.get(ind.id),
                'all_scores': all_scores_by_ind.get(ind.id, []),
            })
        req_ev_rows = []
        for rev in cat.required_evidences.filter(is_active=True).order_by('order', 'code'):
            if (
                application.track == AccreditationTrackType.PROGRAMMATIC
                and rev.applicable_sector != AcademicSector.GENERAL
                and prog_sector != AcademicSector.GENERAL
                and rev.applicable_sector != prog_sector
            ):
                continue
            req_ev_rows.append({'required': rev, 'item': checklist_map.get(rev.id)})

        unified_standards.append({
            'category': cat,
            'rows': rows,
            'weighted': weighted_by_cat.get(cat.id),
            'summary': cat_summaries_map.get(cat.id),
            'required_evidences': req_ev_rows,
        })

    desk_report = getattr(application, 'reviewer_desk_report', None)
    inst2_invoice = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT,
    ).order_by('-issued_at').first()
    disbursements = list(
        FinancialDisbursement.objects.filter(application=application).select_related('recipient_user', 'approved_by')
    )
    site_visit = getattr(application, 'site_visit', None)
    inspections = list(site_visit.facility_inspections.select_related('inspector').all()) if site_visit else []
    interviews = list(site_visit.interviews.select_related('conducted_by').all()) if site_visit else []
    ext_report = getattr(application, 'external_report', None)
    final_eval_report = getattr(application, 'final_evaluation_report', None)
    tech_review_committee = getattr(application, 'technical_report_review', None)
    board_members_for_review = _get_active_voting_board_members()

    user = request.user
    is_panel = _is_panel_member(user, application)
    is_chair = _is_panel_chair(user, application)
    is_council_chair = is_authorized_chairman(user)
    is_dg_acc = is_authorized_dg_accreditation(user)
    is_dg_fin = is_authorized_dg_finance(user)
    is_uni = is_authorized_quality_officer(user, application) or is_authorized_university_president(user, application) or user.is_superuser
    is_tech_committee_member = bool(
        tech_review_committee and (
            tech_review_committee.chair_member_id == user.id
            or tech_review_committee.committee_members.filter(pk=user.pk).exists()
        )
    )

    from .internal_qa_bridge import build_internal_qa_snapshot
    internal_qa_snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )

    preliminary_team = getattr(application, 'preliminary_desk_team', None)
    is_stage_t_mode = _is_stage_t_prelim_mode(application)
    is_council_coord = _is_council_coordinator(user, application)
    is_prelim_chair = bool(preliminary_team and preliminary_team.chair_user_id == user.id)
    prelim_days_remaining = None
    if preliminary_team and preliminary_team.preliminary_due_date:
        prelim_days_remaining = (preliminary_team.preliminary_due_date - timezone.localdate()).days
    clarification_requests = list(
        ReviewerClarificationRequest.objects.filter(application=application)
        .select_related('requested_by')
        .order_by('-created_at')[:15]
    )

    unscheduled_visits = list(
        AccreditationVisitRecord.objects.filter(
            application=application,
            visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
        ).order_by('-start_date')[:10]
    )
    uni_coordinator_candidates = list(
        User.objects.filter(
            institution_id=application.institution_id,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('role', 'first_name')
    )
    final_report_14d_deadline = None
    final_report_days_remaining = None
    if final_eval_report and final_eval_report.delivery_deadline_date:
        final_report_14d_deadline = final_eval_report.delivery_deadline_date
        final_report_days_remaining = (final_report_14d_deadline - timezone.localdate()).days
    elif site_visit and site_visit.end_date and site_visit.status == SiteVisitSchedule.VisitStatus.COMPLETED:
        final_report_14d_deadline = site_visit.end_date + timedelta(days=14)
        final_report_days_remaining = (final_report_14d_deadline - timezone.localdate()).days

    context = {
        'app': application,
        'internal_qa_snapshot': internal_qa_snapshot,
        'ssr': ssr,
        'preliminary_team': preliminary_team,
        'is_stage_t_mode': is_stage_t_mode,
        'is_council_coord': is_council_coord,
        'is_prelim_chair': is_prelim_chair,
        'can_coordinator_manage_clarifications': bool(is_council_coord or is_council_chair or user.is_superuser),
        'can_close_clarifications': bool(is_council_coord or is_prelim_chair or is_chair or is_council_chair or user.is_superuser),
        'can_uni_reply_clarifications': bool(is_uni),
        'prelim_days_remaining': prelim_days_remaining,
        'clarification_requests': clarification_requests,
        'unscheduled_visits': unscheduled_visits,
        'uni_coordinator_candidates': uni_coordinator_candidates,
        'final_report_14d_deadline': final_report_14d_deadline,
        'final_report_days_remaining': final_report_days_remaining,
        'can_request_additional_evidences': is_panel and application.status == ApplicationStatus.TECHNICAL_DESK_REVIEW,
        'can_uni_appoint_coordinator': is_uni and bool(site_visit) and application.status in (ApplicationStatus.PENDING_VISIT_PLAN, ApplicationStatus.SITE_VISIT_SCHEDULED),
        'can_chair_request_extension': is_chair and bool(site_visit) and application.status == ApplicationStatus.SITE_VISIT_SCHEDULED,
        'can_approve_extension': (is_council_chair or is_dg_acc) and bool(site_visit) and bool(site_visit.extension_requested_days) and not site_visit.extension_approved,
        'can_chairman_order_unscheduled': is_council_chair,
        'can_chairman_send_recs_to_uni': is_council_chair and bool(final_eval_report) and application.status in (ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING, ApplicationStatus.FINAL_REPORT_READY),
        'can_uni_reply_recs': is_uni and bool(final_eval_report) and bool(final_eval_report.council_sent_recommendations_at) and application.status in (ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING, ApplicationStatus.FINAL_REPORT_READY),
        'unified_standards': unified_standards,
        'weighted_results': weighted_results,
        'can_panel_score_indicators': is_panel,
        'verbal_judgment_choices': StandardCategoryEvaluationSummary.VerbalJudgment.choices,
        'reviewer_match_choices': SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.choices,
        'desk_report': desk_report,
        'inst2_invoice': inst2_invoice,
        'disbursements': disbursements,
        'site_visit': site_visit,
        'inspections': inspections,
        'interviews': interviews,
        'ext_report': ext_report,
        'final_eval_report': final_eval_report,
        'tech_review_committee': tech_review_committee,
        'board_members_for_review': board_members_for_review,
        'panel_users': _get_panel_users(application),
        'facility_categories': FacilityInspection.FacilityCategory.choices,
        'adequacy_levels': FacilityInspection.AdequacyLevel.choices,
        'stakeholder_groups': StakeholderInterview.StakeholderGroup.choices,
        'disbursement_types': FinancialDisbursement.DisbursementType.choices,
        'recommendation_choices': ExternalReviewReport.FinalRecommendation.choices,
        # Role-gated action flags
        'can_issue_preliminary': is_panel and application.status == ApplicationStatus.TECHNICAL_DESK_REVIEW,
        'can_lock_revision_and_bill_inst2': (is_dg_acc or is_chair) and application.status == ApplicationStatus.PRELIMINARY_REPORT_ISSUED,
        'can_uni_upload_inst2': is_uni and application.status == ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT and bool(inst2_invoice) and inst2_invoice.status != Invoice.PaymentStatus.PAID,
        'can_finance_verify_inst2': is_dg_fin and application.status == ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT and bool(inst2_invoice) and inst2_invoice.status != Invoice.PaymentStatus.PAID,
        'can_finance_manage_disbursements': is_dg_fin and application.installment_2_cleared,
        'can_dg_send_visit_plan': is_dg_acc and application.status == ApplicationStatus.PENDING_VISIT_PLAN and application.installment_2_cleared,
        'can_record_site_visit': is_panel and bool(site_visit) and application.status == ApplicationStatus.SITE_VISIT_SCHEDULED,
        'can_complete_site_visit': is_chair and bool(site_visit) and application.status == ApplicationStatus.SITE_VISIT_SCHEDULED,
        'can_issue_draft_report': is_chair and application.status == ApplicationStatus.SITE_VISIT_COMPLETED,
        'can_uni_right_of_reply': is_uni and application.status == ApplicationStatus.WAITING_INSTITUTION_RESPONSE,
        'can_submit_final_report': is_chair and application.status in [ApplicationStatus.SITE_VISIT_COMPLETED, ApplicationStatus.RESPONSE_SUBMITTED, ApplicationStatus.WAITING_INSTITUTION_RESPONSE],
        'can_chairman_form_tech_committee': is_council_chair and bool(ext_report or final_eval_report),
        'can_submit_tech_review': bool(tech_review_committee) and (is_tech_committee_member or is_council_chair),
        'seven_letter_stepper': WorkflowEngine.get_seven_letter_stepper(application),
    }
    return render(request, 'accreditation/caqa_phase4_5_console.html', context)


@login_required
def phase4_issue_preliminary_report(request, pk):
    """
    المرحلة الرابعة (الخطوة 2):
    فريق التقييم الخارجي يصدر «التقرير الأولي للمراجعة الخارجية» ويرفعه لمدير عام الاعتماد والترخيص،
    ويرسل ملاحظاته للجامعة مع مهلة استكمال اختيارية تُغلق قبل موعد الزيارة الميدانية.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: إصدار التقرير الأولي للمراجعة المكتبية مخصص لأعضاء فريق التقييم الخارجي.")
    if application.status != ApplicationStatus.TECHNICAL_DESK_REVIEW:
        messages.warning(request, "هذا الطلب ليس في مرحلة المراجعة المكتبية الفنية حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    desk_findings = request.POST.get('desk_findings', '').strip()
    docs_analysis = request.POST.get('received_documents_analysis', '').strip() or 'تمت مراجعة جميع الشواهد المرفقة ومطابقتها مع التقرير الذاتي.'
    deficiencies = request.POST.get('identified_deficiencies', '').strip()
    inquiries = request.POST.get('clarification_inquiries', '').strip()
    critical_issues = request.POST.get('critical_issues_for_visit', '').strip()
    visit_recs = request.POST.get('visit_recommendations', '').strip()
    try:
        revision_days = max(1, min(30, int(request.POST.get('revision_days', 7))))
    except (ValueError, TypeError):
        revision_days = 7

    if not desk_findings:
        messages.error(request, "يرجى كتابة نتائج فحص المعايير والمؤشرات المكتبية قبل إصدار التقرير الأولي.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            prelim_team = getattr(application, 'preliminary_desk_team', None)
            is_stage_t = bool(prelim_team)

            report_defaults = {
                'author': request.user,
                'scope_and_basic_data': f"المراجعة المكتبية الفنية (المرحلة ت) لطلب ({application.application_number}) — {application.institution.name}",
                'received_documents_analysis': docs_analysis,
                'desk_findings': desk_findings,
                'identified_deficiencies': deficiencies,
                'clarification_inquiries': inquiries,
                'critical_issues_for_visit': critical_issues,
                'visit_recommendations': visit_recs,
                'status': ReviewerDeskReport.ReportStatus.SUBMITTED,
                'submitted_at': now,
            }
            if is_stage_t:
                report_defaults['received_ssr_at'] = prelim_team.ssr_received_at
                report_defaults['preliminary_due_date'] = prelim_team.preliminary_due_date
                report_defaults['submitted_to_chairman_at'] = now

            report, _ = ReviewerDeskReport.objects.update_or_create(
                application=application,
                defaults=report_defaults,
            )

            if is_stage_t:
                # المرحلة (ت) وفق دليل 2022م (ص58): يسلم فريق المراجعة المشكّل من رئيس المجلس التقرير الأولي مباشرةً لرئيس المجلس
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
                    user=request.user,
                    reason=(
                        f"تسليم التقرير الأولي للمراجعة المكتبية الفنية من فريق المراجعة الأولية للطلب ({application.application_number}) "
                        f"مباشرةً إلى رئيس المجلس (دليل 2022م ص58 — ليُدرج لاحقاً في الملف الجامع بالمرحلة خ)"
                    ),
                    request=request,
                )

                for chair in get_council_chairman_users():
                    send_notification(
                        user=chair,
                        title=f"استلام التقرير الأولي للمراجعة المكتبية (المرحلة ت) — {application.application_number}",
                        message=(
                            f"سلّم فريق المراجعة المكتبية الأولية المشكّل من قِبلكم "
                            f"التقرير الأولي لجامعة ({application.institution.name})؛ يرجى الاستلام والمراجعة "
                            f"لفتح المرحلة (ث) وتضمينه تلقائياً ضمن الملف الجامع."
                        ),
                        url=f"/accreditation/{application.pk}/phase3/",
                    )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"تسليم التقرير الأولي للمراجعة المكتبية لرئيس المجلس — {application.application_number}",
                        message="أتمّ فريق المراجعة المكتبية الأولية فحص التقييم الذاتي والشواهد وسلّم التقرير الأولي إلى رئيس المجلس.",
                        url=f"/accreditation/{application.pk}/phase3/",
                    )

                record_audit_log(
                    user=request.user,
                    action='STAGE_T_PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN',
                    target_model='ReviewerDeskReport',
                    target_id=report.pk,
                    details=(
                        f"تسليم التقرير الأولي (المرحلة ت) للطلب ({application.application_number}) "
                        f"إلى رئيس المجلس مباشرةً (موعد التسليم النظامي: {prelim_team.preliminary_due_date})."
                    ),
                    request=request,
                )
                messages.success(
                    request,
                    "تم إصدار وتسليم التقرير الأولي للمراجعة المكتبية مباشرةً إلى رئيس المجلس بنجاح (وسيُضاف تلقائياً ضمن الملف الجامع في المرحلة خ)."
                )
            else:
                # المسار السابق المتوافق مع فرق التقييم الخارجية المعيّنة مباشرةً
                application.desk_revision_deadline = now + timedelta(days=revision_days)
                application.desk_revision_locked_at = None
                application.save(update_fields=['desk_revision_deadline', 'desk_revision_locked_at', 'updated_at'])

                ssr = getattr(application, 'self_study_report', None)
                if ssr:
                    ssr.is_locked = False
                    ssr.save(update_fields=['is_locked', 'updated_at'])

                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PRELIMINARY_REPORT_ISSUED,
                    user=request.user,
                    reason=f"إصدار التقرير الأولي للمراجعة المكتبية الفنية مع مهلة استكمال اختيارية ({revision_days}) أيام للجامعة",
                    request=request,
                )

                for dg in get_dg_accreditation_users():
                    send_notification(
                        user=dg,
                        title=f"وصول التقرير الأولي للمراجعة المكتبية — {application.application_number}",
                        message=f"رفع فريق التقييم الخارجي التقرير الأولي للمراجعة المكتبية للطلب ({application.application_number}) وأرسل ملاحظاته للجامعة.",
                        url=f"/accreditation/{application.pk}/phase4-5/",
                    )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"ملاحظات التقرير الأولي للمراجعة المكتبية — مهلة استكمال ({revision_days}) أيام",
                        message=(
                            f"أصدر فريق التقييم الخارجي ملاحظات المراجعة المكتبية للطلب ({application.application_number}). "
                            f"يجوز للجامعة استكمال أو تعديل ملفاتها اختيارياً خلال ({revision_days}) أيام قبل إغلاق النسخة للزيارة الميدانية."
                        ),
                        url=f"/accreditation/{application.pk}/phase2/",
                    )

                record_audit_log(
                    user=request.user,
                    action='PRELIMINARY_DESK_REPORT_ISSUED',
                    target_model='ReviewerDeskReport',
                    target_id=report.pk,
                    details=f"إصدار التقرير الأولي للمراجعة المكتبية للطلب ({application.application_number}) بمهلة استكمال ({revision_days}) أيام.",
                    request=request,
                )
                messages.success(request, f"تم إصدار التقرير الأولي للمراجعة المكتبية ورفعه لمدير عام الاعتماد وإشعار الجامعة بمهلة ({revision_days}) أيام.")
    except ValidationError as e:
        messages.error(request, f"تعذر إصدار التقرير الأولي: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_request_additional_evidences(request, pk):
    """
    المرحلة (ت — دليل 2022م ص58):
    فريق المراجعة المكتبية الأولية (المشكّل من رئيس المجلس) يطلب من المؤسسة مزيداً من الشواهد أو الأدلة
    بواسطة «منسّق المجلس مع المؤسسة» (council_coordinator).
    ضابط صارم: مدير عام الاعتماد والترخيص غير مخوّل بتنفيذ أو توجيه طلبات الفحص الأولي في المرحلة (ت).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'council_coordinator'),
        pk=pk,
    )
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden(
            "غير مصرح لك: طلب شواهد وأدلة إضافية أثناء المراجعة المكتبية مخصص حصراً لفريق المراجعة المكلّف (وليس لمدير عام الاعتماد)."
        )
    if application.status != ApplicationStatus.TECHNICAL_DESK_REVIEW:
        messages.warning(request, "لا يمكن إرسال طلب استكمال شواهد إلا أثناء المراجعة المكتبية النشطة.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    subject = request.POST.get('request_subject', '').strip() or 'طلب مزيد من الشواهد والأدلة (المرحلة ت)'
    body = request.POST.get('request_body', '').strip()
    unlock_ssr = bool(request.POST.get('unlock_ssr_for_upload', '1'))
    if not body:
        messages.error(request, "يرجى تحديد الشواهد أو الأدلة الإضافية المطلوبة من المؤسسة بوضوح.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    prelim_team = getattr(application, 'preliminary_desk_team', None)
    coordinator = (
        (prelim_team.council_coordinator if prelim_team else None)
        or application.council_coordinator
    )
    coord_label = (coordinator.get_full_name() or coordinator.username) if coordinator else 'منسّق المجلس'

    with transaction.atomic():
        req_obj = ReviewerClarificationRequest.objects.create(
            application=application,
            requested_by=request.user,
            document_name=f"[عبر {coord_label}] {subject}"[:255],
            request_reason=f"طلب استكمال أدلة وشواهد أثناء المراجعة المكتبية الأولية (المرحلة ت) مرفوع إلى منسّق المجلس ({coord_label}) لإحالته للجامعة.",
            inquiry_text=body,
            deadline=timezone.localdate() + timedelta(days=7),
            status=ReviewerClarificationRequest.RequestStatus.SUBMITTED_TO_COUNCIL,
        )

        if coordinator:
            send_notification(
                user=coordinator,
                title=f"مطلوب إجراء منسّق المجلس: إحالة طلب شواهد للجامعة — {application.application_number}",
                message=(
                    f"رفع فريق المراجعة المكتبية الأولية طلب شواهد/أدلة إضافية لجامعة ({application.institution.name}): {body}. "
                    f"يرجى المراجعة والإحالة الرسمية للجامعة من شاشة المرحلة (ت)."
                ),
                url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
            )
        record_audit_log(
            user=request.user,
            action='STAGE_T_ADDITIONAL_EVIDENCE_REQUESTED',
            target_model='ReviewerClarificationRequest',
            target_id=req_obj.pk,
            details=f"رفع طلب شواهد إضافية للطلب ({application.application_number}) إلى منسّق المجلس ({coord_label}): {body[:180]}",
            request=request,
        )

    messages.success(
        request,
        f"تم رفع طلب الشواهد والأدلة الإضافية إلى منسّق المجلس ({coord_label}) لمراجعته وإحالته رسمياً للمؤسسة (دليل 2022م ص58)."
    )
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_coordinator_clarification_action(request, pk, req_pk):
    """
    المرحلة (ت — دليل 2022م ص58):
    إجراءات «منسّق المجلس مع المؤسسة» الفعلية على طلبات الشواهد والأدلة الإضافية:
    1) FORWARD_TO_UNI: مراجعة طلب الفريق وإحالته رسمياً للجامعة مع تحديد المهلة وفك قفل رفع الشواهد.
    2) REMIND_UNI: إرسال تذكير ومتابعة رسمية للجامعة قبل انتهاء المهلة.
    3) CLOSE_SATISFIED: توثيق استلام رد الجامعة وتسليمه لفريق المراجعة الأولية وإغلاق الطلب (المنسّق أو رئيس الفريق).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'council_coordinator'),
        pk=pk,
    )
    req_obj = get_object_or_404(ReviewerClarificationRequest, pk=req_pk, application=application)
    coord_action = request.POST.get('coord_action', '').strip().upper()
    coordinator_note = request.POST.get('coordinator_note', '').strip()

    prelim_team = getattr(application, 'preliminary_desk_team', None)
    is_coord = _is_council_coordinator(request.user, application)
    is_council_chair = is_authorized_chairman(request.user)
    is_prelim_chair = bool(prelim_team and prelim_team.chair_user_id == request.user.id)
    is_panel_chair = _is_panel_chair(request.user, application)

    if coord_action in ('FORWARD_TO_UNI', 'REMIND_UNI'):
        if not (is_coord or is_council_chair or request.user.is_superuser):
            return HttpResponseForbidden(
                "غير مصرح لك: إحالة طلبات الشواهد للجامعة ومتابعتها مخصصة حصراً لمنسّق المجلس المعيّن (أو رئيس المجلس)."
            )
    elif coord_action == 'CLOSE_SATISFIED':
        if not (is_coord or is_prelim_chair or is_panel_chair or is_council_chair or request.user.is_superuser):
            return HttpResponseForbidden(
                "غير مصرح لك: توثيق تسليم رد الجامعة وإغلاق طلب الاستيضاح مخصص لمنسّق المجلس أو رئيس فريق المراجعة."
            )
    else:
        messages.error(request, "إجراء غير معروف.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    actor_label = request.user.get_full_name() or request.user.username

    with transaction.atomic():
        if coord_action == 'FORWARD_TO_UNI':
            try:
                deadline_days = max(1, min(30, int(request.POST.get('deadline_days', 7))))
            except (ValueError, TypeError):
                deadline_days = 7
            unlock_ssr = bool(request.POST.get('unlock_ssr'))
            req_obj.deadline = timezone.localdate() + timedelta(days=deadline_days)
            req_obj.status = ReviewerClarificationRequest.RequestStatus.FORWARDED_TO_INSTITUTION
            if coordinator_note:
                req_obj.request_reason = f"{req_obj.request_reason} | مذكرة منسّق المجلس ({actor_label}): {coordinator_note}"[:500]
            req_obj.save(update_fields=['deadline', 'status', 'request_reason', 'updated_at'])

            if unlock_ssr:
                ssr = getattr(application, 'self_study_report', None)
                if ssr and ssr.is_locked:
                    ssr.is_locked = False
                    ssr.save(update_fields=['is_locked', 'updated_at'])

            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"مخاطبة رسمية من منسّق المجلس ({actor_label}): طلب شواهد إضافية — {application.application_number}",
                    message=(
                        f"أحال منسّق المجلس ({actor_label}) طلب فريق المراجعة المكتبية الأولية لتوفير الشواهد التالية "
                        f"بمهلة حتى ({req_obj.deadline}): {req_obj.inquiry_text}"
                        + (f" — ملاحظة المنسّق: {coordinator_note}" if coordinator_note else "")
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
                )
            if prelim_team:
                for mu in _dedupe([prelim_team.chair_user] + list(prelim_team.members.all())):
                    send_notification(
                        user=mu,
                        title=f"أحال منسّق المجلس طلب الشواهد إلى الجامعة — {application.application_number}",
                        message=f"أحال منسّق المجلس ({actor_label}) طلبكم ({req_obj.document_name}) رسمياً إلى جامعة ({application.institution.name}) بمهلة حتى ({req_obj.deadline}).",
                        url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
                    )
            record_audit_log(
                user=request.user,
                action='STAGE_T_COORDINATOR_FORWARDED_TO_UNI',
                target_model='ReviewerClarificationRequest',
                target_id=req_obj.pk,
                details=f"أحال منسّق المجلس ({actor_label}) طلب الشواهد ({req_obj.document_name}) للجامعة بمهلة ({req_obj.deadline}).",
                request=request,
            )
            messages.success(request, f"تمت إحالة طلب الشواهد رسمياً إلى جامعة ({application.institution.name}) بمهلة حتى ({req_obj.deadline}).")

        elif coord_action == 'REMIND_UNI':
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"تذكير متابعة من منسّق المجلس ({actor_label}) — {application.application_number}",
                    message=(
                        f"تذكير بضرورة استكمال الرد والشواهد الإضافية المطلوبة ({req_obj.document_name}) قبل ({req_obj.deadline})."
                        + (f" ملاحظة المنسّق: {coordinator_note}" if coordinator_note else "")
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
                )
            record_audit_log(
                user=request.user,
                action='STAGE_T_COORDINATOR_REMINDED_UNI',
                target_model='ReviewerClarificationRequest',
                target_id=req_obj.pk,
                details=f"أرسل منسّق المجلس ({actor_label}) تذكير متابعة للجامعة حول ({req_obj.document_name}).",
                request=request,
            )
            messages.info(request, "تم إرسال تذكير المتابعة الرسمي إلى قيادة الجامعة ومسؤول الجودة.")

        elif coord_action == 'CLOSE_SATISFIED':
            req_obj.status = ReviewerClarificationRequest.RequestStatus.SATISFIED
            if coordinator_note:
                req_obj.request_reason = f"{req_obj.request_reason} | توثيق التسليم ({actor_label}): {coordinator_note}"[:500]
            req_obj.save(update_fields=['status', 'request_reason', 'updated_at'])

            if bool(request.POST.get('relock_ssr')):
                ssr = getattr(application, 'self_study_report', None)
                if ssr and not ssr.is_locked:
                    ssr.is_locked = True
                    ssr.save(update_fields=['is_locked', 'updated_at'])

            if prelim_team:
                for mu in _dedupe([prelim_team.chair_user] + list(prelim_team.members.all())):
                    if mu.id != request.user.id:
                        send_notification(
                            user=mu,
                            title=f"توثيق تسليم رد الجامعة واستيفاء الشواهد — {application.application_number}",
                            message=f"وثّق ({actor_label}) تسليم رد جامعة ({application.institution.name}) واستيفاء طلب الشواهد ({req_obj.document_name}).",
                            url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
                        )
            record_audit_log(
                user=request.user,
                action='STAGE_T_COORDINATOR_DELIVERED_TO_TEAM',
                target_model='ReviewerClarificationRequest',
                target_id=req_obj.pk,
                details=f"وثّق ({actor_label}) استلام وتسليم رد الجامعة وإغلاق طلب الشواهد ({req_obj.document_name}) كمُستوفى.",
                request=request,
            )
            messages.success(request, f"تم توثيق تسليم رد الجامعة واستيفاء طلب الشواهد ({req_obj.document_name}) بنجاح.")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_uni_reply_clarification(request, pk, req_pk):
    """
    المرحلة (ت): رد الجامعة المباشر على طلب الشواهد الإضافية المحال من منسّق المجلس
    مع إرفاق الوثيقة الداعمة وإشعار منسّق المجلس وفريق المراجعة المكتبية الأولية فوراً.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'council_coordinator'),
        pk=pk,
    )
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: الرد على طلبات الشواهد الإضافية مخصص لقيادة الجامعة ومسؤول الجودة المعني فقط.")

    req_obj = get_object_or_404(ReviewerClarificationRequest, pk=req_pk, application=application)
    if req_obj.status == ReviewerClarificationRequest.RequestStatus.SATISFIED:
        messages.info(request, "هذا الطلب مُستوفى ومُغلق مسبقاً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    reply_text = request.POST.get('institution_response_text', '').strip()
    if not reply_text:
        messages.error(request, "يرجى كتابة نص رد المؤسسة وتوضيح الشواهد المرفقة.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    if 'response_attachment' in request.FILES:
        from .views import _validate_uploaded_file
        ok_f, err_f = _validate_uploaded_file(request.FILES['response_attachment'])
        if not ok_f:
            messages.error(request, err_f)
            return redirect('accreditation:caqa_phase4_5_console', pk=pk)
        req_obj.response_attachment = request.FILES['response_attachment']

    prelim_team = getattr(application, 'preliminary_desk_team', None)
    coordinator = (prelim_team.council_coordinator if prelim_team else None) or application.council_coordinator

    with transaction.atomic():
        req_obj.institution_response_text = reply_text
        req_obj.status = ReviewerClarificationRequest.RequestStatus.REPLIED
        req_obj.replied_at = timezone.now()
        req_obj.save()

        if coordinator:
            send_notification(
                user=coordinator,
                title=f"وصول رد الجامعة لمنسّق المجلس — {application.application_number}",
                message=(
                    f"أرسلت جامعة ({application.institution.name}) ردها الرسمي على طلب الشواهد ({req_obj.document_name}). "
                    f"يرجى مراجعة الرد وتوثيق تسليمه لفريق المراجعة المكتبية الأولية."
                ),
                url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
            )
        if prelim_team:
            for mu in _dedupe([prelim_team.chair_user] + list(prelim_team.members.all())):
                send_notification(
                    user=mu,
                    title=f"وصول رد الجامعة على طلب الشواهد (المرحلة ت) — {application.application_number}",
                    message=f"قدمت جامعة ({application.institution.name}) ردها ومرفقاتها على ({req_obj.document_name}) عبر منسّق المجلس.",
                    url=f"/accreditation/{application.pk}/phase4-5/#coordinatorBox",
                )
        record_audit_log(
            user=request.user,
            action='STAGE_T_UNI_REPLIED_CLARIFICATION',
            target_model='ReviewerClarificationRequest',
            target_id=req_obj.pk,
            details=f"ردت جامعة ({application.institution.name}) على طلب الشواهد ({req_obj.document_name}) عبر منسّق المجلس.",
            request=request,
        )

    messages.success(request, "تم إرسال رد المؤسسة والمرفقات الداعمة بنجاح إلى منسّق المجلس وفريق المراجعة المكتبية الأولية.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_lock_revision_and_issue_installment_2(request, pk):
    """
    إغلاق مهلة التعديل الاختيارية وتثبيت النسخة المعتمدة للعمل الميداني،
    والإصدار الآلي لمطالبة «الدفعة الثانية (40%)» وفق اللوائح المالية الوطنية (بدء المرحلة الخامسة).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (is_authorized_dg_accreditation(request.user) or _is_panel_chair(request.user, application)):
        return HttpResponseForbidden("غير مصرح لك: إغلاق مهلة الاستكمال وإطلاق الدفعة الثانية مخصص لمدير عام الاعتماد أو رئيس الفريق.")
    if application.status != ApplicationStatus.PRELIMINARY_REPORT_ISSUED:
        messages.warning(request, "هذا الطلب ليس في مرحلة مهلة استكمال التقرير الأولي حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            application.desk_revision_locked_at = now
            application.save(update_fields=['desk_revision_locked_at', 'updated_at'])

            ssr = getattr(application, 'self_study_report', None)
            if ssr and not ssr.is_locked:
                ssr.is_locked = True
                ssr.save(update_fields=['is_locked', 'updated_at'])

            inv2 = issue_installment_invoice(application, Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT,
                user=request.user,
                reason=f"إغلاق وتثبيت نسخة التقييم الذاتي قبل الزيارة الميدانية وإصدار الدفعة الثانية (40%) آلياً ({inv2.invoice_number})",
                request=request,
            )

            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"صدور مطالبة الدفعة الثانية الآلية (40%) قبل الزيارة الميدانية — {inv2.invoice_number}",
                    message=(
                        f"تم تثبيت نسخة التقييم الذاتي وإصدار مطالبة الدفعة الثانية (40%) المحتسبة آلياً بمبلغ ({inv2.total_amount:,.0f} ر.ي) "
                        f"كشرط مالي للبدء في إجراءات النزول والزيارة الميدانية. يرجى السداد ورفع سند التوريد."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
            for fin in get_dg_finance_users():
                send_notification(
                    user=fin,
                    title=f"صدور مطالبة الدفعة الثانية (40%) — {application.application_number}",
                    message=f"أصدر النظام آلياً مطالبة الدفعة الثانية (40%) بمبلغ ({inv2.total_amount:,.0f} ر.ي) لجامعة ({application.institution.name}).",
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )

            record_audit_log(
                user=request.user,
                action='DESK_VERSION_LOCKED_INSTALLMENT_2_ISSUED',
                target_model='Invoice',
                target_id=inv2.pk,
                details=f"تثبيت نسخة التقييم الذاتي وإصدار مطالبة الدفعة الثانية (40%) بمبلغ ({inv2.total_amount:,.0f} ر.ي).",
                request=request,
            )
        messages.success(request, f"تم تثبيت النسخة المعتمدة وإصدار مطالبة الدفعة الثانية (40%) آلياً بمبلغ ({inv2.total_amount:,.0f} ر.ي).")
    except ValidationError as e:
        messages.error(request, f"تعذر الانتقال للمرحلة الخامسة: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_upload_installment_2_receipt(request, pk):
    """الجامعة ترفع إشعار سداد الدفعة الثانية (40%) -> يُحال تلقائياً لمدير عام الشؤون المالية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك برفع إشعار سداد الدفعة الثانية.")

    if application.status != ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT:
        messages.warning(request, "الطلب ليس في مرحلة سداد الدفعة الثانية حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    payment_ref = request.POST.get('payment_reference', '').strip()
    proof_file = request.FILES.get('proof_of_payment')
    if not payment_ref:
        messages.error(request, "يرجى إدخال رقم وتاريخ إشعار التوريد البنكي للدفعة الثانية (40%).")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    inv2 = issue_installment_invoice(application, Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)
    inv2.payment_reference = payment_ref
    if proof_file:
        inv2.proof_of_payment = proof_file
    inv2.save(update_fields=['payment_reference', 'proof_of_payment'])

    for fin in get_dg_finance_users():
        send_notification(
            user=fin,
            title=f"إشعار سداد الدفعة الثانية (40%) قبل الزيارة الميدانية — {application.application_number}",
            message=f"رفعت جامعة ({application.institution.name}) إشعار سداد الدفعة الثانية (40%) برقم مرجعي ({payment_ref}). يرجى المطابقة وإصدار السند المالي.",
            url=f"/accreditation/{application.pk}/phase4-5/",
        )

    messages.success(request, "تم رفع إشعار سداد الدفعة الثانية (40%) وإحالته لمدير عام الشؤون المالية للمطابقة.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_finance_verify_installment_2(request, pk):
    """مدير عام الشؤون المالية يؤكد سداد الدفعة الثانية (40%) ويصدر السند ويفتح الصرف المالي وخطة الزيارة."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_finance(request.user):
        return HttpResponseForbidden("غير مصرح لك: التحقق المالي للدفعة الثانية مخصص حصراً لمدير عام الشؤون المالية.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار التحقق من الدفعة الثانية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    inv2 = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT,
    ).order_by('-issued_at').first()
    if not inv2 or not inv2.payment_reference:
        messages.error(request, "لم ترفع الجامعة رقم إشعار التوريد البنكي للدفعة الثانية بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    notes = request.POST.get('finance_notes', '').strip()
    try:
        with transaction.atomic():
            confirm_invoice_payment(inv2, request.user, notes=notes or 'تمت المطابقة المالية للدفعة الثانية (40%) وإتاحة الصرف المالي للزيارة الميدانية.')
            application.refresh_from_db()
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_VISIT_PLAN,
                user=request.user,
                reason=f"تأكيد سداد الدفعة الثانية (40%) بسند الاستلام ({inv2.receipt_voucher_number}) وإتاحة خطة الزيارة الميدانية",
                request=request,
            )

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"اكتمال سداد الدفعة الثانية (40%) — جاهز لإعداد خطة الزيارة الميدانية ({application.application_number})",
                    message=(
                        f"أكدت الشؤون المالية سداد الدفعة الثانية (40%) لجامعة ({application.institution.name}) "
                        f"بسند ({inv2.receipt_voucher_number}). يرجى إعداد وإرسال خطة الزيارة الميدانية للفريق والجامعة."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )

            record_audit_log(
                user=request.user,
                action='INSTALLMENT_2_CONFIRMED_SITE_VISIT_UNLOCKED',
                target_model='Invoice',
                target_id=inv2.pk,
                details=f"تأكيد الدفعة الثانية (40%) بسند ({inv2.receipt_voucher_number}) وإتاحة الصرف وخطة الزيارة للطلب ({application.application_number}).",
                request=request,
            )
        messages.success(request, f"تم تأكيد سداد الدفعة الثانية ({inv2.receipt_voucher_number}) وإتاحة أوامر الصرف وخطة الزيارة الميدانية.")
    except ValidationError as e:
        messages.error(request, f"تعذر تأكيد الدفعة الثانية: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_finance_create_disbursement(request, pk):
    """مدير عام الشؤون المالية يصدر أمر صرف لمستحقات أعضاء فريق التقييم وتكاليف الزيارة الميدانية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_finance(request.user):
        return HttpResponseForbidden("غير مصرح لك: صرف مستحقات اللجان والزيارات مخصص لمدير عام الشؤون المالية.")

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not application.installment_2_cleared:
        messages.error(request, "لا يمكن صرف مستحقات الزيارة الميدانية قبل تأكيد سداد الدفعة الثانية (40%).")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    disb_type = request.POST.get('disbursement_type', FinancialDisbursement.DisbursementType.REVIEWER_ALLOWANCE).strip()
    recipient_user_id = request.POST.get('recipient_user_id', '').strip()
    recipient_name = request.POST.get('recipient_name', '').strip()
    amount_raw = request.POST.get('amount_yer', '').strip()
    voucher_number = request.POST.get('voucher_number', '').strip()
    notes = request.POST.get('notes', '').strip()

    try:
        amount = Decimal(amount_raw)
        if amount <= 0:
            raise InvalidOperation
    except (InvalidOperation, ValueError):
        messages.error(request, "يرجى إدخال مبلغ صرف صحيح أكبر من الصفر.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    recipient_user = User.objects.filter(pk=int(recipient_user_id)).first() if recipient_user_id.isdigit() else None
    if not recipient_name and recipient_user:
        recipient_name = recipient_user.get_full_name() or recipient_user.username
    if not recipient_name:
        messages.error(request, "يرجى تحديد المستفيد من أمر الصرف.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    inv2 = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT,
    ).order_by('-issued_at').first()

    year = timezone.now().year
    cnt = FinancialDisbursement.objects.count() + 1
    d_num = f"DISB-{year}-{cnt:04d}"
    while FinancialDisbursement.objects.filter(disbursement_number=d_num).exists():
        cnt += 1
        d_num = f"DISB-{year}-{cnt:04d}"

    disb = FinancialDisbursement.objects.create(
        disbursement_number=d_num,
        application=application,
        linked_invoice=inv2,
        disbursement_type=disb_type if disb_type in dict(FinancialDisbursement.DisbursementType.choices) else FinancialDisbursement.DisbursementType.REVIEWER_ALLOWANCE,
        recipient_user=recipient_user,
        recipient_name=recipient_name,
        amount_yer=amount,
        status=FinancialDisbursement.DisbursementStatus.PAID if voucher_number else FinancialDisbursement.DisbursementStatus.APPROVED,
        voucher_number=voucher_number,
        approved_by=request.user,
        paid_at=timezone.now() if voucher_number else None,
        notes=notes,
    )
    record_audit_log(
        user=request.user,
        action='SITE_VISIT_DISBURSEMENT_RECORDED',
        target_model='FinancialDisbursement',
        target_id=disb.pk,
        details=f"أمر صرف ({disb.disbursement_number}) بمبلغ ({amount:,.0f} ر.ي) للمستفيد ({recipient_name}).",
        request=request,
    )
    messages.success(request, f"تم تسجيل واعتماد أمر الصرف ({disb.disbursement_number}) بمبلغ ({amount:,.0f} ر.ي).")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_dg_send_visit_plan(request, pk):
    """
    المرحلة الخامسة (الخطوة 2):
    بعد تأكيد سداد الدفعة الثانية (40%)، يعدّ مدير عام الاعتماد والترخيص خطة الزيارة الميدانية
    ويرسلها إلى كلٍّ من فريق التقييم الخارجي والجامعة.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: إعداد وإرسال خطة الزيارة الميدانية مخصص لمدير عام الاعتماد والترخيص.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not application.installment_2_cleared:
        messages.error(request, "حظر مالي: لا يمكن إعداد خطة الزيارة الميدانية قبل تأكيد سداد الدفعة الثانية (40%).")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    if application.status != ApplicationStatus.PENDING_VISIT_PLAN:
        messages.warning(request, "هذا الطلب ليس في مرحلة إعداد خطة الزيارة الميدانية حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    default_days = 7 if application.track == AccreditationTrackType.INSTITUTIONAL else 3
    start_date_str = request.POST.get('start_date', '').strip() or str(timezone.localdate() + timedelta(days=3))
    end_date_str = request.POST.get('end_date', '').strip() or str(timezone.localdate() + timedelta(days=3 + default_days - 1))
    visit_location = request.POST.get('visit_location', '').strip() or application.institution.name
    agenda_details = request.POST.get('agenda_details', '').strip()
    logistics_coordinator = request.POST.get('logistics_coordinator', '').strip()
    uni_coord_id = request.POST.get('university_appointed_coordinator_id', '').strip()
    uni_coord_user = (
        User.objects.filter(pk=int(uni_coord_id), institution_id=application.institution_id, is_active=True).first()
        if uni_coord_id.isdigit()
        else None
    )
    uni_coord_phone = request.POST.get('university_coordinator_phone', '').strip()
    plan_title = request.POST.get('plan_title', '').strip() or f"خطة الزيارة الميدانية لـ {application.institution.name}"

    if not agenda_details:
        messages.error(request, "يرجى إدخال البرنامج الزمني وأجندة الزيارة الميدانية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        sd = _date.fromisoformat(start_date_str)
        ed = _date.fromisoformat(end_date_str)
    except ValueError:
        messages.error(request, "تنسيق تاريخ بدء أو انتهاء الزيارة غير صحيح.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    planned_days = max(1, (ed - sd).days + 1)
    # ضابط دليل 2022م (ص60): جدولة الزيارة خلال ≤ 3 أشهر من تشكيل الفريق + المدة الرسمية (3–7 أيام برامجي | 7–14 يوماً مؤسسي)
    panel_ref_date = None
    team = getattr(application, 'review_team', None)
    if team and team.formation_date:
        panel_ref_date = team.formation_date
    within_3_months = True
    if panel_ref_date and (sd - panel_ref_date).days > 92:
        within_3_months = False

    if application.track == AccreditationTrackType.INSTITUTIONAL and (planned_days < 7 or planned_days > 14):
        messages.warning(
            request,
            f"ملاحظة دليل 2022م (ص60): المدة الرسمية للزيارة الميدانية للاعتماد المؤسسي بين (7 و14 يوماً)؛ المدة المحددة حالياً ({planned_days}) يوماً."
        )
    elif application.track != AccreditationTrackType.INSTITUTIONAL and planned_days > 7:
        messages.warning(
            request,
            f"ملاحظة دليل 2022م (ص60): المدة الرسمية للزيارة الميدانية للاعتماد البرامجي (3 أيام ولا تتجاوز أسبوعاً)؛ المدة المحددة ({planned_days}) يوماً."
        )

    try:
        with transaction.atomic():
            visit, _ = SiteVisitSchedule.objects.update_or_create(
                application=application,
                defaults={
                    'plan_title': plan_title,
                    'start_date': sd,
                    'end_date': ed,
                    'planned_duration_days': planned_days,
                    'scheduling_within_3_months': within_3_months,
                    'visit_location': visit_location,
                    'agenda_details': agenda_details,
                    'logistics_coordinator': logistics_coordinator,
                    'university_appointed_coordinator': uni_coord_user,
                    'university_coordinator_phone': uni_coord_phone,
                    'status': SiteVisitSchedule.VisitStatus.SCHEDULED,
                },
            )
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.SITE_VISIT_SCHEDULED,
                user=request.user,
                reason=f"إعداد وإرسال خطة الزيارة الميدانية ({sd} إلى {ed} — {planned_days} أيام) لفريق التقييم الخارجي والجامعة",
                request=request,
            )

            # إرسال خطة الزيارة للفريق والجامعة معاً
            recipients = _dedupe(
                _get_panel_users(application)
                + list(get_university_presidents_for_app(application))
                + list(get_quality_officers_for_app(application))
            )
            for rec in recipients:
                send_notification(
                    user=rec,
                    title=f"وصول خطة الزيارة الميدانية المعتمدة ({planned_days} أيام) — {application.application_number}",
                    message=(
                        f"أرسل مدير عام الاعتماد والترخيص خطة الزيارة الميدانية لجامعة ({application.institution.name}) "
                        f"للفترة من ({sd}) إلى ({ed}) بمقر ({visit_location}). يرجى من الجامعة تثبيت منسّق الزيارة الميدانية."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )

            record_audit_log(
                user=request.user,
                action='SITE_VISIT_PLAN_SENT_TO_PANEL_AND_UNI',
                target_model='SiteVisitSchedule',
                target_id=visit.pk,
                details=f"إرسال خطة الزيارة الميدانية ({sd} -> {ed} | {planned_days} أيام | ضمن 3 أشهر: {within_3_months}) لفريق التقييم والجامعة.",
                request=request,
            )
        messages.success(request, f"تم إعداد خطة الزيارة الميدانية ({planned_days} أيام) وإرسالها إلى فريق التقييم الخارجي والجامعة بنجاح.")
    except ValidationError as e:
        messages.error(request, f"تعذر إرسال خطة الزيارة: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_uni_visit_coordinator(request, pk):
    """المرحلة (ج — دليل 2022م ص60): الجامعة تعيّن وتثبّت منسّق الزيارة الميدانية وهاتفه لتسهيل مهام الفريق."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: تعيين منسّق الزيارة الميدانية بالجامعة مخصص لممثلي الجامعة المعنية.")

    visit = getattr(application, 'site_visit', None)
    if not visit:
        messages.error(request, "لا توجد خطة زيارة ميدانية مجدولة لتعيين منسّق لها بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    coord_id = request.POST.get('university_appointed_coordinator_id', '').strip()
    coord_text = request.POST.get('university_appointed_coordinator', '').strip()
    coord_phone = request.POST.get('university_coordinator_phone', '').strip()

    coord_user = None
    if coord_id.isdigit():
        coord_user = User.objects.filter(
            pk=int(coord_id), institution_id=application.institution_id, is_active=True
        ).first()
    if not coord_user and (coord_text or not coord_id):
        coord_user = request.user

    visit.university_appointed_coordinator = coord_user
    visit.university_coordinator_phone = coord_phone
    update_fields = ['university_appointed_coordinator', 'university_coordinator_phone']
    if coord_text:
        visit.logistics_coordinator = coord_text
        update_fields.append('logistics_coordinator')
    visit.save(update_fields=update_fields)

    coord_display = coord_text or (coord_user.get_full_name() or coord_user.username)
    for u in _dedupe(_get_panel_users(application) + list(get_dg_accreditation_users())):
        send_notification(
            user=u,
            title=f"تكليف منسّق الزيارة الميدانية بالجامعة — {application.application_number}",
            message=f"عيّنت جامعة ({application.institution.name}) منسّق الزيارة الميدانية: ({coord_display}) — هاتف: ({coord_phone or '—'}).",
            url=f"/accreditation/{application.pk}/phase4-5/",
        )
    record_audit_log(
        user=request.user,
        action='UNI_VISIT_COORDINATOR_APPOINTED',
        target_model='SiteVisitSchedule',
        target_id=visit.pk,
        details=f"تعيين منسّق الزيارة بالجامعة للطلب ({application.application_number}): {coord_display} ({coord_phone}).",
        request=request,
    )
    messages.success(request, f"تم تثبيت منسّق الزيارة الميدانية بالجامعة ({coord_display}) وإشعار فريق التقييم بنجاح.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_visit_extension(request, pk):
    """
    المرحلة (ج — دليل 2022م ص60):
    - رئيس فريق التقييم الخارجي يطلب تمديد مدة الزيارة الميدانية بمبرر موضوعي.
    - رئيس المجلس أو مدير عام الاعتماد يعتمد التمديد ويمدّد تاريخ الانتهاء تلقائياً.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    visit = getattr(application, 'site_visit', None)
    if not visit:
        messages.error(request, "لا توجد زيارة ميدانية مجدولة لهذا الطلب.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    action = request.POST.get('ext_action', 'REQUEST').strip().upper()
    if action == 'APPROVE':
        if not (is_authorized_chairman(request.user) or is_authorized_dg_accreditation(request.user)):
            return HttpResponseForbidden("غير مصرح لك: اعتماد تمديد مدة الزيارة الميدانية مخصص لرئيس المجلس أو مدير عام الاعتماد.")
        if not visit.extension_requested_days:
            messages.warning(request, "لا يوجد طلب تمديد مرفوع للموافقة عليه.")
            return redirect('accreditation:caqa_phase4_5_console', pk=pk)
        with transaction.atomic():
            visit.extension_approved = True
            visit.extension_approved_by = request.user
            visit.extension_approved_at = timezone.now()
            visit.end_date = visit.end_date + timedelta(days=visit.extension_requested_days)
            visit.planned_duration_days = (visit.planned_duration_days or 3) + visit.extension_requested_days
            visit.save(update_fields=[
                'extension_approved', 'extension_approved_by', 'extension_approved_at',
                'end_date', 'planned_duration_days',
            ])
            for u in _dedupe(_get_panel_users(application) + list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=u,
                    title=f"اعتماد تمديد الزيارة الميدانية (+{visit.extension_requested_days} أيام) — {application.application_number}",
                    message=f"تم اعتماد تمديد الزيارة الميدانية لمدة ({visit.extension_requested_days}) أيام إضافية حتى ({visit.end_date}).",
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
        messages.success(request, f"تم اعتماد تمديد الزيارة الميدانية (+{visit.extension_requested_days} أيام) حتى ({visit.end_date}).")
    else:
        if not _is_panel_chair(request.user, application):
            return HttpResponseForbidden("غير مصرح لك: طلب تمديد مدة الزيارة الميدانية مخصص حصراً لرئيس فريق التقييم الخارجي.")
        try:
            days = max(1, min(7, int(request.POST.get('extension_requested_days', 2))))
        except (ValueError, TypeError):
            days = 2
        reason = request.POST.get('extension_request_reason', '').strip()
        if not reason:
            messages.error(request, "يرجى ذكر المبررات الموضوعية لطلب تمديد مدة الزيارة الميدانية.")
            return redirect('accreditation:caqa_phase4_5_console', pk=pk)
        visit.extension_requested_days = days
        visit.extension_request_reason = reason
        visit.extension_approved = False
        visit.save(update_fields=['extension_requested_days', 'extension_request_reason', 'extension_approved'])
        for staff in _dedupe(list(get_council_chairman_users()) + list(get_dg_accreditation_users())):
            send_notification(
                user=staff,
                title=f"طلب تمديد مدة الزيارة الميدانية (+{days} أيام) — {application.application_number}",
                message=f"طلب رئيس فريق المراجعة الخارجية تمديد الزيارة الميدانية لجامعة ({application.institution.name}) لمدة ({days}) أيام. المبرر: {reason}",
                url=f"/accreditation/{application.pk}/phase4-5/",
            )
        messages.success(request, f"تم رفع طلب تمديد الزيارة الميدانية (+{days} أيام) لاعتماده من رئيس المجلس / مدير عام الاعتماد.")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_chairman_unscheduled_visit(request, pk):
    """
    المرحلة (ج — دليل 2022م ص61 و68):
    رئيس المجلس يأمر بتنفيذ «زيارة مفاجئة غير مجدولة» (دون إشعار مسبق للمؤسسة)
    للتحقق من واقع المرافق أو الشواهد، وتُوثّق تلقائياً في سجل الزيارات الـ 7 الرسمية.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: الأمر بتنفيذ زيارة مفاجئة غير مجدولة مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    visit_date_raw = request.POST.get('unscheduled_visit_date', '').strip() or str(timezone.localdate())
    scope_notes = request.POST.get('unscheduled_scope_notes', '').strip()
    if not scope_notes:
        messages.error(request, "يرجى تحديد نطاق ومبررات الزيارة المفاجئة غير المجدولة.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        v_date = _date.fromisoformat(visit_date_raw)
    except ValueError:
        v_date = timezone.localdate()

    v_seq = AccreditationVisitRecord.objects.count() + 1
    v_code = f"VIS-SURP-{application.pk}-{v_seq:03d}"
    rec = AccreditationVisitRecord.objects.create(
        visit_code=v_code,
        application=application,
        institution=application.institution,
        visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
        status=AccreditationVisitRecord.RecordStatus.SCHEDULED,
        start_date=v_date,
        end_date=v_date,
        visit_location=application.institution.name,
        objectives_and_scope=scope_notes,
        ordered_by=request.user,
    )
    panel_users = _get_panel_users(application)
    if panel_users:
        rec.assigned_visitors.set(panel_users)
        for u in panel_users:
            send_notification(
                user=u,
                title=f"تكليف سري بزيارة مفاجئة غير مجدولة ({v_code}) — {application.application_number}",
                message=f"أمر رئيس المجلس بتنفيذ زيارة مفاجئة غير مجدولة (دون إخطار المؤسسة) بتاريخ ({v_date}). النطاق: {scope_notes}",
                url=f"/accreditation/{application.pk}/phase4-5/",
            )
    record_audit_log(
        user=request.user,
        action='CHAIRMAN_ORDERED_UNSCHEDULED_SURPRISE_VISIT',
        target_model='AccreditationVisitRecord',
        target_id=rec.pk,
        details=f"أمر رئيس المجلس بزيارة مفاجئة غير مجدولة ({v_code}) للطلب ({application.application_number}) بتاريخ ({v_date}).",
        request=request,
    )
    messages.success(request, f"تم توثيق أمر الزيارة المفاجئة غير المجدولة ({v_code}) بتاريخ ({v_date}) وإشعار فريق التقييم بسرية تامة (دون إخطار المؤسسة).")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_site_visit_record_activity(request, pk):
    """فريق التقييم الخارجي يوثّق أنشطة الزيارة الميدانية (معاينة مرافق/معامل، مقابلات، لقاء تحضيري/ختامي، وإنهاء الزيارة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: توثيق أعمال الزيارة الميدانية مخصص لأعضاء فريق التقييم الخارجي.")
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    visit = getattr(application, 'site_visit', None)
    if not visit:
        messages.error(request, "لا توجد خطة زيارة ميدانية مجدولة لهذا الطلب بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    kind = request.POST.get('record_kind', '').strip().upper()
    if kind == 'FACILITY':
        name = request.POST.get('facility_name', '').strip()
        obs = request.POST.get('detailed_observations', '').strip()
        if not name or not obs:
            messages.error(request, "يرجى إدخال اسم المرفق/المعمل وملاحظات المعاينة.")
            return redirect('accreditation:caqa_phase4_5_console', pk=pk)
        FacilityInspection.objects.create(
            visit=visit,
            category=request.POST.get('category', FacilityInspection.FacilityCategory.LABS),
            facility_name=name,
            inspector=request.user,
            capacity_students=int(request.POST.get('capacity_students') or 30),
            adequacy_rating=request.POST.get('adequacy_rating', FacilityInspection.AdequacyLevel.ADEQUATE),
            safety_compliance=bool(request.POST.get('safety_compliance')),
            detailed_observations=obs,
        )
        messages.success(request, f"تم توثيق معاينة المرفق ({name}) بنجاح.")
    elif kind == 'INTERVIEW':
        summary = request.POST.get('key_findings', '').strip()
        if not summary:
            messages.error(request, "يرجى إدخال ملخص مخرجات المقابلة الميدانية.")
            return redirect('accreditation:caqa_phase4_5_console', pk=pk)
        StakeholderInterview.objects.create(
            visit=visit,
            target_group=request.POST.get('target_group', StakeholderInterview.StakeholderGroup.CURRENT_STUDENTS),
            conducted_by=request.user,
            attendees_count=int(request.POST.get('attendees_count') or 10),
            interview_date=timezone.now(),
            key_themes_discussed='التحقق من مخرجات التعلم والكفايات المهنية والبيئة التعليمية ومواءمة سوق العمل.',
            feedback_summary=summary,
        )
        messages.success(request, "تم توثيق جلسة المقابلة الميدانية بنجاح.")
    elif kind == 'COMPLETE_VISIT':
        if not _is_panel_chair(request.user, application):
            return HttpResponseForbidden("غير مصرح لك: إعلان اكتمال الزيارة الميدانية واعتماد محضر اللقاء الختامي مخصص حصراً لرئيس فريق التقييم الخارجي.")
        exit_notes = request.POST.get('final_exit_meeting_notes', '').strip()
        try:
            with transaction.atomic():
                visit.status = SiteVisitSchedule.VisitStatus.COMPLETED
                if exit_notes:
                    visit.final_exit_meeting_notes = exit_notes
                visit.save(update_fields=['status', 'final_exit_meeting_notes'])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.SITE_VISIT_COMPLETED,
                    user=request.user,
                    reason="اكتمال تنفيذ محاور الزيارة الميدانية واللقاء التحضيري والختامي",
                    request=request,
                )
            messages.success(request, "تم إعلان اكتمال الزيارة الميدانية بنجاح؛ يمكنك الآن إصدار مسودة تقرير الزيارة.")
        except ValidationError as e:
            messages.error(request, f"تعذر إنهاء الزيارة: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_issue_draft_report(request, pk):
    """رئيس فريق التقييم الخارجي يصدر مسودة تقرير الزيارة الميدانية ويرسلها للجامعة لممارسة حق الرد الميداني."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_panel_chair(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: إصدار مسودة تقرير الزيارة الميدانية مخصص لرئيس فريق التقييم الخارجي.")
    if application.status != ApplicationStatus.SITE_VISIT_COMPLETED:
        messages.warning(request, "يجب إعلان اكتمال الزيارة الميدانية أولاً قبل إصدار مسودة التقرير.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    summary = request.POST.get('draft_executive_summary', '').strip()
    findings = request.POST.get('draft_findings_per_standard', '').strip()
    strengths = request.POST.get('preliminary_strengths', '').strip()
    gaps = request.POST.get('preliminary_gaps', '').strip()
    try:
        reply_days = max(3, min(30, int(request.POST.get('reply_days', 7))))
    except (ValueError, TypeError):
        reply_days = 7

    if not summary or not findings:
        messages.error(request, "يرجى تعبئة الملخص التنفيذي ونتائج المعايير لمسودة تقرير الزيارة الميدانية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            deadline = timezone.localdate() + timedelta(days=reply_days)
            rep, _ = ExternalReviewReport.objects.update_or_create(
                application=application,
                defaults={
                    'draft_executive_summary': summary,
                    'draft_findings_per_standard': findings,
                    'preliminary_strengths': strengths,
                    'preliminary_gaps': gaps,
                    'draft_sent_to_institution_date': now,
                    'response_deadline': deadline,
                },
            )
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.WAITING_INSTITUTION_RESPONSE,
                user=request.user,
                reason=f"إصدار مسودة تقرير الزيارة الميدانية وفتح حق الرد الميداني للجامعة حتى ({deadline})",
                request=request,
            )
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"مسودة تقرير الزيارة الميدانية — حق الرد الميداني ({application.application_number})",
                    message=f"أصدر فريق التقييم الخارجي مسودة تقرير الزيارة الميدانية. يحق للجامعة الرد وتصحيح أي وقائع مادية حتى تاريخ ({deadline}).",
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
            record_audit_log(
                user=request.user,
                action='SITE_VISIT_DRAFT_ISSUED_FOR_RIGHT_OF_REPLY',
                target_model='ExternalReviewReport',
                target_id=rep.pk,
                details=f"إرسال مسودة تقرير الزيارة الميدانية للجامعة لممارسة حق الرد حتى ({deadline}).",
                request=request,
            )
        messages.success(request, f"تم إصدار مسودة تقرير الزيارة الميدانية وفتح نافذة حق الرد للجامعة حتى ({deadline}).")
    except ValidationError as e:
        messages.error(request, f"تعذر إصدار المسودة: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_university_right_of_reply(request, pk):
    """الجامعة تمارس حق الرد الميداني على مسودة تقرير الزيارة قبل إصدار التقرير النهائي."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: تقديم حق الرد الميداني مخصص لممثلي الجامعة المعنية.")
    if application.status != ApplicationStatus.WAITING_INSTITUTION_RESPONSE:
        messages.warning(request, "نافذة حق الرد الميداني غير مفتوحة حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    reply_text = request.POST.get('institution_reply_text', '').strip()
    reply_file = request.FILES.get('institution_reply_file')
    if not reply_text:
        messages.error(request, "يرجى كتابة رد وتوضيحات الجامعة حول مسودة تقرير الزيارة الميدانية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    rep = getattr(application, 'external_report', None)
    if not rep:
        messages.error(request, "لا توجد مسودة تقرير زيارة ميدانية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        with transaction.atomic():
            rep.institution_reply_text = reply_text
            if reply_file:
                rep.institution_reply_file = reply_file
            rep.institution_reply_date = timezone.now()
            rep.save(update_fields=['institution_reply_text', 'institution_reply_file', 'institution_reply_date'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.RESPONSE_SUBMITTED,
                user=request.user,
                reason="تسليم رد الجامعة (حق الرد الميداني) على مسودة تقرير الزيارة الميدانية",
                request=request,
            )

            for panel_user in _get_panel_users(application):
                send_notification(
                    user=panel_user,
                    title=f"استلام رد الجامعة (حق الرد الميداني) — {application.application_number}",
                    message=f"قدّمت جامعة ({application.institution.name}) ردها الرسمي على مسودة تقرير الزيارة الميدانية. يرجى مراجعته وإصدار التقرير النهائي.",
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
        messages.success(request, "تم تسجيل وإرسال رد الجامعة (حق الرد الميداني) إلى فريق التقييم الخارجي بنجاح.")
    except ValidationError as e:
        messages.error(request, f"تعذر تقديم الرد: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_submit_final_visit_report(request, pk):
    """
    المرحلة الخامسة (الخطوة 4):
    فريق التقييم الخارجي يعدّ «التقرير النهائي للزيارة الميدانية» (متضمناً مناقشة رد الجامعة والتوصيات التطويرية)
    ويرسله إلى مدير عام الاعتماد والترخيص (تمهيداً لإعداد الملف الجامع في المرحلة السادسة).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_panel_chair(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: اعتماد وإرسال التقرير النهائي للزيارة الميدانية مخصص لرئيس فريق التقييم الخارجي.")
    if application.status not in [
        ApplicationStatus.SITE_VISIT_COMPLETED,
        ApplicationStatus.RESPONSE_SUBMITTED,
        ApplicationStatus.WAITING_INSTITUTION_RESPONSE,
    ]:
        messages.warning(request, "الطلب ليس في مرحلة إصدار التقرير النهائي للزيارة الميدانية حالياً.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    team_reply_resp = request.POST.get('team_response_to_reply', '').strip()
    ch1 = request.POST.get('chapter_1_intro', '').strip()
    ch2 = request.POST.get('chapter_2_standards_compliance', '').strip()
    ch3 = request.POST.get('chapter_3_strengths_and_proposals', '').strip()
    ch4 = request.POST.get('chapter_4_accreditation_recommendations', '').strip()
    final_text = request.POST.get('final_report_text', '').strip()
    if not final_text and (ch1 or ch2 or ch3 or ch4):
        final_text = (
            f"الفصل الأول — المقدمة والمنهجية:\n{ch1}\n\n"
            f"الفصل الثاني — مدى استيفاء المعايير:\n{ch2}\n\n"
            f"الفصل الثالث — نقاط القوة ومقترحات التحسين:\n{ch3}\n\n"
            f"الفصل الرابع — التوصيات النهائية للاعتماد:\n{ch4}"
        ).strip()
    dev_recs = request.POST.get('actionable_recommendations', '').strip() or ch3 or 'توصيات تطويرية لتعزيز الجودة والتحسين المستمر.'
    rec_choice = request.POST.get('final_recommendation', ExternalReviewReport.FinalRecommendation.FULL_ACCREDITATION).strip()

    if not final_text:
        messages.error(request, "يرجى كتابة الفصول الأربعة أو نص التقرير النهائي للزيارة الميدانية قبل الإرسال.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            visit_obj = getattr(application, 'site_visit', None)
            delivery_deadline = (
                visit_obj.end_date + timedelta(days=14)
                if (visit_obj and visit_obj.end_date)
                else timezone.localdate() + timedelta(days=14)
            )
            rep, _ = ExternalReviewReport.objects.get_or_create(
                application=application,
                defaults={
                    'draft_executive_summary': ch1[:400] if ch1 else final_text[:300],
                    'draft_findings_per_standard': ch2 or final_text,
                },
            )
            rep.team_response_to_reply = team_reply_resp
            rep.final_report_text = final_text
            rep.final_recommendation = (
                rec_choice
                if rec_choice in dict(ExternalReviewReport.FinalRecommendation.choices)
                else ExternalReviewReport.FinalRecommendation.FULL_ACCREDITATION
            )
            rep.final_submitted_to_council_date = now
            rep.save(update_fields=[
                'team_response_to_reply', 'final_report_text',
                'final_recommendation', 'final_submitted_to_council_date',
            ])

            rec_map = {
                ExternalReviewReport.FinalRecommendation.FULL_ACCREDITATION: FinalExternalEvaluationReport.RecommendationType.FULL_ACCREDITATION,
                ExternalReviewReport.FinalRecommendation.CONDITIONAL_ACCREDITATION: FinalExternalEvaluationReport.RecommendationType.CONDITIONAL_ACCREDITATION,
                ExternalReviewReport.FinalRecommendation.POSTPONE_OR_DENY: FinalExternalEvaluationReport.RecommendationType.DENIAL_OR_POSTPONEMENT,
            }
            team_names = "، ".join(u.get_full_name() or u.username for u in _get_panel_users(application))
            final_doc, _ = FinalExternalEvaluationReport.objects.update_or_create(
                application=application,
                defaults={
                    'cover_title': f"التقرير النهائي للمراجعة الخارجية (الفصول الأربعة) — {application.institution.name} ({application.application_number})",
                    'academic_year': application.academic_year,
                    'executive_summary': ch1 or rep.draft_executive_summary or final_text[:400],
                    'team_composition_and_expertise': team_names or (request.user.get_full_name() or request.user.username),
                    'evaluation_methodology': 'المراجعة المكتبية الفنية (المرحلة ت) + الزيارة الميدانية الشاملة (المرحلة ج) + التقرير النهائي ذو الفصول الأربعة (المرحلة ح).',
                    'standards_evaluation_results': ch2 or rep.draft_findings_per_standard or final_text,
                    'evidence_analysis': final_text,
                    'key_strengths': ch3 or rep.preliminary_strengths or 'نقاط القوة الموثقة ميدانياً.',
                    'deficiencies_and_gaps': rep.preliminary_gaps or 'الفجوات الموثقة ميدانياً.',
                    'actionable_recommendations': dev_recs,
                    'technical_opinion': ch4 or final_text,
                    'chapter_1_intro': ch1 or (rep.draft_executive_summary or final_text[:400]),
                    'chapter_2_standards_compliance': ch2 or (rep.draft_findings_per_standard or final_text),
                    'chapter_3_strengths_and_proposals': ch3 or dev_recs,
                    'chapter_4_accreditation_recommendations': ch4 or final_text,
                    'delivery_deadline_date': delivery_deadline,
                    'submitted_to_chairman_at': now,
                    'final_recommendation': rec_map.get(rep.final_recommendation, FinalExternalEvaluationReport.RecommendationType.FULL_ACCREDITATION),
                    'is_signed_by_chair': True,
                    'chair_signature_date': now,
                    'team_concurrence_confirmed': True,
                    'workflow_stage': FinalExternalEvaluationReport.WorkflowStep.SUBMITTED_TO_DG,
                },
            )

            # دليل 2022م (ص61–62 — المرحلة ح): يُسلّم التقرير النهائي ذو الفصول الأربعة مباشرةً لرئيس المجلس
            # ويدخل مرحلة المراجعة الفنية الإلزامية ومخاطبة الجامعة بالتوصيات والمحضر المشترك قبل فتح الملف الجامع (خ)
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING,
                user=request.user,
                reason="تسليم التقرير النهائي ذي الفصول الأربعة مباشرةً إلى رئيس المجلس (خلال 14 يوماً) وفتح مرحلة المراجعة الفنية الإلزامية والمحضر المشترك (ص61–62)",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"استلام التقرير النهائي ذي الفصول الأربعة (المرحلة ح) — {application.application_number}",
                    message=(
                        f"سلّم رئيس فريق المراجعة الخارجية التقرير النهائي ذا الفصول الأربعة لجامعة ({application.institution.name}) "
                        f"مباشرةً إليكم (مهلة التسليم: {delivery_deadline}). يرجى تشكيل لجنة المراجعة الفنية الإلزامية "
                        f"ومخاطبة الجامعة بالتوصيات لإعداد المحضر المشترك قبل رفع الملف الجامع."
                    ),
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )
            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"وصول التقرير النهائي للزيارة الميدانية (قيد المراجعة الفنية الإلزامية) — {application.application_number}",
                    message=f"سلّم رئيس الفريق التقرير النهائي لجامعة ({application.institution.name}) لرئيس المجلس، وسيُفتح تجميع الملف الجامع فور اعتماد المحضر المشترك للجنة الفنية.",
                    url=f"/accreditation/{application.pk}/phase4-5/",
                )

            record_audit_log(
                user=request.user,
                action='FINAL_4CHAPTER_REPORT_SUBMITTED_TO_CHAIRMAN',
                target_model='FinalExternalEvaluationReport',
                target_id=final_doc.pk,
                details=f"تسليم التقرير النهائي ذي الفصول الأربعة للطلب ({application.application_number}) مباشرةً إلى رئيس المجلس (الموعد النظامي: {delivery_deadline}).",
                request=request,
            )
        messages.success(
            request,
            "تم اعتماد وتسليم التقرير النهائي ذي الفصول الأربعة مباشرةً إلى رئيس المجلس، وبدأت مرحلة المراجعة الفنية الإلزامية ومخاطبة الجامعة بالتوصيات (المرحلة ح)."
        )
    except ValidationError as e:
        messages.error(request, f"تعذر إرسال التقرير النهائي: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_council_send_recommendations(request, pk):
    """المرحلة (ح — دليل 2022م ص62): رئيس المجلس يخاطب الجامعة رسمياً بتوصيات التقرير النهائي لطلب ردها الرسمي."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: مخاطبة الجامعة بتوصيات التقرير النهائي مخصصة حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    final_doc = getattr(application, 'final_evaluation_report', None)
    if not final_doc:
        messages.error(request, "لا يوجد تقرير نهائي معتمد بعد لمخاطبة الجامعة بتوصياته.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    memo = request.POST.get('council_recommendations_memo', '').strip()
    if not memo:
        messages.error(request, "يرجى كتابة مذكرة التوصيات الموجّهة من المجلس إلى المؤسسة التعليمية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    final_doc.council_recommendations_memo = memo
    final_doc.council_sent_recommendations_at = timezone.now()
    final_doc.save(update_fields=['council_recommendations_memo', 'council_sent_recommendations_at'])

    for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
        send_notification(
            user=rec,
            title=f"مخاطبة رسمية من مجلس الاعتماد بتوصيات التقرير النهائي — {application.application_number}",
            message=f"وجّه رئيس المجلس إليكم توصيات التقرير النهائي للمراجعة الخارجية للرد الرسمي عليها قبل إعداد المحضر المشترك: {memo[:200]}",
            url=f"/accreditation/{application.pk}/phase4-5/",
        )
    record_audit_log(
        user=request.user,
        action='COUNCIL_SENT_FINAL_RECOMMENDATIONS_TO_UNI',
        target_model='FinalExternalEvaluationReport',
        target_id=final_doc.pk,
        details=f"مخاطبة جامعة ({application.institution.name}) بتوصيات التقرير النهائي للطلب ({application.application_number}).",
        request=request,
    )
    messages.success(request, "تم إرسال مخاطبة المجلس بالتوصيات إلى الجامعة بانتظار ردها الرسمي ومناقشته في المحضر المشترك.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_uni_reply_recommendations(request, pk):
    """المرحلة (ح — دليل 2022م ص62): الجامعة تقدّم ردها الرسمي على توصيات المجلس لمناقشته في المحضر المشترك."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: تقديم رد الجامعة على توصيات المجلس مخصص لممثلي الجامعة المعنية.")

    final_doc = getattr(application, 'final_evaluation_report', None)
    if not final_doc or not final_doc.council_sent_recommendations_at:
        messages.error(request, "لم تصل مخاطبة رسمية من المجلس بتوصيات التقرير النهائي للرد عليها بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    reply_text = request.POST.get('uni_recommendations_reply_text', '').strip()
    reply_file = request.FILES.get('uni_recommendations_reply_file')
    if not reply_text:
        messages.error(request, "يرجى كتابة رد المؤسسة الرسمي على توصيات مجلس الاعتماد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    final_doc.uni_recommendations_reply_text = reply_text
    if reply_file:
        final_doc.uni_recommendations_reply_file = reply_file
    final_doc.uni_recommendations_reply_at = timezone.now()
    final_doc.save(update_fields=[
        'uni_recommendations_reply_text', 'uni_recommendations_reply_file', 'uni_recommendations_reply_at',
    ])

    committee = getattr(application, 'technical_report_review', None)
    recipients = list(get_council_chairman_users()) + _get_panel_users(application)
    if committee:
        recipients.append(committee.chair_member)
        recipients.extend(list(committee.committee_members.all()))
    for u in _dedupe(recipients):
        send_notification(
            user=u,
            title=f"استلام رد الجامعة الرسمي على توصيات التقرير النهائي — {application.application_number}",
            message=f"قدّمت جامعة ({application.institution.name}) ردها الرسمي على توصيات المجلس تمهيداً لإعداد المحضر المشترك للجنة المراجعة الفنية.",
            url=f"/accreditation/{application.pk}/phase4-5/",
        )
    record_audit_log(
        user=request.user,
        action='UNI_REPLIED_TO_COUNCIL_RECOMMENDATIONS',
        target_model='FinalExternalEvaluationReport',
        target_id=final_doc.pk,
        details=f"استلام رد جامعة ({application.institution.name}) الرسمي على توصيات التقرير النهائي للطلب ({application.application_number}).",
        request=request,
    )
    messages.success(request, "تم تسجيل وإرسال رد جامعتكم الرسمي على توصيات المجلس إلى لجنة المراجعة الفنية ورئيس المجلس.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_form_technical_review_committee(request, pk):
    """
    دليل أبريل 2022 (ص55، 61–62):
    رئيس المجلس يشكّل «لجنة المراجعة الفنية» من أعضاء مجلس الإدارة لتدقيق التقرير النهائي
    لفريق المراجعة الخارجية (الفصول الـ 4 الرسمية + مهلة الأسبوعين) وإعداد المحضر المشترك لمناقشة رد الجامعة.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: تشكيل لجنة المراجعة الفنية من أعضاء المجلس مخصص لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (getattr(application, 'external_report', None) or getattr(application, 'final_evaluation_report', None)):
        messages.error(request, "يجب ورود تقرير المراجعة الخارجية أولاً قبل تشكيل لجنة المراجعة الفنية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    chair_id = request.POST.get('chair_member_id', '').strip()
    member_ids = [int(mid) for mid in request.POST.getlist('committee_member_ids') if mid.isdigit()]
    if not chair_id.isdigit():
        messages.error(request, "يرجى اختيار رئيس لجنة المراجعة الفنية من أعضاء مجلس الإدارة.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    chair_member = get_object_or_404(User, pk=int(chair_id))
    members = list(User.objects.filter(pk__in=member_ids))

    with transaction.atomic():
        committee, _ = TechnicalReportReviewCommittee.objects.update_or_create(
            application=application,
            defaults={
                'chair_member': chair_member,
                'formed_by': request.user,
                'status': TechnicalReportReviewCommittee.ReviewStatus.FORMED,
            },
        )
        committee.committee_members.set(members)

        for target in _dedupe([chair_member] + members):
            send_notification(
                user=target,
                title=f"تكليف بلجنة المراجعة الفنية لتقرير المراجعة الخارجية — {application.application_number}",
                message=(
                    f"شكّل رئيس المجلس لجنة المراجعة الفنية (من أعضاء المجلس) لتدقيق الفصول الأربعة لتقرير المراجعة الخارجية "
                    f"لجامعة ({application.institution.name}) ومناقشة رد الجامعة مع الفريق وإعداد المحضر المشترك (دليل 2022 ص61-62)."
                ),
                url=f"/accreditation/{application.pk}/phase4-5/",
            )
        record_audit_log(
            user=request.user,
            action='TECHNICAL_REPORT_REVIEW_COMMITTEE_FORMED',
            target_model='TechnicalReportReviewCommittee',
            target_id=committee.pk,
            details=f"تشكيل لجنة المراجعة الفنية للطلب ({application.application_number}) برئاسة ({chair_member.username}).",
            request=request,
        )

    messages.success(request, f"تم تشكيل لجنة المراجعة الفنية برئاسة ({chair_member.get_full_name() or chair_member.username}) وإشعار أعضائها.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_submit_technical_review(request, pk):
    """
    دليل أبريل 2022 (ص55، 61–62):
    لجنة المراجعة الفنية توثق تدقيق الفصول الأربعة لتقرير المراجعة الخارجية (والتزام مهلة الأسبوعين)
    وترفع تقريرها الفني + «المحضر المشترك لمناقشة رد الجامعة مع فريق المراجعة الخارجية» تمهيداً لجلسة المجلس.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    committee = getattr(application, 'technical_report_review', None)
    if not committee:
        messages.error(request, "لم يتم تشكيل لجنة المراجعة الفنية لهذا الطلب بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    is_member = (
        is_authorized_chairman(request.user)
        or committee.chair_member_id == request.user.id
        or committee.committee_members.filter(pk=request.user.pk).exists()
    )
    if not is_member:
        return HttpResponseForbidden("غير مصرح لك: رفع تقرير المراجعة الفنية والمحضر المشترك مخصص لأعضاء لجنة المراجعة الفنية أو رئيس المجلس.")

    findings = request.POST.get('technical_review_findings', '').strip()
    joint_minutes = request.POST.get('joint_discussion_minutes', '').strip()
    if not findings:
        messages.error(request, "يرجى كتابة نتائج وملاحظات لجنة المراجعة الفنية حول تقرير المراجعة الخارجية.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    with transaction.atomic():
        committee.ch1_intro_verified = bool(request.POST.get('ch1_intro_verified'))
        committee.ch2_compliance_verified = bool(request.POST.get('ch2_compliance_verified'))
        committee.ch3_strengths_recs_verified = bool(request.POST.get('ch3_strengths_recs_verified'))
        committee.ch4_accreditation_rec_verified = bool(request.POST.get('ch4_accreditation_rec_verified'))
        committee.report_delivery_within_2weeks = bool(request.POST.get('report_delivery_within_2weeks'))
        committee.technical_review_findings = findings
        committee.joint_discussion_minutes = joint_minutes
        committee.status = (
            TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
            if joint_minutes
            else TechnicalReportReviewCommittee.ReviewStatus.REVIEW_SUBMITTED
        )
        committee.submitted_at = timezone.now()
        committee.save()

        # عند اعتماد المحضر المشترك للجنة المراجعة الفنية الإلزامية، ينتقل الطلب إلى FINAL_REPORT_READY لفتح الملف الجامع (المرحلة خ)
        if (
            committee.status == TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
            and application.status == ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING
        ):
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.FINAL_REPORT_READY,
                user=request.user,
                reason="اعتماد تقرير لجنة المراجعة الفنية والمحضر المشترك لمناقشة رد الجامعة وفتح المرحلة (خ: الملف الجامع) — دليل 2022م ص62",
                request=request,
            )

        for rec in _dedupe(list(get_council_chairman_users()) + list(get_dg_accreditation_users()) + list(get_secretary_general_users())):
            send_notification(
                user=rec,
                title=f"اكتمال المراجعة الفنية والمحضر المشترك — {application.application_number}",
                message=(
                    f"رفعت لجنة المراجعة الفنية تقريرها ({committee.get_status_display()}) لجامعة ({application.institution.name}) "
                    f"تمهيداً لعرض الملف الجامع في جلسة مجلس الإدارة النهائية."
                ),
                url=f"/accreditation/{application.pk}/phase6/",
            )
        record_audit_log(
            user=request.user,
            action='TECHNICAL_REPORT_REVIEW_SUBMITTED',
            target_model='TechnicalReportReviewCommittee',
            target_id=committee.pk,
            details=f"رفع تقرير لجنة المراجعة الفنية ({committee.status}) للطلب ({application.application_number}).",
            request=request,
        )

    messages.success(request, f"تم اعتماد ورفع تقرير لجنة المراجعة الفنية ({committee.get_status_display()}) بنجاح.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_save_indicator_evaluation(request, pk):
    """
    تقييم مؤشر أداء من قِبل عضو/رئيس لجنة المقيمين الخارجيين وفق الدليل الرسمي:
    - الدرجة المستحقة الرقمية (awarded_score من 0 إلى الدرجة الفعالة للمؤشر).
    - أدوات التحقق الأربع: فحص الوثائق / ملاحظة / مقابلة فردية / مقابلة جماعية.
    - رقم المرفق والملاحظات ونقاط القوة والضعف.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: تقييم المؤشرات وتوثيق أدوات التحقق مخصص لفريق التقييم الخارجي المعتمد.")
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    ind_id = request.POST.get('indicator_id', '').strip()
    if not ind_id.isdigit():
        messages.error(request, "لم يتم تحديد المؤشر بشكل صحيح.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    indicator = get_object_or_404(StandardIndicator.objects.select_related('category'), pk=int(ind_id))
    ssr = getattr(application, 'self_study_report', None)
    has_labs = ssr.has_program_labs if ssr else True
    prog_sector = (
        application.program.academic_sector
        if application.program_id and getattr(application.program, 'academic_sector', None)
        else AcademicSector.GENERAL
    )
    eff_map = get_effective_indicator_max_scores(indicator.category, academic_sector=prog_sector, has_labs=has_labs)
    eff_max = eff_map.get(indicator.id, indicator.max_score or Decimal('10.00'))

    raw_score = request.POST.get('awarded_score', '').strip().replace(',', '.')
    try:
        awarded = Decimal(raw_score)
    except (InvalidOperation, ValueError):
        messages.error(request, "يرجى إدخال درجة رقمية صحيحة للمؤشر.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    if awarded < Decimal('0') or awarded > eff_max:
        messages.error(request, f"يجب أن تكون الدرجة المستحقة بين (0) والدرجة النهائية للمؤشر ({eff_max}).")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    # مزامنة سلم التقدير القياسي تلقائياً من النسبة المئوية للدرجة
    ratio = (awarded / eff_max) if eff_max > Decimal('0') else Decimal('0')
    if ratio >= Decimal('0.85'):
        auto_level = RubricEvaluationLevel.FULLY_MET
    elif ratio >= Decimal('0.65'):
        auto_level = RubricEvaluationLevel.SUBSTANTIALLY_MET
    elif ratio >= Decimal('0.35'):
        auto_level = RubricEvaluationLevel.PARTIALLY_MET
    else:
        auto_level = RubricEvaluationLevel.NOT_MET

    score_obj, _ = IndicatorEvaluationScore.objects.update_or_create(
        application=application,
        indicator=indicator,
        evaluator=request.user,
        defaults={
            'awarded_score': awarded,
            'score_level': auto_level,
            'source_document_review': bool(request.POST.get('source_document_review')),
            'source_observation': bool(request.POST.get('source_observation')),
            'source_individual_interview': bool(request.POST.get('source_individual_interview')),
            'source_group_interview': bool(request.POST.get('source_group_interview')),
            'attachment_ref': request.POST.get('attachment_ref', '').strip(),
            'strengths': request.POST.get('strengths', '').strip(),
            'weaknesses': request.POST.get('weaknesses', '').strip(),
            'evidence_verification_notes': request.POST.get('evidence_verification_notes', '').strip(),
        },
    )
    record_audit_log(
        user=request.user,
        action='EXTERNAL_INDICATOR_SCORED_4TOOLS',
        target_model='IndicatorEvaluationScore',
        target_id=score_obj.pk,
        details=f"تقييم المؤشر ({indicator.code}) بدرجة ({awarded}/{eff_max}) للطلب ({application.application_number}).",
        request=request,
    )
    messages.success(request, f"تم حفظ درجة المؤشر ({indicator.code}): {awarded} / {eff_max} وأدوات التحقق بنجاح.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_verify_evidence_checklist(request, pk):
    """
    مطابقة الشاهد المرجعي الرسمي المرقّم من قِبل لجنة المقيمين الخارجيين (مطابق ✓ / غير مطابق ✗ + ملاحظات).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: مطابقة الشواهد الرسمية مخصصة لفريق التقييم الخارجي المعتمد.")
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    req_ev_id = request.POST.get('required_evidence_id', '').strip()
    if not req_ev_id.isdigit():
        messages.error(request, "لم يتم تحديد الشاهد المرجعي.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    req_ev = get_object_or_404(StandardRequiredEvidence, pk=int(req_ev_id))
    match_val = request.POST.get('reviewer_match', SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED).strip()
    valid_m = {c[0] for c in SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.choices}
    if match_val not in valid_m:
        match_val = SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.PENDING

    item, _ = SelfStudyEvidenceChecklistItem.objects.get_or_create(
        application=application,
        required_evidence=req_ev,
    )
    item.reviewer_match = match_val
    item.reviewer_notes = request.POST.get('reviewer_notes', '').strip()
    item.verified_by = request.user
    item.verified_at = timezone.now()
    item.save(update_fields=['reviewer_match', 'reviewer_notes', 'verified_by', 'verified_at', 'updated_at'])

    messages.success(request, f"تم توثيق مطابقة الشاهد ({req_ev.code}): {item.get_reviewer_match_display()}.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_save_category_summary(request, pk):
    """
    حفظ خلاصة لجنة المقيمين الخارجيين لكل معيار رئيسي:
    الحكم اللفظي (مستوفٍ / مستوفٍ جزئياً / غير مستوفٍ) + نقاط القوة + نقاط الضعف + مقترحات التحسين.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: تحرير خلاصة المعيار مخصص لفريق التقييم الخارجي المعتمد.")
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    cat_id = request.POST.get('category_id', '').strip()
    if not cat_id.isdigit():
        messages.error(request, "لم يتم تحديد المعيار الرئيسي.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    category = get_object_or_404(StandardCategory, pk=int(cat_id))
    judgment = request.POST.get('verbal_judgment', StandardCategoryEvaluationSummary.VerbalJudgment.PARTIALLY_MET).strip()
    valid_j = {c[0] for c in StandardCategoryEvaluationSummary.VerbalJudgment.choices}
    if judgment not in valid_j:
        judgment = StandardCategoryEvaluationSummary.VerbalJudgment.PARTIALLY_MET

    summary, _ = StandardCategoryEvaluationSummary.objects.update_or_create(
        application=application,
        category=category,
        defaults={
            'verbal_judgment': judgment,
            'strengths': request.POST.get('strengths', '').strip(),
            'weaknesses': request.POST.get('weaknesses', '').strip(),
            'improvement_suggestions': request.POST.get('improvement_suggestions', '').strip(),
            'committee_notes': request.POST.get('committee_notes', '').strip(),
            'updated_by': request.user,
        },
    )
    record_audit_log(
        user=request.user,
        action='EXTERNAL_CATEGORY_SUMMARY_SAVED',
        target_model='StandardCategoryEvaluationSummary',
        target_id=summary.pk,
        details=f"حفظ خلاصة المعيار ({category.code}) بحكم ({summary.get_verbal_judgment_display()}) للطلب ({application.application_number}).",
        request=request,
    )
    messages.success(request, f"تم حفظ خلاصة المعيار ({category.code}) ونقاط القوة والضعف ومقترحات التحسين.")
    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase4_save_all_evaluations(request, pk):
    """
    الحفظ الجامع للكل دفعة واحدة في المرحلة الرابعة (المراجعة المكتبية الفنية):
    يحفظ جميع درجات المؤشرات + أدوات التحقق الأربع + مطابقة الشواهد المرجعية الرسمية + خلاصات جميع المعايير
    داخل معاملة ذرّية واحدة (@transaction.atomic) مع إعادة احتساب المجموع الموزون تلقائياً.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'program', 'standard_version'),
        pk=pk,
    )
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden(
            "غير مصرح لك: الحفظ الجامع لتقييمات المراجعة الخارجية مخصص لأعضاء فريق التقييم الخارجي المعتمدين."
        )
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    ssr = getattr(application, 'self_study_report', None)
    has_labs = ssr.has_program_labs if ssr else True
    prog_sector = AcademicSector.GENERAL
    if application.program_id and getattr(application.program, 'academic_sector', None):
        prog_sector = application.program.academic_sector
    elif application.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
        prog_sector = AcademicSector.MEDICAL_HEALTH

    categories = list(application.get_applicable_categories())
    valid_matches = {c[0] for c in SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.choices}
    valid_judgments = {c[0] for c in StandardCategoryEvaluationSummary.VerbalJudgment.choices}
    existing_checklist_ids = set(
        SelfStudyEvidenceChecklistItem.objects.filter(application=application).values_list('required_evidence_id', flat=True)
    )

    saved_indicators = 0
    saved_evidences = 0
    saved_summaries = 0
    invalid_scores = []
    now = timezone.now()

    with transaction.atomic():
        for cat in categories:
            # 1. درجات المؤشرات وأدوات التحقق الأربع
            eff_map = get_effective_indicator_max_scores(cat, academic_sector=prog_sector, has_labs=has_labs)
            for ind in cat.indicators.all():
                if ind.id not in eff_map:
                    continue
                eff_max = eff_map[ind.id]
                raw_score = request.POST.get(f'ind_score_{ind.id}', '').strip().replace(',', '.')
                if raw_score == '':
                    continue
                try:
                    awarded = Decimal(raw_score)
                except (InvalidOperation, ValueError):
                    invalid_scores.append(f"{ind.code} (قيمة غير رقمية)")
                    continue
                if awarded < Decimal('0') or awarded > eff_max:
                    invalid_scores.append(f"{ind.code} (يجب أن تكون بين 0 و {eff_max})")
                    continue

                ratio = (awarded / eff_max) if eff_max > Decimal('0') else Decimal('0')
                if ratio >= Decimal('0.85'):
                    auto_level = RubricEvaluationLevel.FULLY_MET
                elif ratio >= Decimal('0.65'):
                    auto_level = RubricEvaluationLevel.SUBSTANTIALLY_MET
                elif ratio >= Decimal('0.35'):
                    auto_level = RubricEvaluationLevel.PARTIALLY_MET
                else:
                    auto_level = RubricEvaluationLevel.NOT_MET

                IndicatorEvaluationScore.objects.update_or_create(
                    application=application,
                    indicator=ind,
                    evaluator=request.user,
                    defaults={
                        'awarded_score': awarded,
                        'score_level': auto_level,
                        'source_document_review': bool(request.POST.get(f'ind_src_doc_{ind.id}')),
                        'source_observation': bool(request.POST.get(f'ind_src_obs_{ind.id}')),
                        'source_individual_interview': bool(request.POST.get(f'ind_src_indv_{ind.id}')),
                        'source_group_interview': bool(request.POST.get(f'ind_src_grp_{ind.id}')),
                        'attachment_ref': request.POST.get(f'ind_attach_{ind.id}', '').strip(),
                        'evidence_verification_notes': request.POST.get(f'ind_notes_{ind.id}', '').strip(),
                    },
                )
                saved_indicators += 1

            # 2. مطابقة الشواهد والأدلة المرجعية الرسمية للمعيار
            for rev in cat.required_evidences.filter(is_active=True):
                if (
                    application.track == AccreditationTrackType.PROGRAMMATIC
                    and rev.applicable_sector != AcademicSector.GENERAL
                    and prog_sector != AcademicSector.GENERAL
                    and rev.applicable_sector != prog_sector
                ):
                    continue
                match_key = f'ev_match_{rev.id}'
                notes_key = f'ev_notes_{rev.id}'
                if match_key not in request.POST and notes_key not in request.POST:
                    continue
                match_val = request.POST.get(match_key, '').strip()
                notes_val = request.POST.get(notes_key, '').strip()
                if match_val not in valid_matches:
                    match_val = SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.PENDING
                if (
                    match_val == SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.PENDING
                    and not notes_val
                    and rev.id not in existing_checklist_ids
                ):
                    continue
                item, _ = SelfStudyEvidenceChecklistItem.objects.get_or_create(
                    application=application,
                    required_evidence=rev,
                )
                item.reviewer_match = match_val
                item.reviewer_notes = notes_val
                item.verified_by = request.user
                item.verified_at = now
                item.save(update_fields=['reviewer_match', 'reviewer_notes', 'verified_by', 'verified_at', 'updated_at'])
                saved_evidences += 1

            # 3. خلاصة المعيار الرئيسي (الحكم اللفظي + القوة + الضعف + مقترحات التحسين)
            judgment = request.POST.get(f'cat_judgment_{cat.id}', '').strip()
            strengths = request.POST.get(f'cat_strengths_{cat.id}', '').strip()
            weaknesses = request.POST.get(f'cat_weaknesses_{cat.id}', '').strip()
            improve = request.POST.get(f'cat_improve_{cat.id}', '').strip()
            if judgment in valid_judgments or strengths or weaknesses or improve:
                final_j = (
                    judgment
                    if judgment in valid_judgments
                    else StandardCategoryEvaluationSummary.VerbalJudgment.PARTIALLY_MET
                )
                StandardCategoryEvaluationSummary.objects.update_or_create(
                    application=application,
                    category=cat,
                    defaults={
                        'verbal_judgment': final_j,
                        'strengths': strengths,
                        'weaknesses': weaknesses,
                        'improvement_suggestions': improve,
                        'updated_by': request.user,
                    },
                )
                saved_summaries += 1

        weighted = compute_application_weighted_scores(application, has_labs=has_labs)
        record_audit_log(
            user=request.user,
            action='EXTERNAL_PANEL_EVALUATION_SAVED_ALL',
            target_model='AccreditationApplication',
            target_id=application.pk,
            details=(
                f"حفظ جامع لتقييمات المراجعة الخارجية ({application.application_number}): "
                f"{saved_indicators} مؤشر، {saved_evidences} شاهد مرجعي، {saved_summaries} خلاصة معيار "
                f"— المجموع الموزون: {weighted['grand_weighted_score']:.2f}%."
            ),
            request=request,
        )

    if saved_indicators or saved_evidences or saved_summaries:
        messages.success(
            request,
            f"تم حفظ جميع تقييمات المراجعة الخارجية دفعة واحدة بنجاح: "
            f"({saved_indicators}) مؤشر، ({saved_evidences}) شاهد مرجعي، ({saved_summaries}) خلاصة معيار "
            f"| المجموع الموزون المحدّث: {weighted['grand_weighted_score']:.2f}%.",
        )
    else:
        messages.info(request, "لم يتم رصد حقول مملوءة جديدة للحفظ؛ يرجى تعبئة الدرجات أو الشواهد أو الخلاصات ثم الضغط على «حفظ الكل».")

    if invalid_scores:
        preview = "، ".join(invalid_scores[:6])
        extra = f" (+{len(invalid_scores) - 6} أخرى)" if len(invalid_scores) > 6 else ""
        messages.warning(request, f"تم تخطي بعض المؤشرات لخروج الدرجة عن النطاق المسموح: {preview}{extra}.")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)


@login_required
def phase5_save_all_site_visit(request, pk):
    """
    الحفظ الجامع لأعمال الزيارة الميدانية في المرحلة الخامسة دفعة واحدة:
    يحفظ جميع معاينات المرافق/المعامل + جميع المقابلات الميدانية + محضر اللقاء الختامي
    مع خيار إعلان اكتمال الزيارة الميدانية بنفس الضغطة لرئيس الفريق.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not _is_panel_member(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: توثيق أعمال الزيارة الميدانية مخصص لأعضاء فريق التقييم الخارجي.")
    if (locked := _block_if_evaluation_locked(application)):
        return locked

    visit = getattr(application, 'site_visit', None)
    if not visit:
        messages.error(request, "لا توجد خطة زيارة ميدانية مجدولة لهذا الطلب بعد.")
        return redirect('accreditation:caqa_phase4_5_console', pk=pk)

    action_type = request.POST.get('action_type', 'save_all').strip().lower()
    if action_type == 'save_and_complete' and not _is_panel_chair(request.user, application):
        return HttpResponseForbidden("غير مصرح لك: إعلان اكتمال الزيارة الميدانية مخصص حصراً لرئيس فريق التقييم الخارجي.")

    fac_cats = request.POST.getlist('facility_category[]')
    fac_names = request.POST.getlist('facility_name[]')
    fac_ratings = request.POST.getlist('adequacy_rating[]')
    fac_caps = request.POST.getlist('capacity_students[]')
    fac_obs_list = request.POST.getlist('detailed_observations[]')

    int_groups = request.POST.getlist('target_group[]')
    int_counts = request.POST.getlist('attendees_count[]')
    int_findings = request.POST.getlist('key_findings[]')
    exit_notes = request.POST.get('final_exit_meeting_notes', '').strip()
    edu_resources_eval = request.POST.get('educational_resources_evaluation', '').strip()

    valid_fac_cats = {c[0] for c in FacilityInspection.FacilityCategory.choices}
    valid_adequacy = {c[0] for c in FacilityInspection.AdequacyLevel.choices}
    valid_groups = {c[0] for c in StakeholderInterview.StakeholderGroup.choices}

    saved_facilities = 0
    saved_interviews = 0

    try:
        with transaction.atomic():
            for i in range(max(len(fac_names), len(fac_obs_list))):
                name = (fac_names[i] if i < len(fac_names) else '').strip()
                obs = (fac_obs_list[i] if i < len(fac_obs_list) else '').strip()
                if not name and not obs:
                    continue
                if not name:
                    name = f"مرفق/معمل ميداني #{i + 1}"
                if not obs:
                    obs = "تمت المعاينة الميدانية والتحقق من جاهزية المرفق والتجهيزات."
                cat_v = (fac_cats[i] if i < len(fac_cats) else FacilityInspection.FacilityCategory.LABS).strip()
                rat_v = (fac_ratings[i] if i < len(fac_ratings) else FacilityInspection.AdequacyLevel.ADEQUATE).strip()
                cap_raw = (fac_caps[i] if i < len(fac_caps) else '30').strip()
                try:
                    cap_val = max(1, int(cap_raw))
                except (ValueError, TypeError):
                    cap_val = 30
                FacilityInspection.objects.create(
                    visit=visit,
                    category=cat_v if cat_v in valid_fac_cats else FacilityInspection.FacilityCategory.LABS,
                    facility_name=name,
                    inspector=request.user,
                    capacity_students=cap_val,
                    adequacy_rating=rat_v if rat_v in valid_adequacy else FacilityInspection.AdequacyLevel.ADEQUATE,
                    safety_compliance=True,
                    detailed_observations=obs,
                )
                saved_facilities += 1

            for i in range(max(len(int_groups), len(int_findings))):
                summary = (int_findings[i] if i < len(int_findings) else '').strip()
                if not summary:
                    continue
                grp_v = (int_groups[i] if i < len(int_groups) else StakeholderInterview.StakeholderGroup.CURRENT_STUDENTS).strip()
                cnt_raw = (int_counts[i] if i < len(int_counts) else '15').strip()
                try:
                    cnt_val = max(1, int(cnt_raw))
                except (ValueError, TypeError):
                    cnt_val = 15
                StakeholderInterview.objects.create(
                    visit=visit,
                    target_group=grp_v if grp_v in valid_groups else StakeholderInterview.StakeholderGroup.CURRENT_STUDENTS,
                    conducted_by=request.user,
                    attendees_count=cnt_val,
                    interview_date=timezone.now(),
                    key_themes_discussed='التحقق من مخرجات التعلم والكفايات المهنية والبيئة التعليمية ومواءمة سوق العمل.',
                    feedback_summary=summary,
                )
                saved_interviews += 1

            visit_update_fields = []
            if exit_notes:
                visit.final_exit_meeting_notes = exit_notes
                visit_update_fields.append('final_exit_meeting_notes')
            if edu_resources_eval:
                visit.educational_resources_evaluation = edu_resources_eval
                visit_update_fields.append('educational_resources_evaluation')
            if visit_update_fields:
                visit.save(update_fields=visit_update_fields)

            completed_now = False
            if action_type == 'save_and_complete' and application.status == ApplicationStatus.SITE_VISIT_SCHEDULED:
                visit.status = SiteVisitSchedule.VisitStatus.COMPLETED
                visit.save(update_fields=['status'])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.SITE_VISIT_COMPLETED,
                    user=request.user,
                    reason="الحفظ الجامع لأعمال الزيارة الميدانية وإعلان اكتمالها واعتماد محضر اللقاء الختامي",
                    request=request,
                )
                completed_now = True

            record_audit_log(
                user=request.user,
                action='SITE_VISIT_SAVED_ALL',
                target_model='SiteVisitSchedule',
                target_id=visit.pk,
                details=(
                    f"حفظ جامع لأعمال الزيارة الميدانية ({application.application_number}): "
                    f"({saved_facilities}) مرفق، ({saved_interviews}) مقابلة"
                    + (" + إعلان اكتمال الزيارة الميدانية." if completed_now else ".")
                ),
                request=request,
            )

        if completed_now:
            messages.success(
                request,
                f"تم حفظ جميع التوثيقات الميدانية ({saved_facilities} مرفق، {saved_interviews} مقابلة) وإعلان اكتمال الزيارة الميدانية بنجاح.",
            )
        elif saved_facilities or saved_interviews or exit_notes:
            messages.success(
                request,
                f"تم حفظ أعمال الزيارة الميدانية دفعة واحدة بنجاح: ({saved_facilities}) معاينة مرفق، ({saved_interviews}) مقابلة ميدانية.",
            )
        else:
            messages.info(request, "لم يتم إدخال معاينات أو مقابلات جديدة للحفظ.")
    except ValidationError as e:
        messages.error(request, f"تعذر حفظ أعمال الزيارة الميدانية: {e.message}")

    return redirect('accreditation:caqa_phase4_5_console', pk=pk)
