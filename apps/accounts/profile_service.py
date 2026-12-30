"""
Secure User Profile, Personal Avatar, Official CV & Profile Documents Vault Service.

Capabilities:
  1. Strict personal avatar upload validation (JPG/PNG/WEBP via Pillow, EXIF-transposed,
     center-cropped to square <= 400x400, re-encoded to strip EXIF metadata, max 3 MB).
  2. Magic-byte verified CV & personal document uploads (PDF, DOCX, DOC, plus EXIF-stripped
     raster images for certificates/IDs, max 10 MB).
  3. Centralized privacy & leadership access policy (`can_view_user_profile_assets` /
     `can_view_user_profile_page`) shared by protected media serving and leadership views.
"""
import io
import os
import re
import uuid
import zipfile

from django.core.files.base import ContentFile
from PIL import Image, ImageOps, UnidentifiedImageError

MAX_AVATAR_BYTES = 3 * 1024 * 1024       # 3 MB
MAX_PROFILE_DOC_BYTES = 10 * 1024 * 1024  # 10 MB
AVATAR_MAX_DIM = 400

ALLOWED_AVATAR_FORMATS = {'JPEG': 'jpg', 'PNG': 'png', 'WEBP': 'webp'}
ALLOWED_CV_EXTENSIONS = {'.pdf', '.docx', '.doc'}
ALLOWED_DOC_EXTENSIONS = {'.pdf', '.docx', '.doc', '.png', '.jpg', '.jpeg', '.webp'}

OLE2_MAGIC = b'\xd0\xcf\x11\xe0\xa1\xb1\x1a\xe1'

NATIONAL_LEADERSHIP_PROFILE_VIEW_ROLES = {
    'PRIME_MINISTER',
    'MINISTER',
    'MOHE_EDUCATIONAL_SECTOR',
    'SUPREME_COUNCIL_HE',
    'COUNCIL_CHAIRMAN',
    'COUNCIL_VICE_CHAIRMAN',
    'COUNCIL_SECRETARY_GENERAL',
    'DG_ACCREDITATION',
    'DG_QUALITY',
    'LEGAL_DIRECTOR',
    'IT_DIRECTOR',
}


class ProfileValidationError(ValueError):
    """Raised when an uploaded avatar, CV, or profile document fails security/format validation."""


def _sanitize_original_name(filename: str, fallback: str = 'document') -> str:
    base = os.path.basename((filename or '').strip())
    base = re.sub(r'[\x00-\x1f\\/:*?"<>|]+', '_', base).strip(' .')
    return (base[:240] or fallback)


def _read_uploaded_bytes(uploaded_file, max_bytes: int, label: str) -> tuple[bytes, str]:
    if not uploaded_file:
        raise ProfileValidationError(f"يرجى اختيار ملف {label} أولاً.")
    if getattr(uploaded_file, 'size', 0) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ProfileValidationError(f"حجم ملف {label} يتجاوز الحد الأقصى المسموح ({max_mb} ميجابايت).")
    raw = uploaded_file.read(max_bytes + 1)
    if not raw:
        raise ProfileValidationError(f"ملف {label} فارغ ولا يمكن حفظه.")
    if len(raw) > max_bytes:
        max_mb = max_bytes // (1024 * 1024)
        raise ProfileValidationError(f"حجم ملف {label} يتجاوز الحد الأقصى المسموح ({max_mb} ميجابايت).")
    return raw, _sanitize_original_name(getattr(uploaded_file, 'name', ''), fallback=label)


def _validate_pdf_bytes(raw: bytes) -> None:
    if not raw.lstrip().startswith(b'%PDF-'):
        raise ProfileValidationError("ملف PDF غير صالح أو تالف (توقيع الملف غير مطابق لمعيار PDF).")


def _validate_docx_bytes(raw: bytes) -> None:
    if not raw.startswith(b'PK\x03\x04'):
        raise ProfileValidationError("ملف Word (DOCX) غير صالح أو تالف.")
    try:
        with zipfile.ZipFile(io.BytesIO(raw)) as zf:
            names = set(zf.namelist())
            if 'word/document.xml' not in names or '[Content_Types].xml' not in names:
                raise ProfileValidationError("ملف DOCX لا يحتوي على بنية مستند Word سليمة.")
    except zipfile.BadZipFile:
        raise ProfileValidationError("ملف DOCX تالف ولا يمكن قراءته.")


def _validate_doc_bytes(raw: bytes) -> None:
    if not raw.startswith(OLE2_MAGIC):
        raise ProfileValidationError("ملف Word (DOC) غير صالح أو تالف.")


def _reencode_raster_image(raw: bytes, *, crop_square: bool = False, max_dim: int | None = None) -> tuple[bytes, str]:
    """
    Verifies raster image via Pillow, fixes EXIF orientation, optionally crops/resizes,
    and re-encodes fresh bytes to completely strip EXIF / embedded metadata.
    """
    try:
        with Image.open(io.BytesIO(raw)) as probe:
            fmt = (probe.format or '').upper()
            if fmt not in ALLOWED_AVATAR_FORMATS:
                raise ProfileValidationError("صيغة الصورة غير مدعومة. الصيغ المسموحة: JPG, PNG, WEBP.")
            probe.verify()

        with Image.open(io.BytesIO(raw)) as img:
            img = ImageOps.exif_transpose(img)
            if crop_square:
                w, h = img.size
                side = min(w, h)
                left = (w - side) // 2
                top = (h - side) // 2
                img = img.crop((left, top, left + side, top + side))
            if max_dim and (img.width > max_dim or img.height > max_dim):
                img.thumbnail((max_dim, max_dim), Image.Resampling.LANCZOS)

            out = io.BytesIO()
            has_alpha = img.mode in ('RGBA', 'LA') or (img.mode == 'P' and 'transparency' in img.info)
            if fmt == 'PNG' or has_alpha:
                if img.mode not in ('RGB', 'RGBA'):
                    img = img.convert('RGBA')
                img.save(out, format='PNG', optimize=True)
                return out.getvalue(), 'png'
            else:
                if img.mode != 'RGB':
                    img = img.convert('RGB')
                img.save(out, format='JPEG', quality=88, optimize=True)
                return out.getvalue(), 'jpg'
    except ProfileValidationError:
        raise
    except (UnidentifiedImageError, OSError, ValueError):
        raise ProfileValidationError("الملف المرفوع ليس صورة صالحة (JPG / PNG / WEBP).")


def validate_and_prepare_avatar(uploaded_file, user_id: int = 0) -> ContentFile:
    """
    Validates a user's personal profile photo (<= 3 MB, JPG/PNG/WEBP only — no SVG),
    center-crops to square <= 400x400, strips EXIF, and returns a safe ContentFile.
    """
    raw, _ = _read_uploaded_bytes(uploaded_file, MAX_AVATAR_BYTES, 'الصورة الشخصية')
    clean_bytes, ext = _reencode_raster_image(raw, crop_square=True, max_dim=AVATAR_MAX_DIM)
    safe_name = f"avatar_u{user_id}_{uuid.uuid4().hex[:12]}.{ext}"
    return ContentFile(clean_bytes, name=safe_name)


def validate_and_prepare_cv_file(uploaded_file, user_id: int = 0) -> tuple[ContentFile, str, int]:
    """
    Validates an official CV upload (<= 10 MB, PDF / DOCX / DOC with magic-byte checks).
    Returns (ContentFile, sanitized_original_filename, size_bytes).
    """
    raw, orig_name = _read_uploaded_bytes(uploaded_file, MAX_PROFILE_DOC_BYTES, 'السيرة الذاتية')
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in ALLOWED_CV_EXTENSIONS:
        raise ProfileValidationError("صيغة السيرة الذاتية غير مدعومة. الصيغ المسموحة: PDF, DOCX, DOC.")

    if ext == '.pdf':
        _validate_pdf_bytes(raw)
    elif ext == '.docx':
        _validate_docx_bytes(raw)
    elif ext == '.doc':
        _validate_doc_bytes(raw)

    safe_name = f"cv_u{user_id}_{uuid.uuid4().hex[:12]}{ext}"
    return ContentFile(raw, name=safe_name), orig_name, len(raw)


def validate_and_prepare_profile_document(uploaded_file, user_id: int = 0) -> tuple[ContentFile, str, int]:
    """
    Validates a personal profile document (<= 10 MB, PDF / DOCX / DOC / JPG / PNG / WEBP).
    Returns (ContentFile, sanitized_original_filename, size_bytes).
    """
    raw, orig_name = _read_uploaded_bytes(uploaded_file, MAX_PROFILE_DOC_BYTES, 'الوثيقة الشخصية')
    ext = os.path.splitext(orig_name)[1].lower()
    if ext not in ALLOWED_DOC_EXTENSIONS:
        raise ProfileValidationError(
            "صيغة الوثيقة غير مدعومة. الصيغ المسموحة: PDF, DOCX, DOC, JPG, PNG, WEBP."
        )

    if ext == '.pdf':
        _validate_pdf_bytes(raw)
        final_bytes, final_ext = raw, 'pdf'
    elif ext == '.docx':
        _validate_docx_bytes(raw)
        final_bytes, final_ext = raw, 'docx'
    elif ext == '.doc':
        _validate_doc_bytes(raw)
        final_bytes, final_ext = raw, 'doc'
    else:
        final_bytes, final_ext = _reencode_raster_image(raw, crop_square=False, max_dim=2200)

    safe_name = f"pdoc_u{user_id}_{uuid.uuid4().hex[:12]}.{final_ext}"
    return ContentFile(final_bytes, name=safe_name), orig_name, len(final_bytes)


def can_view_user_profile_page(viewer, target_user) -> bool:
    """
    Determines whether `viewer` may open `target_user`'s read-only official profile dossier
    (seeing basic academic info + non-private CV/documents).
    """
    if not viewer or not getattr(viewer, 'is_authenticated', False) or not target_user:
        return False
    if viewer.pk == target_user.pk:
        return True
    if getattr(viewer, 'is_superuser', False) or getattr(viewer, 'role', '') == 'ADMIN':
        return True
    if getattr(viewer, 'role', '') in NATIONAL_LEADERSHIP_PROFILE_VIEW_ROLES:
        return True
    if getattr(viewer, 'role', '') in ('UNIVERSITY_PRESIDENT', 'INSTITUTION_OFFICER'):
        return bool(viewer.institution_id and target_user.institution_id == viewer.institution_id)
    if getattr(viewer, 'role', '') == 'COLLEGE_DEAN':
        return bool(viewer.college_id and target_user.college_id == viewer.college_id)
    return False


def can_view_user_profile_assets(viewer, target_user, visibility: str) -> bool:
    """
    Strict access check for a user's CV file or UserProfileDocument.
    - Owner & System Admin/Superuser: always allowed.
    - PRIVATE visibility: strictly denied to everyone else (even Council/University leadership).
    - AUTHORIZED_LEADERS visibility: allowed for authorized Council/Ministry leadership,
      or the target user's own University President / Quality Officer / College Dean.
    """
    if not viewer or not getattr(viewer, 'is_authenticated', False) or not target_user:
        return False
    if viewer.pk == target_user.pk:
        return True
    if getattr(viewer, 'is_superuser', False) or getattr(viewer, 'role', '') == 'ADMIN':
        return True
    if (visibility or 'PRIVATE') == 'PRIVATE':
        return False
    return can_view_user_profile_page(viewer, target_user)
