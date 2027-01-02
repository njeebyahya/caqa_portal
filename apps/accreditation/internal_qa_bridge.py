"""
جسر التكامل الآلي بين أدوات نظام ضمان الجودة الداخلي للجامعات ودورة الاعتماد الأكاديمي
=====================================================================================
يربط مخرجات مركز التطوير وضمان الجودة الجامعي (apps.institutions):
  1. ملف مركز ضمان الجودة والوحدات الـ 5 الإلزامية (القرار الوزاري 16/2020 — دليل أبريل 2022 ص31).
  2. مصفوفة نواتج التعلم المستهدفة للبرامج (PILOs — المجالات الأربعة — ص41).
  3. جدول خطة التحسين الذاتية الرسمي ذي الأعمدة السبعة (ص51).

بدورة الاعتماد الأكاديمي (apps.accreditation) في جميع محطاتها:
  - ما قبل تقديم الطلب (/accreditation/create/) — مؤشر الجاهزية الداخلية.
  - المرحلة الثانية (التقييم الذاتي) — بطاقة مخرجات الجودة الداخلية + زر اعتمادها كشواهد رسمية بضغطة زر.
  - المرحلة الثالثة (فحص الجاهزية 2024م) — مرجع حي لمدير عام الاعتماد ولجنة التحقق الميدانية.
  - المرحلتان الرابعة والخامسة (المراجعة المكتبية والزيارة الميدانية) — مرجع حي لفريق التقييم الخارجي.
  - المرحلة السادسة (الملف الجامع والقرار النهائي) — بطاقة جاهزية ضمن الملف الجامع لمجلس الإدارة.
"""
from django.db import transaction
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import record_audit_log
from apps.institutions.models import (
    College,
    CollegeQAUnitProfile,
    InstitutionQACenterProfile,
    ProgramLearningOutcome,
    InternalImprovementPlanItem,
)
from apps.standards.models import AccreditationTrackType, StandardRequiredEvidence
from .models import SelfStudyEvidenceChecklistItem


def build_internal_qa_snapshot(institution, program=None, application=None):
    """
    يبني لقطة حية (Snapshot) لمخرجات نظام ضمان الجودة الداخلي للمؤسسة (والبرنامج إن وُجد)
    لعرضها تلقائياً في تقديم الطلب والمراحل 2 و3 و4–5 و6.
    """
    if institution is None:
        return None

    qa_profile = InstitutionQACenterProfile.objects.filter(institution=institution).first()
    if qa_profile is None:
        # إنشاء ملف افتراضي في الذاكرة للعرض فقط دون تلويث قاعدة البيانات أثناء القراءة
        qa_profile = InstitutionQACenterProfile(
            institution=institution,
            unit_academic_accreditation_active=False,
            unit_training_development_active=False,
            unit_measurement_evaluation_active=False,
            unit_studies_research_active=False,
            unit_info_systems_db_active=False,
        )
        profile_saved = False
    else:
        profile_saved = True

    pilos_all_qs = ProgramLearningOutcome.objects.filter(
        program__college__institution=institution
    ).select_related('program__college')
    if program is not None:
        pilos_scoped_qs = pilos_all_qs.filter(program=program)
    else:
        pilos_scoped_qs = pilos_all_qs

    pilos_list = list(pilos_scoped_qs[:12])
    pilos_count = pilos_scoped_qs.count()
    pilos_institution_total = pilos_all_qs.count()

    # توزيع نواتج التعلم على المجالات الـ 4 الرسمية (ص41)
    pilo_domain_counts = {
        code: pilos_scoped_qs.filter(domain=code).count()
        for code, _ in ProgramLearningOutcome.OutcomeDomain.choices
    }

    imp_all_qs = InternalImprovementPlanItem.objects.filter(
        institution=institution
    ).select_related('program')
    if program is not None:
        # في الاعتماد البرامجي نعرض بنود البرنامج أولاً ثم البنود المؤسسية العامة الداعمة
        from django.db.models import Q
        imp_scoped_qs = imp_all_qs.filter(Q(program=program) | Q(program__isnull=True))
    else:
        imp_scoped_qs = imp_all_qs

    improvement_list = list(imp_scoped_qs[:10])
    improvement_count = imp_scoped_qs.count()
    improvement_completed = imp_scoped_qs.filter(
        status=InternalImprovementPlanItem.ItemStatus.COMPLETED
    ).count()
    improvement_in_progress = imp_scoped_qs.filter(
        status=InternalImprovementPlanItem.ItemStatus.IN_PROGRESS
    ).count()

    # احتساب مؤشر الجاهزية الداخلية (0–100%):
    # - 40%: تفعيل الوحدات الـ 5 (30%) + توثيق قرار الإنشاء ومدير المركز (10%)
    # - 30%: توثيق مصفوفة نواتج التعلم PILOs (ص41)
    # - 30%: وجود بنود في خطة التحسين الذاتية ذات الأعمدة السبعة (ص51)
    units_score = int(round((qa_profile.active_units_count / 5) * 30)) if profile_saved else 0
    decree_score = 5 if (profile_saved and (qa_profile.establishment_decree_number or '').strip()) else 0
    director_score = 5 if (profile_saved and (qa_profile.director_name or '').strip()) else 0
    center_score = units_score + decree_score + director_score  # max 40

    if pilos_count >= 4:
        pilo_score = 30
    elif pilos_count >= 1:
        pilo_score = 15 + min(15, pilos_count * 4)
    else:
        pilo_score = 0

    if improvement_count >= 3:
        imp_score = 30
    elif improvement_count >= 1:
        imp_score = 15 + min(15, improvement_count * 5)
    else:
        imp_score = 0

    readiness_score_pct = min(100, center_score + pilo_score + imp_score)

    if readiness_score_pct >= 80:
        readiness_level = 'READY'
        readiness_label = 'جاهزية داخلية عالية — مخرجات الجودة الداخلية مكتملة ومؤهلة للاعتماد'
        readiness_badge_class = 'bg-success'
    elif readiness_score_pct >= 40:
        readiness_level = 'PARTIAL'
        readiness_label = 'جاهزية داخلية جزئية — يُنصح باستكمال بقية أدوات الجودة الداخلية'
        readiness_badge_class = 'bg-warning text-dark'
    else:
        readiness_level = 'LOW'
        readiness_label = 'أدوات الجودة الداخلية غير مستوفاة بعد — يُوصى بتجهيزها في مركز الجودة'
        readiness_badge_class = 'bg-danger'

    # عدد الشواهد المزامنة مسبقاً لهذا الطلب (إن وُجد)
    synced_checklist_count = 0
    if application is not None:
        synced_checklist_count = SelfStudyEvidenceChecklistItem.objects.filter(
            application=application,
            availability=SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE,
            university_notes__icontains='[مزامنة آلية — مركز الجودة الداخلي]',
        ).count()

    has_any_syncable_data = bool(
        (profile_saved and (qa_profile.active_units_count > 0 or qa_profile.establishment_decree_number or qa_profile.director_name))
        or pilos_count > 0
        or improvement_count > 0
    )

    # Scope-aware College QA Unit awareness (معيار 8-2 / 9-1)
    scoped_college = None
    if program is not None:
        scoped_college = getattr(program, 'college', None)
    elif application is not None and getattr(application, 'college_id', None):
        scoped_college = application.college

    college_unit_profile = (
        CollegeQAUnitProfile.objects.filter(college=scoped_college).first()
        if scoped_college is not None else None
    )
    total_colleges_count = College.objects.filter(institution=institution).count()
    approved_college_units_count = CollegeQAUnitProfile.objects.filter(
        college__institution=institution,
        center_review_status=CollegeQAUnitProfile.CenterReviewStatus.APPROVED_BY_CENTER,
    ).count()

    if scoped_college is not None and program is None:
        # اعتماد مؤسسي على مستوى كلية مستقلة
        pilos_scoped_qs = pilos_all_qs.filter(program__college=scoped_college)
        pilos_list = list(pilos_scoped_qs[:12])
        pilos_count = pilos_scoped_qs.count()
        pilo_domain_counts = {
            code: pilos_scoped_qs.filter(domain=code).count()
            for code, _ in ProgramLearningOutcome.OutcomeDomain.choices
        }
        from django.db.models import Q as _Q
        imp_scoped_qs = imp_all_qs.filter(
            _Q(college=scoped_college) | _Q(program__college=scoped_college) | _Q(scope_level=InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL)
        )
        improvement_list = list(imp_scoped_qs[:10])
        improvement_count = imp_scoped_qs.count()
        improvement_completed = imp_scoped_qs.filter(status=InternalImprovementPlanItem.ItemStatus.COMPLETED).count()
        improvement_in_progress = imp_scoped_qs.filter(status=InternalImprovementPlanItem.ItemStatus.IN_PROGRESS).count()

    target_hub_url = (
        reverse('institutions:college_internal_qa_hub', args=[institution.pk, scoped_college.pk])
        if scoped_college is not None
        else reverse('institutions:internal_qa_hub', args=[institution.pk])
    )

    return {
        'institution': institution,
        'college': scoped_college,
        'program': program,
        'profile_saved': profile_saved,
        'qa_profile': qa_profile,
        'college_unit_profile': college_unit_profile,
        'total_colleges_count': total_colleges_count,
        'approved_college_units_count': approved_college_units_count,
        'units_list': qa_profile.units_list,
        'active_units_count': qa_profile.active_units_count if profile_saved else 0,
        'units_compliance_pct': qa_profile.compliance_percent if profile_saved else 0,
        'pilos': pilos_list,
        'pilos_count': pilos_count,
        'pilos_institution_total': pilos_institution_total,
        'pilo_domain_counts': pilo_domain_counts,
        'improvement_items': improvement_list,
        'improvement_count': improvement_count,
        'improvement_completed': improvement_completed,
        'improvement_in_progress': improvement_in_progress,
        'readiness_score_pct': readiness_score_pct,
        'readiness_level': readiness_level,
        'readiness_label': readiness_label,
        'readiness_badge_class': readiness_badge_class,
        'has_any_syncable_data': has_any_syncable_data,
        'synced_checklist_count': synced_checklist_count,
        'hub_url': target_hub_url,
        'university_hub_url': reverse('institutions:internal_qa_hub', args=[institution.pk]),
    }


def sync_internal_qa_to_application_evidences(application, user, request=None):
    """
    زر الاعتماد السريع (المرحلة الثانية):
    يقوم تلقائياً بسحب مخرجات أدوات الجودة الداخلية للجامعة (مركز الجودة والوحدات الـ 5 +
    مصفوفة PILOs ص41 + خطة التحسين الـ 7 أعمدة ص51) واعتمادها كشواهد متوفرة وموثّقة
    داخل قائمة تحقق الشواهد المرجعية الرسمية للطلب (SelfStudyEvidenceChecklistItem).
    """
    snapshot = build_internal_qa_snapshot(
        application.institution,
        program=application.program,
        application=application,
    )
    if not snapshot or not snapshot['has_any_syncable_data']:
        return {
            'synced_count': 0,
            'synced_codes': [],
            'message': 'لا توجد بيانات مدخلة في مركز أدوات الجودة الداخلية لمزامنتها بعد.',
        }

    qa = snapshot['qa_profile']
    profile_saved = snapshot['profile_saved']
    pilos_count = snapshot['pilos_count']
    imp_count = snapshot['improvement_count']
    hub_url = snapshot['hub_url']
    today_str = timezone.localdate().isoformat()

    is_institutional = (application.track == AccreditationTrackType.INSTITUTIONAL)

    # خريطة الأكواد الرسمية في قائمة الشواهد المرجعية -> نص التوثيق المرجعي المربوط
    code_notes_map = {}

    if is_institutional:
        if profile_saved and (qa.establishment_decree_number or '').strip():
            code_notes_map['ATT-270'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] قرار إنشاء {qa.center_name} "
                f"رقم ({qa.establishment_decree_number}) — مرجع السجل: {hub_url} ({today_str})"
            )
        if profile_saved and qa.active_units_count >= 1:
            code_notes_map['ATT-272'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] الهيكل التنظيمي للوحدات الـ 5 وفق قرار 16/2020 "
                f"(مفعّل {qa.active_units_count}/5 — {qa.compliance_percent}%) — {hub_url}"
            )
        if profile_saved and (qa.director_name or '').strip():
            code_notes_map['ATT-273'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] عميد/مدير المركز الموثّق: {qa.director_name} — {hub_url}"
            )
        if profile_saved and qa.named_heads_count >= 1:
            code_notes_map['ATT-277'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] رؤساء وحدات مركز الجودة الموثّقون "
                f"({qa.named_heads_count}/5 وحدات مسماة) — {hub_url}"
            )
        if profile_saved and qa.active_units_count == 5:
            code_notes_map['ATT-274'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] منظومة ضمان جودة داخلية مكتملة الوحدات الـ 5 (100%) — {hub_url}"
            )
        if pilos_count >= 1:
            pilo_note = (
                f"[مزامنة آلية — مركز الجودة الداخلي] مصفوفة نواتج التعلم المستهدفة للبرامج (PILOs — ص41): "
                f"موثّق ({pilos_count}) ناتج تعلم مع استراتيجيات التدريس والتقويم والمقررات — {hub_url}"
            )
            for c in ('ATT-084', 'ATT-086', 'ATT-088', 'ATT-285', 'ATT-286'):
                code_notes_map[c] = pilo_note
        if imp_count >= 1:
            imp_note = (
                f"[مزامنة آلية — مركز الجودة الداخلي] جدول خطة التحسين الذاتية الرسمي ذو الأعمدة الـ 7 (ص51): "
                f"موثّق ({imp_count}) بند تحسين مزمن بالمؤشرات والجهات المسؤولة والموارد — {hub_url}"
            )
            for c in ('ATT-295', 'ATT-297', 'ATT-217'):
                code_notes_map[c] = imp_note
    else:
        # المسار البرامجي أو الطبي البرامجي
        if profile_saved and (qa.establishment_decree_number or '').strip():
            code_notes_map['PEV-1-8-01'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] قرار إنشاء {qa.center_name} "
                f"رقم ({qa.establishment_decree_number}) — {hub_url} ({today_str})"
            )
        if profile_saved and qa.active_units_count >= 1:
            code_notes_map['PEV-1-8-03'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] الهيكل التنظيمي للوحدات الـ 5 وفق قرار 16/2020 "
                f"(مفعّل {qa.active_units_count}/5 — {qa.compliance_percent}%) — {hub_url}"
            )
        if profile_saved and (qa.director_name or '').strip():
            code_notes_map['PEV-1-8-04'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] عميد/مدير المركز الموثّق: {qa.director_name} — {hub_url}"
            )
        if profile_saved and qa.named_heads_count >= 1:
            code_notes_map['PEV-1-8-05'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] قائمة كادر ورؤساء وحدات المركز الموثّقة "
                f"({qa.named_heads_count}/5 وحدات مسماة) — {hub_url}"
            )
        if pilos_count >= 1:
            code_notes_map['PEV-2-8-02'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] مصفوفة نواتج التعلم للبرنامج (PILOs — ص41): "
                f"موثّق ({pilos_count}) ناتج تعلم مع أساليب القياس والتقويم والمقررات — {hub_url}"
            )
        if imp_count >= 1:
            code_notes_map['PEV-5-8-03'] = (
                f"[مزامنة آلية — مركز الجودة الداخلي] الخطة التنفيذية المزمنة لتحسين البرنامج (7 أعمدة — ص51): "
                f"موثّق ({imp_count}) بند تحسين بالفترات والمؤشرات والموارد — {hub_url}"
            )

    if not code_notes_map:
        return {
            'synced_count': 0,
            'synced_codes': [],
            'message': 'لم تتطابق البيانات المدخلة مع شواهد مرجعية قابلة للمزامنة بعد.',
        }

    # نطابق فقط مع الشواهد التابعة لنفس نسخة/معايير الطلب
    applicable_cats = application.get_applicable_categories()
    matched_req_evidences = StandardRequiredEvidence.objects.filter(
        category__in=applicable_cats,
        code__in=list(code_notes_map.keys()),
        is_active=True,
    )

    synced_codes = []
    with transaction.atomic():
        for rev in matched_req_evidences:
            note_text = code_notes_map[rev.code]
            SelfStudyEvidenceChecklistItem.objects.update_or_create(
                application=application,
                required_evidence=rev,
                defaults={
                    'availability': SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE,
                    'university_notes': note_text,
                },
            )
            synced_codes.append(rev.code)

        if synced_codes:
            record_audit_log(
                user=user,
                action='INTERNAL_QA_EVIDENCES_SYNCED',
                target_model='AccreditationApplication',
                target_id=application.pk,
                details=(
                    f"اعتماد وإدراج مخرجات نظام الجودة الداخلي تلقائياً كشواهد رسمية في الطلب "
                    f"({application.application_number}): {len(synced_codes)} شاهد ({', '.join(synced_codes)})."
                ),
                request=request,
            )

    return {
        'synced_count': len(synced_codes),
        'synced_codes': synced_codes,
        'message': (
            f"تم اعتماد وإدراج ({len(synced_codes)}) شاهداً رسمياً تلقائياً من مخرجات نظام ضمان الجودة الداخلي "
            f"في قائمة الشواهد المرجعية للطلب ({', '.join(synced_codes)})."
            if synced_codes
            else "لم تُوجد شواهد مرجعية مطابقة في نسخة المعايير الحالية لهذا الطلب."
        ),
    }
