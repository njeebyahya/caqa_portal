import os
import io
from django.http import HttpResponse, Http404
from fpdf import FPDF
from .models import AccreditationCertificate
from .certificate_helpers import build_certificate_context


class CertificatePDF(FPDF):
    def __init__(self, **kwargs):
        super().__init__(orientation='landscape', unit='mm', format='A4', **kwargs)
        # 297mm width x 210mm height
        self.set_margins(15, 12, 15)
        self.set_auto_page_break(False)


def _safe_embed_image(pdf: FPDF, path_or_buf, x, y, w=0, h=0):
    """Safely embeds a raster image (PNG/JPG/WEBP) into FPDF; skips SVG or invalid paths silently."""
    if not path_or_buf:
        return False
    if isinstance(path_or_buf, str):
        if not os.path.exists(path_or_buf):
            return False
        ext = os.path.splitext(path_or_buf)[1].lower()
        if ext == '.svg':
            return False
    try:
        pdf.image(path_or_buf, x=x, y=y, w=w, h=h)
        return True
    except Exception:
        return False


def _draw_fallback_caqa_shield(pdf: FPDF, cx, cy, size=18):
    """Draws a crisp blue-and-gold vector shield emblem when no raster council_logo PNG is uploaded."""
    x = cx - size / 2
    y = cy - size * 0.55
    pdf.set_fill_color(13, 91, 181)
    pdf.set_draw_color(8, 54, 112)
    pdf.set_line_width(0.5)
    pdf.rect(x, y, size, size * 0.58, style='FD')
    pdf.set_fill_color(229, 182, 36)
    pdf.rect(x + 1.2, y + size * 0.56, size - 2.4, size * 0.42, style='FD')
    pdf.set_font('ArialUniBold', size=5.5)
    pdf.set_text_color(255, 255, 255)
    pdf.set_xy(x, y + 2.5)
    pdf.cell(size, 4, text='CAQA', align='C')


def generate_official_certificate_pdf(cert: AccreditationCertificate, request=None) -> bytes:
    """
    Generates an official high-resolution landscape A4 bilingual PDF Certificate for CAQA Yemen
    matching the new sovereign design:
      - Asymmetric Left/Right Tiered Vertical Bars (Blue + Gold for Gold; dynamic for all 4 tiers)
      - Crisp double inner frame & diagonal corner accent sashes
      - Top centered Yemeni Eagle PNG (when uploaded) + symmetric corner CAQA logos
      - Bilingual two-column body: English (Left LTR) & Arabic (Right RTL)
      - Bottom dual Chairman names + official Council Stamp PNG + Signature PNG + QR verification code
      - Revoked / Suspended / Expired legal watermark if applicable
    """
    ctx = build_certificate_context(cert, request=request)
    tm = ctx['tier_meta']

    pdf = CertificatePDF()
    pdf.add_page()

    # Cross-platform Arabic-capable Unicode fonts (Windows Arial -> Bundled DejaVuSans -> Linux System DejaVuSans)
    from django.conf import settings as _dj_settings
    bundled_regular = os.path.join(str(_dj_settings.BASE_DIR), 'static', 'fonts', 'DejaVuSans.ttf')
    bundled_bold = os.path.join(str(_dj_settings.BASE_DIR), 'static', 'fonts', 'DejaVuSans-Bold.ttf')

    regular_candidates = [
        'C:/Windows/Fonts/arial.ttf',
        bundled_regular,
        '/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf',
    ]
    bold_candidates = [
        'C:/Windows/Fonts/arialbd.ttf',
        bundled_bold,
        '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf',
        '/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf',
    ]
    font_path = next((p for p in regular_candidates if os.path.exists(p)), bundled_regular)
    font_bold_path = next((p for p in bold_candidates if os.path.exists(p)), font_path)
    georgia_it_path = 'C:/Windows/Fonts/georgiai.ttf'
    georgia_bi_path = 'C:/Windows/Fonts/georgiaz.ttf'

    pdf.add_font('ArialUni', '', font_path)
    pdf.add_font('ArialUniBold', '', font_bold_path)
    has_georgia = os.path.exists(georgia_it_path)
    if has_georgia:
        pdf.add_font('GeorgiaIt', '', georgia_it_path)
        pdf.add_font('GeorgiaBI', '', georgia_bi_path if os.path.exists(georgia_bi_path) else georgia_it_path)

    # Resolve Tiered Colors
    left_r, left_g, left_b = tm.get('cert_left_bar_rgb', tm['border_rgb'])
    right_r, right_g, right_b = tm.get('cert_right_bar_rgb', tm['inner_border_rgb'])
    title_r, title_g, title_b = tm['title_rgb']

    # 1. Soft Ivory/Paper Background Tint
    pdf.set_fill_color(246, 248, 251)
    pdf.rect(0, 0, 297, 210, style='F')

    # 2. Asymmetric Left & Right Vertical Bars (9mm each, matching official layout)
    pdf.set_fill_color(left_r, left_g, left_b)
    pdf.rect(0, 0, 9.5, 210, style='F')

    pdf.set_fill_color(right_r, right_g, right_b)
    pdf.rect(287.5, 0, 9.5, 210, style='F')

    # Top & Bottom Hairline Edge Framing
    pdf.set_fill_color(left_r, left_g, left_b)
    pdf.rect(9.5, 0, 139, 1.2, style='F')
    pdf.set_fill_color(right_r, right_g, right_b)
    pdf.rect(148.5, 0, 139, 1.2, style='F')
    pdf.set_fill_color(left_r, left_g, left_b)
    pdf.rect(9.5, 208.8, 139, 1.2, style='F')
    pdf.set_fill_color(right_r, right_g, right_b)
    pdf.rect(148.5, 208.8, 139, 1.2, style='F')

    # Double Inner Hairline Frame
    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.4)
    pdf.rect(12.5, 4.5, 272, 201)
    pdf.set_draw_color(right_r, right_g, right_b)
    pdf.set_line_width(0.2)
    pdf.rect(14, 6, 269, 198)

    # Diagonal Corner Sashes (Top-Left & Bottom-Right subtle lines)
    pdf.set_draw_color(226, 232, 240)
    pdf.set_line_width(3.2)
    pdf.line(9.5, 36, 44, 1.5)
    pdf.line(258, 208.5, 287.5, 179)

    # 3. Top Header: Bilingual Symmetric Sovereign Letterhead
    #    [Left CAQA Shield] [English Authorities] [Center Yemeni Eagle] [Arabic Authorities] [Right CAQA Shield]
    if not _safe_embed_image(pdf, ctx['council_logo_path'], x=16.0, y=9.0, h=22):
        _draw_fallback_caqa_shield(pdf, cx=25.5, cy=20, size=15)
    if not _safe_embed_image(pdf, ctx['council_logo_path'], x=262.1, y=9.0, h=22):
        _draw_fallback_caqa_shield(pdf, cx=271.5, cy=20, size=15)

    # Centered Yemeni Eagle Emblem PNG (if uploaded)
    _safe_embed_image(pdf, ctx['emblem_path'], x=135.5, y=8.5, w=26)

    # Left Block: English Official Authorities (x=37..131, w=94mm)
    pdf.set_text_color(31, 41, 55)
    pdf.set_xy(37, 10.5)
    pdf.set_font('GeorgiaBI' if has_georgia else 'ArialUniBold', size=10.5)
    pdf.cell(94, 5.2, text=ctx.get('republic_name_en', 'Republic of Yemen'), align='C')

    pdf.set_xy(37, 16.0)
    pdf.set_font('ArialUniBold', size=7.6)
    pdf.cell(94, 4.4, text=ctx.get('ministry_name_en', 'Ministry of Higher Education & Scientific Research'), align='C')

    pdf.set_xy(37, 20.8)
    pdf.set_text_color(16, 36, 58)
    pdf.set_font('ArialUniBold', size=7.3)
    pdf.multi_cell(94, 4.1, text=ctx.get('council_short_en', 'Council for Accreditation & Quality Assurance of Higher Education'), align='C')

    # Right Block: Arabic Official Authorities (x=166..260, w=94mm)
    pdf.set_text_color(31, 41, 55)
    pdf.set_xy(166, 10.0)
    pdf.set_font('ArialUniBold', size=12)
    pdf.cell(94, 5.5, text=ctx.get('republic_name_ar', 'الجمهورية اليمنية'), align='C')

    pdf.set_xy(166, 16.0)
    pdf.set_font('ArialUniBold', size=9.2)
    pdf.cell(94, 4.8, text=ctx['ministry_name_ar'], align='C')

    pdf.set_xy(166, 21.2)
    pdf.set_text_color(16, 36, 58)
    pdf.set_font('ArialUniBold', size=9.2)
    pdf.cell(94, 5.0, text=ctx['council_short_ar'], align='C')

    # Subtle Gold Header Hairline Separator
    pdf.set_draw_color(196, 154, 69)
    pdf.set_line_width(0.35)
    pdf.line(18, 35.5, 279, 35.5)

    # 4. Two-Column Bilingual Body
    body_top_y = 43.0

    # --- LEFT COLUMN: ENGLISH (LTR) ---
    en_x = 20
    en_w = 122
    pdf.set_xy(en_x, body_top_y)
    if has_georgia:
        pdf.set_font('GeorgiaBI', size=21)
    else:
        pdf.set_font('ArialUniBold', size=19)
    pdf.set_text_color(right_r if right_r < 200 else 180, right_g if right_g < 170 else 131, right_b if right_b < 140 else 34)
    pdf.cell(en_w, 10, text='Accreditation Certificate', align='C')

    pdf.set_xy(en_x, body_top_y + 15)
    if has_georgia:
        pdf.set_font('GeorgiaIt', size=11.5)
    else:
        pdf.set_font('ArialUni', size=10.5)
    pdf.set_text_color(30, 41, 59)
    en_full_para = f"{ctx['en_body_prefix']}{ctx['en_highlight']}{ctx['en_body_suffix']}\n\n{ctx['en_body_period']}"
    pdf.multi_cell(en_w, 6.8, text=en_full_para, align='L')

    # --- RIGHT COLUMN: ARABIC (RTL) ---
    ar_x = 154
    ar_w = 123
    pdf.set_xy(ar_x, body_top_y)
    pdf.set_font('ArialUniBold', size=21)
    pdf.set_text_color(left_r, left_g, left_b)
    pdf.cell(ar_w, 10, text='شهادة اعتماد', align='C')

    pdf.set_xy(ar_x, body_top_y + 15)
    pdf.set_font('ArialUniBold', size=12)
    pdf.set_text_color(17, 24, 39)
    ar_full_para = f"{ctx['ar_body_prefix']}{ctx['ar_highlight']}{ctx['ar_body_suffix']}"
    pdf.multi_cell(ar_w, 8.2, text=ar_full_para, align='R')

    # 5. Bottom Dual Chairman Signatures + Official Circular Stamp + Overlapping Signature
    sig_y = 148

    # Left: English Chairman
    pdf.set_xy(20, sig_y + 2)
    pdf.set_font('ArialUniBold', size=11.5)
    pdf.set_text_color(17, 24, 39)
    pdf.cell(105, 6, text=ctx['chairman_name_en'], align='C')
    pdf.set_xy(20, sig_y + 11)
    pdf.set_font('ArialUni', size=10.5)
    pdf.set_text_color(51, 65, 85)
    pdf.cell(105, 5.5, text='Chairman of the Council', align='C')

    # Center: Official Circular Council Stamp (PNG if uploaded, else crisp blue vector ring)
    stamp_cx, stamp_cy = 151, sig_y + 12
    if not _safe_embed_image(pdf, ctx['stamp_path'], x=stamp_cx - 15, y=stamp_cy - 15, w=30):
        pdf.set_draw_color(21, 87, 168)
        pdf.set_line_width(0.9)
        pdf.ellipse(stamp_cx - 14, stamp_cy - 14, 28, 28, style='D')
        pdf.set_line_width(0.35)
        pdf.ellipse(stamp_cx - 10, stamp_cy - 10, 20, 20, style='D')
        pdf.set_xy(stamp_cx - 13, stamp_cy - 4)
        pdf.set_font('ArialUniBold', size=7.5)
        pdf.set_text_color(21, 87, 168)
        pdf.cell(26, 4, text='مجلس الاعتماد الأكاديمي', align='C')
        pdf.set_xy(stamp_cx - 13, stamp_cy + 1)
        pdf.set_font('ArialUniBold', size=7)
        pdf.cell(26, 4, text=tm['seal_ribbon'], align='C')

    # Overlapping Chairman Signature PNG
    _safe_embed_image(pdf, ctx['signature_path'], x=stamp_cx - 28, y=stamp_cy - 8, w=36)

    # Right: Arabic Chairman
    pdf.set_xy(176, sig_y + 2)
    pdf.set_font('ArialUniBold', size=13)
    pdf.set_text_color(17, 24, 39)
    pdf.cell(100, 6.5, text=ctx['chairman_name_ar'], align='C')
    pdf.set_xy(176, sig_y + 11)
    pdf.set_font('ArialUniBold', size=11)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(100, 5.5, text='رئيس المجلس', align='C')

    # 6. Discreet Bottom Sovereign Verification Strip + QR Code
    strip_y = 180
    pdf.set_draw_color(203, 213, 225)
    pdf.set_line_width(0.25)
    pdf.line(20, strip_y, 277, strip_y)

    # QR Code (Bottom-Left inside margin)
    qr_placed = False
    if cert.qr_code_image and os.path.exists(cert.qr_code_image.path):
        qr_placed = _safe_embed_image(pdf, cert.qr_code_image.path, x=20, y=strip_y + 2, w=19, h=19)
    if not qr_placed:
        try:
            import qrcode
            qr_obj = qrcode.make(ctx['verification_url'])
            buf = io.BytesIO()
            qr_obj.save(buf, format='PNG')
            buf.seek(0)
            _safe_embed_image(pdf, buf, x=20, y=strip_y + 2, w=19, h=19)
        except Exception:
            pass

    pdf.set_xy(42, strip_y + 4)
    pdf.set_font('ArialUniBold', size=8)
    pdf.set_text_color(30, 41, 59)
    pdf.cell(110, 4.5, text=f"Registry Code: {cert.national_registry_code}  |  Tier: {tm['label']}", align='L')

    pdf.set_xy(42, strip_y + 9.5)
    pdf.set_font('ArialUni', size=7)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(135, 4, text=f"UUID: {cert.certificate_uuid}  |  Issue: {cert.issue_date}  |  Expiry: {cert.decision.expiry_date}", align='L')

    pdf.set_xy(175, strip_y + 5)
    pdf.set_font('ArialUniBold', size=8)
    pdf.set_text_color(title_r, title_g, title_b)
    pdf.cell(102, 4.5, text=f"قرار المجلس: {cert.decision.decree_number}", align='R')

    pdf.set_xy(175, strip_y + 10)
    pdf.set_font('ArialUni', size=7)
    pdf.set_text_color(100, 116, 139)
    pdf.cell(102, 4, text='وثيقة رسمية مؤمنة إلكترونياً — امسح رمز QR للتحقق الفوري', align='R')

    # 7. Legal Status Watermark Banner if Revoked / Suspended / Expired
    if ctx['status_watermark_ar']:
        pdf.set_fill_color(254, 242, 242)
        pdf.set_draw_color(220, 38, 38)
        pdf.set_line_width(1.2)
        pdf.rect(68, 92, 161, 24, style='FD')
        pdf.set_xy(68, 95)
        pdf.set_font('ArialUniBold', size=14)
        pdf.set_text_color(185, 28, 28)
        pdf.cell(161, 8, text=ctx['status_watermark_ar'], align='C')
        pdf.set_xy(68, 104)
        pdf.set_font('ArialUniBold', size=11)
        pdf.cell(161, 7, text=ctx['status_watermark_en'], align='C')

    return bytes(pdf.output())


def _can_access_certificate_pdf(user, cert):
    """
    CB-4: Strict RBAC & Promulgation Gate for Certificate PDF downloads.
    - Published certificates (is_published_in_registry=True) are public by design (National Registry).
    - Unpublished internal certificates require authentication and either:
        * Council/Board/General Secretariat/Minister/PM/Admin/Superuser, OR
        * Representative of the owning institution (college-scoped for college roles).
    """
    if cert.is_published_in_registry:
        return True
    if not (user and user.is_authenticated):
        return False
    if user.is_superuser or user.is_board or user.is_general_secretariat or user.role in ['ADMIN', 'MINISTER', 'PRIME_MINISTER', 'MEDIA_DIRECTOR']:
        return True
    if user.is_institution_rep and user.institution_id:
        app = cert.decision.application
        if app.institution_id != user.institution_id:
            return False
        if user.role in ['COLLEGE_DEAN', 'COLLEGE_QUALITY_OFFICER'] and user.college_id:
            app_col = getattr(app, 'effective_college', None)
            return bool(app_col and app_col.pk == user.college_id)
        return True
    return False


def export_certificate_pdf_view(request, pk):
    """
    HTTP View to download or stream the official Certificate PDF (guarded against unauthenticated enumeration).
    """
    from django.http import HttpResponseForbidden
    try:
        cert = AccreditationCertificate.objects.select_related(
            'decision__application__institution',
            'decision__application__college',
            'decision__application__program__college',
            'decision__meeting'
        ).get(pk=pk)
    except AccreditationCertificate.DoesNotExist:
        raise Http404("شهادة الاعتماد المطلوبة غير موجودة.")

    if not _can_access_certificate_pdf(request.user, cert):
        return HttpResponseForbidden("غير مصرح لك بتحميل هذه الشهادة (الشهادة غير منشورة بعد في السجل الوطني أو خارج نطاق صلاحياتك).")

    pdf_bytes = generate_official_certificate_pdf(cert, request=request)
    filename = f"CAQA_Certificate_{cert.national_registry_code}.pdf".replace(' ', '_')

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response


def export_certificate_pdf_by_uuid_view(request, uuid):
    """
    Public HTTP View to download or stream the official Certificate PDF by UUID.
    Unpublished internal certificates cannot be fetched publicly before Secretariat publication.
    """
    from django.http import HttpResponseForbidden
    try:
        cert = AccreditationCertificate.objects.select_related(
            'decision__application__institution',
            'decision__application__college',
            'decision__application__program__college',
            'decision__meeting'
        ).get(certificate_uuid=uuid)
    except AccreditationCertificate.DoesNotExist:
        raise Http404("شهادة الاعتماد المطلوبة غير موجودة.")

    if not _can_access_certificate_pdf(request.user, cert):
        return HttpResponseForbidden("هذه الشهادة قيد المراجعة الداخلية بالأمانة العامة ولم تُنشر بعد في السجل الوطني العام.")

    pdf_bytes = generate_official_certificate_pdf(cert, request=request)
    filename = f"CAQA_Certificate_{cert.national_registry_code}.pdf".replace(' ', '_')

    response = HttpResponse(pdf_bytes, content_type='application/pdf')
    response['Content-Disposition'] = f'inline; filename="{filename}"'
    return response
