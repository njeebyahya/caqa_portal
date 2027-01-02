"""
أدوات نظام ضمان الجودة الداخلي للجامعات والكليات (دليل نظام الجودة والاعتماد الأكاديمي أبريل 2022 + معيار 9 المؤسسي ص22 + معيار 8 البرامجي ص19):
==========================================================================================================================================
1. مستوى الجامعة ككل (مركز التطوير وضمان الجودة الجامعي — القرار الوزاري 16/2020 — الوحدات الخمس الإلزامية ص31):
   - الصلاحية الحصرية للتعديل والاعتماد والإشراف: عميد مركز ضمان الجودة بالجامعة (INSTITUTION_OFFICER) + رئيس الجامعة (UNIVERSITY_PRESIDENT).
   - يشرف على وحدات الجودة بالكليات، يراجع ويعتمد/يرجع ملفات الوحدات ومصفوفة PILOs وخطط التحسين الـ 7 أعمدة.

2. مستوى الكلية (وحدة ضمان الجودة بالكلية — معيار 8-2 البرامجي ص19 + معيار 9-1 المؤسسي ص22):
   - الصلاحية الحصرية داخل حدود كليته وبرامجه فقط: مسؤول وحدة الجودة بالكلية (COLLEGE_QUALITY_OFFICER) + عميد الكلية (COLLEGE_DEAN).
   - محظور عليه بـ 403 تعديل ملف مركز جودة الجامعة (قرار 16/2020) أو تعديل/إضافة بيانات أي كلية أو برنامج خارج كليته.
   - يصادق عميد الكلية على ملف وحدة جودة كليته ويرفعه للاعتماد المركزي من مركز ضمان الجودة بالجامعة.
"""
from datetime import date as _date

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db.models import Q
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import Notification, User, record_audit_log
from .models import (
    AcademicProgram,
    College,
    CollegeQAUnitProfile,
    Institution,
    InstitutionQACenterProfile,
    InternalImprovementPlanItem,
    ProgramLearningOutcome,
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

UNIVERSITY_QA_ROLES = [
    User.Roles.UNIVERSITY_PRESIDENT,
    User.Roles.INSTITUTION_OFFICER,
]

COLLEGE_QA_ROLES = [
    User.Roles.COLLEGE_DEAN,
    User.Roles.COLLEGE_QUALITY_OFFICER,
]


# ==============================================================================
# Strict Two-Tier RBAC Helpers (University QA Center vs. College QA Unit)
# ==============================================================================
def _is_university_qa_manager(user, institution):
    """صلاحية إدارة مركز الجودة الجامعي (قرار 16/2020) والإشراف والاعتماد على كافة الكليات."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return bool(
        user.institution_id == institution.id
        and user.role in UNIVERSITY_QA_ROLES
    )


def _is_college_qa_manager(user, college):
    """صلاحية إدارة وحدة الجودة بالكلية وبرامجها فقط (معيار 8-2)."""
    if not user or not user.is_authenticated or not college:
        return False
    if user.is_superuser:
        return True
    if user.institution_id != college.institution_id:
        return False
    if user.role in COLLEGE_QA_ROLES and user.college_id == college.id:
        return True
    return False


def _is_college_dean(user, college):
    if not user or not user.is_authenticated or not college:
        return False
    if user.is_superuser:
        return True
    return bool(
        user.institution_id == college.institution_id
        and user.role == User.Roles.COLLEGE_DEAN
        and user.college_id == college.id
    )


def _is_assigned_external_reviewer(user, institution):
    if not user or not user.is_authenticated or user.role != User.Roles.EXTERNAL_REVIEWER:
        return False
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


def _can_view_internal_qa(user, institution):
    """صلاحية الاطلاع على مركز الجودة الداخلي للجامعة."""
    if not user or not user.is_authenticated:
        return False
    if _is_university_qa_manager(user, institution):
        return True
    if user.institution_id == institution.id and user.role in COLLEGE_QA_ROLES:
        return True
    if user.role in COUNCIL_OVERSIGHT_ROLES:
        return True
    return _is_assigned_external_reviewer(user, institution)


def _can_view_college_qa(user, college):
    """صلاحية الاطلاع على وحدة ضمان الجودة لكلية محددة."""
    if not user or not user.is_authenticated or not college:
        return False
    institution = college.institution
    if _is_university_qa_manager(user, institution):
        return True
    if _is_college_qa_manager(user, college):
        return True
    if user.role in COUNCIL_OVERSIGHT_ROLES:
        return True
    return _is_assigned_external_reviewer(user, institution)


def _can_edit_program_qa(user, program):
    """هل يحق للمستخدم تعديل PILOs أو بنود تحسين لبرنامج محدد؟"""
    if not program:
        return False
    college = program.college
    institution = college.institution
    if _is_university_qa_manager(user, institution):
        return True
    return _is_college_qa_manager(user, college)


def _can_edit_improvement_item(user, item):
    """التحقق الصارم من نطاق تعديل/تحديث/حذف بند خطة التحسين الـ 7 أعمدة."""
    if _is_university_qa_manager(user, item.institution):
        return True
    if item.scope_level == InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL:
        return False
    item_college = item.college or (item.program.college if item.program_id else None)
    if not item_college:
        return False
    return _is_college_qa_manager(user, item_college)


def _notify_users(users_qs, title, message, link=''):
    for u in users_qs:
        try:
            Notification.objects.create(
                recipient=u,
                title=title,
                message=message,
                url=link,
            )
        except Exception:
            pass


def _redirect_back_qa(request, inst_pk, fallback_college_id=None, tab=''):
    next_url = (request.POST.get('next') or request.GET.get('next') or '').strip()
    if next_url.startswith('/institutions/'):
        return redirect(next_url)
    if fallback_college_id:
        url = reverse('institutions:college_internal_qa_hub', args=[inst_pk, fallback_college_id])
    else:
        url = reverse('institutions:internal_qa_hub', args=[inst_pk])
    if tab:
        sep = '&' if '?' in url else '?'
        url = f"{url}{sep}tab={tab}"
    return redirect(url)


def _parse_iso_date(raw_str):
    raw = (raw_str or '').strip()
    if not raw:
        return None
    try:
        return _date.fromisoformat(raw)
    except ValueError:
        return None


# ==============================================================================
# 1. University QA Center Hub (قرار 16/2020 + إشراف الكليات + PILOs + خطة 7 أعمدة)
# ==============================================================================
@login_required
def internal_qa_hub(request, inst_pk):
    """المركز الموحد لنظام ضمان الجودة الداخلي للجامعة (قرار 16/2020 + إشراف وحدات الكليات + PILOs + خطة 7 أعمدة)."""
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _can_view_internal_qa(request.user, institution):
        return HttpResponseForbidden(
            "غير مصرح لك: أدوات الجودة الداخلية مخصصة لقيادة وكوادر الجودة بالجامعة المعنية أو إشراف المجلس."
        )

    is_univ_mgr = _is_university_qa_manager(request.user, institution)
    is_college_user = (
        not is_univ_mgr
        and request.user.institution_id == institution.id
        and request.user.role in COLLEGE_QA_ROLES
        and bool(request.user.college_id)
    )

    # توجيه ذكي لمسؤول جودة الكلية أو عميد الكلية إلى بوابة وحدته ما لم يطلب صراحة عرض المركز للقراءة فقط
    if is_college_user and request.GET.get('view') != 'center':
        return redirect('institutions:college_internal_qa_hub', inst_pk=institution.pk, col_pk=request.user.college_id)

    qa_profile, _ = InstitutionQACenterProfile.objects.get_or_create(institution=institution)
    colleges = list(College.objects.filter(institution=institution).order_by('name'))
    college_units_map = {
        u.college_id: u
        for u in CollegeQAUnitProfile.objects.filter(college__institution=institution).select_related('college', 'dean_endorsed_by', 'center_reviewed_by')
    }

    programs = AcademicProgram.objects.filter(college__institution=institution).select_related('college').order_by('college__name', 'name')
    pilos_qs = ProgramLearningOutcome.objects.filter(program__college__institution=institution).select_related('program__college', 'reviewed_by')
    items_qs = InternalImprovementPlanItem.objects.filter(institution=institution).select_related('program__college', 'college', 'reviewed_by', 'created_by')

    # فلاتر اختيارية للجامعة
    filter_college_id = (request.GET.get('college') or '').strip()
    filter_program_id = (request.GET.get('program') or '').strip()
    filter_scope = (request.GET.get('scope') or '').strip()
    active_tab = (request.GET.get('tab') or 'center').strip()

    if filter_college_id.isdigit():
        pilos_filtered = pilos_qs.filter(program__college_id=int(filter_college_id))
        items_filtered = items_qs.filter(Q(college_id=int(filter_college_id)) | Q(program__college_id=int(filter_college_id)))
    else:
        pilos_filtered = pilos_qs
        items_filtered = items_qs

    if filter_program_id.isdigit():
        pilos_filtered = pilos_filtered.filter(program_id=int(filter_program_id))
        items_filtered = items_filtered.filter(program_id=int(filter_program_id))

    if filter_scope in dict(InternalImprovementPlanItem.ScopeLevel.choices):
        items_filtered = items_filtered.filter(scope_level=filter_scope)

    # لوحة إشراف وحدات الجودة بالكليات (لكل كلية: الوحدة + PILOs + خطة التحسين + نسبة الإنجاز)
    colleges_oversight = []
    approved_units_count = 0
    for col in colleges:
        unit = college_units_map.get(col.pk)
        col_pilos_cnt = pilos_qs.filter(program__college=col).count()
        col_items = items_qs.filter(Q(college=col) | Q(program__college=col))
        col_items_cnt = col_items.count()
        col_items_done = col_items.filter(status=InternalImprovementPlanItem.ItemStatus.COMPLETED).count()
        if unit and unit.center_review_status == CollegeQAUnitProfile.CenterReviewStatus.APPROVED_BY_CENTER:
            approved_units_count += 1
        colleges_oversight.append({
            'college': col,
            'unit': unit,
            'compliance_pct': unit.compliance_percent if unit else 0,
            'pilos_count': col_pilos_cnt,
            'items_count': col_items_cnt,
            'items_completed': col_items_done,
            'programs_count': programs.filter(college=col).count(),
        })

    # ملخص تغطية المجالات الأربعة (ص41) لكل برنامج
    domain_codes = [c for c, _ in ProgramLearningOutcome.OutcomeDomain.choices]
    program_pilo_matrix = []
    for prog in programs:
        counts = {dc: pilos_qs.filter(program=prog, domain=dc).count() for dc in domain_codes}
        covered = sum(1 for v in counts.values() if v > 0)
        program_pilo_matrix.append({
            'program': prog,
            'counts': counts,
            'total': sum(counts.values()),
            'covered_domains': covered,
        })

    context = {
        'institution': institution,
        'qa_profile': qa_profile,
        'colleges': colleges,
        'colleges_oversight': colleges_oversight,
        'approved_units_count': approved_units_count,
        'programs': programs,
        'program_pilo_matrix': program_pilo_matrix,
        'pilos': pilos_filtered,
        'pilos_total_count': pilos_qs.count(),
        'improvement_items': items_filtered,
        'items_total_count': items_qs.count(),
        'items_completed_count': items_qs.filter(status=InternalImprovementPlanItem.ItemStatus.COMPLETED).count(),
        'items_institutional_count': items_qs.filter(scope_level=InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL).count(),
        'can_edit': is_univ_mgr,
        'can_manage_center': is_univ_mgr,
        'is_college_user': is_college_user,
        'user_college_id': request.user.college_id,
        'active_tab': active_tab,
        'filter_college_id': filter_college_id,
        'filter_program_id': filter_program_id,
        'filter_scope': filter_scope,
        'pilo_domains': ProgramLearningOutcome.OutcomeDomain.choices,
        'item_statuses': InternalImprovementPlanItem.ItemStatus.choices,
        'scope_levels': InternalImprovementPlanItem.ScopeLevel.choices,
    }
    return render(request, 'institutions/internal_qa_hub.html', context)


# ==============================================================================
# 2. College QA Unit Hub (وحدة ضمان الجودة بالكلية — معزولة النطاق)
# ==============================================================================
@login_required
def college_internal_qa_hub(request, inst_pk, col_pk):
    """بوابة وحدة ضمان الجودة بالكلية (معيار 8-2 / 9-1): نطاق محصور ببرامج وخطط هذه الكلية فقط + عرض مرجعي لمركز الجامعة."""
    institution = get_object_or_404(Institution, pk=inst_pk)
    college = get_object_or_404(College, pk=col_pk, institution=institution)

    if not _can_view_college_qa(request.user, college):
        return HttpResponseForbidden(
            "غير مصرح لك: وحدة ضمان الجودة بهذه الكلية محصورة بمسؤول جودة الكلية وعميدها، أو مركز جودة الجامعة، أو إشراف المجلس."
        )

    qa_profile = InstitutionQACenterProfile.objects.filter(institution=institution).first()
    unit_profile, _ = CollegeQAUnitProfile.objects.get_or_create(
        college=college,
        defaults={
            'unit_name': f"وحدة ضمان الجودة والتطوير — {college.name}",
            'coordinator_name': (
                college.quality_officer_user.get_full_name()
                if getattr(college, 'quality_officer_user', None) else ''
            ),
        },
    )

    college_programs = AcademicProgram.objects.filter(college=college).order_by('name')
    college_pilos = ProgramLearningOutcome.objects.filter(program__college=college).select_related('program', 'reviewed_by')
    college_items = InternalImprovementPlanItem.objects.filter(
        institution=institution
    ).filter(
        Q(college=college) | Q(program__college=college)
    ).select_related('program', 'reviewed_by', 'created_by')

    institutional_support_items = InternalImprovementPlanItem.objects.filter(
        institution=institution,
        scope_level=InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL,
    )[:8]

    is_univ_mgr = _is_university_qa_manager(request.user, institution)
    is_col_mgr = _is_college_qa_manager(request.user, college)
    can_edit_college = is_col_mgr or is_univ_mgr
    can_dean_endorse = _is_college_dean(request.user, college)
    can_center_review = is_univ_mgr

    domain_codes = [c for c, _ in ProgramLearningOutcome.OutcomeDomain.choices]
    program_pilo_matrix = []
    for prog in college_programs:
        counts = {dc: college_pilos.filter(program=prog, domain=dc).count() for dc in domain_codes}
        program_pilo_matrix.append({
            'program': prog,
            'counts': counts,
            'total': sum(counts.values()),
            'covered_domains': sum(1 for v in counts.values() if v > 0),
            'missing_domains': [
                lbl for code, lbl in ProgramLearningOutcome.OutcomeDomain.choices if counts.get(code, 0) == 0
            ],
        })

    # حساب مؤشر الجاهزية الداخلية الخاص بالكلية (0–100%)
    unit_score = int(round((unit_profile.compliance_percent / 100.0) * 40))
    pilo_score = 30 if college_pilos.count() >= 4 else (15 + min(15, college_pilos.count() * 4) if college_pilos.count() else 0)
    imp_score = 30 if college_items.count() >= 3 else (15 + min(15, college_items.count() * 5) if college_items.count() else 0)
    college_readiness_pct = min(100, unit_score + pilo_score + imp_score)

    context = {
        'institution': institution,
        'college': college,
        'qa_profile': qa_profile,
        'unit_profile': unit_profile,
        'programs': college_programs,
        'program_pilo_matrix': program_pilo_matrix,
        'pilos': college_pilos,
        'improvement_items': college_items,
        'institutional_support_items': institutional_support_items,
        'college_readiness_pct': college_readiness_pct,
        'can_edit_college': can_edit_college,
        'can_dean_endorse': can_dean_endorse,
        'can_center_review': can_center_review,
        'is_univ_mgr': is_univ_mgr,
        'pilo_domains': ProgramLearningOutcome.OutcomeDomain.choices,
        'item_statuses': InternalImprovementPlanItem.ItemStatus.choices,
        'active_tab': (request.GET.get('tab') or 'unit').strip(),
    }
    return render(request, 'institutions/college_internal_qa_hub.html', context)


# ==============================================================================
# 3. University QA Center Profile Save (EXCLUSIVE to University QA Manager!)
# ==============================================================================
@login_required
def save_qa_center_profile(request, inst_pk):
    """حفظ وتحديث بيانات مركز ضمان الجودة والوحدات الخمس الإلزامية (قرار 16/2020) — حصرياً لمركز جودة الجامعة ورئيس الجامعة."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _is_university_qa_manager(request.user, institution):
        return HttpResponseForbidden(
            "غير مصرح لك: تعديل ملف مركز التطوير وضمان الجودة الجامعي (قرار 16/2020) والوحدات الـ 5 من الصلاحية الحصرية لعميد مركز ضمان الجودة بالجامعة أو رئيس الجامعة فقط."
        )

    qa_profile, _ = InstitutionQACenterProfile.objects.get_or_create(institution=institution)
    qa_profile.center_name = request.POST.get('center_name', '').strip() or qa_profile.center_name
    qa_profile.establishment_decree_number = request.POST.get('establishment_decree_number', '').strip()
    est_date = _parse_iso_date(request.POST.get('establishment_date'))
    if est_date:
        qa_profile.establishment_date = est_date
    qa_profile.director_name = request.POST.get('director_name', '').strip()
    qa_profile.annual_plan_summary = request.POST.get('annual_plan_summary', '').strip()
    qa_profile.institutional_graduate_attributes = request.POST.get('institutional_graduate_attributes', '').strip()

    if request.FILES.get('decree_document_file'):
        qa_profile.decree_document_file = request.FILES['decree_document_file']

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
    messages.success(
        request,
        f"تم تحديث ملف مركز ضمان الجودة الجامعي بنجاح (نسبة استيفاء الوحدات الـ 5 لقرار 16/2020: {qa_profile.compliance_percent}%)."
    )
    return _redirect_back_qa(request, inst_pk, tab='center')


# ==============================================================================
# 4. College QA Unit Save, Dean Endorsement, and Center Review/Approval
# ==============================================================================
@login_required
def save_college_qa_unit(request, inst_pk, col_pk):
    """حفظ وتحديث ملف وحدة ضمان الجودة بالكلية (لمسؤول جودة الكلية / عميد الكلية / مركز جودة الجامعة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    college = get_object_or_404(College, pk=col_pk, institution=institution)

    if not (_is_college_qa_manager(request.user, college) or _is_university_qa_manager(request.user, institution)):
        return HttpResponseForbidden(
            "غير مصرح لك: تعديل ملف وحدة ضمان الجودة بهذه الكلية محصور بكوادر الجودة في هذه الكلية أو مركز جودة الجامعة."
        )

    unit_profile, _ = CollegeQAUnitProfile.objects.get_or_create(college=college)
    unit_profile.unit_name = request.POST.get('unit_name', '').strip() or unit_profile.unit_name
    unit_profile.establishment_decree_number = request.POST.get('establishment_decree_number', '').strip()
    est_date = _parse_iso_date(request.POST.get('establishment_date'))
    if est_date:
        unit_profile.establishment_date = est_date
    unit_profile.coordinator_name = request.POST.get('coordinator_name', '').strip()
    unit_profile.department_committees_active = bool(request.POST.get('department_committees_active'))
    unit_profile.department_committees_summary = request.POST.get('department_committees_summary', '').strip()
    unit_profile.annual_plan_summary = request.POST.get('annual_plan_summary', '').strip()
    unit_profile.self_eval_reports_summary = request.POST.get('self_eval_reports_summary', '').strip()
    if request.FILES.get('decree_document_file'):
        unit_profile.decree_document_file = request.FILES['decree_document_file']
    unit_profile.updated_by = request.user
    unit_profile.save()

    record_audit_log(
        user=request.user,
        action='COLLEGE_QA_UNIT_UPDATED',
        target_model='CollegeQAUnitProfile',
        target_id=unit_profile.pk,
        details=f"تحديث ملف وحدة ضمان الجودة لكلية ({college.name}) — استيفاء: {unit_profile.compliance_percent}%.",
        request=request,
    )
    messages.success(request, f"تم حفظ ملف وحدة ضمان الجودة لكلية ({college.name}) بنجاح (الاستيفاء: {unit_profile.compliance_percent}%).")
    return _redirect_back_qa(request, inst_pk, fallback_college_id=college.pk, tab='unit')


@login_required
def dean_endorse_college_qa_unit(request, inst_pk, col_pk):
    """مصادقة عميد الكلية على ملف وحدة ضمان الجودة بالكلية ورفعه للاعتماد من مركز جودة الجامعة."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    college = get_object_or_404(College, pk=col_pk, institution=institution)

    if not _is_college_dean(request.user, college):
        return HttpResponseForbidden(
            "غير مصرح لك: مصادقة وحدة الجودة ورفعها لمركز جودة الجامعة صلاحية حصرية لعميد الكلية المعنية."
        )

    unit_profile, _ = CollegeQAUnitProfile.objects.get_or_create(college=college)
    unit_profile.dean_endorsed = True
    unit_profile.dean_endorsed_by = request.user
    unit_profile.dean_endorsed_at = timezone.now()
    unit_profile.dean_notes = request.POST.get('dean_notes', '').strip()
    unit_profile.center_review_status = CollegeQAUnitProfile.CenterReviewStatus.SUBMITTED_TO_CENTER
    unit_profile.save()

    center_users = User.objects.filter(
        institution=institution,
        role__in=UNIVERSITY_QA_ROLES,
        is_active=True,
    )
    _notify_users(
        center_users,
        title=f"رفع ملف وحدة ضمان الجودة — {college.name}",
        message=f"صادق عميد كلية ({college.name}) على ملف وحدة ضمان الجودة بالكلية ورفعه للاعتماد من مركز التطوير وضمان الجودة بالجامعة.",
        link=reverse('institutions:college_internal_qa_hub', args=[institution.pk, college.pk]),
    )
    record_audit_log(
        user=request.user,
        action='COLLEGE_QA_UNIT_DEAN_ENDORSED',
        target_model='CollegeQAUnitProfile',
        target_id=unit_profile.pk,
        details=f"مصادقة عميد كلية ({college.name}) على وحدة الجودة ورفعها لمركز الجودة بالجامعة.",
        request=request,
    )
    messages.success(request, f"تمت مصادقة عميد الكلية على ملف وحدة الجودة في ({college.name}) ورفعه لمركز جودة الجامعة بنجاح.")
    return _redirect_back_qa(request, inst_pk, fallback_college_id=college.pk, tab='unit')


@login_required
def center_review_college_qa_unit(request, inst_pk, col_pk):
    """مراجعة واعتماد أو إرجاع ملف وحدة الجودة بالكلية — حصرياً لمركز ضمان الجودة بالجامعة / رئيس الجامعة."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    college = get_object_or_404(College, pk=col_pk, institution=institution)

    if not _is_university_qa_manager(request.user, institution):
        return HttpResponseForbidden(
            "غير مصرح لك: اعتماد ومراجعة وحدات الجودة بالكليات من صلاحية عميد مركز ضمان الجودة بالجامعة أو رئيس الجامعة فقط."
        )

    unit_profile, _ = CollegeQAUnitProfile.objects.get_or_create(college=college)
    decision = (request.POST.get('decision') or '').strip().upper()
    notes = request.POST.get('center_review_notes', '').strip()

    if decision == 'APPROVE':
        unit_profile.center_review_status = CollegeQAUnitProfile.CenterReviewStatus.APPROVED_BY_CENTER
        status_label = "اعتماد"
    elif decision == 'RETURN':
        if not notes:
            messages.error(request, "يرجى تدوين ملاحظات وتوجيهات مركز الجودة عند إرجاع ملف الوحدة للتعديل.")
            return _redirect_back_qa(request, inst_pk, fallback_college_id=college.pk, tab='unit')
        unit_profile.center_review_status = CollegeQAUnitProfile.CenterReviewStatus.RETURNED_FOR_REVISION
        status_label = "إرجاع بملاحظات"
    else:
        messages.error(request, "قرار مراجعة غير صالح.")
        return _redirect_back_qa(request, inst_pk, fallback_college_id=college.pk, tab='unit')

    unit_profile.center_reviewed_by = request.user
    unit_profile.center_reviewed_at = timezone.now()
    unit_profile.center_review_notes = notes
    unit_profile.save()

    college_users = User.objects.filter(
        institution=institution,
        college=college,
        role__in=COLLEGE_QA_ROLES,
        is_active=True,
    )
    _notify_users(
        college_users,
        title=f"{status_label} ملف وحدة ضمان الجودة — {college.name}",
        message=f"قام مركز ضمان الجودة بالجامعة بـ ({status_label}) لملف وحدة الجودة بكلية ({college.name})." + (f" الملاحظات: {notes}" if notes else ""),
        link=reverse('institutions:college_internal_qa_hub', args=[institution.pk, college.pk]),
    )
    record_audit_log(
        user=request.user,
        action='COLLEGE_QA_UNIT_CENTER_REVIEWED',
        target_model='CollegeQAUnitProfile',
        target_id=unit_profile.pk,
        details=f"{status_label} وحدة الجودة لكلية ({college.name}) من مركز جودة الجامعة.",
        request=request,
    )
    messages.success(request, f"تم ({status_label}) لملف وحدة ضمان الجودة بكلية ({college.name}) وإشعار قيادة وجودة الكلية.")
    return _redirect_back_qa(request, inst_pk, tab='colleges')


# ==============================================================================
# 5. PILOs Matrix (ص41) — Strictly Scoped Add / Review / Delete
# ==============================================================================
@login_required
def add_program_pilo(request, inst_pk):
    """إضافة أو تحديث ناتج تعلم مستهدف للبرنامج (PILO — ص41) مع فرض عزل الكلية."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)

    prog_id = request.POST.get('program_id', '').strip()
    program = AcademicProgram.objects.filter(
        pk=int(prog_id),
        college__institution=institution,
    ).select_related('college').first() if prog_id.isdigit() else None

    if not program:
        messages.error(request, "يرجى اختيار برنامج أكاديمي صالح تابع للجامعة.")
        return _redirect_back_qa(request, inst_pk, tab='pilos')

    # Strict scope enforcement: College QA Officer / Dean ONLY for their own college!
    if not _can_edit_program_qa(request.user, program):
        return HttpResponseForbidden(
            "غير مصرح لك: لا يمكنك إضافة أو تعديل نواتج تعلم (PILOs) لبرنامج خارج نطاق كليتك."
        )

    domain = request.POST.get('domain', '').strip()
    code = request.POST.get('code', '').strip().upper()
    statement = request.POST.get('statement', '').strip()
    teaching = request.POST.get('teaching_strategies', '').strip()
    assessment = request.POST.get('assessment_methods', '').strip()
    courses = request.POST.get('mapped_courses', '').strip()
    nars_ref = request.POST.get('nars_alignment_ref', '').strip()

    if domain not in dict(ProgramLearningOutcome.OutcomeDomain.choices) or not code or not statement:
        messages.error(request, "يرجى تحديد المجال ورمز وصياغة ناتج التعلم (PILO).")
        return _redirect_back_qa(request, inst_pk, fallback_college_id=(program.college_id if not _is_university_qa_manager(request.user, institution) else None), tab='pilos')

    is_univ = _is_university_qa_manager(request.user, institution)
    pilo, _ = ProgramLearningOutcome.objects.update_or_create(
        program=program,
        code=code,
        defaults={
            'domain': domain,
            'statement': statement,
            'teaching_strategies': teaching,
            'assessment_methods': assessment,
            'mapped_courses': courses,
            'nars_alignment_ref': nars_ref,
            'review_status': ProgramLearningOutcome.ReviewStatus.APPROVED if is_univ else ProgramLearningOutcome.ReviewStatus.PENDING,
            'reviewed_by': request.user if is_univ else None,
            'reviewed_at': timezone.now() if is_univ else None,
            'created_by': request.user,
        },
    )
    messages.success(request, f"تم حفظ ناتج التعلم ({pilo.code}) للبرنامج ({program.name}) بنجاح.")
    return _redirect_back_qa(
        request,
        inst_pk,
        fallback_college_id=(program.college_id if not is_univ else None),
        tab='pilos',
    )


@login_required
def review_program_pilo(request, inst_pk, pilo_pk):
    """اعتماد أو إرجاع ناتج تعلم (PILO) — حصرياً لمركز جودة الجامعة."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _is_university_qa_manager(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك: اعتماد نواتج التعلم من صلاحية مركز جودة الجامعة فقط.")

    pilo = get_object_or_404(ProgramLearningOutcome, pk=pilo_pk, program__college__institution=institution)
    decision = (request.POST.get('decision') or 'APPROVE').strip().upper()
    pilo.review_status = (
        ProgramLearningOutcome.ReviewStatus.APPROVED
        if decision == 'APPROVE'
        else ProgramLearningOutcome.ReviewStatus.NEEDS_REVISION
    )
    pilo.reviewed_by = request.user
    pilo.reviewed_at = timezone.now()
    pilo.review_notes = request.POST.get('review_notes', '').strip()
    pilo.save(update_fields=['review_status', 'reviewed_by', 'reviewed_at', 'review_notes'])
    messages.success(request, f"تم تحديث حالة اعتماد ناتج التعلم ({pilo.code}) بنجاح.")
    return _redirect_back_qa(request, inst_pk, tab='pilos')


@login_required
def delete_program_pilo(request, inst_pk, pilo_pk):
    """حذف ناتج تعلم (PILO) ضمن النطاق المصرح به فقط."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    pilo = get_object_or_404(ProgramLearningOutcome, pk=pilo_pk, program__college__institution=institution)
    if not _can_edit_program_qa(request.user, pilo.program):
        return HttpResponseForbidden("غير مصرح لك بحذف ناتج تعلم لبرنامج خارج نطاقك.")
    col_id = pilo.program.college_id
    code = pilo.code
    pilo.delete()
    messages.info(request, f"تم حذف ناتج التعلم ({code}).")
    is_univ = _is_university_qa_manager(request.user, institution)
    return _redirect_back_qa(request, inst_pk, fallback_college_id=(None if is_univ else col_id), tab='pilos')


# ==============================================================================
# 6. 7-Column Improvement Plan (ص51) — Strictly Scoped Add / Update / Review / Delete
# ==============================================================================
@login_required
def add_internal_improvement_item(request, inst_pk):
    """إضافة بند في جدول خطة التحسين الذاتية ذي الأعمدة السبعة (ص51) مع فرض عزل النطاق (جامعة vs كلية)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)

    is_univ = _is_university_qa_manager(request.user, institution)
    prog_id = request.POST.get('program_id', '').strip()
    col_id_raw = request.POST.get('college_id', '').strip()

    program = AcademicProgram.objects.filter(
        pk=int(prog_id),
        college__institution=institution,
    ).select_related('college').first() if prog_id.isdigit() else None

    target_college = None
    if program:
        target_college = program.college
    elif col_id_raw.isdigit():
        target_college = College.objects.filter(pk=int(col_id_raw), institution=institution).first()

    if not is_univ:
        # Must be college QA officer or dean of THIS institution with an assigned college
        if request.user.institution_id != institution.id or request.user.role not in COLLEGE_QA_ROLES or not request.user.college_id:
            return HttpResponseForbidden("غير مصرح لك بإضافة بنود خطة التحسين الذاتية لهذه المؤسسة.")
        user_college = get_object_or_404(College, pk=request.user.college_id, institution=institution)
        # If they tried to target another college or institutional-level explicitly
        if target_college and target_college.id != user_college.id:
            return HttpResponseForbidden("غير مصرح لك: لا يمكنك إضافة بند تحسين لكلية أو برنامج خارج نطاق كليتك.")
        if (request.POST.get('scope_level') or '').strip().upper() == InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL:
            return HttpResponseForbidden("غير مصرح لك: بنود خطة التحسين المؤسسية العامة على مستوى الجامعة من صلاحية مركز جودة الجامعة فقط.")
        target_college = user_college

    standard_field = request.POST.get('standard_field', '').strip()
    weakness_point = request.POST.get('weakness_point', '').strip()
    required_improvement = request.POST.get('required_improvement', '').strip()
    implementation_activities = request.POST.get('implementation_activities', '').strip()
    performance_indicator = request.POST.get('performance_indicator', '').strip()
    responsible_party = request.POST.get('responsible_party', '').strip()
    target_timeframe = request.POST.get('target_timeframe', '').strip()
    start_date = _parse_iso_date(request.POST.get('start_date'))
    end_date = _parse_iso_date(request.POST.get('end_date'))
    required_resources = request.POST.get('required_resources', '').strip()
    status = request.POST.get('status', InternalImprovementPlanItem.ItemStatus.PLANNED).strip()

    if not target_timeframe:
        if start_date and end_date:
            target_timeframe = f"{start_date.isoformat()} إلى {end_date.isoformat()}"
        elif start_date:
            target_timeframe = f"من {start_date.isoformat()}"
        elif end_date:
            target_timeframe = f"حتى {end_date.isoformat()}"

    if not all([standard_field, required_improvement, implementation_activities, performance_indicator, responsible_party, target_timeframe]):
        messages.error(request, "يرجى استيفاء الأعمدة الأساسية لجدول خطة التحسين (جوانب التحسين، مقترحات التحسين، آليات التنفيذ، مؤشرات التنفيذ، فترة التنفيذ، والجهة المسؤولة).")
        return _redirect_back_qa(request, inst_pk, fallback_college_id=(None if is_univ else target_college.pk), tab='plan')

    try:
        progress_pct = max(0, min(100, int(request.POST.get('progress_percent') or 0)))
    except ValueError:
        progress_pct = 0

    item = InternalImprovementPlanItem.objects.create(
        institution=institution,
        college=target_college,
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
        progress_percent=progress_pct,
        completion_evidence_file=request.FILES.get('completion_evidence_file'),
        completion_notes=request.POST.get('completion_notes', '').strip(),
        review_status=InternalImprovementPlanItem.ReviewStatus.APPROVED if is_univ else InternalImprovementPlanItem.ReviewStatus.PENDING,
        reviewed_by=request.user if is_univ else None,
        reviewed_at=timezone.now() if is_univ else None,
        created_by=request.user,
    )
    messages.success(request, f"تمت إضافة بند خطة التحسين الذاتية ({item.get_scope_level_display()}) بنجاح.")
    return _redirect_back_qa(
        request,
        inst_pk,
        fallback_college_id=(None if is_univ else target_college.pk),
        tab='plan',
    )


@login_required
def update_internal_improvement_item(request, inst_pk, item_pk):
    """تحديث حالة ونسبة إنجاز بند التحسين ورفع شاهد الإنجاز ضمن النطاق المصرح به."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    item = get_object_or_404(InternalImprovementPlanItem, pk=item_pk, institution=institution)

    if not _can_edit_improvement_item(request.user, item):
        return HttpResponseForbidden("غير مصرح لك بتحديث بند خطة تحسين خارج نطاقك.")

    new_status = (request.POST.get('status') or item.status).strip()
    if new_status in dict(InternalImprovementPlanItem.ItemStatus.choices):
        item.status = new_status
    try:
        if request.POST.get('progress_percent') not in (None, ''):
            item.progress_percent = max(0, min(100, int(request.POST.get('progress_percent'))))
    except ValueError:
        pass
    if 'completion_notes' in request.POST:
        item.completion_notes = request.POST.get('completion_notes', '').strip()
    if request.FILES.get('completion_evidence_file'):
        item.completion_evidence_file = request.FILES['completion_evidence_file']
    item.save()

    messages.success(request, f"تم تحديث حالة تنفيذ البند ({item.standard_field}) بنسبة إنجاز {item.progress_percent}%.")
    is_univ = _is_university_qa_manager(request.user, institution)
    return _redirect_back_qa(request, inst_pk, fallback_college_id=(None if is_univ else item.college_id), tab='plan')


@login_required
def review_internal_improvement_item(request, inst_pk, item_pk):
    """اعتماد أو إرجاع بند تحسين من مركز جودة الجامعة (حصرياً لمركز جودة الجامعة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    if not _is_university_qa_manager(request.user, institution):
        return HttpResponseForbidden("غير مصرح لك: اعتماد بنود خطط التحسين من صلاحية مركز جودة الجامعة فقط.")

    item = get_object_or_404(InternalImprovementPlanItem, pk=item_pk, institution=institution)
    decision = (request.POST.get('decision') or 'APPROVE').strip().upper()
    item.review_status = (
        InternalImprovementPlanItem.ReviewStatus.APPROVED
        if decision == 'APPROVE'
        else InternalImprovementPlanItem.ReviewStatus.NEEDS_REVISION
    )
    item.reviewed_by = request.user
    item.reviewed_at = timezone.now()
    item.center_review_notes = request.POST.get('center_review_notes', '').strip()
    item.save(update_fields=['review_status', 'reviewed_by', 'reviewed_at', 'center_review_notes'])
    messages.success(request, f"تم تحديث اعتماد مركز الجودة لبند التحسين ({item.standard_field}).")
    return _redirect_back_qa(request, inst_pk, tab='plan')


@login_required
def delete_internal_improvement_item(request, inst_pk, item_pk):
    """حذف بند خطة تحسين ضمن النطاق المصرح به فقط."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    institution = get_object_or_404(Institution, pk=inst_pk)
    item = get_object_or_404(InternalImprovementPlanItem, pk=item_pk, institution=institution)
    if not _can_edit_improvement_item(request.user, item):
        return HttpResponseForbidden("غير مصرح لك بحذف بند خطة تحسين خارج نطاقك.")
    col_id = item.college_id
    label = item.standard_field
    item.delete()
    messages.info(request, f"تم حذف بند خطة التحسين ({label}).")
    is_univ = _is_university_qa_manager(request.user, institution)
    return _redirect_back_qa(request, inst_pk, fallback_college_id=(None if is_univ else col_id), tab='plan')


# ==============================================================================
# 7. Official Printable A4 Internal QA Report (University OR Single College)
# ==============================================================================
@login_required
def internal_qa_report_print(request, inst_pk):
    """التقرير الرسمي القابل للطباعة A4 لنظام ضمان الجودة الداخلي (شامل للجامعة أو مخصص لكلية محددة)."""
    institution = get_object_or_404(Institution, pk=inst_pk)
    col_id = (request.GET.get('college_id') or '').strip()
    target_college = None

    if col_id.isdigit():
        target_college = get_object_or_404(College, pk=int(col_id), institution=institution)
        if not _can_view_college_qa(request.user, target_college):
            return HttpResponseForbidden("غير مصرح لك بعرض تقرير جودة هذه الكلية.")
    else:
        if not _can_view_internal_qa(request.user, institution):
            return HttpResponseForbidden("غير مصرح لك بعرض تقرير نظام الجودة الداخلي لهذه المؤسسة.")
        # مسؤول جودة الكلية أو عميد الكلية يطبع تقرير كليته تلقائياً إن لم يكن مديراً لمركز الجامعة
        if not _is_university_qa_manager(request.user, institution) and request.user.role in COLLEGE_QA_ROLES and request.user.college_id:
            target_college = get_object_or_404(College, pk=request.user.college_id, institution=institution)

    qa_profile = InstitutionQACenterProfile.objects.filter(institution=institution).first()
    if target_college:
        unit_profile = CollegeQAUnitProfile.objects.filter(college=target_college).first()
        college_units = [unit_profile] if unit_profile else []
        pilos = ProgramLearningOutcome.objects.filter(program__college=target_college).select_related('program')
        items = InternalImprovementPlanItem.objects.filter(institution=institution).filter(
            Q(college=target_college) | Q(program__college=target_college)
        ).select_related('program', 'college')
    else:
        unit_profile = None
        college_units = list(CollegeQAUnitProfile.objects.filter(college__institution=institution).select_related('college'))
        pilos = ProgramLearningOutcome.objects.filter(program__college__institution=institution).select_related('program__college')
        items = InternalImprovementPlanItem.objects.filter(institution=institution).select_related('program', 'college')

    return render(request, 'institutions/internal_qa_report_print.html', {
        'institution': institution,
        'college': target_college,
        'qa_profile': qa_profile,
        'unit_profile': unit_profile,
        'college_units': college_units,
        'pilos': pilos,
        'improvement_items': items,
        'generated_at': timezone.now(),
    })
