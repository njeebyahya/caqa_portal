"""
CAQA Smart Auto-Fill Assistant — Secure Context Provider API (Phase 1 Core)
يوفّر بيانات افتراضية حقيقية من النظام (المستخدم، الجامعة، الكلية، البرنامج، التواريخ، الأرقام المرجعية)
لتغذية زر «التعبئة الذكية الاختيارية» في جميع استمارات وجداول دورات النظام مع احترام كامل لـ RBAC وعزل المؤسسات.
"""
import re
from datetime import timedelta

from django.contrib.auth.decorators import login_required
from django.http import JsonResponse
from django.utils import timezone

from apps.accounts.models import SystemConfiguration, User


_ACC_APP_RE = re.compile(r'^/accreditation/(?:applications/)?(\d+)/')
_OPEN_REQ_RE = re.compile(r'^/institutions/opening/(\d+)/')
_INST_RE = re.compile(r'^/institutions/(\d+)/')


def _safe_user_display(user):
    if not user:
        return ''
    full = (user.get_full_name() or '').strip()
    return full or user.username


@login_required
def api_autofill_context(request):
    """
    Returns live, RBAC-scoped default values from the portal database so Smart Auto-Fill
    populates names, dates, university/program info, and reference numbers accurately.
    """
    cfg = SystemConfiguration.get_solo()
    if not cfg.enable_smart_autofill:
        return JsonResponse({'enabled': False})

    user = request.user
    path = (request.GET.get('path') or '').strip()
    today = timezone.localdate()
    year = today.year
    academic_year = f"{year}/{year + 1}"

    institution = getattr(user, 'institution', None)
    college = getattr(user, 'college', None)
    program = None
    opening_proposed_name = ''
    app_number = ''
    opening_number = ''

    # Context enrichment from current URL (strictly respecting multi-tenant isolation)
    is_uni_scoped = user.role in {
        User.Roles.UNIVERSITY_PRESIDENT,
        User.Roles.INSTITUTION_OFFICER,
        User.Roles.COLLEGE_DEAN,
        User.Roles.COLLEGE_QUALITY_OFFICER,
    }

    m_acc = _ACC_APP_RE.match(path)
    if m_acc:
        try:
            from apps.accreditation.models import AccreditationApplication
            app_obj = AccreditationApplication.objects.select_related(
                'institution', 'college', 'program__college'
            ).filter(pk=int(m_acc.group(1))).first()
            if app_obj and (not is_uni_scoped or app_obj.institution_id == user.institution_id):
                app_number = app_obj.application_number or ''
                institution = app_obj.institution or institution
                program = app_obj.program
                college = app_obj.college or (program.college if program else None) or college
        except Exception:
            pass

    m_open = _OPEN_REQ_RE.match(path)
    if m_open:
        try:
            from apps.institutions.models import OpeningRequest
            req_obj = OpeningRequest.objects.select_related('institution', 'target_college').filter(
                pk=int(m_open.group(1))
            ).first()
            if req_obj and (not is_uni_scoped or req_obj.institution_id == user.institution_id):
                opening_number = req_obj.request_number or ''
                opening_proposed_name = req_obj.proposed_name or ''
                institution = req_obj.institution or institution
                college = req_obj.target_college or college
        except Exception:
            pass

    m_inst = _INST_RE.match(path)
    if m_inst and not institution:
        try:
            from apps.institutions.models import Institution
            inst_obj = Institution.objects.filter(pk=int(m_inst.group(1))).first()
            if inst_obj and (not is_uni_scoped or inst_obj.pk == user.institution_id):
                institution = inst_obj
        except Exception:
            pass

    # Fallback institution/college/program names from DB if user is council/ministry staff on create pages
    if not institution:
        try:
            from apps.institutions.models import Institution
            institution = Institution.objects.order_by('id').first()
        except Exception:
            institution = None

    if institution and not college:
        try:
            college = institution.colleges.order_by('id').first()
        except Exception:
            college = None

    if college and not program:
        try:
            program = college.programs.order_by('id').first()
        except Exception:
            program = None

    # Pull realistic named staff from the same institution if available
    president_name = 'أ.د. رئيس الجامعة'
    dean_name = 'أ.د. عميد الكلية'
    qo_name = 'د. مسؤول ضمان الجودة'
    if institution:
        pres = User.objects.filter(
            institution=institution, role=User.Roles.UNIVERSITY_PRESIDENT, is_active=True
        ).first()
        if pres:
            president_name = _safe_user_display(pres)
        qo = User.objects.filter(
            institution=institution, role=User.Roles.INSTITUTION_OFFICER, is_active=True
        ).first()
        if qo:
            qo_name = _safe_user_display(qo)
    if college and getattr(college, 'dean_user', None):
        dean_name = _safe_user_display(college.dean_user)
    if college and getattr(college, 'quality_officer_user', None):
        qo_name = _safe_user_display(college.quality_officer_user)

    now_suffix = timezone.now().strftime('%H%M%S')[-4:]

    return JsonResponse({
        'enabled': True,
        'user': {
            'full_name': _safe_user_display(user),
            'username': user.username,
            'role': user.role,
            'role_label': user.get_role_display(),
            'email': user.email or f"{user.username}@caqa.edu.ye",
            'phone': getattr(user, 'phone_number', '') or '777123456',
            'academic_title': getattr(user, 'academic_title', '') or 'أستاذ مشارك',
        },
        'entity': {
            'institution_id': institution.pk if institution else None,
            'institution_name': institution.name if institution else 'جامعة صنعاء',
            'institution_governorate': getattr(institution, 'governorate', '') or 'أمانة العاصمة — صنعاء',
            'college_id': college.pk if college else None,
            'college_name': college.name if college else 'كلية الحاسوب وتكنولوجيا المعلومات',
            'program_id': program.pk if program else None,
            'program_name': opening_proposed_name or (program.name if program else 'بكالوريوس الذكاء الاصطناعي'),
            'app_number': app_number,
            'opening_number': opening_number,
        },
        'people': {
            'president': president_name,
            'dean': dean_name,
            'quality_officer': qo_name,
            'faculty_samples': [
                'أ.د. عبدالله يحيى المعمري',
                'أ.د. سلوى محمد المتوكل',
                'د. خالد علي الشامي',
                'د. نادية أحمد الأصبحي',
            ],
        },
        'dates': {
            'today': today.isoformat(),
            'plus_3': (today + timedelta(days=3)).isoformat(),
            'plus_5': (today + timedelta(days=5)).isoformat(),
            'plus_7': (today + timedelta(days=7)).isoformat(),
            'plus_30': (today + timedelta(days=30)).isoformat(),
            'plus_180': (today + timedelta(days=180)).isoformat(),
            'year': str(year),
            'academic_year': academic_year,
            'ref_suffix': now_suffix,
        },
    })
