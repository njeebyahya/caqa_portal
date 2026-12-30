"""
محرك الحساب الموزون الرسمي لأدلة مجلس الاعتماد الأكاديمي اليمني (CAQA):
- يدعم أوزان المعايير الرئيسة ودرجات المؤشرات الدقيقة (max_score) لكل من:
  * دليل الاعتماد المؤسسي (مارس 2022م — 9 معايير / 155 مؤشراً)
  * دليل الاعتماد البرامجي (يناير 2021م — 8 معايير / 135 مؤشراً)
  * معايير الطب البشري WFME-Y (إصدار 2022م — 8 معايير)
- يطبّق قاعدة إعادة التوزيع الرسمية للمعيار السادس البرامجي (مرافق ومنشآت البرنامج):
  1) عند عدم انطباق المعايير التخصصية (6-4 هندسة، 6-9 زراعة، 6-10 طب) تُضاف (+10) درجات لقاعات التدريس (6-2).
  2) إذا كان البرنامج نظرياً بلا مختبرات (has_labs=False) تُستبعد (6-3) ويُعاد توزيع درجاتها (25) نسبياً على بقية المعايير الفرعية النشطة.
- يربط النتيجة الإجمالية الموزونة تلقائياً بسلم دليل أبريل 2022م الموحّد (85/70/55/40% — مدد 7/7/4/2 سنوات).
"""
from decimal import Decimal, ROUND_HALF_UP

from apps.decisions.tier_utils import classify_score_to_official_tier
from apps.standards.models import AcademicSector, AccreditationTrackType, RubricEvaluationLevel


RUBRIC_RATIO_MAP = {
    RubricEvaluationLevel.NOT_MET: Decimal('0.00'),
    RubricEvaluationLevel.PARTIALLY_MET: Decimal('0.40'),
    RubricEvaluationLevel.SUBSTANTIALLY_MET: Decimal('0.75'),
    RubricEvaluationLevel.FULLY_MET: Decimal('1.00'),
}


def _q2(val):
    return Decimal(val).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)


def verbal_judgment_for_pct(pct):
    pct = Decimal(pct)
    if pct >= Decimal('70.00'):
        return 'MET', 'مستوفٍ'
    if pct >= Decimal('40.00'):
        return 'PARTIALLY_MET', 'مستوفٍ جزئياً'
    return 'NOT_MET', 'غير مستوفٍ'


def get_effective_indicator_max_scores(category, academic_sector=AcademicSector.GENERAL, has_labs=True):
    """
    يُرجع قاموس {indicator.id: effective_max_score (Decimal)} للمؤشرات المطبَّقة فعلياً داخل المعيار الرئيسي،
    مع تطبيق قواعد إعادة التوزيع الرسمية للمعيار السادس البرامجي (PROG-2021-06).
    """
    indicators = list(category.indicators.all().order_by('order', 'code'))
    if not indicators:
        return {}

    is_prog_std6 = (category.code == 'PROG-2021-06')
    active = []
    sector_sub_matched = False
    sector_special_subs = {'4-6', '9-6', '10-6'}

    for ind in indicators:
        if is_prog_std6 and ind.sub_standard_code in sector_special_subs:
            if academic_sector and ind.applicable_sector == academic_sector:
                active.append(ind)
                sector_sub_matched = True
            continue
        if is_prog_std6 and not has_labs and ind.sub_standard_code == '3-6':
            continue
        active.append(ind)

    eff = {ind.id: Decimal(ind.max_score or Decimal('0.00')) for ind in active}

    if is_prog_std6:
        # القاعدة الرسمية 1: عند عدم وجود 4-6 / 9-6 / 10-6 تُضاف (+10) درجات إلى قاعات التدريس (2-6) بالتناسب
        if not sector_sub_matched:
            cls_inds = [ind for ind in active if ind.sub_standard_code == '2-6']
            cls_total = sum((eff[i.id] for i in cls_inds), Decimal('0.00'))
            if cls_total > Decimal('0.00'):
                bonus_left = Decimal('10.00')
                for idx, ci in enumerate(cls_inds):
                    if idx == len(cls_inds) - 1:
                        add = bonus_left
                    else:
                        add = _q2(Decimal('10.00') * eff[ci.id] / cls_total)
                        bonus_left -= add
                    eff[ci.id] = _q2(eff[ci.id] + add)

        # القاعدة الرسمية 2: عند غياب المختبرات (has_labs=False) يُعاد توزيع 25 درجة نسبياً للوصول إلى 100
        if not has_labs:
            cur_total = sum(eff.values(), Decimal('0.00'))
            if cur_total > Decimal('0.00') and cur_total != Decimal('100.00'):
                target = Decimal('100.00')
                running = Decimal('0.00')
                ids = list(eff.keys())
                for idx, iid in enumerate(ids):
                    if idx == len(ids) - 1:
                        eff[iid] = _q2(target - running)
                    else:
                        scaled = _q2(eff[iid] * target / cur_total)
                        eff[iid] = scaled
                        running += scaled

    return eff


def compute_application_weighted_scores(application, has_labs=True):
    """
    يحسب جدول النتائج الموزون الرسمي الكامل لطلب الاعتماد:
    - لكل معيار رئيسي:
      * raw_awarded: مجموع درجات المؤشرات المحققة (متوسط المحكّمين عند وجود أكثر من محكّم)
      * raw_max: مجموع الدرجات النهائية الفعالة للمؤشرات المطبَّقة
      * category_score_100: النسبة المئوية لتحقق المعيار (0–100)
      * weighted_score: الدرجة الفعلية الموزونة = category_score_100 × (weight_percentage / 100)
      * verbal_code / verbal_label: (مستوفٍ / مستوفٍ جزئياً / غير مستوفٍ)
      * sub_standards: تفصيل الدرجة المحققة والعظمى لكل معيار فرعي
    - الإجمالي الكلي:
      * grand_weighted_score (من 100)
      * tier_code / decision_type / validity_years (وفق دليل أبريل 2022م الموحّد)
    """
    version = application.standard_version
    if not version:
        return {
            'categories': [],
            'grand_weighted_score': Decimal('0.00'),
            'evaluated_indicators_count': 0,
            'total_applicable_indicators': 0,
            'tier_code': '',
            'decision_type': 'DENIED',
            'validity_years': 0,
        }

    academic_sector = AcademicSector.GENERAL
    prog_obj = getattr(application, 'program', None)
    if prog_obj is not None and getattr(prog_obj, 'academic_sector', None):
        academic_sector = prog_obj.academic_sector
    elif application.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
        academic_sector = AcademicSector.MEDICAL_HEALTH

    # تجميع تقييمات المحكّمين لكل مؤشر
    from apps.accreditation.models import IndicatorEvaluationScore
    scores_by_ind = {}
    for sc in IndicatorEvaluationScore.objects.filter(application=application).select_related('indicator'):
        scores_by_ind.setdefault(sc.indicator_id, []).append(sc)

    categories_out = []
    grand_weighted = Decimal('0.00')
    total_applicable = 0
    total_evaluated = 0

    categories = version.categories.filter(is_active=True).prefetch_related('indicators').order_by('order', 'code')
    for cat in categories:
        eff_map = get_effective_indicator_max_scores(cat, academic_sector=academic_sector, has_labs=has_labs)
        active_inds = [ind for ind in cat.indicators.all().order_by('order', 'code') if ind.id in eff_map]

        cat_max = sum(eff_map.values(), Decimal('0.00'))
        cat_awarded = Decimal('0.00')
        cat_eval_count = 0

        sub_map = {}
        for ind in active_inds:
            total_applicable += 1
            ind_max = eff_map[ind.id]
            sc_list = scores_by_ind.get(ind.id, [])
            ind_awarded = Decimal('0.00')
            if sc_list:
                total_evaluated += 1
                cat_eval_count += 1
                vals = []
                for sc in sc_list:
                    if getattr(sc, 'awarded_score', None) is not None:
                        val = min(Decimal(sc.awarded_score), ind_max)
                    else:
                        ratio = RUBRIC_RATIO_MAP.get(sc.score_level, Decimal('0.00'))
                        val = _q2(ind_max * ratio)
                    vals.append(val)
                ind_awarded = _q2(sum(vals, Decimal('0.00')) / Decimal(len(vals)))
            cat_awarded += ind_awarded

            sub_key = ind.sub_standard_code or 'عام'
            if sub_key not in sub_map:
                sub_map[sub_key] = {
                    'sub_code': sub_key,
                    'sub_title': ind.sub_standard_title or cat.title,
                    'awarded': Decimal('0.00'),
                    'max_score': Decimal('0.00'),
                    'indicators_count': 0,
                }
            sub_map[sub_key]['awarded'] = _q2(sub_map[sub_key]['awarded'] + ind_awarded)
            sub_map[sub_key]['max_score'] = _q2(sub_map[sub_key]['max_score'] + ind_max)
            sub_map[sub_key]['indicators_count'] += 1

        cat_pct = _q2((cat_awarded / cat_max) * Decimal('100.00')) if cat_max > Decimal('0.00') else Decimal('0.00')
        weighted = _q2(cat_pct * Decimal(cat.weight_percentage) / Decimal('100.00'))
        grand_weighted = _q2(grand_weighted + weighted)
        v_code, v_label = verbal_judgment_for_pct(cat_pct)

        categories_out.append({
            'category': cat,
            'code': cat.code,
            'title': cat.title,
            'weight_percentage': Decimal(cat.weight_percentage),
            'raw_awarded': _q2(cat_awarded),
            'raw_max': _q2(cat_max),
            'category_score_100': cat_pct,
            'weighted_score': weighted,
            'verbal_code': v_code,
            'verbal_label': v_label,
            'evaluated_count': cat_eval_count,
            'applicable_count': len(active_inds),
            'sub_standards': list(sub_map.values()),
        })

    tier_code, decision_type, validity_years = classify_score_to_official_tier(float(grand_weighted))
    return {
        'categories': categories_out,
        'grand_weighted_score': grand_weighted,
        'evaluated_indicators_count': total_evaluated,
        'total_applicable_indicators': total_applicable,
        'tier_code': tier_code,
        'decision_type': decision_type,
        'validity_years': validity_years,
        'academic_sector': academic_sector,
        'has_labs': has_labs,
    }
