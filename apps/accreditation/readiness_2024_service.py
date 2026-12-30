"""
خدمة ومحرك الفحص الأولي للجاهزية (دليل الاعتماد أبريل 2022م ص58 + استمارة التحقق الميداني أكتوبر 2024م):
====================================================================================================
توحّد منطق:
1. تعبئة جدول المعلومات الأساسية (T2) تلقائياً من بيانات الطلب والاتفاقية والدراسة الذاتية.
2. بناء هيكل المعايير والمؤشرات والشواهد المرجعية المرقّمة (نموذج 1–9 للمؤسسي / 1–8 للبرامجي)
   مع ربط تقييم الجامعة وملفاتها المرفوعة والمقارنة مع الزيارة السابقة (إن كانت زيارة تحقق ثانية).
3. الاحتساب الآلي لنسب الجاهزية لكل معيار وإجمالياً + كشف فجوة المطابقة (إقرار الجامعة مقابل الفحص الأولي)
   + التنبيهات الحرجة (ملكية المبنى، نطاق edu.ye، قرار الإنشاء، بلوغ المرحلة 4، عتبة 70%).
4. الحفظ الموحّد دفعة واحدة (مسودة فحص `DRAFT` أو اعتماد وإصدار التقرير الرسمي وتنفيذ التوصية `FINALIZE`).
"""
from datetime import date as _date, timedelta
from django.db import transaction
from django.utils import timezone

from apps.accounts.models import User, record_audit_log, send_notification
from apps.standards.models import AcademicSector, AccreditationTrackType
from .models import (
    ApplicationStatus,
    EvidenceDocument,
    InitialReadinessCheck,
    SelfStudyEvidenceChecklistItem,
    SelfStudyIndicatorResponse,
    SelfStudyReport,
)
from .readiness_2024_schema import (
    READINESS_FOUNDATIONAL_6_ITEMS,
    READINESS_LEGAL_3_ITEMS,
    READINESS_SSR_18_ITEMS,
    TRI_SCALE_CHOICES,
)
from .workflow import WorkflowEngine
from .phase1_views import (
    get_university_presidents_for_app,
    get_quality_officers_for_app,
)
from .caqa_phase1_views import _dedupe, get_council_chairman_users

TRI_SCORE = {
    'AVAILABLE': 1.0,
    'PARTIALLY_AVAILABLE': 0.5,
    'NOT_AVAILABLE': 0.0,
}

TRI_LABELS = dict(TRI_SCALE_CHOICES)


def build_default_basic_info(application) -> dict:
    """تجهيز القيم الافتراضية لجدول المعلومات الأساسية (T2 في استمارة التحقق 2024م)."""
    inst = application.institution
    ssr = getattr(application, 'self_study_report', None)
    prelim = (ssr.preliminary_data or {}) if ssr else {}
    inst_info = prelim.get('institution_info') or {}
    pres_info = prelim.get('president_info') or {}

    agr = getattr(application, 'agreement', None)
    agr_date = ''
    if agr:
        dt = (
            getattr(agr, 'chairman_signed_at', None)
            or getattr(agr, 'university_signed_at', None)
            or getattr(agr, 'created_at', None)
        )
        if dt:
            agr_date = dt.date().isoformat() if hasattr(dt, 'date') else str(dt)[:10]

    college_obj = application.college or (application.program.college if application.program_id else None)
    depts_count = ''
    progs_count = ''
    if college_obj:
        depts_count = str(college_obj.departments.count())
        progs_count = str(college_obj.programs.count())
    else:
        depts_count = str(inst_info.get('departments_count') or inst.colleges.values('departments').distinct().count() or '')
        progs_count = str(inst_info.get('described_programs_count') or '')

    dean_name = ''
    if college_obj:
        dean_name = getattr(college_obj, 'dean_name', '') or ''
        if not dean_name:
            dean_user = User.objects.filter(
                role=User.Roles.COLLEGE_DEAN, college=college_obj, is_active=True
            ).first()
            if dean_user:
                dean_name = dean_user.get_full_name() or dean_user.username

    return {
        'university_name': inst.name,
        'institution_type': inst.get_institution_type_display(),
        'college_name': college_obj.name if college_obj else 'الجامعة كاملة (اعتماد مؤسسي شامل)',
        'program_name': application.program.name if application.program_id else '',
        'departments_count': depts_count,
        'programs_count': progs_count,
        'agreement_date': agr_date,
        'president_name': pres_info.get('full_name') or getattr(inst, 'president_name', '') or '',
        'president_cv_attached': bool(getattr(inst, 'president_name', '')),
        'dean_name': dean_name,
        'dean_cv_attached': bool(dean_name),
        'address': inst_info.get('address') or getattr(inst, 'governorate', '') or '',
    }


def get_eligible_readiness_committee_users(application):
    """
    الخبراء والمحكمون وأعضاء المجلس المؤهلون لعضوية «لجنة التحقق من الجاهزية (المرحلة ب)»:
    - يُستبعد منسوبو الجامعة المتقدمة للاعتماد.
    - يُستبعد أعضاء فريق الدعم الفني لنفس الطلب (COI Firewall).
    - يُستبعد مدير عام الاعتماد والترخيص التزاماً بالفصل التام للصلاحيات (ص58).
    """
    from .models import TechnicalSupportEngagement
    conflicted_ids = TechnicalSupportEngagement.get_conflicted_user_ids(application)
    return list(
        User.objects.filter(
            role__in=[
                User.Roles.EXTERNAL_REVIEWER,
                User.Roles.BOARD_MEMBER,
                User.Roles.COUNCIL_VICE_CHAIRMAN,
                User.Roles.DG_QUALITY,
            ],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        .exclude(institution_id=application.institution_id)
        .exclude(id__in=conflicted_ids)
        .order_by('role', 'first_name', 'username')[:80]
    )


def build_readiness_workspace_context(application, readiness_check=None, previous_check=None) -> dict:
    """
    بناء سياق مشترك كامل لواجهة استمارة الفحص الأولي الشاملة وتقرير الفحص الرسمي A4/Word.
    """
    ssr = getattr(application, 'self_study_report', None)
    categories = list(application.get_applicable_categories())
    is_institutional = (application.track == AccreditationTrackType.INSTITUTIONAL)

    responses_map = {}
    if ssr:
        responses_map = {
            r.indicator_id: r
            for r in SelfStudyIndicatorResponse.objects.filter(report=ssr).select_related('indicator')
        }
    evidences_by_ind = {}
    for ev in EvidenceDocument.objects.filter(application=application).select_related('indicator').order_by('code'):
        evidences_by_ind.setdefault(ev.indicator_id, []).append(ev)

    checklist_map = {
        c.required_evidence_id: c
        for c in SelfStudyEvidenceChecklistItem.objects.filter(application=application).select_related(
            'required_evidence', 'verified_by'
        )
    }

    prog_sector = AcademicSector.GENERAL
    if application.program_id and getattr(application.program, 'academic_sector', None):
        prog_sector = application.program.academic_sector

    saved_basic = (readiness_check.basic_info_snapshot or {}) if readiness_check else {}
    default_basic = build_default_basic_info(application)
    basic_info = {**default_basic, **{k: v for k, v in saved_basic.items() if v not in (None, '')}}
    if 'president_cv_attached' in saved_basic:
        basic_info['president_cv_attached'] = bool(saved_basic['president_cv_attached'])
    if 'dean_cv_attached' in saved_basic:
        basic_info['dean_cv_attached'] = bool(saved_basic['dean_cv_attached'])

    saved_legal = (readiness_check.legal_status_checklist or {}) if readiness_check else {}
    saved_legal_notes = (readiness_check.legal_status_notes or {}) if readiness_check else {}
    prev_legal = (previous_check.legal_status_checklist or {}) if previous_check else {}

    saved_found = (readiness_check.foundational_attachments_check or {}) if readiness_check else {}
    saved_found_notes = (readiness_check.foundational_attachments_notes or {}) if readiness_check else {}
    prev_found = (previous_check.foundational_attachments_check or {}) if previous_check else {}

    saved_ssr18 = (readiness_check.ssr_readiness_18_items or {}) if readiness_check else {}
    saved_ssr18_notes = (readiness_check.ssr_readiness_18_notes or {}) if readiness_check else {}
    prev_ssr18 = (previous_check.ssr_readiness_18_items or {}) if previous_check else {}

    saved_ind_checks = (readiness_check.indicator_checks or {}) if readiness_check else {}
    prev_ind_checks = (previous_check.indicator_checks or {}) if previous_check else {}

    saved_ev_checks = (readiness_check.evidence_checks or {}) if readiness_check else {}
    prev_ev_checks = (previous_check.evidence_checks or {}) if previous_check else {}

    legal_rows = []
    for key, text in READINESS_LEGAL_3_ITEMS:
        st = saved_legal.get(key, '')
        legal_rows.append({
            'key': key,
            'text': text,
            'status': st,
            'status_label': TRI_LABELS.get(st, 'غير محدد'),
            'notes': saved_legal_notes.get(key, ''),
            'prev_status': prev_legal.get(key, ''),
            'prev_label': TRI_LABELS.get(prev_legal.get(key, ''), ''),
        })

    foundational_rows = []
    for code, ref, group, title in READINESS_FOUNDATIONAL_6_ITEMS:
        st = saved_found.get(code, '')
        foundational_rows.append({
            'code': code,
            'ref': ref,
            'group': group,
            'title': title,
            'status': st,
            'status_label': 'متوفر ✓' if st == 'AVAILABLE' else ('غير متوفر ✗' if st == 'NOT_AVAILABLE' else 'غير محدد'),
            'notes': saved_found_notes.get(code, ''),
            'prev_status': prev_found.get(code, ''),
        })

    ssr18_rows = []
    for key, text in READINESS_SSR_18_ITEMS:
        st = saved_ssr18.get(key, '')
        ssr18_rows.append({
            'key': key,
            'text': text,
            'status': st,
            'status_label': TRI_LABELS.get(st, 'غير محدد'),
            'notes': saved_ssr18_notes.get(key, ''),
            'prev_status': prev_ssr18.get(key, ''),
            'prev_label': TRI_LABELS.get(prev_ssr18.get(key, ''), ''),
        })

    readiness_standards = []
    total_ind_all = 0
    total_ev_all = 0

    for idx, cat in enumerate(categories, start=1):
        ind_rows = []
        cat_ind_avail = 0
        cat_ind_partial = 0
        cat_ind_missing = 0
        cat_ind_checked = 0
        cat_ind_score_sum = 0.0

        for ind in cat.indicators.all().order_by('order', 'code'):
            total_ind_all += 1
            ck = saved_ind_checks.get(str(ind.id)) or {}
            st = ck.get('status', '')
            if st in TRI_SCORE:
                cat_ind_checked += 1
                cat_ind_score_sum += TRI_SCORE[st]
                if st == 'AVAILABLE':
                    cat_ind_avail += 1
                elif st == 'PARTIALLY_AVAILABLE':
                    cat_ind_partial += 1
                elif st == 'NOT_AVAILABLE':
                    cat_ind_missing += 1
            prev_ck = prev_ind_checks.get(str(ind.id)) or {}
            ind_rows.append({
                'indicator': ind,
                'ssr_response': responses_map.get(ind.id),
                'inline_evidences': evidences_by_ind.get(ind.id, []),
                'status': st,
                'status_label': TRI_LABELS.get(st, 'غير مفحوص'),
                'notes': ck.get('notes', ''),
                'prev_status': prev_ck.get('status', ''),
                'prev_label': TRI_LABELS.get(prev_ck.get('status', ''), ''),
            })

        ev_rows = []
        cat_ev_avail = 0
        cat_ev_partial = 0
        cat_ev_missing = 0
        cat_ev_checked = 0
        cat_ev_score_sum = 0.0
        cat_uni_claimed = 0

        for rev in cat.required_evidences.filter(is_active=True).order_by('order', 'code'):
            if (
                application.track == AccreditationTrackType.PROGRAMMATIC
                and rev.applicable_sector != AcademicSector.GENERAL
                and prog_sector != AcademicSector.GENERAL
                and rev.applicable_sector != prog_sector
            ):
                continue
            total_ev_all += 1
            uni_item = checklist_map.get(rev.id)
            if uni_item and uni_item.availability == SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE:
                cat_uni_claimed += 1
            ck = saved_ev_checks.get(str(rev.id)) or {}
            st = ck.get('status', '')
            if st in TRI_SCORE:
                cat_ev_checked += 1
                cat_ev_score_sum += TRI_SCORE[st]
                if st == 'AVAILABLE':
                    cat_ev_avail += 1
                elif st == 'PARTIALLY_AVAILABLE':
                    cat_ev_partial += 1
                elif st == 'NOT_AVAILABLE':
                    cat_ev_missing += 1
            prev_ck = prev_ev_checks.get(str(rev.id)) or {}
            ev_rows.append({
                'required': rev,
                'uni_item': uni_item,
                'status': st,
                'status_label': TRI_LABELS.get(st, 'غير مفحوص'),
                'notes': ck.get('notes', ''),
                'prev_status': prev_ck.get('status', ''),
                'prev_label': TRI_LABELS.get(prev_ck.get('status', ''), ''),
            })

        ind_pct = round((cat_ind_score_sum / len(ind_rows)) * 100, 1) if ind_rows else 0.0
        ev_pct = round((cat_ev_score_sum / len(ev_rows)) * 100, 1) if ev_rows else ind_pct
        cat_readiness_pct = round((ev_pct * 0.7 + ind_pct * 0.3), 1) if ev_rows else ind_pct

        readiness_standards.append({
            'model_number': idx,
            'category': cat,
            'indicators': ind_rows,
            'evidences': ev_rows,
            'stats': {
                'ind_total': len(ind_rows),
                'ind_checked': cat_ind_checked,
                'ind_avail': cat_ind_avail,
                'ind_partial': cat_ind_partial,
                'ind_missing': cat_ind_missing,
                'ind_pct': ind_pct,
                'ev_total': len(ev_rows),
                'ev_checked': cat_ev_checked,
                'ev_avail': cat_ev_avail,
                'ev_partial': cat_ev_partial,
                'ev_missing': cat_ev_missing,
                'ev_pct': ev_pct,
                'uni_claimed': cat_uni_claimed,
                'readiness_pct': cat_readiness_pct,
            },
        })

    # احتساب الملخص الشامل والفجوات والتنبيهات الحرجة
    summary = compute_readiness_summary(
        legal_checklist=saved_legal,
        ssr_18_checklist=saved_ssr18,
        foundational_check=saved_found,
        ssr_stage=(readiness_check.ssr_progress_stage if readiness_check else 4),
        readiness_standards=readiness_standards,
    )

    # عدّاد مهلة الـ 30 يوماً النظامية (دليل أبريل 2022م ص58)
    today = timezone.localdate()
    base_ssr_date = ssr.updated_at.date() if (ssr and ssr.updated_at) else today
    deadline_30d_date = (
        readiness_check.check_deadline_date
        if (readiness_check and readiness_check.check_deadline_date)
        else (base_ssr_date + timedelta(days=30))
    )
    days_remaining_30d = (deadline_30d_date - today).days

    # استخراج أسماء أعضاء اللجنة الثلاثية للعرض المسبق
    c_members = list(readiness_check.committee_members_list or []) if readiness_check else []
    chair_name = (readiness_check.committee_chair_name if readiness_check else '') or ''
    non_chair = [m for m in c_members if m.get('role') != 'رئيس اللجنة']
    member1_name = non_chair[0]['name'] if len(non_chair) > 0 else ''
    member2_name = non_chair[1]['name'] if len(non_chair) > 1 else ''

    return {
        'is_institutional_track': is_institutional,
        'basic_info': basic_info,
        'legal_rows': legal_rows,
        'foundational_rows': foundational_rows,
        'ssr18_rows': ssr18_rows,
        'readiness_standards': readiness_standards,
        'total_ind_all': total_ind_all,
        'total_ev_all': total_ev_all,
        'summary': summary,
        'deadline_30d_date': deadline_30d_date,
        'days_remaining_30d': days_remaining_30d,
        'tri_scale_choices': TRI_SCALE_CHOICES,
        'ssr_progress_stages': InitialReadinessCheck.SSRProgressStage.choices,
        'result_choices': InitialReadinessCheck.ReadinessResult.choices,
        'eligible_committee_users': get_eligible_readiness_committee_users(application),
        'chair_name_prefill': chair_name,
        'member1_name_prefill': member1_name,
        'member2_name_prefill': member2_name,
    }


def compute_readiness_summary(
    legal_checklist: dict,
    ssr_18_checklist: dict,
    foundational_check: dict,
    ssr_stage: int,
    readiness_standards: list,
) -> dict:
    """احتساب نسب الجاهزية الآلية وفجوة إقرار الجامعة مقابل الفحص الأولي والتنبيهات الحرجة."""
    legal_score = sum(TRI_SCORE.get(legal_checklist.get(k, ''), 0.0) for k, _ in READINESS_LEGAL_3_ITEMS)
    legal_pct = round((legal_score / len(READINESS_LEGAL_3_ITEMS)) * 100, 1) if READINESS_LEGAL_3_ITEMS else 0.0

    found_avail = sum(1 for c, _, _, _ in READINESS_FOUNDATIONAL_6_ITEMS if foundational_check.get(c) == 'AVAILABLE')
    found_pct = round((found_avail / len(READINESS_FOUNDATIONAL_6_ITEMS)) * 100, 1) if READINESS_FOUNDATIONAL_6_ITEMS else 0.0

    ssr18_score = sum(TRI_SCORE.get(ssr_18_checklist.get(k, ''), 0.0) for k, _ in READINESS_SSR_18_ITEMS)
    ssr18_pct = round((ssr18_score / len(READINESS_SSR_18_ITEMS)) * 100, 1) if READINESS_SSR_18_ITEMS else 0.0

    total_ind = sum(s['stats']['ind_total'] for s in readiness_standards)
    checked_ind = sum(s['stats']['ind_checked'] for s in readiness_standards)
    avail_ind = sum(s['stats']['ind_avail'] for s in readiness_standards)
    partial_ind = sum(s['stats']['ind_partial'] for s in readiness_standards)
    missing_ind = sum(s['stats']['ind_missing'] for s in readiness_standards)

    total_ev = sum(s['stats']['ev_total'] for s in readiness_standards)
    checked_ev = sum(s['stats']['ev_checked'] for s in readiness_standards)
    avail_ev = sum(s['stats']['ev_avail'] for s in readiness_standards)
    partial_ev = sum(s['stats']['ev_partial'] for s in readiness_standards)
    missing_ev = sum(s['stats']['ev_missing'] for s in readiness_standards)
    uni_claimed_ev = sum(s['stats']['uni_claimed'] for s in readiness_standards)

    # حساب فجوة المطابقة بدقة: كم شاهداً أعلنت الجامعة أنه AVAILABLE لكن الفحص الأولي وجده غير متوفر أو جزئي
    claim_gap_count = 0
    for std in readiness_standards:
        for er in std['evidences']:
            uni_avail = bool(
                er['uni_item']
                and er['uni_item'].availability == SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE
            )
            if uni_avail and er['status'] in ('NOT_AVAILABLE', 'PARTIALLY_AVAILABLE'):
                claim_gap_count += 1

    ind_pct = round(((avail_ind + 0.5 * partial_ind) / total_ind) * 100, 1) if total_ind else 0.0
    ev_pct = round(((avail_ev + 0.5 * partial_ev) / total_ev) * 100, 1) if total_ev else ind_pct

    # النسبة التجميعية للجاهزية
    composite_pct = round((ev_pct * 0.45) + (ind_pct * 0.25) + (ssr18_pct * 0.15) + (legal_pct * 0.10) + (found_pct * 0.05), 1)

    critical_alerts = []
    if ssr_stage and int(ssr_stage) < 4:
        critical_alerts.append("مرحلة إنجاز الدراسة الذاتية لم تبلغ المرحلة الرابعة (تسليم وثائق التقييم الذاتي والتقرير) بعد.")
    if foundational_check.get('FOUND-A') == 'NOT_AVAILABLE':
        critical_alerts.append("مرفق (أ) مفقود: وثيقة قرار إنشاء الجامعة/المؤسسة غير متوفرة.")
    if legal_checklist.get('building_ownership') == 'NOT_AVAILABLE':
        critical_alerts.append("الوضع القانوني: مبنى الكلية/الجامعة غير مملوك (مستأجر) — مخالف لضابط استمارة 2024م.")
    if legal_checklist.get('official_edu_ye_website') == 'NOT_AVAILABLE':
        critical_alerts.append("الوضع القانوني: لا يتوفر موقع إلكتروني رسمي ضمن النطاق الوطني (edu.ye).")
    if checked_ev > 0 and ev_pct < 70.0:
        critical_alerts.append(f"نسبة توفر الشواهد المرجعية المحققة ({ev_pct}%) أقل من حد الجاهزية الموصى به (70%).")
    if claim_gap_count >= 5:
        critical_alerts.append(f"فجوة مطابقة ملحوظة: يوجد ({claim_gap_count}) شاهداً أقرت الجامعة بتوفرها وتبيّن في الفحص الأولي أنها ناقصة أو غير متوفرة.")

    per_standard_summary = [
        {
            'model_number': s['model_number'],
            'code': s['category'].code,
            'title': s['category'].title,
            **s['stats'],
        }
        for s in readiness_standards
    ]

    return {
        'legal_pct': legal_pct,
        'found_avail': found_avail,
        'found_total': len(READINESS_FOUNDATIONAL_6_ITEMS),
        'found_pct': found_pct,
        'ssr18_pct': ssr18_pct,
        'total_ind': total_ind,
        'checked_ind': checked_ind,
        'avail_ind': avail_ind,
        'partial_ind': partial_ind,
        'missing_ind': missing_ind,
        'ind_pct': ind_pct,
        'total_ev': total_ev,
        'checked_ev': checked_ev,
        'avail_ev': avail_ev,
        'partial_ev': partial_ev,
        'missing_ev': missing_ev,
        'ev_pct': ev_pct,
        'uni_claimed_ev': uni_claimed_ev,
        'claim_gap_count': claim_gap_count,
        'composite_pct': composite_pct,
        'critical_alerts': critical_alerts,
        'per_standard': per_standard_summary,
    }


def save_readiness_form_submission(application, user, post_data, finalize=False, request=None):
    """
    حفظ جميع بيانات استمارة الفحص الأولي للجاهزية (2024م) دفعة واحدة:
    - عند finalize=False: يحفظ أو يحدّث المسودة (is_draft=True) دون تغيير حالة الطلب.
    - عند finalize=True: يثبت التقرير الرسمي (is_draft=False) وينفذ التوصية والانتقال والإشعارات.
    Returns: (chk, error_message_or_None)
    """
    valid_tri = {'AVAILABLE', 'PARTIALLY_AVAILABLE', 'NOT_AVAILABLE'}
    result = post_data.get('result', InitialReadinessCheck.ReadinessResult.READY).strip()
    if result not in dict(InitialReadinessCheck.ReadinessResult.choices):
        result = InitialReadinessCheck.ReadinessResult.READY

    report_summary = post_data.get('report_summary', '').strip()
    deficiency_notes = post_data.get('deficiency_notes', '').strip()
    recommend_ts = bool(post_data.get('recommend_technical_support'))
    try:
        deadline_days = max(1, min(90, int(post_data.get('completion_deadline_days', 14))))
    except (ValueError, TypeError):
        deadline_days = 14

    if finalize:
        if not report_summary:
            return None, "يرجى كتابة ملخص تقرير الفحص الأولي للجاهزية قبل الاعتماد والإصدار."
        if result in (
            InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED,
            InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
            InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y,
        ) and not deficiency_notes:
            return None, "يجب توضيح تفاصيل النواقص أو أسباب التأجيل/عدم الأهلية قبل إصدار التقرير."

    today = timezone.localdate()
    ssr = getattr(application, 'self_study_report', None)
    base_ssr_date = ssr.updated_at.date() if (ssr and ssr.updated_at) else today
    check_deadline_date = base_ssr_date + timedelta(days=30)

    visit_date_raw = post_data.get('readiness_visit_date', '').strip()
    readiness_visit_date = None
    if visit_date_raw:
        try:
            readiness_visit_date = _date.fromisoformat(visit_date_raw)
        except ValueError:
            readiness_visit_date = None

    is_second_visit = bool(post_data.get('is_second_verification_visit'))
    committee_chair_name = post_data.get('committee_chair_name', '').strip()
    committee_members = []
    if committee_chair_name:
        committee_members.append({'name': committee_chair_name, 'role': 'رئيس اللجنة'})
    for idx in (1, 2, 3):
        m_name = post_data.get(f'committee_member_{idx}_name', '').strip()
        if m_name:
            committee_members.append({
                'name': m_name,
                'role': post_data.get(f'committee_member_{idx}_role', 'عضو اللجنة').strip() or 'عضو اللجنة',
            })

    try:
        ssr_stage = int(post_data.get('ssr_progress_stage', 4))
        if ssr_stage not in (1, 2, 3, 4):
            ssr_stage = 4
    except (ValueError, TypeError):
        ssr_stage = 4

    # جدول المعلومات الأساسية T2
    default_basic = build_default_basic_info(application)
    basic_info = {
        'university_name': post_data.get('basic_university_name', '').strip() or default_basic['university_name'],
        'institution_type': post_data.get('basic_institution_type', '').strip() or default_basic['institution_type'],
        'college_name': post_data.get('basic_college_name', '').strip() or default_basic['college_name'],
        'program_name': default_basic['program_name'],
        'departments_count': post_data.get('basic_departments_count', '').strip() or default_basic['departments_count'],
        'programs_count': post_data.get('basic_programs_count', '').strip() or default_basic['programs_count'],
        'agreement_date': post_data.get('basic_agreement_date', '').strip() or default_basic['agreement_date'],
        'president_name': post_data.get('basic_president_name', '').strip() or default_basic['president_name'],
        'president_cv_attached': bool(post_data.get('basic_president_cv_attached')),
        'dean_name': post_data.get('basic_dean_name', '').strip() or default_basic['dean_name'],
        'dean_cv_attached': bool(post_data.get('basic_dean_cv_attached')),
        'address': post_data.get('basic_address', '').strip() or default_basic['address'],
    }

    # الوضع القانوني (3 بنود + ملاحظاتها)
    legal_checklist = {}
    legal_notes = {}
    for l_key, _ in READINESS_LEGAL_3_ITEMS:
        val = post_data.get(f'legal_{l_key}', '').strip()
        if val in valid_tri:
            legal_checklist[l_key] = val
        nt = post_data.get(f'legal_note_{l_key}', '').strip()
        if nt:
            legal_notes[l_key] = nt

    # المرفقات التأسيسية أ–و (6 بنود + ملاحظاتها)
    foundational_check = {}
    foundational_notes = {}
    for f_code, _, _, _ in READINESS_FOUNDATIONAL_6_ITEMS:
        val = post_data.get(f'found_{f_code}', '').strip()
        if val in ('AVAILABLE', 'NOT_AVAILABLE'):
            foundational_check[f_code] = val
        nt = post_data.get(f'found_note_{f_code}', '').strip()
        if nt:
            foundational_notes[f_code] = nt

    # بنود الجاهزية الـ 18 (+ ملاحظاتها)
    ssr_18_checklist = {}
    ssr_18_notes = {}
    for s_key, _ in READINESS_SSR_18_ITEMS:
        val = post_data.get(f'ssr18_{s_key}', '').strip()
        if val in valid_tri:
            ssr_18_checklist[s_key] = val
        nt = post_data.get(f'ssr18_note_{s_key}', '').strip()
        if nt:
            ssr_18_notes[s_key] = nt

    # فحص كل مؤشر وكل شاهد مرجعي مرقّم (نموذج 1–9 للمؤسسي / 1–8 للبرامجي)
    indicator_checks = {}
    evidence_checks = {}
    categories = list(application.get_applicable_categories())
    prog_sector = AcademicSector.GENERAL
    if application.program_id and getattr(application.program, 'academic_sector', None):
        prog_sector = application.program.academic_sector

    for cat in categories:
        for ind in cat.indicators.all():
            st = post_data.get(f'chk_ind_status_{ind.id}', '').strip()
            nt = post_data.get(f'chk_ind_note_{ind.id}', '').strip()
            if st in valid_tri or nt:
                indicator_checks[str(ind.id)] = {'status': st if st in valid_tri else '', 'notes': nt}
        for rev in cat.required_evidences.filter(is_active=True):
            if (
                application.track == AccreditationTrackType.PROGRAMMATIC
                and rev.applicable_sector != AcademicSector.GENERAL
                and prog_sector != AcademicSector.GENERAL
                and rev.applicable_sector != prog_sector
            ):
                continue
            st = post_data.get(f'chk_ev_status_{rev.id}', '').strip()
            nt = post_data.get(f'chk_ev_note_{rev.id}', '').strip()
            if st in valid_tri or nt:
                evidence_checks[str(rev.id)] = {'status': st if st in valid_tri else '', 'notes': nt}

    deferral_until_date = (
        today + timedelta(days=deadline_days)
        if result == InitialReadinessCheck.ReadinessResult.DEFICIENCY_RETURNED
        else None
    )
    reverify_until_date = (
        today + timedelta(days=180)
        if result == InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY
        else None
    )
    ineligible_until_date = (
        today + timedelta(days=365)
        if result == InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y
        else None
    )
    if result == InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y:
        recommend_ts = True

    with transaction.atomic():
        draft_chk = application.initial_readiness_checks.filter(is_draft=True).order_by('-updated_at').first()
        if draft_chk is None:
            chk = InitialReadinessCheck(application=application, checked_by=user)
        else:
            chk = draft_chk
            chk.checked_by = user

        chk.is_draft = not finalize
        chk.docs_complete = bool(post_data.get('docs_complete'))
        chk.standards_formally_linked = bool(post_data.get('standards_formally_linked'))
        chk.attachments_verified = bool(post_data.get('attachments_verified'))
        chk.result = result
        chk.report_summary = report_summary or "مسودة فحص أولي للجاهزية (قيد الاستكمال)."
        chk.deficiency_notes = deficiency_notes
        chk.recommend_technical_support = recommend_ts
        chk.completion_deadline_days = deadline_days
        chk.check_deadline_date = check_deadline_date
        chk.deferral_until_date = deferral_until_date
        chk.reverify_until_date = reverify_until_date
        chk.ineligible_until_date = ineligible_until_date
        chk.readiness_visit_date = readiness_visit_date
        chk.is_second_verification_visit = is_second_visit
        # تعبئة أسماء أعضاء لجنة التحقق تلقائياً من اللجنة المشكّلة من رئيس المجلس إن لم تُكتب يدوياً
        rc_obj = getattr(application, 'readiness_verification_committee', None)
        if not committee_chair_name and rc_obj and rc_obj.chair_user_id:
            committee_chair_name = rc_obj.chair_user.get_full_name() or rc_obj.chair_user.username
        if not committee_members and rc_obj:
            committee_members = [
                {'name': rc_obj.chair_user.get_full_name() or rc_obj.chair_user.username, 'role': 'رئيس لجنة التحقق'}
            ] + [
                {'name': m.get_full_name() or m.username, 'role': 'عضو لجنة التحقق'}
                for m in rc_obj.members.all() if m.id != rc_obj.chair_user_id
            ]
        chk.committee_chair_name = committee_chair_name
        chk.committee_members_list = committee_members
        chk.ssr_progress_stage = ssr_stage
        chk.basic_info_snapshot = basic_info
        chk.legal_status_checklist = legal_checklist
        chk.legal_status_notes = legal_notes
        chk.ssr_readiness_18_items = ssr_18_checklist
        chk.ssr_readiness_18_notes = ssr_18_notes
        chk.foundational_attachments_check = foundational_check
        chk.foundational_attachments_notes = foundational_notes
        chk.indicator_checks = indicator_checks
        chk.evidence_checks = evidence_checks
        chk.save()

        # احتساب وحفظ الخلاصة الرقمية والمقارنة تلقائياً
        ws_ctx = build_readiness_workspace_context(application, readiness_check=chk)
        chk.computed_readiness_summary = ws_ctx['summary']
        chk.save(update_fields=['computed_readiness_summary', 'updated_at'])

        if not finalize:
            record_audit_log(
                user=user,
                action='INITIAL_READINESS_DRAFT_SAVED',
                target_model='InitialReadinessCheck',
                target_id=chk.pk,
                details=(
                    f"حفظ مسودة الفحص الأولي للجاهزية ({application.application_number}) دفعة واحدة: "
                    f"مؤشرات مفحوصة ({ws_ctx['summary']['checked_ind']}/{ws_ctx['summary']['total_ind']}) | "
                    f"شواهد مرجعية مفحوصة ({ws_ctx['summary']['checked_ev']}/{ws_ctx['summary']['total_ev']}) | "
                    f"نسبة الجاهزية التجميعية: {ws_ctx['summary']['composite_pct']}%."
                ),
                request=request,
            )
            return chk, None

        # === FINALIZE: رفع توصية لجنة التحقق إلى رئيس المجلس للاعتماد النهائي (دليل 2022م ص58) ===
        chk.chairman_approval_status = 'PENDING'
        chk.save(update_fields=['chairman_approval_status', 'updated_at'])

        if readiness_visit_date:
            from apps.site_visits.models import AccreditationVisitRecord
            v_seq = AccreditationVisitRecord.objects.count() + 1
            members_str = ', '.join(f"{m['name']} ({m['role']})" for m in committee_members)
            AccreditationVisitRecord.objects.create(
                visit_code=f"VIS-VER-{application.pk}-{v_seq:03d}",
                application=application,
                institution=application.institution,
                visit_type=AccreditationVisitRecord.OfficialVisitType.VERIFICATION_TEAM,
                status=AccreditationVisitRecord.RecordStatus.COMPLETED,
                start_date=readiness_visit_date,
                end_date=readiness_visit_date,
                visit_location=(
                    f"{application.institution.name}"
                    + (f" — {application.college.name}" if application.college_id else "")
                ),
                objectives_and_scope=(
                    f"زيارة لجنة التحقق الميداني من الجاهزية {'(المرة الثانية) ' if is_second_visit else ''}"
                    f"— أعضاء اللجنة: {members_str or (user.get_full_name() or user.username)}"
                ),
                findings_report=report_summary,
                recommendations=deficiency_notes,
                ordered_by=user,
            )

        WorkflowEngine.execute_transition(
            application=application,
            target_status=ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL,
            user=user,
            reason=(
                f"رفع توصية لجنة التحقق من الجاهزية ({chk.get_result_display()}) إلى رئيس المجلس للاعتماد النهائي "
                f"(نسبة الجاهزية: {ws_ctx['summary']['composite_pct']}% — دليل 2022م ص58)"
            ),
            request=request,
        )

        for ch in get_council_chairman_users():
            send_notification(
                user=ch,
                title=f"توصية لجنة التحقق من الجاهزية بانتظار اعتماد رئيس المجلس — {application.application_number}",
                message=(
                    f"رفعت لجنة التحقق من الجاهزية تقريرها الرسمي لجامعة ({application.institution.name}) "
                    f"بنسبة جاهزية ({ws_ctx['summary']['composite_pct']}%) مع التوصية بـ ({chk.get_result_display()}). "
                    f"يرجى الاطلاع واعتماد القرار النهائي (السير للمرحلة ت / التأجيل / عدم الأهلية عام كامل)."
                ),
                url=f"/accreditation/{application.pk}/phase3/",
            )

        record_audit_log(
            user=user,
            action='INITIAL_READINESS_CHECK_ISSUED',
            target_model='InitialReadinessCheck',
            target_id=chk.pk,
            details=(
                f"رفع تقرير وتوصية لجنة التحقق من الجاهزية ({application.application_number}) إلى رئيس المجلس: "
                f"{chk.get_result_display()} | نسبة الجاهزية: {ws_ctx['summary']['composite_pct']}% | "
                f"شواهد مفحوصة: {ws_ctx['summary']['checked_ev']}/{ws_ctx['summary']['total_ev']}."
            ),
            request=request,
        )
    return chk, None
