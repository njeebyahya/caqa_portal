"""
أدوات نظام ضمان الجودة الداخلي للجامعات (دليل نظام الجودة والاعتماد الأكاديمي أبريل 2022):
1. ملف مركز التطوير وضمان الجودة الجامعي والوحدات الـ 5 الإلزامية (القرار الوزاري 16/2020 — ص11–14).
2. مصفوفة مخرجات التعلم المستهدفة للبرنامج الأكاديمي (PILOs — المجالات الـ 4 — ص41).
3. جدول خطة التحسين الذاتية الرسمي ذي الأعمدة السبعة (ص51).
"""
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponseForbidden, HttpResponseNotAllowed

from apps.accounts.models import User, record_audit_log
from .models import (
    Institution,
    AcademicProgram,
    InstitutionQACenterProfile,
    ProgramLearningOutcome,
    InternalImprovementPlanItem,
)


COUNCIL_OVERSIGHT_ROLES = [
    User.Roles.COUNCIL_CHAIRMAN,
    User.Roles.COUNCIL_VICE_CHAIRMAN,
    User.Roles.BOARD_MEMBER,
    User.Roles.COUNCIL_SECRETARY_GENERAL,
    User.Roles.DG_ACCREDITATION,
    User.Roles.DG_QUALITY,
    User.Roles.ADMIN,
]


def _can_edit_internal_qa(user, institution):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return bool(
        user.institution_id == institution.id
        and user.role in [
            User.Roles.UNIVERSITY_PRESIDENT,
            User.Roles.INSTITUTION_OFFICER,
            User.Roles.COLLEGE_DEAN,
            User.Roles.COLLEGE_QUALITY_OFFICER,
        ]
    )


def _can_view_internal_qa(user, institution):
    if _can_edit_internal_qa(user, institution):
        return True
    if not user or not user.is_authenticated:
        return False
    if user.role in COUNCIL_OVERSIGHT_ROLES:
        return True
    # السماح لفريق المراجعين الخارجيين أو لجان المرحلة (ب) و(ت) المكلّفة بأحد طلبات هذه المؤسسة بالاطلاع للقراءة فقط (دون تعديل)
    if user.role == User.Roles.EXTERNAL_REVIEWER:
        from django.db.models import Q
        from apps.accreditation.models import AccreditationApplication
        return AccreditationApplication.objects.filter(
            institution=institution
        ).filter(
            Q(review_team__chairperson=user)
            | Q(review_team__members__user=user)
            | Q(panel_proposals__proposed_members__user=user)
            | Q(preliminary_desk_team__chair_user=user)
            | Q(preliminary_desk_team__members=user)
            | Q(readiness_verification_committee__chair_user=user)
            | Q(readiness_verification_committee__members=user)
            | Q(council_coordinator=user)
        ).exists()
    return False


@login_required
def internal_qa_hub(request, inst_pk):
    """المركز الموحد لأدوات الجودة الداخلية للجامعة (القرار 16/2020 + PILOs ص41 + خطة التحسين 7 أعمدة ص51)."""
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _can_view_internal_qa(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك: أدوات الجودة الداخلية مخصصة لقيادة وكوادر الجودة بالجامعة المعنية أو إشراف المجلس.")

    qa_profile, _ = InstitutionQACenterProfile.objects.get_or_create(institution=institution)
    programs = AcademicProgram.objects.filter(college__institution=institution).select_related('college').order_by('name')
    pilos = ProgramLearningOutcome.objects.filter(program__college__institution=institution).select_related('program__college')
    improvement_items = InternalImprovementPlanItem.objects.filter(institution=institution).select_related('program')

    context = {
        'institution': institution,
        'qa_profile': qa_profile,
        'programs': programs,
        'pilos': pilos,
        'improvement_items': improvement_items,
        'can_edit': _can_edit_internal_qa(request.user, institution),
        'pilo_domains': ProgramLearningOutcome.OutcomeDomain.choices,
        'item_statuses': InternalImprovementPlanItem.ItemStatus.choices,
    }
    return render(request, 'institutions/internal_qa_hub.html', context)


@login_required
def save_qa_center_profile(request, inst_pk):
    """حفظ وتحديث بيانات مركز ضمان الجودة والوحدات الخمس الإلزامية (قرار 16/2020)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _can_edit_internal_qa(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك بتعديل ملف مركز ضمان الجودة لهذه المؤسسة.")

    qa_profile, _ = InstitutionQACenterProfile.objects.get_or_create(institution=institution)
    qa_profile.center_name = request.POST.get('center_name', '').strip() or qa_profile.center_name
    qa_profile.establishment_decree_number = request.POST.get('establishment_decree_number', '').strip()
    est_date = request.POST.get('establishment_date', '').strip()
    if est_date:
        qa_profile.establishment_date = est_date
    qa_profile.director_name = request.POST.get('director_name', '').strip()

    qa_profile.unit_academic_accreditation_active = bool(request.POST.get('unit_academic_accreditation_active'))
    qa_profile.unit_academic_accreditation_head = request.POST.get('unit_academic_accreditation_head', '').strip()
    qa_profile.unit_training_development_active = bool(request.POST.get('unit_training_development_active'))
    qa_profile.unit_training_development_head = request.POST.get('unit_training_development_head', '').strip()
    qa_profile.unit_measurement_evaluation_active = bool(request.POST.get('unit_measurement_evaluation_active'))
    qa_profile.unit_measurement_evaluation_head = request.POST.get('unit_measurement_evaluation_head', '').strip()
    qa_profile.unit_studies_research_active = bool(request.POST.get('unit_studies_research_active'))
    qa_profile.unit_studies_research_head = request.POST.get('unit_studies_research_head', '').strip()
    qa_profile.unit_info_systems_db_active = bool(request.POST.get('unit_info_systems_db_active'))
    qa_profile.unit_info_systems_db_head = request.POST.get('unit_info_systems_db_head', '').strip()
    qa_profile.updated_by = request.user
    qa_profile.save()

    record_audit_log(
        user=request.user,
        action='QA_CENTER_PROFILE_UPDATED',
        target_model='InstitutionQACenterProfile',
        target_id=qa_profile.pk,
        details=f"تحديث ملف مركز ضمان الجودة لـ ({institution.name}) — الوحدات المفعلة: {qa_profile.active_units_count}/5.",
        request=request,
    )
    messages.success(request, f"تم تحديث ملف مركز ضمان الجودة بنجاح (نسبة استيفاء الوحدات الـ 5 لقرار 16/2020: {qa_profile.compliance_percent}%).")
    return redirect('institutions:internal_qa_hub', inst_pk=inst_pk)


@login_required
def add_program_pilo(request, inst_pk):
    """إضافة ناتج تعلم مستهدف للبرنامج (PILO — ص41)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _can_edit_internal_qa(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك بإضافة نواتج التعلم لهذه المؤسسة.")

    prog_id = request.POST.get('program_id', '').strip()
    domain = request.POST.get('domain', '').strip()
    code = request.POST.get('code', '').strip().upper()
    statement = request.POST.get('statement', '').strip()
    teaching = request.POST.get('teaching_strategies', '').strip()
    assessment = request.POST.get('assessment_methods', '').strip()
    courses = request.POST.get('mapped_courses', '').strip()

    program = AcademicProgram.objects.filter(pk=int(prog_id), college__institution=institution).first() if prog_id.isdigit() else None
    if not program or domain not in dict(ProgramLearningOutcome.OutcomeDomain.choices) or not code or not statement:
        messages.error(request, "يرجى تحديد البرنامج والمجال ورمز وصياغة ناتج التعلم (PILO).")
        return redirect('institutions:internal_qa_hub', inst_pk=inst_pk)

    pilo, _ = ProgramLearningOutcome.objects.update_or_create(
        program=program,
        code=code,
        defaults={
            'domain': domain,
            'statement': statement,
            'teaching_strategies': teaching,
            'assessment_methods': assessment,
            'mapped_courses': courses,
            'created_by': request.user,
        },
    )
    messages.success(request, f"تم حفظ ناتج التعلم ({pilo.code}) للبرنامج ({program.name}) بنجاح.")
    return redirect('institutions:internal_qa_hub', inst_pk=inst_pk)


@login_required
def add_internal_improvement_item(request, inst_pk):
    """إضافة بند في جدول خطة التحسين الذاتية ذي الأعمدة السبعة (دليل أبريل 2022 ص51)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _can_edit_internal_qa(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك بإضافة بنود خطة التحسين الذاتية لهذه المؤسسة.")

    prog_id = request.POST.get('program_id', '').strip()
    program = AcademicProgram.objects.filter(pk=int(prog_id), college__institution=institution).first() if prog_id.isdigit() else None

    standard_field = request.POST.get('standard_field', '').strip()
    weakness_point = request.POST.get('weakness_point', '').strip()
    required_improvement = request.POST.get('required_improvement', '').strip()
    implementation_activities = request.POST.get('implementation_activities', '').strip()
    performance_indicator = request.POST.get('performance_indicator', '').strip()
    responsible_party = request.POST.get('responsible_party', '').strip()
    target_timeframe = request.POST.get('target_timeframe', '').strip()
    start_date_raw = request.POST.get('start_date', '').strip()
    end_date_raw = request.POST.get('end_date', '').strip()
    required_resources = request.POST.get('required_resources', '').strip()
    status = request.POST.get('status', InternalImprovementPlanItem.ItemStatus.PLANNED).strip()

    from datetime import date as _date
    start_date = None
    end_date = None
    if start_date_raw:
        try:
            start_date = _date.fromisoformat(start_date_raw)
        except ValueError:
            start_date = None
    if end_date_raw:
        try:
            end_date = _date.fromisoformat(end_date_raw)
        except ValueError:
            end_date = None

    if not target_timeframe:
        if start_date and end_date:
            target_timeframe = f"{start_date.isoformat()} إلى {end_date.isoformat()}"
        elif start_date:
            target_timeframe = f"من {start_date.isoformat()}"
        elif end_date:
            target_timeframe = f"حتى {end_date.isoformat()}"

    if not all([standard_field, required_improvement, implementation_activities, performance_indicator, responsible_party, target_timeframe]):
        messages.error(request, "يرجى استيفاء الأعمدة الأساسية لجدول خطة التحسين (جوانب التحسين، مقترحات التحسين، آليات التنفيذ، مؤشرات التنفيذ، فترة التنفيذ، والجهة المسؤولة).")
        return redirect('institutions:internal_qa_hub', inst_pk=inst_pk)

    InternalImprovementPlanItem.objects.create(
        institution=institution,
        program=program,
        standard_field=standard_field,
        weakness_point=weakness_point,
        required_improvement=required_improvement,
        implementation_activities=implementation_activities,
        performance_indicator=performance_indicator,
        responsible_party=responsible_party,
        target_timeframe=target_timeframe,
        start_date=start_date,
        end_date=end_date,
        required_resources=required_resources,
        status=status if status in dict(InternalImprovementPlanItem.ItemStatus.choices) else InternalImprovementPlanItem.ItemStatus.PLANNED,
        created_by=request.user,
    )
    messages.success(request, "تمت إضافة بند خطة التحسين الذاتية (الأعمدة السبعة الرسمية — ص51) بنجاح.")
    return redirect('institutions:internal_qa_hub', inst_pk=inst_pk)
