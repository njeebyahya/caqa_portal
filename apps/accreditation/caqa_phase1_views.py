"""
مسار المرحلة الأولى المحدّث لدورة الاعتماد الأكاديمي (مجلس الاعتماد الأكاديمي اليمني):
==================================================================================
1. تقديم الطلب من الجامعة (بعد توقيع عميد الكلية إن وجد وتوقيع رئيس الجامعة) وإرساله إلى رئيس المجلس فقط.
2. الاحتساب الآلي للرسوم (30% / 40% / 30%) وفق اللوائح المالية الوطنية دون أي تدخل يدوي من المالية،
   وإصدار مطالبة الدفعة الأولى (30%) آلياً -> سداد الجامعة ورفع السند -> تحقق مدير عام الشؤون المالية
   وإصدار سند الاستلام الإلكتروني وتفعيل عرض الطلب على رئيس المجلس.
3. قرار رئيس المجلس المبدئي (قبول وتوقيع وإحالة لمدير عام الاعتماد والترخيص | أو رفض مع السبب للجامعة).
4. إعداد اتفاقية التقييم والاعتماد بواسطة مدير عام الاعتماد والترخيص -> إعادتها لرئيس المجلس
   -> إرسالها من رئيس المجلس للجامعة (رئيس الجامعة ومسؤول الجودة) للمراجعة والتدقيق
   -> توقيع رئيس الجامعة وإعادتها لرئيس المجلس -> التوقيع النهائي لرئيس المجلس وبدء مرحلة التقييم الذاتي.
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
from apps.operations.models import Invoice
from apps.operations.fee_service import (
    get_application_fee_breakdown,
    issue_installment_invoice,
    confirm_invoice_payment,
)
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    AccreditationAgreement,
    SelfStudyReport,
)
from .workflow import WorkflowEngine
from .phase1_views import (
    is_authorized_quality_officer,
    is_authorized_university_president,
    is_authorized_college_dean,
    is_authorized_dg_accreditation,
    is_authorized_dg_finance,
    get_university_presidents_for_app,
    get_quality_officers_for_app,
    get_dg_accreditation_users,
    get_dg_finance_users,
)


def _dedupe(users_qs):
    seen, out = set(), []
    for u in users_qs:
        if u and u.id not in seen:
            seen.add(u.id)
            out.append(u)
    return out


def get_council_chairman_users():
    return _dedupe(
        User.objects.filter(
            role=User.Roles.COUNCIL_CHAIRMAN,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def get_secretary_general_users():
    return _dedupe(
        User.objects.filter(
            role=User.Roles.COUNCIL_SECRETARY_GENERAL,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def is_authorized_chairman(user):
    return bool(user and user.is_authenticated and (user.role == User.Roles.COUNCIL_CHAIRMAN or user.is_superuser))


def _can_view_phase1_console(user, application):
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
        or is_authorized_college_dean(user, application)
        or is_authorized_university_president(user, application)
    )


def _add_months_approx(base_date, months):
    """يحسب تاريخ الانتهاء بإضافة عدد الأشهر النظامية بدقة (مع التعامل مع نهاية الشهر)."""
    import calendar
    month_idx = base_date.month - 1 + int(months)
    year = base_date.year + month_idx // 12
    month = month_idx % 12 + 1
    day = min(base_date.day, calendar.monthrange(year, month)[1])
    return base_date.replace(year=year, month=month, day=day)


def build_agreement_document_context(application, agreement=None, duration_months=None):
    """
    يبني كافة البيانات المهيكلة للوثيقة الرسمية لـ «اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي»
    (واتفاقية التقييم والاعتماد) لعرضها وطباعتها وتحميلها وحفظها بالصياغة والمظهر الرسمي المعتمد.
    """
    from apps.accounts.models import SystemConfiguration
    from apps.institutions.models import Institution

    sys_config = SystemConfiguration.get_solo()
    breakdown = get_application_fee_breakdown(application)
    inst = application.institution

    # الطرف الأول: مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي
    chairman_user = None
    if agreement and agreement.chairman_signed_by_id:
        chairman_user = agreement.chairman_signed_by
    elif application.chairman_initial_decision_by_id:
        chairman_user = application.chairman_initial_decision_by
    else:
        chairs = get_council_chairman_users()
        chairman_user = chairs[0] if chairs else None

    if chairman_user:
        title_prefix = (getattr(chairman_user, 'academic_title', '') or '').strip()
        full_name = chairman_user.get_full_name() or chairman_user.username
        party1_rep_name = f"{title_prefix} {full_name}".strip() if (title_prefix and title_prefix not in full_name) else full_name
        party1_rep_title = chairman_user.job_title or 'رئيس مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي'
    else:
        party1_rep_name = 'رئيس مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي'
        party1_rep_title = 'رئيس المجلس'

    # الطرف الثاني: مؤسسة التعليم العالي
    president_user = None
    if agreement and agreement.president_signed_by_id:
        president_user = agreement.president_signed_by
    elif application.president_endorsed_by_id:
        president_user = application.president_endorsed_by
    else:
        presidents = get_university_presidents_for_app(application)
        president_user = presidents[0] if presidents else None

    if president_user:
        p_prefix = (getattr(president_user, 'academic_title', '') or '').strip()
        p_full = president_user.get_full_name() or president_user.username
        party2_rep_name = f"{p_prefix} {p_full}".strip() if (p_prefix and p_prefix not in p_full) else p_full
        party2_rep_title = president_user.job_title or 'رئيس الجامعة'
    else:
        party2_rep_name = inst.president_name or '………………………'
        party2_rep_title = 'رئيس الجامعة'

    is_public = (inst.institution_type == Institution.InstitutionType.PUBLIC_UNIVERSITY)
    party2_inst_type_label = 'حكومية' if is_public else 'أهلية'
    addr_parts = [p for p in [inst.governorate, inst.city, inst.address] if (p or '').strip()]
    party2_address = ' — '.join(dict.fromkeys(addr_parts)) if addr_parts else 'الجمهورية اليمنية'

    # موضوع الاتفاقية
    is_programmatic = bool(application.program_id) or application.track != 'INSTITUTIONAL'
    accreditation_type_label = 'برامجي' if is_programmatic else 'مؤسسي'
    if application.program:
        target_entity_name = f"{application.program.name} — {inst.name}"
        college_name = application.program.college.name if application.program.college_id else (application.college.name if application.college_id else '')
        department_name = application.program.department.name if getattr(application.program, 'department_id', None) else ''
    else:
        target_entity_name = f"{inst.name} — {application.college.name}" if application.college_id else inst.name
        college_name = application.college.name if application.college_id else ''
        department_name = ''

    # التواريخ والمدة النظامية (6 إلى 9 أشهر + التمديد ≤ 3 أشهر)
    eff_duration = duration_months or (agreement.duration_months if agreement else 6)
    ext_months = agreement.extension_months if agreement else 0

    if agreement and agreement.chairman_signed_at:
        start_date = timezone.localtime(agreement.chairman_signed_at).date()
    elif agreement and agreement.prepared_at:
        start_date = timezone.localtime(agreement.prepared_at).date()
    else:
        start_date = timezone.localdate()

    if agreement and agreement.expires_at:
        end_date = agreement.expires_at
    else:
        end_date = _add_months_approx(start_date, eff_duration + ext_months)

    agreement_number = agreement.agreement_number if agreement else f"CAQA-AGR-{start_date.year}-{application.pk:04d}"
    agreement_date = (
        timezone.localtime(agreement.prepared_at).date()
        if (agreement and agreement.prepared_at)
        else timezone.localdate()
    )
    sign_date = (
        timezone.localtime(agreement.chairman_signed_at).date()
        if (agreement and agreement.chairman_signed_at)
        else (
            timezone.localtime(agreement.president_signed_at).date()
            if (agreement and agreement.president_signed_at)
            else None
        )
    )

    # حقول مطابقة ملف الـ PDF الرسمي للاتفاقية
    covered_programs_display = (
        (agreement.covered_programs_label if agreement else '') or ''
    ).strip()
    if not covered_programs_display:
        if application.program:
            deg = application.program.get_degree_level_display()
            pname = application.program.name or ''
            covered_programs_display = f"{deg} ({pname})" if deg not in pname else pname
        else:
            covered_programs_display = f"الاعتماد المؤسسي الشامل — {inst.name}"

    total_amt = breakdown['total_amount']
    fee_words = ((agreement.total_fee_words_ar if agreement else '') or '').strip()
    if fee_words:
        total_fee_display = f"{fee_words} — {total_amt:,.0f} ريال يمني"
    else:
        total_fee_display = f"{total_amt:,.0f} ريال يمني"

    from apps.decisions.certificate_helpers import ARABIC_MONTHS
    greg_str = f"{agreement_date.day} {ARABIC_MONTHS.get(agreement_date.month, agreement_date.month)} {agreement_date.year}م"
    hijri_lbl = ((agreement.hijri_date_label if agreement else '') or '').strip()
    agreement_date_hijri_gregorian = f"{hijri_lbl}، الموافق {greg_str}" if hijri_lbl else greg_str

    # إذا عدّل مدير عام الاعتماد نصاً مخصصاً غير الافتراضي، نعرضه بدلاً من البنود الافتراضية
    use_custom_text = False
    if agreement and agreement.agreement_text:
        txt = agreement.agreement_text.strip()
        if txt and not txt.startswith('الجمهورية اليمنية\nمجلس الاعتماد') and 'أولاً: أطراف الاتفاقية' not in txt and 'اتفاقية تقديم الدعم الفني والاستشاري' not in txt:
            use_custom_text = True

    return {
        'app': application,
        'agreement': agreement,
        'sys_config': sys_config,
        'breakdown': breakdown,
        'agreement_number': agreement_number,
        'agreement_date': agreement_date,
        'agreement_date_hijri_gregorian': agreement_date_hijri_gregorian,
        'covered_programs_display': covered_programs_display,
        'total_fee_display': total_fee_display,
        'use_custom_text': use_custom_text,
        'party1_rep_name': party1_rep_name,
        'party1_rep_title': party1_rep_title,
        'party1_user': chairman_user,
        'party2_inst_name': inst.name,
        'party2_inst_type_label': party2_inst_type_label,
        'party2_is_public': is_public,
        'party2_rep_name': party2_rep_name,
        'party2_rep_title': party2_rep_title,
        'party2_user': president_user,
        'party2_address': party2_address,
        'accreditation_type_label': accreditation_type_label,
        'is_programmatic': is_programmatic,
        'target_entity_name': target_entity_name,
        'college_name': college_name,
        'department_name': department_name,
        'start_date': start_date,
        'end_date': end_date,
        'duration_months': eff_duration,
        'extension_months': ext_months,
        'sign_date': sign_date,
    }


def build_default_agreement_text(application, duration_months=6) -> str:
    """
    يبني النص الرسمي المعتمد لـ «اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي»
    وفق الصياغة الرسمية ذات البنود الثمانية لمجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي.
    """
    ctx = build_agreement_document_context(application, duration_months=duration_months)
    agr_date_str = ctx['agreement_date'].strftime('%Y / %m / %d')
    start_str = ctx['start_date'].strftime('%Y / %m / %d')
    end_str = ctx['end_date'].strftime('%Y / %m / %d')
    college_line = ctx['college_name'] or 'لا ينطبق (على مستوى المؤسسة)'
    dept_line = ctx['department_name'] or 'لا ينطبق'

    return (
        f"الجمهورية اليمنية\n"
        f"مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي\n"
        f"اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي\n"
        f"====================================================================\n"
        f"رقم الاتفاقية: ({ctx['agreement_number']})    |    تاريخ الاتفاقية: {agr_date_str}\n\n"
        f"أولاً: أطراف الاتفاقية\n"
        f"الطرف الأول: مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي\n"
        f"ويمثله في توقيع هذه الاتفاقية: {ctx['party1_rep_name']}\n"
        f"الصفة الوظيفية: {ctx['party1_rep_title']}\n\n"
        f"الطرف الثاني: مؤسسة التعليم العالي\n"
        f"اسم المؤسسة: {ctx['party2_inst_name']}\n"
        f"نوع المؤسسة: {ctx['party2_inst_type_label']}\n"
        f"ويمثلها: {ctx['party2_rep_name']}\n"
        f"الصفة الوظيفية: {ctx['party2_rep_title']}\n"
        f"العنوان: {ctx['party2_address']}\n\n"
        f"ثانياً: التمهيد\n"
        f"بناءً على طلب مؤسسة التعليم العالي المتعلق برغبتها في التقدم للحصول على الاعتماد الأكاديمي، "
        f"وبعد تحقق مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي من استيفاء المؤسسة لمتطلبات التأهل، "
        f"فقد اتفق الطرفان على توقيع هذه الاتفاقية لتقديم الدعم الفني اللازم لاستكمال إجراءات التقدم للاعتماد.\n"
        f"ويعد هذا التمهيد جزءاً لا يتجزأ من الاتفاقية.\n\n"
        f"ثالثاً: موضوع الاتفاقية\n"
        f"يتولى المجلس تقديم الدعم الفني للمؤسسة لمساعدتها على استكمال متطلبات التقدم للاعتماد:\n"
        f"- نوع الاعتماد: {ctx['accreditation_type_label']} ({application.get_track_display()})\n"
        f"- اسم المؤسسة أو البرنامج: {ctx['target_entity_name']}\n"
        f"- الكلية: {college_line}\n"
        f"- القسم العلمي: {dept_line}\n\n"
        f"رابعاً: مدة الاتفاقية\n"
        f"تبدأ الاتفاقية من تاريخ {start_str} وتنتهي بتاريخ {end_str} (لمدة {ctx['duration_months']} أشهر).\n"
        f"وتكون مدتها وفق المدة المعتمدة، من ستة إلى تسعة أشهر، ويجوز تمديدها لمدة لا تتجاوز ثلاثة أشهر "
        f"بناءً على مبررات مقبولة تقدمها المؤسسة.\n\n"
        f"خامساً: التزامات المجلس\n"
        f"1. تقديم الدعم الفني للمؤسسة وفق احتياجاتها ومتطلبات الاعتماد.\n"
        f"2. توضيح الأدلة والنماذج والمعايير المطلوبة.\n"
        f"3. متابعة تقدم المؤسسة في استكمال إجراءات التقدم للاعتماد.\n\n"
        f"سادساً: التزامات المؤسسة\n"
        f"1. توفير الوثائق والبيانات المطلوبة.\n"
        f"2. تنفيذ دراسة التقييم الذاتي وفق الأدلة والمعايير المعتمدة.\n"
        f"3. تجهيز الأدلة والشواهد اللازمة.\n"
        f"4. التعاون مع المجلس وتسهيل تقديم الدعم الفني.\n"
        f"5. سداد مستحقات لجان الاعتماد وفق السياسة المحددة من المجلس "
        f"(إجمالي الرسوم الآلية: {ctx['breakdown']['total_amount']:,.0f} ر.ي — 30% / 40% / 30%).\n\n"
        f"سابعاً: انتهاء الاتفاقية\n"
        f"تنتهي الاتفاقية بانتهاء المدة المحددة لها، وفي حال عدم تمكن المؤسسة من استكمال الإجراءات بعد انتهاء "
        f"المدة المحددة تعتبر الاتفاقية ملغاة، مع مراعاة أحكام التمديد المنصوص عليها فيها.\n\n"
        f"ثامناً: التوقيعات\n"
        f"الطرف الأول: مجلس الاعتماد الأكاديمي — الاسم: {ctx['party1_rep_name']} | الصفة: {ctx['party1_rep_title']}\n"
        f"الطرف الثاني: مؤسسة التعليم العالي — الاسم: {ctx['party2_rep_name']} | الصفة: {ctx['party2_rep_title']}\n"
    )


def enforce_agreement_expiry_if_elapsed(application, actor=None, request=None) -> bool:
    """
    ضابط دليل نظام جودة التعليم العالي (أبريل 2022م — ص56 — المرحلة أ):
    تُحدّد اتفاقية الدعم الفني للتأهل للاعتماد بين (6–9 أشهر) مع تمديد واحد فقط ≤ 3 أشهر؛
    وفي حال انقضاء المدة المحددة دون استكمال المؤسسة لإجراءات التقييم الذاتي وتقديمه للمجلس،
    تُعد الاتفاقية ملغاة تلقائياً وتنتقل حالة الطلب إلى (AGREEMENT_EXPIRED_CANCELLED).
    """
    agreement = getattr(application, 'agreement', None)
    if not agreement:
        return False

    pre_ssr_completion_statuses = {
        ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
        ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
        ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
    }
    if (
        agreement.status == AccreditationAgreement.AgreementStatus.FULLY_EXECUTED
        and agreement.is_expired_now
        and application.status in pre_ssr_completion_statuses
    ):
        with transaction.atomic():
            agreement.status = AccreditationAgreement.AgreementStatus.EXPIRED_CANCELLED
            agreement.save(update_fields=['status', 'updated_at'])

            application.status = ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED
            application.save(update_fields=['status', 'updated_at'])

            effective_actor = actor or application.applicant_user
            record_audit_log(
                user=effective_actor,
                action='AGREEMENT_AUTO_EXPIRED_CANCELLED',
                target_model='AccreditationAgreement',
                target_id=agreement.pk,
                details=(
                    f"إلغاء تلقائي لاتفاقية الدعم الفني ({agreement.agreement_number}) للطلب ({application.application_number}) "
                    f"لانقضاء مدتها النظامية بتاريخ ({agreement.expires_at}) دون استكمال إجراءات التقدم للاعتماد (دليل 2022م ص56)."
                ),
                request=request,
            )
            recipients = _dedupe(
                list(get_university_presidents_for_app(application))
                + list(get_quality_officers_for_app(application))
                + list(get_council_chairman_users())
                + list(get_dg_accreditation_users())
            )
            for rec in recipients:
                send_notification(
                    user=rec,
                    title=f"إلغاء تلقائي لاتفاقية التأهل للاعتماد ({agreement.agreement_number}) لانتهاء المدة",
                    message=(
                        f"انتهت المدة النظامية لاتفاقية الدعم الفني ({agreement.agreement_number}) بتاريخ ({agreement.expires_at}) "
                        f"دون استكمال إجراءات تقديم ملف التقييم الذاتي؛ وبموجب دليل أبريل 2022م (ص56) تُعد الاتفاقية لاغية."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )
        return True
    return False


@login_required
def caqa_phase1_console(request, pk):
    """
    الواجهة الموحدة للمرحلة الأولى (أ) من دورة الاعتماد الأكاديمي:
    الطلب والأهلية (الترخيص النهائي / القرار الوزاري الخاص) -> الدفعة الأولى (30%) ومطابقة المالية -> قرار رئيس المجلس -> اتفاقية الدعم الفني (6-9 أشهر).
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'applicant_user',
            'dean_endorsed_by', 'president_endorsed_by', 'chairman_initial_decision_by',
            'linked_license',
        ),
        pk=pk,
    )
    if not _can_view_phase1_console(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على مسار المرحلة الأولى لهذا الطلب.")

    breakdown = get_application_fee_breakdown(application)
    inst1_invoice = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
    ).order_by('-issued_at').first()
    agreement = getattr(application, 'agreement', None)
    # الإلغاء التلقائي للاتفاقية والطلب عند انقضاء مدتها النظامية (6–9 أشهر + التمديد الوحيد ≤3 أشهر — دليل أبريل 2022 ص56)
    terminal_statuses = {
        ApplicationStatus.CERTIFICATE_ISSUED,
        ApplicationStatus.FULL_ACCREDITATION,
        ApplicationStatus.CONDITIONAL_ACCREDITATION,
        ApplicationStatus.DENIED,
        ApplicationStatus.REJECTED,
        ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED,
        ApplicationStatus.INELIGIBLE_1Y_COOLDOWN,
    }
    enforce_agreement_expiry_if_elapsed(application, actor=request.user, request=request)
    agreement = getattr(application, 'agreement', None)

    default_agreement_text = agreement.agreement_text if agreement else build_default_agreement_text(application)

    user = request.user
    inst1_payable_statuses = {
        ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
        ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
        ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
        ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN,
        ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
    }
    can_chairman_refer_to_dg = (
        application.status == ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG
        and is_authorized_chairman(user)
    )
    can_dg_review_sign_app = (
        application.status == ApplicationStatus.PENDING_DG_APPLICATION_REVIEW
        and is_authorized_dg_accreditation(user)
    )
    can_chairman_final_sign_app = (
        application.status == ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN
        and application.dg_app_approved
        and is_authorized_chairman(user)
    )
    can_uni_upload_inst1 = (
        application.status in inst1_payable_statuses
        and not application.installment_1_cleared
        and bool(inst1_invoice)
        and inst1_invoice.status != Invoice.PaymentStatus.PAID
        and (is_authorized_quality_officer(user, application) or is_authorized_university_president(user, application) or user.is_superuser)
    )
    can_finance_verify_inst1 = (
        application.status in inst1_payable_statuses
        and not application.installment_1_cleared
        and bool(inst1_invoice)
        and inst1_invoice.status != Invoice.PaymentStatus.PAID
        and is_authorized_dg_finance(user)
    )
    can_chairman_initial_decide = (
        application.status == ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION
        and application.installment_1_cleared
        and is_authorized_chairman(user)
    )
    can_dg_acc_prepare_agreement = (
        application.status == ApplicationStatus.PENDING_AGREEMENT_PREPARATION
        and is_authorized_dg_accreditation(user)
    )
    can_chairman_dispatch_agreement = (
        application.status == ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH
        and bool(agreement)
        and is_authorized_chairman(user)
    )
    can_uni_review_agreement = (
        application.status == ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN
        and bool(agreement)
        and is_authorized_quality_officer(user, application)
    )
    can_president_sign_agreement = (
        application.status == ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN
        and bool(agreement)
        and (is_authorized_university_president(user, application) or user.is_superuser)
    )
    can_chairman_final_sign_agreement = (
        application.status == ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN
        and bool(agreement)
        and bool(agreement.president_signed_at)
        and is_authorized_chairman(user)
    )
    can_chairman_extend_agreement = (
        bool(agreement)
        and agreement.status == AccreditationAgreement.AgreementStatus.FULLY_EXECUTED
        and agreement.extension_months == 0
        and not agreement.is_expired_now
        and application.status not in terminal_statuses
        and is_authorized_chairman(user)
    )

    agreement_doc = build_agreement_document_context(application, agreement=agreement)

    context = {
        'app': application,
        'seven_letter_stepper': WorkflowEngine.get_seven_letter_stepper(application),
        'breakdown': breakdown,
        'inst1_invoice': inst1_invoice,
        'agreement': agreement,
        'agreement_doc': agreement_doc,
        'default_agreement_text': default_agreement_text,
        'can_chairman_refer_to_dg': can_chairman_refer_to_dg,
        'can_dg_review_sign_app': can_dg_review_sign_app,
        'can_chairman_final_sign_app': can_chairman_final_sign_app,
        'can_uni_upload_inst1': can_uni_upload_inst1,
        'can_finance_verify_inst1': can_finance_verify_inst1,
        'can_chairman_initial_decide': can_chairman_initial_decide,
        'can_dg_acc_prepare_agreement': can_dg_acc_prepare_agreement,
        'can_chairman_dispatch_agreement': can_chairman_dispatch_agreement,
        'can_uni_review_agreement': can_uni_review_agreement,
        'can_president_sign_agreement': can_president_sign_agreement,
        'can_chairman_final_sign_agreement': can_chairman_final_sign_agreement,
        'can_chairman_extend_agreement': can_chairman_extend_agreement,
    }
    return render(request, 'accreditation/caqa_phase1_console.html', context)


@login_required
def upload_installment_1_receipt(request, pk):
    """الجامعة ترفع إشعار وسند سداد الدفعة الأولى (30%) -> يُحال تلقائياً لمدير عام الشؤون المالية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: رفع سند سداد الدفعة الأولى مخصص لممثلي الجامعة المعنية.")

    inst1_payable_statuses = {
        ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
        ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
        ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
        ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN,
        ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
    }
    if application.status not in inst1_payable_statuses or application.installment_1_cleared:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار سداد الدفعة الأولى حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    payment_ref = request.POST.get('payment_reference', '').strip()
    proof_file = request.FILES.get('proof_of_payment')
    if not payment_ref:
        messages.error(request, "يرجى إدخال رقم وتاريخ إشعار التوريد البنكي للدفعة الأولى.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    with transaction.atomic():
        inv = issue_installment_invoice(application, Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
        inv.payment_reference = payment_ref
        if proof_file:
            inv.proof_of_payment = proof_file
        inv.save(update_fields=['payment_reference', 'proof_of_payment'])

        record_audit_log(
            user=request.user,
            action='INSTALLMENT_1_RECEIPT_UPLOADED',
            target_model='Invoice',
            target_id=inv.pk,
            details=(
                f"رفعت جامعة ({application.institution.name}) إشعار سداد الدفعة الأولى (30%) "
                f"بمبلغ ({inv.total_amount:,.0f} ر.ي) رقم مرجعي ({payment_ref}) للطلب ({application.application_number})."
            ),
            request=request,
        )

        # إحالة تلقائية لمدير عام الشؤون المالية للتحقق والمطابقة وإصدار سند الاستلام الإلكتروني
        for fin in get_dg_finance_users():
            send_notification(
                user=fin,
                title=f"إشعار سداد الدفعة الأولى (30%) — {application.application_number}",
                message=(
                    f"رفعت جامعة ({application.institution.name}) إشعار سداد الدفعة الأولى (30% - المحتسبة آلياً) "
                    f"بمبلغ ({inv.total_amount:,.0f} ر.ي) برقم مرجعي ({payment_ref}). "
                    f"يرجى المطابقة المالية وإصدار سند الاستلام الإلكتروني لتفعيل عرض الطلب على رئيس المجلس."
                ),
                url=f"/accreditation/{application.pk}/phase1/",
            )

    messages.success(request, f"تم رفع إشعار سداد الدفعة الأولى ({payment_ref}) وإحالته تلقائياً لمدير عام الشؤون المالية للمطابقة.")
    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def finance_verify_installment_1(request, pk):
    """
    مدير عام الشؤون المالية يتحقق من سداد الدفعة الأولى (30%) ويُصدر سند الاستلام الإلكتروني
    (دون أي تعديل يدوي على قيمة الرسم المحتسب آلياً) -> يُفعّل انتقال الطلب لرئيس المجلس.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_dg_finance(request.user):
        return HttpResponseForbidden("غير مصرح لك: التحقق المالي وإصدار سند الاستلام مخصص حصراً لمدير عام الشؤون المالية.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    inst1_payable_statuses = {
        ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
        ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
        ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
        ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN,
        ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
    }
    if application.status not in inst1_payable_statuses or application.installment_1_cleared:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار التحقق من الدفعة الأولى.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    inv = Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
    ).order_by('-issued_at').first()
    if not inv:
        messages.error(request, "لا توجد مطالبة للدفعة الأولى على هذا الطلب.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    decision = request.POST.get('finance_decision', 'CONFIRM').strip().upper()
    notes = request.POST.get('finance_notes', '').strip()

    if decision == 'REJECT':
        if not notes:
            messages.error(request, "يرجى توضيح سبب رفض/إعادة إشعار التوريد البنكي للجامعة.")
            return redirect('accreditation:caqa_phase1_console', pk=pk)
        inv.finance_notes = notes
        inv.payment_reference = ''
        inv.save(update_fields=['finance_notes', 'payment_reference'])
        for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
            send_notification(
                user=rec,
                title=f"إعادة إشعار سداد الدفعة الأولى للمراجعة — {application.application_number}",
                message=f"أعادت الإدارة المالية إشعار سداد الدفعة الأولى للسبب التالي: {notes}. يرجى إعادة رفع سند التوريد الصحيح.",
                url=f"/accreditation/{application.pk}/phase1/",
            )
        messages.warning(request, "تمت إعادة إشعار السداد للجامعة لتصحيح بيانات التوريد البنكي.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if not inv.payment_reference:
        messages.error(request, "لم تقم الجامعة بإدخال رقم إشعار التوريد البنكي بعد.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        with transaction.atomic():
            confirm_invoice_payment(inv, request.user, notes=notes or 'تمت المطابقة المالية للدفعة الأولى وإصدار سند الاستلام الإلكتروني.')
            application.refresh_from_db()
            if application.status == ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT:
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION,
                    user=request.user,
                    reason=f"تأكيد سداد الدفعة الأولى (30%) وإصدار سند الاستلام الإلكتروني ({inv.receipt_voucher_number})",
                    request=request,
                )

            record_audit_log(
                user=request.user,
                action='INSTALLMENT_1_CONFIRMED_RECEIPT_ISSUED',
                target_model='Invoice',
                target_id=inv.pk,
                details=(
                    f"أكد مدير عام الشؤون المالية سداد الدفعة الأولى (30%) بمبلغ ({inv.total_amount:,.0f} ر.ي) "
                    f"وأصدر سند الاستلام الإلكتروني ({inv.receipt_voucher_number}) للطلب ({application.application_number})."
                ),
                request=request,
            )

            # إشعار رئيس المجلس لاتخاذ القرار المبدئي (الطلب مقروناً بتأكيد السداد المالي)
            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"طلب اعتماد مستوفٍ للدفعة الأولى (30%) بانتظار قراركم — {application.application_number}",
                    message=(
                        f"ورد طلب اعتماد من جامعة ({application.institution.name}) في مسار ({application.get_track_display()})، "
                        f"وقد أكدت الشؤون المالية سداد الدفعة الأولى (30%) وإصدار سند الاستلام ({inv.receipt_voucher_number}). "
                        f"يرجى الاطلاع واتخاذ القرار المبدئي (قبول وتوقيع وإحالة لمدير عام الاعتماد، أو رفض مع السبب)."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )

            # إشعار الجامعة بسند الاستلام الإلكتروني
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"صدور سند الاستلام الإلكتروني للدفعة الأولى — {inv.receipt_voucher_number}",
                    message=(
                        f"تم التحقق المالي من سداد الدفعة الأولى (30%) بمبلغ ({inv.total_amount:,.0f} ر.ي) "
                        f"وإصدار سند الاستلام الإلكتروني رقم ({inv.receipt_voucher_number})، وتم تفعيل عرض الطلب على رئيس المجلس."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )

        messages.success(
            request,
            f"تم تأكيد سداد الدفعة الأولى وإصدار سند الاستلام ({inv.receipt_voucher_number}) وتفعيل انتقال الطلب إلى رئيس المجلس."
        )
    except ValidationError as e:
        messages.error(request, f"تعذر تأكيد الدفعة الأولى: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def chairman_refer_application_to_dg(request, pk):
    """
    الخطوة المنظّمة (1): يصل تقرير طلب الاعتماد إلى رئيس المجلس أولاً،
    فيقوم رئيس المجلس بإحالته رسمياً إلى مدير عام الاعتماد والتراخيص للفحص والموافقة والتوقيع.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إحالة طلب الاعتماد الوارد من الجامعة مخصصة حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution', 'program'), pk=pk)
    if application.status != ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار إحالة رئيس المجلس إلى مدير عام الاعتماد حالياً.")
        return redirect('accreditation:application_report', pk=pk)

    notes = request.POST.get('chairman_referral_notes', '').strip()
    try:
        with transaction.atomic():
            now = timezone.now()
            application.chairman_referred_to_dg_by = request.user
            application.chairman_referred_to_dg_at = now
            application.chairman_referral_notes = notes or 'يُحال إلى مدير عام الاعتماد والتراخيص للفحص والتدقيق والموافقة والتوقيع والرفع.'
            application.save(update_fields=[
                'chairman_referred_to_dg_by', 'chairman_referred_to_dg_at', 'chairman_referral_notes', 'updated_at',
            ])
            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_DG_APPLICATION_REVIEW,
                user=request.user,
                reason=f"إحالة رئيس المجلس لطلب الاعتماد ({application.application_number}) إلى مدير عام الاعتماد والتراخيص للفحص والتوقيع",
                request=request,
            )
            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"إحالة طلب اعتماد من رئيس المجلس للفحص والموافقة والتوقيع — {application.application_number}",
                    message=(
                        f"أحال رئيس المجلس طلب الاعتماد رقم ({application.application_number}) لجامعة ({application.institution.name}) "
                        f"إليكم لفحص التقرير والملاحق واتخاذ قرار الموافقة والتوقيع عليه ثم رفعه للتوقيع النهائي."
                    ),
                    url=f"/accreditation/{application.pk}/report/",
                )
            record_audit_log(
                user=request.user,
                action='CHAIRMAN_REFERRED_APP_TO_DG',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=f"إحالة رئيس المجلس للطلب ({application.application_number}) إلى مدير عام الاعتماد والتراخيص: {application.chairman_referral_notes}",
                request=request,
            )
        messages.success(request, f"تمت إحالة طلب الاعتماد ({application.application_number}) بنجاح إلى مدير عام الاعتماد والتراخيص للفحص والموافقة والتوقيع.")
    except ValidationError as e:
        messages.error(request, f"تعذر إحالة الطلب: {e.message}")

    next_url = request.POST.get('next', '').strip()
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('accreditation:application_report', pk=pk)


@login_required
def dg_accreditation_review_and_sign_app(request, pk):
    """
    الخطوة المنظّمة (2): مدير عام الاعتماد والتراخيص يفحص تقرير طلب الاعتماد والبروفايل/الجداول التمهيدية والملاحق،
    وتكون بيده صلاحية قبول وتوقيع الطلب (ثم رفعه لرئيس المجلس للتوقيع النهائي) أو رفضه وإرجاعه للجامعة.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: فحص والموافقة والتوقيع على تقرير طلب الاعتماد مخصص حصراً لمدير عام الاعتماد والتراخيص.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution', 'program'), pk=pk)
    if application.status != ApplicationStatus.PENDING_DG_APPLICATION_REVIEW:
        messages.warning(request, "هذا الطلب ليس في مرحلة الفحص والموافقة والتوقيع لدى مدير عام الاعتماد حالياً.")
        return redirect('accreditation:application_report', pk=pk)

    decision = request.POST.get('dg_decision', '').strip().upper()
    notes = request.POST.get('dg_review_notes', '').strip()
    if decision not in ('APPROVE', 'REJECT'):
        messages.error(request, "يرجى تحديد قرار صحيح (الموافقة والتوقيع على الطلب | أو الرفض وإعادة للجامعة).")
        return redirect('accreditation:application_report', pk=pk)

    if decision == 'REJECT' and not notes:
        messages.error(request, "يجب توضيح أسباب وملاحظات الرفض أو النواقص لإرسالها للجامعة.")
        return redirect('accreditation:application_report', pk=pk)

    if decision == 'APPROVE' and not request.POST.get('confirm_dg_signature'):
        messages.error(request, "يرجى تأكيد التوقيع الإلكتروني لمدير عام الاعتماد والتراخيص على تقرير الطلب.")
        return redirect('accreditation:application_report', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            application.reviewed_by = request.user
            application.reviewed_at = now
            application.dg_verified_signatures = True
            application.dg_app_review_notes = notes

            if decision == 'APPROVE':
                application.dg_app_approved = True
                application.dg_app_signed_by = request.user
                application.dg_app_signed_at = now
                application.council_approval_notes = notes or 'تم فحص التقرير واستيفاء شروط الأهلية والملاحق، أوافق وأوقّع على الطلب ويُرفع لرئيس المجلس للتوقيع النهائي.'
                application.save(update_fields=[
                    'reviewed_by', 'reviewed_at', 'dg_verified_signatures',
                    'dg_app_approved', 'dg_app_signed_by', 'dg_app_signed_at',
                    'dg_app_review_notes', 'council_approval_notes', 'updated_at',
                ])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN,
                    user=request.user,
                    reason="موافقة وتوقيع مدير عام الاعتماد والتراخيص على تقرير الطلب ورفعه لرئيس المجلس للتوقيع النهائي",
                    request=request,
                )
                for chair in get_council_chairman_users():
                    send_notification(
                        user=chair,
                        title=f"طلب اعتماد موافَق وموقّع من مدير عام الاعتماد — بانتظار توقيعكم النهائي ({application.application_number})",
                        message=(
                            f"أتمّ مدير عام الاعتماد والتراخيص فحص تقرير طلب الاعتماد ({application.application_number}) "
                            f"لجامعة ({application.institution.name}) ووافق ووقّع عليه. يرجى الاعتماد والتوقيع النهائي لفتح مرحلة الاتفاقية والدفعة الأولى (30%)."
                        ),
                        url=f"/accreditation/{application.pk}/report/",
                    )
                messages.success(request, f"تمت الموافقة والتوقيع على طلب الاعتماد ({application.application_number}) ورفعه إلى رئيس المجلس للتوقيع النهائي.")
            else:
                application.dg_app_approved = False
                application.rejection_reason = notes
                application.save(update_fields=[
                    'reviewed_by', 'reviewed_at', 'dg_app_approved',
                    'dg_app_review_notes', 'rejection_reason', 'updated_at',
                ])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.REJECTED,
                    user=request.user,
                    reason=f"رفض/إعادة الطلب من مدير عام الاعتماد والتراخيص: {notes}",
                    request=request,
                )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"إعادة/رفض طلب الاعتماد لاستكمال النواقص — {application.application_number}",
                        message=f"أعاد مدير عام الاعتماد والتراخيص طلب الاعتماد رقم ({application.application_number}) للسبب التالي: {notes}",
                        url=f"/accreditation/{application.pk}/report/",
                    )
                messages.warning(request, "تم رفض وإعادة الطلب إلى الجامعة مع توضيح الأسباب والنواقص.")

            record_audit_log(
                user=request.user,
                action=f'DG_APP_REVIEW_{decision}',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=f"قرار مدير عام الاعتماد ({decision}) على تقرير الطلب ({application.application_number}): {notes}",
                request=request,
            )
    except ValidationError as e:
        messages.error(request, f"تعذر تنفيذ القرار: {e.message}")

    next_url = request.POST.get('next', '').strip()
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('accreditation:application_report', pk=pk)


@login_required
def chairman_final_sign_application(request, pk):
    """
    الخطوة المنظّمة (3): التوقيع والاعتماد النهائي لرئيس المجلس على تقرير الطلب (بعد موافقة وتوقيع مدير عام الاعتماد)
    -> ينتقل الطلب إلى مرحلة إعداد اتفاقية الدعم الفني والاستشاري وتُصدر مطالبة الدفعة الأولى (30%) آلياً وفق البند (5) من الاتفاقية!
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: التوقيع النهائي على طلب الاعتماد مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution', 'program'), pk=pk)
    if application.status != ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار التوقيع النهائي لرئيس المجلس على الطلب حالياً.")
        return redirect('accreditation:application_report', pk=pk)

    decision = request.POST.get('chairman_decision', 'APPROVE').strip().upper()
    notes = request.POST.get('chairman_notes', '').strip()

    if decision == 'REJECT':
        if not notes:
            messages.error(request, "يرجى ذكر سبب الرفض أو الملاحظات لإرسالها للجامعة.")
            return redirect('accreditation:application_report', pk=pk)
        try:
            with transaction.atomic():
                now = timezone.now()
                application.chairman_initial_decision_by = request.user
                application.chairman_initial_decision_at = now
                application.chairman_initial_notes = notes
                application.rejection_reason = notes
                application.save(update_fields=[
                    'chairman_initial_decision_by', 'chairman_initial_decision_at',
                    'chairman_initial_notes', 'rejection_reason', 'updated_at',
                ])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.REJECTED,
                    user=request.user,
                    reason=f"رفض الطلب من رئيس المجلس: {notes}",
                    request=request,
                )
            messages.warning(request, "تم رفض الطلب وإعادته للجامعة مع الملاحظات.")
        except ValidationError as e:
            messages.error(request, f"تعذر تنفيذ الرفض: {e.message}")
        return redirect('accreditation:application_report', pk=pk)

    if not request.POST.get('confirm_chairman_app_signature'):
        messages.error(request, "يرجى تأكيد التوقيع النهائي لرئيس المجلس على طلب الاعتماد.")
        return redirect('accreditation:application_report', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            application.chairman_initial_decision_by = request.user
            application.chairman_initial_decision_at = now
            application.chairman_initial_notes = notes or 'معتمد وموقّع نهائياً من رئيس المجلس — يُفعّل إعداد اتفاقية الدعم الفني والدفعة الأولى (30%).'
            application.save(update_fields=[
                'chairman_initial_decision_by', 'chairman_initial_decision_at',
                'chairman_initial_notes', 'updated_at',
            ])

            # إصدار مطالبة الدفعة الأولى الآلية (30%) عند مرحلة الاتفاقية وفق البند (5) من اتفاقية الـ PDF
            inst1_invoice = issue_installment_invoice(
                application,
                Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
            )

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
                user=request.user,
                reason=(
                    f"التوقيع النهائي لرئيس المجلس على الطلب بعد موافقة مدير عام الاعتماد، "
                    f"وتفعيل إعداد الاتفاقية ومطالبة الدفعة الأولى (30%) ({inst1_invoice.invoice_number})"
                ),
                request=request,
            )

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"وقّع رئيس المجلس الطلب نهائياً — إعداد اتفاقية الدعم الفني ({application.application_number})",
                    message=(
                        f"اعتمد ووقّع رئيس المجلس نهائياً على طلب الاعتماد ({application.application_number}) "
                        f"لجامعة ({application.institution.name}). يرجى إعداد اتفاقية الدعم الفني والاستشاري "
                        f"(من القالب الرسمي أو برفع ملف الاتفاقية من جهازك) وإرسالها لرئيس المجلس."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"اعتماد طلب الاعتماد وصدور مطالبة الدفعة الأولى (30%) — {inst1_invoice.invoice_number}",
                    message=(
                        f"تم اعتماد وتوقيع طلبكم ({application.application_number}) من مدير عام الاعتماد ورئيس المجلس بنجاح. "
                        f"صدرت مطالبة الدفعة الأولى (30%) بمبلغ ({inst1_invoice.total_amount:,.0f} ر.ي) للسداد عند توقيع الاتفاقية."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )
            record_audit_log(
                user=request.user,
                action='CHAIRMAN_FINAL_SIGNED_APP',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=(
                    f"التوقيع النهائي لرئيس المجلس على الطلب ({application.application_number}) "
                    f"وإصدار مطالبة الدفعة الأولى ({inst1_invoice.invoice_number}) وفتح مرحلة إعداد الاتفاقية."
                ),
                request=request,
            )
        messages.success(
            request,
            f"تم التوقيع والاعتماد النهائي على الطلب ({application.application_number}) بنجاح، "
            f"وأصدر النظام آلياً مطالبة الدفعة الأولى (30%) وفتح مرحلة إعداد اتفاقية الدعم الفني لمدير عام الاعتماد."
        )
    except ValidationError as e:
        messages.error(request, f"تعذر إتمام التوقيع النهائي: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def application_upload_eligibility_attachment(request, pk):
    """يتيح لمسؤول الجودة رفع ملاحق إضافية لشروط الأهلية على تقرير الطلب في المرحلة الأولى."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (is_authorized_quality_officer(request.user, application) or is_authorized_university_president(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك برفع ملاحق على هذا الطلب.")

    from .stage1_profile_helpers import save_eligibility_attachments_from_request
    added = save_eligibility_attachments_from_request(request, application, user=request.user)
    if added > 0:
        messages.success(request, f"تم رفع وإرفاق ({added}) ملحق/وثيقة إضافية بنجاح في تقرير طلب الاعتماد.")
    else:
        messages.warning(request, "لم يتم تحديد أي ملف لرفعه.")
    return redirect('accreditation:application_report', pk=pk)


@login_required
def chairman_initial_decision(request, pk):
    """
    الخطوة 3 من المرحلة الأولى: قرار رئيس المجلس المبدئي (مقروناً بتأكيد سداد الدفعة الأولى):
    - قبول: توقيع الطلب وإحالته إلى مدير عام الاعتماد والترخيص لإعداد الاتفاقية.
    - رفض: رفض الطلب وإرجاعه للجامعة مع توضيح السبب والملاحظات.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: اتخاذ القرار المبدئي على طلب الاعتماد مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION:
        messages.warning(request, "هذا الطلب ليس في مرحلة انتظار قرار رئيس المجلس المبدئي حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    decision = request.POST.get('chairman_decision', '').strip().upper()
    notes = request.POST.get('chairman_notes', '').strip()

    if decision not in ('APPROVE', 'REJECT'):
        messages.error(request, "يرجى اختيار قرار صحيح (القبول والإحالة | أو الرفض).")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if decision == 'REJECT' and not notes:
        messages.error(request, "يجب توضيح سبب وملاحظات رفض الطلب لإرسالها للجامعة.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            application.chairman_initial_decision_by = request.user
            application.chairman_initial_decision_at = now
            application.chairman_initial_notes = notes
            application.reviewed_by = request.user
            application.reviewed_at = now

            if decision == 'APPROVE':
                application.council_approval_notes = notes or 'تمت موافقة رئيس المجلس المبدئية والإحالة لإعداد اتفاقية التقييم والاعتماد.'
                application.save(update_fields=[
                    'chairman_initial_decision_by', 'chairman_initial_decision_at', 'chairman_initial_notes',
                    'reviewed_by', 'reviewed_at', 'council_approval_notes', 'updated_at',
                ])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
                    user=request.user,
                    reason="قبول وتوقيع رئيس المجلس المبدئي وإحالة الطلب إلى مدير عام الاعتماد والترخيص لإعداد الاتفاقية",
                    request=request,
                )
                for dg in get_dg_accreditation_users():
                    send_notification(
                        user=dg,
                        title=f"تكليف بإعداد اتفاقية التقييم والاعتماد — {application.application_number}",
                        message=(
                            f"وافق رئيس المجلس مبدئياً ووقّع طلب الاعتماد رقم ({application.application_number}) "
                            f"لجامعة ({application.institution.name}) وأحاله إليكم لإعداد «اتفاقية التقييم والاعتماد» "
                            f"وفق النموذج المعتمد وإعادتها لرئيس المجلس."
                        ),
                        url=f"/accreditation/{application.pk}/phase1/",
                    )
                messages.success(request, "تم قبول وتوقيع الطلب مبدئياً وإحالته إلى مدير عام الاعتماد والترخيص لإعداد الاتفاقية.")
            else:
                application.rejection_reason = notes
                application.save(update_fields=[
                    'chairman_initial_decision_by', 'chairman_initial_decision_at', 'chairman_initial_notes',
                    'reviewed_by', 'reviewed_at', 'rejection_reason', 'updated_at',
                ])
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.REJECTED,
                    user=request.user,
                    reason=f"رفض الطلب مبدئياً من رئيس المجلس: {notes}",
                    request=request,
                )
                for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                    send_notification(
                        user=rec,
                        title=f"قرار رئيس المجلس برفض طلب الاعتماد — {application.application_number}",
                        message=f"تمت إعادة ورفض طلب الاعتماد رقم ({application.application_number}) من رئيس المجلس. السبب والملاحظات: {notes}",
                        url=f"/accreditation/{application.pk}/phase1/",
                    )
                messages.warning(request, "تم رفض الطلب وإعادته إلى الجامعة مع توضيح السبب والملاحظات.")

            record_audit_log(
                user=request.user,
                action=f'CHAIRMAN_INITIAL_{decision}',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=f"قرار رئيس المجلس المبدئي ({decision}) على الطلب ({application.application_number}): {notes}",
                request=request,
            )
    except ValidationError as e:
        messages.error(request, f"تعذر تنفيذ القرار: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def dg_accreditation_prepare_agreement(request, pk):
    """الخطوة 4أ: مدير عام الاعتماد والترخيص يُعدّ اتفاقية التقييم والاعتماد ويعيدها إلى رئيس المجلس."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_dg_accreditation(request.user):
        return HttpResponseForbidden("غير مصرح لك: إعداد اتفاقية التقييم والاعتماد مخصص حصراً لمدير عام الاعتماد والترخيص.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.PENDING_AGREEMENT_PREPARATION:
        messages.warning(request, "هذا الطلب ليس في مرحلة إعداد اتفاقية التقييم والاعتماد حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    # مدة الاتفاقية النظامية وفق دليل أبريل 2022 (ص56): من 6 إلى 9 أشهر
    try:
        duration_months = int(request.POST.get('duration_months', 9))
    except (ValueError, TypeError):
        duration_months = 9
    if duration_months < 6 or duration_months > 9:
        messages.error(request, "يجب أن تكون مدة اتفاقية الاعتماد بين 6 و9 أشهر وفق دليل نظام الجودة والاعتماد الأكاديمي (ص56).")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    agreement_source = request.POST.get('agreement_source', AccreditationAgreement.AgreementSource.TEMPLATE).strip().upper()
    if agreement_source not in (
        AccreditationAgreement.AgreementSource.TEMPLATE,
        AccreditationAgreement.AgreementSource.UPLOADED,
    ):
        agreement_source = AccreditationAgreement.AgreementSource.TEMPLATE

    uploaded_file = request.FILES.get('uploaded_agreement_file')
    existing_agr = getattr(application, 'agreement', None)
    if agreement_source == AccreditationAgreement.AgreementSource.UPLOADED and not uploaded_file and not (existing_agr and existing_agr.has_uploaded_file):
        messages.error(request, "عند اختيار «رفع اتفاقية من الجهاز» يجب اختيار ملف الاتفاقية (PDF / Word / صورة) من جهازك.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    hijri_date_label = request.POST.get('hijri_date_label', '').strip()[:120]
    covered_programs_label = request.POST.get('covered_programs_label', '').strip()[:500]
    total_fee_words_ar = request.POST.get('total_fee_words_ar', '').strip()[:255]
    agreement_text = request.POST.get('agreement_text', '').strip() or build_default_agreement_text(application, duration_months=duration_months)

    try:
        with transaction.atomic():
            now = timezone.now()
            agr, created = AccreditationAgreement.objects.get_or_create(
                application=application,
                defaults={
                    'agreement_number': f"CAQA-AGR-{now.year}-{application.pk:04d}",
                    'agreement_text': agreement_text,
                    'duration_months': duration_months,
                    'agreement_source': agreement_source,
                    'hijri_date_label': hijri_date_label,
                    'covered_programs_label': covered_programs_label,
                    'total_fee_words_ar': total_fee_words_ar,
                    'status': AccreditationAgreement.AgreementStatus.SENT_TO_CHAIRMAN,
                    'prepared_by': request.user,
                    'prepared_at': now,
                },
            )
            if uploaded_file:
                agr.uploaded_agreement_file = uploaded_file
            if not created:
                agr.agreement_text = agreement_text
                agr.duration_months = duration_months
                agr.agreement_source = agreement_source
                agr.hijri_date_label = hijri_date_label
                agr.covered_programs_label = covered_programs_label
                agr.total_fee_words_ar = total_fee_words_ar
                agr.status = AccreditationAgreement.AgreementStatus.SENT_TO_CHAIRMAN
                agr.prepared_by = request.user
                agr.prepared_at = now
                agr.save()
            elif uploaded_file:
                agr.save(update_fields=['uploaded_agreement_file'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
                user=request.user,
                reason=f"إعداد اتفاقية التقييم والاعتماد ({agr.agreement_number}) وإرسالها إلى رئيس المجلس",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"اتفاقية التقييم والاعتماد جاهزة للإرسال للجامعة — {agr.agreement_number}",
                    message=(
                        f"أعدّ مدير عام الاعتماد والترخيص اتفاقية التقييم والاعتماد رقم ({agr.agreement_number}) "
                        f"لجامعة ({application.institution.name}) وأعادها إليكم لمراجعتها وإرسالها للجامعة."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )

            record_audit_log(
                user=request.user,
                action='AGREEMENT_PREPARED_SENT_CHAIRMAN',
                target_model='AccreditationAgreement',
                target_id=agr.pk,
                details=f"أعدّ مدير عام الاعتماد الاتفاقية ({agr.agreement_number}) وأعادها لرئيس المجلس.",
                request=request,
            )
        messages.success(request, f"تم إعداد اتفاقية التقييم والاعتماد ({agr.agreement_number}) وإعادتها إلى رئيس المجلس.")
    except ValidationError as e:
        messages.error(request, f"تعذر حفظ وإرسال الاتفاقية: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def chairman_dispatch_agreement_to_university(request, pk):
    """الخطوة 4ب: رئيس المجلس يرسل الاتفاقية إلى الجامعة (رئيس الجامعة ومسؤول الجودة) للمراجعة والتدقيق والتوقيع."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إرسال الاتفاقية للجامعة مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    agr = getattr(application, 'agreement', None)
    if application.status != ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH or not agr:
        messages.warning(request, "لا توجد اتفاقية جاهزة للإرسال إلى الجامعة حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        with transaction.atomic():
            agr.status = AccreditationAgreement.AgreementStatus.SENT_TO_UNIVERSITY
            agr.chairman_sent_at = timezone.now()
            agr.save(update_fields=['status', 'chairman_sent_at', 'updated_at'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN,
                user=request.user,
                reason=f"إرسال رئيس المجلس للاتفاقية ({agr.agreement_number}) إلى الجامعة للمراجعة وتوقيع رئيس الجامعة",
                request=request,
            )

            recipients = _dedupe(
                list(get_university_presidents_for_app(application))
                + list(get_quality_officers_for_app(application))
            )
            for rec in recipients:
                send_notification(
                    user=rec,
                    title=f"وصول اتفاقية التقييم والاعتماد للمراجعة والتوقيع — {agr.agreement_number}",
                    message=(
                        f"أرسل رئيس مجلس الاعتماد الأكاديمي اتفاقية التقييم والاعتماد رقم ({agr.agreement_number}) "
                        f"للطلب ({application.application_number}). يرجى مراجعتها وتدقيقها وتوقيع رئيس الجامعة وإعادتها لرئيس المجلس."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )

            record_audit_log(
                user=request.user,
                action='AGREEMENT_DISPATCHED_TO_UNIVERSITY',
                target_model='AccreditationAgreement',
                target_id=agr.pk,
                details=f"أرسل رئيس المجلس الاتفاقية ({agr.agreement_number}) إلى جامعة ({application.institution.name}).",
                request=request,
            )
        messages.success(request, f"تم إرسال الاتفاقية ({agr.agreement_number}) إلى رئيس الجامعة ومسؤول الجودة للمراجعة والتوقيع.")
    except ValidationError as e:
        messages.error(request, f"تعذر إرسال الاتفاقية: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def university_review_or_sign_agreement(request, pk):
    """
    الخطوة 4ج:
    - مسؤول الجودة بالجامعة: يسجّل ملاحظات المراجعة والتدقيق الفني للاتفاقية.
    - رئيس الجامعة: يوقّع الاتفاقية رسمياً ويعيد إرسالها إلى رئيس المجلس للتوقيع النهائي.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    action = request.POST.get('uni_action', 'SIGN').strip().upper()
    notes = request.POST.get('uni_review_notes', '').strip()

    # فرض التحقق من الصلاحية أولاً قبل التحقق من الحالة (فصل صلاحيات صارم)
    if action == 'REVIEW_NOTE':
        if not (is_authorized_quality_officer(request.user, application) or is_authorized_university_president(request.user, application) or request.user.is_superuser):
            return HttpResponseForbidden("غير مصرح لك بتسجيل ملاحظات مراجعة الجامعة.")
    else:
        if not (is_authorized_university_president(request.user, application) or request.user.is_superuser):
            return HttpResponseForbidden("غير مصرح لك: توقيع اتفاقية التقييم والاعتماد مخصص حصراً لرئيس الجامعة.")

    agr = getattr(application, 'agreement', None)
    if application.status != ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN or not agr:
        messages.warning(request, "الاتفاقية ليست في مرحلة مراجعة وتوقيع الجامعة حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if action == 'REVIEW_NOTE':
        agr.uni_reviewed_by = request.user
        agr.uni_review_notes = notes or 'تمت المراجعة والتدقيق من مسؤول الجودة بالجامعة — جاهزة لتوقيع رئيس الجامعة.'
        agr.save(update_fields=['uni_reviewed_by', 'uni_review_notes', 'updated_at'])
        for pres in get_university_presidents_for_app(application):
            send_notification(
                user=pres,
                title=f"اكتمال تدقيق اتفاقية الاعتماد — بانتظار توقيع رئيس الجامعة ({agr.agreement_number})",
                message=f"أتمّ مسؤول الجودة تدقيق اتفاقية التقييم والاعتماد ({agr.agreement_number}) للطلب ({application.application_number}). يرجى التوقيع وإعادتها لرئيس المجلس.",
                url=f"/accreditation/{application.pk}/phase1/",
            )
        messages.success(request, "تم تسجيل تدقيق ومراجعة الاتفاقية وإشعار رئيس الجامعة للتوقيع.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    # توقيع رئيس الجامعة

    if not request.POST.get('confirm_agreement_signature'):
        messages.error(request, "يرجى تأكيد إقرار التوقيع الإلكتروني لرئيس الجامعة على بنود الاتفاقية.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        with transaction.atomic():
            if notes:
                agr.uni_review_notes = notes
            agr.president_signed_by = request.user
            agr.president_signed_at = timezone.now()
            agr.status = AccreditationAgreement.AgreementStatus.SIGNED_BY_UNIVERSITY
            agr.save(update_fields=['uni_review_notes', 'president_signed_by', 'president_signed_at', 'status', 'updated_at'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
                user=request.user,
                reason=f"توقيع رئيس الجامعة على اتفاقية التقييم والاعتماد ({agr.agreement_number}) وإعادتها إلى رئيس المجلس",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"وقّع رئيس الجامعة الاتفاقية — بانتظار توقيعكم النهائي ({agr.agreement_number})",
                    message=(
                        f"وقّع رئيس جامعة ({application.institution.name}) اتفاقية التقييم والاعتماد رقم ({agr.agreement_number}) "
                        f"وأعادها إليكم للتوقيع النهائي وبدء مراحل دورة التقييم الذاتي."
                    ),
                    url=f"/accreditation/{application.pk}/phase1/",
                )

            record_audit_log(
                user=request.user,
                action='AGREEMENT_SIGNED_BY_PRESIDENT',
                target_model='AccreditationAgreement',
                target_id=agr.pk,
                details=f"وقّع رئيس جامعة ({application.institution.name}) الاتفاقية ({agr.agreement_number}) وأعادها لرئيس المجلس.",
                request=request,
            )
        messages.success(request, f"تم توقيع الاتفاقية ({agr.agreement_number}) بنجاح وإعادتها إلى رئيس المجلس للتوقيع النهائي.")
    except ValidationError as e:
        messages.error(request, f"تعذر توقيع الاتفاقية: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def chairman_final_sign_agreement(request, pk):
    """
    الخطوة 4د: التوقيع النهائي لرئيس المجلس على الاتفاقية -> تصبح نافذة من الطرفين
    وتفتح رسمياً المرحلة الثانية (إعداد التقييم الذاتي والشواهد + الدعم الفني الاختياري).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: التوقيع النهائي على اتفاقية الاعتماد مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    agr = getattr(application, 'agreement', None)
    if application.status != ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN or not agr or not agr.president_signed_at:
        messages.warning(request, "لا توجد اتفاقية موقّعة من رئيس الجامعة وجاهزة للتوقيع النهائي حالياً.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if not request.POST.get('confirm_chairman_final_signature'):
        messages.error(request, "يرجى تأكيد التوقيع النهائي لرئيس المجلس لإبرام الاتفاقية وبدء دورة التقييم.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if not application.installment_1_cleared:
        messages.error(
            request,
            "حظر مالي (البند 5 من الاتفاقية): لا يمكن إتمام التوقيع النهائي لرئيس المجلس على الاتفاقية قبل سداد الدفعة الأولى (30%) ومطابقتها وإصدار سند الاستلام من الشؤون المالية."
        )
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        with transaction.atomic():
            now = timezone.now()
            duration_months = max(6, min(9, agr.duration_months or 6))
            agr.chairman_signed_by = request.user
            agr.chairman_signed_at = now
            agr.duration_months = duration_months
            agr.expires_at = timezone.localdate() + timedelta(days=30 * duration_months)
            agr.status = AccreditationAgreement.AgreementStatus.FULLY_EXECUTED
            agr.save(update_fields=['chairman_signed_by', 'chairman_signed_at', 'duration_months', 'expires_at', 'status', 'updated_at'])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
                user=request.user,
                reason=f"التوقيع النهائي لرئيس المجلس على الاتفاقية ({agr.agreement_number}) وبدء المرحلة الثانية (التقييم الذاتي والشواهد)",
                request=request,
            )

            # تهيئة سجل التقييم الذاتي تلقائياً لبدء العمل فوراً
            SelfStudyReport.objects.get_or_create(
                application=application,
                defaults={
                    'executive_summary': 'تم إبرام اتفاقية التقييم والاعتماد وجارٍ إعداد تقرير التقييم الذاتي وتجميع الشواهد.',
                    'internal_committee_names': f"مسؤول الجودة: {application.applicant_user.get_full_name() or application.applicant_user.username}",
                },
            )

            # إشعار الجامعة + مدير عام الاعتماد + الأمين العام
            uni_recs = _dedupe(
                list(get_university_presidents_for_app(application))
                + list(get_quality_officers_for_app(application))
            )
            for rec in uni_recs:
                send_notification(
                    user=rec,
                    title=f"نفاذ اتفاقية الاعتماد ({agr.agreement_number}) وبدء مرحلة التقييم الذاتي",
                    message=(
                        f"وقّع رئيس مجلس الاعتماد الأكاديمي نهائياً على اتفاقية التقييم والاعتماد ({agr.agreement_number}) "
                        f"للطلب ({application.application_number}). يمكن لمسؤول الجودة الآن مباشرة إعداد التقييم الذاتي والشواهد "
                        f"(أو طلب الدعم الفني الاختياري عند الحاجة)."
                    ),
                    url=f"/accreditation/{application.pk}/phase2/",
                )
            for staff in _dedupe(list(get_dg_accreditation_users()) + list(get_secretary_general_users())):
                send_notification(
                    user=staff,
                    title=f"إبرام اتفاقية الاعتماد ({agr.agreement_number}) — {application.institution.name}",
                    message=f"اكتمل التوقيع النهائي على اتفاقية التقييم والاعتماد ({agr.agreement_number}) ودخل الطلب مرحلة إعداد التقييم الذاتي.",
                    url=f"/accreditation/{application.pk}/phase1/",
                )

            record_audit_log(
                user=request.user,
                action='AGREEMENT_FULLY_EXECUTED',
                target_model='AccreditationAgreement',
                target_id=agr.pk,
                details=f"وقّع رئيس المجلس نهائياً على الاتفاقية ({agr.agreement_number}) وفتح مرحلة التقييم الذاتي للطلب ({application.application_number}).",
                request=request,
            )
        messages.success(
            request,
            f"تم التوقيع النهائي على الاتفاقية ({agr.agreement_number}) بنجاح وبدأت رسمياً المرحلة الثانية (التقييم الذاتي والشواهد)."
        )
    except ValidationError as e:
        messages.error(request, f"تعذر إتمام التوقيع النهائي: {e.message}")

    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def chairman_extend_agreement(request, pk):
    """
    تمديد اتفاقية التقييم والاعتماد لمرة واحدة فقط بحد أقصى 3 أشهر بمبرر مقبول (دليل أبريل 2022 ص56).
    عند انقضاء المدة دون استكمال تصبح الاتفاقية لاغية تلقائياً.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: تمديد اتفاقية التقييم والاعتماد مخصص حصراً لرئيس المجلس.")

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    agr = getattr(application, 'agreement', None)
    if not agr or agr.status != AccreditationAgreement.AgreementStatus.FULLY_EXECUTED:
        messages.error(request, "لا توجد اتفاقية نافذة قابلة للتمديد لهذا الطلب.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if agr.is_expired_now:
        enforce_agreement_expiry_if_elapsed(application, actor=request.user, request=request)
        messages.error(request, "انتهت مدة الاتفاقية النظامية وأصبحت لاغية تلقائياً وفق دليل أبريل 2022 (ص56).")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    if agr.extension_months and agr.extension_months > 0:
        messages.error(request, "حظر نظامي (ص56): تم منح التمديد الوحيد المسموح به مسبقاً؛ لا يجوز تمديد الاتفاقية أكثر من مرة واحدة.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    try:
        ext_months = int(request.POST.get('extension_months', 3))
    except (ValueError, TypeError):
        ext_months = 0
    reason = request.POST.get('extension_reason', '').strip()

    if ext_months < 1 or ext_months > 3:
        messages.error(request, "مدة التمديد المسموح بها نظامياً من 1 إلى 3 أشهر كحد أقصى لمرة واحدة (ص56).")
        return redirect('accreditation:caqa_phase1_console', pk=pk)
    if not reason:
        messages.error(request, "يجب تدوين المبررات المقبولة لاعتماد تمديد الاتفاقية.")
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    with transaction.atomic():
        base_expiry = agr.expires_at or (timezone.localdate() + timedelta(days=30 * (agr.duration_months or 6)))
        agr.extension_months = ext_months
        agr.extension_reason = reason
        agr.extended_at = timezone.now()
        agr.expires_at = base_expiry + timedelta(days=30 * ext_months)
        agr.save(update_fields=['extension_months', 'extension_reason', 'extended_at', 'expires_at', 'updated_at'])

        recipients = _dedupe(
            list(get_university_presidents_for_app(application))
            + list(get_quality_officers_for_app(application))
            + list(get_dg_accreditation_users())
            + list(get_secretary_general_users())
        )
        for rec in recipients:
            send_notification(
                user=rec,
                title=f"تمديد اتفاقية الاعتماد ({agr.agreement_number}) لمدة ({ext_months}) أشهر",
                message=(
                    f"اعتمد رئيس المجلس التمديد الوحيد لاتفاقية التقييم والاعتماد ({agr.agreement_number}) "
                    f"لمدة ({ext_months}) أشهر حتى تاريخ ({agr.expires_at}). المبرر: {reason}"
                ),
                url=f"/accreditation/{application.pk}/phase1/",
            )
        record_audit_log(
            user=request.user,
            action='AGREEMENT_EXTENDED_ONCE',
            target_model='AccreditationAgreement',
            target_id=agr.pk,
            details=f"تمديد الاتفاقية ({agr.agreement_number}) لمرة واحدة لمدة ({ext_months}) أشهر حتى ({agr.expires_at}). السبب: {reason}",
            request=request,
        )

    messages.success(request, f"تم اعتماد التمديد الوحيد للاتفاقية لمدة ({ext_months}) أشهر حتى تاريخ ({agr.expires_at}).")
    return redirect('accreditation:caqa_phase1_console', pk=pk)


@login_required
def phase1_agreement_document(request, pk):
    """
    صفحة الوثيقة الرسمية المنسّقة والقابلة للطباعة والحفظ لـ
    «اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي» (A4 / PDF / Word .doc / HTML).
    """
    from django.http import HttpResponse
    from django.template.loader import render_to_string

    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'program__department',
            'applicant_user', 'president_endorsed_by', 'chairman_initial_decision_by',
        ),
        pk=pk,
    )
    if not _can_view_phase1_console(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على أو طباعة اتفاقية هذا الطلب.")

    agreement = getattr(application, 'agreement', None)
    ctx = build_agreement_document_context(application, agreement=agreement)
    download_fmt = request.GET.get('download', '').strip().lower()
    ctx['is_download_mode'] = download_fmt in ('doc', 'html')
    ctx['is_word_export'] = (download_fmt == 'doc')

    if download_fmt == 'doc':
        html_str = render_to_string('accreditation/agreement_official_document.html', ctx, request=request)
        resp = HttpResponse(html_str.encode('utf-8-sig'), content_type='application/msword; charset=utf-8')
        filename = f"{ctx['agreement_number']}.doc"
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp

    if download_fmt == 'html':
        html_str = render_to_string('accreditation/agreement_official_document.html', ctx, request=request)
        resp = HttpResponse(html_str.encode('utf-8'), content_type='text/html; charset=utf-8')
        filename = f"{ctx['agreement_number']}.html"
        resp['Content-Disposition'] = f'attachment; filename="{filename}"'
        return resp

    return render(request, 'accreditation/agreement_official_document.html', ctx)


@login_required
def phase1_agreement_save_library(request, pk):
    """
    حفظ نسخة رسمية من الاتفاقية مباشرةً في «مكتبتي الخاصة» (UserDocument) للمستخدم الحالي للأرشفة والطباعة لاحقاً.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    from django.core.files.base import ContentFile
    from django.template.loader import render_to_string
    from django.urls import reverse
    from apps.accounts.models import UserDocument

    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'program__department',
            'president_endorsed_by', 'chairman_initial_decision_by',
        ),
        pk=pk,
    )
    if not _can_view_phase1_console(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بحفظ اتفاقية هذا الطلب.")

    agreement = getattr(application, 'agreement', None)
    ctx = build_agreement_document_context(application, agreement=agreement)
    ctx['is_download_mode'] = True
    ctx['is_word_export'] = True
    html_str = render_to_string('accreditation/agreement_official_document.html', ctx, request=request)
    raw_bytes = html_str.encode('utf-8-sig')

    doc_title = f"اتفاقية التأهل للاعتماد ({ctx['agreement_number']}) — {application.institution.name}"
    doc_url = reverse('accreditation:phase1_agreement_document', args=[application.pk])
    doc = UserDocument.objects.create(
        owner=request.user,
        title=doc_title[:255],
        description=(
            f"نسخة رسمية محفوظة من اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي "
            f"رقم ({ctx['agreement_number']}) للطلب ({application.application_number})."
        ),
        doc_type='OFFICIAL_LETTER',
        system_source_url=doc_url,
        file_size_bytes=len(raw_bytes),
    )
    doc.file.save(f"{ctx['agreement_number']}.doc", ContentFile(raw_bytes), save=True)

    record_audit_log(
        user=request.user,
        action='AGREEMENT_SAVED_TO_LIBRARY',
        target_model='UserDocument',
        target_id=doc.pk,
        details=f"حفظ نسخة من الاتفاقية ({ctx['agreement_number']}) في مكتبة المستخدم ({request.user.username}).",
        request=request,
    )
    messages.success(
        request,
        f"تم حفظ نسخة رسمية من الاتفاقية ({ctx['agreement_number']}) في «مكتبتي الخاصة» بنجاح."
    )
    next_url = request.POST.get('next', '').strip()
    if next_url and next_url.startswith('/'):
        return redirect(next_url)
    return redirect('accreditation:phase1_agreement_document', pk=pk)
