"""
Bilingual Certificate & Commemorative Shield Context Builder for CAQA Yemen.
Provides consistent official Arabic & English wording, date formatting, asset resolution
(with transparent PNG priority + graceful SVG fallback), and tier styling across:
  - HTML Bilingual A4 Landscape Certificate (`certificate_view.html`)
  - Official Landscape A4 PDF Export (`pdf_services.py`)
  - Digital Commemorative Accreditation Shield (`certificate_shield.html`)
  - Public QR Verification Page (`verify_public.html`)
"""
from django.utils import timezone

from apps.accounts.models import SystemConfiguration, User
from apps.decisions.models import AccreditationCertificate, AccreditationDecision


ARABIC_MONTHS = {
    1: 'يناير',
    2: 'فبراير',
    3: 'مارس',
    4: 'أبريل',
    5: 'مايو',
    6: 'يونيو',
    7: 'يوليو',
    8: 'أغسطس',
    9: 'سبتمبر',
    10: 'أكتوبر',
    11: 'نوفمبر',
    12: 'ديسمبر',
}

ENGLISH_MONTHS = {
    1: 'January',
    2: 'February',
    3: 'March',
    4: 'April',
    5: 'May',
    6: 'June',
    7: 'July',
    8: 'August',
    9: 'September',
    10: 'October',
    11: 'November',
    12: 'December',
}

ARABIC_YEAR_WORDS = {
    1: 'سنة واحدة',
    2: 'سنتين',
    3: 'ثلاث سنوات',
    4: 'أربع سنوات',
    5: 'خمس سنوات',
    6: 'ست سنوات',
    7: 'سبع سنوات',
    8: 'ثماني سنوات',
    9: 'تسع سنوات',
    10: 'عشر سنوات',
}

ENGLISH_YEAR_WORDS = {
    1: 'one year',
    2: 'two years',
    3: 'three years',
    4: 'four years',
    5: 'five years',
    6: 'six years',
    7: 'seven years',
    8: 'eight years',
    9: 'nine years',
    10: 'ten years',
}

YEMEN_CITIES_EN = {
    'صنعاء': "Sana'a",
    'أمانة العاصمة': "Sana'a",
    'عدن': 'Aden',
    'تعز': 'Taiz',
    'إب': 'Ibb',
    'اب': 'Ibb',
    'الحديدة': 'Al-Hudaydah',
    'ذمار': 'Dhamar',
    'حضرموت': 'Hadhramaut',
    'المكلا': 'Al-Mukalla',
    'عمران': 'Amran',
    'حجة': 'Hajjah',
    'صعدة': 'Saada',
    'البيضاء': 'Al-Bayda',
    'مأرب': 'Marib',
    'لحج': 'Lahj',
    'أبين': 'Abyan',
    'شبوة': 'Shabwah',
    'المحويت': 'Al-Mahwit',
    'ريمة': 'Raymah',
    'الضالع': 'Al-Dhale',
    'المهرة': 'Al-Mahrah',
    'سقطرى': 'Socotra',
    'الجوف': 'Al-Jawf',
}

KNOWN_INSTITUTIONS_EN = {
    'جامعة صنعاء': "Sana'a University",
    'جامعة العلوم والتكنولوجيا': 'University of Science and Technology',
    'جامعة عدن': 'University of Aden',
    'جامعة تعز': 'Taiz University',
    'جامعة إب': 'Ibb University',
    'جامعة الحديدة': 'Al-Hudaydah University',
    'جامعة ذمار': 'Thamar University',
    'جامعة حضرموت': 'Hadhramout University',
    'جامعة عمران': 'Amran University',
    'جامعة حجة': 'Hajjah University',
    'جامعة البيضاء': 'Al-Baydha University',
    'جامعة الرازي': 'Al-Razi University',
    'جامعة الحكمة': 'Al-Hikma University',
    'الجامعة اللبنانية الدولية': 'Lebanese International University',
    'الجامعة اليمنية': 'Yemeni University',
    'الجامعة الوطنية': 'National University',
    'جامعة الملكة أروى': 'Queen Arwa University',
    'جامعة الأندلس': 'Al-Andalus University',
    'جامعة السعيد': 'Al-Saeed University',
    'جامعة آزال للتنمية البشرية': 'Azal University for Human Development',
    'جامعة 21 سبتمبر للعلوم الطبية والتطبيقية': '21 September University of Medical and Applied Sciences',
    'جامعة الرشيد الذكية': 'Al-Rasheed Smart University',
}

PROGRAM_TERMS_EN = {
    'الطب والجراحة': 'Medicine and Surgery (MBBS)',
    'الطب البشري': 'Medicine and Surgery (MBBS)',
    'طب الأسنان': 'Dental Surgery (BDS)',
    'الصيدلة': 'Pharmacy',
    'التمريض': 'Nursing',
    'المختبرات الطبية': 'Medical Laboratories',
    'الهندسة المدنية': 'Civil Engineering',
    'الهندسة المعمارية': 'Architecture Engineering',
    'الهندسة الكهربائية': 'Electrical Engineering',
    'الهندسة الميكانيكية': 'Mechanical Engineering',
    'هندسة الحاسوب': 'Computer Engineering',
    'علوم الحاسوب': 'Computer Science',
    'تقنية المعلومات': 'Information Technology',
    'نظم المعلومات': 'Information Systems',
    'الذكاء الاصطناعي': 'Artificial Intelligence',
    'الأمن السيبراني': 'Cybersecurity',
    'هندسة البرمجيات': 'Software Engineering',
    'إدارة الأعمال': 'Business Administration',
    'المحاسبة': 'Accounting',
    'القانون': 'Law',
    'الشريعة والقانون': 'Sharia and Law',
    'اللغة الإنجليزية': 'English Language',
    'التربية': 'Education',
}

DEGREE_PREFIX_EN = {
    'DIPLOMA_2Y': 'Diploma in',
    'DIPLOMA_3Y': 'Diploma in',
    'DIPLOMA': 'Higher Diploma in',
    'BACHELOR': 'Bachelor of',
    'MASTER': 'Master of',
    'PHD': 'Ph.D. in',
}


def format_month_year_ar(d):
    if not d:
        return ''
    return f"{ARABIC_MONTHS.get(d.month, str(d.month))} {d.year}م"


def format_month_year_en(d):
    if not d:
        return ''
    return f"{ENGLISH_MONTHS.get(d.month, str(d.month))} {d.year}"


def resolve_city_en(city_or_gov_ar):
    raw = (city_or_gov_ar or '').strip()
    if not raw:
        return "Sana'a"
    for k, v in YEMEN_CITIES_EN.items():
        if k in raw:
            return v
    if all(ord(ch) < 128 for ch in raw):
        return raw
    return "Sana'a"


def resolve_institution_en(inst):
    if getattr(inst, 'name_en', None) and inst.name_en.strip():
        return inst.name_en.strip()
    ar = (inst.name or '').strip()
    for k, v in KNOWN_INSTITUTIONS_EN.items():
        if k in ar:
            return v
    if ar and all(ord(ch) < 128 for ch in ar):
        return ar
    return ar or 'Higher Education Institution'


def resolve_program_en(prog):
    if not prog:
        return ''
    explicit_en = getattr(prog, 'name_en', None)
    if explicit_en and explicit_en.strip():
        return explicit_en.strip()
    ar = (prog.name or '').strip()
    if ar and all(ord(ch) < 128 for ch in ar):
        return ar
    prefix = DEGREE_PREFIX_EN.get(getattr(prog, 'degree_level', 'BACHELOR'), 'Bachelor of')
    for ar_term, en_term in PROGRAM_TERMS_EN.items():
        if ar_term in ar:
            if en_term.lower().startswith(('bachelor', 'master', 'diploma', 'ph.d')):
                return en_term
            return f"{prefix} {en_term}"
    return f"{prefix} {ar}"


def resolve_chairman_name_en(chairman_name_ar, cfg=None):
    if cfg and getattr(cfg, 'chairman_name_en', None) and cfg.chairman_name_en.strip():
        return cfg.chairman_name_en.strip()
    ar = (chairman_name_ar or '').strip()
    if 'الحبوب' in ar or 'الحبوبي' in ar:
        return 'Prof. Ahmed Ghaleb Al-Haboob'
    if ar and all(ord(ch) < 128 for ch in ar):
        return ar
    return 'Prof. Chairman of the Council'


def _clean_chairman_name_ar(chairman_user, fallback_meeting_chair=''):
    raw = ''
    if chairman_user:
        raw = (chairman_user.get_full_name() or '').strip()
    if not raw and fallback_meeting_chair:
        raw = fallback_meeting_chair.strip()
    if not raw:
        raw = 'أ.د. أحمد غالب الحبوب'
    # Avoid duplicate prefix like "أ.د. أ.د."
    while raw.startswith('أ.د. أ.د.'):
        raw = raw.replace('أ.د. أ.د.', 'أ.د.', 1)
    return raw


def build_certificate_context(cert: AccreditationCertificate, request=None) -> dict:
    """
    Returns a complete bilingual context dictionary ready for:
      - certificate_view.html
      - certificate_shield.html
      - pdf_services.py
      - verify_public.html
    """
    cfg = SystemConfiguration.get_solo()
    decision = cert.decision
    app = decision.application
    inst = app.institution
    prog = app.program
    tm = cert.tier_meta

    chairman_db = User.objects.filter(role=User.Roles.COUNCIL_CHAIRMAN, is_active=True).first()
    sec_gen_db = User.objects.filter(role=User.Roles.COUNCIL_SECRETARY_GENERAL, is_active=True).first()
    chairman_user = getattr(cert, 'chairman_signed_by', None) or chairman_db

    meeting_chair = getattr(getattr(decision, 'meeting', None), 'chairperson_name', '') or ''
    chairman_name_ar = _clean_chairman_name_ar(chairman_user, meeting_chair)
    chairman_name_en = resolve_chairman_name_en(chairman_name_ar, cfg=cfg)
    sec_gen_name_ar = (
        sec_gen_db.get_full_name() if (sec_gen_db and sec_gen_db.get_full_name()) else 'أمين عام المجلس'
    )

    # Sovereign visual assets (PNG first -> User asset -> official static CAQA logo / SVG fallback)
    import os
    from django.conf import settings as django_settings
    static_caqa_logo_path = os.path.join(str(django_settings.BASE_DIR), 'static', 'img', 'caqa_official_logo.png')
    static_caqa_logo_url = '/static/img/caqa_official_logo.png'

    emblem_url = cfg.republic_emblem_url or ''
    council_logo_url = cfg.council_logo_url or static_caqa_logo_url
    stamp_url = cfg.official_council_stamp_url or ''
    if not stamp_url and chairman_user and getattr(chairman_user, 'stamp_image', None):
        try:
            if chairman_user.stamp_image and chairman_user.stamp_image.name:
                stamp_url = chairman_user.stamp_image.url
        except Exception:
            pass

    signature_url = cfg.official_chairman_signature_url or ''
    if not signature_url and chairman_user and getattr(chairman_user, 'signature_image', None):
        try:
            if chairman_user.signature_image and chairman_user.signature_image.name:
                signature_url = chairman_user.signature_image.url
        except Exception:
            pass

    # Local filesystem paths for FPDF embedding
    emblem_path = ''
    if cfg.republic_emblem and cfg.republic_emblem.name:
        try:
            emblem_path = cfg.republic_emblem.path
        except Exception:
            pass
    council_logo_path = ''
    if cfg.council_logo and cfg.council_logo.name:
        try:
            council_logo_path = cfg.council_logo.path
        except Exception:
            pass
    if not council_logo_path and os.path.exists(static_caqa_logo_path):
        council_logo_path = static_caqa_logo_path
    stamp_path = ''
    if cfg.official_council_stamp and cfg.official_council_stamp.name:
        try:
            stamp_path = cfg.official_council_stamp.path
        except Exception:
            pass
    elif chairman_user and getattr(chairman_user, 'stamp_image', None) and chairman_user.stamp_image.name:
        try:
            stamp_path = chairman_user.stamp_image.path
        except Exception:
            pass
    signature_path = ''
    if cfg.official_chairman_signature and cfg.official_chairman_signature.name:
        try:
            signature_path = cfg.official_chairman_signature.path
        except Exception:
            pass
    elif chairman_user and getattr(chairman_user, 'signature_image', None) and chairman_user.signature_image.name:
        try:
            signature_path = chairman_user.signature_image.path
        except Exception:
            pass

    # Names & Location
    city_ar = (inst.city or inst.governorate or 'صنعاء').strip()
    city_en = resolve_city_en(city_ar)
    inst_name_ar = (inst.name or '').strip()
    inst_name_en = resolve_institution_en(inst)
    inst_with_city_ar = f"{inst_name_ar} – {city_ar}" if city_ar and city_ar not in inst_name_ar else inst_name_ar
    inst_with_city_en = f"{inst_name_en} - {city_en}" if city_en and city_en.lower() not in inst_name_en.lower() else inst_name_en

    is_programmatic = bool(prog is not None)
    prog_name_ar = ''
    prog_name_en = ''
    if is_programmatic:
        deg_label = prog.get_degree_level_display()
        p_raw = (prog.name or '').strip()
        if deg_label and deg_label not in p_raw:
            prog_name_ar = f"{deg_label} {p_raw}"
        else:
            prog_name_ar = p_raw
        prog_name_en = resolve_program_en(prog)

    # Full vs Conditional wording
    is_conditional = (
        decision.decision_type == AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION
        or (cert.accreditation_tier or '').upper() in ('SILVER', 'BRONZE', 'GOOD')
    )
    ar_tier_adj = tm.get('ar_tier_adj', 'الذهبي')
    en_tier_adj = tm.get('en_tier_adj', 'Golden')

    scope_ar_noun = 'البرامجي' if is_programmatic else 'المؤسسي'
    scope_en_noun = 'Programmatic' if is_programmatic else 'Institutional'
    scope_en_lower = 'programmatic' if is_programmatic else 'institutional'

    if is_conditional:
        ar_level_word = 'المشروط'
        en_level_word = 'Conditional'
    else:
        ar_level_word = 'الكامل'
        en_level_word = 'Full'

    tier_paren_ar = f" ({ar_tier_adj})" if cert.accreditation_tier else ''
    tier_paren_en = f" ({en_tier_adj})" if cert.accreditation_tier else ''

    # Validity dates & spelled-out duration
    years = int(decision.validity_years or tm.get('validity_years', 7) or 7)
    ar_years_text = ARABIC_YEAR_WORDS.get(years, f"{years} سنوات")
    en_years_text = ENGLISH_YEAR_WORDS.get(years, f"{years} years")

    start_d = decision.start_date or cert.issue_date
    expiry_d = decision.expiry_date
    ar_start_my = format_month_year_ar(start_d)
    ar_expiry_my = format_month_year_ar(expiry_d)
    en_start_my = format_month_year_en(start_d)
    en_expiry_my = format_month_year_en(expiry_d)

    # Official Bilingual Body Sentences (faithful to the official CAQA Yemen certificate format)
    if is_programmatic:
        ar_body_prefix = (
            f"يشهد مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي بأن برنامج "
            f"{prog_name_ar} في {inst_with_city_ar}، قد حصل على "
        )
        ar_highlight = f"الاعتماد الأكاديمي {scope_ar_noun} {ar_level_word}{tier_paren_ar}"
        ar_body_suffix = (
            f" وفقاً لمعايير الاعتماد الأكاديمي {scope_ar_noun} الصادرة من المجلس وأدلته ونماذجه، "
            f"وذلك لمدة {ar_years_text}"
            + (f" تنتهي في {ar_expiry_my}." if ar_expiry_my else ".")
        )

        en_body_prefix = (
            f"The Council for Academic Accreditation and Quality Assurance of Higher Education "
            f"certifies that the {prog_name_en} program - {inst_with_city_en}, has been awarded "
        )
        en_highlight = f"{en_level_word} Academic {scope_en_noun} Accreditation{tier_paren_en}"
        en_body_suffix = (
            f" in accordance with the standards, guides and forms for {scope_en_lower} academic "
            f"accreditation issued by the Council,"
        )
        en_body_period = (
            f"for a period of {en_years_text} ending in {en_expiry_my}."
            if en_expiry_my
            else f"for a period of {en_years_text}."
        )
    else:
        ar_body_prefix = (
            f"يشهد مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي بأن "
            f"{inst_with_city_ar}، قد حصلت على "
        )
        ar_highlight = f"الاعتماد الأكاديمي {scope_ar_noun} {ar_level_word}{tier_paren_ar}"
        ar_body_suffix = (
            f" وفقاً لمعايير الاعتماد الأكاديمي {scope_ar_noun} الصادرة من المجلس وأدلته ونماذجه، "
            f"وذلك لمدة {ar_years_text}"
            + (f" تنتهي في {ar_expiry_my}." if ar_expiry_my else ".")
        )

        en_body_prefix = (
            f"The Council for Academic Accreditation and Quality Assurance of Higher Education "
            f"certifies that {inst_with_city_en}, has been awarded "
        )
        en_highlight = f"{en_level_word} Academic {scope_en_noun} Accreditation{tier_paren_en}"
        en_body_suffix = (
            f" in accordance with the standards, guides and forms for {scope_en_lower} academic "
            f"accreditation issued by the Council,"
        )
        en_body_period = (
            f"for a period of {en_years_text} ending in {en_expiry_my}."
            if en_expiry_my
            else f"for a period of {en_years_text}."
        )

    # Shield / Plaque Engraved Bottom Plate Lines
    plaque_scope_ar = f"برنامج {prog_name_ar}" if is_programmatic else "الاعتماد الأكاديمي المؤسسي الشامل"
    plaque_scope_en = f"{prog_name_en} Program" if is_programmatic else "Comprehensive Institutional Accreditation"
    plaque_period_ar = (
        f"اعتماد {scope_ar_noun} {ar_level_word}{tier_paren_ar} للفترة من {ar_start_my} - {ar_expiry_my}"
        if (ar_start_my and ar_expiry_my)
        else f"اعتماد {scope_ar_noun} {ar_level_word}{tier_paren_ar} لمدة {ar_years_text}"
    )
    plaque_period_en = (
        f"Accredited {'Program' if is_programmatic else 'Institution'} from {en_start_my} to {en_expiry_my}"
        if (en_start_my and en_expiry_my)
        else f"Accredited {'Program' if is_programmatic else 'Institution'} ({en_years_text})"
    )

    # Status / Expiry Watermark Check
    today = timezone.now().date()
    is_expired_now = bool(
        cert.status == AccreditationCertificate.CertificateStatus.EXPIRED
        or (expiry_d and expiry_d < today)
    )
    status_watermark_ar = ''
    status_watermark_en = ''
    if cert.status == AccreditationCertificate.CertificateStatus.REVOKED:
        status_watermark_ar = 'شهادة مسحوبة وملغاة رسمياً'
        status_watermark_en = 'REVOKED'
    elif cert.status == AccreditationCertificate.CertificateStatus.SUSPENDED:
        status_watermark_ar = 'شهادة معلّقة السريان مؤقتاً'
        status_watermark_en = 'SUSPENDED'
    elif is_expired_now:
        status_watermark_ar = 'شهادة منتهية الصلاحية'
        status_watermark_en = 'EXPIRED'

    verify_path = f"/decisions/verify/{cert.certificate_uuid}/"
    verification_url = request.build_absolute_uri(verify_path) if request else f"https://caqa.gov.ye{verify_path}"

    ministry_name_ar = (cfg.ministry_name_ar or 'وزارة التعليم العالي والبحث العلمي').strip()
    council_name_ar = (cfg.portal_name_ar or 'مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي').strip()
    council_short_ar = 'مجلس الاعتماد الأكاديمي وضمان جودة التعليم العالي'
    republic_name_ar = 'الجمهورية اليمنية'
    republic_name_en = 'Republic of Yemen'
    ministry_name_en = 'Ministry of Higher Education & Scientific Research'
    council_short_en = 'Council for Accreditation & Quality Assurance of Higher Education'

    return {
        'cert': cert,
        'tier_meta': tm,
        'cfg': cfg,
        'verification_url': verification_url,
        'chairman_user': chairman_user,
        'sec_general_user': sec_gen_db,
        'chairman_name': chairman_name_ar,
        'chairman_name_ar': chairman_name_ar,
        'chairman_name_en': chairman_name_en,
        'secretary_general_name': sec_gen_name_ar,
        'republic_name_ar': republic_name_ar,
        'republic_name_en': republic_name_en,
        'ministry_name_ar': ministry_name_ar,
        'ministry_name_en': ministry_name_en,
        'council_name_ar': council_name_ar,
        'council_short_ar': council_short_ar,
        'council_short_en': council_short_en,
        'emblem_url': emblem_url,
        'council_logo_url': council_logo_url,
        'stamp_url': stamp_url,
        'signature_url': signature_url,
        'emblem_path': emblem_path,
        'council_logo_path': council_logo_path,
        'stamp_path': stamp_path,
        'signature_path': signature_path,
        'is_programmatic': is_programmatic,
        'is_conditional': is_conditional,
        'inst_name_ar': inst_name_ar,
        'inst_name_en': inst_name_en,
        'inst_with_city_ar': inst_with_city_ar,
        'inst_with_city_en': inst_with_city_en,
        'city_ar': city_ar,
        'city_en': city_en,
        'prog_name_ar': prog_name_ar,
        'prog_name_en': prog_name_en,
        'ar_body_prefix': ar_body_prefix,
        'ar_highlight': ar_highlight,
        'ar_body_suffix': ar_body_suffix,
        'en_body_prefix': en_body_prefix,
        'en_highlight': en_highlight,
        'en_body_suffix': en_body_suffix,
        'en_body_period': en_body_period,
        'ar_start_my': ar_start_my,
        'ar_expiry_my': ar_expiry_my,
        'en_start_my': en_start_my,
        'en_expiry_my': en_expiry_my,
        'ar_years_text': ar_years_text,
        'en_years_text': en_years_text,
        'plaque_scope_ar': plaque_scope_ar,
        'plaque_scope_en': plaque_scope_en,
        'plaque_period_ar': plaque_period_ar,
        'plaque_period_en': plaque_period_en,
        'is_expired_now': is_expired_now,
        'status_watermark_ar': status_watermark_ar,
        'status_watermark_en': status_watermark_en,
    }
