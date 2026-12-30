"""
مسار المرحلة السادسة المحدّث لدورة الاعتماد الأكاديمي (مجلس الاعتماد الأكاديمي اليمني):
==================================================================================
1. إعداد «ملف الجامعة الجامع» بواسطة مدير عام الاعتماد والترخيص (6 مكونات متكاملة):
   (1) تقرير الطلب، (2) الاتفاقية الموقّعة، (3) التقييم الذاتي وشواهده،
   (4) تقرير الفحص الأولي للجاهزية، (5) التقرير الأولي للمراجعة المكتبية، (6) التقرير النهائي للزيارة الميدانية.
   ويُرسل مباشرةً إلى رئيس المجلس (مع إحاطة إدارية للأمين العام والسكرتارية).
2. جلسة القرار النهائي لمجلس الإدارة:
   - رئيس المجلس ينشئ جلسة جديدة مكتملة النصاب الديناميكي (المادة 6) ويدعو الأعضاء.
   - التصويت المتدرج الخماسي (ذهبي / فضي مشروط / برونزي / جيد / لا يوافق) + ملاحظات وتوصيات.
   - إنهاء الجلسة واستخلاص النتائج وإصدار القرار النهائي (`AccreditationDecision`).
3. الدفعة الثالثة والأخيرة الآلية (`30%`) والقفل المالي الصارم قبل إصدار الشهادة:
   - في حال صدور قرار منح الاعتماد، يصدر النظام آلياً مطالبة «الدفعة الثالثة (30%)» من اللائحة المالية الوطنية.
   - تسدّد الجامعة الدفعة الثالثة -> يتحقق مدير عام الشؤون المالية ويغلق الذمة المالية ويُصدر
     «إشعار براءة الذمة / تأكيد السداد النهائي» (`FIN-CLR-...`).
   - قفل صارم (`is_certificate_financially_cleared`): لا تُصدر شهادة الاعتماد الرسمية ولا تُنشر في السجل
     الوطني ورمز QR إلا بعد تأكيد براءة الذمة النهائية للدفعة الثالثة بالكامل!
"""
from datetime import timedelta
import hashlib
import uuid
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.utils import timezone
from django.db import transaction
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.core.exceptions import ValidationError

from apps.accounts.models import User, record_audit_log, send_notification
from apps.decisions.models import (
    CouncilMeeting,
    CouncilMeetingAttendance,
    CouncilAgendaItem,
    CouncilBallot,
    CouncilBallotVoterRecord,
    CouncilPublicVote,
    CouncilSecretVote,
    CouncilMeetingMinutes,
    CouncilEvaluationDossier,
    AccreditationDecision,
    AccreditationCertificate,
    AccreditationTier,
)
from apps.operations.models import Invoice
from apps.operations.fee_service import (
    issue_installment_invoice,
    confirm_invoice_payment,
    is_certificate_financially_cleared,
)
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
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
from .caqa_phase3_views import (
    _get_active_voting_board_members,
    _is_voting_board_member,
)


def _can_view_phase6(user, application):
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
        User.Roles.LEGAL_DIRECTOR,
        User.Roles.ADMIN,
    ]:
        return True
    return (
        is_authorized_quality_officer(user, application)
        or is_authorized_university_president(user, application)
    )


def _get_six_dossier_components(application):
    """يتحقق من جاهزية المكونات الرسمية السبع لملف الجامعة الجامع (مخرجات المراحل أ–ح)."""
    agreement = getattr(application, 'agreement', None)
    ssr = getattr(application, 'self_study_report', None)
    readiness = application.initial_readiness_checks.filter(is_draft=False).order_by('-checked_at').first()
    prelim_team = getattr(application, 'preliminary_desk_team', None)
    desk_report = getattr(application, 'reviewer_desk_report', None)
    site_visit = getattr(application, 'site_visit', None)
    ext_report = getattr(application, 'external_report', None)
    final_eval = getattr(application, 'final_evaluation_report', None)
    tech_committee = getattr(application, 'technical_report_review', None)
    evidences_count = application.evidences.count()

    prelim_detail = 'لم يصدر بعد'
    if desk_report:
        chair_tag = ' — مستلم ومعتمد من رئيس المجلس' if desk_report.chairman_reviewed_at else ''
        dt_tag = desk_report.submitted_at.strftime('%Y-%m-%d') if desk_report.submitted_at else ''
        prelim_detail = f"تقرير أولي (المرحلة ت) {dt_tag}{chair_tag}".strip()

    final_chapters_ok = bool(
        final_eval
        and final_eval.chapter_1_intro
        and final_eval.chapter_2_standards_compliance
        and final_eval.chapter_3_strengths_and_proposals
        and final_eval.chapter_4_accreditation_recommendations
    )
    final_detail = 'لم يصدر بعد'
    if final_eval:
        ch_tag = ' (الفصول الأربعة مكتملة)' if final_chapters_ok else ''
        visit_tag = f" | مدة الزيارة: {site_visit.planned_duration_days} أيام" if (site_visit and site_visit.planned_duration_days) else ''
        final_detail = f"{final_eval.get_final_recommendation_display()}{ch_tag}{visit_tag}"
    elif ext_report:
        final_detail = ext_report.get_final_recommendation_display()

    tech_ready = bool(
        tech_committee
        and tech_committee.status == TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
    )
    uni_rec_reply_tag = ' + رد الجامعة الرسمي على التوصيات' if (final_eval and final_eval.uni_recommendations_reply_at) else ''
    tech_detail = (
        f"{tech_committee.get_status_display()}{uni_rec_reply_tag}"
        if tech_committee else 'بانتظار تشكيل لجنة المراجعة الفنية الإلزامية والمحضر المشترك'
    )

    return [
        {
            'num': 1,
            'title': 'تقرير طلب الاعتماد الرسمي وتوقيعات الجامعة والأهلية (أ)',
            'ready': bool(application.application_number),
            'detail': f"{application.application_number} ({application.get_track_display()})",
            'url': f"/accreditation/{application.pk}/report/",
        },
        {
            'num': 2,
            'title': 'اتفاقية الدعم الفني والتأهل للاعتماد الموقّعة من الطرفين (أ)',
            'ready': bool(agreement),
            'detail': agreement.agreement_number if agreement else 'لم تُوثق بعد',
            'url': f"/accreditation/{application.pk}/phase1/",
        },
        {
            'num': 3,
            'title': 'تقرير التقييم الذاتي والشواهد المدمجة وخطاب صحة البيانات (ب)',
            'ready': bool(ssr),
            'detail': f"موجود ({evidences_count} شاهد مدمج)" if ssr else 'غير متوفر',
            'url': f"/accreditation/{application.pk}/phase2/",
        },
        {
            'num': 4,
            'title': 'تقرير لجنة التحقق من الجاهزية وقرار رئيس المجلس (ب)',
            'ready': bool(readiness),
            'detail': readiness.get_result_display() if readiness else 'لم يصدر بعد',
            'url': f"/accreditation/{application.pk}/phase3/",
        },
        {
            'num': 5,
            'title': 'التقرير الأولي للمراجعة المكتبية — فريق رئيس المجلس (ت)',
            'ready': bool(desk_report),
            'detail': prelim_detail,
            'url': f"/accreditation/{application.pk}/phase4-5/",
        },
        {
            'num': 6,
            'title': 'التقرير النهائي ذو الفصول الأربعة للزيارة الميدانية والمصادر التعليمية (ج–ح)',
            'ready': bool(final_eval or (ext_report and ext_report.final_report_text)),
            'detail': final_detail,
            'url': f"/accreditation/{application.pk}/phase4-5/",
        },
        {
            'num': 7,
            'title': 'تقرير لجنة المراجعة الفنية والمحضر المشترك ورد الجامعة على التوصيات (ح)',
            'ready': tech_ready,
            'detail': tech_detail,
            'url': f"/accreditation/{application.pk}/phase4-5/",
        },
    ]


@login_required
def caqa_phase6_console(request, pk):
    """
    الواجهة الموحدة للمرحلة السادسة:
    1. الملف الجامع (6 مكونات) -> مدير عام الاعتماد يرسله لرئيس المجلس
    2. جلسة القرار النهائي والتصويت الخماسي المتدرج (ذهبي / فضي مشروط / برونزي / جيد / لا يوافق)
    3. الدفعة الثالثة الآلية (30%) + إشعار براءة الذمة النهائية من الشؤون المالية (قفل صارم قبل الشهادة)
    4. إصدار شهادة الاعتماد الرسمية المتدرجة والنشر التلقائي في السجل الوطني ورمز QR.
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=pk,
    )
    if not _can_view_phase6(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على مسار المرحلة السادسة لهذا الطلب.")

    components = _get_six_dossier_components(application)
    from apps.standards.scoring_engine import compute_application_weighted_scores
    from .models import StandardCategoryEvaluationSummary
    ssr_obj = getattr(application, 'self_study_report', None)
    weighted_results = compute_application_weighted_scores(
        application,
        has_labs=ssr_obj.has_program_labs if ssr_obj else True,
    )
    category_summaries = list(
        StandardCategoryEvaluationSummary.objects.filter(application=application).select_related('category')
    )
    tech_review_committee = getattr(application, 'technical_report_review', None)
    dossier = getattr(application, 'council_dossier', None)
    decision = getattr(application, 'council_decision', None)
    certificate = getattr(decision, 'certificate', None) if decision else None
    inst3_invoice = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
    ).order_by('-issued_at').first()
    cert_financially_cleared = is_certificate_financially_cleared(application)

    ballot = (
        CouncilBallot.objects.filter(application=application, ballot_scheme=CouncilBallot.BallotScheme.TIERED_ACCREDITATION)
        .select_related('meeting', 'agenda_item')
        .order_by('-id')
        .first()
    )
    meeting = ballot.meeting if ballot else None
    meeting_quorum_required = meeting.effective_quorum_required() if meeting else 0
    meeting_confirmed_count = meeting.confirmed_attendance_count() if meeting else 0
    meeting_quorum_met = meeting.is_quorum_met() if meeting else False
    ballot_breakdown = ballot.get_tier_analytics() if ballot else None

    user = request.user
    is_dg_acc = is_authorized_dg_accreditation(user)
    is_chair = is_authorized_chairman(user)
    is_dg_fin = is_authorized_dg_finance(user)
    is_board_voter = _is_voting_board_member(user)
    is_uni = is_authorized_quality_officer(user, application) or is_authorized_university_president(user, application) or user.is_superuser

    my_attendance = (
        CouncilMeetingAttendance.objects.filter(meeting=meeting, member=user).first()
        if (meeting and is_board_voter) else None
    )
    already_voted = (
        CouncilBallotVoterRecord.objects.filter(ballot=ballot, voter=user).exists()
        if (ballot and is_board_voter) else False
    )
    is_conflicted = (
        ballot.is_member_conflicted(user)
        if (ballot and is_board_voter) else False
    )

    can_dg_compile_dossier = is_dg_acc and application.status == ApplicationStatus.FINAL_REPORT_READY
    can_chairman_open_final_session = is_chair and application.status == ApplicationStatus.COMPREHENSIVE_DOSSIER_READY
    can_confirm_attendance = (
        bool(meeting)
        and is_board_voter
        and application.status == ApplicationStatus.IN_COUNCIL_REVIEW
        and meeting.status in [CouncilMeeting.MeetingStatus.INVITATIONS_SENT, CouncilMeeting.MeetingStatus.IN_SESSION]
    )
    can_start_final_session = (
        is_chair
        and bool(meeting)
        and application.status == ApplicationStatus.IN_COUNCIL_REVIEW
        and meeting.status == CouncilMeeting.MeetingStatus.INVITATIONS_SENT
    )
    can_cast_tier_vote = (
        bool(ballot)
        and ballot.status == CouncilBallot.BallotStatus.OPEN
        and bool(meeting)
        and meeting.status == CouncilMeeting.MeetingStatus.IN_SESSION
        and meeting_quorum_met
        and is_board_voter
        and bool(my_attendance)
        and my_attendance.is_eligible_voter()
        and not already_voted
        and not is_conflicted
    )
    can_chairman_finalize_decision = (
        is_chair
        and bool(ballot)
        and ballot.status == CouncilBallot.BallotStatus.OPEN
        and bool(meeting)
        and meeting.status == CouncilMeeting.MeetingStatus.IN_SESSION
    )
    can_uni_upload_inst3 = (
        is_uni
        and application.status == ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
        and bool(inst3_invoice)
        and not cert_financially_cleared
    )
    can_finance_verify_inst3 = (
        is_dg_fin
        and application.status == ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
        and bool(inst3_invoice)
        and not cert_financially_cleared
    )
    can_chairman_issue_certificate = (
        is_chair
        and bool(decision)
        and decision.decision_type in [
            AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
        ]
        and certificate is None
        and cert_financially_cleared
    )

    from .internal_qa_bridge import build_internal_qa_snapshot
    internal_qa_snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )

    context = {
        'app': application,
        'internal_qa_snapshot': internal_qa_snapshot,
        'components': components,
        'weighted_results': weighted_results,
        'category_summaries': category_summaries,
        'tech_review_committee': tech_review_committee,
        'dossier': dossier,
        'meeting': meeting,
        'ballot': ballot,
        'ballot_breakdown': ballot_breakdown,
        'meeting_quorum_required': meeting_quorum_required,
        'meeting_confirmed_count': meeting_confirmed_count,
        'meeting_quorum_met': meeting_quorum_met,
        'decision': decision,
        'certificate': certificate,
        'inst3_invoice': inst3_invoice,
        'cert_financially_cleared': cert_financially_cleared,
        'already_voted': already_voted,
        'is_conflicted': is_conflicted,
        'can_dg_compile_dossier': can_dg_compile_dossier,
        'can_chairman_open_final_session': can_chairman_open_final_session,
        'can_confirm_attendance': can_confirm_attendance,
        'can_start_final_session': can_start_final_session,
        'can_cast_tier_vote': can_cast_tier_vote,
        'can_chairman_finalize_decision': can_chairman_finalize_decision,
        'can_uni_upload_inst3': can_uni_upload_inst3,
        'can_finance_verify_inst3': can_finance_verify_inst3,
        'can_chairman_issue_certificate': can_chairman_issue_certificate,
        'seven_letter_stepper': WorkflowEngine.get_seven_letter_stepper(application),
    }
    return render(request, 'accreditation/caqa_phase6_console.html', context)


@login_required
def phase6_dg_compile_comprehensive_dossier(request, pk):
    """
    الخطوة 1 من المرحلة السادسة:
    مدير عام الاعتماد والترخيص ينشئ «ملف الجامعة الجامع» (6 مكونات) ويرسله إلى رئيس المجلس.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: إعداد وإرسال الملف الجامع مخصص لمدير عام الاعتماد والترخيص.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.FINAL_REPORT_READY:
        messages.warning(request, "يجب استكمال التقرير النهائي ولجنة المراجعة الفنية (المرحلة ح) أولاً قبل إعداد الملف الجامع.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    tech_comm = getattr(application, 'technical_report_review', None)
    final_eval = getattr(application, 'final_evaluation_report', None)
    requires_tech_minutes = bool(
        tech_comm is not None
        or (final_eval and bool(final_eval.chapter_1_intro))
    )
    if requires_tech_minutes and (
        not tech_comm
        or tech_comm.status != TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
    ):
        messages.error(
            request,
            "لا يمكن تجميع وإرسال الملف الجامع قبل اعتماد المحضر المشترك للجنة المراجعة الفنية (المرحلة ح — دليل 2022م ص61–62)."
        )
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    notes = request.POST.get('comprehensive_dossier_notes', '').strip() or 'تم استكمال وتجميع الملف الجامع ذي المكونات السبعة (مخرجات المراحل أ–ح) ورفعه لرئيس المجلس للعرض على جلسة القرار النهائي.'

    try:
        with transaction.atomic():
            now = timezone.now()
            application.comprehensive_dossier_ready_at = now
            application.comprehensive_dossier_notes = notes
            application.save(update_fields=['comprehensive_dossier_ready_at', 'comprehensive_dossier_notes', 'updated_at'])

            cnt = CouncilEvaluationDossier.objects.count() + 1
            d_num = f"DOSS-{now.year}-{cnt:04d}"
            while CouncilEvaluationDossier.objects.filter(dossier_number=d_num).exists():
                cnt += 1
                d_num = f"DOSS-{now.year}-{cnt:04d}"

            dossier, created = CouncilEvaluationDossier.objects.get_or_create(
                application=application,
                defaults={
                    'dossier_number': d_num,
                    'title': f"الملف الجامع (7 مكونات رسمية أ–ح) — {application.institution.name} ({application.application_number})",
                    'status': CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
                    'dg_acc_sent': True,
                    'dg_acc_sent_by': request.user,
                    'dg_acc_sent_at': now,
                    'dg_acc_notes': notes,
                    'dg_eval_sent': True,
                    'dg_eval_sent_by': request.user,
                    'dg_eval_sent_at': now,
                    'compiled_by': request.user,
                    'compiled_at': now,
                    'sent_to_chairman_at': now,
                },
            )
            if not created:
                dossier.status = CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
                dossier.dg_acc_sent = True
                dossier.dg_acc_sent_by = request.user
                dossier.dg_acc_sent_at = now
                dossier.dg_acc_notes = notes
                dossier.dg_eval_sent = True
                dossier.compiled_by = request.user
                dossier.compiled_at = now
                dossier.sent_to_chairman_at = now
                dossier.save()

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
                user=request.user,
                reason=f"إعداد وإرسال الملف الجامع ذي المكونات السبعة ({dossier.dossier_number}) إلى رئيس المجلس",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"وصول الملف الجامع ({dossier.dossier_number}) — جاهز لجلسة القرار النهائي",
                    message=(
                        f"أعدّ مدير عام الاعتماد والترخيص الملف الجامع (7 مكونات رسمية أ–ح) لجامعة ({application.institution.name}) "
                        f"للطلب ({application.application_number}) وأرسله إليكم لإدراجه في جلسة القرار النهائي."
                    ),
                    url="/decisions/chairman-hub/?section=1",
                )
            for sg in get_secretary_general_users():
                send_notification(
                    user=sg,
                    title=f"إحاطة تنفيذية: رفع الملف الجامع ({dossier.dossier_number}) لرئيس المجلس",
                    message=f"تم رفع الملف الجامع للطلب ({application.application_number}) لجدول أعمال جلسة المجلس القادمة.",
                    url=f"/accreditation/{application.pk}/phase6/",
                )

            record_audit_log(
                user=request.user,
                action='COMPREHENSIVE_DOSSIER_COMPILED_AND_SENT',
                target_model='CouncilEvaluationDossier',
                target_id=dossier.pk,
                details=f"تجميع وإرسال الملف الجامع ({dossier.dossier_number}) للطلب ({application.application_number}) إلى رئيس المجلس.",
                request=request,
            )
        messages.success(request, f"تم إعداد وإرسال الملف الجامع ({dossier.dossier_number}) بنجاح إلى رئيس المجلس.")
    except ValidationError as e:
        messages.error(request, f"تعذر إرسال الملف الجامع: {e.message}")

    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_chairman_open_final_session(request, pk):
    """الخطوة 2أ: رئيس المجلس ينشئ جلسة القرار النهائي ويدرج الملف الجامع ويدعو أعضاء المجلس للتصويت المتدرج."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إنشاء جلسة القرار النهائي مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.COMPREHENSIVE_DOSSIER_READY:
        messages.warning(request, "الملف الجامع ليس جاهزاً للإدراج في جلسة القرار النهائي حالياً.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    board_members = _get_active_voting_board_members()
    dossier = getattr(application, 'council_dossier', None)

    try:
        with transaction.atomic():
            now = timezone.now()
            m_cnt = CouncilMeeting.objects.count() + 1
            m_num = f"CM-DEC-{now.year}-{m_cnt:04d}"
            while CouncilMeeting.objects.filter(meeting_number=m_num).exists():
                m_cnt += 1
                m_num = f"CM-DEC-{now.year}-{m_cnt:04d}"

            meeting = CouncilMeeting.objects.create(
                meeting_number=m_num,
                meeting_type=CouncilMeeting.MeetingType.ORDINARY,
                meeting_date=timezone.localdate(),
                status=CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
                chairperson_name=request.user.get_full_name() or request.user.username,
                chairperson_user=request.user,
                use_dynamic_quorum=True,
                meeting_agenda=f"جلسة القرار النهائي للاعتماد الأكاديمي — {application.institution.name} ({application.application_number})",
            )
            for bm in board_members:
                is_me = (bm.id == request.user.id)
                CouncilMeetingAttendance.objects.create(
                    meeting=meeting,
                    member=bm,
                    attendee_category=CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                    status=CouncilMeetingAttendance.RSVPStatus.CONFIRMED if is_me else CouncilMeetingAttendance.RSVPStatus.INVITED,
                    created_by=request.user,
                    sent_by=request.user,
                    invitation_sent_at=now,
                    confirmed_at=now if is_me else None,
                )

            item_cat = (
                CouncilAgendaItem.ItemCategory.INSTITUTIONAL_ACCREDITATION
                if application.is_institutional
                else CouncilAgendaItem.ItemCategory.PROGRAM_ACCREDITATION
            )
            agenda_item = CouncilAgendaItem.objects.create(
                meeting=meeting,
                item_number='1',
                position=1,
                title=f"القرار النهائي للاعتماد الأكاديمي — {application.institution.name} ({application.application_number})",
                item_category=item_cat,
                referring_entity='الإدارة العامة للاعتماد والترخيص',
                description='مناقشة الملف الجامع ذي المكونات الستة والتصويت المتدرج على درجة الاعتماد.',
                required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                application=application,
                evaluation_dossier=dossier,
            )

            CouncilBallot.objects.create(
                meeting=meeting,
                agenda_item=agenda_item,
                application=application,
                title=f"التصويت السري المتدرج للقرار النهائي — {application.institution.name} ({application.application_number})",
                proposed_decision_text='التصويت السري المشفّر على درجة الاعتماد (ماسي ≥85% / ذهبي 70–84% / فضي مشروط 55–69% / برونزي مشروط 40–54% / لا يوافق <40%).',
                voting_mode=CouncilBallot.VotingMode.SECRET,
                ballot_scheme=CouncilBallot.BallotScheme.TIERED_ACCREDITATION,
                status=CouncilBallot.BallotStatus.OPEN,
                opened_by=request.user,
            )

            if dossier:
                dossier.status = CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING
                dossier.docketed_meeting = meeting
                dossier.save(update_fields=['status', 'docketed_meeting', 'updated_at'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.IN_COUNCIL_REVIEW,
                user=request.user,
                reason=f"إدراج الملف الجامع في جلسة القرار النهائي ({meeting.meeting_number}) ودعوة أعضاء المجلس",
                request=request,
            )

            for bm in board_members:
                send_notification(
                    user=bm,
                    title=f"دعوة لجلسة القرار النهائي للاعتماد ({meeting.meeting_number}) — {application.institution.name}",
                    message=f"دعاكم رئيس المجلس لجلسة البت والتصويت المتدرج على الملف الجامع لجامعة ({application.institution.name}).",
                    url=f"/accreditation/{application.pk}/phase6/",
                )
        messages.success(request, f"تم إنشاء جلسة القرار النهائي ({meeting.meeting_number}) ودعوة أعضاء المجلس بنجاح.")
    except ValidationError as e:
        messages.error(request, f"تعذر إنشاء الجلسة: {e.message}")

    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_final_session_action(request, pk):
    """تأكيد حضور عضو المجلس أو بدء الجلسة من رئيس المجلس بعد اكتمال النصاب القانوني."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    action = request.POST.get('session_action', '').strip().upper()
    if action == 'CONFIRM_ATTENDANCE':
        if not _is_voting_board_member(request.user):
            return HttpResponseForbidden("تأكيد الحضور مخصص لأعضاء المجلس المصوّتين.")
    elif action == 'START_SESSION':
        if not is_authorized_chairman(request.user):
            return HttpResponseForbidden("بدء الجلسة مخصص حصراً لرئيس المجلس.")
    else:
        return HttpResponseForbidden("إجراء جلسة غير مصرح به أو غير معروف.")

    ballot = CouncilBallot.objects.filter(
        application=application,
        ballot_scheme=CouncilBallot.BallotScheme.TIERED_ACCREDITATION,
    ).select_related('meeting').order_by('-id').first()
    if not ballot or not ballot.meeting:
        messages.error(request, "لا توجد جلسة قرار نهائي مفتوحة لهذا الطلب.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    meeting = ballot.meeting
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
        messages.success(request, "تم تسجيل حضوركم في جلسة القرار النهائي بنجاح.")
    elif action == 'START_SESSION':
        if not meeting.is_quorum_met():
            messages.error(
                request,
                f"لم يكتمل النصاب القانوني بعد ({meeting.confirmed_attendance_count()} من أصل {meeting.effective_quorum_required()} مطلوبين)."
            )
            return redirect('accreditation:caqa_phase6_console', pk=pk)
        meeting.status = CouncilMeeting.MeetingStatus.IN_SESSION
        meeting.save(update_fields=['status'])
        messages.success(request, f"اكتمل النصاب القانوني وبدأت جلسة القرار النهائي ({meeting.meeting_number}).")
    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_board_cast_tier_vote(request, pk):
    """إدلاء عضو المجلس بصوته في التصويت الخماسي المتدرج (ذهبي / فضي / برونزي / جيد / لا يوافق)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _is_voting_board_member(request.user):
        return HttpResponseForbidden("غير مصرح لك: التصويت مخصص لأعضاء مجلس الإدارة المصوّتين فقط.")

    application = get_object_or_404(AccreditationApplication, pk=pk)
    ballot = CouncilBallot.objects.filter(
        application=application,
        ballot_scheme=CouncilBallot.BallotScheme.TIERED_ACCREDITATION,
        status=CouncilBallot.BallotStatus.OPEN,
    ).select_related('meeting').order_by('-id').first()
    if not ballot or not ballot.meeting:
        messages.error(request, "لا يوجد اقتراع مفتوح حالياً.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    meeting = ballot.meeting
    if meeting.status != CouncilMeeting.MeetingStatus.IN_SESSION or not meeting.is_quorum_met():
        messages.error(request, "لا يمكن التصويت قبل اكتمال النصاب وبدء الجلسة رسمياً.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    att = CouncilMeetingAttendance.objects.filter(meeting=meeting, member=request.user).first()
    if not att or not att.is_eligible_voter():
        return HttpResponseForbidden("يجب تأكيد حضوركم بالجلسة لتفعيل حق التصويت.")

    if ballot.is_member_conflicted(request.user):
        return HttpResponseForbidden("حظر تضارب المصالح (COI): يُحظر تصويتك على هذا البند لوجود تعارض مصالح أو انتماء مؤسسي مرتبط.")

    if CouncilBallotVoterRecord.objects.filter(ballot=ballot, voter=request.user).exists():
        messages.warning(request, "لقد سبق لك الإدلاء بصوتك في هذه الجلسة.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    choice = request.POST.get('vote_choice', '').strip().upper()
    if choice == 'REJECT':
        choice = 'DENIED'
    if choice not in ('DIAMOND', 'GOLD', 'SILVER', 'BRONZE', 'GOOD', 'DENIED'):
        messages.error(request, "يرجى اختيار درجة تصويت صحيحة (ماسي / ذهبي / فضي مشروط / برونزي مشروط / لا يوافق).")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    notes = request.POST.get('voter_notes', '').strip()
    recs = request.POST.get('voter_recommendations', '').strip()

    with transaction.atomic():
        CouncilBallotVoterRecord.objects.create(ballot=ballot, voter=request.user)
        if ballot.voting_mode == CouncilBallot.VotingMode.SECRET:
            cast_hash = hashlib.sha256(f"{ballot.pk}:{choice}:{uuid.uuid4()}".encode()).hexdigest()
            CouncilSecretVote.objects.create(
                ballot=ballot,
                vote_choice=choice,
                abstain_justification=notes,
                voter_recommendations=recs,
                cast_hash=cast_hash,
            )
        else:
            CouncilPublicVote.objects.create(
                ballot=ballot,
                voter=request.user,
                vote_choice=choice,
                justification=notes,
                recommendations=recs,
            )

    messages.success(request, "تم تسجيل صوتكم السري المشفّر بنجاح في جلسة القرار النهائي.")
    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_chairman_finalize_decision(request, pk):
    """
    الخطوة 2ب: رئيس المجلس ينهي الجلسة ويفرز نتائج التصويت المتدرج ويصدر قرار المجلس النهائي:
    - عند المنح (ذهبي / فضي مشروط / برونزي / جيد): يصدر النظام آلياً مطالبة الدفعة الثالثة (30%)
      ويبقى إصدار الشهادة مقفلاً مالياً حتى تأكيد براءة الذمة النهائية من مدير عام الشؤون المالية!
    - عند الرفض (لا يوافق): يصدر قرار DENIED (دون مطالبة بالدفعة الثالثة) ويفتح حق التظلم (30 يوماً).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إنهاء الجلسة وإصدار القرار النهائي مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    ballot = CouncilBallot.objects.filter(
        application=application,
        ballot_scheme=CouncilBallot.BallotScheme.TIERED_ACCREDITATION,
        status=CouncilBallot.BallotStatus.OPEN,
    ).select_related('meeting').order_by('-id').first()
    if not ballot or not ballot.meeting:
        messages.error(request, "لا يوجد اقتراع مفتوح لإنهائه.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    meeting = ballot.meeting
    if meeting.status != CouncilMeeting.MeetingStatus.IN_SESSION or not meeting.is_quorum_met():
        messages.error(
            request,
            "لا يمكن إنهاء الجلسة وإصدار القرار النهائي قبل اكتمال النصاب القانوني وبدء جلسة المجلس رسمياً.",
        )
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    if not CouncilBallotVoterRecord.objects.filter(ballot=ballot).exists():
        messages.error(
            request,
            "لا يمكن إنهاء الاقتراع وإصدار القرار النهائي قبل تسجيل صوت واحد على الأقل من أعضاء المجلس الحاضرين.",
        )
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    justifications = request.POST.get('legal_justifications', '').strip()
    corrective_reqs = request.POST.get('corrective_requirements', '').strip()
    deficit_severity = request.POST.get('deficit_severity', '').strip().upper()
    if deficit_severity not in ('SEVERE', 'MODERATE'):
        deficit_severity = ''
    unmet_standards = request.POST.get('unmet_standards_summary', '').strip()
    required_actions = request.POST.get('required_actions_for_accreditation', '').strip()

    try:
        from apps.decisions.tier_utils import get_official_validity_and_decision
        with transaction.atomic():
            ballot.tally_results()
            ballot.status = CouncilBallot.BallotStatus.CLOSED
            ballot.save()

            meeting = ballot.meeting
            meeting.status = CouncilMeeting.MeetingStatus.COMPLETED
            meeting.end_time = timezone.now().time()
            meeting.save(update_fields=['status', 'end_time'])

            CouncilMeetingMinutes.objects.update_or_create(
                meeting=meeting,
                defaults={
                    'minutes_number': f"MIN-{meeting.meeting_date.year}-{meeting.pk:04d}",
                    'opening_statement': (
                        f"افتُتحت جلسة القرار النهائي رقم ({meeting.meeting_number}) برئاسة "
                        f"{meeting.chairperson_name} بتاريخ {meeting.meeting_date} بعد اكتمال النصاب القانوني "
                        f"({meeting.confirmed_attendance_count()}/{meeting.effective_quorum_required()})."
                    ),
                    'discussions_record': meeting.meeting_agenda,
                    'decisions_record': f"فرز الاقتراع السري المتدرج للبند ({ballot.title}): النتيجة المعتمدة ({ballot.get_final_result_display_ar()}).",
                    'closing_statement': f"اختُتمت الجلسة رسمياً الساعة {meeting.end_time.strftime('%H:%M')} وصدر القرار النهائي للمجلس.",
                    'prepared_by': request.user,
                },
            )

            today = timezone.localdate()
            winning_tier = ballot.winning_tier or ''
            if ballot.majority_achieved and winning_tier in ('DIAMOND', 'GOLD', 'SILVER', 'BRONZE', 'GOOD'):
                dec_type_code, validity = get_official_validity_and_decision(winning_tier)
                dec_type = (
                    AccreditationDecision.DecisionType.FULL_ACCREDITATION
                    if dec_type_code == 'FULL_ACCREDITATION'
                    else AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION
                )
            else:
                dec_type = AccreditationDecision.DecisionType.DENIED
                winning_tier = ''
                validity = 0

            dec_cnt = AccreditationDecision.objects.count() + 1
            dec_num = f"CAQA-DEC-{today.year}-{dec_cnt:04d}"
            while AccreditationDecision.objects.filter(decree_number=dec_num).exists():
                dec_cnt += 1
                dec_num = f"CAQA-DEC-{today.year}-{dec_cnt:04d}"

            is_denied = (dec_type == AccreditationDecision.DecisionType.DENIED)
            blocked_until = (today + timedelta(days=365)) if is_denied else None
            referred_at = timezone.now() if is_denied else None
            eff_deficit = (deficit_severity or AccreditationDecision.DeficitSeverity.MODERATE) if is_denied else ''

            decision, _ = AccreditationDecision.objects.update_or_create(
                application=application,
                defaults={
                    'meeting': meeting,
                    'decision_type': dec_type,
                    'accreditation_tier': winning_tier,
                    'decree_number': dec_num,
                    'decision_date': today,
                    'validity_years': validity,
                    'start_date': today if validity else None,
                    'expiry_date': (today + timedelta(days=365 * validity)) if validity else None,
                    'legal_justifications': justifications or f"صدر بناءً على مداولات وتصويت جلسة المجلس ({meeting.meeting_number}).",
                    'corrective_requirements': corrective_reqs,
                    'deficit_severity': eff_deficit,
                    'unmet_standards_summary': unmet_standards if is_denied else '',
                    'required_actions_for_accreditation': required_actions if is_denied else '',
                    'referred_to_minister_at': referred_at,
                    'reapplication_blocked_until': blocked_until,
                    'votes_in_favor': ballot.votes_approve_count,
                    'votes_against': ballot.votes_reject_count,
                },
            )

            dossier = getattr(application, 'council_dossier', None)
            if dossier:
                dossier.status = CouncilEvaluationDossier.DossierStatus.DECIDED
                dossier.save(update_fields=['status'])

            if dec_type in (
                AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
            ):
                # الإصدار الآلي للدفعة الثالثة والأخيرة (30%) — لا تُصدر الشهادة قبل براءة الذمة النهائية!
                inv3 = issue_installment_invoice(application, Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT,
                    user=request.user,
                    reason=(
                        f"صدور قرار المجلس ({decision.decree_number} — {decision.get_decision_type_display()}) "
                        f"وإصدار مطالبة الدفعة الثالثة (30%) آلياً ({inv3.invoice_number}) قبل إصدار الشهادة"
                    ),
                    request=request,
                )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"قرار منح الاعتماد ({decision.decree_number}) — بانتظار سداد الدفعة الثالثة (30%) لإصدار الشهادة",
                        message=(
                            f"أصدر مجلس الإدارة قراراً برقم ({decision.decree_number}) بمنح ({decision.get_decision_type_display()}). "
                            f"أصدر النظام آلياً مطالبة الدفعة الثالثة والأخيرة (30%) بمبلغ ({inv3.total_amount:,.0f} ر.ي)؛ "
                            f"ولا تُصدر الشهادة الرسمية إلا بعد سدادها وصدور براءة الذمة النهائية من الشؤون المالية."
                        ),
                        url=f"/accreditation/{application.pk}/phase6/",
                    )
                for fin in get_dg_finance_users():
                    send_notification(
                        user=fin,
                        title=f"مطالبة الدفعة الثالثة والأخيرة (30%) قبل إصدار الشهادة — {inv3.invoice_number}",
                        message=f"صدر قرار منح الاعتماد لجامعة ({application.institution.name}) وأُصدرت الدفعة الثالثة (30%) بمبلغ ({inv3.total_amount:,.0f} ر.ي).",
                        url=f"/accreditation/{application.pk}/phase6/",
                    )
                messages.success(
                    request,
                    f"صدر قرار المجلس ({decision.decree_number}) وأُصدرت الدفعة الثالثة (30%) آلياً. "
                    f"إصدار الشهادة مقفل حتى تأكيد براءة الذمة المالية النهائية."
                )
            else:
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.DENIED,
                    user=request.user,
                    reason=f"صدور قرار المجلس ({decision.decree_number}) برفض/تأجيل الاعتماد",
                    request=request,
                )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"قرار مجلس الإدارة رقم ({decision.decree_number}) — رفض الاعتماد وإحالة الأمر للوزير",
                        message=(
                            f"صدر قرار مجلس الإدارة رقم ({decision.decree_number}) برفض منح الاعتماد لطلبكم ({application.application_number}). "
                            f"أُحيل الأمر لمعالي وزير التعليم العالي (درجة العجز: {decision.get_deficit_severity_display()}). "
                            f"يحق للجامعة التظلم خلال 30 يوماً، ولا يجوز إعادة التقدم بطلب اعتماد جديد إلا بعد مرور عام كامل (حتى {decision.reapplication_blocked_until})."
                        ),
                        url=f"/accreditation/{application.pk}/phase6/",
                    )
                for minister in User.objects.filter(role=User.Roles.MINISTER, is_active=True):
                    send_notification(
                        user=minister,
                        title=f"إحالة رسمية بقرار رفض الاعتماد ({decision.decree_number}) — {application.institution.name}",
                        message=(
                            f"أحال مجلس الاعتماد الأكاديمي قرار رفض الاعتماد رقم ({decision.decree_number}) لـ ({application.institution.name}) "
                            f"وفق دليل 2022 ص63 — درجة العجز: {decision.get_deficit_severity_display()}. "
                            f"المعايير غير المطبقة: {decision.unmet_standards_summary or 'انظر التقرير المرفق'}."
                        ),
                        url=f"/accreditation/{application.pk}/phase6/",
                    )
                messages.warning(
                    request,
                    f"تم إنهاء الجلسة وإصدار قرار الرفض ({decision.decree_number}) وإحالته لمعالي الوزير وتفعيل حظر إعادة التقدم لمدة عام كامل (حتى {decision.reapplication_blocked_until})."
                )

            record_audit_log(
                user=request.user,
                action='COUNCIL_FINAL_DECISION_ISSUED',
                target_model='AccreditationDecision',
                target_id=decision.pk,
                details=f"قرار المجلس ({decision.decree_number}) للطلب ({application.application_number}): {dec_type} / {winning_tier}",
                request=request,
            )
    except ValidationError as e:
        messages.error(request, f"تعذر إصدار القرار النهائي: {e.message}")

    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_upload_installment_3_receipt(request, pk):
    """الجامعة ترفع إشعار سداد الدفعة الثالثة والأخيرة (30%) -> يُحال لمدير عام الشؤون المالية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك برفع سند سداد الدفعة الثالثة.")

    if application.status != ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT:
        messages.warning(request, "الطلب ليس في مرحلة سداد الدفعة الثالثة حالياً.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    payment_ref = request.POST.get('payment_reference', '').strip()
    proof_file = request.FILES.get('proof_of_payment')
    if not payment_ref:
        messages.error(request, "يرجى إدخال رقم وتاريخ إشعار التوريد البنكي للدفعة الثالثة (30%).")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    inv3 = issue_installment_invoice(application, Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
    inv3.payment_reference = payment_ref
    if proof_file:
        inv3.proof_of_payment = proof_file
    inv3.save(update_fields=['payment_reference', 'proof_of_payment'])

    for fin in get_dg_finance_users():
        send_notification(
            user=fin,
            title=f"إشعار سداد الدفعة الثالثة والأخيرة (30%) — {application.application_number}",
            message=(
                f"رفعت جامعة ({application.institution.name}) سند سداد الدفعة الثالثة والأخيرة (30%) برقم ({payment_ref}). "
                f"يرجى المطابقة وإغلاق الذمة المالية وإصدار إشعار براءة الذمة النهائية للسماح بإصدار الشهادة."
            ),
            url=f"/accreditation/{application.pk}/phase6/",
        )

    messages.success(request, "تم رفع إشعار سداد الدفعة الثالثة (30%) وإحالته لمدير عام الشؤون المالية لإصدار براءة الذمة النهائية.")
    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_finance_verify_installment_3_clearance(request, pk):
    """
    الخطوة 3ب من المرحلة السادسة:
    مدير عام الشؤون المالية يتحقق من سداد الدفعة الثالثة والأخيرة (30%)، يغلق الذمة المالية للجامعة،
    ويُصدر «إشعار براءة الذمة / تأكيد السداد النهائي» (`FIN-CLR-...`) لفتح قفل إصدار الشهادة الرسمية.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_dg_finance(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار إشعار براءة الذمة النهائية مخصص حصراً لمدير عام الشؤون المالية.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار التحقق من الدفعة الثالثة.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    inv3 = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
    ).order_by('-issued_at').first()
    if not inv3 or not inv3.payment_reference:
        messages.error(request, "لم ترفع الجامعة رقم إشعار التوريد البنكي للدفعة الثالثة بعد.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    notes = request.POST.get('finance_notes', '').strip()
    with transaction.atomic():
        confirm_invoice_payment(
            inv3,
            request.user,
            notes=notes or 'تمت المطابقة النهائية وإغلاق الذمة المالية للجامعة وإصدار إشعار براءة الذمة النهائية.',
        )
        inv3.refresh_from_db()

        for chair in get_council_chairman_users():
            send_notification(
                user=chair,
                title=f"صدور براءة الذمة النهائية ({inv3.financial_clearance_number}) — جاهز لإصدار الشهادة",
                message=(
                    f"أكد مدير عام الشؤون المالية سداد الدفعة الثالثة (30%) بالكامل لجامعة ({application.institution.name}) "
                    f"وأصدر إشعار براءة الذمة النهائية ({inv3.financial_clearance_number}). يمكنكم الآن إصدار وتوقيع شهادة الاعتماد الرسمية."
                ),
                url=f"/accreditation/{application.pk}/phase6/",
            )
        for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
            send_notification(
                user=rec,
                title=f"إغلاق الذمة المالية وإصدار براءة الذمة ({inv3.financial_clearance_number})",
                message="تم تأكيد سداد الدفعة الثالثة والأخيرة (30%) وإغلاق ذمتكم المالية، وجارٍ إصدار وتوقيع الشهادة الرسمية ونشرها بالسجل الوطني.",
                url=f"/accreditation/{application.pk}/phase6/",
            )

        record_audit_log(
            user=request.user,
            action='INSTALLMENT_3_FINAL_FINANCIAL_CLEARANCE_ISSUED',
            target_model='Invoice',
            target_id=inv3.pk,
            details=(
                f"إصدار إشعار براءة الذمة النهائية ({inv3.financial_clearance_number}) وسند ({inv3.receipt_voucher_number}) "
                f"للطلب ({application.application_number}) — فتح قفل إصدار الشهادة."
            ),
            request=request,
        )

    messages.success(
        request,
        f"تم تأكيد السداد النهائي وإصدار إشعار براءة الذمة ({inv3.financial_clearance_number}) وفتح قفل إصدار الشهادة."
    )
    return redirect('accreditation:caqa_phase6_console', pk=pk)


@login_required
def phase6_issue_official_certificate(request, pk):
    """
    الخطوة 3ج (قفل مالي صارم):
    إصدار وتوقيع شهادة الاعتماد الرسمية والنشر التلقائي في السجل الوطني ورمز QR
    بعد التحقق الصارم من براءة الذمة النهائية للدفعة الثالثة (30%).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: توقيع وإصدار شهادة الاعتماد الرسمية مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    decision = getattr(application, 'council_decision', None)
    if not decision or decision.decision_type not in (
        AccreditationDecision.DecisionType.FULL_ACCREDITATION,
        AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
    ):
        messages.error(request, "لا يوجد قرار منح اعتماد نافذ لهذا الطلب.")
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    # القفل المالي الصارم (Hard Financial Gate)
    if not is_certificate_financially_cleared(application):
        messages.error(
            request,
            "حظر مالي صارم: لا يجوز إصدار شهادة الاعتماد الرسمية قبل سداد الدفعة الثالثة والأخيرة (30%) "
            "وصدور إشعار براءة الذمة النهائية من مدير عام الشؤون المالية!"
        )
        return redirect('accreditation:caqa_phase6_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            today = timezone.localdate()
            cert_cnt = AccreditationCertificate.objects.count() + 1
            reg_code = f"CAQA-YE-{today.year}-{cert_cnt:05d}"
            while AccreditationCertificate.objects.filter(national_registry_code=reg_code).exists():
                cert_cnt += 1
                reg_code = f"CAQA-YE-{today.year}-{cert_cnt:05d}"

            cert, created = AccreditationCertificate.objects.get_or_create(
                decision=decision,
                defaults={
                    'national_registry_code': reg_code,
                    'issue_date': today,
                    'status': AccreditationCertificate.CertificateStatus.ACTIVE,
                    'chairman_signed_by': request.user,
                    'chairman_signed_at': now,
                    'is_published_in_registry': True,
                    'published_in_registry_at': now,
                    'published_in_registry_by': request.user,
                },
            )
            if not created:
                cert.chairman_signed_by = request.user
                cert.chairman_signed_at = now
                cert.is_published_in_registry = True
                cert.published_in_registry_at = now
                cert.published_in_registry_by = request.user
            # توليد رمز التحقق الرقمي QR تلقائياً عند الإصدار والنشر في السجل الوطني
            try:
                verify_url = request.build_absolute_uri(f"/decisions/verify/{cert.certificate_uuid}/")
                cert.generate_qr_code(verify_url)
            except Exception:
                pass
            cert.save()

            # في حال كانت هذه الدورة «تجديد اعتماد» (دليل أبريل 2022 ص66): تحديث الشهادة السابقة إلى SUPERSEDED تلقائياً
            if application.is_renewal and application.renewed_from_certificate_id:
                old_cert = application.renewed_from_certificate
                if old_cert and old_cert.pk != cert.pk and old_cert.status == AccreditationCertificate.CertificateStatus.ACTIVE:
                    old_cert.status = AccreditationCertificate.CertificateStatus.SUPERSEDED
                    old_cert.save(update_fields=['status'])
                    record_audit_log(
                        user=request.user,
                        action='RENEWAL_SUPERSEDED_PREVIOUS_CERTIFICATE',
                        target_model='AccreditationCertificate',
                        target_id=old_cert.pk,
                        details=f"استبدال وتجديد الشهادة السابقة ({old_cert.national_registry_code}) بالشهادة الأحدث ({cert.national_registry_code}).",
                        request=request,
                    )

            target_status = (
                ApplicationStatus.CONDITIONAL_ACCREDITATION
                if decision.decision_type == AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION
                else ApplicationStatus.FULL_ACCREDITATION
            )
            WorkflowEngine.execute_transition(
                application=application,
                target_status=target_status,
                user=request.user,
                reason=(
                    f"إصدار وتوقيع شهادة الاعتماد الرسمية ({cert.national_registry_code}) "
                    f"بعد براءة الذمة النهائية للدفعة الثالثة (30%) والنشر التلقائي بالسجل الوطني"
                ),
                request=request,
            )

            for rec in _dedupe(
                list(get_university_presidents_for_app(application))
                + list(get_quality_officers_for_app(application))
                + list(get_dg_accreditation_users())
                + list(get_secretary_general_users())
            ):
                send_notification(
                    user=rec,
                    title=f"صدور ونشر شهادة الاعتماد الرسمية في السجل الوطني ({cert.national_registry_code})",
                    message=(
                        f"وقّع رئيس المجلس وأصدر شهادة الاعتماد الرسمية رقم ({cert.national_registry_code}) "
                        f"لجامعة ({application.institution.name}) وتم نشرها وتفعيل رمز التحقق QR تلقائياً في السجل الوطني."
                    ),
                    url=f"/accreditation/{application.pk}/phase6/",
                )

            record_audit_log(
                user=request.user,
                action='OFFICIAL_CERTIFICATE_ISSUED_AND_PUBLISHED',
                target_model='AccreditationCertificate',
                target_id=cert.pk,
                details=f"إصدار وتوقيع ونشر الشهادة ({cert.national_registry_code}) للطلب ({application.application_number}) بعد براءة الذمة النهائية.",
                request=request,
            )
        messages.success(
            request,
            f"تم توقيع وإصدار شهادة الاعتماد الرسمية ({cert.national_registry_code}) ونشرها تلقائياً في السجل الوطني ورمز QR!"
        )
    except ValidationError as e:
        messages.error(request, f"تعذر إصدار الشهادة: {e.message}")

    return redirect('accreditation:caqa_phase6_console', pk=pk)
