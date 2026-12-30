"""
مسار المرحلة الثانية المحدّث لدورة الاعتماد الأكاديمي (مجلس الاعتماد الأكاديمي اليمني):
==================================================================================
1. مساحة عمل موحّدة لإعداد التقييم الذاتي مع إدراج وربط كل شاهد مباشرةً ضمن قائمة إعداد التقييم الذاتي
   والاحتفاظ به في الملف نفسه.
2. مسار الدعم الفني (اختياري):
   - طلب رسمي من مسؤول الجودة بالجامعة -> إصدار رسم ثابت منفصل آلياً من اللائحة المالية الوطنية.
   - سداد الجامعة ورفع إشعار التوريد -> تحقق مدير عام الشؤون المالية وإصدار سند الاستلام الإلكتروني.
   - إبرام اتفاقية الدعم الفني وتشكيل فريق الدعم الفني (برئاسة رئيس المجلس أو أحد أعضاء المجلس + خبراء المجلس)
     مع تفعيل جدار تضارب المصالح الصارم (حظر مشاركة أي عضو دعم فني في فريق التقييم الخارجي لنفس الطلب).
   - توثيق أنشطة الدعم الفني (نزولات ميدانية، ورش تدريبية، استشارات وتوجيه فني) وإصدار تقرير الختام.
3. التسليم الرسمي لملف التقييم الذاتي والشواهد إلى رئيس المجلس -> إحالته إلى مدير عام الاعتماد والترخيص
   لبدء المرحلة الثالثة (الفحص الأولي للجاهزية وتشكيل فريق التقييم الخارجي).
"""
import hashlib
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
    get_active_technical_support_fee_schedule,
    issue_installment_invoice,
    confirm_invoice_payment,
)
from apps.standards.models import (
    AcademicSector,
    AccreditationTrackType,
    StandardIndicator,
    StandardRequiredEvidence,
)
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    SelfStudyIndicatorResponse,
    SelfStudyEvidenceChecklistItem,
    EvidenceDocument,
    ReadinessVerificationCommittee,
    TechnicalSupportEngagement,
    TechnicalSupportMember,
    TechnicalSupportActivity,
)
from .readiness_2024_service import get_eligible_readiness_committee_users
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
from .caqa_phase1_views import (
    _dedupe,
    is_authorized_chairman,
    get_council_chairman_users,
    get_secretary_general_users,
    enforce_agreement_expiry_if_elapsed,
)


def _can_view_phase2(user, application):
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
        User.Roles.DG_FINANCE_ADMIN,
        User.Roles.ADMIN,
    ]:
        return True
    if (
        is_authorized_quality_officer(user, application)
        or is_authorized_university_president(user, application)
        or is_authorized_college_dean(user, application)
    ):
        return True
    # أعضاء فريق الدعم الفني المعيّنون لهذا الطلب
    if TechnicalSupportEngagement.objects.filter(application=application, team_chair=user).exists():
        return True
    if TechnicalSupportMember.objects.filter(engagement__application=application, user=user).exists():
        return True
    # أعضاء لجنة التحقق من الجاهزية (المرحلة ب) المشكّلة من رئيس المجلس
    readiness_comm = getattr(application, 'readiness_verification_committee', None)
    if readiness_comm and readiness_comm.is_member(user):
        return True
    # أعضاء فريق المراجعة المكتبية الأولية (المرحلة ت) ومنسّق المجلس
    if user.id not in TechnicalSupportEngagement.get_conflicted_user_ids(application):
        prelim_team = getattr(application, 'preliminary_desk_team', None)
        if prelim_team and prelim_team.is_member(user):
            return True
        if application.council_coordinator_id == user.id or (prelim_team and prelim_team.council_coordinator_id == user.id):
            return True
        from .phase2_views import is_assigned_team_member, has_clean_coi, is_dossier_dispatched
        if is_assigned_team_member(user, application) and has_clean_coi(user, application) and is_dossier_dispatched(application):
            return True
    return False


def _is_tech_support_team_actor(user, engagement):
    """فصل صلاحيات صارم: يقتصر توثيق أنشطة الدعم الفني على رئيس المجلس أو رئيس وأعضاء فريق الدعم الفني المكلّفين فقط."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.role == User.Roles.COUNCIL_CHAIRMAN:
        return True
    if engagement.team_chair_id == user.id:
        return True
    return engagement.members.filter(user=user).exists()


def build_default_tech_support_agreement_text(engagement) -> str:
    app = engagement.application
    today = timezone.localdate().strftime('%Y-%m-%d')
    fee_amt = engagement.fee_invoice.total_amount if engagement.fee_invoice else 0
    return (
        f"اتفاقية الدعم الفني والتأهيل للاعتماد الأكاديمي\n"
        f"مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي — الجمهورية اليمنية\n"
        f"التاريخ: {today} | رقم ملف الدعم الفني: {engagement.engagement_number} | رقم الطلب: {app.application_number}\n\n"
        f"الطرف الأول: مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي.\n"
        f"الطرف الثاني: {app.institution.name}.\n\n"
        f"أولاً: نطاق الدعم الفني (مسار تأهيلي واستشاري اختياري مسبق):\n"
        f"- النزولات الميدانية التشخيصية للاطلاع على الواقع الفعلي وفحص الملفات والوثائق ومدى جاهزيتها.\n"
        f"- الورش التدريبية لكوادر الجامعة ومركز التطوير وضمان الجودة والأقسام الأكاديمية حول إعداد التقييم الذاتي وتوثيق الشواهد.\n"
        f"- الاستشارات والتوجيه الفني لقيادة الجامعة وعمداء الكليات ورؤساء الأقسام لتدارك أي نواقص قبل التسليم النهائي.\n\n"
        f"ثانياً: الرسم المالي الثابت:\n"
        f"- رسم ثابت منفصل وفق اللائحة المالية الوطنية بمبلغ ({fee_amt:,.0f} ر.ي) مسدد ومطابق مالياً.\n\n"
        f"ثالثاً: ضمان الحياد وتضارب المصالح (COI Firewall):\n"
        f"- يُحظر تلقائياً على رئيس وأعضاء فريق الدعم الفني المشاركة في فريق التقييم الخارجي المحايد لنفس الطلب/الدورة.\n"
    )


@login_required
def caqa_phase2_workspace(request, pk):
    """
    الواجهة الموحّدة للمرحلة الثانية:
    إعداد التقييم الذاتي + إدراج وربط الشواهد مباشرة ضمن كل مؤشر في نفس الملف +
    ملخص ورابط مسار الدعم الفني الاختياري + التسليم الرسمي لرئيس المجلس وإحالته لمدير عام الاعتماد.
    """
    application = get_object_or_404(
        AccreditationApplication.objects.select_related(
            'institution', 'college', 'program__college', 'standard_version', 'agreement'
        ),
        pk=pk,
    )
    if not _can_view_phase2(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على مساحة عمل المرحلة الثانية لهذا الطلب.")

    enforce_agreement_expiry_if_elapsed(application, actor=request.user, request=request)

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={
            'executive_summary': 'جارٍ إعداد تقرير التقييم الذاتي وربط الشواهد والأدلة.',
            'internal_committee_names': f"مسؤول الجودة: {application.applicant_user.get_full_name() or application.applicant_user.username}",
        },
    )

    categories = application.get_applicable_categories()
    responses_map = {
        r.indicator_id: r
        for r in SelfStudyIndicatorResponse.objects.filter(report=ssr)
    }
    evidences_by_ind = {}
    for ev in EvidenceDocument.objects.filter(application=application).select_related('indicator').order_by('-uploaded_at'):
        evidences_by_ind.setdefault(ev.indicator_id, []).append(ev)

    # قائمة تحقق الشواهد المرجعية الرسمية (299 شاهداً مرقماً للمؤسسي / 187 للبرامجي)
    checklist_map = {
        c.required_evidence_id: c
        for c in SelfStudyEvidenceChecklistItem.objects.filter(application=application).select_related('required_evidence', 'verified_by')
    }
    prog_sector = AcademicSector.GENERAL
    if application.program_id and getattr(application.program, 'academic_sector', None):
        prog_sector = application.program.academic_sector

    structured_categories = []
    total_indicators = 0
    answered_indicators = 0
    indicators_with_evidence = 0
    checklist_total = 0
    checklist_available_count = 0

    for cat in categories:
        ind_rows = []
        for ind in cat.indicators.all().order_by('order', 'code'):
            total_indicators += 1
            resp = responses_map.get(ind.id)
            evs = evidences_by_ind.get(ind.id, [])
            if resp:
                answered_indicators += 1
            if evs:
                indicators_with_evidence += 1
            ind_rows.append({
                'indicator': ind,
                'response': resp,
                'evidences': evs,
            })

        req_ev_qs = cat.required_evidences.filter(is_active=True).order_by('order', 'code')
        req_ev_rows = []
        for rev in req_ev_qs:
            if (
                application.track == AccreditationTrackType.PROGRAMMATIC
                and rev.applicable_sector != AcademicSector.GENERAL
                and prog_sector != AcademicSector.GENERAL
                and rev.applicable_sector != prog_sector
            ):
                continue
            item = checklist_map.get(rev.id)
            checklist_total += 1
            if item and item.availability == SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE:
                checklist_available_count += 1
            req_ev_rows.append({
                'required': rev,
                'item': item,
            })

        structured_categories.append({
            'category': cat,
            'rows': ind_rows,
            'required_evidences': req_ev_rows,
            'required_available_count': sum(
                1 for r in req_ev_rows
                if r['item'] and r['item'].availability == SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE
            ),
        })

    # احتساب إحصائية هيئة التدريس التلقائية للمسار البرامجي (الجدول 4.1)
    prelim = ssr.preliminary_data or {}
    faculty_list = prelim.get('faculty_members') or []
    phd_full = sum(1 for f in faculty_list if f.get('qualification') == 'دكتوراه' and f.get('appointment_type') == 'أساسي')
    phd_part = sum(1 for f in faculty_list if f.get('qualification') == 'دكتوراه' and f.get('appointment_type') != 'أساسي')
    msc_full = sum(1 for f in faculty_list if f.get('qualification') == 'ماجستير' and f.get('appointment_type') == 'أساسي')
    msc_part = sum(1 for f in faculty_list if f.get('qualification') == 'ماجستير' and f.get('appointment_type') != 'أساسي')
    faculty_stats = {
        'total': len(faculty_list),
        'phd_full': phd_full,
        'phd_part': phd_part,
        'msc_full': msc_full,
        'msc_part': msc_part,
        'msc_to_phd_pct': round((msc_full / phd_full) * 100, 1) if phd_full else 0.0,
    }

    engagements = TechnicalSupportEngagement.objects.filter(
        application=application
    ).select_related('fee_invoice', 'team_chair', 'requested_by').prefetch_related('members__user', 'activities')
    active_engagement = engagements.exclude(status=TechnicalSupportEngagement.EngagementStatus.CANCELLED).first()
    ts_fee_schedule = get_active_technical_support_fee_schedule(application.track)

    user = request.user
    is_qo = is_authorized_quality_officer(user, application)
    editable_statuses = [
        ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
        ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
        ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
        ApplicationStatus.PRELIMINARY_REPORT_ISSUED,
    ]
    can_edit_ssr = (is_qo or user.is_superuser) and (not ssr.is_locked) and (application.status in editable_statuses)
    can_submit_ssr_to_chairman = (
        (is_qo or user.is_superuser)
        and (not ssr.is_locked)
        and application.status in [
            ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
            ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
        ]
    )
    can_chairman_refer_ssr = (
        is_authorized_chairman(user)
        and application.status == ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN
    )

    from .internal_qa_bridge import build_internal_qa_snapshot
    internal_qa_snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )

    context = {
        'app': application,
        'seven_letter_stepper': WorkflowEngine.get_seven_letter_stepper(application),
        'ssr': ssr,
        'is_institutional_track': application.track == AccreditationTrackType.INSTITUTIONAL,
        'internal_qa_snapshot': internal_qa_snapshot,
        'structured_categories': structured_categories,
        'total_indicators': total_indicators,
        'answered_indicators': answered_indicators,
        'indicators_with_evidence': indicators_with_evidence,
        'total_evidences': EvidenceDocument.objects.filter(application=application).count(),
        'checklist_total': checklist_total,
        'checklist_available_count': checklist_available_count,
        'compliance_choices': SelfStudyIndicatorResponse.ComplianceLevel.choices,
        'likert_choices': SelfStudyIndicatorResponse.InstitutionalLikertRating.choices,
        'availability_choices': SelfStudyEvidenceChecklistItem.AvailabilityStatus.choices,
        'preliminary_data': prelim,
        'faculty_stats': faculty_stats,
        'active_engagement': active_engagement,
        'ts_fee_schedule': ts_fee_schedule,
        'can_edit_ssr': can_edit_ssr,
        'can_submit_ssr_to_chairman': can_submit_ssr_to_chairman,
        'can_chairman_refer_ssr': can_chairman_refer_ssr,
        'readiness_committee': getattr(application, 'readiness_verification_committee', None),
        'eligible_readiness_committee_users': (
            get_eligible_readiness_committee_users(application) if can_chairman_refer_ssr else []
        ),
        'conflicted_ts_ids': TechnicalSupportEngagement.get_conflicted_user_ids(application),
    }
    return render(request, 'accreditation/caqa_phase2_workspace.html', context)


@login_required
def phase2_sync_internal_qa_evidences(request, pk):
    """
    زر الاعتماد السريع في المرحلة الثانية:
    يسحب مخرجات نظام ضمان الجودة الداخلي للجامعة (ملف المركز ذي الوحدات الـ 5 + مصفوفة PILOs ص41 +
    جدول خطة التحسين الـ 7 أعمدة ص51) ويدرجها تلقائياً كشواهد متوفرة وموثّقة في قائمة الشواهد المرجعية للطلب.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'program', 'standard_version'),
        pk=pk,
    )
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: اعتماد وإدراج مخرجات الجودة الداخلية كشواهد مخصص لمسؤول الجودة بالجامعة.")

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={'executive_summary': '', 'internal_committee_names': ''},
    )
    if ssr.is_locked and not request.user.is_superuser:
        return HttpResponseForbidden("ملف التقييم الذاتي والشواهد مغلق حالياً بعد التسليم الرسمي.")

    from .internal_qa_bridge import sync_internal_qa_to_application_evidences
    result = sync_internal_qa_to_application_evidences(application, request.user, request=request)
    if result['synced_count'] > 0:
        messages.success(request, result['message'])
    else:
        messages.warning(request, result['message'])
    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


@login_required
def phase2_save_indicator_and_evidence(request, pk):
    """
    حفظ تقييم مؤشر وإدراج/ربط شاهد ودليل ثبوتي مباشرةً داخل نفس مساحة إعداد التقييم الذاتي.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: إعداد التقييم الذاتي وإرفاق الشواهد مخصص لمسؤول الجودة بالجامعة.")

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={'executive_summary': '', 'internal_committee_names': ''},
    )
    if ssr.is_locked and not request.user.is_superuser:
        return HttpResponseForbidden("ملف التقييم الذاتي والشواهد مغلق حالياً بعد التسليم الرسمي.")

    action_type = request.POST.get('action_type', 'SAVE_INDICATOR').strip().upper()

    with transaction.atomic():
        if application.status == ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION:
            try:
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
                    user=request.user,
                    reason="بدء إعداد التقييم الذاتي وتجميع وربط الشواهد المباشرة",
                    request=request,
                )
            except ValidationError:
                application.status = ApplicationStatus.SELF_EVALUATION_IN_PROGRESS
                application.save(update_fields=['status', 'updated_at'])

        if action_type == 'SAVE_SUMMARY':
            ssr.executive_summary = request.POST.get('executive_summary', ssr.executive_summary)
            ssr.historical_background = request.POST.get('historical_background', ssr.historical_background)
            ssr.internal_committee_names = request.POST.get('internal_committee_names', ssr.internal_committee_names)
            ssr.methodology = request.POST.get('methodology', ssr.methodology)
            ssr.strengths_overview = request.POST.get('strengths_overview', ssr.strengths_overview)
            ssr.weaknesses_and_challenges = request.POST.get('weaknesses_and_challenges', ssr.weaknesses_and_challenges)
            ssr.save()
            messages.success(request, "تم حفظ البيانات العامة والملخص التنفيذي لتقرير التقييم الذاتي.")
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)

        indicator_id = request.POST.get('indicator_id', '').strip()
        if not indicator_id.isdigit():
            messages.error(request, "يرجى تحديد مؤشر صحيح.")
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)

        indicator = get_object_or_404(StandardIndicator, pk=int(indicator_id))

        # 1. حفظ تقييم المؤشر (المقياس الخماسي 1–5 للمؤسسي / الثلاثي للبرامجي)
        compliance = request.POST.get('compliance_level', '').strip()
        likert_raw = request.POST.get('institutional_likert_rating', '').strip()
        likert_val = int(likert_raw) if likert_raw.isdigit() and int(likert_raw) in (1, 2, 3, 4, 5) else None

        if compliance or likert_val is not None:
            defaults = {
                'justification': request.POST.get('justification', '').strip(),
                'strengths': request.POST.get('strengths', '').strip(),
                'gaps_and_weaknesses': request.POST.get('gaps_and_weaknesses', '').strip(),
                'corrective_actions': request.POST.get('corrective_actions', '').strip(),
            }
            if likert_val is not None:
                defaults['institutional_likert_rating'] = likert_val
            if compliance:
                defaults['compliance_level'] = compliance
            SelfStudyIndicatorResponse.objects.update_or_create(
                report=ssr,
                indicator=indicator,
                defaults=defaults,
            )

        # 2. إدراج وربط الشاهد مباشرةً بالمؤشر داخل نفس الملف إن أُدخل عنوان أو ملف
        ev_title = request.POST.get('evidence_title', '').strip()
        ev_file = request.FILES.get('evidence_file')
        ev_url = request.POST.get('evidence_url', '').strip()
        ev_desc = request.POST.get('evidence_description', '').strip()

        if ev_title or ev_file or ev_url:
            if not ev_title:
                ev_title = (ev_file.name if ev_file else f"شاهد مرتبط بالمؤشر {indicator.code}")
            sha_hex = ''
            size_bytes = 0
            mime = ''
            if ev_file:
                size_bytes = ev_file.size
                mime = getattr(ev_file, 'content_type', '') or ''
                hasher = hashlib.sha256()
                for chunk in ev_file.chunks():
                    hasher.update(chunk)
                sha_hex = hasher.hexdigest()
                ev_file.seek(0)

            ev_count = EvidenceDocument.objects.filter(application=application, indicator=indicator).count() + 1
            ev_doc = EvidenceDocument.objects.create(
                application=application,
                indicator=indicator,
                code=f"EV-{indicator.code}-{ev_count:02d}",
                title=ev_title,
                description=ev_desc,
                document_file=ev_file,
                sha256_hash=sha_hex,
                file_size_bytes=size_bytes,
                mime_type=mime,
                external_url=ev_url,
            )
            record_audit_log(
                user=request.user,
                action='SSR_INLINE_EVIDENCE_ATTACHED',
                target_model='EvidenceDocument',
                target_id=ev_doc.pk,
                details=f"إدراج وربط الشاهد ({ev_doc.code}: {ev_doc.title}) مباشرةً ضمن المؤشر ({indicator.code}) في ملف التقييم الذاتي.",
                request=request,
            )
            messages.success(request, f"تم حفظ المؤشر ({indicator.code}) وربط الشاهد ({ev_doc.code}) مباشرةً في ملف التقييم الذاتي.")
        else:
            messages.success(request, f"تم حفظ تقييم المؤشر ({indicator.code}) بنجاح.")

    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


@login_required
def phase2_submit_ssr_to_chairman(request, pk):
    """
    الخطوة 3 من المرحلة الثانية:
    مسؤول الجودة بالجامعة يسلّم ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: التسليم الرسمي لملف التقييم الذاتي والشواهد مخصص لمسؤول الجودة بالجامعة.")

    if enforce_agreement_expiry_if_elapsed(application, actor=request.user, request=request) or application.status == ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED:
        messages.error(
            request,
            "تعذر تسليم ملف التقييم الذاتي: انتهت المدة النظامية لاتفاقية الدعم الفني (6–9 أشهر + التمديد الوحيد ≤ 3 أشهر) "
            "وأصبحت الاتفاقية ملغاة تلقائياً وفق دليل أبريل 2022م (ص56)."
        )
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={'executive_summary': '', 'internal_committee_names': ''},
    )
    if ssr.is_locked:
        messages.warning(request, "ملف التقييم الذاتي والشواهد مسلّم ومغلق مسبقاً.")
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    # منع التسليم إذا كان مسار الدعم الفني الاختياري لا يزال جارياً ولم يُغلق بعد
    unfinished_ts = TechnicalSupportEngagement.objects.filter(
        application=application,
        status__in=[
            TechnicalSupportEngagement.EngagementStatus.REQUESTED,
            TechnicalSupportEngagement.EngagementStatus.FEE_PENDING,
            TechnicalSupportEngagement.EngagementStatus.AGREEMENT_SIGNED,
            TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS,
        ],
    ).first()
    if unfinished_ts:
        messages.error(
            request,
            f"يوجد مسار دعم فني نشط ({unfinished_ts.engagement_number} — {unfinished_ts.get_status_display()}) "
            "يجب إكماله وإغلاقه أولاً قبل التسليم الرسمي لملف التقييم الذاتي والشواهد."
        )
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    has_ev = EvidenceDocument.objects.filter(application=application).exists()
    has_resp = SelfStudyIndicatorResponse.objects.filter(report=ssr).exists()
    if not (has_ev or has_resp):
        messages.error(request, "يجب تعبئة مؤشر واحد على الأقل أو ربط شاهد ثبوتي واحد قبل التسليم الرسمي لرئيس المجلس.")
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    try:
        with transaction.atomic():
            if 'hard_copies_5_delivered_confirmed' in request.POST:
                ssr.hard_copies_5_delivered_confirmed = bool(request.POST.get('hard_copies_5_delivered_confirmed'))
            if 'electronic_copy_delivered_confirmed' in request.POST:
                ssr.electronic_copy_delivered_confirmed = bool(request.POST.get('electronic_copy_delivered_confirmed'))
            if request.POST.get('president_data_accuracy_letter', '').strip():
                ssr.president_data_accuracy_letter = request.POST.get('president_data_accuracy_letter', '').strip()
            if request.FILES.get('president_accuracy_letter_file'):
                ssr.president_accuracy_letter_file = request.FILES.get('president_accuracy_letter_file')
            ssr.ssr_submitted_at = timezone.now()
            ssr.is_locked = True
            ssr.save(update_fields=[
                'hard_copies_5_delivered_confirmed',
                'electronic_copy_delivered_confirmed',
                'president_data_accuracy_letter',
                'president_accuracy_letter_file',
                'ssr_submitted_at',
                'is_locked',
                'updated_at',
            ])

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
                user=request.user,
                reason="التسليم الرسمي لملف التقييم الذاتي والشواهد (5 نسخ ورقية + إلكترونية + خطاب صحة البيانات) إلى رئيس المجلس",
                request=request,
            )

            for chair in get_council_chairman_users():
                send_notification(
                    user=chair,
                    title=f"استلام ملف التقييم الذاتي والشواهد — {application.application_number}",
                    message=(
                        f"سلّم مسؤول الجودة في جامعة ({application.institution.name}) ملف التقييم الذاتي والشواهد رسمياً "
                        f"للطلب ({application.application_number}). يرجى الاطلاع وإحالة الملف إلى مدير عام الاعتماد والترخيص "
                        f"لإجراء الفحص الأولي للجاهزية."
                    ),
                    url=f"/accreditation/{application.pk}/phase2/",
                )

            record_audit_log(
                user=request.user,
                action='SSR_SUBMITTED_TO_CHAIRMAN',
                target_model='SelfStudyReport',
                target_id=ssr.pk,
                details=f"تسليم ملف التقييم الذاتي والشواهد رسمياً للطلب ({application.application_number}) إلى رئيس المجلس.",
                request=request,
            )
        messages.success(request, "تم تسليم ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس بنجاح.")
    except ValidationError as e:
        messages.error(request, f"تعذر تسليم الملف: {e.message}")

    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


@login_required
def phase2_chairman_refer_ssr_to_dg_accreditation(request, pk):
    """
    الخطوة 3ب من المرحلة الثانية (ب — دليل 2022م ص58):
    رئيس المجلس يحيل ملف التقييم الذاتي والشواهد إلى «لجنة التحقق من الجاهزية» (ReadinessVerificationCommittee)
    التي يشكّلها رئيس المجلس حصراً (مع جدار COI Firewall وفصل تام عن مدير عام الاعتماد والترخيص)
    وتفعيل عداد الـ 30 يوماً النظامي.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إحالة ملف التقييم الذاتي وتشكيل لجنة التحقق من الجاهزية مخصصان حصراً لرئيس المجلس."
        )

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if application.status != ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN:
        messages.warning(request, "ملف التقييم الذاتي ليس في حالة انتظار إحالة رئيس المجلس حالياً.")
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    referral_notes = request.POST.get('referral_notes', '').strip()
    chair_id = request.POST.get('readiness_chair_user_id', '').strip()
    member_ids = request.POST.getlist('readiness_member_user_ids')

    conflicted_ts_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    chair_user = None
    valid_members = []

    if chair_id:
        if not chair_id.isdigit():
            messages.error(request, "يرجى اختيار رئيس صحيح للجنة التحقق من الجاهزية.")
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)
        chair_user = get_object_or_404(User, pk=int(chair_id))
        if chair_user.role == User.Roles.DG_ACCREDITATION:
            messages.error(
                request,
                "فصل صلاحيات صارم (المرحلة ب): لا يجوز تعيين مدير عام الاعتماد والترخيص في لجنة التحقق من الجاهزية."
            )
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)
        if chair_user.id in conflicted_ts_ids:
            messages.error(
                request,
                f"حظر تضارب المصالح (COI Firewall): ({chair_user.get_full_name() or chair_user.username}) شارك في فريق الدعم الفني لهذا الطلب."
            )
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)
        if chair_user.institution_id and chair_user.institution_id == application.institution_id:
            messages.error(
                request,
                f"حظر تضارب المصالح: ({chair_user.get_full_name() or chair_user.username}) من منسوبي نفس الجامعة المتقدمة."
            )
            return redirect('accreditation:caqa_phase2_workspace', pk=pk)

        for mid in member_ids:
            if not mid.isdigit() or int(mid) == chair_user.id:
                continue
            m_user = User.objects.filter(pk=int(mid), is_active=True).first()
            if not m_user:
                continue
            if m_user.role == User.Roles.DG_ACCREDITATION:
                messages.error(
                    request,
                    "فصل صلاحيات صارم (المرحلة ب): لا يجوز إشراك مدير عام الاعتماد والترخيص في عضوية لجنة التحقق من الجاهزية."
                )
                return redirect('accreditation:caqa_phase2_workspace', pk=pk)
            if m_user.id in conflicted_ts_ids:
                messages.error(
                    request,
                    f"حظر تضارب المصالح (COI Firewall): ({m_user.get_full_name() or m_user.username}) شارك في فريق الدعم الفني لهذا الطلب."
                )
                return redirect('accreditation:caqa_phase2_workspace', pk=pk)
            if m_user.institution_id and m_user.institution_id == application.institution_id:
                messages.error(
                    request,
                    f"حظر تضارب المصالح: ({m_user.get_full_name() or m_user.username}) من منسوبي نفس الجامعة المتقدمة."
                )
                return redirect('accreditation:caqa_phase2_workspace', pk=pk)
            valid_members.append(m_user)

    try:
        with transaction.atomic():
            due_date = timezone.localdate() + timedelta(days=30)
            committee = None
            if chair_user:
                committee, _ = ReadinessVerificationCommittee.objects.update_or_create(
                    application=application,
                    defaults={
                        'formed_by': request.user,
                        'chair_user': chair_user,
                        'due_date': due_date,
                        'formation_notes': referral_notes,
                    },
                )
                committee.members.set(valid_members)

            WorkflowEngine.execute_transition(
                application=application,
                target_status=ApplicationStatus.INITIAL_READINESS_CHECK,
                user=request.user,
                reason=referral_notes or "إحالة رئيس المجلس لملف التقييم الذاتي والشواهد إلى لجنة التحقق من الجاهزية (المرحلة ب — ≤ 30 يوماً)",
                request=request,
            )

            if committee:
                for member in committee.get_all_users():
                    send_notification(
                        user=member,
                        title=f"تكليف في لجنة التحقق من الجاهزية (المرحلة ب — ≤ 30ي) — {application.application_number}",
                        message=(
                            f"كلّفكم رئيس المجلس ضمن «لجنة التحقق من الجاهزية» لملف ({application.institution.name}) "
                            f"للطلب ({application.application_number}) بمهلة نظامية حتى ({due_date}). "
                            f"يرجى تعبئة استمارة التحقق الميداني والمكتبي (نموذج أكتوبر 2024م) ورفع التوصية لرئيس المجلس."
                        ),
                        url=f"/accreditation/{application.pk}/phase3/readiness-form/",
                    )

            for dg in get_dg_accreditation_users():
                send_notification(
                    user=dg,
                    title=f"إشعار متابعة: إحالة ملف ({application.application_number}) للجنة التحقق من الجاهزية (ب)",
                    message=(
                        f"أحال رئيس المجلس ملف التقييم الذاتي والشواهد لجامعة ({application.institution.name}) "
                        f"إلى لجنة التحقق من الجاهزية المشكّلة من رئيس المجلس (للاطلاع والمتابعة الإدارية فقط)."
                    ),
                    url=f"/accreditation/{application.pk}/phase3/",
                )
            for sg in get_secretary_general_users():
                send_notification(
                    user=sg,
                    title=f"إحالة ملف التقييم الذاتي للجنة التحقق من الجاهزية (ب) — {application.application_number}",
                    message=f"أُحيل ملف التقييم الذاتي للطلب ({application.application_number}) إلى لجنة التحقق من الجاهزية (مهلة ≤ 30 يوماً).",
                    url=f"/accreditation/{application.pk}/phase3/",
                )
            for rec in _dedupe(list(get_university_presidents_for_app(application)) + list(get_quality_officers_for_app(application))):
                send_notification(
                    user=rec,
                    title=f"إحالة ملف التقييم الذاتي إلى لجنة التحقق من الجاهزية (ب) — {application.application_number}",
                    message="أحال رئيس المجلس ملف التقييم الذاتي والشواهد إلى لجنة التحقق من الجاهزية المشكّلة من المجلس لبدء الفحص المكتبي والميداني (≤ 30 يوماً).",
                    url=f"/accreditation/{application.pk}/phase2/",
                )

            record_audit_log(
                user=request.user,
                action='CHAIRMAN_REFERRED_SSR_TO_READINESS_COMMITTEE',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=(
                    f"أحال رئيس المجلس ملف التقييم الذاتي للطلب ({application.application_number}) إلى لجنة التحقق من الجاهزية"
                    + (f" برئاسة ({chair_user.username}) وعضوية ({len(valid_members)}) أعضاء." if chair_user else " (بانتظار تسمية أعضاء اللجنة).")
                ),
                request=request,
            )
        if committee:
            messages.success(
                request,
                f"تمت إحالة ملف التقييم الذاتي وتشكيل «لجنة التحقق من الجاهزية» برئاسة ({chair_user.get_full_name() or chair_user.username}) "
                f"وعضوية ({len(valid_members)}) أعضاء بنجاح (الموعد الأقصى: {due_date})."
            )
            return redirect('accreditation:caqa_phase3_console', pk=pk)
        messages.success(
            request,
            "تمت إحالة ملف التقييم الذاتي إلى مرحلة التحقق من الجاهزية (ب). يرجى تسمية رئيس وأعضاء لجنة التحقق من الجاهزية من لوحة المرحلة التالية."
        )
        return redirect('accreditation:caqa_phase3_console', pk=pk)
    except ValidationError as e:
        messages.error(request, f"تعذر تنفيذ الإحالة: {e.message}")

    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


# ==============================================================================
# مسار الدعم الفني الاختياري (Technical Support Engagement Track)
# ==============================================================================

@login_required
def technical_support_console(request, pk):
    """لوحة إدارة مسار الدعم الفني الاختياري الكامل (الطلب، الرسم الثابت، الاتفاقية والفريق، الأنشطة، الختام)."""
    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program__college'),
        pk=pk,
    )
    if not _can_view_phase2(request.user, application):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على ملف الدعم الفني لهذا الطلب.")

    engagements = list(
        TechnicalSupportEngagement.objects.filter(application=application)
        .select_related('fee_invoice', 'team_chair', 'requested_by')
        .prefetch_related('members__user', 'activities__recorded_by')
    )
    active_engagement = next(
        (e for e in engagements if e.status != TechnicalSupportEngagement.EngagementStatus.CANCELLED),
        None,
    )
    ts_fee_schedule = get_active_technical_support_fee_schedule(application.track)

    user = request.user
    is_uni = is_authorized_quality_officer(user, application) or is_authorized_university_president(user, application) or user.is_superuser
    can_request_ts = (
        is_uni
        and active_engagement is None
        and application.status in [
            ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
            ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
        ]
    )
    can_upload_ts_receipt = (
        bool(active_engagement)
        and active_engagement.status == TechnicalSupportEngagement.EngagementStatus.FEE_PENDING
        and not active_engagement.fee_cleared
        and is_uni
    )
    can_finance_verify_ts = (
        bool(active_engagement)
        and active_engagement.status == TechnicalSupportEngagement.EngagementStatus.FEE_PENDING
        and not active_engagement.fee_cleared
        and is_authorized_dg_finance(user)
    )
    can_chairman_form_team = (
        bool(active_engagement)
        and active_engagement.fee_cleared
        and active_engagement.status in [
            TechnicalSupportEngagement.EngagementStatus.FEE_PENDING,
            TechnicalSupportEngagement.EngagementStatus.REQUESTED,
        ]
        and is_authorized_chairman(user)
    )
    can_log_activity = (
        bool(active_engagement)
        and active_engagement.status == TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS
        and _is_tech_support_team_actor(user, active_engagement)
    )
    can_complete_ts = (
        bool(active_engagement)
        and active_engagement.status == TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS
        and (
            is_authorized_chairman(user)
            or active_engagement.team_chair_id == user.id
        )
    )

    # المرشحون لرئاسة فريق الدعم الفني (رئيس المجلس أو أحد أعضاء المجلس حصراً)
    eligible_chairs = User.objects.filter(
        role__in=[User.Roles.COUNCIL_CHAIRMAN, User.Roles.COUNCIL_VICE_CHAIRMAN, User.Roles.BOARD_MEMBER],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).order_by('first_name', 'username')

    # خبراء ومختصو المجلس المتاحون لعضوية فريق الدعم الفني
    eligible_experts = User.objects.filter(
        role__in=[
            User.Roles.DG_QUALITY,
            User.Roles.DG_ACCREDITATION,
            User.Roles.BOARD_MEMBER,
            User.Roles.EXTERNAL_REVIEWER,
            User.Roles.COUNCIL_SECRETARY_GENERAL,
        ],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).order_by('first_name', 'username')

    default_ts_agreement = (
        active_engagement.agreement_text or build_default_tech_support_agreement_text(active_engagement)
        if active_engagement
        else ''
    )

    context = {
        'app': application,
        'engagements': engagements,
        'engagement': active_engagement,
        'ts_fee_schedule': ts_fee_schedule,
        'default_ts_agreement': default_ts_agreement,
        'eligible_chairs': eligible_chairs,
        'eligible_experts': eligible_experts,
        'activity_types': TechnicalSupportActivity.ActivityType.choices,
        'can_request_ts': can_request_ts,
        'can_upload_ts_receipt': can_upload_ts_receipt,
        'can_finance_verify_ts': can_finance_verify_ts,
        'can_chairman_form_team': can_chairman_form_team,
        'can_log_activity': can_log_activity,
        'can_complete_ts': can_complete_ts,
        'conflicted_user_ids': TechnicalSupportEngagement.get_conflicted_user_ids(application),
    }
    return render(request, 'accreditation/technical_support_console.html', context)


@login_required
def tech_support_request(request, pk):
    """الجامعة (مسؤول الجودة) ترسل رسالة رسمية بطلب الدعم الفني الاختياري -> يصدر الرسم الثابت آلياً."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication.objects.select_related('institution'), pk=pk)
    if not (
        is_authorized_quality_officer(request.user, application)
        or is_authorized_university_president(request.user, application)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك: طلب الدعم الفني الاختياري مخصص لمسؤول الجودة أو رئيس الجامعة.")

    allowed_ts_statuses = {
        ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
        ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
        ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
    }
    if application.status not in allowed_ts_statuses:
        messages.error(
            request,
            "حظر إجرائي: لا يمكن طلب مسار الدعم الفني الاختياري قبل توقيع اتفاقية التقييم والاعتماد نهائياً وفتح المرحلة الثانية (إعداد التقييم الذاتي والشواهد)."
        )
        return redirect('accreditation:caqa_phase1_console', pk=pk)

    letter = request.POST.get('request_letter_text', '').strip()
    if not letter:
        messages.error(request, "يرجى كتابة نص رسالة طلب الدعم الفني الرسمية.")
        return redirect('accreditation:technical_support_console', pk=pk)

    if TechnicalSupportEngagement.objects.filter(application=application).exclude(
        status=TechnicalSupportEngagement.EngagementStatus.CANCELLED
    ).exists():
        messages.warning(request, "يوجد ملف دعم فني قائم بالفعل لهذا الطلب.")
        return redirect('accreditation:technical_support_console', pk=pk)

    with transaction.atomic():
        inv = issue_installment_invoice(application, Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE)
        year = timezone.now().year
        count = TechnicalSupportEngagement.objects.count() + 1
        eng_num = f"CAQA-TS-{year}-{count:04d}"
        while TechnicalSupportEngagement.objects.filter(engagement_number=eng_num).exists():
            count += 1
            eng_num = f"CAQA-TS-{year}-{count:04d}"

        engagement = TechnicalSupportEngagement.objects.create(
            application=application,
            engagement_number=eng_num,
            request_letter_text=letter,
            requested_by=request.user,
            fee_invoice=inv,
            fee_cleared=False,
            status=TechnicalSupportEngagement.EngagementStatus.FEE_PENDING,
        )

        for chair in get_council_chairman_users():
            send_notification(
                user=chair,
                title=f"طلب دعم فني اختياري جديد ({eng_num}) — {application.institution.name}",
                message=(
                    f"تقدمت جامعة ({application.institution.name}) بطلب دعم فني اختياري رقم ({eng_num}) "
                    f"للطلب ({application.application_number})، وأصدر النظام مطالبة الرسم الثابت المنفصل "
                    f"بمبلغ ({inv.total_amount:,.0f} ر.ي)."
                ),
                url=f"/accreditation/{application.pk}/technical-support/",
            )

        record_audit_log(
            user=request.user,
            action='TECHNICAL_SUPPORT_REQUESTED',
            target_model='TechnicalSupportEngagement',
            target_id=engagement.pk,
            details=f"طلب دعم فني ({eng_num}) لطلب ({application.application_number}) برسم ثابت آلي ({inv.total_amount:,.0f} ر.ي).",
            request=request,
        )

    messages.success(
        request,
        f"تم تسجيل طلب الدعم الفني ({engagement.engagement_number}) وإصدار مطالبة الرسم الثابت آلياً بمبلغ ({inv.total_amount:,.0f} ر.ي)."
    )
    return redirect('accreditation:technical_support_console', pk=pk)


@login_required
def tech_support_upload_receipt(request, engagement_pk):
    """الجامعة ترفع إشعار سداد رسم الدعم الفني الثابت -> يُحال لمدير عام الشؤون المالية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    engagement = get_object_or_404(
        TechnicalSupportEngagement.objects.select_related('application__institution', 'fee_invoice'),
        pk=engagement_pk,
    )
    app = engagement.application
    if not (
        is_authorized_quality_officer(request.user, app)
        or is_authorized_university_president(request.user, app)
        or request.user.is_superuser
    ):
        return HttpResponseForbidden("غير مصرح لك برفع سند سداد رسم الدعم الفني.")

    payment_ref = request.POST.get('payment_reference', '').strip()
    proof_file = request.FILES.get('proof_of_payment')
    if not payment_ref:
        messages.error(request, "يرجى إدخال رقم وتاريخ إشعار التوريد البنكي لرسم الدعم الفني.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    inv = engagement.fee_invoice or issue_installment_invoice(app, Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE)
    inv.payment_reference = payment_ref
    if proof_file:
        inv.proof_of_payment = proof_file
    inv.save(update_fields=['payment_reference', 'proof_of_payment'])
    if not engagement.fee_invoice_id:
        engagement.fee_invoice = inv
        engagement.save(update_fields=['fee_invoice'])

    for fin in get_dg_finance_users():
        send_notification(
            user=fin,
            title=f"إشعار سداد رسم الدعم الفني ({engagement.engagement_number})",
            message=(
                f"رفعت جامعة ({app.institution.name}) إشعار سداد رسم الدعم الفني الثابت بمبلغ ({inv.total_amount:,.0f} ر.ي) "
                f"برقم مرجعي ({payment_ref}). يرجى التحقق المالي وإصدار سند الاستلام الإلكتروني."
            ),
            url=f"/accreditation/{app.pk}/technical-support/",
        )

    messages.success(request, "تم رفع إشعار سداد رسم الدعم الفني وإحالته لمدير عام الشؤون المالية للمطابقة.")
    return redirect('accreditation:technical_support_console', pk=app.pk)


@login_required
def tech_support_finance_verify(request, engagement_pk):
    """مدير عام الشؤون المالية يتحقق من سداد رسم الدعم الفني الثابت ويصدر سند الاستلام الإلكتروني."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_dg_finance(request.user):
        return HttpResponseForbidden("غير مصرح لك: المطابقة المالية لرسم الدعم الفني مخصصة لمدير عام الشؤون المالية.")

    engagement = get_object_or_404(
        TechnicalSupportEngagement.objects.select_related('application__institution', 'fee_invoice'),
        pk=engagement_pk,
    )
    app = engagement.application
    inv = engagement.fee_invoice
    if not inv or not inv.payment_reference:
        messages.error(request, "لم ترفع الجامعة إشعار التوريد البنكي لرسم الدعم الفني بعد.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    notes = request.POST.get('finance_notes', '').strip()
    with transaction.atomic():
        confirm_invoice_payment(inv, request.user, notes=notes or 'تمت المطابقة المالية لرسم الدعم الفني الثابت.')
        engagement.fee_cleared = True
        engagement.save(update_fields=['fee_cleared'])

        for chair in get_council_chairman_users():
            send_notification(
                user=chair,
                title=f"تأكيد سداد رسم الدعم الفني ({engagement.engagement_number}) — جاهز لتشكيل الفريق",
                message=(
                    f"أكدت الشؤون المالية سداد رسم الدعم الفني الثابت لجامعة ({app.institution.name}) "
                    f"بسند استلام ({inv.receipt_voucher_number}). يرجى إبرام اتفاقية الدعم الفني وتشكيل الفريق."
                ),
                url=f"/accreditation/{app.pk}/technical-support/",
            )

        record_audit_log(
            user=request.user,
            action='TECHNICAL_SUPPORT_FEE_CLEARED',
            target_model='TechnicalSupportEngagement',
            target_id=engagement.pk,
            details=f"تأكيد سداد رسم الدعم الفني ({engagement.engagement_number}) بسند ({inv.receipt_voucher_number}).",
            request=request,
        )

    messages.success(request, f"تم تأكيد سداد رسم الدعم الفني وإصدار السند ({inv.receipt_voucher_number}) وإشعار رئيس المجلس.")
    return redirect('accreditation:technical_support_console', pk=app.pk)


@login_required
def tech_support_sign_agreement_and_form_team(request, engagement_pk):
    """
    رئيس المجلس يبرم اتفاقية الدعم الفني ويشكّل فريق الدعم الفني
    (برئاسة رئيس المجلس أو أحد أعضاء المجلس حصراً + خبراء ومختصين من المجلس).
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    if not is_authorized_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: إبرام اتفاقية الدعم الفني وتشكيل فريقه مخصص لرئيس المجلس.")

    engagement = get_object_or_404(
        TechnicalSupportEngagement.objects.select_related('application__institution'),
        pk=engagement_pk,
    )
    app = engagement.application
    if not engagement.fee_cleared:
        messages.error(request, "لا يمكن إبرام اتفاقية الدعم الفني وتشكيل الفريق قبل تأكيد سداد الرسم الثابت من الشؤون المالية.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    chair_id = request.POST.get('team_chair_id', '').strip()
    member_ids = request.POST.getlist('member_ids')
    agreement_text = request.POST.get('agreement_text', '').strip() or build_default_tech_support_agreement_text(engagement)

    if not chair_id.isdigit():
        messages.error(request, "يرجى اختيار رئيس فريق الدعم الفني (رئيس المجلس أو أحد أعضائه).")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    chair_user = get_object_or_404(User, pk=int(chair_id))
    if chair_user.role not in [User.Roles.COUNCIL_CHAIRMAN, User.Roles.COUNCIL_VICE_CHAIRMAN, User.Roles.BOARD_MEMBER]:
        messages.error(request, "يجب أن يكون رئيس فريق الدعم الفني هو رئيس المجلس أو أحد أعضاء المجلس وفق اللوائح.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    with transaction.atomic():
        engagement.agreement_text = agreement_text
        engagement.agreement_signed_at = timezone.now()
        engagement.team_chair = chair_user
        engagement.status = TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS
        engagement.save(update_fields=['agreement_text', 'agreement_signed_at', 'team_chair', 'status'])

        engagement.members.all().delete()
        assigned_members = []
        for mid in member_ids:
            if mid.isdigit() and int(mid) != chair_user.id:
                m_user = User.objects.filter(pk=int(mid), is_active=True).first()
                if m_user:
                    TechnicalSupportMember.objects.create(engagement=engagement, user=m_user)
                    assigned_members.append(m_user)

        for member in _dedupe([chair_user] + assigned_members):
            send_notification(
                user=member,
                title=f"تكليف في فريق الدعم الفني ({engagement.engagement_number})",
                message=(
                    f"تم تكليفكم ضمن فريق الدعم الفني والتأهيل لجامعة ({app.institution.name}) "
                    f"للطلب ({app.application_number}). يُرجى توثيق النزولات الميدانية والورش والاستشارات "
                    f"(ملاحظة: يطبق حظر تضارب المصالح التلقائي على المشاركة في فريق التقييم الخارجي لنفس الطلب)."
                ),
                url=f"/accreditation/{app.pk}/technical-support/",
            )

        for rec in _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app))):
            send_notification(
                user=rec,
                title=f"إبرام اتفاقية الدعم الفني وتشكيل الفريق ({engagement.engagement_number})",
                message=f"أبرم رئيس المجلس اتفاقية الدعم الفني وشكّل الفريق برئاسة ({chair_user.get_full_name() or chair_user.username}).",
                url=f"/accreditation/{app.pk}/technical-support/",
            )

        record_audit_log(
            user=request.user,
            action='TECHNICAL_SUPPORT_AGREEMENT_AND_TEAM_FORMED',
            target_model='TechnicalSupportEngagement',
            target_id=engagement.pk,
            details=(
                f"إبرام اتفاقية الدعم الفني ({engagement.engagement_number}) برئاسة ({chair_user.username}) "
                f"وعضوية ({len(assigned_members)}) خبراء — تم تفعيل جدار تضارب المصالح التلقائي."
            ),
            request=request,
        )

    messages.success(request, "تم إبرام اتفاقية الدعم الفني وتشكيل الفريق وتفعيل جدار تضارب المصالح التلقائي بنجاح.")
    return redirect('accreditation:technical_support_console', pk=app.pk)


@login_required
def tech_support_add_activity(request, engagement_pk):
    """توثيق نشاط دعم فني (نزول ميداني / ورشة تدريبية / استشارة وتوجيه فني)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    engagement = get_object_or_404(TechnicalSupportEngagement.objects.select_related('application__institution'), pk=engagement_pk)
    app = engagement.application
    if not _is_tech_support_team_actor(request.user, engagement):
        return HttpResponseForbidden("غير مصرح لك بتسجيل أنشطة فريق الدعم الفني.")

    if engagement.status != TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS:
        messages.warning(request, "ملف الدعم الفني ليس قيد التنفيذ حالياً.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    act_type = request.POST.get('activity_type', TechnicalSupportActivity.ActivityType.CONSULTATION).strip()
    title = request.POST.get('title', '').strip()
    act_date = request.POST.get('activity_date', '').strip() or str(timezone.localdate())
    summary = request.POST.get('summary', '').strip()
    recommendations = request.POST.get('recommendations', '').strip()

    if not title or not summary:
        messages.error(request, "يرجى إدخال عنوان وملخص نشاط الدعم الفني.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    act = TechnicalSupportActivity.objects.create(
        engagement=engagement,
        activity_type=act_type if act_type in dict(TechnicalSupportActivity.ActivityType.choices) else TechnicalSupportActivity.ActivityType.CONSULTATION,
        title=title,
        activity_date=act_date,
        summary=summary,
        recommendations=recommendations,
        recorded_by=request.user,
    )

    for qo in get_quality_officers_for_app(app):
        send_notification(
            user=qo,
            title=f"توثيق نشاط دعم فني جديد: {act.title}",
            message=f"سجّل فريق الدعم الفني نشاط ({act.get_activity_type_display()}) مع توصيات تأهيلية لتدارك النواقص قبل التسليم النهائي.",
            url=f"/accreditation/{app.pk}/technical-support/",
        )

    messages.success(request, f"تم توثيق نشاط الدعم الفني ({act.get_activity_type_display()}) بنجاح.")
    return redirect('accreditation:technical_support_console', pk=app.pk)


@login_required
def tech_support_complete(request, engagement_pk):
    """إنهاء وإغلاق مسار الدعم الفني وإصدار تقرير الختام لتمكين الجامعة من التسليم الرسمي للتقييم الذاتي."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    engagement = get_object_or_404(TechnicalSupportEngagement.objects.select_related('application__institution'), pk=engagement_pk)
    app = engagement.application
    if not (is_authorized_chairman(request.user) or engagement.team_chair_id == request.user.id):
        return HttpResponseForbidden("غير مصرح لك: إغلاق مسار الدعم الفني مخصص لرئيس فريق الدعم الفني أو رئيس المجلس.")

    if engagement.status != TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS:
        messages.warning(request, "ملف الدعم الفني ليس قيد التنفيذ حالياً.")
        return redirect('accreditation:technical_support_console', pk=app.pk)

    report_text = request.POST.get('completion_report', '').strip() or 'اكتملت أنشطة الدعم الفني والتأهيل وأصبح ملف التقييم الذاتي والشواهد جاهزاً للتسليم الرسمي.'
    engagement.completion_report = report_text
    engagement.status = TechnicalSupportEngagement.EngagementStatus.COMPLETED
    engagement.completed_at = timezone.now()
    engagement.save(update_fields=['completion_report', 'status', 'completed_at'])

    for rec in _dedupe(list(get_university_presidents_for_app(app)) + list(get_quality_officers_for_app(app))):
        send_notification(
            user=rec,
            title=f"انتهاء مسار الدعم الفني ({engagement.engagement_number}) — جاهز للتسليم الرسمي",
            message="أُغلق مسار الدعم الفني بنجاح. يمكن لمسؤول الجودة الآن إرسال ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس.",
            url=f"/accreditation/{app.pk}/phase2/",
        )

    record_audit_log(
        user=request.user,
        action='TECHNICAL_SUPPORT_COMPLETED',
        target_model='TechnicalSupportEngagement',
        target_id=engagement.pk,
        details=f"إنهاء وإغلاق مسار الدعم الفني ({engagement.engagement_number}) للطلب ({app.application_number}).",
        request=request,
    )

    messages.success(request, "تم إنهاء مسار الدعم الفني بنجاح وأصبح بإمكان الجامعة تسليم التقييم الذاتي والشواهد رسمياً لرئيس المجلس.")
    return redirect('accreditation:technical_support_console', pk=app.pk)


@login_required
def phase2_save_preliminary_tables(request, pk):
    """
    حفظ الجداول التمهيدية الرسمية للدراسة الذاتية:
    - المسار المؤسسي (دليل مارس 2022 ص10–15): معلومات المؤسسة (16 حقلاً)، رئيس المؤسسة (7 حقول)،
      التوجهات الاستراتيجية، وفريق التقييم الذاتي وتوزيع المعايير الـ 9.
    - المسار البرامجي (دليل يناير 2021): معلومات البرنامج ومجالس الكلية/الأقسام، خيار توفر المختبرات (المعيار 6)،
      جداول أعضاء هيئة التدريس (الأسماء/المؤهلات/النصاب)، وجداول المكاتب والمساحات.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: تعديل الجداول التمهيدية للدراسة الذاتية مخصص لمسؤول الجودة بالجامعة.")

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={'executive_summary': '', 'internal_committee_names': ''},
    )
    if ssr.is_locked and not request.user.is_superuser:
        return HttpResponseForbidden("ملف التقييم الذاتي مغلق بعد التسليم الرسمي.")

    section = request.POST.get('section', '').strip().upper()
    data = dict(ssr.preliminary_data or {})

    if section == 'INSTITUTIONAL_CORE':
        data['institution_info'] = {
            'owner_name': request.POST.get('owner_name', '').strip(),
            'owner_nationality': request.POST.get('owner_nationality', '').strip(),
            'initial_license_ref': request.POST.get('initial_license_ref', '').strip(),
            'founding_decree_ref': request.POST.get('founding_decree_ref', '').strip(),
            'establishment_year': request.POST.get('establishment_year', '').strip(),
            'board_of_trustees': request.POST.get('board_of_trustees', '').strip(),
            'colleges_count': request.POST.get('colleges_count', '').strip(),
            'departments_count': request.POST.get('departments_count', '').strip(),
            'described_programs_count': request.POST.get('described_programs_count', '').strip(),
            'undescribed_programs_count': request.POST.get('undescribed_programs_count', '').strip(),
            'affiliated_centers': request.POST.get('affiliated_centers', '').strip(),
            'branches': request.POST.get('branches', '').strip(),
            'address': request.POST.get('address', '').strip(),
            'website': request.POST.get('website', '').strip(),
            'email': request.POST.get('email', '').strip(),
            'phone': request.POST.get('phone', '').strip(),
        }
        data['president_info'] = {
            'full_name': request.POST.get('president_full_name', '').strip(),
            'academic_rank': request.POST.get('president_rank', '').strip(),
            'qualification': request.POST.get('president_qualification', '').strip(),
            'specialization': request.POST.get('president_specialization', '').strip(),
            'appointment_date': request.POST.get('president_appointment_date', '').strip(),
            'mobile': request.POST.get('president_mobile', '').strip(),
            'email': request.POST.get('president_email', '').strip(),
        }
        data['strategic_directions'] = {
            'vision': request.POST.get('strategic_vision', '').strip(),
            'mission': request.POST.get('strategic_mission', '').strip(),
            'values': request.POST.get('strategic_values', '').strip(),
            'goals': request.POST.get('strategic_goals', '').strip(),
        }
        ssr.preliminary_data = data
        ssr.save(update_fields=['preliminary_data', 'updated_at'])
        messages.success(request, "تم حفظ بطاقة المعلومات العامة للمؤسسة ورئيسها والتوجهات الاستراتيجية بنجاح.")

    elif section == 'ADD_SSR_TEAM_MEMBER':
        members = list(data.get('ssr_team_members') or [])
        full_name = request.POST.get('member_full_name', '').strip()
        if full_name:
            members.append({
                'full_name': full_name,
                'qualification': request.POST.get('member_qualification', '').strip(),
                'specialization': request.POST.get('member_specialization', '').strip(),
                'role': request.POST.get('member_role', 'عضو').strip(),
                'assigned_standards': request.POST.get('member_assigned_standards', '').strip(),
                'follow_up_officer': request.POST.get('member_follow_up', '').strip(),
                'email': request.POST.get('member_email', '').strip(),
                'phone': request.POST.get('member_phone', '').strip(),
            })
            data['ssr_team_members'] = members
            ssr.preliminary_data = data
            ssr.save(update_fields=['preliminary_data', 'updated_at'])
            messages.success(request, f"تمت إضافة عضو فريق التقييم الذاتي ({full_name}) وتوزيع معاييره.")
        else:
            messages.error(request, "يرجى إدخال الاسم الرباعي لعضو فريق التقييم الذاتي.")

    elif section == 'PROGRAMMATIC_CORE':
        data['program_info'] = {
            'launch_year': request.POST.get('prog_launch_year', '').strip(),
            'degree_granted': request.POST.get('prog_degree_granted', '').strip(),
            'total_credit_hours': request.POST.get('prog_credit_hours', '').strip(),
            'serving_departments': request.POST.get('prog_serving_departments', '').strip(),
            'college_council_members': request.POST.get('prog_college_council', '').strip(),
            'other_academic_councils': request.POST.get('prog_other_councils', '').strip(),
        }
        ssr.has_program_labs = (request.POST.get('has_program_labs', '1') == '1')
        ssr.preliminary_data = data
        ssr.save(update_fields=['has_program_labs', 'preliminary_data', 'updated_at'])
        messages.success(request, "تم حفظ بيانات البرنامج الأكاديمي والمجالس وإعدادات مختبرات المعيار السادس.")

    elif section == 'ADD_FACULTY_MEMBER':
        faculty = list(data.get('faculty_members') or [])
        full_name = request.POST.get('fac_full_name', '').strip()
        if full_name:
            faculty.append({
                'full_name': full_name,
                'department': request.POST.get('fac_department', '').strip(),
                'specialization': request.POST.get('fac_specialization', '').strip(),
                'appointment_type': request.POST.get('fac_appointment_type', 'أساسي').strip(),
                'nationality': request.POST.get('fac_nationality', 'يمني').strip(),
                'qualification': request.POST.get('fac_qualification', 'دكتوراه').strip(),
                'granting_university': request.POST.get('fac_granting_university', '').strip(),
                'academic_rank': request.POST.get('fac_academic_rank', '').strip(),
                'weekly_teaching_load': request.POST.get('fac_weekly_load', '').strip(),
            })
            data['faculty_members'] = faculty
            ssr.preliminary_data = data
            ssr.save(update_fields=['preliminary_data', 'updated_at'])
            messages.success(request, f"تمت إضافة عضو هيئة التدريس ({full_name}) إلى جدول الكادر والنصاب (المعيار 4.1).")
        else:
            messages.error(request, "يرجى إدخال اسم عضو هيئة التدريس.")

    elif section == 'ADD_FACILITY_OFFICE':
        offices = list(data.get('facilities_offices') or [])
        loc = request.POST.get('office_location', '').strip()
        if loc:
            offices.append({
                'category': request.POST.get('office_category', 'مكاتب قيادة وهيئة تدريس').strip(),
                'location': loc,
                'area_sqm': request.POST.get('office_area_sqm', '').strip(),
                'occupants_count': request.POST.get('office_occupants', '').strip(),
                'notes': request.POST.get('office_notes', '').strip(),
            })
            data['facilities_offices'] = offices
            ssr.preliminary_data = data
            ssr.save(update_fields=['preliminary_data', 'updated_at'])
            messages.success(request, f"تمت إضافة سجل المرفق/المكتب ({loc}) ضمن جدول المعيار (6.1).")
        else:
            messages.error(request, "يرجى إدخال وصف/موقع المكتب أو المرفق.")

    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


@login_required
def phase2_save_evidence_checklist(request, pk):
    """
    حفظ حالة توفر الشاهد المرجعي الرسمي المرقّم (متوفر / غير متوفر / لا ينطبق + رقم المرفق + ملف الشاهد)
    من قِبل مسؤول الجودة بالجامعة في المرحلة الثانية.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(AccreditationApplication, pk=pk)
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: تحديث قائمة الشواهد المرجعية مخصص لمسؤول الجودة بالجامعة.")

    ssr = SelfStudyReport.objects.filter(application=application).first()
    if ssr and ssr.is_locked and not request.user.is_superuser:
        return HttpResponseForbidden("ملف التقييم الذاتي مغلق بعد التسليم الرسمي.")

    req_ev_id = request.POST.get('required_evidence_id', '').strip()
    if not req_ev_id.isdigit():
        messages.error(request, "لم يتم تحديد الشاهد المرجعي بشكل صحيح.")
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    req_ev = get_object_or_404(StandardRequiredEvidence, pk=int(req_ev_id))
    availability = request.POST.get('availability', SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE).strip()
    valid_av = {c[0] for c in SelfStudyEvidenceChecklistItem.AvailabilityStatus.choices}
    if availability not in valid_av:
        availability = SelfStudyEvidenceChecklistItem.AvailabilityStatus.NOT_AVAILABLE

    default_ref = f"مرفق رقم ({req_ev.attachment_number})" if req_ev.attachment_number else req_ev.code
    attachment_ref = request.POST.get('attachment_ref', '').strip() or default_ref
    uni_notes = request.POST.get('university_notes', '').strip()
    ev_file = request.FILES.get('evidence_file')

    item, _ = SelfStudyEvidenceChecklistItem.objects.get_or_create(
        application=application,
        required_evidence=req_ev,
        defaults={
            'availability': availability,
            'attachment_ref': attachment_ref,
            'university_notes': uni_notes,
        },
    )
    item.availability = availability
    item.attachment_ref = attachment_ref
    item.university_notes = uni_notes
    if ev_file:
        item.evidence_file = ev_file
    item.save()

    record_audit_log(
        user=request.user,
        action='SSR_OFFICIAL_EVIDENCE_CHECKLIST_UPDATED',
        target_model='SelfStudyEvidenceChecklistItem',
        target_id=item.pk,
        details=f"تحديث الشاهد المرجعي ({req_ev.code}): {item.get_availability_display()} | المرفق: {attachment_ref}",
        request=request,
    )
    messages.success(request, f"تم تحديث الشاهد المرجعي ({req_ev.code}) بنجاح ({item.get_availability_display()}).")
    return redirect('accreditation:caqa_phase2_workspace', pk=pk)


@login_required
def phase2_save_all(request, pk):
    """
    حفظ موحّد شامل دفعة واحدة لاستمارة التقييم الذاتي والشواهد والجداول التمهيدية:
    1. الملخص التنفيذي والمنهجية ونقاط القوة والتحديات واللجان الداخلية.
    2. كافة الجداول التمهيدية والإحصائية (المؤسسي ص10–15 أو البرامجي 2021م) بما فيها صفوف الفريق / هيئة التدريس / المكاتب.
    3. كافة المعايير والمؤشرات (المقياس الخماسي 1–5 للمؤسسي / مستوى الاستيفاء للبرامجي + التبرير + القوة + الفجوات + الخطط التصحيحية)
       مع رفع وربط أي شواهد مباشرة (EvidenceDocument) دفعة واحدة.
    4. كافة الشواهد المرجعية الرسمية المرقّمة (1–300 للمؤسسي / 1–187 للبرامجي) بحالتها وأرقام مرفقاتها وملفاتها.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    application = get_object_or_404(
        AccreditationApplication.objects.select_related('institution', 'college', 'program', 'standard_version'),
        pk=pk,
    )
    if not (is_authorized_quality_officer(request.user, application) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: إعداد وحفظ التقييم الذاتي والشواهد مخصص لمسؤول الجودة بالجامعة.")

    if enforce_agreement_expiry_if_elapsed(application, actor=request.user, request=request) or application.status == ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED:
        messages.error(request, "تعذر الحفظ: انتهت المدة النظامية لاتفاقية الدعم الفني وأصبحت لاغية (دليل 2022م ص56).")
        return redirect('accreditation:caqa_phase2_workspace', pk=pk)

    ssr, _ = SelfStudyReport.objects.get_or_create(
        application=application,
        defaults={'executive_summary': '', 'internal_committee_names': ''},
    )
    if ssr.is_locked and not request.user.is_superuser:
        return HttpResponseForbidden("ملف التقييم الذاتي والشواهد مغلق حالياً بعد التسليم الرسمي.")

    is_institutional = (application.track == AccreditationTrackType.INSTITUTIONAL)
    categories = list(application.get_applicable_categories())
    valid_compliance = {c[0] for c in SelfStudyIndicatorResponse.ComplianceLevel.choices}
    valid_avail = {c[0] for c in SelfStudyEvidenceChecklistItem.AvailabilityStatus.choices}

    saved_indicators = 0
    saved_inline_evidences = 0
    saved_checklist = 0

    with transaction.atomic():
        if application.status == ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION:
            try:
                WorkflowEngine.execute_transition(
                    application=application,
                    target_status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
                    user=request.user,
                    reason="بدء إعداد وحفظ استمارة التقييم الذاتي والشواهد الموحّدة",
                    request=request,
                )
            except ValidationError:
                application.status = ApplicationStatus.SELF_EVALUATION_IN_PROGRESS
                application.save(update_fields=['status', 'updated_at'])

        # 1) الملخص التنفيذي والبيانات العامة + متطلبات دليل 2022م (ص57–58)
        if 'executive_summary' in request.POST:
            ssr.executive_summary = request.POST.get('executive_summary', '').strip()
        if 'historical_background' in request.POST:
            ssr.historical_background = request.POST.get('historical_background', '').strip()
        if 'internal_committee_names' in request.POST:
            ssr.internal_committee_names = request.POST.get('internal_committee_names', '').strip()
        if 'supervisory_committee_names' in request.POST:
            ssr.supervisory_committee_names = request.POST.get('supervisory_committee_names', '').strip()
        if 'executive_committee_names' in request.POST:
            ssr.executive_committee_names = request.POST.get('executive_committee_names', '').strip()
        if 'evidence_collection_schedule' in request.POST:
            ssr.evidence_collection_schedule = request.POST.get('evidence_collection_schedule', '').strip()
        if 'initial_results_discussion_summary' in request.POST:
            ssr.initial_results_discussion_summary = request.POST.get('initial_results_discussion_summary', '').strip()
        if 'guide_2022_delivery_fields_present' in request.POST:
            ssr.hard_copies_5_delivered_confirmed = bool(request.POST.get('hard_copies_5_delivered_confirmed'))
            ssr.electronic_copy_delivered_confirmed = bool(request.POST.get('electronic_copy_delivered_confirmed'))
        if 'president_data_accuracy_letter' in request.POST:
            ssr.president_data_accuracy_letter = request.POST.get('president_data_accuracy_letter', '').strip()
        if request.FILES.get('president_accuracy_letter_file'):
            ssr.president_accuracy_letter_file = request.FILES.get('president_accuracy_letter_file')
        if 'methodology' in request.POST:
            ssr.methodology = request.POST.get('methodology', '').strip()
        if 'strengths_overview' in request.POST:
            ssr.strengths_overview = request.POST.get('strengths_overview', '').strip()
        if 'weaknesses_and_challenges' in request.POST:
            ssr.weaknesses_and_challenges = request.POST.get('weaknesses_and_challenges', '').strip()

        # 2) الجداول التمهيدية والإحصائية الرسمية
        data = dict(ssr.preliminary_data or {})
        if is_institutional:
            if 'owner_name' in request.POST or 'strategic_vision' in request.POST:
                data['institution_info'] = {
                    'owner_name': request.POST.get('owner_name', '').strip(),
                    'owner_nationality': request.POST.get('owner_nationality', '').strip(),
                    'initial_license_ref': request.POST.get('initial_license_ref', '').strip(),
                    'founding_decree_ref': request.POST.get('founding_decree_ref', '').strip(),
                    'establishment_year': request.POST.get('establishment_year', '').strip(),
                    'board_of_trustees': request.POST.get('board_of_trustees', '').strip(),
                    'colleges_count': request.POST.get('colleges_count', '').strip(),
                    'departments_count': request.POST.get('departments_count', '').strip(),
                    'described_programs_count': request.POST.get('described_programs_count', '').strip(),
                    'undescribed_programs_count': request.POST.get('undescribed_programs_count', '').strip(),
                    'affiliated_centers': request.POST.get('affiliated_centers', '').strip(),
                    'branches': request.POST.get('branches', '').strip(),
                    'address': request.POST.get('address', '').strip(),
                    'website': request.POST.get('website', '').strip(),
                    'email': request.POST.get('email', '').strip(),
                    'phone': request.POST.get('phone', '').strip(),
                }
                data['president_info'] = {
                    'full_name': request.POST.get('president_full_name', '').strip(),
                    'academic_rank': request.POST.get('president_rank', '').strip(),
                    'qualification': request.POST.get('president_qualification', '').strip(),
                    'specialization': request.POST.get('president_specialization', '').strip(),
                    'appointment_date': request.POST.get('president_appointment_date', '').strip(),
                    'mobile': request.POST.get('president_mobile', '').strip(),
                    'email': request.POST.get('president_email', '').strip(),
                }
                data['strategic_directions'] = {
                    'vision': request.POST.get('strategic_vision', '').strip(),
                    'mission': request.POST.get('strategic_mission', '').strip(),
                    'values': request.POST.get('strategic_values', '').strip(),
                    'goals': request.POST.get('strategic_goals', '').strip(),
                }

            if 'team_rows_present' in request.POST:
                t_names = request.POST.getlist('team_full_name')
                t_quals = request.POST.getlist('team_qualification')
                t_specs = request.POST.getlist('team_specialization')
                t_roles = request.POST.getlist('team_role')
                t_stds = request.POST.getlist('team_assigned_standards')
                t_fol = request.POST.getlist('team_follow_up')
                t_phones = request.POST.getlist('team_phone')
                t_emails = request.POST.getlist('team_email')
                team_rows = []
                for i, nm in enumerate(t_names):
                    nm_clean = (nm or '').strip()
                    if not nm_clean:
                        continue
                    team_rows.append({
                        'full_name': nm_clean,
                        'qualification': (t_quals[i] if i < len(t_quals) else '').strip(),
                        'specialization': (t_specs[i] if i < len(t_specs) else '').strip(),
                        'role': (t_roles[i] if i < len(t_roles) else 'عضو').strip() or 'عضو',
                        'assigned_standards': (t_stds[i] if i < len(t_stds) else '').strip(),
                        'follow_up_officer': (t_fol[i] if i < len(t_fol) else '').strip(),
                        'phone': (t_phones[i] if i < len(t_phones) else '').strip(),
                        'email': (t_emails[i] if i < len(t_emails) else '').strip(),
                    })
                data['ssr_team_members'] = team_rows
        else:
            if 'prog_launch_year' in request.POST or 'prog_degree_granted' in request.POST:
                data['program_info'] = {
                    'launch_year': request.POST.get('prog_launch_year', '').strip(),
                    'degree_granted': request.POST.get('prog_degree_granted', '').strip(),
                    'total_credit_hours': request.POST.get('prog_credit_hours', '').strip(),
                    'serving_departments': request.POST.get('prog_serving_departments', '').strip(),
                    'college_council_members': request.POST.get('prog_college_council', '').strip(),
                    'other_academic_councils': request.POST.get('prog_other_councils', '').strip(),
                }
                if 'has_program_labs' in request.POST:
                    ssr.has_program_labs = (request.POST.get('has_program_labs', '1') == '1')

            if 'fac_rows_present' in request.POST:
                f_names = request.POST.getlist('fac_full_name')
                f_depts = request.POST.getlist('fac_department')
                f_specs = request.POST.getlist('fac_specialization')
                f_appts = request.POST.getlist('fac_appointment_type')
                f_quals = request.POST.getlist('fac_qualification')
                f_ranks = request.POST.getlist('fac_academic_rank')
                f_loads = request.POST.getlist('fac_weekly_load')
                fac_rows = []
                for i, nm in enumerate(f_names):
                    nm_clean = (nm or '').strip()
                    if not nm_clean:
                        continue
                    fac_rows.append({
                        'full_name': nm_clean,
                        'department': (f_depts[i] if i < len(f_depts) else '').strip(),
                        'specialization': (f_specs[i] if i < len(f_specs) else '').strip(),
                        'appointment_type': (f_appts[i] if i < len(f_appts) else 'أساسي').strip() or 'أساسي',
                        'qualification': (f_quals[i] if i < len(f_quals) else 'دكتوراه').strip() or 'دكتوراه',
                        'academic_rank': (f_ranks[i] if i < len(f_ranks) else '').strip(),
                        'weekly_teaching_load': (f_loads[i] if i < len(f_loads) else '').strip(),
                    })
                data['faculty_members'] = fac_rows

            if 'office_rows_present' in request.POST:
                o_cats = request.POST.getlist('office_category')
                o_locs = request.POST.getlist('office_location')
                o_areas = request.POST.getlist('office_area_sqm')
                o_occs = request.POST.getlist('office_occupants')
                o_notes = request.POST.getlist('office_notes')
                office_rows = []
                for i, loc in enumerate(o_locs):
                    loc_clean = (loc or '').strip()
                    if not loc_clean:
                        continue
                    office_rows.append({
                        'category': (o_cats[i] if i < len(o_cats) else 'مكاتب قيادة وهيئة تدريس').strip(),
                        'location': loc_clean,
                        'area_sqm': (o_areas[i] if i < len(o_areas) else '').strip(),
                        'occupants_count': (o_occs[i] if i < len(o_occs) else '').strip(),
                        'notes': (o_notes[i] if i < len(o_notes) else '').strip(),
                    })
                data['facilities_offices'] = office_rows

        ssr.preliminary_data = data
        ssr.save()

        # 3) حفظ كافة المعايير والمؤشرات + الشواهد المباشرة دفعة واحدة
        existing_responses = {
            r.indicator_id: r
            for r in SelfStudyIndicatorResponse.objects.filter(report=ssr)
        }
        ev_counts_by_ind = {}
        for ev in EvidenceDocument.objects.filter(application=application).values('indicator_id'):
            ev_counts_by_ind[ev['indicator_id']] = ev_counts_by_ind.get(ev['indicator_id'], 0) + 1

        prog_sector = AcademicSector.GENERAL
        if application.program_id and getattr(application.program, 'academic_sector', None):
            prog_sector = application.program.academic_sector

        all_req_ev_ids = []
        for cat in categories:
            for ind in cat.indicators.all():
                iid = ind.id
                likert_raw = request.POST.get(f'ind_likert_{iid}', '').strip()
                comp_raw = request.POST.get(f'ind_compliance_{iid}', '').strip()
                just_val = request.POST.get(f'ind_justification_{iid}', '').strip()
                str_val = request.POST.get(f'ind_strengths_{iid}', '').strip()
                gap_val = request.POST.get(f'ind_gaps_{iid}', '').strip()
                corr_val = request.POST.get(f'ind_corrective_{iid}', '').strip()
                resp_party = request.POST.get(f'ind_responsible_{iid}', '').strip()

                likert_val = int(likert_raw) if likert_raw.isdigit() and int(likert_raw) in (1, 2, 3, 4, 5) else None
                comp_val = comp_raw if comp_raw in valid_compliance else ''

                has_indicator_input = bool(
                    likert_val is not None or comp_val or just_val or str_val or gap_val or corr_val or resp_party
                )
                if has_indicator_input:
                    resp_obj = existing_responses.get(iid)
                    if resp_obj is None:
                        resp_obj = SelfStudyIndicatorResponse(report=ssr, indicator=ind)
                    if likert_val is not None:
                        resp_obj.institutional_likert_rating = likert_val
                        # مزامنة مستوى الاستيفاء المكافئ لعرض موحّد في التقارير
                        if not comp_val:
                            if likert_val >= 5:
                                resp_obj.compliance_level = SelfStudyIndicatorResponse.ComplianceLevel.MET
                            elif likert_val >= 3:
                                resp_obj.compliance_level = SelfStudyIndicatorResponse.ComplianceLevel.PARTIALLY_MET
                            else:
                                resp_obj.compliance_level = SelfStudyIndicatorResponse.ComplianceLevel.NOT_MET
                    if comp_val:
                        resp_obj.compliance_level = comp_val
                    resp_obj.justification = just_val
                    resp_obj.strengths = str_val
                    resp_obj.gaps_and_weaknesses = gap_val
                    resp_obj.corrective_actions = corr_val
                    if hasattr(resp_obj, 'responsible_party'):
                        resp_obj.responsible_party = resp_party
                    resp_obj.save()
                    existing_responses[iid] = resp_obj
                    saved_indicators += 1

                # ربط شاهد مباشر للمؤشر إن وُجد عنوان أو ملف أو رابط
                ev_title = request.POST.get(f'ind_ev_title_{iid}', '').strip()
                ev_file = request.FILES.get(f'ind_ev_file_{iid}')
                ev_url = request.POST.get(f'ind_ev_url_{iid}', '').strip()
                if ev_title or ev_file or ev_url:
                    if not ev_title:
                        ev_title = ev_file.name if ev_file else f"شاهد مرتبط بالمؤشر {ind.code}"
                    sha_hex = ''
                    size_bytes = 0
                    mime = ''
                    if ev_file:
                        size_bytes = ev_file.size
                        mime = getattr(ev_file, 'content_type', '') or ''
                        hasher = hashlib.sha256()
                        for chunk in ev_file.chunks():
                            hasher.update(chunk)
                        sha_hex = hasher.hexdigest()
                        ev_file.seek(0)
                    ev_seq = ev_counts_by_ind.get(iid, 0) + 1
                    ev_counts_by_ind[iid] = ev_seq
                    EvidenceDocument.objects.create(
                        application=application,
                        indicator=ind,
                        code=f"EV-{ind.code}-{ev_seq:02d}",
                        title=ev_title,
                        document_file=ev_file,
                        sha256_hash=sha_hex,
                        file_size_bytes=size_bytes,
                        mime_type=mime,
                        external_url=ev_url,
                    )
                    saved_inline_evidences += 1

            for rev in cat.required_evidences.filter(is_active=True):
                if (
                    application.track == AccreditationTrackType.PROGRAMMATIC
                    and rev.applicable_sector != AcademicSector.GENERAL
                    and prog_sector != AcademicSector.GENERAL
                    and rev.applicable_sector != prog_sector
                ):
                    continue
                all_req_ev_ids.append(rev)

        # 4) حفظ كافة الشواهد المرجعية المرقّمة دفعة واحدة
        existing_checklist = {
            c.required_evidence_id: c
            for c in SelfStudyEvidenceChecklistItem.objects.filter(application=application)
        }
        for rev in all_req_ev_ids:
            rid = rev.id
            av_raw = request.POST.get(f'req_avail_{rid}', '').strip()
            ref_raw = request.POST.get(f'req_ref_{rid}', '').strip()
            notes_raw = request.POST.get(f'req_notes_{rid}', '').strip()
            req_file = request.FILES.get(f'req_file_{rid}')

            if av_raw in valid_avail or ref_raw or notes_raw or req_file:
                item = existing_checklist.get(rid)
                default_ref = f"مرفق رقم ({rev.attachment_number})" if rev.attachment_number else rev.code
                final_av = av_raw if av_raw in valid_avail else (
                    item.availability if item else SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE
                )
                final_ref = ref_raw or (item.attachment_ref if item and item.attachment_ref else default_ref)
                if item is None:
                    item = SelfStudyEvidenceChecklistItem(
                        application=application,
                        required_evidence=rev,
                        availability=final_av,
                        attachment_ref=final_ref,
                        university_notes=notes_raw,
                    )
                else:
                    item.availability = final_av
                    item.attachment_ref = final_ref
                    item.university_notes = notes_raw
                if req_file:
                    item.evidence_file = req_file
                item.save()
                existing_checklist[rid] = item
                saved_checklist += 1

        record_audit_log(
            user=request.user,
            action='SSR_UNIFIED_SAVE_ALL',
            target_model='SelfStudyReport',
            target_id=ssr.pk,
            details=(
                f"حفظ شامل موحّد لاستمارة التقييم الذاتي ({application.application_number}): "
                f"مؤشرات محفوظة ({saved_indicators}) | شواهد مرجعية محدثة ({saved_checklist}) | "
                f"شواهد مباشرة مضافة ({saved_inline_evidences})."
            ),
            request=request,
        )

    messages.success(
        request,
        f"تم حفظ جميع بيانات استمارة التقييم الذاتي والجداول التمهيدية دفعة واحدة بنجاح "
        f"(المؤشرات المحفوظة: {saved_indicators} | الشواهد المرجعية المحدّثة: {saved_checklist} | الشواهد المباشرة المرفوعة: {saved_inline_evidences})."
    )
    return redirect('accreditation:caqa_phase2_workspace', pk=pk)
