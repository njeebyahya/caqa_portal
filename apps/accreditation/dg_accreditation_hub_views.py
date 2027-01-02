"""
بوابة مدير عام الاعتماد والترخيص الموحّدة (6 أقسام نظيفة بلا مسارات قديمة متضاربة):
=====================================================================================
1. القسم الأول (المحوري): الملفات الجاهزة للإرسال إلى رئيس المجلس (لجلسات التصويت)
   + الملفات المُعادة من رئيس المجلس بملاحظات
   + القسم الفرعي: نتائج وقرارات رئيس المجلس والعمليات التنفيذية التالية لكل قرار حسب النوع.
2. القسم الثاني: الفحص الأولي للجاهزية (نموذج 2024م)، وفرق التقييم الخارجي (7 أيام / COI)،
   وتثبيت المرحلة 4، وخطط الزيارات الميدانية (م5)، وسجل الزيارات الـ 7.
3. القسم الثالث: اتفاقيات التقييم والاعتماد (المرحلة 1 — A4 / Word).
4. القسم الرابع: استحداث البرامج (دليل 2023م)، التراخيص الوزارية، والسجل الوطني (نشر الشهادات + QR).
5. القسم الخامس: لجان التحقيق في الشكاوى الرسمية (ص65) وسجل التدقيق الحديث (AuditLog).
6. القسم السادس: السجل الوطني للخبراء والمحكمين الخارجيين المعتمدين.
"""
from django.shortcuts import render, redirect, get_object_or_404
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.db import transaction
from django.db.models import Count, Q
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import AuditLog, User, record_audit_log, send_notification
from apps.institutions.models import AcademicProgram, HigherEducationLicense, Institution, OpeningRequest
from apps.decisions.models import (
    AccreditationCertificate,
    AccreditationDecision,
    CouncilEvaluationDossier,
)
from apps.grievances.models import InstitutionComplaint
from apps.site_visits.models import AccreditationVisitRecord
from .models import (
    AccreditationAgreement,
    AccreditationApplication,
    ApplicationStatus,
    ExternalPanelProposal,
    InitialReadinessCheck,
)
from .caqa_phase1_views import get_council_chairman_users
from .workflow import WorkflowEngine


def _is_dg_accreditation_operator(user):
    """صلاحية صارمة: مدير عام الاعتماد والترخيص (أو مدير النظام فقط)."""
    return bool(
        user and user.is_authenticated and (
            user.role == User.Roles.DG_ACCREDITATION or user.is_superuser
        )
    )


@login_required
def dg_hub_send_to_chairman(request, item_kind, pk):
    """
    إجراء إرسال مباشر من القسم الأول في بوابة مدير عام الاعتماد والترخيص إلى رئيس المجلس
    لإدراج الملف في جلسة مجلس الإدارة والتصويت عليه (مع تحديث الحالة وإشعار رئيس المجلس فوراً).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _is_dg_accreditation_operator(request.user):
        return HttpResponseForbidden("غير مصرح لك: إرسال الملفات لرئيس المجلس مخصص لمدير عام الاعتماد والترخيص.")

    notes = request.POST.get('notes', '').strip()

    if item_kind == 'opening':
        op = get_object_or_404(OpeningRequest.objects.select_related('institution', 'target_college'), pk=pk)
        if op.stage != OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW:
            messages.warning(request, f"طلب الاستحداث ({op.request_number}) ليس في مرحلة المراجعة الفنية لمدير عام الاعتماد حالياً.")
            return redirect('/accreditation/dg-accreditation-hub/?section=1')

        with transaction.atomic():
            op.dg_technical_reviewed_by = request.user
            op.dg_technical_reviewed_at = timezone.now()
            op.dg_technical_review_notes = notes or op.dg_technical_review_notes or (
                "تمت المراجعة الفنية السريعة لتقرير اللجنة الميدانية والتحقق من النتيجة الموزونة وضوابط دليل 2023م؛ "
                "الملف مكتمل ومرفوع لرئيس المجلس لإدراجه في جلسة مجلس الإدارة."
            )
            op.stage = OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION
            op.save(update_fields=[
                'dg_technical_reviewed_by',
                'dg_technical_reviewed_at',
                'dg_technical_review_notes',
                'stage',
                'updated_at',
            ])
            for ch in get_council_chairman_users():
                send_notification(
                    user=ch,
                    title=f"ملف استحداث برنامج مرفوع للجلسة والتصويت — {op.request_number}",
                    message=(
                        f"رفع مدير عام الاعتماد والترخيص ملف استحداث برنامج ({op.proposed_name}) بجامعة ({op.institution.name}) "
                        f"لإدراجه في جلسة مجلس الإدارة والتصويت على التوصية."
                    ),
                    url="/decisions/chairman-hub/?section=1",
                )
            record_audit_log(
                user=request.user,
                action='DG_SENT_OPENING_TO_CHAIRMAN',
                target_model='OpeningRequest',
                target_id=op.pk,
                details=f"إرسال طلب استحداث البرنامج ({op.request_number}: {op.proposed_name}) إلى رئيس المجلس للجلسة والتصويت.",
                request=request,
            )
        messages.success(request, f"تم إرسال ملف استحداث البرنامج ({op.request_number}) إلى رئيس المجلس (قسم الملفات الواصلة للجلسات) بنجاح.")
        return redirect('/accreditation/dg-accreditation-hub/?section=1')

    if item_kind == 'dossier':
        from django.core.exceptions import ValidationError
        from .models import TechnicalReportReviewCommittee
        application = get_object_or_404(AccreditationApplication.objects.select_related('institution', 'program'), pk=pk)
        dossier = getattr(application, 'council_dossier', None)

        # قفل صارم: لا يجوز تجاوز المرحلة (ح) قبل اعتماد المحضر المشترك للجنة المراجعة الفنية
        if application.status == ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING:
            messages.error(
                request,
                f"تعذر الإرسال: الطلب ({application.application_number}) ما زال في المرحلة (ح) بانتظار استكمال "
                f"رد الجامعة وتقرير لجنة المراجعة الفنية والمحضر المشترك."
            )
            return redirect('/accreditation/dg-accreditation-hub/?section=1')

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
                f"تعذر الإرسال: يجب استكمال لجنة المراجعة الفنية واعتماد المحضر المشترك في المرحلة (ح) "
                f"للطلب ({application.application_number}) قبل رفع الملف الجامع لرئيس المجلس."
            )
            return redirect('/accreditation/dg-accreditation-hub/?section=1')

        if not (
            application.status == ApplicationStatus.FINAL_REPORT_READY
            or (
                application.status == ApplicationStatus.COMPREHENSIVE_DOSSIER_READY
                and dossier
                and dossier.status in (
                    CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS,
                    CouncilEvaluationDossier.DossierStatus.READY_FOR_COMPILATION,
                )
            )
        ):
            messages.warning(request, f"الطلب ({application.application_number}) غير جاهز لإرسال الملف الجامع حالياً.")
            return redirect('/accreditation/dg-accreditation-hub/?section=1')

        try:
            with transaction.atomic():
                if dossier is None:
                    seq = CouncilEvaluationDossier.objects.count() + 1
                    dossier = CouncilEvaluationDossier.objects.create(
                        application=application,
                        dossier_number=f"DOS-{timezone.localdate().year}-{seq:04d}",
                        title=f"الملف الجامع الموحّد (7 مكونات) — {application.institution.name}",
                        compiled_by=request.user,
                        status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
                        sent_to_chairman_at=timezone.now(),
                        secgen_executive_memo=notes or "تم تجميع المكونات السبعة الرسمية (أ–ح) للملف الجامع ورفعه إلى رئيس المجلس للجلسة والقرار النهائي.",
                    )
                else:
                    dossier.compiled_by = request.user
                    dossier.status = CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
                    dossier.sent_to_chairman_at = timezone.now()
                    if notes:
                        dossier.secgen_executive_memo = notes
                    dossier.save(update_fields=['compiled_by', 'status', 'sent_to_chairman_at', 'secgen_executive_memo', 'updated_at'])

                if application.status != ApplicationStatus.COMPREHENSIVE_DOSSIER_READY:
                    WorkflowEngine.execute_transition(
                        application=application,
                        target_status=ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
                        user=request.user,
                        reason=notes or "تجميع وإرسال الملف الجامع (7 مكونات رسمية أ–ح) إلى رئيس المجلس للجلسة والتصويت النهائي",
                        request=request,
                    )

                for ch in get_council_chairman_users():
                    send_notification(
                        user=ch,
                        title=f"ملف تقييم جامع جاهز للجلسة والتصويت — {dossier.dossier_number}",
                        message=(
                            f"رفع مدير عام الاعتماد والترخيص الملف الجامع ({dossier.dossier_number}) لـ ({application.institution.name}) "
                            f"إلى قسم الملفات الواصلة لإدراجه في جلسة القرار النهائي."
                        ),
                        url="/decisions/chairman-hub/?section=1",
                    )
                record_audit_log(
                    user=request.user,
                    action='DG_SENT_DOSSIER_TO_CHAIRMAN',
                    target_model='CouncilEvaluationDossier',
                    target_id=dossier.pk,
                    details=f"إرسال الملف الجامع ({dossier.dossier_number}) للطلب ({application.application_number}) إلى رئيس المجلس.",
                    request=request,
                )
            messages.success(request, f"تم إرسال الملف الجامع ({dossier.dossier_number}) إلى رئيس المجلس (بوابة إدارة الجلسات) بنجاح.")
        except ValidationError as e:
            messages.error(request, f"تعذر انتقال حالة الطلب عند إرسال الملف الجامع: {e.message}")
        return redirect('/accreditation/dg-accreditation-hub/?section=1')

    if item_kind == 'complaint':
        comp = get_object_or_404(InstitutionComplaint.objects.select_related('institution'), pk=pk)
        if comp.status != InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION:
            messages.warning(request, f"الشكوى ({comp.complaint_number}) ليست في مرحلة التحقيق حالياً.")
            return redirect('/accreditation/dg-accreditation-hub/?section=1')
        if not (comp.committee_findings_report or notes):
            messages.error(request, "يرجى فتح ملف الشكوى وكتابة نتائج وتوصية لجنة التحقيق قبل الرفع لرئيس المجلس.")
            return redirect('grievances:complaint_detail', pk=comp.pk)

        with transaction.atomic():
            if notes and not comp.committee_findings_report:
                comp.committee_findings_report = notes
            comp.status = InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED
            comp.committee_reported_at = timezone.now()
            comp.save(update_fields=['committee_findings_report', 'status', 'committee_reported_at'])
            for ch in get_council_chairman_users():
                send_notification(
                    user=ch,
                    title=f"تقرير لجنة تحقيق شكوى مرفوع للجلسة — {comp.complaint_number}",
                    message=f"رفع مدير عام الاعتماد والترخيص تقرير لجنة التحقيق للشكوى ({comp.complaint_number}) ضد ({comp.institution.name}) للعرض على المجلس.",
                    url="/decisions/chairman-hub/?section=1",
                )
            record_audit_log(
                user=request.user,
                action='DG_SENT_COMPLAINT_REPORT_TO_CHAIRMAN',
                target_model='InstitutionComplaint',
                target_id=comp.pk,
                details=f"رفع تقرير لجنة التحقيق في الشكوى ({comp.complaint_number}) إلى رئيس المجلس.",
                request=request,
            )
        messages.success(request, f"تم رفع تقرير التحقيق للشكوى ({comp.complaint_number}) إلى رئيس المجلس بنجاح.")
        return redirect('/accreditation/dg-accreditation-hub/?section=1')

    messages.error(request, "نوع الملف غير مدعوم للإرسال المباشر.")
    return redirect('/accreditation/dg-accreditation-hub/?section=1')


@login_required
def dg_accreditation_hub_dashboard(request):
    """
    بوابة مدير عام الاعتماد والترخيص الموحّدة (6 أقسام).
    محصورة حصراً بدور DG_ACCREDITATION (أو مدير النظام).
    خالية تماماً من مسارات SecretariatHubState القديمة المتضاربة.
    """
    if not _is_dg_accreditation_operator(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: بوابة مدير عام الاعتماد والترخيص مخصصة حصراً لمدير عام الاعتماد والترخيص."
        )

    try:
        active_section = int(request.GET.get('section', 1))
        if active_section < 1 or active_section > 6:
            active_section = 1
    except (ValueError, TypeError):
        active_section = 1

    try:
        sec2_sub = int(request.GET.get('sub', 0)) if active_section == 2 else 0
        if sec2_sub < 0 or sec2_sub > 4:
            sec2_sub = 0
    except (ValueError, TypeError):
        sec2_sub = 0

    # =========================================================================
    # القسم 1 (المحوري): الملفات الجاهزة للإرسال لرئيس المجلس + المعادة + نتائج القرارات
    # =========================================================================
    ready_to_send_items = []

    # 1أ-1) الملفات الجامعة لدورة الاعتماد (م6 — بانتظار التجميع أو الإرسال لرئيس المجلس)
    dg_phase6_dossier_pending = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.FINAL_REPORT_READY
        ).select_related('institution', 'program').order_by('-updated_at')
    )
    pending_dossier_app_ids = set()
    for app in dg_phase6_dossier_pending:
        pending_dossier_app_ids.add(app.pk)
        ready_to_send_items.append({
            'kind': 'dossier',
            'pk': app.pk,
            'type_label': 'ملف تقييم جامع (المرحلة خ — 7 مكونات)',
            'badge_cls': 'bg-danger',
            'code': app.application_number,
            'title': f"{app.institution.name}" + (f" — {app.program.name}" if app.program else " (اعتماد مؤسسي)"),
            'summary': 'اكتمل التقرير النهائي ذو الفصول الأربعة والمحضر المشترك للجنة المراجعة الفنية (ح) وجاهز لتجميع المكونات السبعة وإرسالها لرئيس المجلس للتصويت.',
            'view_url': reverse('accreditation:caqa_phase6_console', args=[app.pk]),
            'can_quick_send': True,
            'quick_send_url': reverse('accreditation:dg_hub_send_to_chairman', args=['dossier', app.pk]),
            'action_label': 'إرسال إلى رئيس المجلس',
            'updated_at': app.updated_at,
        })

    # أيضاً أي ملف جامع أُعدّ أو أُرجع وبحالة COLLECTING_REPORTS / READY_FOR_COMPILATION
    # مع استبعاد أي طلب ما زال في المرحلة (ح) بانتظار المحضر المشترك للجنة المراجعة الفنية
    unsent_dossiers = CouncilEvaluationDossier.objects.filter(
        status__in=[
            CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS,
            CouncilEvaluationDossier.DossierStatus.READY_FOR_COMPILATION,
        ],
        application__status__in=[
            ApplicationStatus.FINAL_REPORT_READY,
            ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
        ],
    ).select_related('application__institution', 'application__program').order_by('-updated_at')
    for dos in unsent_dossiers:
        if dos.application_id in pending_dossier_app_ids:
            continue
        ready_to_send_items.append({
            'kind': 'dossier',
            'pk': dos.application_id,
            'type_label': 'ملف تقييم جامع جاهز للرفع (المرحلة خ — 7 مكونات)',
            'badge_cls': 'bg-danger',
            'code': dos.dossier_number,
            'title': f"{dos.application.institution.name}" + (f" — {dos.application.program.name}" if dos.application.program else " (اعتماد مؤسسي)"),
            'summary': (dos.secgen_executive_memo or 'ملف جامع مكتمل بمكوناته السبعة الرسمية (أ–ح) وجاهز للإرسال إلى رئيس المجلس لإدراجه في الجلسة.')[:180],
            'view_url': reverse('accreditation:caqa_phase6_console', args=[dos.application_id]),
            'can_quick_send': True,
            'quick_send_url': reverse('accreditation:dg_hub_send_to_chairman', args=['dossier', dos.application_id]),
            'action_label': 'إرسال إلى رئيس المجلس',
            'updated_at': dos.updated_at,
        })

    # 1أ-2) مقترحات فرق التقييم الخارجي الجاهزة للرفع (المرحلة ث — بعد استلام رئيس المجلس للتقرير الأولي في المرحلة ت)
    ready_for_panel_apps = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
            reviewer_desk_report__chairman_reviewed_at__isnull=False,
        ).exclude(
            panel_proposals__isnull=False
        ).select_related('institution', 'program').distinct().order_by('-updated_at')
    )
    for app in ready_for_panel_apps:
        ready_to_send_items.append({
            'kind': 'panel_proposal',
            'pk': app.pk,
            'type_label': 'مقترح فريق مراجعة خارجية (المرحلة ث)',
            'badge_cls': 'bg-info text-dark',
            'code': app.application_number,
            'title': f"{app.institution.name}" + (f" — {app.program.name}" if app.program else " (اعتماد مؤسسي)"),
            'summary': 'استلم رئيس المجلس التقرير الأولي (ت) ووجّه بفتح المرحلة (ث): جاهز لاختيار المرشحين المعتمدين (≥ 3 برامجي / ≥ 5 مؤسسي) وإرسال المقترح لرئيس المجلس.',
            'view_url': reverse('accreditation:caqa_phase3_console', args=[app.pk]),
            'can_quick_send': False,
            'action_label': 'اختيار وإرسال الفريق لرئيس المجلس (ث)',
            'updated_at': app.updated_at,
        })

    # 1أ-3) طلبات استحداث البرامج (دليل 2023م — أنهت الزيارة الميدانية وجاهزة للرفع لرئيس المجلس)
    openings_ready_for_chairman = list(
        OpeningRequest.objects.filter(
            stage=OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW
        ).select_related('institution', 'target_college').order_by('-updated_at')
    )
    for op in openings_ready_for_chairman:
        ready_to_send_items.append({
            'kind': 'opening',
            'pk': op.pk,
            'type_label': 'طلب استحداث برنامج (دليل 2023م)',
            'badge_cls': 'bg-success',
            'code': op.request_number,
            'title': f"{op.proposed_name} — {op.institution.name}",
            'summary': (op.field_readiness_report or 'أنهت اللجنة الميدانية التقييم الموزون (دليل 2023م) وجاهز للمراجعة السريعة والإرسال لرئيس المجلس.')[:180],
            'view_url': reverse('institutions:opening_report_2023', args=[op.pk]),
            'detail_url': reverse('institutions:opening_detail', args=[op.pk]),
            'can_quick_send': True,
            'quick_send_url': reverse('accreditation:dg_hub_send_to_chairman', args=['opening', op.pk]),
            'action_label': 'إرسال إلى رئيس المجلس',
            'updated_at': op.updated_at,
        })

    # 1أ-4) تقارير لجان التحقيق في الشكاوى الرسمية (ص65) الجاهزة للرفع لرئيس المجلس
    complaints_ready = list(
        InstitutionComplaint.objects.filter(
            status=InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
        ).select_related('institution').order_by('committee_report_deadline', '-submitted_at')
    )
    for comp in complaints_ready:
        has_findings = bool((comp.committee_findings_report or '').strip())
        ready_to_send_items.append({
            'kind': 'complaint',
            'pk': comp.pk,
            'type_label': 'تقرير لجنة تحقيق شكوى (ص65)',
            'badge_cls': 'bg-warning text-dark',
            'code': comp.complaint_number,
            'title': f"{comp.institution.name} — {comp.subject[:60]}",
            'summary': (comp.committee_findings_report or 'قيد إعداد تقرير لجنة التحقيق برئاسة مدير عام الاعتماد (مهلة 10 أيام).')[:180],
            'view_url': reverse('grievances:complaint_detail', args=[comp.pk]),
            'can_quick_send': has_findings,
            'quick_send_url': reverse('accreditation:dg_hub_send_to_chairman', args=['complaint', comp.pk]) if has_findings else '',
            'action_label': 'إرسال التقرير لرئيس المجلس' if has_findings else 'استكمال ورفع التقرير',
            'updated_at': comp.submitted_at,
        })

    # 1ب) الملفات المُعادة من رئيس المجلس (من بوابة إدارة الجلسات — سجل الإرجاع الحديث)
    returned_by_chairman_logs = list(
        AuditLog.objects.filter(
            action='CHAIRMAN_RETURNED_INCOMING_FILE'
        ).select_related('user').order_by('-created_at')[:15]
    )

    # 1ج) نتائج وقرارات رئيس ومجلس الإدارة على الملفات والتقارير — مع الإجراءات التنفيذية التالية حسب النوع
    council_results_panel = list(
        ExternalPanelProposal.objects.filter(
            status__in=[
                ExternalPanelProposal.ProposalStatus.APPROVED,
                ExternalPanelProposal.ProposalStatus.PARTIALLY_REJECTED_NEEDS_REPLACEMENT,
                ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT,
                ExternalPanelProposal.ProposalStatus.RELEASED_TO_PANEL,
            ]
        ).select_related('application__institution', 'application__program', 'council_meeting').order_by('-proposed_at')[:20]
    )

    council_results_accreditation = list(
        AccreditationDecision.objects.select_related(
            'application__institution', 'application__program', 'meeting', 'certificate'
        ).order_by('-decision_date', '-pk')[:20]
    )
    accreditation_decision_rows = []
    for dec in council_results_accreditation:
        cert = getattr(dec, 'certificate', None)
        app = dec.application
        if app.status == ApplicationStatus.CERTIFICATE_ISSUED and cert and not cert.is_published_in_registry:
            next_label = 'تفعيل النشر في السجل الوطني + QR'
            next_url = '/accreditation/dg-accreditation-hub/?section=4'
            next_btn = 'btn-success'
        elif app.status in (ApplicationStatus.FULL_ACCREDITATION, ApplicationStatus.CONDITIONAL_ACCREDITATION):
            next_label = 'متابعة الدفعة 3 وبراءة الذمة / الشهادة'
            next_url = reverse('accreditation:caqa_phase6_console', args=[app.pk])
            next_btn = 'btn-primary'
        elif cert and cert.is_published_in_registry:
            next_label = 'عرض الشهادة المنشورة (QR)'
            next_url = reverse('accreditation:caqa_phase6_console', args=[app.pk])
            next_btn = 'btn-outline-success'
        else:
            next_label = 'عرض تفاصيل القرار والملف'
            next_url = reverse('accreditation:caqa_phase6_console', args=[app.pk])
            next_btn = 'btn-outline-secondary'
        accreditation_decision_rows.append({
            'decision': dec,
            'app': app,
            'cert': cert,
            'next_label': next_label,
            'next_url': next_url,
            'next_btn': next_btn,
        })

    council_results_openings = list(
        OpeningRequest.objects.filter(
            stage__in=[
                OpeningRequest.Stage.STAGE_5_CONDITIONAL_FULFILLMENT,
                OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION,
                OpeningRequest.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL,
                OpeningRequest.Stage.STAGE_6_MINISTRY_FINAL_LICENSE,
                OpeningRequest.Stage.STAGE_6_LICENSED,
                OpeningRequest.Stage.STAGE_6_DENIED,
            ]
        ).select_related('institution', 'target_college').order_by('-updated_at')[:20]
    )

    council_results_complaints = list(
        InstitutionComplaint.objects.filter(
            status__in=[
                InstitutionComplaint.ComplaintStatus.RESOLVED_DISMISSED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_WARNING,
                InstitutionComplaint.ComplaintStatus.RESOLVED_MODIFIED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_REVOKED,
            ]
        ).select_related('institution').order_by('-council_decided_at', '-submitted_at')[:15]
    )

    # ملفات مرفوعة لرئيس المجلس وبانتظار إدراجها في جلسة حالياً (للمتابعة)
    currently_at_chairman_dossiers = list(
        CouncilEvaluationDossier.objects.filter(
            status__in=[
                CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN,
                CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
            ]
        ).select_related('application__institution', 'docketed_meeting').order_by('-sent_to_chairman_at')[:12]
    )

    # =========================================================================
    # القسم 2: الفحص الأولي للجاهزية (2024م)، وفرق التقييم، والزيارات الميدانية (م3–م5)
    # =========================================================================
    dg_phase3_readiness_pending = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.INITIAL_READINESS_CHECK
        ).select_related(
            'institution', 'college', 'program', 'readiness_verification_committee__chair_user'
        ).order_by('-updated_at')
    )
    dg_phase3_panel_actions = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.PANEL_REPLACEMENT_REQUIRED,
                ApplicationStatus.PANEL_PENDING_COI,
            ]
        ).select_related('institution', 'program').order_by('-updated_at')
    )
    dg_phase4_lock_pending = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PRELIMINARY_REPORT_ISSUED
        ).select_related('institution', 'program').order_by('-updated_at')
    )
    dg_phase5_visit_plan_pending = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PENDING_VISIT_PLAN
        ).select_related('institution', 'program').order_by('-updated_at')
    )
    dg_recent_readiness = list(
        InitialReadinessCheck.objects.filter(is_draft=False).select_related(
            'application__institution', 'checked_by'
        ).order_by('-checked_at')[:15]
    )
    dg_recent_proposals = list(
        ExternalPanelProposal.objects.select_related('application__institution').order_by('-proposed_at')[:15]
    )
    dg_defer_6m_checks = list(
        InitialReadinessCheck.objects.filter(
            is_draft=False,
            result=InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
        ).select_related('application__institution', 'checked_by').order_by('reverify_until_date', '-checked_at')[:15]
    )
    dg_panel_objection_proposals = list(
        ExternalPanelProposal.objects.filter(
            university_response_status__in=[
                ExternalPanelProposal.UniversityResponseStatus.PENDING,
                ExternalPanelProposal.UniversityResponseStatus.OBJECTED,
            ]
        ).select_related('application__institution').order_by('-university_notified_at', '-proposed_at')[:15]
    )
    dg_panel_objected_count = sum(
        1 for p in dg_panel_objection_proposals
        if p.university_response_status == ExternalPanelProposal.UniversityResponseStatus.OBJECTED
    )
    dg_official_visits = list(
        AccreditationVisitRecord.objects.select_related('institution', 'application').order_by('-start_date', '-pk')[:20]
    )

    # =========================================================================
    # القسم 3: طلبات الاعتماد المحالة للفحص والتوقيع + اتفاقيات الدعم الفني (المرحلة 1)
    # =========================================================================
    dg_phase1_apps_to_review = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PENDING_DG_APPLICATION_REVIEW
        ).select_related('institution', 'college', 'program', 'chairman_referred_to_dg_by').order_by('-updated_at')
    )
    dg_phase1_agreements_pending = list(
        AccreditationApplication.objects.filter(
            status=ApplicationStatus.PENDING_AGREEMENT_PREPARATION
        ).select_related('institution', 'program').order_by('-updated_at')
    )
    dg_phase1_recent_agreements = list(
        AccreditationAgreement.objects.select_related('application__institution').order_by('-created_at')[:20]
    )

    # =========================================================================
    # القسم 4: استحداث البرامج (دليل 2023م)، التراخيص الوزارية، والسجل الوطني
    # =========================================================================
    pending_registry_certs = list(
        AccreditationCertificate.objects.select_related(
            'decision__application__institution', 'decision__application__program'
        ).filter(is_published_in_registry=False).order_by('-issue_date', '-pk')
    )
    sec4_opening_pending = list(
        OpeningRequest.objects.filter(
            stage__in=[
                OpeningRequest.Stage.STAGE_3_DESK_REVIEW,
                OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT,
                OpeningRequest.Stage.STAGE_4_VISIT_PLAN,
                OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION,
            ]
        ).select_related('institution', 'target_college').order_by('-updated_at')
    )
    sec4_opening_recent = list(
        OpeningRequest.objects.exclude(
            stage=OpeningRequest.Stage.STAGE_1_DRAFT
        ).select_related('institution', 'target_college').order_by('-updated_at')[:20]
    )
    sec4_licenses = list(
        HigherEducationLicense.objects.select_related('institution', 'college', 'program').order_by('-created_at')[:25]
    )
    unverified_legacy_licenses_count = HigherEducationLicense.objects.filter(
        is_verified_electronic=False
    ).count()

    search_q = request.GET.get('q', '').strip()
    inst_type_filter = request.GET.get('inst_type', '').strip()
    institutions_qs = Institution.objects.annotate(
        colleges_count=Count('colleges', distinct=True),
        programs_count=Count('colleges__programs', distinct=True),
        apps_count=Count('accreditation_applications', distinct=True),
    ).order_by('name')
    if search_q:
        institutions_qs = institutions_qs.filter(
            Q(name__icontains=search_q) | Q(code__icontains=search_q) | Q(decree_number__icontains=search_q)
        )
    if inst_type_filter:
        institutions_qs = institutions_qs.filter(institution_type=inst_type_filter)

    accredited_apps = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.FULL_ACCREDITATION,
                ApplicationStatus.CONDITIONAL_ACCREDITATION,
                ApplicationStatus.CERTIFICATE_ISSUED,
            ]
        ).select_related('institution', 'college', 'program').order_by('-updated_at')[:30]
    )

    # =========================================================================
    # القسم 5: لجان تحقيق الشكاوى الرسمية (ص65) وسجل التدقيق الحديث (AuditLog)
    # =========================================================================
    dg_complaint_investigations = list(
        InstitutionComplaint.objects.filter(
            status__in=[
                InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
                InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_WARNING,
                InstitutionComplaint.ComplaintStatus.RESOLVED_MODIFIED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_REVOKED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_DISMISSED,
            ]
        ).select_related('institution').order_by('-submitted_at')[:25]
    )
    dg_active_complaints_count = sum(
        1 for c in dg_complaint_investigations
        if c.status == InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
    )

    modern_audit_logs = list(
        AuditLog.objects.filter(
            Q(user=request.user)
            | Q(action__startswith='INITIAL_READINESS')
            | Q(action__startswith='DG_SENT_')
            | Q(action__startswith='EXTERNAL_PANEL')
            | Q(action__startswith='AGREEMENT_')
            | Q(action='CHAIRMAN_RETURNED_INCOMING_FILE')
        ).select_related('user').order_by('-created_at')[:40]
    )

    # =========================================================================
    # القسم 6: السجل الوطني للخبراء والمحكمين الخارجيين المعتمدين
    # =========================================================================
    certified_evaluators = list(
        User.objects.filter(
            role=User.Roles.EXTERNAL_REVIEWER,
            is_active=True,
        ).select_related('institution').order_by('-is_certified_evaluator', 'first_name', 'username')[:80]
    )

    # احتساب الشارات لكل قسم (المرحلة ب للجنة التحقق المشكّلة من رئيس المجلس — للاطلاع فقط لدى مدير عام الاعتماد)
    sec1_badge = len(ready_to_send_items)
    sec2_badge = (
        len(ready_for_panel_apps)
        + len(dg_phase3_panel_actions)
        + len(dg_phase4_lock_pending)
        + len(dg_phase5_visit_plan_pending)
        + dg_panel_objected_count
    )
    sec3_badge = len(dg_phase1_apps_to_review) + len(dg_phase1_agreements_pending)
    sec4_badge = len(pending_registry_certs) + len(sec4_opening_pending)
    sec5_badge = dg_active_complaints_count

    total_council_decisions = (
        len(council_results_panel)
        + len(accreditation_decision_rows)
        + len(council_results_openings)
        + len(council_results_complaints)
    )

    # متابعة قراءة-فقط لفرق المرحلة (ت) النشطة (مشكّلة من رئيس المجلس)
    dg_stage_t_monitor_apps = list(
        AccreditationApplication.objects.filter(
            status__in=[
                ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION,
                ApplicationStatus.TECHNICAL_DESK_REVIEW,
                ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
            ]
        ).select_related(
            'institution', 'program',
            'preliminary_desk_team__chair_user', 'preliminary_desk_team__council_coordinator',
            'reviewer_desk_report',
        ).order_by('-updated_at')[:25]
    )

    dg_sec2_sub_tabs = [
        {'num': 0, 'title': 'الكل', 'icon': 'fa-layer-group', 'badge': sec2_badge},
        {'num': 1, 'title': '1. الفرق الخارجية واعتراض 7 أيام (ث)', 'icon': 'fa-users-gear', 'badge': len(ready_for_panel_apps) + len(dg_phase3_panel_actions) + dg_panel_objected_count},
        {'num': 2, 'title': '2. خطط الزيارات (ج) والزيارات الـ 7', 'icon': 'fa-route', 'badge': len(dg_phase4_lock_pending) + len(dg_phase5_visit_plan_pending)},
        {'num': 3, 'title': '3. متابعة (قراءة فقط): الجاهزية ب والأولية ت', 'icon': 'fa-eye', 'badge': 0},
        {'num': 4, 'title': '4. تقارير الجاهزية وإعادة التحقق (≤ 6م)', 'icon': 'fa-file-shield', 'badge': 0},
    ]

    sections_meta = [
        {
            'num': 1,
            'title': '1. الملفات للرفع لرئيس المجلس (خ) ونتائج القرارات',
            'icon': 'fa-paper-plane',
            'badge': sec1_badge,
            'total': sec1_badge + total_council_decisions,
        },
        {
            'num': 2,
            'title': '2. الفرق الخارجية (ث)، خطط الزيارات (ج)، والزيارات الـ 7',
            'icon': 'fa-users-gear',
            'badge': sec2_badge,
            'total': sec2_badge + len(dg_official_visits) + len(dg_stage_t_monitor_apps),
        },
        {
            'num': 3,
            'title': '3. اتفاقيات التقييم والاعتماد (المرحلة أ)',
            'icon': 'fa-file-signature',
            'badge': sec3_badge,
            'total': sec3_badge + len(dg_phase1_recent_agreements),
        },
        {
            'num': 4,
            'title': '4. استحداث البرامج، التراخيص، والسجل الوطني',
            'icon': 'fa-building-columns',
            'badge': sec4_badge,
            'total': len(sec4_opening_recent) + len(sec4_licenses) + len(pending_registry_certs),
        },
        {
            'num': 5,
            'title': '5. رئاسة لجان تحقيق الشكاوى (ص65) وسجل التدقيق',
            'icon': 'fa-scale-balanced',
            'badge': sec5_badge,
            'total': len(dg_complaint_investigations) + len(modern_audit_logs),
        },
        {
            'num': 6,
            'title': '6. السجل الوطني للخبراء والمحكمين المعتمدين',
            'icon': 'fa-user-graduate',
            'badge': 0,
            'total': len(certified_evaluators),
        },
    ]

    context = {
        'active_section': active_section,
        'sec2_sub': sec2_sub,
        'dg_sec2_sub_tabs': dg_sec2_sub_tabs,
        'dg_stage_t_monitor_apps': dg_stage_t_monitor_apps,
        'sections_meta': sections_meta,
        'total_pending_all': sec1_badge + sec2_badge + sec3_badge + sec4_badge + sec5_badge,
        # Section 1
        'ready_to_send_items': ready_to_send_items,
        'returned_by_chairman_logs': returned_by_chairman_logs,
        'currently_at_chairman_dossiers': currently_at_chairman_dossiers,
        'council_results_panel': council_results_panel,
        'accreditation_decision_rows': accreditation_decision_rows,
        'council_results_openings': council_results_openings,
        'council_results_complaints': council_results_complaints,
        'total_council_decisions': total_council_decisions,
        # Section 2
        'dg_phase3_readiness_pending': dg_phase3_readiness_pending,
        'dg_stage_th_ready_to_propose': ready_for_panel_apps,
        'dg_phase3_panel_actions': dg_phase3_panel_actions,
        'dg_phase4_lock_pending': dg_phase4_lock_pending,
        'dg_phase5_visit_plan_pending': dg_phase5_visit_plan_pending,
        'dg_recent_readiness': dg_recent_readiness,
        'dg_recent_proposals': dg_recent_proposals,
        'dg_defer_6m_checks': dg_defer_6m_checks,
        'dg_panel_objection_proposals': dg_panel_objection_proposals,
        'dg_official_visits': dg_official_visits,
        # Section 3
        'dg_phase1_apps_to_review': dg_phase1_apps_to_review,
        'dg_phase1_agreements_pending': dg_phase1_agreements_pending,
        'dg_phase1_recent_agreements': dg_phase1_recent_agreements,
        # Section 4
        'pending_registry_certs': pending_registry_certs,
        'sec4_opening_pending': sec4_opening_pending,
        'sec4_opening_recent': sec4_opening_recent,
        'sec4_licenses': sec4_licenses,
        'unverified_legacy_licenses_count': unverified_legacy_licenses_count,
        'institutions_list': institutions_qs[:60],
        'accredited_apps': accredited_apps,
        'search_q': search_q,
        'inst_type_filter': inst_type_filter,
        'institution_types': Institution.InstitutionType.choices,
        # Section 5
        'dg_complaint_investigations': dg_complaint_investigations,
        'dg_active_complaints_count': dg_active_complaints_count,
        'modern_audit_logs': modern_audit_logs,
        # Section 6
        'certified_evaluators': certified_evaluators,
    }
    return render(request, 'dashboard/roles/dg_accreditation_hub.html', context)
