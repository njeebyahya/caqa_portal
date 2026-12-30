"""
Phase 2: Independent 6-Stage Opening & Licensing Readiness Cycle Views
(دورة طلب افتتاح كلية / قسم علمي / برنامج بكالوريوس / برنامج دراسات عليا).

Stakeholders & Strict RBAC:
  - Stage 1: University (UNIVERSITY_PRESIDENT, INSTITUTION_OFFICER, COLLEGE_DEAN, COLLEGE_QUALITY_OFFICER)
  - Stage 2: H.E. Minister of Higher Education (MINISTER) — Preliminary Screening (Reject / Refer to CAQA)
  - Stage 3: CAQA Secretariat (COUNCIL_SECRETARY_GENERAL, COUNCIL_SECRETARY, DG_ACCREDITATION, DG_FINANCE_ADMIN) — Fees & Desk Review
  - Stage 4: Technical Committee (Assigned EXTERNAL_REVIEWER / SURVEILLANCE_AUDITOR) — Field Readiness Site Visit
  - Stage 5: CAQA Secretariat Memo -> Council Chairman / Board (COUNCIL_CHAIRMAN) — Technical Recommendation
  - Stage 6: H.E. Minister of Higher Education (MINISTER) — Ministerial Opening License Decree + Seat Capacity + Licensed Registry
"""
import os
from datetime import timedelta
from decimal import Decimal, InvalidOperation

from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.db import transaction
from django.db.models import Q
from django.http import FileResponse, Http404, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone

from apps.accounts.models import User, record_audit_log, send_notification
from apps.decisions.models import (
    CouncilAgendaItem,
    CouncilBallot,
    CouncilMeeting,
    CouncilMeetingAttendance,
    SovereignTransaction,
)
from apps.decisions.phase3_views import _dedupe_users, get_chairman_users
from apps.institutions.models import (
    AcademicProgram,
    College,
    Department,
    Institution,
    OpeningEvidenceResponse,
    OpeningIndicatorResponse,
    OpeningRequest,
)
from apps.institutions.establishment_2023_engine import (
    build_intro_tables_context,
    build_statistical_annexes_context,
    compute_program_establishment_2023_summary,
    evaluate_faculty_and_facilities_compliance,
)
from apps.institutions.opening_seed import (
    ensure_opening_standards_seeded,
    get_evidences_for_program,
    get_indicators_for_entity_type,
)


UNIVERSITY_OPENING_ROLES = (
    User.Roles.UNIVERSITY_PRESIDENT,
    User.Roles.INSTITUTION_OFFICER,
    User.Roles.COLLEGE_DEAN,
    User.Roles.COLLEGE_QUALITY_OFFICER,
)

SECRETARIAT_OPENING_ROLES = (
    User.Roles.COUNCIL_SECRETARY_GENERAL,
    User.Roles.COUNCIL_SECRETARY,
    User.Roles.DG_ACCREDITATION,
    User.Roles.DG_FINANCE_ADMIN,
    User.Roles.ADMIN,
)

TECHNICAL_SECRETARIAT_OPENING_ROLES = (
    User.Roles.COUNCIL_SECRETARY_GENERAL,
    User.Roles.COUNCIL_SECRETARY,
    User.Roles.DG_ACCREDITATION,
    User.Roles.ADMIN,
)

FINANCE_OPENING_ROLES = (
    User.Roles.DG_FINANCE_ADMIN,
)

DESK_REVIEW_OPENING_ROLES = (
    User.Roles.DG_ACCREDITATION,
)

COMMITTEE_ASSIGN_OPENING_ROLES = (
    User.Roles.DG_ACCREDITATION,
)

CENTRAL_SECRETARIAT_HUB_ROLES = (
    User.Roles.COUNCIL_SECRETARY,
)

SECGEN_OPENING_ROLES = (
    User.Roles.COUNCIL_SECRETARY_GENERAL,
)

CONDITION_VERIFY_ROLES = (
    User.Roles.DG_ACCREDITATION,
)


ALLOWED_OPENING_UPLOAD_EXTENSIONS = {
    'pdf', 'doc', 'docx', 'xls', 'xlsx', 'ppt', 'pptx', 'png', 'jpg', 'jpeg', 'zip'
}
FORBIDDEN_OPENING_UPLOAD_EXTENSIONS = {
    'exe', 'bat', 'sh', 'cmd', 'js', 'php', 'py', 'vbs', 'msi', 'scr', 'html', 'htm', 'svg'
}


def _validate_opening_upload(uploaded_file):
    """Strict file extension security guard for all Opening Cycle uploads."""
    if not uploaded_file:
        return True, None
    ext = uploaded_file.name.rsplit('.', 1)[-1].lower() if '.' in uploaded_file.name else ''
    if ext in FORBIDDEN_OPENING_UPLOAD_EXTENSIONS or ext not in ALLOWED_OPENING_UPLOAD_EXTENSIONS:
        return (
            False,
            f"الملف ({uploaded_file.name}) بصيغة غير مسموحة أمنياً (.{ext or 'بدون امتداد'}). "
            "الصيغ المسموحة: PDF, Word, Excel, PowerPoint, صور (PNG/JPG), ZIP.",
        )
    return True, None


def _get_user_college_ids(user):
    """Returns set of college IDs assigned to a COLLEGE_DEAN or COLLEGE_QUALITY_OFFICER."""
    col_ids = set()
    if not (user and user.is_authenticated):
        return col_ids
    if user.college_id:
        col_ids.add(user.college_id)
    if user.role == User.Roles.COLLEGE_DEAN:
        col_ids.update(College.objects.filter(dean_user=user).values_list('id', flat=True))
    elif user.role == User.Roles.COLLEGE_QUALITY_OFFICER:
        col_ids.update(College.objects.filter(quality_officer_user=user).values_list('id', flat=True))
    return col_ids


def _is_university_actor(user):
    return bool(user and user.is_authenticated and user.role in UNIVERSITY_OPENING_ROLES and user.institution_id)


def _can_university_user_access_opening(user, opening_req):
    """
    Strict University & College Multi-Tenant Isolation:
      - UNIVERSITY_PRESIDENT / INSTITUTION_OFFICER: any opening request of their institution.
      - COLLEGE_DEAN / COLLEGE_QUALITY_OFFICER: ONLY opening requests of their own college
        (or requests they themselves submitted) within their own institution.
    """
    if not _is_university_actor(user) or user.institution_id != opening_req.institution_id:
        return False
    if user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
        col_ids = _get_user_college_ids(user)
        if opening_req.target_college_id:
            return opening_req.target_college_id in col_ids
        return opening_req.submitted_by_id == user.id
    return True


def _is_desk_review_actor(user):
    """Strict Separation of Powers: Academic desk review exclusively by DG Accreditation."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in DESK_REVIEW_OPENING_ROLES))


def _is_committee_assigner_actor(user):
    """Strict Separation of Powers: Site visit technical committee & visit plan exclusively by DG Accreditation."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in COMMITTEE_ASSIGN_OPENING_ROLES))


def _is_committee_chair_or_fallback(user, opening_req):
    """Final field report submission is reserved for the designated Committee Chair (or fallback for legacy unassigned chair)."""
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if not _is_assigned_committee_member(user, opening_req):
        return False
    if opening_req.committee_chair_id:
        return opening_req.committee_chair_id == user.pk
    return True


def _is_central_secretariat_hub(user):
    """Central Secretariat Hub (COUNCIL_SECRETARY) acts exclusively as the central intermediary & dossier compiler."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in CENTRAL_SECRETARIAT_HUB_ROLES))


def _is_secgen_actor(user):
    """Secretary-General exclusively reviews Secretariat dossier before elevating to Council Board."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in SECGEN_OPENING_ROLES))


def _is_condition_verifier_actor(user):
    """Technical verification of Conditional Readiness fulfillment exclusively by DG Accreditation."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in CONDITION_VERIFY_ROLES))


def _is_supreme_council_actor(user):
    """Strictly SUPREME_COUNCIL_HE (no ADMIN override on sovereign decisions)."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.SUPREME_COUNCIL_HE))


def _is_admissions_director_actor(user):
    """Strictly MOHE_ADMISSIONS_DIRECTOR."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.MOHE_ADMISSIONS_DIRECTOR))


def _is_minister_actor(user):
    """Strictly H.E. Minister of Higher Education (MINISTER)."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.MINISTER))


def _is_mohe_screener_actor(user):
    """Stage 2 (A): Strictly Ministry Educational Sector / Private Higher Ed Directorate (MOHE_EDUCATIONAL_SECTOR)."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.MOHE_EDUCATIONAL_SECTOR))


def _is_dean_for_opening(user, opening_req):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    if user.role == User.Roles.COLLEGE_DEAN and user.institution_id == opening_req.institution_id:
        if user.college_id and opening_req.target_college_id:
            return user.college_id == opening_req.target_college_id
        return True
    return False


def _is_president_for_opening(user, opening_req):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser:
        return True
    return user.role == User.Roles.UNIVERSITY_PRESIDENT and user.institution_id == opening_req.institution_id


def _get_college_deans_for_opening(opening_req):
    deans = []
    if opening_req.target_college_id and opening_req.target_college.dean_user_id:
        deans.append(opening_req.target_college.dean_user)
    qs = User.objects.filter(
        institution=opening_req.institution,
        role=User.Roles.COLLEGE_DEAN,
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    )
    if opening_req.target_college_id:
        qs = qs.filter(Q(college=opening_req.target_college) | Q(college__isnull=True))
    deans.extend(list(qs))
    return _dedupe_users(deans)


def _get_university_presidents(institution):
    return list(
        User.objects.filter(
            institution=institution,
            role=User.Roles.UNIVERSITY_PRESIDENT,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def _is_secretariat_actor(user):
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in SECRETARIAT_OPENING_ROLES))


def _is_technical_secretariat_actor(user):
    """XC-3: Separation of powers — excludes DG_FINANCE_ADMIN from academic desk review, committees, and technical memos."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in TECHNICAL_SECRETARIAT_OPENING_ROLES))


def _is_finance_opening_actor(user):
    """XC-3: Financial fee notices in Stage 3."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in FINANCE_OPENING_ROLES))


def _is_chairman_actor(user):
    """Strictly COUNCIL_CHAIRMAN (matching Council Chairman Hub)."""
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.COUNCIL_CHAIRMAN))


def _is_assigned_committee_member(user, opening_req):
    if not user or not user.is_authenticated:
        return False
    return opening_req.technical_committee.filter(pk=user.pk).exists()


def _can_view_opening_request(user, opening_req):
    if not user or not user.is_authenticated:
        return False
    if user.is_superuser or user.role in [
        User.Roles.ADMIN,
        User.Roles.MINISTER,
        User.Roles.MOHE_EDUCATIONAL_SECTOR,
        User.Roles.SUPREME_COUNCIL_HE,
        User.Roles.MOHE_ADMISSIONS_DIRECTOR,
        User.Roles.PRIME_MINISTER,
        User.Roles.COUNCIL_CHAIRMAN,
        User.Roles.COUNCIL_VICE_CHAIRMAN,
        User.Roles.BOARD_MEMBER,
    ]:
        return True
    if _is_secretariat_actor(user):
        return True
    if _can_university_user_access_opening(user, opening_req):
        return True
    if _is_assigned_committee_member(user, opening_req):
        return True
    return False


def _get_active_users(roles):
    return list(
        User.objects.filter(
            role__in=roles,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


def _get_university_users(institution):
    return list(
        User.objects.filter(
            institution=institution,
            role__in=UNIVERSITY_OPENING_ROLES,
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
    )


# ==============================================================================
# DASHBOARD & LICENSED REGISTRY
# ==============================================================================

@login_required
def opening_requests_dashboard(request):
    """
    Independent Opening & Licensing Readiness Portal Dashboard.
    Role-scoped listing + Licensed Entities Registry (سجل البرامج والأقسام والكليات المرخصة).
    """
    ensure_opening_standards_seeded()
    user = request.user

    qs = OpeningRequest.objects.select_related(
        'institution', 'target_college', 'submitted_by', 'licensed_by'
    ).order_by('-created_at')

    if _is_university_actor(user) and not user.is_superuser:
        qs = qs.filter(institution_id=user.institution_id)
        if user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
            col_ids = _get_user_college_ids(user)
            if col_ids:
                qs = qs.filter(Q(target_college_id__in=col_ids) | Q(submitted_by=user)).distinct()
            else:
                qs = qs.filter(submitted_by=user)
    elif user.role in [User.Roles.EXTERNAL_REVIEWER, User.Roles.SURVEILLANCE_AUDITOR] and not user.is_superuser:
        qs = qs.filter(technical_committee=user)
    elif not (
        user.is_superuser
        or _is_minister_actor(user)
        or _is_secretariat_actor(user)
        or user.role in [
            User.Roles.MOHE_EDUCATIONAL_SECTOR,
            User.Roles.SUPREME_COUNCIL_HE,
            User.Roles.MOHE_ADMISSIONS_DIRECTOR,
            User.Roles.COUNCIL_CHAIRMAN,
            User.Roles.COUNCIL_VICE_CHAIRMAN,
            User.Roles.BOARD_MEMBER,
            User.Roles.PRIME_MINISTER,
        ]
    ):
        return HttpResponseForbidden("غير مصرح لك بالوصول إلى بوابة طلبات افتتاح الكليات والأقسام والبرامج.")

    stage_filter = request.GET.get('stage', '').strip()
    entity_filter = request.GET.get('entity_type', '').strip()
    if stage_filter:
        qs = qs.filter(stage=stage_filter)
    if entity_filter:
        qs = qs.filter(entity_type=entity_filter)

    licensed_qs = OpeningRequest.objects.select_related('institution', 'target_college').filter(
        stage=OpeningRequest.Stage.STAGE_6_LICENSED
    ).order_by('-licensed_at')
    if _is_university_actor(user) and not user.is_superuser:
        licensed_qs = licensed_qs.filter(institution_id=user.institution_id)
        if user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
            col_ids = _get_user_college_ids(user)
            if col_ids:
                licensed_qs = licensed_qs.filter(Q(target_college_id__in=col_ids) | Q(submitted_by=user)).distinct()
            else:
                licensed_qs = licensed_qs.filter(submitted_by=user)

    can_create = _is_university_actor(user) or user.is_superuser
    if _is_university_actor(user):
        if user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
            col_ids = _get_user_college_ids(user)
            user_colleges = College.objects.select_related('linked_license').filter(
                institution_id=user.institution_id, pk__in=col_ids
            ).order_by('name')
        else:
            user_colleges = College.objects.select_related('linked_license').filter(
                institution_id=user.institution_id
            ).order_by('name')
    elif user.is_superuser:
        user_colleges = College.objects.select_related('institution', 'linked_license').order_by('institution__name', 'name')
    else:
        user_colleges = College.objects.none()

    all_institutions = (
        Institution.objects.all().order_by('name')
        if user.is_superuser and not user.institution_id
        else Institution.objects.none()
    )
    allowed_entity_types = OpeningRequest.EntityType.choices
    program_degree_levels = [
        (AcademicProgram.DegreeLevel.BACHELOR, AcademicProgram.DegreeLevel.BACHELOR.label),
        (AcademicProgram.DegreeLevel.DIPLOMA_3Y, AcademicProgram.DegreeLevel.DIPLOMA_3Y.label),
        (AcademicProgram.DegreeLevel.DIPLOMA_2Y, AcademicProgram.DegreeLevel.DIPLOMA_2Y.label),
    ]

    return render(request, 'institutions/opening/dashboard.html', {
        'requests_list': qs[:80],
        'licensed_list': licensed_qs[:50],
        'can_create': can_create,
        'user_colleges': user_colleges,
        'all_institutions': all_institutions,
        'user_institution': user.institution,
        'user_is_private_inst': bool(
            user.institution_id and user.institution.institution_type != Institution.InstitutionType.PUBLIC_UNIVERSITY
        ),
        'entity_types': OpeningRequest.EntityType.choices,
        'allowed_entity_types': allowed_entity_types,
        'facility_track_choices': OpeningRequest.ProgramFacilityTrack.choices,
        'accreditation_scopes': [(OpeningRequest.AccreditationScope.SPECIAL_ACCREDITATION, OpeningRequest.AccreditationScope.SPECIAL_ACCREDITATION.label)],
        'sector_choices': OpeningRequest._meta.get_field('academic_sector').choices,
        'stage_choices': OpeningRequest.Stage.choices,
        'degree_levels': program_degree_levels,
        'stage_filter': stage_filter,
        'entity_filter': entity_filter,
        'stats': {
            'total': qs.count(),
            'ministry_screening': qs.filter(stage__in=[
                OpeningRequest.Stage.STAGE_2_MINISTRY_SCREENING,
                OpeningRequest.Stage.STAGE_2_PENDING_INITIAL_LICENSE,
                OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION,
            ]).count(),
            'caqa_review': qs.filter(stage__in=[
                OpeningRequest.Stage.STAGE_3_FEES_PENDING,
                OpeningRequest.Stage.STAGE_3_FEE_VERIFICATION,
                OpeningRequest.Stage.STAGE_3_DESK_REVIEW,
                OpeningRequest.Stage.STAGE_3_DEFICIENCY,
                OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT,
                OpeningRequest.Stage.STAGE_4_COI_PENDING,
                OpeningRequest.Stage.STAGE_4_VISIT_PLAN,
                OpeningRequest.Stage.STAGE_4_SITE_VISIT,
                OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW,
                OpeningRequest.Stage.STAGE_5_SECRETARIAT_MEMO,
                OpeningRequest.Stage.STAGE_5_SECGEN_REVIEW,
            ]).count(),
            'board_pending': qs.filter(stage__in=[
                OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION,
                OpeningRequest.Stage.STAGE_5_CONDITIONAL_FULFILLMENT,
                OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION,
            ]).count(),
            'ministry_final': qs.filter(stage__in=[
                OpeningRequest.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL,
                OpeningRequest.Stage.STAGE_6_MINISTRY_FINAL_LICENSE,
            ]).count(),
            'licensed': licensed_qs.count(),
        },
    })


# ==============================================================================
# STAGE 1: UNIVERSITY CREATES REQUEST + 4 CORE FILES + INDICATORS & EVIDENCES
# ==============================================================================

@login_required
def opening_request_create(request):
    """
    Stage 1 (Create): University initiates an Opening Request (Bachelor Program, Postgraduate Program,
    Department, or New College), uploads the 4 core documents, and auto-populates tailored
    OpeningReadinessIndicator rows matching the entity level.
    """
    if not (_is_university_actor(request.user) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: تقديم طلب افتتاح جديد مخصص للمؤسسات التعليمية (الجامعات) فقط.")

    ensure_opening_standards_seeded()

    if request.method == 'POST':
        inst = request.user.institution
        if not inst and (request.user.is_superuser or request.user.role == User.Roles.ADMIN):
            inst_id = request.POST.get('institution_id')
            inst = get_object_or_404(Institution, pk=inst_id) if inst_id else Institution.objects.first()
        if not inst:
            messages.error(request, "لا توجد مؤسسة تعليمية مرتبطة بحسابك.")
            return redirect('institutions:opening_dashboard')

        entity_type = request.POST.get('entity_type', '').strip()
        proposed_name = request.POST.get('proposed_name', '').strip()
        proposed_code = request.POST.get('proposed_code', '').strip()
        specialization = request.POST.get('specialization_field', '').strip()
        degree_level = request.POST.get('degree_level', '').strip()
        capacity_str = request.POST.get('proposed_capacity', '50').strip()
        academic_year = request.POST.get('academic_year', '2026/2027').strip()
        target_college_id = request.POST.get('target_college_id', '').strip()
        notes = request.POST.get('submission_notes', '').strip()
        founding_programs = request.POST.get('founding_programs_summary', '').strip()
        accreditation_scope = request.POST.get('accreditation_scope', '').strip()

        # Private institution Law No. 13/2005 financial & guarantee fields
        def _parse_dec(val):
            val = (val or '').strip()
            if not val:
                return None
            try:
                return Decimal(val)
            except InvalidOperation:
                return None

        declared_capital = _parse_dec(request.POST.get('declared_capital_amount'))
        bank_guarantee_amt = _parse_dec(request.POST.get('bank_guarantee_amount'))
        bank_guarantee_num = request.POST.get('bank_guarantee_number', '').strip()
        bank_guarantee_bank = request.POST.get('bank_guarantee_bank_name', '').strip()

        if entity_type not in dict(OpeningRequest.EntityType.choices) or not proposed_name:
            messages.error(request, "يرجى تحديد درجة البرنامج المستحدث (بكالوريوس / دبلوم 3 سنوات / دبلوم سنتين) واسم البرنامج المقترح.")
            return redirect('institutions:opening_dashboard')

        # Security validation for all uploaded core & private files
        upload_fields = [
            'bank_guarantee_file',
            'bylaws_statute_file',
            'premises_ownership_file',
            'university_council_decree_file',
            'feasibility_study_file',
            'curriculum_nars_file',
            'faculty_equipment_file',
        ]
        for ufield in upload_fields:
            f_ok, f_err = _validate_opening_upload(request.FILES.get(ufield))
            if not f_ok:
                messages.error(request, f_err)
                return redirect('institutions:opening_dashboard')

        # Law No. 13/2005 Art. 6 immediate check on Bank Guarantee >= 10% if amounts entered
        is_private_inst = (inst.institution_type != Institution.InstitutionType.PUBLIC_UNIVERSITY)
        if (
            is_private_inst
            and declared_capital is not None
            and bank_guarantee_amt is not None
            and declared_capital > 0
            and bank_guarantee_amt < (declared_capital * Decimal('0.10'))
        ):
            messages.error(
                request,
                "مخالفة المادة (6) من قانون 13/2005: لا يجوز أن تقل قيمة خطاب الضمان البنكي للتعليم الأهلي عن (10%) من رأس المال المصرح به."
            )
            return redirect('institutions:opening_dashboard')

        # Program establishment is always Special Accreditation (اعتماد خاص للبرنامج الأكاديمي المستحدث)
        accreditation_scope = OpeningRequest.AccreditationScope.SPECIAL_ACCREDITATION

        target_college = None
        if not request.user.is_superuser and request.user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
            user_col_ids = _get_user_college_ids(request.user)
            if target_college_id.isdigit():
                if int(target_college_id) not in user_col_ids:
                    return HttpResponseForbidden(
                        "غير مصرح لك: لا يمكنك تقديم طلب استحداث برنامج لصالح كلية أخرى خارج نطاق كليتك."
                    )
                target_college = College.objects.filter(pk=int(target_college_id), institution=inst).first()
            elif len(user_col_ids) == 1:
                target_college = College.objects.filter(pk=next(iter(user_col_ids)), institution=inst).first()
        elif target_college_id.isdigit():
            target_college = College.objects.filter(pk=int(target_college_id), institution=inst).first()

        if not target_college:
            messages.error(
                request,
                "شرط إلزامي: عند تقديم طلب استحداث برنامج أكاديمي يجب تحديد «الكلية الحاضنة» "
                "التابعة للمؤسسة لضمان مرور الطلب عبر عميد الكلية والتسجيل التلقائي بعد الترخيص."
            )
            return redirect('institutions:opening_dashboard')

        # Prevent duplicate active OpeningRequest with identical name in same institution/college
        dup_exists = OpeningRequest.objects.filter(
            institution=inst,
            target_college=target_college,
            entity_type=entity_type,
            proposed_name__iexact=proposed_name,
        ).exclude(
            stage__in=[
                OpeningRequest.Stage.STAGE_2_MINISTRY_REJECTED,
                OpeningRequest.Stage.STAGE_6_DENIED,
            ]
        ).exists()
        if dup_exists:
            messages.error(
                request,
                f"يوجد طلب استحداث برنامج نشط أو مرخص مسبقاً بنفس الاسم «{proposed_name}» ضمن نفس المؤسسة/الكلية."
            )
            return redirect('institutions:opening_dashboard')

        program_facility_track = request.POST.get('program_facility_track', '').strip()
        from apps.standards.models import AcademicSector
        academic_sector = request.POST.get('academic_sector', AcademicSector.GENERAL).strip()
        if academic_sector not in dict(AcademicSector.choices):
            academic_sector = AcademicSector.GENERAL
        if program_facility_track not in dict(OpeningRequest.ProgramFacilityTrack.choices):
            if academic_sector == AcademicSector.MEDICAL_HEALTH:
                program_facility_track = OpeningRequest.ProgramFacilityTrack.MEDICAL_HEALTH
            elif academic_sector == AcademicSector.ENGINEERING_TECH:
                program_facility_track = OpeningRequest.ProgramFacilityTrack.ENGINEERING_TECH
            elif academic_sector == AcademicSector.HUMANITIES_ADMIN:
                program_facility_track = OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN
            else:
                program_facility_track = OpeningRequest.ProgramFacilityTrack.GENERAL_SCIENTIFIC
        # Sync academic_sector with selected program_facility_track
        if program_facility_track in (
            OpeningRequest.ProgramFacilityTrack.MEDICAL_HEALTH,
            OpeningRequest.ProgramFacilityTrack.MEDICAL_SURGERY,
        ):
            academic_sector = AcademicSector.MEDICAL_HEALTH
        elif program_facility_track == OpeningRequest.ProgramFacilityTrack.ENGINEERING_TECH:
            academic_sector = AcademicSector.ENGINEERING_TECH
        elif program_facility_track == OpeningRequest.ProgramFacilityTrack.AGRICULTURAL:
            academic_sector = AcademicSector.BASIC_SCIENCES
        elif program_facility_track == OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN:
            academic_sector = AcademicSector.HUMANITIES_ADMIN

        if 'has_labs_sentinel' in request.POST:
            has_labs = request.POST.get('has_labs', '').strip().lower() in ('1', 'on', 'true', 'yes')
        else:
            has_labs_raw = request.POST.get('has_labs', '1').strip().lower()
            has_labs = has_labs_raw not in ('0', 'false', 'no', 'off')

        # Auto-infer degree_level from entity_type if blank
        if not degree_level:
            if entity_type == OpeningRequest.EntityType.DIPLOMA_2Y_PROGRAM:
                degree_level = AcademicProgram.DegreeLevel.DIPLOMA_2Y
            elif entity_type == OpeningRequest.EntityType.DIPLOMA_3Y_PROGRAM:
                degree_level = AcademicProgram.DegreeLevel.DIPLOMA_3Y
            else:
                degree_level = AcademicProgram.DegreeLevel.BACHELOR

        default_cap = 60 if program_facility_track == OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN else 40
        try:
            capacity = max(1, int(capacity_str)) if capacity_str else default_cap
        except ValueError:
            capacity = default_cap

        with transaction.atomic():
            seq = OpeningRequest.objects.count() + 1
            year_now = timezone.now().year
            req_num = f"EST-{year_now}-{seq:04d}"
            while OpeningRequest.objects.filter(request_number=req_num).exists():
                seq += 1
                req_num = f"EST-{year_now}-{seq:04d}"

            opening_req = OpeningRequest.objects.create(
                request_number=req_num,
                institution=inst,
                target_college=target_college,
                entity_type=entity_type,
                accreditation_scope=accreditation_scope,
                academic_sector=academic_sector,
                program_facility_track=program_facility_track,
                has_labs=has_labs,
                proposed_name=proposed_name,
                proposed_code=proposed_code,
                specialization_field=specialization,
                degree_level=degree_level,
                proposed_capacity=capacity,
                academic_year=academic_year,
                founding_programs_summary=founding_programs,
                declared_capital_amount=declared_capital,
                bank_guarantee_amount=bank_guarantee_amt,
                bank_guarantee_number=bank_guarantee_num,
                bank_guarantee_bank_name=bank_guarantee_bank,
                bank_guarantee_file=request.FILES.get('bank_guarantee_file'),
                bylaws_statute_file=request.FILES.get('bylaws_statute_file'),
                premises_ownership_file=request.FILES.get('premises_ownership_file'),
                stage=OpeningRequest.Stage.STAGE_1_DRAFT,
                university_council_decree_file=request.FILES.get('university_council_decree_file'),
                feasibility_study_file=request.FILES.get('feasibility_study_file'),
                curriculum_nars_file=request.FILES.get('curriculum_nars_file'),
                faculty_equipment_file=request.FILES.get('faculty_equipment_file'),
                submission_notes=notes,
                submitted_by=request.user,
            )

            # Auto-populate exact 2023 Program Establishment Guide weighted indicators & required evidences
            indicators = list(
                get_indicators_for_entity_type(
                    entity_type=entity_type,
                    academic_sector=academic_sector,
                    program_facility_track=program_facility_track,
                    has_labs=has_labs,
                )
            )
            OpeningIndicatorResponse.objects.bulk_create([
                OpeningIndicatorResponse(opening_request=opening_req, indicator=ind)
                for ind in indicators
            ])
            evidences = list(
                get_evidences_for_program(
                    academic_sector=academic_sector,
                    program_facility_track=program_facility_track,
                    has_labs=has_labs,
                )
            )
            OpeningEvidenceResponse.objects.bulk_create([
                OpeningEvidenceResponse(opening_request=opening_req, required_evidence=ev)
                for ev in evidences
            ])

            record_audit_log(
                user=request.user,
                action='OPENING_REQUEST_CREATED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=(
                    f"إنشاء طلب استحداث برنامج ({req_num}) — {proposed_name} "
                    f"({opening_req.get_entity_type_display()}) وفق دليل 2023م بـ ({len(indicators)}) مؤشراً موزوناً و({len(evidences)}) دليلاً مطلوباً."
                ),
                request=request,
            )

        messages.success(
            request,
            f"تم إنشاء مسودة طلب استحداث البرنامج ({req_num}) وفق «دليل استحداث برنامج أكاديمي 2023م» "
            f"وتوليد ({len(indicators)}) مؤشراً موزوناً عبر 8 معايير و({len(evidences)}) دليلاً مرقّماً. "
            f"يرجى استكمال الجداول والمؤشرات والأدلة ثم رفعه لمسار التوقيع الداخلي (عميد الكلية ← رئيس الجامعة)."
        )
        return redirect('institutions:opening_detail', pk=opening_req.pk)

    return redirect('institutions:opening_dashboard')


@login_required
def opening_request_detail(request, pk):
    """
    Master 6-Stage Opening Request Detail & Interactive Workspace.
    """
    opening_req = get_object_or_404(
        OpeningRequest.objects.select_related(
            'institution', 'target_college', 'submitted_by',
            'dean_endorsed_by', 'president_endorsed_by',
            'ministry_screened_by', 'initial_licensed_by',
            'fee_verified_by', 'desk_reviewed_by',
            'committee_chair', 'visit_plan_created_by',
            'field_report_submitted_by', 'dg_technical_reviewed_by',
            'secretariat_memo_by', 'secgen_endorsed_by', 'board_decided_by',
            'docketed_meeting', 'docketed_agenda_item', 'docketed_ballot',
            'conditions_verified_by', 'supreme_council_decided_by',
            'licensed_by', 'admissions_activated_by', 'license_status_updated_by',
        ).prefetch_related('technical_committee', 'committee_coi_declared_by', 'committee_coi_declined_by'),
        pk=pk,
    )
    if not _can_view_opening_request(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على ملف طلب الافتتاح هذا.")

    responses = list(
        opening_req.indicator_responses.select_related('indicator__standard').all()
    )
    # Group indicator responses by Standard for clean UI
    grouped_standards = []
    std_buckets = {}
    for resp in responses:
        std = resp.indicator.standard
        if std.pk not in std_buckets:
            bucket = {'standard': std, 'responses': []}
            std_buckets[std.pk] = bucket
            grouped_standards.append(bucket)
        std_buckets[std.pk]['responses'].append(resp)

    available_experts = User.objects.filter(
        role__in=[User.Roles.EXTERNAL_REVIEWER, User.Roles.SURVEILLANCE_AUDITOR],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).exclude(institution_id=opening_req.institution_id).order_by('first_name', 'username')

    stages_meta = [
        {'num': 1, 'title': 'إعداد الطلب والتدرج الداخلي (الجودة ← العميد ← الرئيس)', 'actor': 'الجامعة'},
        {'num': 2, 'title': 'الفحص المبدئي والترخيص الأولي ومهلة التجهيز', 'actor': 'وزارة التعليم العالي'},
        {'num': 3, 'title': 'الرسوم والإبراء المالي والفحص المكتبي', 'actor': 'الشؤون المالية ومدير عام الاعتماد والترخيص'},
        {'num': 4, 'title': 'اللجنة الميدانية وإقرار النزاهة وخطة الزيارة والتقييم والمراجعة', 'actor': 'مدير عام الاعتماد واللجنة الفنية'},
        {'num': 5, 'title': 'جلسة وتوصية مجلس الإدارة الفنية (وأرشفة الأمانة)', 'actor': 'رئيس ومجلس الإدارة'},
        {'num': 6, 'title': 'المجلس الأعلى والترخيص النهائي والتنسيق الموحد', 'actor': 'الوزير والمجلس الأعلى'},
    ]

    today = timezone.now().date()
    issued_initial_license = opening_req.issued_licenses.filter(license_type='INITIAL').first()
    issued_final_license = opening_req.issued_licenses.filter(license_type='FINAL').first()
    intro_tables_ctx = build_intro_tables_context(opening_req)
    eval_2023_summary = compute_program_establishment_2023_summary(opening_req)
    compliance_ctx = eval_2023_summary['compliance']
    signed_coi_ids = set(opening_req.committee_coi_declared_by.values_list('pk', flat=True))
    committee_members_status = [
        {
            'member': m,
            'is_chair': (opening_req.committee_chair_id == m.pk),
            'signed_coi': (m.pk in signed_coi_ids),
        }
        for m in opening_req.technical_committee.all().order_by('first_name', 'username')
    ]
    user_signed_coi = request.user.pk in signed_coi_ids
    is_committee_member = _is_assigned_committee_member(request.user, opening_req)
    is_committee_chair = _is_committee_chair_or_fallback(request.user, opening_req)
    all_coi_signed = opening_req.all_committee_coi_signed
    visit_plan_approved = opening_req.visit_plan_approved
    can_committee_edit_field = bool(
        (
            is_committee_member
            and opening_req.stage == OpeningRequest.Stage.STAGE_4_SITE_VISIT
            and user_signed_coi
            and visit_plan_approved
        )
        or request.user.is_superuser
    )
    return render(request, 'institutions/opening/detail.html', {
        'req': opening_req,
        'intro_tables_ctx': intro_tables_ctx,
        'compliance_ctx': compliance_ctx,
        'eval_2023_summary': eval_2023_summary,
        'issued_initial_license': issued_initial_license,
        'issued_final_license': issued_final_license,
        'grouped_standards': grouped_standards,
        'total_indicators': len(responses),
        'evidences_uploaded_count': sum(1 for r in responses if r.evidence_file),
        'stages_meta': stages_meta,
        'available_experts': available_experts,
        'committee_members_status': committee_members_status,
        'is_university': _can_university_user_access_opening(request.user, opening_req),
        'is_dean_signer': _is_dean_for_opening(request.user, opening_req),
        'is_president_signer': _is_president_for_opening(request.user, opening_req),
        'is_mohe_screener': _is_mohe_screener_actor(request.user),
        'is_minister': _is_minister_actor(request.user),
        'is_secretariat': _is_secretariat_actor(request.user),
        'is_finance_actor': _is_finance_opening_actor(request.user),
        'is_desk_reviewer': _is_desk_review_actor(request.user),
        'is_committee_assigner': _is_committee_assigner_actor(request.user),
        'is_central_secretariat': _is_central_secretariat_hub(request.user),
        'is_secgen': _is_secgen_actor(request.user),
        'is_condition_verifier': _is_condition_verifier_actor(request.user),
        'is_supreme_council': _is_supreme_council_actor(request.user),
        'is_admissions_director': _is_admissions_director_actor(request.user),
        'is_chairman': _is_chairman_actor(request.user),
        'is_committee_member': is_committee_member,
        'is_committee_chair': is_committee_chair,
        'user_signed_coi': user_signed_coi,
        'all_committee_coi_signed': all_coi_signed,
        'visit_plan_approved': visit_plan_approved,
        'can_committee_edit_field': can_committee_edit_field,
        'eligible_board_members': User.objects.filter(
            role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        ).order_by('role', 'first_name'),
        'board_rec_choices': OpeningRequest.BoardRecommendation.choices,
        'license_status_choices': OpeningRequest.LicenseStatus.choices,
        'desk_check_choices': OpeningIndicatorResponse.DeskCheck.choices,
        'committee_check_choices': OpeningIndicatorResponse.CommitteeCheck.choices,
        'today_date': today,
        'default_initial_expiry': today + timedelta(days=365),
    })


@login_required
def opening_save_indicators_and_submit(request, pk):
    """
    Stage 1 (Save/Submit with University Sign-Off Chain), Stage 2c Preparation Updates,
    & Stage 3 Deficiency Resubmission:
      - In STAGE_1_DRAFT: saves indicator responses, evidences, 4 core docs & Law 13/2005 private docs.
        On submit:
          * UNIVERSITY_PRESIDENT -> signs directly & dispatches to Ministry Educational Sector (STAGE_2_MINISTRY_SCREENING)
          * Multi-college Dept/Program (non-Dean) -> routes to College Dean (STAGE_1_PENDING_DEAN)
          * Single-college / College / Dean submitting -> routes to University President (STAGE_1_PENDING_PRESIDENT)
      - In STAGE_2_INITIAL_LICENSED_PREPARATION: saves preparation updates/evidences (submission handled via opening_submit_preparation or submit_action='submit').
      - In STAGE_3_DEFICIENCY: resubmits back to STAGE_3_DESK_REVIEW.
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'target_college'), pk=pk)
    if not (_can_university_user_access_opening(request.user, opening_req) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك بتعديل أو إرسال طلب الافتتاح هذا.")

    editable_stages = [
        OpeningRequest.Stage.STAGE_1_DRAFT,
        OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION,
        OpeningRequest.Stage.STAGE_3_DEFICIENCY,
    ]
    if opening_req.stage not in editable_stages:
        messages.warning(request, "لا يمكن تعديل مؤشرات الطلب في المرحلة الحالية.")
        return redirect('institutions:opening_detail', pk=opening_req.pk)

    if request.method == 'POST':
        action = request.POST.get('submit_action', 'save').strip()

        # Strict security validation on ALL uploaded files (core docs + indicator evidences)
        core_upload_fields = [
            'university_council_decree_file',
            'feasibility_study_file',
            'curriculum_nars_file',
            'faculty_equipment_file',
            'bank_guarantee_file',
            'bylaws_statute_file',
            'premises_ownership_file',
        ]
        for fname in core_upload_fields:
            f_ok, f_err = _validate_opening_upload(request.FILES.get(fname))
            if not f_ok:
                messages.error(request, f_err)
                return redirect('institutions:opening_detail', pk=opening_req.pk)
        for resp in opening_req.indicator_responses.all():
            f_ok, f_err = _validate_opening_upload(request.FILES.get(f'ev_file_{resp.pk}'))
            if not f_ok:
                messages.error(request, f_err)
                return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            # Optional updates to core + private Law 13/2005 files
            for fname in core_upload_fields:
                if request.FILES.get(fname):
                    setattr(opening_req, fname, request.FILES[fname])

            # Optional updates to private institution fields & founding programs
            for tfield in ('bank_guarantee_number', 'bank_guarantee_bank_name', 'founding_programs_summary'):
                if tfield in request.POST:
                    val = request.POST.get(tfield, '').strip()
                    if val:
                        setattr(opening_req, tfield, val)
            for dfield in ('declared_capital_amount', 'bank_guarantee_amount'):
                raw_d = request.POST.get(dfield, '').strip()
                if raw_d:
                    try:
                        setattr(opening_req, dfield, Decimal(raw_d))
                    except InvalidOperation:
                        pass

            for resp in opening_req.indicator_responses.all():
                txt = request.POST.get(f'resp_{resp.pk}', '').strip()
                ev_t = request.POST.get(f'ev_title_{resp.pk}', '').strip()
                ev_f = request.FILES.get(f'ev_file_{resp.pk}')
                changed = False
                if txt:
                    resp.university_response = txt
                    changed = True
                if ev_t:
                    resp.evidence_title = ev_t
                    changed = True
                if ev_f:
                    resp.evidence_file = ev_f
                    changed = True
                if changed:
                    resp.save()

            if action == 'submit':
                if opening_req.stage == OpeningRequest.Stage.STAGE_3_DEFICIENCY:
                    opening_req.stage = OpeningRequest.Stage.STAGE_3_DESK_REVIEW
                    opening_req.save()
                    for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                        send_notification(
                            user=dg,
                            title=f"استكمال نواقص الفحص المكتبي لطلب افتتاح ({opening_req.request_number}) — {opening_req.institution.name}",
                            message=f"استكملت جامعة ({opening_req.institution.name}) نواقص الفحص المكتبي لطلب افتتاح ({opening_req.proposed_name}). جاهز لإعادة الفحص المكتبي.",
                            url=f"/institutions/opening/{opening_req.pk}/",
                        )
                    messages.success(request, "تم إرسال النواقص المستكملة والشواهد المحدثة مباشرةً إلى مدير عام الاعتماد والترخيص لإعادة الفحص المكتبي.")

                elif opening_req.stage == OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION:
                    opening_req.preparation_completion_notes = (
                        request.POST.get('preparation_completion_notes', '').strip()
                        or opening_req.preparation_completion_notes
                        or "تم استكمال كافة التجهيزات الميدانية والمؤشرات والشواهد بناءً على الترخيص الأولي."
                    )
                    opening_req.preparation_submitted_at = timezone.now()
                    opening_req.stage = OpeningRequest.Stage.STAGE_3_FEES_PENDING
                    opening_req.save()
                    for recipient in _dedupe_users(_get_active_users([
                        User.Roles.DG_FINANCE_ADMIN,
                        User.Roles.DG_ACCREDITATION,
                    ])):
                        send_notification(
                            user=recipient,
                            title=f"طلب تقييم الجاهزية بعد الترخيص الأولي ({opening_req.request_number}) — {opening_req.institution.name}",
                            message=(
                                f"أنهت جامعة ({opening_req.institution.name}) التجهيزات الميدانية بموجب الترخيص الأولي رقم "
                                f"({opening_req.initial_license_number}) وتقدمت بطلب تقييم الجاهزية للترخيص النهائي. يرجى إصدار إشعار الرسوم لفتح الفحص المكتبي."
                            ),
                            url=f"/institutions/opening/{opening_req.pk}/",
                        )
                    messages.success(request, "تم إرسال ملف استكمال التجهيزات إلى الشؤون المالية ومدير عام الاعتماد والترخيص (المرحلة 3).")

                else:  # STAGE_1_DRAFT -> Internal University Sign-Off Chain
                    # Mandatory core documents gate before official dispatch from DRAFT
                    if not opening_req.university_council_decree_file or not opening_req.feasibility_study_file:
                        opening_req.save()
                        messages.error(
                            request,
                            "شرط إلزامي قبل الإرسال الرسمي: يجب إرفاق (قرار مجلس الجامعة بالموافقة) و(دراسة الجدوى وسوق العمل) على الأقل."
                        )
                        return redirect('institutions:opening_detail', pk=opening_req.pk)

                    # Law No. 13/2005 Art. 6 STRICT Private Institution gate (cannot leave blank!)
                    if opening_req.is_private_institution:
                        if (
                            not opening_req.declared_capital_amount
                            or opening_req.declared_capital_amount <= 0
                            or opening_req.bank_guarantee_amount is None
                            or opening_req.bank_guarantee_amount < (opening_req.declared_capital_amount * Decimal('0.10'))
                        ):
                            opening_req.save()
                            messages.error(
                                request,
                                "شرط قانوني إلزامي (المادة 6 — قانون 13/2005 للتعليم الأهلي): يجب إدخال رأس المال المصرح به "
                                "وخطاب ضمان بنكي لا تقل قيمته عن (10%) من رأس المال قبل الإرسال الرسمي."
                            )
                            return redirect('institutions:opening_detail', pk=opening_req.pk)
                        if not opening_req.bank_guarantee_file:
                            opening_req.save()
                            messages.error(
                                request,
                                "شرط قانوني إلزامي (المادة 6 — قانون 13/2005): يجب إرفاق نسخة ملف خطاب الضمان البنكي (10%) قبل الإرسال الرسمي."
                            )
                            return redirect('institutions:opening_detail', pk=opening_req.pk)

                    opening_req.submitted_by = request.user
                    if request.user.role == User.Roles.UNIVERSITY_PRESIDENT:
                        opening_req.president_endorsed = True
                        opening_req.president_endorsed_by = request.user
                        opening_req.president_endorsed_at = timezone.now()
                        opening_req.submitted_at = timezone.now()
                        opening_req.stage = OpeningRequest.Stage.STAGE_2_MINISTRY_SCREENING
                        opening_req.save()
                        for m_user in _dedupe_users(_get_active_users([User.Roles.MOHE_EDUCATIONAL_SECTOR, User.Roles.MINISTER])):
                            send_notification(
                                user=m_user,
                                title=f"وصول طلب افتتاح معتمد من رئيس الجامعة ({opening_req.request_number}) — {opening_req.institution.name}",
                                message=(
                                    f"قدّمت جامعة ({opening_req.institution.name}) بتوقيع رئيس الجامعة طلب افتتاح "
                                    f"({opening_req.get_entity_type_display()}): «{opening_req.proposed_name}» للفحص المبدئي."
                                ),
                                url=f"/institutions/opening/{opening_req.pk}/",
                            )
                        messages.success(request, f"تم اعتماد طلب الافتتاح ({opening_req.request_number}) بتوقيع رئيس الجامعة وإرساله رسمياً لوزارة التعليم العالي.")

                    elif opening_req.requires_dean_approval and request.user.role != User.Roles.COLLEGE_DEAN:
                        opening_req.stage = OpeningRequest.Stage.STAGE_1_PENDING_DEAN
                        opening_req.save()
                        for dean in _get_college_deans_for_opening(opening_req):
                            send_notification(
                                user=dean,
                                title=f"طلب افتتاح بانتظار توقيع عميد الكلية ({opening_req.request_number})",
                                message=(
                                    f"أعدّ مسؤول/عميد الجودة ملف طلب افتتاح «{opening_req.proposed_name}» "
                                    f"بكلية ({opening_req.target_college.name}) وبانتظار مراجعتك وتوقيعك لرفعه لرئيس الجامعة."
                                ),
                                url=f"/institutions/opening/{opening_req.pk}/",
                            )
                        messages.success(request, "تم إرسال ملف طلب الافتتاح بنجاح إلى عميد الكلية للمراجعة والتوقيع قبل رفعه لرئيس الجامعة.")

                    else:
                        if request.user.role == User.Roles.COLLEGE_DEAN:
                            opening_req.dean_endorsed = True
                            opening_req.dean_endorsed_by = request.user
                            opening_req.dean_endorsed_at = timezone.now()
                        opening_req.stage = OpeningRequest.Stage.STAGE_1_PENDING_PRESIDENT
                        opening_req.save()
                        for pres in _get_university_presidents(opening_req.institution):
                            send_notification(
                                user=pres,
                                title=f"طلب افتتاح بانتظار توقيع واعتماد رئيس الجامعة ({opening_req.request_number})",
                                message=(
                                    f"طلب افتتاح «{opening_req.proposed_name}» ({opening_req.get_entity_type_display()}) "
                                    f"جاهز لاعتمادك وتوقيعك الرئاسي لرفعه رسمياً إلى وزارة التعليم العالي."
                                ),
                                url=f"/institutions/opening/{opening_req.pk}/",
                            )
                        messages.success(request, "تم إرسال ملف طلب الافتتاح إلى رئيس الجامعة للاعتماد والتوقيع الرسمي قبل رفعه للوزارة.")
            else:
                opening_req.save()
                messages.info(request, "تم حفظ بيانات ومؤشرات الجاهزية والشواهد بنجاح.")

            record_audit_log(
                user=request.user,
                action='OPENING_REQUEST_SUBMITTED' if action == 'submit' else 'OPENING_INDICATORS_SAVED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"تحديث/إرسال طلب الافتتاح ({opening_req.request_number}) — المرحلة الحالية: {opening_req.get_stage_display()}",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_dean_endorse(request, pk):
    """
    Stage 1 (B): College Dean reviews & signs opening request -> forwards to University President (STAGE_1_PENDING_PRESIDENT)
    OR returns to draft (STAGE_1_DRAFT). Strictly gated to COLLEGE_DEAN of that institution/college.
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'target_college'), pk=pk)
    if not _is_dean_for_opening(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك: توقيع وإحالة طلب الافتتاح في هذه المرحلة مخصص حصراً لعميد الكلية المعنية.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_1_PENDING_DEAN:
        return HttpResponseForbidden("الطلب ليس في مرحلة انتظار توقيع عميد الكلية حالياً.")

    if request.method == 'POST':
        decision = request.POST.get('dean_decision', 'ENDORSE').strip()
        decree_ref = request.POST.get('dean_decree_ref', '').strip()
        notes = request.POST.get('dean_notes', '').strip()

        with transaction.atomic():
            opening_req.dean_decree_ref = decree_ref
            opening_req.dean_notes = notes
            if decision == 'RETURN':
                opening_req.dean_endorsed = False
                opening_req.stage = OpeningRequest.Stage.STAGE_1_DRAFT
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    if u.role in [User.Roles.INSTITUTION_OFFICER, User.Roles.COLLEGE_QUALITY_OFFICER]:
                        send_notification(
                            user=u,
                            title=f"إعادة طلب الافتتاح من عميد الكلية للتعديل ({opening_req.request_number})",
                            message=f"أعاد عميد الكلية ملف «{opening_req.proposed_name}» للتعديل. الملاحظات: {notes or 'يرجى استكمال النواقص.'}",
                            url=f"/institutions/opening/{opening_req.pk}/",
                        )
                messages.warning(request, "تمت إعادة ملف طلب الافتتاح إلى مسؤول/عميد الجودة للتعديل.")
            else:
                opening_req.dean_endorsed = True
                opening_req.dean_endorsed_by = request.user
                opening_req.dean_endorsed_at = timezone.now()
                opening_req.stage = OpeningRequest.Stage.STAGE_1_PENDING_PRESIDENT
                opening_req.save()
                for pres in _get_university_presidents(opening_req.institution):
                    send_notification(
                        user=pres,
                        title=f"طلب افتتاح موقّع من عميد الكلية بانتظار اعتماد رئيس الجامعة ({opening_req.request_number})",
                        message=(
                            f"وقّع عميد الكلية على طلب افتتاح «{opening_req.proposed_name}» "
                            f"(مرجع مجلس الكلية: {decree_ref or 'معتمد'}) ورفعه لاعتمادك النهائي وإرساله للوزارة."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(request, "تم توقيع عميد الكلية بنجاح ورفع ملف طلب الافتتاح إلى رئيس الجامعة.")

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE1_DEAN_{decision}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"قرار عميد الكلية على طلب الافتتاح ({opening_req.request_number}): {decision}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_president_endorse(request, pk):
    """
    Stage 1 (C): University President signs & officially submits opening request to Ministry of Higher Education
    (MOHE_EDUCATIONAL_SECTOR) OR returns to draft. Strictly gated to UNIVERSITY_PRESIDENT of that institution.
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'target_college'), pk=pk)
    if not _is_president_for_opening(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك: الاعتماد الرئاسي والإرسال الرسمي لوزارة التعليم العالي مخصص حصراً لرئيس الجامعة.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_1_PENDING_PRESIDENT:
        return HttpResponseForbidden("الطلب ليس في مرحلة انتظار اعتماد وتوقيع رئيس الجامعة حالياً.")
    if opening_req.requires_dean_approval and not opening_req.dean_endorsed:
        return HttpResponseForbidden("حظر إجرائي: يجب استيفاء توقيع عميد الكلية المعنية أولاً قبل اعتماد رئيس الجامعة.")

    if request.method == 'POST':
        decision = request.POST.get('president_decision', 'ENDORSE_AND_SUBMIT').strip()
        decree_ref = request.POST.get('president_decree_ref', '').strip()
        notes = request.POST.get('president_notes', '').strip()

        with transaction.atomic():
            opening_req.president_decree_ref = decree_ref
            opening_req.president_notes = notes
            if decision == 'RETURN':
                opening_req.president_endorsed = False
                opening_req.stage = OpeningRequest.Stage.STAGE_1_DRAFT
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    if u.role != User.Roles.UNIVERSITY_PRESIDENT:
                        send_notification(
                            user=u,
                            title=f"إعادة طلب الافتتاح من رئيس الجامعة للتعديل ({opening_req.request_number})",
                            message=f"أعاد رئيس الجامعة طلب افتتاح «{opening_req.proposed_name}» للاستكمال. الملاحظات: {notes or 'يرجى المراجعة.'}",
                            url=f"/institutions/opening/{opening_req.pk}/",
                        )
                messages.warning(request, "تمت إعادة طلب الافتتاح إلى مسودة الجامعة للتعديل والاستكمال.")
            else:
                opening_req.president_endorsed = True
                opening_req.president_endorsed_by = request.user
                opening_req.president_endorsed_at = timezone.now()
                opening_req.submitted_at = timezone.now()
                opening_req.stage = OpeningRequest.Stage.STAGE_2_MINISTRY_SCREENING
                opening_req.save()

                for m_user in _dedupe_users(_get_active_users([User.Roles.MOHE_EDUCATIONAL_SECTOR, User.Roles.MINISTER])):
                    send_notification(
                        user=m_user,
                        title=f"وصول طلب افتتاح رسمي جديد ({opening_req.request_number}) — {opening_req.institution.name}",
                        message=(
                            f"رفعت جامعة ({opening_req.institution.name}) بتوقيع رئيس الجامعة (قرار: {decree_ref or 'معتمد'}) "
                            f"طلب افتتاح ({opening_req.get_entity_type_display()}): «{opening_req.proposed_name}» "
                            f"للفحص المبدئي ومراجعة الجدوى والضمان البنكي بقطاع الشؤون التعليمية."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(
                    request,
                    f"تم اعتماد وتوقيع رئيس الجامعة على طلب الافتتاح ({opening_req.request_number}) وإرساله رسمياً إلى قطاع الشؤون التعليمية بوزارة التعليم العالي."
                )

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE1_PRESIDENT_{decision}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"قرار رئيس الجامعة على طلب الافتتاح ({opening_req.request_number}): {decision}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 2: MINISTRY PRELIMINARY SCREENING -> INITIAL (PROVISIONAL) LICENSE -> PREPARATION
# ==============================================================================

@login_required
def opening_ministry_screen(request, pk):
    """
    Stage 2 (A): Ministry Educational Sector / Private Higher Education Directorate (MOHE_EDUCATIONAL_SECTOR)
    verifies market saturation, national plan alignment, legal standing, and (for private institutions)
    the mandatory 10% Bank Guarantee & Bylaws per Law No. 13/2005 Art. 6:
      - REJECT -> STAGE_2_MINISTRY_REJECTED
      - RECOMMEND_INITIAL_LICENSE -> STAGE_2_PENDING_INITIAL_LICENSE (elevated to H.E. Minister to issue Initial License)
    """
    if not _is_mohe_screener_actor(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: الفحص المبدئي لطلبات الافتتاح مخصص حصراً لقطاع الشؤون التعليمية/التعليم الأهلي بوزارة التعليم العالي."
        )

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_2_MINISTRY_SCREENING:
        return HttpResponseForbidden("لا يمكن تنفيذ الفحص المبدئي للوزارة إلا على الطلبات في المرحلة الثانية (STAGE_2_MINISTRY_SCREENING).")

    if request.method == 'POST':
        decision = request.POST.get('ministry_decision', '').strip()
        notes = request.POST.get('ministry_screening_notes', '').strip()
        bank_verified = ('bank_guarantee_verified' in request.POST)

        # Law No. 13/2005 Art. 6 gate for Private Institutions
        if decision != 'REJECT' and opening_req.is_private_institution and not bank_verified:
            messages.error(
                request,
                "شرط قانوني إلزامي (المادة 6 — قانون 13/2005): يجب تأكيد التحقق من خطاب الضمان البنكي (10%) والنظام الأساسي للمؤسسات الأهلية قبل التوصية بالترخيص الأولي."
            )
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            opening_req.market_saturation_checked = ('market_saturation_checked' in request.POST)
            opening_req.national_plan_aligned = ('national_plan_aligned' in request.POST)
            opening_req.legal_status_verified = ('legal_status_verified' in request.POST)
            opening_req.bank_guarantee_verified = bank_verified if opening_req.is_private_institution else True
            opening_req.ministry_screening_notes = notes
            opening_req.ministry_screened_by = request.user
            opening_req.ministry_screened_at = timezone.now()

            if decision == 'REJECT':
                opening_req.stage = OpeningRequest.Stage.STAGE_2_MINISTRY_REJECTED
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"عدم الموافقة المبدئية على طلب الافتتاح ({opening_req.request_number})",
                        message=(
                            f"أفاد قطاع الشؤون التعليمية بوزارة التعليم العالي بعدم الموافقة المبدئية على طلب افتتاح ({opening_req.proposed_name}). "
                            f"الأسباب: {notes or 'عدم استيفاء معايير الخطة الوطنية أو تشبع سوق العمل أو الضمان البنكي.'}"
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, f"تم تسجيل عدم الموافقة المبدئية وإشعار جامعة ({opening_req.institution.name}) بالأسباب.")
            else:
                opening_req.stage = OpeningRequest.Stage.STAGE_2_PENDING_INITIAL_LICENSE
                opening_req.save()

                # Elevate to H.E. Minister to issue formal Initial (Provisional) License Decree
                for m_user in _get_active_users([User.Roles.MINISTER]):
                    send_notification(
                        user=m_user,
                        title=f"توصية قطاع الشؤون التعليمية بإصدار «ترخيص أولي» ({opening_req.request_number}) — {opening_req.institution.name}",
                        message=(
                            f"استوفى طلب افتتاح «{opening_req.proposed_name}» لجامعة ({opening_req.institution.name}) "
                            f"الفحص المبدئي والجدوى {'والضمان البنكي (10%) ' if opening_req.is_private_institution else ''}"
                            f"وهو مرفوع لمعاليكم لإصدار قرار الترخيص الأولي (المبدئي) بمهلة التجهيز."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"اجتياز الفحص المبدئي بالوزارة والرفع لمعالي الوزير للترخيص الأولي ({opening_req.request_number})",
                        message=f"أوصى قطاع الشؤون التعليمية برفع طلب افتتاح ({opening_req.proposed_name}) لمعالي الوزير لإصدار الترخيص الأولي.",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(
                    request,
                    f"تم اعتماد الفحص المبدئي ورفع طلب الافتتاح ({opening_req.request_number}) لمعالي وزير التعليم العالي لإصدار قرار «الترخيص الأولي»."
                )

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE2A_SCREEN_{decision or "RECOMMEND_INITIAL"}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"نتيجة الفحص المبدئي بقطاع الشؤون التعليمية للطلب ({opening_req.request_number}): {decision}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_issue_initial_license(request, pk):
    """
    Stage 2 (B): STRICTLY H.E. Minister of Higher Education (MINISTER) issues the formal
    Initial (Provisional) Opening License Decree with preparation grace period and statutory prohibition
    against student admission/teaching before Final License.
    """
    if not _is_minister_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار قرار الترخيص الأولي (المبدئي) مخصص حصراً لمعالي وزير التعليم العالي والبحث العلمي.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_2_PENDING_INITIAL_LICENSE:
        return HttpResponseForbidden("لا يمكن إصدار الترخيص الأولي إلا بعد استيفاء الفحص المبدئي ورفعه لمعالي الوزير.")

    if request.method == 'POST':
        action = request.POST.get('initial_license_action', 'ISSUE_INITIAL_LICENSE').strip()
        notes = request.POST.get('initial_license_notes', '').strip()

        with transaction.atomic():
            if action == 'REJECT':
                opening_req.initial_license_notes = notes
                opening_req.stage = OpeningRequest.Stage.STAGE_2_MINISTRY_REJECTED
                opening_req.save()
                for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.MOHE_EDUCATIONAL_SECTOR])):
                    send_notification(
                        user=u,
                        title=f"عدم الموافقة الوزارية على الترخيص الأولي ({opening_req.request_number})",
                        message=f"قرر معالي وزير التعليم العالي عدم منح الترخيص الأولي لـ «{opening_req.proposed_name}». الأسباب: {notes or 'توجيه وزاري.'}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE2B_INITIAL_LICENSE_REJECTED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"رفض منح الترخيص الأولي للطلب ({opening_req.request_number}).",
                    request=request,
                )
                messages.warning(request, "تم تسجيل قرار عدم الموافقة على الترخيص الأولي وإشعار الجامعة وقطاع الشؤون التعليمية.")
            else:
                today = timezone.now().date()
                lic_num = request.POST.get('initial_license_number', '').strip() or f"ترخيص-أولي-{today.year}-{opening_req.pk:04d}"
                lic_date = request.POST.get('initial_license_date', '').strip() or str(today)
                expiry_date = request.POST.get('initial_license_expiry_date', '').strip() or str(today + timedelta(days=365))
                statutory_clause = (
                    "تنبيه قانوني ملزم: هذا الترخيص أولي (مبدئي) لأغراض استكمال البنية التحتية والتجهيزات والكادر فقط، "
                    "ويُحظر قانوناً الإعلان عن القبول أو تسجيل أي طلاب أو بدء الدراسة قبل صدور قرار الترخيص النهائي."
                )
                full_notes = f"{notes}\n{statutory_clause}".strip() if notes else statutory_clause

                opening_req.initial_license_number = lic_num
                opening_req.initial_license_date = lic_date
                opening_req.initial_license_expiry_date = expiry_date
                opening_req.initial_license_notes = full_notes
                opening_req.initial_licensed_by = request.user
                opening_req.initial_licensed_at = timezone.now()
                opening_req.stage = OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION
                opening_req.save()

                # Stage 5: Auto-generate verifiable INITIAL License Certificate in Vault + My Library
                init_doc = request.FILES.get('initial_license_file')
                if init_doc:
                    f_ok, f_err = _validate_opening_upload(init_doc)
                    if not f_ok:
                        init_doc = None
                from .models import HigherEducationLicense
                from .license_vault_views import sync_opening_request_license
                sync_opening_request_license(
                    opening_req,
                    HigherEducationLicense.LicenseType.INITIAL,
                    actor=request.user,
                    request=request,
                    uploaded_doc=init_doc,
                )

                SovereignTransaction.objects.create(
                    reference_number=f"SOV-INIT-{opening_req.pk:04d}-{timezone.now().strftime('%Y%m%d%H%M%S')}",
                    transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                    sender=request.user,
                    sending_authority='معالي وزير التعليم العالي والبحث العلمي',
                    receiving_authority=f"جامعة {opening_req.institution.name} + قطاع الشؤون التعليمية",
                    subject=f"قرار الترخيص الأولي (المبدئي) لافتتاح ({opening_req.proposed_name}) — {lic_num}",
                    description=f"مهلة التجهيز حتى: ({expiry_date}). {full_notes}",
                    status=SovereignTransaction.TransactionStatus.APPROVED,
                )

                for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.MOHE_EDUCATIONAL_SECTOR])):
                    send_notification(
                        user=u,
                        title=f"صدور قرار «الترخيص الأولي (المبدئي)» ({lic_num}) — {opening_req.proposed_name}",
                        message=(
                            f"أصدر معالي وزير التعليم العالي الترخيص الأولي رقم ({lic_num}) بمهلة تجهيز حتى ({expiry_date}). "
                            f"يرجى استكمال التجهيزات الميدانية والشواهد ثم رفع طلب التقييم والاعتماد للترخيص النهائي. "
                            f"(يُحظر قبول الطلاب أو بدء الدراسة قبل صدور الترخيص النهائي)."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )

                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE2B_INITIAL_LICENSE_ISSUED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"إصدار الترخيص الأولي ({lic_num}) بمهلة تجهيز حتى ({expiry_date}) للطلب ({opening_req.request_number}).",
                    request=request,
                )
                messages.success(
                    request,
                    f"تم إصدار قرار «الترخيص الأولي (المبدئي)» رقم ({lic_num}) بمهلة تجهيز حتى ({expiry_date}) وإشعار الجامعة بنجاح."
                )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_submit_preparation(request, pk):
    """
    Stage 2 (C): After receiving the Initial License and completing physical infrastructure/labs/faculty preparation,
    University submits the readiness completion package requesting General/Special Accreditation & Final License assessment.
    Advances to STAGE_3_FEES_PENDING and routes directly to COUNCIL_SECRETARY (Central Secretariat Hub).
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if not (_can_university_user_access_opening(request.user, opening_req) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: رفع ملف استكمال التجهيزات وطلب التقييم النهائي مخصص للمؤسسة/الكلية المعنية فقط.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION:
        return HttpResponseForbidden("لا يمكن رفع طلب استكمال التجهيزات والاعتماد إلا بعد صدور قرار الترخيص الأولي.")

    if request.method == 'POST':
        notes = request.POST.get('preparation_completion_notes', '').strip()
        prep_fields = ['premises_ownership_file', 'faculty_equipment_file', 'curriculum_nars_file', 'bylaws_statute_file']
        for fname in prep_fields:
            f_ok, f_err = _validate_opening_upload(request.FILES.get(fname))
            if not f_ok:
                messages.error(request, f_err)
                return redirect('institutions:opening_detail', pk=opening_req.pk)
        with transaction.atomic():
            for fname in prep_fields:
                if request.FILES.get(fname):
                    setattr(opening_req, fname, request.FILES[fname])

            opening_req.preparation_completion_notes = notes or "تم استكمال البنية التحتية والمعامل والكادر الأكاديمي وفق شروط الترخيص الأولي."
            opening_req.preparation_submitted_at = timezone.now()
            opening_req.stage = OpeningRequest.Stage.STAGE_3_FEES_PENDING
            opening_req.save()

            # Route directly to DG Finance (for fee notice) + DG Accreditation (technical follow-up) — Secretariat does NOT gate Stage 3!
            for sec in _dedupe_users(_get_active_users([
                User.Roles.DG_FINANCE_ADMIN,
                User.Roles.DG_ACCREDITATION,
            ])):
                send_notification(
                    user=sec,
                    title=f"إحالة طلب تقييم جاهزية افتتاح بعد الترخيص الأولي ({opening_req.proposed_name}) — {opening_req.institution.name}",
                    message=(
                        f"استكملت جامعة ({opening_req.institution.name}) تجهيزات الترخيص الأولي رقم ({opening_req.initial_license_number}) "
                        f"وقدمت ملف طلب تقييم الجاهزية للترخيص النهائي (رقم الطلب: {opening_req.request_number}). يرجى إصدار إشعار الرسوم لفتح الفحص المكتبي."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )
            for mohe in _get_active_users([User.Roles.MOHE_EDUCATIONAL_SECTOR]):
                send_notification(
                    user=mohe,
                    title=f"تقدّم الجامعة لمرحلة التقييم والترخيص النهائي ({opening_req.request_number})",
                    message=f"أعلنت جامعة ({opening_req.institution.name}) استكمال تجهيزات الترخيص الأولي ({opening_req.initial_license_number}) وأُحيل الملف لمجلس الاعتماد.",
                    url=f"/institutions/opening/{opening_req.pk}/",
                )

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE2C_PREPARATION_SUBMITTED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"تقديم ملف استكمال التجهيزات بعد الترخيص الأولي ({opening_req.initial_license_number}) لمجلس الاعتماد.",
                request=request,
            )
        messages.success(
            request,
            "تم إرسال ملف استكمال التجهيزات وطلب الاعتماد العام/الخاص إلى سكرتارية الأمانة العامة بمجلس الاعتماد بنجاح."
        )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 3: FINANCE FEE NOTICE -> UNIVERSITY PAYMENT -> FINANCE CLEARANCE -> DESK REVIEW
# ==============================================================================

@login_required
def opening_issue_fee_notice(request, pk):
    """Stage 3 (A): Strictly DG_FINANCE_ADMIN issues opening evaluation fee notice to University."""
    if not _is_finance_opening_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار إشعار رسوم تقييم الافتتاح مخصص حصراً لمدير عام الشؤون المالية والإدارية.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_3_FEES_PENDING:
        return HttpResponseForbidden("لا يمكن إصدار إشعار الرسوم إلا للطلبات في مرحلة انتظار الرسوم (STAGE_3_FEES_PENDING).")

    if request.method == 'POST':
        amt_str = request.POST.get('evaluation_fee_amount', '500000').strip()
        try:
            amt = Decimal(amt_str)
        except InvalidOperation:
            amt = Decimal('500000.00')

        opening_req.evaluation_fee_amount = amt
        opening_req.fee_invoice_number = f"INV-OPEN-{timezone.now().year}-{opening_req.pk:04d}"
        opening_req.fee_verified = False
        opening_req.stage = OpeningRequest.Stage.STAGE_3_FEES_PENDING
        opening_req.save(update_fields=['evaluation_fee_amount', 'fee_invoice_number', 'fee_verified', 'stage', 'updated_at'])

        for u in _get_university_users(opening_req.institution):
            send_notification(
                user=u,
                title=f"إشعار رسوم تقييم جاهزية الافتتاح ({opening_req.fee_invoice_number})",
                message=(
                    f"أصدرت الشؤون المالية بمجلس الاعتماد إشعار رسوم تقييم الافتتاح رقم ({opening_req.fee_invoice_number}) "
                    f"بمبلغ ({amt:,.2f}) لطلب ({opening_req.proposed_name}). يرجى السداد وإرفاق السند."
                ),
                url=f"/institutions/opening/{opening_req.pk}/",
            )
        for sec in _get_active_users([User.Roles.COUNCIL_SECRETARY]):
            send_notification(
                user=sec,
                title=f"صدور إشعار رسوم طلب الافتتاح ({opening_req.fee_invoice_number})",
                message=f"أصدرت الشؤون المالية إشعار الرسوم بمبلغ ({amt:,.2f}) لجامعة ({opening_req.institution.name}).",
                url=f"/institutions/opening/{opening_req.pk}/",
            )
        record_audit_log(
            user=request.user,
            action='OPENING_STAGE3A_FEE_ISSUED',
            target_model='OpeningRequest',
            target_id=opening_req.pk,
            details=f"إصدار إشعار رسوم ({opening_req.fee_invoice_number}) بمبلغ ({amt}) للطلب ({opening_req.request_number}).",
            request=request,
        )
        messages.success(request, f"تم إصدار إشعار الرسوم ({opening_req.fee_invoice_number}) وإرساله للجامعة وسكرتارية الأمانة.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_upload_fee_receipt(request, pk):
    """Stage 3 (A-Pay): University uploads validated fee payment receipt -> routes to STAGE_3_FEE_VERIFICATION (Finance Gate)."""
    from apps.accreditation.views import _validate_uploaded_file

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if not (_can_university_user_access_opening(request.user, opening_req) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك بإرفاق سند السداد لهذا الطلب.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_3_FEES_PENDING:
        return HttpResponseForbidden("الطلب ليس في مرحلة تسديد الرسوم حالياً.")

    if request.method == 'POST':
        receipt = request.FILES.get('fee_receipt_file')
        if not receipt:
            messages.error(request, "يرجى إرفاق ملف سند سداد رسوم تقييم الافتتاح.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)
        ok_f, err_f = _validate_uploaded_file(receipt)
        if not ok_f:
            messages.error(request, err_f)
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        opening_req.fee_receipt_file = receipt
        opening_req.fee_paid_at = timezone.now()
        opening_req.fee_verified = False
        opening_req.stage = OpeningRequest.Stage.STAGE_3_FEE_VERIFICATION
        opening_req.save(update_fields=['fee_receipt_file', 'fee_paid_at', 'fee_verified', 'stage', 'updated_at'])

        for fin in _dedupe_users(_get_active_users([User.Roles.DG_FINANCE_ADMIN, User.Roles.COUNCIL_SECRETARY])):
            send_notification(
                user=fin,
                title=f"سند سداد رسوم الافتتاح بانتظار الاعتماد والإبراء المالي ({opening_req.request_number})",
                message=(
                    f"أرفقت جامعة ({opening_req.institution.name}) سند سداد رسوم تقييم افتتاح ({opening_req.proposed_name}). "
                    f"يرجى مراجعة السند واعتماد الإبراء المالي لفتح الفحص المكتبي."
                ),
                url=f"/institutions/opening/{opening_req.pk}/",
            )
        record_audit_log(
            user=request.user,
            action='OPENING_STAGE3A_RECEIPT_UPLOADED',
            target_model='OpeningRequest',
            target_id=opening_req.pk,
            details=f"رفع سند سداد رسوم الافتتاح للطلب ({opening_req.request_number}) بانتظار التحقق المالي.",
            request=request,
        )
        messages.success(request, "تم إرفاق سند سداد الرسوم وإحالته إلى مدير عام الشؤون المالية للتحقق وإصدار الإبراء المالي.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_verify_fee_payment(request, pk):
    """
    Stage 3 (B — Mandatory Financial Clearance Gate):
    STRICTLY DG_FINANCE_ADMIN verifies the uploaded receipt and issues financial clearance
    (advancing to STAGE_3_DESK_REVIEW and notifying Central Secretariat Hub + DG Accreditation)
    OR rejects the receipt back to STAGE_3_FEES_PENDING.
    """
    if not _is_finance_opening_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: التحقق من سند السداد وإصدار الإبراء المالي مخصص حصراً لمدير عام الشؤون المالية والإدارية.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_3_FEE_VERIFICATION:
        return HttpResponseForbidden("الطلب ليس في مرحلة انتظار التحقق والإبراء المالي (STAGE_3_FEE_VERIFICATION).")

    if request.method == 'POST':
        fin_action = request.POST.get('finance_action', 'APPROVE_CLEARANCE').strip()
        notes = request.POST.get('fee_verification_notes', '').strip()

        with transaction.atomic():
            opening_req.fee_verified_by = request.user
            opening_req.fee_verified_at = timezone.now()
            opening_req.fee_verification_notes = notes

            if fin_action == 'REJECT_RECEIPT':
                opening_req.fee_verified = False
                opening_req.stage = OpeningRequest.Stage.STAGE_3_FEES_PENDING
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"ملاحظة مالية على سند سداد رسوم الافتتاح ({opening_req.request_number})",
                        message=f"أعادت الشؤون المالية سند السداد لعدم المطابقة. الملاحظات: {notes or 'يرجى إرفاق سند توريد بنكي واضح ومطابق.'}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, "تمت إعادة سند السداد للجامعة لإرفاق سند مطابق.")
            else:
                opening_req.fee_verified = True
                opening_req.stage = OpeningRequest.Stage.STAGE_3_DESK_REVIEW
                opening_req.save()
                # Notify DG Accreditation EXCLUSIVELY to start Desk Review (Secretariat does not intervene in Desk Review)
                for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                    send_notification(
                        user=dg,
                        title=f"صدور الإبراء المالي وجاهزية الفحص المكتبي ({opening_req.request_number}) — {opening_req.institution.name}",
                        message=(
                            f"اعتمدت الشؤون المالية سند سداد رسوم تقييم افتتاح «{opening_req.proposed_name}». "
                            f"الملف جاهز الآن لإجراء الفحص المكتبي وتقييم المؤشرات عبر مدير عام الاعتماد والترخيص."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"اعتماد الإبراء المالي لطلب الافتتاح ({opening_req.request_number})",
                        message=f"تم التحقق المالي واعتماد سداد رسوم طلب افتتاح «{opening_req.proposed_name}»، وانتقل الملف لمدير عام الاعتماد والترخيص للفحص المكتبي.",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(request, "تم اعتماد الإبراء المالي بنجاح وإحالة الملف مباشرةً إلى مدير عام الاعتماد والترخيص لإجراء الفحص المكتبي.")

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE3B_FINANCE_{fin_action}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"قرار الشؤون المالية على سند السداد للطلب ({opening_req.request_number}): {fin_action}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_desk_review(request, pk):
    """
    Stage 3 (C): Strictly DG Accreditation (DG_ACCREDITATION) desk-reviews each readiness indicator & core docs.
    COUNCIL_SECRETARY & DG_FINANCE_ADMIN are strictly blocked (403).
    Blocks passing if any indicator is marked NEEDS_COMPLETION.
    On PASS: advances cleanly to STAGE_4_COMMITTEE_ASSIGNMENT (before COI and Visit Plan).
    """
    if not _is_desk_review_actor(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: الفحص المكتبي وتقييم مؤشرات طلب الافتتاح مخصص حصراً لمدير عام الاعتماد والترخيص."
        )

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_3_DESK_REVIEW:
        return HttpResponseForbidden("لا يمكن إجراء الفحص المكتبي إلا بعد اعتماد الإبراء المالي (STAGE_3_DESK_REVIEW).")
    if not opening_req.fee_verified:
        return HttpResponseForbidden("حظر إجرائي: لا يمكن اعتماد الفحص المكتبي قبل صدور الإبراء المالي من الشؤون المالية.")

    if request.method == 'POST':
        desk_action = request.POST.get('desk_action', '').strip()
        notes = request.POST.get('desk_review_notes', '').strip()

        with transaction.atomic():
            deficiency_indicator_codes = []
            for resp in opening_req.indicator_responses.select_related('indicator').all():
                st = request.POST.get(f'desk_{resp.pk}', '').strip()
                dn = request.POST.get(f'dnote_{resp.pk}', '').strip()
                changed = False
                if st in dict(OpeningIndicatorResponse.DeskCheck.choices):
                    resp.desk_review_status = st
                    changed = True
                if dn:
                    resp.desk_notes = dn
                    changed = True
                if changed:
                    resp.save(update_fields=['desk_review_status', 'desk_notes', 'updated_at'])
                if resp.desk_review_status == OpeningIndicatorResponse.DeskCheck.NEEDS_COMPLETION:
                    deficiency_indicator_codes.append(resp.indicator.code)

            if desk_action != 'DEFICIENCY' and deficiency_indicator_codes:
                messages.error(
                    request,
                    f"لا يمكن اعتماد استيفاء الفحص المكتبي مع وجود مؤشرات مصنفة كـ (ناقص — مطلوب استكمال): {', '.join(deficiency_indicator_codes[:6])}. "
                    f"يرجى اختيار «إرسال إشعار استكمال نواقص للجامعة» أو تعديل حالة المؤشرات."
                )
                return redirect('institutions:opening_detail', pk=opening_req.pk)

            opening_req.desk_reviewed_by = request.user
            opening_req.desk_reviewed_at = timezone.now()
            opening_req.desk_review_notes = notes

            if desk_action == 'DEFICIENCY':
                opening_req.stage = OpeningRequest.Stage.STAGE_3_DEFICIENCY
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"إشعار استكمال نواقص الفحص المكتبي لطلب الافتتاح ({opening_req.request_number})",
                        message=f"رصد مدير عام الاعتماد والترخيص نواقص في ملف افتتاح ({opening_req.proposed_name}) قبل النزول الميداني. التفاصيل: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, "تم حفظ تقييم المؤشرات وإرسال إشعار استكمال النواقص إلى الجامعة قبل تشكيل اللجنة الميدانية.")
            else:
                opening_req.stage = OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"استيفاء الفحص المكتبي لطلب الافتتاح ({opening_req.request_number})",
                        message=f"استوفى طلب افتتاح ({opening_req.proposed_name}) الفحص المكتبي لدى مدير عام الاعتماد والترخيص، وجارٍ تشكيل اللجنة الفنية الميدانية.",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(
                    request,
                    "تم اعتماد الفحص المكتبي وتقييم المؤشرات بنجاح والانتقال إلى المرحلة 4 (أ): تشكيل اللجنة الفنية وتعيين رئيسها."
                )

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE3C_DESK_{desk_action or "PASS"}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"نتيجة الفحص المكتبي لطلب الافتتاح ({opening_req.request_number}): {desk_action}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 4 (A -> B -> C -> D -> E):
#   4A: Committee Formation & Chair Designation (Strictly DG_ACCREDITATION)
#   4B: Mandatory COI Signing / Conflict Decline Gate (Assigned Committee Members)
#   4C: Official Site Visit Plan Creation & Approval (Strictly DG_ACCREDITATION, AFTER COI)
#   4D: Site Visit Execution (2023 Scoring + Tables) & Chair Final Field Report
#   4E: Quick Technical Review & Direct Elevation to Council Chairman (Strictly DG_ACCREDITATION)
# ==============================================================================

@login_required
def opening_assign_committee(request, pk):
    """
    Stage 4 (A): Strictly DG_ACCREDITATION forms the conflict-free Technical Committee
    and designates the Committee Chair. Does NOT create the Visit Plan yet — advances to
    STAGE_4_COI_PENDING so every member must sign COI (or decline for conflict) first!
    Also allowed during STAGE_4_COI_PENDING to add/replace members who declined COI.
    """
    if not _is_committee_assigner_actor(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: تشكيل اللجنة الفنية الميدانية وتعيين رئيسها مخصص حصراً لمدير عام الاعتماد والترخيص."
        )

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    allowed_stages = {
        OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT,
        OpeningRequest.Stage.STAGE_4_COI_PENDING,
        OpeningRequest.Stage.STAGE_4_VISIT_PLAN,
    }
    if opening_req.stage not in allowed_stages:
        return HttpResponseForbidden(
            "لا يمكن تشكيل أو تعديل اللجنة الميدانية إلا بعد اجتياز الفحص المكتبي وقبل اعتماد خطة الزيارة."
        )

    if request.method == 'POST':
        expert_ids = list(request.POST.getlist('expert_ids'))
        chair_id_raw = request.POST.get('chair_id', '').strip()
        if chair_id_raw.isdigit() and chair_id_raw not in expert_ids:
            expert_ids.append(chair_id_raw)

        if not expert_ids:
            messages.error(request, "يرجى اختيار خبير فني واحد على الأقل لتشكيل اللجنة الميدانية.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        experts = list(
            User.objects.filter(
                pk__in=expert_ids,
                role__in=[User.Roles.EXTERNAL_REVIEWER, User.Roles.SURVEILLANCE_AUDITOR],
                is_active=True,
                approval_status=User.ApprovalStatus.APPROVED,
            ).exclude(institution_id=opening_req.institution_id)
        )
        if not experts:
            messages.error(request, "لم يتم العثور على خبراء فنيين مؤهلين (غير منتمين لنفس الجامعة) ضمن الاختيار.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        chair_user = None
        if chair_id_raw.isdigit():
            chair_pk = int(chair_id_raw)
            chair_user = next((e for e in experts if e.pk == chair_pk), None)
        if chair_user is None:
            chair_user = experts[0]

        with transaction.atomic():
            opening_req.technical_committee.set(experts)
            opening_req.committee_chair = chair_user
            # Preserve existing COI signatures only for retained members
            retained_ids = {e.pk for e in experts}
            removed_signed = [
                u for u in opening_req.committee_coi_declared_by.all()
                if u.pk not in retained_ids
            ]
            if removed_signed:
                opening_req.committee_coi_declared_by.remove(*removed_signed)

            signed_ids = set(opening_req.committee_coi_declared_by.values_list('pk', flat=True))
            if retained_ids.issubset(signed_ids):
                opening_req.stage = OpeningRequest.Stage.STAGE_4_VISIT_PLAN
            else:
                opening_req.stage = OpeningRequest.Stage.STAGE_4_COI_PENDING
            opening_req.save(update_fields=['committee_chair', 'stage', 'updated_at'])

            for exp in experts:
                role_label = "رئيس اللجنة الفنية" if exp.pk == chair_user.pk else "عضو اللجنة الفنية"
                send_notification(
                    user=exp,
                    title=f"تكليف ({role_label}) لزيارة جاهزية افتتاح ({opening_req.request_number}) — بانتظار إقرار النزاهة",
                    message=(
                        f"كلّفك مدير عام الاعتماد والترخيص بصفة ({role_label}) لتقييم جاهزية استحداث "
                        f"«{opening_req.proposed_name}» بجامعة ({opening_req.institution.name}). "
                        f"يرجى الدخول وتوقيع إقرار النزاهة وعدم تضارب المصالح (COI) ليتسنى اعتماد خطة الزيارة الميدانية."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE4A_COMMITTEE_ASSIGNED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=(
                    f"تشكيل اللجنة الفنية للطلب ({opening_req.request_number}) برئاسة "
                    f"({chair_user.get_full_name() or chair_user.username}) وعدد ({len(experts)}) أعضاء — بانتظار توقيع COI."
                ),
                request=request,
            )
        messages.success(
            request,
            f"تم تشكيل اللجنة الفنية برئاسة ({chair_user.get_full_name() or chair_user.username}) وإرسال طلبات توقيع إقرار النزاهة (COI) للأعضاء."
        )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_committee_coi_action(request, pk):
    """
    Stage 4 (B): Mandatory Conflict-of-Interest (COI) Gate for Assigned Technical Committee Members.
      - SIGN_COI: Records electronic COI signature. Once ALL active members have signed,
        auto-advances stage to STAGE_4_VISIT_PLAN and notifies DG_ACCREDITATION to create the Visit Plan.
      - DECLINE_COI: Member declares conflict of interest & withdraws; removed from committee and
        DG_ACCREDITATION is notified to assign a replacement.
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'committee_chair'), pk=pk)
    if not (_is_assigned_committee_member(request.user, opening_req) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: توقيع إقرار النزاهة مخصص حصراً لأعضاء اللجنة الفنية المكلّفين بهذا الطلب.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_4_COI_PENDING:
        return HttpResponseForbidden("بوابة توقيع إقرار النزاهة ليست مفتوحة حالياً لهذا الطلب.")

    if request.method == 'POST':
        coi_action = request.POST.get('coi_action', 'SIGN_COI').strip()

        with transaction.atomic():
            if coi_action == 'DECLINE_COI':
                reason = request.POST.get('decline_reason', '').strip()
                if not reason:
                    messages.error(request, "يرجى ذكر سبب الاعتذار أو الإفصاح عن تضارب المصالح.")
                    return redirect('institutions:opening_detail', pk=opening_req.pk)

                opening_req.technical_committee.remove(request.user)
                opening_req.committee_coi_declared_by.remove(request.user)
                opening_req.committee_coi_declined_by.add(request.user)
                decline_log = dict(opening_req.committee_coi_decline_notes or {})
                decline_log[str(request.user.pk)] = {
                    'name': request.user.get_full_name() or request.user.username,
                    'reason': reason,
                    'at': timezone.now().isoformat(),
                }
                opening_req.committee_coi_decline_notes = decline_log

                was_chair = (opening_req.committee_chair_id == request.user.pk)
                if was_chair:
                    opening_req.committee_chair = None

                if opening_req.technical_committee.count() == 0 or was_chair:
                    opening_req.stage = OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT
                else:
                    # Wait for DG Accreditation to replace the declined member (or confirm remaining committee)
                    opening_req.stage = OpeningRequest.Stage.STAGE_4_COI_PENDING
                opening_req.save(update_fields=['committee_chair', 'committee_coi_decline_notes', 'stage', 'updated_at'])

                for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                    send_notification(
                        user=dg,
                        title=f"اعتذار عضو لجنة لتضارب المصالح (COI) — {opening_req.request_number}",
                        message=(
                            f"أفصح العضو ({request.user.get_full_name() or request.user.username}) عن تضارب مصالح واعتذر عن "
                            f"المشاركة في لجنة افتتاح «{opening_req.proposed_name}». السبب: {reason}. يرجى استبداله أو إعادة التشكيل."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE4B_COI_DECLINED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"اعتذار عضو اللجنة ({request.user.username}) لتضارب المصالح: {reason}",
                    request=request,
                )
                messages.warning(request, "تم تسجيل اعتذارك وإفصاحك عن تضارب المصالح وإخطار مدير عام الاعتماد والترخيص لاستبدال العضوية.")
                return redirect('institutions:opening_dashboard')

            else:
                coi_confirmed = request.POST.get('coi_declared') in ('1', 'on', 'true', 'True')
                if not coi_confirmed:
                    messages.error(request, "يرجى التأشير على نص إقرار النزاهة وعدم تضارب المصالح قبل التوقيع.")
                    return redirect('institutions:opening_detail', pk=opening_req.pk)

                opening_req.committee_coi_declared_by.add(request.user)
                all_signed = opening_req.all_committee_coi_signed
                if all_signed:
                    opening_req.stage = OpeningRequest.Stage.STAGE_4_VISIT_PLAN
                    opening_req.save(update_fields=['stage', 'updated_at'])
                    for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                        send_notification(
                            user=dg,
                            title=f"اكتمال إقرارات النزاهة (COI) — جاهز لإنشاء خطة الزيارة ({opening_req.request_number})",
                            message=(
                                f"وقّع جميع أعضاء اللجنة الفنية إقرار النزاهة وعدم تضارب المصالح لطلب استحداث "
                                f"«{opening_req.proposed_name}» بجامعة ({opening_req.institution.name}). "
                                f"يرجى الآن إنشاء واعتماد خطة الزيارة الميدانية."
                            ),
                            url=f"/institutions/opening/{opening_req.pk}/",
                        )

                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE4B_COI_SIGNED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"توقيع إقرار النزاهة (COI) من عضو اللجنة ({request.user.username}) — اكتمال اللجنة: {all_signed}.",
                    request=request,
                )
                if all_signed:
                    messages.success(request, "تم توقيع إقرار النزاهة واكتمال توقيعات جميع أعضاء اللجنة — أُحيل الملف لمدير عام الاعتماد لإنشاء خطة الزيارة الميدانية.")
                else:
                    messages.success(request, "تم توقيع إقرار النزاهة بنجاح، وبانتظار استكمال توقيع بقية أعضاء اللجنة قبل إنشاء خطة الزيارة.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_create_visit_plan(request, pk):
    """
    Stage 4 (C): Official Site Visit Plan Creation & Dispatch — STRICTLY DG_ACCREDITATION,
    and STRICTLY AFTER all active committee members have signed COI!
    COUNCIL_SECRETARY is strictly blocked (403).
    """
    if not _is_committee_assigner_actor(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: إنشاء واعتماد خطة الزيارة الميدانية مخصص حصراً لمدير عام الاعتماد والترخيص."
        )

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'committee_chair'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_4_VISIT_PLAN:
        return HttpResponseForbidden(
            "لا يمكن إنشاء خطة الزيارة الميدانية إلا بعد اكتمال توقيع إقرار النزاهة (COI) من جميع أعضاء اللجنة."
        )
    if not opening_req.all_committee_coi_signed:
        return HttpResponseForbidden(
            "حظر نزاهة (COI Gate): لا يجوز اعتماد خطة الزيارة قبل توقيع جميع أعضاء اللجنة الفنية على إقرار النزاهة."
        )

    if request.method == 'POST':
        visit_date = request.POST.get('visit_date', '').strip()
        visit_end_date = request.POST.get('visit_end_date', '').strip() or visit_date
        schedule_notes = request.POST.get('visit_schedule_notes', '').strip()
        facilities_targets = request.POST.get('visit_plan_facilities_targets', '').strip()
        interviews_targets = request.POST.get('visit_plan_interviews_targets', '').strip()
        plan_file = request.FILES.get('visit_plan_file')

        if not visit_date or not schedule_notes:
            messages.error(request, "يرجى تحديد تاريخ بداية الزيارة والبرنامج والجدول الزمني للخطة.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        if visit_end_date < visit_date:
            messages.error(request, "خطأ في التواريخ: لا يجوز أن يكون تاريخ نهاية الزيارة أسبق من تاريخ بدايتها.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        if plan_file:
            ok_f, err_f = _validate_opening_upload(plan_file)
            if not ok_f:
                messages.error(request, err_f)
                return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            opening_req.visit_date = visit_date
            opening_req.visit_end_date = visit_end_date
            opening_req.visit_schedule_notes = schedule_notes
            opening_req.visit_plan_facilities_targets = facilities_targets
            opening_req.visit_plan_interviews_targets = interviews_targets
            if plan_file:
                opening_req.visit_plan_file = plan_file
            opening_req.visit_plan_created_by = request.user
            opening_req.visit_plan_created_at = timezone.now()
            opening_req.stage = OpeningRequest.Stage.STAGE_4_SITE_VISIT
            opening_req.save()

            for exp in opening_req.technical_committee.all():
                send_notification(
                    user=exp,
                    title=f"اعتماد خطة الزيارة الميدانية وبدء التنفيذ ({opening_req.request_number}) — {opening_req.institution.name}",
                    message=(
                        f"اعتمد مدير عام الاعتماد والترخيص خطة الزيارة الميدانية لتقييم جاهزية «{opening_req.proposed_name}» "
                        f"من ({visit_date}) إلى ({visit_end_date}). فُتحت الآن شاشات تقييم دليل 2023م (126 مؤشراً) والجداول التمهيدية لبدء التنفيذ."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )
            for u in _get_university_users(opening_req.institution):
                send_notification(
                    user=u,
                    title=f"إشعار بخطة وموعد الزيارة الميدانية لاستحداث البرنامج ({opening_req.request_number})",
                    message=(
                        f"اعتمد مدير عام الاعتماد والترخيص خطة الزيارة الميدانية لبرنامج «{opening_req.proposed_name}» "
                        f"خلال الفترة ({visit_date} — {visit_end_date}). البرنامج الزمني: {schedule_notes[:240]}"
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE4C_VISIT_PLAN_APPROVED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"اعتماد وإرسال خطة الزيارة الميدانية ({visit_date} إلى {visit_end_date}) للطلب ({opening_req.request_number}).",
                request=request,
            )
        messages.success(
            request,
            f"تم اعتماد خطة الزيارة الميدانية ({visit_date} — {visit_end_date}) وإشعار اللجنة والجامعة وفتح شاشات التقييم الميداني."
        )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_submit_field_report(request, pk):
    """
    Stage 4 (D): Field Execution Final Report Submission — STRICTLY Committee Chair (after ALL COI signed,
    Visit Plan approved, and on-site evaluation completed).
    Routes directly to DG_ACCREDITATION for Quick Technical Review (STAGE_4_DG_TECHNICAL_REVIEW).
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'committee_chair'), pk=pk)
    if not _is_committee_chair_or_fallback(request.user, opening_req):
        return HttpResponseForbidden(
            "غير مصرح لك: رفع التقرير الميداني النهائي وإقفال الزيارة مخصص حصراً لرئيس اللجنة الفنية المكلّفة."
        )
    if opening_req.stage != OpeningRequest.Stage.STAGE_4_SITE_VISIT:
        return HttpResponseForbidden("لا يمكن رفع التقرير الميداني إلا خلال مرحلة تنفيذ الزيارة الميدانية (STAGE_4_SITE_VISIT).")
    if not opening_req.all_committee_coi_signed and not request.user.is_superuser:
        return HttpResponseForbidden("حظر نزاهة (COI Gate): يجب اكتمال توقيع إقرار النزاهة من جميع أعضاء اللجنة قبل رفع التقرير الميداني.")
    if not opening_req.visit_plan_approved and not request.user.is_superuser:
        return HttpResponseForbidden("حظر إجرائي: لا يمكن رفع التقرير الميداني قبل اعتماد خطة الزيارة من مدير عام الاعتماد والترخيص.")

    if request.method == 'POST':
        field_report = request.POST.get('field_readiness_report', '').strip()
        halls_labs = request.POST.get('field_halls_labs_findings', '').strip()
        faculty_findings = request.POST.get('field_faculty_interviews_findings', '').strip()
        rec_cap_str = request.POST.get('field_recommended_capacity', '').strip()
        cap_just = request.POST.get('field_capacity_justification', '').strip()

        if not field_report:
            messages.error(request, "يرجى كتابة نص تقرير جاهزية الافتتاح الميداني.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        try:
            field_cap = max(1, int(rec_cap_str)) if rec_cap_str else opening_req.proposed_capacity
        except ValueError:
            field_cap = opening_req.proposed_capacity

        with transaction.atomic():
            opening_req.committee_coi_declared_by.add(request.user)
            for resp in opening_req.indicator_responses.all():
                st = request.POST.get(f'comm_{resp.pk}', '').strip()
                cn = request.POST.get(f'cnote_{resp.pk}', '').strip()
                if st in dict(OpeningIndicatorResponse.CommitteeCheck.choices):
                    resp.committee_verification_status = st
                if cn:
                    resp.committee_notes = cn
                resp.save(update_fields=['committee_verification_status', 'committee_notes', 'updated_at'])

            opening_req.field_readiness_report = field_report
            opening_req.field_halls_labs_findings = halls_labs
            opening_req.field_faculty_interviews_findings = faculty_findings
            opening_req.field_recommended_capacity = field_cap
            opening_req.field_capacity_justification = cap_just
            opening_req.field_report_submitted_by = request.user
            opening_req.field_report_submitted_at = timezone.now()
            opening_req.stage = OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW
            opening_req.save()

            # Phase 3 (2023 Guide): Compute & persist official weighted score, 80% gate, faculty veto & guiding capacity
            eval_summary = compute_program_establishment_2023_summary(opening_req, persist=True)

            # Route DIRECTLY to DG Accreditation for Quick Technical Review & Elevation to Council Chairman
            for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                send_notification(
                    user=dg,
                    title=f"اكتمال التقرير الميداني للجنة الفنية بانتظار مراجعتك ({opening_req.request_number})",
                    message=(
                        f"رفع رئيس اللجنة الفنية التقرير الميداني لطلب استحداث «{opening_req.proposed_name}» "
                        f"بجامعة ({opening_req.institution.name}) بنتيجة موزونة ({eval_summary['weighted_total_score']}%) "
                        f"وطاقة استيعابية مقترحة ({field_cap} مقعداً). يرجى إجراء المراجعة الفنية السريعة والرفع لرئيس المجلس."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE4D_FIELD_REPORT_SUBMITTED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=(
                    f"رفع التقرير الميداني النهائي من رئيس اللجنة ({request.user.username}) بسعة مقترحة ({field_cap}) "
                    f"ونتيجة موزونة ({eval_summary['weighted_total_score']}%) — أُحيل لمدير عام الاعتماد للمراجعة الفنية."
                ),
                request=request,
            )
        messages.success(
            request,
            f"تم رفع التقرير الميداني النهائي (السعة المقترحة: {field_cap} مقعداً) وإحالته إلى مدير عام الاعتماد والترخيص للمراجعة الفنية السريعة."
        )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_dg_technical_review(request, pk):
    """
    Stage 4 (E): Quick Technical Review & Direct Dossier Elevation — STRICTLY DG_ACCREDITATION!
      - APPROVE_AND_ELEVATE: Elevates directly to STAGE_5_BOARD_RECOMMENDATION (Council Chairman),
        sending archival/tracking notices ONLY to Secretary-General & Secretariat (matching Accreditation cycle).
      - RETURN_TO_COMMITTEE: Returns to STAGE_4_SITE_VISIT with technical notes for the Committee Chair.
    """
    if not _is_desk_review_actor(request.user):
        return HttpResponseForbidden(
            "غير مصرح لك: المراجعة الفنية السريعة ورفع ملف الجاهزية لرئيس المجلس مخصص حصراً لمدير عام الاعتماد والترخيص."
        )

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'committee_chair'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW:
        return HttpResponseForbidden("الطلب ليس في مرحلة المراجعة الفنية السريعة لمدير عام الاعتماد والترخيص.")

    if request.method == 'POST':
        dg_action = request.POST.get('dg_action', 'APPROVE_AND_ELEVATE').strip()
        notes = request.POST.get('dg_technical_review_notes', '').strip()

        with transaction.atomic():
            opening_req.dg_technical_review_notes = notes
            opening_req.dg_technical_reviewed_by = request.user
            opening_req.dg_technical_reviewed_at = timezone.now()

            if dg_action == 'RETURN_TO_COMMITTEE':
                if not notes:
                    messages.error(request, "يرجى كتابة الملاحظات الفنية المطلوب استكمالها عند إعادة التقرير للجنة الميدانية.")
                    return redirect('institutions:opening_detail', pk=opening_req.pk)
                opening_req.stage = OpeningRequest.Stage.STAGE_4_SITE_VISIT
                opening_req.save(update_fields=['dg_technical_review_notes', 'dg_technical_reviewed_by', 'dg_technical_reviewed_at', 'stage', 'updated_at'])
                for exp in opening_req.technical_committee.all():
                    send_notification(
                        user=exp,
                        title=f"إعادة التقرير الميداني للاستكمال الفني ({opening_req.request_number})",
                        message=f"أعاد مدير عام الاعتماد والترخيص التقرير الميداني لاستحداث «{opening_req.proposed_name}» لاستكمال الملاحظات: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE4E_DG_RETURNED_TO_COMMITTEE',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"إعادة التقرير الميداني للجنة الفنية للاستكمال: {notes}",
                    request=request,
                )
                messages.warning(request, "تمت إعادة التقرير الميداني إلى اللجنة الفنية لاستكمال الملاحظات المطلوبة.")
            else:
                eval_summary = compute_program_establishment_2023_summary(opening_req, persist=True)
                opening_req.stage = OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION
                opening_req.save(update_fields=['dg_technical_review_notes', 'dg_technical_reviewed_by', 'dg_technical_reviewed_at', 'stage', 'updated_at'])

                # Direct Elevation to Council Chairman (matching updated Accreditation Cycle!)
                for chair in get_chairman_users():
                    send_notification(
                        user=chair,
                        title=f"ملف جاهزية استحداث مرفوع من مدير عام الاعتماد لمجلس الإدارة ({opening_req.proposed_name}) — {opening_req.institution.name}",
                        message=(
                            f"أكمل مدير عام الاعتماد والترخيص المراجعة الفنية لطلب الاستحداث ({opening_req.request_number}) "
                            f"بنتيجة موزونة ({eval_summary['weighted_total_score']}%) وطاقة استيعابية مقترحة "
                            f"({opening_req.field_recommended_capacity or opening_req.proposed_capacity} مقعداً). "
                            f"الملف جاهز لإدراجه في جلسة تصويت لمجلس الإدارة."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                # Archival / awareness notice ONLY for Secretary-General & Secretariat (no operational gate)
                for obs in _dedupe_users(_get_active_users([User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY])):
                    send_notification(
                        user=obs,
                        title=f"إشعار علم وأرشفة: رفع ملف استحداث ({opening_req.request_number}) لرئيس المجلس",
                        message=(
                            f"رفع مدير عام الاعتماد والترخيص الملف الجامع لاستحداث «{opening_req.proposed_name}» بجامعة ({opening_req.institution.name}) "
                            f"مباشرةً إلى رئيس المجلس لإدراجه في جلسة مجلس الإدارة (للعلم والمتابعة والأرشفة الإدارية)."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )

                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE4E_DG_ELEVATED_TO_CHAIRMAN',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"اعتماد المراجعة الفنية السريعة ورفع ملف الاستحداث ({opening_req.request_number}) مباشرةً لرئيس المجلس.",
                    request=request,
                )
                messages.success(
                    request,
                    "تم اعتماد المراجعة الفنية السريعة ورفع الملف الجامع مباشرةً إلى رئيس مجلس الإدارة لإدراجه في جلسة التصويت (مع إخطار الأمانة العامة للأرشفة)."
                )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 5: CENTRAL SECRETARIAT HUB -> SECRETARY GENERAL -> COUNCIL BOARD -> CONDITIONAL GATE
# ==============================================================================

@login_required
def opening_secretariat_memo(request, pk):
    """
    RETIRED LEGACY ROUTE: Separation of Powers Alignment with Updated Accreditation Cycle.
    Secretariat (COUNCIL_SECRETARY) is archival/tracking only; DG Accreditation reviews field reports
    in Stage 4E (opening_dg_technical_review) and elevates directly to Council Chairman (Stage 5).
    """
    return HttpResponseForbidden(
        "تم إيقاف هذا المسار القديم تطبيقاً لفصل الصلاحيات الموحّد: "
        "لا تتدخل سكرتارية الأمانة في المسار الفني لدورة الافتتاح؛ يتولى مدير عام الاعتماد والترخيص المراجعة الفنية والرفع المباشر لرئيس المجلس (المرحلة 4هـ)."
    )


@login_required
def opening_secgen_elevate(request, pk):
    """
    RETIRED LEGACY ROUTE: Separation of Powers Alignment with Updated Accreditation Cycle.
    Secretary-General (COUNCIL_SECRETARY_GENERAL) is supervisory/archival only on Opening;
    DG Accreditation elevates directly to Council Chairman (STAGE_5_BOARD_RECOMMENDATION).
    """
    return HttpResponseForbidden(
        "تم إيقاف هذا المسار القديم تطبيقاً لفصل الصلاحيات الموحّد: "
        "دور الأمين العام في دورة الافتتاح إشرافي وأرشيفي كما في دورة الاعتماد المحدّثة، ويتم الرفع الفني مباشرةً من مدير عام الاعتماد والترخيص إلى رئيس المجلس."
    )


@login_required
def opening_docket_board_meeting(request, pk):
    """
    Stage 5 (C-1 — Mandatory Collective Board Governance Gate):
    STRICTLY COUNCIL_CHAIRMAN creates a formal CouncilMeeting, adds an Opening Readiness AgendaItem,
    opens a SECRET CouncilBallot, invites Board Members, and links them to this OpeningRequest.
    """
    if not _is_chairman_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إدراج طلب الافتتاح في جلسة تصويت لمجلس الإدارة مخصص حصراً لرئيس المجلس.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION:
        return HttpResponseForbidden("يجب استكمال المراجعة الفنية لمدير عام الاعتماد والترخيص ورفع الطلب للمرحلة 5 قبل إدراجه في جلسة مجلس الإدارة.")

    if request.method == 'POST':
        meeting_date = request.POST.get('meeting_date', '').strip() or str(timezone.now().date())
        location = request.POST.get('location', '').strip() or "قاعة اجتماعات مجلس الاعتماد الأكاديمي"
        member_ids = request.POST.getlist('member_ids')

        with transaction.atomic():
            seq = CouncilMeeting.objects.count() + 1
            meeting_num = f"MEET-OPEN-{timezone.now().year}-{seq:03d}"
            meeting = CouncilMeeting.objects.create(
                meeting_number=meeting_num,
                meeting_type=CouncilMeeting.MeetingType.EXTRAORDINARY,
                meeting_date=meeting_date,
                location=location,
                chairperson_name=request.user.get_full_name() or request.user.username,
                chairperson_user=request.user,
                use_dynamic_quorum=True,
                meeting_agenda=f"التصويت على جاهزية طلب افتتاح ({opening_req.proposed_name}) — {opening_req.institution.name}",
                status=CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
            )

            eval_summary = compute_program_establishment_2023_summary(opening_req, persist=True)
            veto_txt = "مفعّل — مانع للافتتاح!" if eval_summary['critical_faculty_veto_triggered'] else "مستوفٍ (لا يوجد فيتو)"
            agenda_item = CouncilAgendaItem.objects.create(
                meeting=meeting,
                item_number="1",
                position=1,
                title=f"التوصية الفنية لاستحداث برنامج ({opening_req.proposed_name}) — {opening_req.institution.name}",
                item_category=CouncilAgendaItem.ItemCategory.ACCREDITATION_COMMITTEE_REPORT,
                referring_entity="مدير عام الاعتماد والترخيص (دليل استحداث البرامج 2023م)",
                description=(
                    f"مناقشة مراجعة مدير عام الاعتماد والتقرير الميداني لطلب استحداث برنامج ({opening_req.get_entity_type_display()}): "
                    f"«{opening_req.proposed_name}» — النتيجة الموزونة (8 معايير / 100%): ({eval_summary['weighted_total_score']}%) "
                    f"| عتبة 80%: ({'مستوفاة' if eval_summary['passed_80_threshold'] else 'غير مستوفاة'}) "
                    f"| الفيتو الحرج لأعضاء هيئة التدريس (معيار 4): ({veto_txt}) "
                    f"| الطاقة الاستيعابية المقترحة ميدانياً: ({opening_req.field_recommended_capacity or eval_summary['capacity']['recommended_cap']} مقعداً)."
                ),
                initial_recommendation=(
                    f"[{eval_summary['verdict_label']}] "
                    + ((opening_req.dg_technical_review_notes or opening_req.secretariat_final_memo)[:320] or "إصدار التوصية الفنية")
                ),
                required_action=CouncilAgendaItem.RequiredAction.APPROVAL,
                status=CouncilAgendaItem.ItemStatus.SCHEDULED,
            )

            board_qs = User.objects.filter(
                role__in=[User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN],
                is_active=True,
                approval_status=User.ApprovalStatus.APPROVED,
            )
            if member_ids:
                board_qs = board_qs.filter(pk__in=member_ids)
            invited_members = list(board_qs)

            CouncilMeetingAttendance.objects.get_or_create(
                meeting=meeting,
                member=request.user,
                defaults={
                    'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                    'status': CouncilMeetingAttendance.RSVPStatus.CONFIRMED,
                    'is_currently_present': True,
                    'created_by': request.user,
                    'sent_by': request.user,
                    'invitation_sent_at': timezone.now(),
                    'confirmed_at': timezone.now(),
                },
            )
            for m in invited_members:
                CouncilMeetingAttendance.objects.get_or_create(
                    meeting=meeting,
                    member=m,
                    defaults={
                        'attendee_category': CouncilMeetingAttendance.AttendeeCategory.VOTING_MEMBER,
                        'status': CouncilMeetingAttendance.RSVPStatus.INVITED,
                        'is_currently_present': False,
                        'created_by': request.user,
                        'sent_by': request.user,
                        'invitation_sent_at': timezone.now(),
                    },
                )
                send_notification(
                    user=m,
                    title=f"دعوة لجلسة تصويت مجلس الإدارة على طلب افتتاح ({meeting_num})",
                    message=(
                        f"دعاكم رئيس المجلس لحضور الجلسة ({meeting_num}) بتاريخ ({meeting_date}) "
                        f"للتصويت السري على جاهزية افتتاح «{opening_req.proposed_name}» بجامعة ({opening_req.institution.name})."
                    ),
                    url=f"/decisions/phase3/meetings/{meeting.pk}/",
                )

            # ملاحظة حوكمة موحّدة: لا يُفتح صندوق الاقتراع قبل اكتمال النصاب وبدء الجلسة فعلياً من قاعة الجلسة (chairman_start_session).
            opening_req.docketed_meeting = meeting
            opening_req.docketed_agenda_item = agenda_item
            opening_req.docketed_ballot = None
            opening_req.save(update_fields=['docketed_meeting', 'docketed_agenda_item', 'docketed_ballot', 'updated_at'])

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE5C_DOCKETED_IN_BOARD_MEETING',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"إدراج طلب الافتتاح ({opening_req.request_number}) في جلسة المجلس ({meeting_num}) وإرسال الدعوات بانتظار النصاب وبدء الجلسة.",
                request=request,
            )

        messages.success(
            request,
            f"تم إنشاء جلسة مجلس الإدارة ({meeting_num}) وإرسال الدعوات للأعضاء بنجاح. "
            f"سيُفتح الاقتراع السري تلقائياً فور اكتمال النصاب وبدء الجلسة من قاعة الجلسة الموحّدة."
        )
        return redirect('decisions:phase3_meeting_room', meeting_pk=meeting.pk)

    return redirect('institutions:opening_detail', pk=opening_req.pk)


def _advance_post_board_approval(opening_req, actor, decree_ref, rec_label):
    """
    Helper routing approved OpeningRequest after FULL_READINESS or verified CONDITIONAL_READINESS:
      - If requires_supreme_council_approval (College / Postgraduate / Public University) -> STAGE_6_SUPREME_COUNCIL_APPROVAL
      - Otherwise -> STAGE_6_MINISTRY_FINAL_LICENSE directly to H.E. Minister.
    """
    if opening_req.requires_supreme_council_approval and not opening_req.supreme_council_approved:
        opening_req.stage = OpeningRequest.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL
        opening_req.save()
        for sc in _get_active_users([User.Roles.SUPREME_COUNCIL_HE]):
            send_notification(
                user=sc,
                title=f"ملف افتتاح مرفوع لمصادقة المجلس الأعلى للتعليم العالي ({opening_req.request_number})",
                message=(
                    f"اجتاز طلب افتتاح ({opening_req.get_entity_type_display()}): «{opening_req.proposed_name}» "
                    f"بجامعة ({opening_req.institution.name}) تقييم مجلس الاعتماد الأكاديمي ({decree_ref}: {rec_label}) "
                    f"وهو مرفوع لمصادقة المجلس الأعلى للتعليم العالي وفق المادة (10) من قانون 13/2005."
                ),
                url=f"/institutions/opening/{opening_req.pk}/",
            )
        return True  # Routed to Supreme Council
    else:
        opening_req.stage = OpeningRequest.Stage.STAGE_6_MINISTRY_FINAL_LICENSE
        opening_req.save()
        for m_user in _get_active_users([User.Roles.MINISTER]):
            send_notification(
                user=m_user,
                title=f"توصية فنية من مجلس الاعتماد جاهزة للترخيص النهائي ({opening_req.request_number}): {rec_label}",
                message=(
                    f"رفع رئيس مجلس الاعتماد التوصية الفنية رقم ({decree_ref}) بشأن افتتاح ({opening_req.proposed_name}) "
                    f"بجامعة ({opening_req.institution.name}): [{rec_label}] — السعة المقترحة ميدانياً: "
                    f"({opening_req.field_recommended_capacity or opening_req.proposed_capacity} مقعداً)."
                ),
                url=f"/institutions/opening/{opening_req.pk}/",
            )
        return False


@login_required
def opening_board_recommendation(request, pk):
    """
    Stage 5 (C-2 — Collective Board Voting Gate Enforced):
    Council Chairman issues Technical Recommendation ONLY AFTER Board Meeting voting is closed & tallied (403 otherwise!):
      - FULL_READINESS -> Supreme Council (if College/Postgrad/Public) OR Minister (STAGE_6_MINISTRY_FINAL_LICENSE)
      - CONDITIONAL_READINESS -> STAGE_5_CONDITIONAL_FULFILLMENT
      - NOT_READY_REJECT -> STAGE_6_DENIED
    """
    if not _is_chairman_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار التوصية الفنية لمجلس الإدارة بشأن الافتتاح مخصص لرئيس المجلس.")

    opening_req = get_object_or_404(
        OpeningRequest.objects.select_related('institution', 'docketed_meeting', 'docketed_ballot', 'docketed_agenda_item'),
        pk=pk,
    )
    if opening_req.stage != OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION:
        return HttpResponseForbidden("لا يمكن إصدار التوصية الفنية للمجلس إلا بعد رفع الملف من أمين عام المجلس (STAGE_5_BOARD_RECOMMENDATION).")

    if not opening_req.is_board_vote_completed:
        return HttpResponseForbidden(
            "حظر حوكمة جماعية (المرحلة 5ج): لا يجوز إصدار التوصية الفنية منفرداً قبل إدراج طلب الافتتاح في جلسة رسمية "
            "لمجلس الإدارة وإجراء التصويت السري وإنهاء الجلسة وفرز الأصوات."
        )

    if request.method == 'POST':
        rec = request.POST.get('board_recommendation', '').strip()
        notes = request.POST.get('board_conditions_notes', '').strip()
        decree_ref = request.POST.get('board_decree_ref', '').strip() or f"توصية-افتتاح-{timezone.now().year}-{opening_req.pk:04d}"

        if rec not in dict(OpeningRequest.BoardRecommendation.choices):
            messages.error(request, "يرجى اختيار نوع التوصية الفنية للمجلس.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        # Phase 3 (2023 Guide) HARD STATUTORY GATES for FULL_READINESS Recommendation:
        #   1) Critical Faculty Hard Veto (Standard 4): overrides any score even if >= 80%!
        #   2) Weighted Score >= 80.00% threshold (whenever committee numeric scoring is present).
        eval_summary = compute_program_establishment_2023_summary(opening_req, persist=True)
        if rec == OpeningRequest.BoardRecommendation.FULL_READINESS:
            if eval_summary['critical_faculty_veto_triggered']:
                first_reason = eval_summary['all_veto_reasons'][0] if eval_summary['all_veto_reasons'] else 'عدم استيفاء الحد الأدنى لأعضاء هيئة التدريس.'
                messages.error(
                    request,
                    f"حظر قاطع (فيتو حرج — دليل استحداث البرامج 2023م): لا يجوز التوصية بالجاهزية التامة وفتح البرنامج نهائياً "
                    f"بسبب عدم استيفاء مؤشر أعضاء هيئة التدريس (المعيار 4) حتى لو تجاوزت الدرجة 80%: {first_reason}"
                )
                return redirect('institutions:opening_detail', pk=opening_req.pk)
            if eval_summary['has_any_committee_score'] and not eval_summary['passed_80_threshold']:
                messages.error(
                    request,
                    f"حظر عتبة النجاح (دليل استحداث البرامج 2023م): لا يجوز التوصية بالجاهزية التامة لعدم بلوغ عتبة (80%) المعتمدة "
                    f"(النتيجة الموزونة المحققة حالياً: {eval_summary['weighted_total_score']}%)."
                )
                return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            opening_req.board_recommendation = rec
            opening_req.board_conditions_notes = notes
            opening_req.board_decree_ref = decree_ref
            opening_req.board_decided_by = request.user
            opening_req.board_decided_at = timezone.now()
            if opening_req.docketed_agenda_item:
                opening_req.docketed_agenda_item.status = CouncilAgendaItem.ItemStatus.DECIDED
                opening_req.docketed_agenda_item.save(update_fields=['status'])

            rec_label = opening_req.get_board_recommendation_display()
            minister_user = User.objects.filter(role=User.Roles.MINISTER, is_active=True).first()
            SovereignTransaction.objects.create(
                reference_number=f"SOV-OPEN-{opening_req.pk:04d}-{timezone.now().strftime('%Y%m%d%H%M%S')}",
                transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                sender=request.user,
                recipient=minister_user,
                sending_authority='رئيس مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي',
                receiving_authority='معالي وزير التعليم العالي والبحث العلمي / المجلس الأعلى للتعليم العالي',
                subject=f"توصية فنية لطلب افتتاح ({opening_req.proposed_name}) — {rec_label}",
                description=f"القرار ({decree_ref}) بموجب تصويت الجلسة ({opening_req.docketed_meeting.meeting_number}): {rec_label}. الحيثيات: {notes}",
                status=SovereignTransaction.TransactionStatus.SUBMITTED,
            )

            if rec == OpeningRequest.BoardRecommendation.NOT_READY_REJECT:
                opening_req.stage = OpeningRequest.Stage.STAGE_6_DENIED
                opening_req.save()
                for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.MINISTER])):
                    send_notification(
                        user=u,
                        title=f"قرار مجلس الاعتماد بعدم الجاهزية لطلب الافتتاح ({decree_ref})",
                        message=f"أصدر مجلس الإدارة قراراً بعدم جاهزية طلب افتتاح ({opening_req.proposed_name}). الحيثيات: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, f"تم توثيق قرار مجلس الإدارة بعدم الجاهزية ({decree_ref}) وإشعار الجامعة والوزارة.")

            elif rec == OpeningRequest.BoardRecommendation.CONDITIONAL_READINESS:
                opening_req.conditions_verified_met = False
                opening_req.stage = OpeningRequest.Stage.STAGE_5_CONDITIONAL_FULFILLMENT
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"توصية «جاهزية مشروطة» — مطلوب استيفاء الشروط قبل الترخيص النهائي ({decree_ref})",
                        message=(
                            f"أصدر مجلس الاعتماد توصية «الجاهزية المشروطة» لطلب افتتاح ({opening_req.proposed_name}). "
                            f"الشروط الواجب استيفاؤها وتوثيقها قبل الرفع للترخيص النهائي: {notes}"
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(
                    request,
                    f"تم إصدار توصية «الجاهزية المشروطة» ({decree_ref}) وإخطار الجامعة لاستيفاء الشروط والتحقق منها قبل الرفع للترخيص النهائي."
                )
            else:
                routed_to_supreme = _advance_post_board_approval(opening_req, request.user, decree_ref, rec_label)
                for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.COUNCIL_SECRETARY, User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.DG_ACCREDITATION])):
                    send_notification(
                        user=u,
                        title=f"صدور التوصية الفنية لمجلس الاعتماد لطلب الافتتاح ({decree_ref})",
                        message=f"أصدر المجلس التوصية الفنية [{rec_label}] لطلب افتتاح ({opening_req.proposed_name}).",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                if routed_to_supreme:
                    messages.success(request, f"تم إصدار التوصية الفنية ({rec_label}) ورفع الملف للمجلس الأعلى للتعليم العالي للمصادقة السيادية.")
                else:
                    messages.success(request, f"تم إصدار التوصية الفنية ({rec_label}) ورفعها إلى معالي وزير التعليم العالي للترخيص النهائي.")

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE5C_BOARD_{rec}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"التوصية الفنية للمجلس ({decree_ref}) بعد التصويت السري لطلب الافتتاح ({opening_req.request_number}): {rec_label}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_submit_condition_fulfillment(request, pk):
    """
    Stage 5 (D): University uploads evidence fulfilling the Board's Conditional Readiness requirements
    -> advances to STAGE_5_CONDITIONAL_VERIFICATION for Secretariat/Accreditation verification.
    """
    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if not (_can_university_user_access_opening(request.user, opening_req) or request.user.is_superuser):
        return HttpResponseForbidden("غير مصرح لك: رفع شواهد استيفاء شروط الجاهزية المشروطة مخصص للجامعة/الكلية المعنية.")
    if opening_req.stage != OpeningRequest.Stage.STAGE_5_CONDITIONAL_FULFILLMENT:
        return HttpResponseForbidden("الطلب ليس في مرحلة استيفاء شروط الجاهزية المشروطة.")

    if request.method == 'POST':
        notes = request.POST.get('conditional_fulfillment_notes', '').strip()
        cond_file = request.FILES.get('conditional_fulfillment_file')
        f_ok, f_err = _validate_opening_upload(cond_file)
        if not f_ok:
            messages.error(request, f_err)
            return redirect('institutions:opening_detail', pk=opening_req.pk)
        if not notes:
            messages.error(request, "يرجى كتابة بيان استيفاء الشروط المطلوبة.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            opening_req.conditional_fulfillment_notes = notes
            if cond_file:
                opening_req.conditional_fulfillment_file = cond_file
            opening_req.conditional_submitted_at = timezone.now()
            opening_req.stage = OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION
            opening_req.save()

            for dg in _get_active_users([User.Roles.DG_ACCREDITATION]):
                send_notification(
                    user=dg,
                    title=f"استيفاء شروط «الجاهزية المشروطة» بانتظار التحقق الفني ({opening_req.request_number})",
                    message=f"رفعت جامعة ({opening_req.institution.name}) شواهد استيفاء شروط الجاهزية المشروطة لطلب ({opening_req.proposed_name}).",
                    url=f"/institutions/opening/{opening_req.pk}/",
                )
            record_audit_log(
                user=request.user,
                action='OPENING_STAGE5D_CONDITIONS_SUBMITTED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"رفع شواهد استيفاء شروط الجاهزية المشروطة للطلب ({opening_req.request_number}).",
                request=request,
            )
        messages.success(request, "تم إرسال شواهد استيفاء الشروط إلى مدير عام الاعتماد والترخيص للتحقق الفني منها قبل الرفع للمصادقة النهائية.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_verify_condition_fulfillment(request, pk):
    """
    Stage 5 (E): Strictly DG Accreditation (DG_ACCREDITATION) verifies the University's conditional fulfillment:
      - CONDITIONS_MET -> marks conditions_verified_met=True & routes to Supreme Council (if required) OR Minister
      - CONDITIONS_NOT_MET -> returns to STAGE_5_CONDITIONAL_FULFILLMENT with feedback
    """
    if not _is_condition_verifier_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: التحقق الفني من استيفاء شروط الجاهزية المشروطة مخصص حصراً لمدير عام الاعتماد والترخيص.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_5_CONDITIONAL_VERIFICATION:
        return HttpResponseForbidden("الطلب ليس في مرحلة التحقق من استيفاء شروط الجاهزية المشروطة.")

    if request.method == 'POST':
        verify_action = request.POST.get('verify_action', 'CONDITIONS_MET').strip()
        notes = request.POST.get('conditions_verification_notes', '').strip()

        with transaction.atomic():
            opening_req.conditions_verified_by = request.user
            opening_req.conditions_verified_at = timezone.now()
            opening_req.conditions_verification_notes = notes

            if verify_action == 'CONDITIONS_NOT_MET':
                opening_req.conditions_verified_met = False
                opening_req.stage = OpeningRequest.Stage.STAGE_5_CONDITIONAL_FULFILLMENT
                opening_req.save()
                for u in _get_university_users(opening_req.institution):
                    send_notification(
                        user=u,
                        title=f"عدم كفاية شواهد استيفاء الشروط ({opening_req.request_number})",
                        message=f"يرجى استكمال الشروط المتبقية لـ ({opening_req.proposed_name}). الملاحظات: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, "تمت إعادة الملف للجامعة لاستكمال الشروط غير المستوفاة.")
            else:
                opening_req.conditions_verified_met = True
                routed_to_supreme = _advance_post_board_approval(
                    opening_req, request.user, opening_req.board_decree_ref or opening_req.request_number, "استيفاء شروط الجاهزية المشروطة"
                )
                if routed_to_supreme:
                    messages.success(request, "تم اعتماد استيفاء شروط الجاهزية المشروطة ورفع الملف للمجلس الأعلى للتعليم العالي للمصادقة.")
                else:
                    messages.success(request, "تم اعتماد استيفاء شروط الجاهزية المشروطة ورفع الملف لمعالي وزير التعليم العالي للترخيص النهائي.")

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE5E_CONDITIONS_{verify_action}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"نتيجة التحقق من شروط الجاهزية المشروطة ({opening_req.request_number}): {verify_action}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 6 (A): SUPREME COUNCIL OF HIGHER EDUCATION RATIFICATION (COLLEGES / POSTGRAD / PUBLIC)
# ==============================================================================

@login_required
def opening_supreme_council_ratify(request, pk):
    """
    Stage 6 (A — Law No. 13/2005 Art. 10 & Yemeni Universities Law):
    STRICTLY SUPREME_COUNCIL_HE ratifies opening of New Colleges, Postgraduate Programs,
    and Public University openings before H.E. Minister issues the Final License Decree.
    """
    if not _is_supreme_council_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: المصادقة السيادية في هذه المرحلة مخصصة حصراً للمجلس الأعلى للتعليم العالي والجامعات.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL:
        return HttpResponseForbidden("الطلب ليس في مرحلة مصادقة المجلس الأعلى للتعليم العالي حالياً.")

    if request.method == 'POST':
        sc_action = request.POST.get('supreme_action', 'APPROVE').strip()
        decree_ref = request.POST.get('supreme_council_decree_ref', '').strip() or f"مصادقة-أعلى-{timezone.now().year}-{opening_req.pk:04d}"
        notes = request.POST.get('supreme_council_notes', '').strip()

        with transaction.atomic():
            opening_req.supreme_council_decree_ref = decree_ref
            opening_req.supreme_council_notes = notes
            opening_req.supreme_council_decided_by = request.user
            opening_req.supreme_council_decided_at = timezone.now()

            if sc_action == 'REJECT':
                opening_req.supreme_council_approved = False
                opening_req.stage = OpeningRequest.Stage.STAGE_6_DENIED
                opening_req.save()
                for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.MINISTER])):
                    send_notification(
                        user=u,
                        title=f"عدم مصادقة المجلس الأعلى للتعليم العالي على طلب الافتتاح ({decree_ref})",
                        message=f"قرر المجلس الأعلى عدم المصادقة على افتتاح «{opening_req.proposed_name}». الأسباب: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.warning(request, f"تم توثيق قرار المجلس الأعلى بعدم المصادقة ({decree_ref}).")

            elif sc_action == 'RETURN_TO_CAQA':
                opening_req.supreme_council_approved = False
                opening_req.docketed_meeting = None
                opening_req.docketed_ballot = None
                opening_req.docketed_agenda_item = None
                opening_req.stage = OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW
                opening_req.save()
                for sec in _dedupe_users(_get_active_users([User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY, User.Roles.COUNCIL_SECRETARY_GENERAL]) + get_chairman_users()):
                    send_notification(
                        user=sec,
                        title=f"إعادة ملف افتتاح من المجلس الأعلى لمزيد من الدراسة ({opening_req.request_number})",
                        message=f"أعاد المجلس الأعلى ملف افتتاح «{opening_req.proposed_name}» لمدير عام الاعتماد والترخيص لمزيد من الدراسة. الملاحظات: {notes}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.info(request, "تمت إعادة الملف إلى مجلس الاعتماد لمزيد من الدراسة الفنية.")

            else:  # APPROVE
                opening_req.supreme_council_approved = True
                opening_req.stage = OpeningRequest.Stage.STAGE_6_MINISTRY_FINAL_LICENSE
                opening_req.save()

                SovereignTransaction.objects.create(
                    reference_number=f"SOV-SUP-{opening_req.pk:04d}-{timezone.now().strftime('%Y%m%d%H%M%S')}",
                    transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                    sender=request.user,
                    sending_authority='المجلس الأعلى للتعليم العالي والجامعات',
                    receiving_authority='معالي وزير التعليم العالي والبحث العلمي',
                    subject=f"مصادقة المجلس الأعلى على افتتاح ({opening_req.proposed_name}) — {decree_ref}",
                    description=f"تمت المصادقة السيادية وفق المادة (10) من قانون 13/2005. {notes}",
                    status=SovereignTransaction.TransactionStatus.APPROVED,
                )
                for m_user in _get_active_users([User.Roles.MINISTER]):
                    send_notification(
                        user=m_user,
                        title=f"مصادقة المجلس الأعلى جاهزة لإصدار الترخيص النهائي ({decree_ref}) — {opening_req.institution.name}",
                        message=(
                            f"صادق المجلس الأعلى للتعليم العالي بقرار رقم ({decree_ref}) على افتتاح «{opening_req.proposed_name}» "
                            f"بجامعة ({opening_req.institution.name}). جاهز لإصدار القرار الوزاري بالترخيص النهائي."
                        ),
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                messages.success(request, f"تم توثيق مصادقة المجلس الأعلى ({decree_ref}) ورفع الملف لمعالي الوزير لإصدار الترخيص النهائي.")

            record_audit_log(
                user=request.user,
                action=f'OPENING_STAGE6A_SUPREME_COUNCIL_{sc_action}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"قرار المجلس الأعلى ({decree_ref}) على طلب الافتتاح ({opening_req.request_number}): {sc_action}.",
                request=request,
            )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 6 (B): H.E. MINISTER FINAL DECISION (ISSUE LICENSE / RETURN / REJECT) + TERMINAL LOCK
# ==============================================================================

@login_required
def opening_ministry_issue_license(request, pk):
    """
    Stage 6 (B): STRICTLY H.E. Minister of Higher Education (MINISTER) makes the final sovereign decision:
      - ISSUE_LICENSE (default): Issues Ministerial Final Opening License Decree, sets approved seat capacity,
        auto-registers entity, notifies MOHE_ADMISSIONS_DIRECTOR (Unified Admissions Portal) + University + CAQA.
      - RETURN_FOR_COMPLETION: Returns file to CAQA Secretariat (STAGE_5_SECRETARIAT_MEMO) with Ministerial directives.
      - REJECT: Final Ministerial Rejection (STAGE_6_DENIED) with stated reasons.
    Enforces Terminal Lock (403 if already STAGE_6_LICENSED or STAGE_6_DENIED) & Supreme Council Gate!
    """
    if not _is_minister_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار القرار الوزاري بالترخيص بالافتتاح وتحديد الطاقة الاستيعابية مخصص حصراً لمعالي وزير التعليم العالي.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution', 'target_college'), pk=pk)

    # Terminal Lock: cannot overwrite an already finalized request!
    if opening_req.stage in [OpeningRequest.Stage.STAGE_6_LICENSED, OpeningRequest.Stage.STAGE_6_DENIED]:
        return HttpResponseForbidden("حظر نظامي: صدر القرار الوزاري النهائي لهذا الطلب مسبقاً والملف مقفل نهائياً (لإدارة السعة أو الإيقاف استخدم لوحة إدارة حالة الترخيص).")

    if opening_req.board_recommendation not in [
        OpeningRequest.BoardRecommendation.FULL_READINESS,
        OpeningRequest.BoardRecommendation.CONDITIONAL_READINESS,
    ]:
        return HttpResponseForbidden(
            "حظر نظامي: لا يجوز إصدار الترخيص الوزاري بالافتتاح قبل صدور توصية فنية إيجابية من مجلس الاعتماد الأكاديمي."
        )
    if (
        opening_req.board_recommendation == OpeningRequest.BoardRecommendation.CONDITIONAL_READINESS
        and not opening_req.conditions_verified_met
    ):
        return HttpResponseForbidden(
            "حظر نظامي: صدرت توصية بالجاهزية المشروطة، ولا يجوز إصدار الترخيص النهائي قبل استيفاء الجامعة للشروط والتحقق الفني منها."
        )
    if opening_req.requires_supreme_council_approval and not opening_req.supreme_council_approved:
        return HttpResponseForbidden(
            "حظر نظامي (المادة 10 — قانون 13/2005): يتطلب هذا الكيان مصادقة المجلس الأعلى للتعليم العالي أولاً قبل صدور الترخيص الوزاري النهائي."
        )
    if opening_req.stage != OpeningRequest.Stage.STAGE_6_MINISTRY_FINAL_LICENSE:
        return HttpResponseForbidden("الملف ليس في مرحلة البت الوزاري النهائي حالياً.")

    if request.method == 'POST':
        minister_action = request.POST.get('minister_final_action', 'ISSUE_LICENSE').strip()
        notes = request.POST.get('ministerial_license_notes', '').strip()

        if minister_action == 'RETURN_FOR_COMPLETION':
            with transaction.atomic():
                opening_req.ministerial_license_notes = notes
                opening_req.docketed_meeting = None
                opening_req.docketed_ballot = None
                opening_req.docketed_agenda_item = None
                opening_req.stage = OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW
                opening_req.save()
                for sec in _dedupe_users(_get_active_users([User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY, User.Roles.COUNCIL_SECRETARY_GENERAL]) + get_chairman_users()):
                    send_notification(
                        user=sec,
                        title=f"إعادة ملف افتتاح من معالي الوزير للاستكمال ({opening_req.request_number})",
                        message=f"أعاد معالي وزير التعليم العالي ملف افتتاح «{opening_req.proposed_name}» لمدير عام الاعتماد والترخيص للاستكمال. التوجيهات: {notes or 'يرجى استيفاء الملاحظات الوزارية.'}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE6B_MINISTER_RETURNED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"إعادة طلب الافتتاح ({opening_req.request_number}) من معالي الوزير للاستكمال.",
                    request=request,
                )
            messages.warning(request, "تمت إعادة الملف إلى مجلس الاعتماد الأكاديمي للاستكمال وفق توجيهات معالي الوزير.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        if minister_action == 'REJECT':
            with transaction.atomic():
                opening_req.ministerial_license_notes = notes
                opening_req.licensed_by = request.user
                opening_req.licensed_at = timezone.now()
                opening_req.stage = OpeningRequest.Stage.STAGE_6_DENIED
                opening_req.save()
                for u in _dedupe_users(_get_university_users(opening_req.institution) + get_chairman_users() + _get_active_users([User.Roles.COUNCIL_SECRETARY])):
                    send_notification(
                        user=u,
                        title=f"قرار معالي الوزير بعدم منح الترخيص النهائي ({opening_req.request_number})",
                        message=f"قرر معالي وزير التعليم العالي عدم الترخيص بافتتاح «{opening_req.proposed_name}». الأسباب: {notes or 'قرار وزاري مسبب.'}",
                        url=f"/institutions/opening/{opening_req.pk}/",
                    )
                record_audit_log(
                    user=request.user,
                    action='OPENING_STAGE6B_MINISTER_REJECTED',
                    target_model='OpeningRequest',
                    target_id=opening_req.pk,
                    details=f"رفض وزاري نهائي لطلب الافتتاح ({opening_req.request_number}).",
                    request=request,
                )
            messages.error(request, "تم توثيق قرار معالي الوزير بالرفض النهائي وإشعار الجامعة ومجلس الاعتماد.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        # Default: ISSUE_LICENSE
        lic_num = request.POST.get('ministerial_license_number', '').strip() or f"قرار-وزاري-افتتاح-{timezone.now().year}-{opening_req.pk:04d}"
        lic_date = request.POST.get('ministerial_license_date', '').strip() or str(timezone.now().date())
        default_cap = str(opening_req.field_recommended_capacity or opening_req.proposed_capacity)
        cap_str = request.POST.get('approved_seat_capacity', default_cap).strip()
        auto_register = request.POST.get('auto_register_entity', '1') == '1'

        try:
            seat_cap = max(1, int(cap_str))
        except ValueError:
            seat_cap = opening_req.field_recommended_capacity or opening_req.proposed_capacity

        with transaction.atomic():
            opening_req.ministerial_license_number = lic_num
            opening_req.ministerial_license_date = lic_date
            opening_req.approved_seat_capacity = seat_cap
            opening_req.ministerial_license_notes = notes or f"ترخيص وزاري نهائي بافتتاح ({opening_req.proposed_name}) بطاقة استيعابية ({seat_cap}) مقعداً وإدراجه في بوابة التنسيق الموحد."
            opening_req.admission_portal_notified = True
            opening_req.license_status = OpeningRequest.LicenseStatus.ACTIVE
            opening_req.licensed_by = request.user
            opening_req.licensed_at = timezone.now()
            opening_req.stage = OpeningRequest.Stage.STAGE_6_LICENSED

            # Auto-register newly established AcademicProgram into University Structure
            if auto_register and opening_req.target_college and not opening_req.registered_program_id:
                if opening_req.degree_level:
                    deg = opening_req.degree_level
                elif opening_req.entity_type == OpeningRequest.EntityType.DIPLOMA_2Y_PROGRAM:
                    deg = AcademicProgram.DegreeLevel.DIPLOMA_2Y
                elif opening_req.entity_type == OpeningRequest.EntityType.DIPLOMA_3Y_PROGRAM:
                    deg = AcademicProgram.DegreeLevel.DIPLOMA_3Y
                else:
                    deg = AcademicProgram.DegreeLevel.BACHELOR
                prog, _ = AcademicProgram.objects.get_or_create(
                    college=opening_req.target_college,
                    name=opening_req.proposed_name,
                    defaults={
                        'code': opening_req.proposed_code,
                        'academic_sector': opening_req.academic_sector,
                        'degree_level': deg,
                        'ministry_approval_decree': lic_num,
                        'ministry_license_date': lic_date,
                        'electronic_license_ref': lic_num,
                        'approved_seat_capacity': seat_cap,
                        'admissions_status': AcademicProgram.AdmissionsStatus.OPEN,
                        'admissions_updated_by': request.user,
                        'admissions_updated_at': timezone.now(),
                    },
                )
                opening_req.registered_program = prog

            opening_req.save()

            from apps.decisions.mohe_caqa_sync import sync_program_admissions_from_opening
            sync_program_admissions_from_opening(opening_req, actor=request.user)

            # Stage 5: Auto-generate verifiable FINAL License Certificate in Vault + My Library (preserves INITIAL as SUPERSEDED_BY_FINAL)
            final_doc = request.FILES.get('ministerial_license_file')
            if final_doc:
                f_ok, f_err = _validate_opening_upload(final_doc)
                if not f_ok:
                    final_doc = None
            from .models import HigherEducationLicense
            from .license_vault_views import sync_opening_request_license
            sync_opening_request_license(
                opening_req,
                HigherEducationLicense.LicenseType.FINAL,
                actor=request.user,
                request=request,
                uploaded_doc=final_doc,
            )

            SovereignTransaction.objects.create(
                reference_number=f"SOV-LIC-{opening_req.pk:04d}-{timezone.now().strftime('%Y%m%d%H%M%S')}",
                transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                sender=request.user,
                sending_authority='معالي وزير التعليم العالي والبحث العلمي',
                receiving_authority=f"جامعة {opening_req.institution.name} + مجلس الاعتماد + الإدارة العامة للقبول والتنسيق",
                subject=f"القرار الوزاري بالترخيص النهائي بافتتاح ({opening_req.proposed_name}) — {lic_num}",
                description=f"طاقة استيعابية معتمدة: ({seat_cap}) مقعداً. {opening_req.ministerial_license_notes}",
                status=SovereignTransaction.TransactionStatus.APPROVED,
            )

            recipients = _dedupe_users(
                _get_university_users(opening_req.institution)
                + get_chairman_users()
                + _get_active_users([
                    User.Roles.MOHE_ADMISSIONS_DIRECTOR,
                    User.Roles.MOHE_EDUCATIONAL_SECTOR,
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.DG_ACCREDITATION,
                    User.Roles.COUNCIL_SECRETARY,
                ])
            )
            for u in recipients:
                send_notification(
                    user=u,
                    title=f"صدور القرار الوزاري بالترخيص النهائي بافتتاح ({opening_req.proposed_name}) — {lic_num}",
                    message=(
                        f"أصدر معالي وزير التعليم العالي القرار الوزاري رقم ({lic_num}) بالترخيص النهائي بافتتاح "
                        f"({opening_req.proposed_name}) في جامعة ({opening_req.institution.name}) بطاقة استيعابية "
                        f"({seat_cap}) مقعداً، وإخطار الإدارة العامة للقبول والتنسيق الموحد للتفعيل."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )

            record_audit_log(
                user=request.user,
                action='OPENING_STAGE6_MINISTERIAL_LICENSE_ISSUED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"صدور الترخيص الوزاري النهائي ({lic_num}) لـ ({opening_req.proposed_name}) بطاقة استيعابية ({seat_cap}) مقعداً.",
                request=request,
            )

        messages.success(
            request,
            f"تم إصدار القرار الوزاري بالترخيص النهائي ({lic_num}) وتحديد الطاقة الاستيعابية ({seat_cap} مقعداً) "
            f"وإخطار الإدارة العامة للقبول والتنسيق والجامعة ومجلس الاعتماد بنجاح."
        )

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# STAGE 6 (C): UNIFIED ADMISSIONS PORTAL ACTIVATION & POST-LICENSE STATUS MANAGEMENT
# ==============================================================================

@login_required
def opening_admissions_activate(request, pk):
    """
    Stage 6 (C): STRICTLY MOHE_ADMISSIONS_DIRECTOR confirms activation of the licensed College/Program
    and its approved seat capacity inside the Unified Electronic Admissions & Coordination Portal.
    """
    if not _is_admissions_director_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: تفعيل البرنامج/الكلية في بوابة التنسيق الموحد مخصص حصراً لمدير عام القبول والتسجيل والتنسيق الموحد.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_6_LICENSED:
        return HttpResponseForbidden("لا يمكن التفعيل في بوابة التنسيق الموحد قبل صدور القرار الوزاري بالترخيص النهائي.")
    if opening_req.license_status != OpeningRequest.LicenseStatus.ACTIVE:
        return HttpResponseForbidden("لا يمكن تفعيل القبول لترخيص موقوف أو مسحوب حالياً.")

    if request.method == 'POST':
        portal_code = request.POST.get('admissions_portal_code', '').strip() or f"UAP-{timezone.now().year}-{opening_req.pk:04d}"
        notes = request.POST.get('admissions_notes', '').strip()

        with transaction.atomic():
            opening_req.admissions_activated = True
            opening_req.admissions_portal_code = portal_code
            opening_req.admissions_notes = notes or f"تم التفعيل الفعلي في بوابة التنسيق الموحد بسعة ({opening_req.approved_seat_capacity}) مقعداً."
            opening_req.admissions_activated_by = request.user
            opening_req.admissions_activated_at = timezone.now()
            opening_req.save()

            from .license_vault_views import sync_opening_license_post_updates
            sync_opening_license_post_updates(opening_req)

            from apps.decisions.mohe_caqa_sync import sync_program_admissions_from_opening
            sync_program_admissions_from_opening(opening_req, actor=request.user)

            for u in _dedupe_users(_get_university_users(opening_req.institution) + _get_active_users([User.Roles.MINISTER])):
                send_notification(
                    user=u,
                    title=f"تفعيل «{opening_req.proposed_name}» في بوابة التنسيق والقبول الموحد ({portal_code})",
                    message=(
                        f"فعّلت الإدارة العامة للقبول والتسجيل والتنسيق الموحد الكيان المرخص «{opening_req.proposed_name}» "
                        f"برمز بوابة التنسيق ({portal_code}) وطاقة استيعابية ({opening_req.approved_seat_capacity} مقعداً)."
                    ),
                    url=f"/institutions/opening/{opening_req.pk}/",
                )
            record_audit_log(
                user=request.user,
                action='OPENING_STAGE6C_ADMISSIONS_ACTIVATED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"تفعيل بوابة التنسيق الموحد برمز ({portal_code}) وسعة ({opening_req.approved_seat_capacity}) للطلب ({opening_req.request_number}).",
                request=request,
            )
        messages.success(request, f"تم تفعيل «{opening_req.proposed_name}» في بوابة التنسيق والقبول الموحد برمز ({portal_code}) بنجاح.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


@login_required
def opening_manage_license_status(request, pk):
    """
    Post-License Regulatory Governance (STRICTLY H.E. MINISTER):
    Allows adjusting approved seat capacity, suspending student admissions (ADMISSIONS_SUSPENDED),
    re-activating (ACTIVE), or permanently revoking the opening license (REVOKED) with full audit & notifications.
    """
    if not _is_minister_actor(request.user):
        return HttpResponseForbidden("غير مصرح لك: إدارة حالة الترخيص النهائي (تعديل السعة / إيقاف القبول / سحب الترخيص) مخصصة حصراً لمعالي وزير التعليم العالي.")

    opening_req = get_object_or_404(OpeningRequest.objects.select_related('institution'), pk=pk)
    if opening_req.stage != OpeningRequest.Stage.STAGE_6_LICENSED:
        return HttpResponseForbidden("لا يمكن إدارة حالة الترخيص إلا للكيانات الصادر لها ترخيص وزاري نهائي.")

    if request.method == 'POST':
        new_status = request.POST.get('license_status', opening_req.license_status).strip()
        new_cap_str = request.POST.get('approved_seat_capacity', '').strip()
        reason = request.POST.get('license_status_reason', '').strip()

        if new_status not in dict(OpeningRequest.LicenseStatus.choices):
            messages.error(request, "حالة الترخيص المختارة غير صالحة.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)
        if not reason:
            messages.error(request, "يرجى ذكر المبرر النظامي والقرار الوزاري لتحديث حالة أو سعة الترخيص.")
            return redirect('institutions:opening_detail', pk=opening_req.pk)

        with transaction.atomic():
            opening_req.license_status = new_status
            if new_cap_str.isdigit() and int(new_cap_str) > 0:
                opening_req.approved_seat_capacity = int(new_cap_str)
            if new_status != OpeningRequest.LicenseStatus.ACTIVE:
                opening_req.admissions_activated = False
            opening_req.license_status_reason = reason
            opening_req.license_status_updated_by = request.user
            opening_req.license_status_updated_at = timezone.now()
            opening_req.save()

            from .license_vault_views import sync_opening_license_post_updates
            sync_opening_license_post_updates(opening_req)

            from apps.decisions.mohe_caqa_sync import sync_ministry_license_sanction_to_caqa
            sync_ministry_license_sanction_to_caqa(
                opening_req=opening_req,
                new_status=new_status,
                reason=reason,
                actor=request.user,
                request=request,
            )

            st_label = opening_req.get_license_status_display()
            SovereignTransaction.objects.create(
                reference_number=f"SOV-LIC-MOD-{opening_req.pk:04d}-{timezone.now().strftime('%Y%m%d%H%M%S')}",
                transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                sender=request.user,
                sending_authority='معالي وزير التعليم العالي والبحث العلمي',
                receiving_authority=f"جامعة {opening_req.institution.name} + الإدارة العامة للقبول والتنسيق + مجلس الاعتماد",
                subject=f"تحديث حالة/سعة ترخيص ({opening_req.proposed_name}) — {st_label}",
                description=f"الحالة الجديدة: {st_label} | السعة: ({opening_req.approved_seat_capacity}) مقعداً. المبررات: {reason}",
                status=SovereignTransaction.TransactionStatus.APPROVED,
            )

            for u in _dedupe_users(
                _get_university_users(opening_req.institution)
                + _get_active_users([User.Roles.MOHE_ADMISSIONS_DIRECTOR, User.Roles.MOHE_EDUCATIONAL_SECTOR, User.Roles.COUNCIL_SECRETARY])
                + get_chairman_users()
            ):
                send_notification(
                    user=u,
                    title=f"تحديث وزاري لحالة ترخيص «{opening_req.proposed_name}»: {st_label}",
                    message=f"أصدر معالي الوزير قراراً بتحديث حالة ترخيص ({opening_req.ministerial_license_number}) إلى [{st_label}] بسعة ({opening_req.approved_seat_capacity}) مقعداً. السبب: {reason}",
                    url=f"/institutions/opening/{opening_req.pk}/",
                )
            record_audit_log(
                user=request.user,
                action=f'OPENING_LICENSE_STATUS_{new_status}',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"تحديث حالة الترخيص ({opening_req.ministerial_license_number}) إلى ({new_status}) وسعة ({opening_req.approved_seat_capacity}). السبب: {reason}",
                request=request,
            )
        messages.success(request, f"تم تحديث حالة الترخيص النهائي إلى ({st_label}) وسعة ({opening_req.approved_seat_capacity} مقعداً) وإشعار كافة الجهات.")

    return redirect('institutions:opening_detail', pk=opening_req.pk)


# ==============================================================================
# SECURE DOCUMENT VIEWERS (CORE DOCS + PER-INDICATOR EVIDENCES)
# ==============================================================================

@login_required
def opening_evidence_view(request, response_pk):
    resp = get_object_or_404(OpeningIndicatorResponse.objects.select_related('opening_request'), pk=response_pk)
    if not _can_view_opening_request(request.user, resp.opening_request):
        return HttpResponseForbidden("غير مصرح لك بعرض هذا الشاهد.")
    if not resp.evidence_file or not os.path.exists(resp.evidence_file.path):
        raise Http404("ملف الشاهد غير متوفر.")
    return FileResponse(
        open(resp.evidence_file.path, 'rb'),
        as_attachment=(request.GET.get('download') == '1'),
        filename=os.path.basename(resp.evidence_file.path),
    )


@login_required
def opening_core_doc_view(request, pk, doc_field):
    allowed_fields = {
        'university_council_decree_file',
        'feasibility_study_file',
        'curriculum_nars_file',
        'faculty_equipment_file',
        'bank_guarantee_file',
        'bylaws_statute_file',
        'premises_ownership_file',
        'fee_receipt_file',
        'conditional_fulfillment_file',
        'president_qualification_file',
        'dept_chair_qualification_file',
        'visit_plan_file',
    }
    if doc_field not in allowed_fields:
        raise Http404("نوع الوثيقة غير صحيح.")
    opening_req = get_object_or_404(OpeningRequest, pk=pk)
    if not _can_view_opening_request(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك بعرض هذه الوثيقة.")
    f = getattr(opening_req, doc_field, None)
    if not f or not os.path.exists(f.path):
        raise Http404("الوثيقة غير متوفرة.")
    return FileResponse(
        open(f.path, 'rb'),
        as_attachment=(request.GET.get('download') == '1'),
        filename=os.path.basename(f.path),
    )


# ==============================================================================
# PHASE 2 (2023 GUIDE): 4 OFFICIAL INTRODUCTORY TABLES & STATISTICAL ANNEXES
# ==============================================================================

@login_required
def opening_tables_2023(request, pk):
    """
    Interactive workspace for the Official 2023 Program Establishment Guide:
      - 4 Introductory Tables (Institution, President, Program, Dept Chair + qualification copies)
      - Standard 3 Councils Tables (College Council & University Councils)
      - Standard 4 Faculty Roster, Teaching Load & Summary Counts (with live Hard-Veto & 20%/30%/50%/10+10 checks)
      - Standard 6 Facilities Tables (Classrooms, Labs, Library, Offices & Sanitation)
      - Evaluation Committee Notes on Tables 2, 3, and 4 during STAGE_4_SITE_VISIT.
    """
    opening_req = get_object_or_404(
        OpeningRequest.objects.select_related('institution', 'target_college'),
        pk=pk,
    )
    if not _can_view_opening_request(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على الجداول التمهيدية والإحصائية لهذا الطلب.")

    is_uni = _can_university_user_access_opening(request.user, opening_req)
    is_committee = _is_assigned_committee_member(request.user, opening_req)
    user_signed_coi = opening_req.committee_coi_declared_by.filter(pk=request.user.pk).exists()
    editable_uni_stages = {
        OpeningRequest.Stage.STAGE_1_DRAFT,
        OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION,
        OpeningRequest.Stage.STAGE_3_DEFICIENCY,
    }
    can_edit_uni = bool(
        (is_uni and opening_req.stage in editable_uni_stages)
        or request.user.is_superuser
    )
    can_edit_committee_notes = bool(
        (
            is_committee
            and opening_req.stage == OpeningRequest.Stage.STAGE_4_SITE_VISIT
            and user_signed_coi
            and opening_req.visit_plan_approved
        )
        or request.user.is_superuser
    )

    if request.method == 'POST':
        action_mode = request.POST.get('save_mode', 'university').strip()

        if action_mode == 'committee_notes':
            if not can_edit_committee_notes:
                return HttpResponseForbidden("غير مصرح لك بحفظ ملاحظات لجنة التقييم على الجداول التمهيدية.")
            intro = dict(opening_req.intro_tables_data or {})
            for key, field_name in [
                ('president', 't2_committee_notes'),
                ('program', 't3_committee_notes'),
                ('dept_chair', 't4_committee_notes'),
            ]:
                sec = dict(intro.get(key) or {})
                sec['committee_notes'] = request.POST.get(field_name, '').strip()
                intro[key] = sec
            opening_req.intro_tables_data = intro
            opening_req.save(update_fields=['intro_tables_data', 'updated_at'])
            record_audit_log(
                user=request.user,
                action='OPENING_2023_COMMITTEE_INTRO_NOTES_SAVED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"حفظ ملاحظات لجنة التقييم على الجداول التمهيدية للطلب ({opening_req.request_number}).",
                request=request,
            )
            messages.success(request, "تم حفظ ملاحظات لجنة التقييم على الجداول التمهيدية بنجاح.")
            return redirect('institutions:opening_tables_2023', pk=opening_req.pk)

        if not can_edit_uni:
            return HttpResponseForbidden("غير مصرح لك بتعديل الجداول التمهيدية والإحصائية في هذه المرحلة.")

        # Validate qualification uploads (Tables 2 & 4)
        for qfield in ('president_qualification_file', 'dept_chair_qualification_file'):
            ok_f, err_f = _validate_opening_upload(request.FILES.get(qfield))
            if not ok_f:
                messages.error(request, err_f)
                return redirect('institutions:opening_tables_2023', pk=opening_req.pk)

        existing_intro = dict(opening_req.intro_tables_data or {})
        intro = {
            'institution': {
                'institution_name': request.POST.get('t1_institution_name', '').strip(),
                'institution_type': request.POST.get('t1_institution_type', '').strip(),
                'hq_location': request.POST.get('t1_hq_location', '').strip(),
                'owner_name': request.POST.get('t1_owner_name', '').strip(),
                'owner_nationality': request.POST.get('t1_owner_nationality', '').strip(),
                'initial_license_ref': request.POST.get('t1_initial_license_ref', '').strip(),
                'owning_entity': request.POST.get('t1_owning_entity', '').strip(),
                'decree_ref': request.POST.get('t1_decree_ref', '').strip(),
                'phone': request.POST.get('t1_phone', '').strip(),
                'website': request.POST.get('t1_website', '').strip(),
                'email': request.POST.get('t1_email', '').strip(),
                'address': request.POST.get('t1_address', '').strip(),
                'board_of_trustees': request.POST.get('t1_board_of_trustees', '').strip(),
                'college_name_and_date': request.POST.get('t1_college_name_and_date', '').strip(),
            },
            'president': {
                'full_name': request.POST.get('t2_full_name', '').strip(),
                'qualification': request.POST.get('t2_qualification', '').strip(),
                'academic_rank': request.POST.get('t2_academic_rank', '').strip(),
                'nationality': request.POST.get('t2_nationality', '').strip(),
                'appointment_date': request.POST.get('t2_appointment_date', '').strip(),
                'issuing_authority': request.POST.get('t2_issuing_authority', '').strip(),
                'decree_ref': request.POST.get('t2_decree_ref', '').strip(),
                'personal_phone': request.POST.get('t2_personal_phone', '').strip(),
                'office_phone_fax': request.POST.get('t2_office_phone_fax', '').strip(),
                'email': request.POST.get('t2_email', '').strip(),
                'committee_notes': (existing_intro.get('president') or {}).get('committee_notes', ''),
            },
            'program': {
                'program_name_and_degree': request.POST.get('t3_program_name_and_degree', '').strip(),
                'college_name': request.POST.get('t3_college_name', '').strip(),
                'total_credit_hours': request.POST.get('t3_total_credit_hours', '').strip(),
                'study_years': request.POST.get('t3_study_years', '').strip(),
                'degree_granting_authority': request.POST.get('t3_degree_granting_authority', '').strip(),
                'program_owning_authority': request.POST.get('t3_program_owning_authority', '').strip(),
                'study_language': request.POST.get('t3_study_language', '').strip(),
                'expected_start_year': request.POST.get('t3_expected_start_year', '').strip(),
                'delivery_mode': request.POST.get('t3_delivery_mode', '').strip(),
                'execution_location': request.POST.get('t3_execution_location', '').strip(),
                'study_system': request.POST.get('t3_study_system', '').strip(),
                'total_duration': request.POST.get('t3_total_duration', '').strip(),
                'target_professions': request.POST.get('t3_target_professions', '').strip(),
                'target_qualification_levels': request.POST.get('t3_target_qualification_levels', '').strip(),
                'admission_prerequisite': request.POST.get('t3_admission_prerequisite', '').strip(),
                'admission_grade': request.POST.get('t3_admission_grade', '').strip(),
                'context_and_market_survey': request.POST.get('t3_context_and_market_survey', '').strip(),
                'university_councils_approvals': request.POST.get('t3_university_councils_approvals', '').strip(),
                'college_council_members': request.POST.get('t3_college_council_members', '').strip(),
                'servicing_departments': request.POST.get('t3_servicing_departments', '').strip(),
                'committee_notes': (existing_intro.get('program') or {}).get('committee_notes', ''),
            },
            'dept_chair': {
                'full_name': request.POST.get('t4_full_name', '').strip(),
                'qualification': request.POST.get('t4_qualification', '').strip(),
                'academic_rank': request.POST.get('t4_academic_rank', '').strip(),
                'exact_specialization': request.POST.get('t4_exact_specialization', '').strip(),
                'nationality': request.POST.get('t4_nationality', '').strip(),
                'appointment_date': request.POST.get('t4_appointment_date', '').strip(),
                'issuing_authority': request.POST.get('t4_issuing_authority', '').strip(),
                'decree_ref': request.POST.get('t4_decree_ref', '').strip(),
                'personal_phone': request.POST.get('t4_personal_phone', '').strip(),
                'office_phone_fax': request.POST.get('t4_office_phone_fax', '').strip(),
                'email': request.POST.get('t4_email', '').strip(),
                'committee_notes': (existing_intro.get('dept_chair') or {}).get('committee_notes', ''),
            },
        }

        # Parse dynamic rows for Councils, Faculty Roster, Classrooms, and Labs
        def _collect_rows(prefix, fields):
            lists = [request.POST.getlist(f'{prefix}_{f}') for f in fields]
            max_len = max((len(lst) for lst in lists), default=0)
            rows = []
            for idx in range(max_len):
                row = {}
                has_val = False
                for f, lst in zip(fields, lists):
                    v = lst[idx].strip() if idx < len(lst) else ''
                    row[f] = v
                    if v:
                        has_val = True
                if has_val:
                    rows.append(row)
            return rows

        college_council_rows = _collect_rows('cc', ['name', 'position', 'specialization', 'degree'])
        univ_councils_rows = _collect_rows('uc', ['council_name', 'decision_ref', 'decision_date', 'summary'])
        faculty_roster = _collect_rows(
            'fac',
            ['name', 'specialization', 'qualification', 'academic_rank', 'appointment_type', 'weekly_load_hours', 'contract_years', 'medicine_phase'],
        )
        classrooms_rows = _collect_rows('cls', ['name', 'area_m2', 'seats', 'equipment_notes'])
        labs_rows = _collect_rows('lab', ['name', 'lab_type', 'area_m2', 'capacity_students', 'equipment_status'])

        annexes = {
            'councils': {
                'college_council_rows': college_council_rows,
                'university_councils_rows': univ_councils_rows,
            },
            'faculty': {
                'roster': faculty_roster,
                'phd_full_time': request.POST.get('fac_phd_full_time', '0').strip(),
                'phd_full_time_med_first3': request.POST.get('fac_phd_full_time_med_first3', '0').strip(),
                'phd_full_time_med_post3': request.POST.get('fac_phd_full_time_med_post3', '0').strip(),
                'phd_hourly_contract': request.POST.get('fac_phd_hourly_contract', '0').strip(),
                'phd_part_time_3days': request.POST.get('fac_phd_part_time_3days', '0').strip(),
                'clinical_faculty_count': request.POST.get('fac_clinical_faculty_count', '0').strip(),
                'master_full_time': request.POST.get('fac_master_full_time', '0').strip(),
                'ta_full_time': request.POST.get('fac_ta_full_time', '0').strip(),
                'ta_required_practical': request.POST.get('fac_ta_required_practical', '0').strip(),
                'technicians_bachelor_plus': request.POST.get('fac_technicians_bachelor_plus', '0').strip(),
                'max_lab_students': request.POST.get('fac_max_lab_students', '20').strip(),
                'max_supervisor_weekly_hours': request.POST.get('fac_max_supervisor_weekly_hours', '18').strip(),
                'min_contract_years': request.POST.get('fac_min_contract_years', '3').strip(),
                'exclusive_university_verified': 'fac_exclusive_university_verified' in request.POST,
            },
            'facilities': {
                'classrooms_rows': classrooms_rows,
                'labs_rows': labs_rows,
                'total_classrooms': request.POST.get('facil_total_classrooms', '0').strip(),
                'min_classroom_area_m2': request.POST.get('facil_min_classroom_area_m2', '0').strip(),
                'total_classroom_seats': request.POST.get('facil_total_classroom_seats', '0').strip(),
                'max_section_size': request.POST.get('facil_max_section_size', '0').strip(),
                'has_auditorium_200': 'facil_has_auditorium_200' in request.POST,
                'total_labs': request.POST.get('facil_total_labs', '0').strip(),
                'min_lab_area_m2': request.POST.get('facil_min_lab_area_m2', '0').strip(),
                'total_lab_capacity': request.POST.get('facil_total_lab_capacity', '0').strip(),
                'faculty_offices_count': request.POST.get('facil_faculty_offices_count', '0').strip(),
                'admin_offices_count': request.POST.get('facil_admin_offices_count', '0').strip(),
                'library_seats': request.POST.get('facil_library_seats', '0').strip(),
                'library_pcs': request.POST.get('facil_library_pcs', '0').strip(),
                'library_staff_count': request.POST.get('facil_library_staff_count', '0').strip(),
                'library_specialists_count': request.POST.get('facil_library_specialists_count', '0').strip(),
                'student_toilets_count': request.POST.get('facil_student_toilets_count', '0').strip(),
                'female_separate_toilets_count': request.POST.get('facil_female_separate_toilets_count', '0').strip(),
                'faculty_toilets_count': request.POST.get('facil_faculty_toilets_count', '0').strip(),
                'has_health_clinic': 'facil_has_health_clinic' in request.POST,
                'has_mosque_prayer_room': 'facil_has_mosque_prayer_room' in request.POST,
                'lms_usage_percent': request.POST.get('facil_lms_usage_percent', '0').strip(),
            },
        }

        opening_req.intro_tables_data = intro
        opening_req.statistical_annexes_data = annexes
        if request.FILES.get('president_qualification_file'):
            opening_req.president_qualification_file = request.FILES['president_qualification_file']
        if request.FILES.get('dept_chair_qualification_file'):
            opening_req.dept_chair_qualification_file = request.FILES['dept_chair_qualification_file']
        opening_req.save()

        record_audit_log(
            user=request.user,
            action='OPENING_2023_TABLES_SAVED',
            target_model='OpeningRequest',
            target_id=opening_req.pk,
            details=(
                f"حفظ الجداول التمهيدية الأربعة والجداول الإحصائية (كادر: {len(faculty_roster)}، قاعات: {len(classrooms_rows)}، مختبرات: {len(labs_rows)}) "
                f"لطلب استحداث البرنامج ({opening_req.request_number})."
            ),
            request=request,
        )
        messages.success(request, "تم حفظ الجداول التمهيدية الأربعة والجداول الإحصائية (المجالس، الكادر التدريسي، المرافق) وتحديث مؤشرات الامتثال الفورية.")
        return redirect('institutions:opening_tables_2023', pk=opening_req.pk)

    intro_ctx = build_intro_tables_context(opening_req)
    annex_ctx = build_statistical_annexes_context(opening_req)
    compliance_ctx = evaluate_faculty_and_facilities_compliance(opening_req)

    return render(request, 'institutions/opening/tables_2023.html', {
        'req': opening_req,
        'intro': intro_ctx,
        'annex': annex_ctx,
        'compliance': compliance_ctx,
        'can_edit_uni': can_edit_uni,
        'can_edit_committee_notes': can_edit_committee_notes,
    })


# ==============================================================================
# PHASE 3 (2023 GUIDE): DUAL EVALUATION FORM, 4 TOOLS, 190 EVIDENCES & SCORING
# ==============================================================================

@login_required
def opening_req_evidence_file_view(request, ev_resp_pk):
    ev_resp = get_object_or_404(
        OpeningEvidenceResponse.objects.select_related('opening_request'),
        pk=ev_resp_pk,
    )
    if not _can_view_opening_request(request.user, ev_resp.opening_request):
        return HttpResponseForbidden("غير مصرح لك بعرض ملف هذا الدليل.")
    if not ev_resp.evidence_file or not os.path.exists(ev_resp.evidence_file.path):
        raise Http404("ملف الدليل غير متوفر.")
    return FileResponse(
        open(ev_resp.evidence_file.path, 'rb'),
        as_attachment=(request.GET.get('download') == '1'),
        filename=os.path.basename(ev_resp.evidence_file.path),
    )


@login_required
def opening_evaluation_2023(request, pk):
    """
    Dual Evaluation & 190-Evidence Checklist Workspace (دليل استحداث برنامج أكاديمي 2023م):
      - Tab 0: Weighted Summary (8 Standards, Std 6 Redistribution, >=80% Gate, Critical Faculty Veto, Seat Capacity Calculator)
      - Tabs 1..8: One Standard per tab with Sub-Standards -> Indicators + Numbered Required Evidences:
          * University mode (STAGE_1_DRAFT / STAGE_2_INITIAL_LICENSED_PREPARATION / STAGE_3_DEFICIENCY):
              3-level self-check (مستوفٍ / جزئياً / غير مستوفٍ) + notes + Evidences (متوفر/غير متوفر + رقم المرفق + ملف).
          * Evaluation Committee mode (STAGE_4_SITE_VISIT):
              Numeric committee_score (capped at effective max_score after Std 6 redistribution)
              + 4 Verification Tools (فحص الوثائق، ملاحظة، مقابلة فردية، مقابلة جماعية)
              + attachment_ref + Evidence Match (✓ / ✗) + Strengths & Weaknesses per Standard!
    """
    opening_req = get_object_or_404(
        OpeningRequest.objects.select_related('institution', 'target_college'),
        pk=pk,
    )
    if not _can_view_opening_request(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على استمارة التقييم المزدوجة لهذا الطلب.")

    is_uni = _can_university_user_access_opening(request.user, opening_req)
    is_committee = _is_assigned_committee_member(request.user, opening_req)
    user_signed_coi = opening_req.committee_coi_declared_by.filter(pk=request.user.pk).exists()
    editable_uni_stages = {
        OpeningRequest.Stage.STAGE_1_DRAFT,
        OpeningRequest.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION,
        OpeningRequest.Stage.STAGE_3_DEFICIENCY,
    }
    can_edit_uni = bool((is_uni and opening_req.stage in editable_uni_stages) or request.user.is_superuser)
    can_edit_committee = bool(
        (
            is_committee
            and opening_req.stage == OpeningRequest.Stage.STAGE_4_SITE_VISIT
            and user_signed_coi
            and opening_req.visit_plan_approved
        )
        or request.user.is_superuser
    )

    active_std = request.GET.get('std', 'SUMMARY').strip() or 'SUMMARY'

    if request.method == 'POST':
        save_mode = request.POST.get('save_mode', '').strip()
        target_std_code = request.POST.get('standard_code', '').strip()
        redirect_std = target_std_code or 'SUMMARY'

        summary_before = compute_program_establishment_2023_summary(opening_req, persist=False)
        eff_max_map = summary_before['effective_max_map']

        if save_mode == 'university_std':
            if not can_edit_uni:
                return HttpResponseForbidden("غير مصرح لك بتعديل التقييم الذاتي للجامعة في هذه المرحلة.")

            ind_qs = opening_req.indicator_responses.select_related('indicator__standard').filter(
                indicator__standard__code=target_std_code
            )
            ev_qs = opening_req.evidence_responses.select_related('required_evidence__standard').filter(
                required_evidence__standard__code=target_std_code
            )

            with transaction.atomic():
                for resp in ind_qs:
                    st = request.POST.get(f'uni_st_{resp.pk}', '').strip()
                    note = request.POST.get(f'uni_note_{resp.pk}', '').strip()
                    if st in dict(OpeningIndicatorResponse.UniSelfStatus.choices):
                        resp.university_self_status = st
                    resp.university_response = note
                    resp.save(update_fields=['university_self_status', 'university_response', 'updated_at'])

                for ev in ev_qs:
                    avail = f'ev_avail_{ev.pk}' in request.POST
                    ref = request.POST.get(f'ev_ref_{ev.pk}', '').strip()
                    up_file = request.FILES.get(f'ev_file_{ev.pk}')
                    if up_file:
                        ok_f, err_f = _validate_opening_upload(up_file)
                        if not ok_f:
                            messages.error(request, err_f)
                            return redirect(f"/institutions/opening/{opening_req.pk}/evaluation-2023/?std={redirect_std}")
                        ev.evidence_file = up_file
                    ev.is_available = avail
                    ev.attachment_ref = ref
                    ev.save(update_fields=['is_available', 'attachment_ref', 'evidence_file', 'updated_at'])

            record_audit_log(
                user=request.user,
                action='OPENING_2023_UNI_SELF_SAVED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=f"حفظ التقييم الذاتي والأدلة للمعيار ({target_std_code}) لطلب الاستحداث ({opening_req.request_number}).",
                request=request,
            )
            messages.success(request, f"تم حفظ التقييم الذاتي وقائمة الأدلة للمعيار ({target_std_code}) بنجاح.")
            return redirect(f"/institutions/opening/{opening_req.pk}/evaluation-2023/?std={redirect_std}")

        elif save_mode == 'committee_std':
            if not can_edit_committee:
                return HttpResponseForbidden("غير مصرح لك بحفظ درجات لجنة التقييم في هذه المرحلة.")

            ind_qs = opening_req.indicator_responses.select_related('indicator__standard').filter(
                indicator__standard__code=target_std_code
            )
            ev_qs = opening_req.evidence_responses.select_related('required_evidence__standard').filter(
                required_evidence__standard__code=target_std_code
            )

            with transaction.atomic():
                for resp in ind_qs:
                    eff_max = eff_max_map.get(resp.pk, Decimal(str(resp.indicator.max_score or 0)))
                    raw_sc = request.POST.get(f'c_score_{resp.pk}', '').strip()
                    if raw_sc != '':
                        try:
                            parsed = Decimal(raw_sc)
                            if parsed < Decimal('0'):
                                parsed = Decimal('0')
                            if parsed > eff_max:
                                parsed = eff_max
                            resp.committee_score = parsed
                        except InvalidOperation:
                            pass
                    else:
                        resp.committee_score = None

                    resp.tool_document_review = f't_doc_{resp.pk}' in request.POST
                    resp.tool_observation = f't_obs_{resp.pk}' in request.POST
                    resp.tool_individual_interview = f't_ind_{resp.pk}' in request.POST
                    resp.tool_group_interview = f't_grp_{resp.pk}' in request.POST
                    resp.attachment_ref = request.POST.get(f'c_ref_{resp.pk}', '').strip()
                    resp.committee_notes = request.POST.get(f'c_note_{resp.pk}', '').strip()

                    cst = request.POST.get(f'c_status_{resp.pk}', '').strip()
                    if cst in dict(OpeningIndicatorResponse.CommitteeCheck.choices):
                        resp.committee_verification_status = cst
                    elif resp.committee_score is not None and eff_max > 0:
                        ratio = resp.committee_score / eff_max
                        if ratio >= Decimal('0.80'):
                            resp.committee_verification_status = OpeningIndicatorResponse.CommitteeCheck.VERIFIED_MET
                        elif ratio > Decimal('0'):
                            resp.committee_verification_status = OpeningIndicatorResponse.CommitteeCheck.PARTIALLY_MET
                        else:
                            resp.committee_verification_status = OpeningIndicatorResponse.CommitteeCheck.NOT_MET

                    resp.save(update_fields=[
                        'committee_score',
                        'tool_document_review',
                        'tool_observation',
                        'tool_individual_interview',
                        'tool_group_interview',
                        'attachment_ref',
                        'committee_verification_status',
                        'committee_notes',
                        'updated_at',
                    ])

                for ev in ev_qs:
                    cm = request.POST.get(f'ev_match_{ev.pk}', '').strip()
                    if cm in dict(OpeningEvidenceResponse.CommitteeMatch.choices):
                        ev.committee_match = cm
                    ev.committee_notes = request.POST.get(f'ev_cnote_{ev.pk}', '').strip()
                    ev.save(update_fields=['committee_match', 'committee_notes', 'updated_at'])

                # Save per-standard Strengths, Weaknesses & Overall Notes
                eval_data = dict(opening_req.standard_evaluations_data or {})
                eval_data[target_std_code] = {
                    'strengths': request.POST.get('std_strengths', '').strip(),
                    'weaknesses': request.POST.get('std_weaknesses', '').strip(),
                    'overall_notes': request.POST.get('std_overall_notes', '').strip(),
                }
                opening_req.standard_evaluations_data = eval_data
                opening_req.save(update_fields=['standard_evaluations_data', 'updated_at'])

            summary_after = compute_program_establishment_2023_summary(opening_req, persist=True)
            record_audit_log(
                user=request.user,
                action='OPENING_2023_COMMITTEE_STD_SCORED',
                target_model='OpeningRequest',
                target_id=opening_req.pk,
                details=(
                    f"تقييم لجنة المراجعة للمعيار ({target_std_code}) للطلب ({opening_req.request_number}) — "
                    f"الإجمالي الموزون المحدّث: {summary_after['weighted_total_score']}%."
                ),
                request=request,
            )
            messages.success(
                request,
                f"تم حفظ درجات وأدوات التحقق ومطابقة الأدلة للمعيار ({target_std_code}). "
                f"المجموع النهائي الموزون الحالي: {summary_after['weighted_total_score']}%."
            )
            return redirect(f"/institutions/opening/{opening_req.pk}/evaluation-2023/?std={redirect_std}")

        elif save_mode == 'committee_overall':
            if not can_edit_committee:
                return HttpResponseForbidden("غير مصرح لك بحفظ الخلاصة العامة للجنة التقييم.")
            eval_data = dict(opening_req.standard_evaluations_data or {})
            eval_data['OVERALL'] = {
                'strengths': request.POST.get('overall_strengths', '').strip(),
                'weaknesses': request.POST.get('overall_weaknesses', '').strip(),
            }
            opening_req.standard_evaluations_data = eval_data
            opening_req.save(update_fields=['standard_evaluations_data', 'updated_at'])
            compute_program_establishment_2023_summary(opening_req, persist=True)
            messages.success(request, "تم حفظ نقاط القوة ومواطن الضعف الإجمالية لجميع المعايير.")
            return redirect(f"/institutions/opening/{opening_req.pk}/evaluation-2023/?std=SUMMARY")

    summary = compute_program_establishment_2023_summary(opening_req, persist=False)
    eff_max_map = summary['effective_max_map']

    # Build sub-standard grouped data for the currently selected standard tab (when != SUMMARY)
    selected_std_entry = None
    sub_standards_blocks = []
    if active_std != 'SUMMARY':
        for row in summary['standards_rows']:
            if row['code'] == active_std:
                selected_std_entry = row
                break
        if selected_std_entry:
            resps = list(
                opening_req.indicator_responses.select_related('indicator__standard').filter(
                    indicator__standard__code=active_std
                ).order_by('indicator__order', 'indicator__code')
            )
            evs = list(
                opening_req.evidence_responses.select_related('required_evidence__standard').filter(
                    required_evidence__standard__code=active_std
                ).order_by('required_evidence__sub_standard_code', 'required_evidence__order')
            )
            ev_by_sub = {}
            for ev in evs:
                ev_by_sub.setdefault(ev.required_evidence.sub_standard_code, []).append(ev)

            sub_buckets = {}
            for resp in resps:
                scode = resp.indicator.sub_standard_code or 'عام'
                if scode not in sub_buckets:
                    bucket = {
                        'sub_code': scode,
                        'sub_title': resp.indicator.sub_standard_title or scode,
                        'sub_desc': resp.indicator.sub_standard_description,
                        'items': [],
                        'evidences': ev_by_sub.get(scode, []),
                        'sub_effective_max': Decimal('0.00'),
                        'sub_raw_score': Decimal('0.00'),
                    }
                    sub_buckets[scode] = bucket
                    sub_standards_blocks.append(bucket)
                eff_max = eff_max_map.get(resp.pk, Decimal(str(resp.indicator.max_score or 0)))
                sub_buckets[scode]['items'].append({'resp': resp, 'effective_max': eff_max})
                sub_buckets[scode]['sub_effective_max'] += eff_max
                if resp.committee_score is not None:
                    sub_buckets[scode]['sub_raw_score'] += min(Decimal(str(resp.committee_score)), eff_max)

    return render(request, 'institutions/opening/evaluation_2023.html', {
        'req': opening_req,
        'summary': summary,
        'active_std': active_std,
        'selected_std_entry': selected_std_entry,
        'sub_standards_blocks': sub_standards_blocks,
        'can_edit_uni': can_edit_uni,
        'can_edit_committee': can_edit_committee,
        'uni_self_choices': OpeningIndicatorResponse.UniSelfStatus.choices,
        'committee_check_choices': OpeningIndicatorResponse.CommitteeCheck.choices,
        'evidence_match_choices': OpeningEvidenceResponse.CommitteeMatch.choices,
    })


# ==============================================================================
# PHASE 4 (2023 GUIDE): OFFICIAL A4 PRINTABLE SUMMARY & RECOMMENDATIONS REPORT
# ==============================================================================

@login_required
def opening_report_2023(request, pk):
    """
    Official A4 Printable Summary & Recommendations Report
    («تقرير خلاصة تقييم استحداث البرنامج الأكاديمي — دليل 2023م»):
    Consolidates the 4 Introductory Tables, 8-Standard Weighted Summary Table,
    Standard 6 Redistribution Notes, Critical Faculty Hard-Veto Verdict,
    Seat Capacity Calculation Breakdown, Per-Standard & Overall Strengths/Weaknesses,
    Secretariat Memo, Council Board Recommendation, and Ministerial License block.
    """
    opening_req = get_object_or_404(
        OpeningRequest.objects.select_related(
            'institution', 'target_college', 'submitted_by',
            'field_report_submitted_by', 'secretariat_memo_by',
            'secgen_endorsed_by', 'board_decided_by', 'licensed_by',
        ).prefetch_related('technical_committee'),
        pk=pk,
    )
    if not _can_view_opening_request(request.user, opening_req):
        return HttpResponseForbidden("غير مصرح لك بعرض التقرير الرسمي لطلب استحداث هذا البرنامج.")

    intro = build_intro_tables_context(opening_req)
    summary = compute_program_establishment_2023_summary(opening_req, persist=False)

    return render(request, 'institutions/opening/report_2023.html', {
        'req': opening_req,
        'intro': intro,
        'summary': summary,
        'printed_at': timezone.now(),
    })
