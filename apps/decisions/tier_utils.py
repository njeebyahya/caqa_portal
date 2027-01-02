"""
Single source of truth for Official CAQA Yemen Accreditation Tiers
(دليل نظام الجودة والاعتماد الأكاديمي — أبريل 2022م — ص 55، 62–63):
  - DIAMOND (ماسي — اعتماد كامل ≥85% — 7 سنوات)
  - GOLD    (ذهبي — اعتماد كامل 70% إلى <85% — 7 سنوات)
  - SILVER  (فضي — اعتماد مشروط 55% إلى <70% — 4 سنوات)
  - BRONZE  (برونزي — اعتماد مشروط 40% إلى <55% — سنتان)
  - GOOD    (جيد — محفوظ للتوافق العكسي مع السجلات السابقة)
  - DENIED  (رفض <40% — إحالة للوزير + حظر إعادة التقدم عاماً كاملاً)

Provides consistent Arabic labels, official validity durations, percentage bands,
hex palettes, RGB tuples (for FPDF), SVG seal gradient stops, and FontAwesome icons across:
  1. Council Session Tiered Voting UI & Results Report
  2. Official HTML Certificate & Dynamic SVG Council Seal
  3. Official A4 Landscape PDF Certificate Export
  4. Public QR Verification & National Accreditation Registry
"""

TIER_PALETTES = {
    'DIAMOND': {
        'code': 'DIAMOND',
        'label': 'اعتماد ماسي (كامل)',
        'full_title': 'شهادة الاعتماد الأكاديمي الكامل — الدرجة الماسية',
        'short_label': 'ماسي',
        'seal_ribbon': 'اعتماد ماسي',
        'seal_sub_en': '• DIAMOND TIER EXCELLENCE • CAQA YEMEN •',
        'icon': 'fa-gem',
        'validity_years': 7,
        'decision_type': 'FULL_ACCREDITATION',
        'score_band_label': '85% فما فوق',
        'primary_hex': '#0284C7',
        'accent_hex': '#38BDF8',
        'light_bg_hex': '#F0F9FF',
        'dark_hex': '#0C4A6E',
        'text_hex': '#075985',
        'badge_style': 'background: linear-gradient(135deg, #0369a1 0%, #38bdf8 55%, #0284c7 100%); color: #ffffff;',
        'progress_bg': '#0284C7',
        'border_rgb': (2, 132, 199),
        'inner_border_rgb': (56, 189, 248),
        'title_rgb': (7, 89, 133),
        'seal_outer_stops': ('#E0F2FE', '#38BDF8', '#0284C7', '#0C4A6E'),
        'seal_inner_stops': ('#082F49', '#0C4A6E', '#020617'),
        'seal_text_color': '#F0F9FF',
        'seal_ribbon_text_color': '#082F49',
        'ar_tier_adj': 'الماسي',
        'en_tier_adj': 'Diamond',
        'cert_left_bar_hex': '#0A3D7C',
        'cert_left_bar_rgb': (10, 61, 124),
        'cert_right_bar_hex': '#0EA5E9',
        'cert_right_bar_rgb': (14, 165, 233),
        'cert_ar_title_hex': '#0B4A8C',
        'cert_en_title_hex': '#0284C7',
        'cert_ar_highlight_hex': '#0B4A8C',
        'cert_en_highlight_hex': '#0284C7',
        'cert_paper_bg_hex': '#F2F9FF',
        'cert_ribbon_hex': '#BAE6FD',
        'plaque_accent_hex': '#38BDF8',
        'plaque_accent_dark_hex': '#0369A1',
        'plaque_ribbon_grad': 'linear-gradient(180deg, #e0f2fe 0%, #38bdf8 45%, #0284c7 100%)',
        'plaque_plate_grad': 'linear-gradient(135deg, #bae6fd 0%, #e0f2fe 35%, #7dd3fc 70%, #38bdf8 100%)',
    },
    'GOLD': {
        'code': 'GOLD',
        'label': 'اعتماد ذهبي (كامل)',
        'full_title': 'شهادة الاعتماد الأكاديمي الكامل — الدرجة الذهبية',
        'short_label': 'ذهبي',
        'seal_ribbon': 'اعتماد ذهبي',
        'seal_sub_en': '• GOLD TIER EXCELLENCE • CAQA YEMEN •',
        'icon': 'fa-crown',
        'validity_years': 7,
        'decision_type': 'FULL_ACCREDITATION',
        'score_band_label': '70% إلى أقل من 85%',
        'primary_hex': '#B8860B',
        'accent_hex': '#D4AF37',
        'light_bg_hex': '#FFFDF2',
        'dark_hex': '#6B4C03',
        'text_hex': '#7A5600',
        'badge_style': 'background: linear-gradient(135deg, #b8860b 0%, #eab308 55%, #ca8a04 100%); color: #1f1600;',
        'progress_bg': '#D4AF37',
        'border_rgb': (184, 134, 11),
        'inner_border_rgb': (218, 165, 32),
        'title_rgb': (146, 102, 4),
        'seal_outer_stops': ('#FFF7B2', '#E6B800', '#B8860B', '#6E4E03'),
        'seal_inner_stops': ('#5A3E02', '#3B2801', '#211600'),
        'seal_text_color': '#FFFDF2',
        'seal_ribbon_text_color': '#2B1D00',
        'ar_tier_adj': 'الذهبي',
        'en_tier_adj': 'Golden',
        'cert_left_bar_hex': '#0E56A8',
        'cert_left_bar_rgb': (14, 86, 168),
        'cert_right_bar_hex': '#E0B024',
        'cert_right_bar_rgb': (224, 176, 36),
        'cert_ar_title_hex': '#0D529E',
        'cert_en_title_hex': '#B48322',
        'cert_ar_highlight_hex': '#0D529E',
        'cert_en_highlight_hex': '#B48322',
        'cert_paper_bg_hex': '#F5F7FA',
        'cert_ribbon_hex': '#E2E8F0',
        'plaque_accent_hex': '#D4AF37',
        'plaque_accent_dark_hex': '#8C6A14',
        'plaque_ribbon_grad': 'linear-gradient(180deg, #f9e076 0%, #d4a62a 48%, #a67c14 100%)',
        'plaque_plate_grad': 'linear-gradient(135deg, #c69a28 0%, #f1d36b 35%, #d6a931 70%, #b3851a 100%)',
    },
    'SILVER': {
        'code': 'SILVER',
        'label': 'اعتماد فضي (مشروط)',
        'full_title': 'شهادة الاعتماد الأكاديمي المشروط — الدرجة الفضية',
        'short_label': 'فضي',
        'seal_ribbon': 'اعتماد فضي',
        'seal_sub_en': '• SILVER CONDITIONAL TIER • CAQA YEMEN •',
        'icon': 'fa-medal',
        'validity_years': 4,
        'decision_type': 'CONDITIONAL_ACCREDITATION',
        'score_band_label': '55% إلى أقل من 70%',
        'primary_hex': '#64748B',
        'accent_hex': '#94A3B8',
        'light_bg_hex': '#F8FAFC',
        'dark_hex': '#334155',
        'text_hex': '#334155',
        'badge_style': 'background: linear-gradient(135deg, #64748b 0%, #cbd5e1 55%, #94a3b8 100%); color: #0f172a;',
        'progress_bg': '#94A3B8',
        'border_rgb': (100, 116, 139),
        'inner_border_rgb': (148, 163, 184),
        'title_rgb': (51, 65, 85),
        'seal_outer_stops': ('#F8FAFC', '#CBD5E1', '#94A3B8', '#475569'),
        'seal_inner_stops': ('#334155', '#1E293B', '#0F172A'),
        'seal_text_color': '#FFFFFF',
        'seal_ribbon_text_color': '#0F172A',
        'ar_tier_adj': 'الفضي',
        'en_tier_adj': 'Silver',
        'cert_left_bar_hex': '#1E3A5F',
        'cert_left_bar_rgb': (30, 58, 95),
        'cert_right_bar_hex': '#94A3B8',
        'cert_right_bar_rgb': (148, 163, 184),
        'cert_ar_title_hex': '#1E3A5F',
        'cert_en_title_hex': '#64748B',
        'cert_ar_highlight_hex': '#1E3A5F',
        'cert_en_highlight_hex': '#475569',
        'cert_paper_bg_hex': '#F8FAFC',
        'cert_ribbon_hex': '#CBD5E1',
        'plaque_accent_hex': '#CBD5E1',
        'plaque_accent_dark_hex': '#64748B',
        'plaque_ribbon_grad': 'linear-gradient(180deg, #f8fafc 0%, #cbd5e1 48%, #64748b 100%)',
        'plaque_plate_grad': 'linear-gradient(135deg, #94a3b8 0%, #e2e8f0 38%, #cbd5e1 70%, #94a3b8 100%)',
    },
    'BRONZE': {
        'code': 'BRONZE',
        'label': 'اعتماد برونزي (مشروط)',
        'full_title': 'شهادة الاعتماد الأكاديمي المشروط — الدرجة البرونزية',
        'short_label': 'برونزي',
        'seal_ribbon': 'اعتماد برونزي',
        'seal_sub_en': '• BRONZE CONDITIONAL TIER • CAQA YEMEN •',
        'icon': 'fa-award',
        'validity_years': 2,
        'decision_type': 'CONDITIONAL_ACCREDITATION',
        'score_band_label': '40% إلى أقل من 55%',
        'primary_hex': '#9A5B1F',
        'accent_hex': '#CD7F32',
        'light_bg_hex': '#FDF8F3',
        'dark_hex': '#5C310C',
        'text_hex': '#7C3F12',
        'badge_style': 'background: linear-gradient(135deg, #8c4a14 0%, #cd7f32 55%, #b46924 100%); color: #ffffff;',
        'progress_bg': '#CD7F32',
        'border_rgb': (154, 91, 31),
        'inner_border_rgb': (205, 127, 50),
        'title_rgb': (124, 63, 18),
        'seal_outer_stops': ('#F6CFA6', '#CD7F32', '#9A5B1F', '#5C310C'),
        'seal_inner_stops': ('#4E2709', '#361A05', '#200E02'),
        'seal_text_color': '#FFF7ED',
        'seal_ribbon_text_color': '#2B1404',
        'ar_tier_adj': 'البرونزي',
        'en_tier_adj': 'Bronze',
        'cert_left_bar_hex': '#1E3A5F',
        'cert_left_bar_rgb': (30, 58, 95),
        'cert_right_bar_hex': '#C87A30',
        'cert_right_bar_rgb': (200, 122, 48),
        'cert_ar_title_hex': '#1E3A5F',
        'cert_en_title_hex': '#9A5218',
        'cert_ar_highlight_hex': '#7C3F12',
        'cert_en_highlight_hex': '#9A5218',
        'cert_paper_bg_hex': '#FDF9F4',
        'cert_ribbon_hex': '#F1D4B4',
        'plaque_accent_hex': '#CD7F32',
        'plaque_accent_dark_hex': '#6E3B10',
        'plaque_ribbon_grad': 'linear-gradient(180deg, #f6cfa6 0%, #cd7f32 48%, #7c3f12 100%)',
        'plaque_plate_grad': 'linear-gradient(135deg, #9a5b1f 0%, #e4b481 36%, #cd7f32 70%, #8c4a14 100%)',
    },
    'GOOD': {
        'code': 'GOOD',
        'label': 'اعتماد بدرجة جيد',
        'full_title': 'شهادة الاعتماد الأكاديمي — درجة جيد',
        'short_label': 'جيد',
        'seal_ribbon': 'مُعتمد — جيد',
        'seal_sub_en': '• GOOD ACCREDITED STANDARD • CAQA YEMEN •',
        'icon': 'fa-circle-check',
        'validity_years': 2,
        'decision_type': 'CONDITIONAL_ACCREDITATION',
        'score_band_label': 'توافق عكسي',
        'primary_hex': '#0B6848',
        'accent_hex': '#10B981',
        'light_bg_hex': '#F3FBF7',
        'dark_hex': '#064E3B',
        'text_hex': '#065F46',
        'badge_style': 'background: linear-gradient(135deg, #0b6848 0%, #10b981 55%, #059669 100%); color: #ffffff;',
        'progress_bg': '#10B981',
        'border_rgb': (11, 104, 72),
        'inner_border_rgb': (16, 185, 129),
        'title_rgb': (11, 104, 72),
        'seal_outer_stops': ('#A7F3D0', '#34D399', '#059669', '#065F46'),
        'seal_inner_stops': ('#0E3D2F', '#0B2B21', '#061A14'),
        'seal_text_color': '#FFFFFF',
        'seal_ribbon_text_color': '#052E1F',
        'ar_tier_adj': 'جيد',
        'en_tier_adj': 'Good',
        'cert_left_bar_hex': '#0B6848',
        'cert_left_bar_rgb': (11, 104, 72),
        'cert_right_bar_hex': '#D4AF37',
        'cert_right_bar_rgb': (212, 175, 55),
        'cert_ar_title_hex': '#0B6848',
        'cert_en_title_hex': '#A88220',
        'cert_ar_highlight_hex': '#0B6848',
        'cert_en_highlight_hex': '#A88220',
        'cert_paper_bg_hex': '#F4FBF7',
        'cert_ribbon_hex': '#D1FAE5',
        'plaque_accent_hex': '#D4AF37',
        'plaque_accent_dark_hex': '#0B6848',
        'plaque_ribbon_grad': 'linear-gradient(180deg, #a7f3d0 0%, #10b981 48%, #065f46 100%)',
        'plaque_plate_grad': 'linear-gradient(135deg, #c69a28 0%, #f1d36b 35%, #d6a931 70%, #b3851a 100%)',
    },
}

DEFAULT_STANDARD_PALETTE = {
    'code': '',
    'label': 'اعتماد أكاديمي وطني',
    'full_title': 'شهادة اعتماد أكاديمي رسمي',
    'short_label': 'معتمد',
    'seal_ribbon': 'مُعـتـمَـد',
    'seal_sub_en': '• CAQA YEMEN • QUALITY & ACCREDITATION •',
    'icon': 'fa-certificate',
    'validity_years': 7,
    'decision_type': 'FULL_ACCREDITATION',
    'score_band_label': '70% فما فوق',
    'primary_hex': '#0B6848',
    'accent_hex': '#C49A45',
    'light_bg_hex': '#FFFDF9',
    'dark_hex': '#064E3B',
    'text_hex': '#0B6848',
    'badge_style': 'background-color: #0b6848; color: #ffffff;',
    'progress_bg': '#0B6848',
    'border_rgb': (11, 104, 72),
    'inner_border_rgb': (196, 154, 69),
    'title_rgb': (11, 104, 72),
    'seal_outer_stops': ('#FDF498', '#D4AF37', '#B08316', '#73540B'),
    'seal_inner_stops': ('#0E3D2F', '#0B2B21', '#061A14'),
    'seal_text_color': '#FFFFFF',
    'seal_ribbon_text_color': '#0B2545',
    'ar_tier_adj': 'الذهبي',
    'en_tier_adj': 'Golden',
    'cert_left_bar_hex': '#0E56A8',
    'cert_left_bar_rgb': (14, 86, 168),
    'cert_right_bar_hex': '#E0B024',
    'cert_right_bar_rgb': (224, 176, 36),
    'cert_ar_title_hex': '#0D529E',
    'cert_en_title_hex': '#B48322',
    'cert_ar_highlight_hex': '#0D529E',
    'cert_en_highlight_hex': '#B48322',
    'cert_paper_bg_hex': '#F5F7FA',
    'cert_ribbon_hex': '#E2E8F0',
    'plaque_accent_hex': '#D4AF37',
    'plaque_accent_dark_hex': '#8C6A14',
    'plaque_ribbon_grad': 'linear-gradient(180deg, #f9e076 0%, #d4a62a 48%, #a67c14 100%)',
    'plaque_plate_grad': 'linear-gradient(135deg, #c69a28 0%, #f1d36b 35%, #d6a931 70%, #b3851a 100%)',
}

TIER_WEIGHTS = {
    'DIAMOND': 5,
    'GOLD': 4,
    'SILVER': 3,
    'BRONZE': 2,
    'GOOD': 1,
}

TIER_ORDER = ('DIAMOND', 'GOLD', 'SILVER', 'BRONZE', 'GOOD')
OFFICIAL_GUIDE_TIERS = ('DIAMOND', 'GOLD', 'SILVER', 'BRONZE')


def get_tier_meta(tier_code):
    """Returns the complete styling & label metadata dictionary for a tier code."""
    key = (tier_code or '').strip().upper()
    return dict(TIER_PALETTES.get(key, DEFAULT_STANDARD_PALETTE))


def get_official_validity_and_decision(tier_code):
    """
    يُرجع (decision_type, validity_years) وفق دليل نظام الجودة والاعتماد الأكاديمي (أبريل 2022 — ص 62–63):
      - DIAMOND / GOLD -> FULL_ACCREDITATION (7 سنوات)
      - SILVER         -> CONDITIONAL_ACCREDITATION (4 سنوات)
      - BRONZE / GOOD  -> CONDITIONAL_ACCREDITATION (سنتان)
      - غير ذلك        -> DENIED (0 سنة + حظر إعادة التقدم عاماً كاملاً)
    """
    key = (tier_code or '').strip().upper()
    if key in ('DIAMOND', 'GOLD'):
        return 'FULL_ACCREDITATION', 7
    if key == 'SILVER':
        return 'CONDITIONAL_ACCREDITATION', 4
    if key in ('BRONZE', 'GOOD'):
        return 'CONDITIONAL_ACCREDITATION', 2
    return 'DENIED', 0


def classify_score_to_official_tier(score_pct):
    """تصنيف النسبة المئوية لاستيفاء المعايير وفق دليل CAQA أبريل 2022 ص 62–63."""
    try:
        val = float(score_pct)
    except (TypeError, ValueError):
        return 'DENIED', 'DENIED', 0
    if val >= 85.0:
        return 'DIAMOND', 'FULL_ACCREDITATION', 7
    if val >= 70.0:
        return 'GOLD', 'FULL_ACCREDITATION', 7
    if val >= 55.0:
        return 'SILVER', 'CONDITIONAL_ACCREDITATION', 4
    if val >= 40.0:
        return 'BRONZE', 'CONDITIONAL_ACCREDITATION', 2
    return '', 'DENIED', 0
