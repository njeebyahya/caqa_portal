"""
Phase 2: Enhanced User Profile Views — Personal/Academic Data Editing,
Personal Avatar Upload/Delete, Official CV Upload/Visibility/Delete,
Personal Documents Vault (UserProfileDocument), Password Change,
Printable Official Auto-CV, and Authorized Leadership Read-Only Dossier.
"""
from datetime import date

from django.contrib import messages
from django.contrib.auth import update_session_auth_hash
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.core.validators import URLValidator, validate_email
from django.http import HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.urls import reverse
from django.utils import timezone
from django.views.decorators.http import require_POST

from apps.accounts.models import User, UserProfileDocument, record_audit_log
from apps.accounts.profile_service import (
    ProfileValidationError,
    can_view_user_profile_assets,
    can_view_user_profile_page,
    validate_and_prepare_avatar,
    validate_and_prepare_cv_file,
    validate_and_prepare_profile_document,
)

VALID_PROFILE_TABS = {'info', 'avatar', 'cv', 'signing', 'security'}


def _redirect_profile_tab(tab: str = 'info'):
    safe_tab = tab if tab in VALID_PROFILE_TABS else 'info'
    return redirect(f"{reverse('accounts:profile')}?tab={safe_tab}")


def _safe_delete_storage_file(file_field):
    if not file_field or not getattr(file_field, 'name', ''):
        return
    try:
        storage = file_field.storage
        name = file_field.name
        if name and storage.exists(name):
            storage.delete(name)
    except Exception:
        pass


def _parse_optional_date(raw_val: str):
    raw_val = (raw_val or '').strip()
    if not raw_val:
        return None
    try:
        return date.fromisoformat(raw_val)
    except ValueError:
        return None


def build_profile_page_extra_context(user: User, active_tab: str = 'info') -> dict:
    """Supplemental profile context merged into profile_view alongside branding context."""
    docs = list(user.profile_documents.all().order_by('-uploaded_at'))
    safe_tab = active_tab if active_tab in VALID_PROFILE_TABS else 'info'
    return {
        'active_tab': safe_tab,
        'profile_completion': user.profile_completion,
        'profile_documents': docs,
        'profile_documents_count': len(docs),
        'qualification_choices': User.AcademicQualification.choices,
        'visibility_choices': User.ProfileVisibility.choices,
        'doc_category_choices': UserProfileDocument.DocumentCategory.choices,
    }


@login_required
@require_POST
def profile_update_info(request):
    """
    Allows any authenticated user to update ONLY their whitelisted personal, contact,
    and academic/professional profile fields. Sovereign fields (role, institution,
    college, approval_status, is_superuser, is_certified_evaluator) are strictly ignored.
    """
    user = request.user
    first_name = (request.POST.get('first_name') or '').strip()[:150]
    last_name = (request.POST.get('last_name') or '').strip()[:150]
    email = (request.POST.get('email') or '').strip()[:254]
    phone = (request.POST.get('phone') or '').strip()[:20]
    national_id = (request.POST.get('national_id') or '').strip()[:30]
    academic_title = (request.POST.get('academic_title') or '').strip()[:50]
    job_title = (request.POST.get('job_title') or '').strip()[:120]
    highest_degree = (request.POST.get('highest_degree') or '').strip()
    specialization = (request.POST.get('specialization') or '').strip()[:150]
    years_raw = (request.POST.get('years_of_experience') or '').strip()
    city = (request.POST.get('city') or '').strip()[:80]
    bio = (request.POST.get('bio') or '').strip()[:2000]
    academic_profile_url = (request.POST.get('academic_profile_url') or '').strip()[:300]

    if not first_name:
        messages.error(request, "الاسم الأول مطلوب ولا يمكن تركه فارغاً.")
        return _redirect_profile_tab('info')

    if email:
        try:
            validate_email(email)
        except ValidationError:
            messages.error(request, "صيغة البريد الإلكتروني غير صحيحة.")
            return _redirect_profile_tab('info')
        if User.objects.filter(email__iexact=email).exclude(pk=user.pk).exists():
            messages.error(request, "هذا البريد الإلكتروني مستخدم مسبقاً من حساب آخر.")
            return _redirect_profile_tab('info')

    valid_degrees = {''} | set(User.AcademicQualification.values)
    if highest_degree not in valid_degrees:
        messages.error(request, "المؤهل العلمي المختار غير صالح.")
        return _redirect_profile_tab('info')

    years_val = None
    if years_raw != '':
        try:
            years_val = int(years_raw)
            if years_val < 0 or years_val > 70:
                raise ValueError
        except ValueError:
            messages.error(request, "سنوات الخبرة يجب أن تكون رقماً صحيحاً بين 0 و 70.")
            return _redirect_profile_tab('info')

    if academic_profile_url:
        validator = URLValidator(schemes=['http', 'https'])
        try:
            validator(academic_profile_url)
        except ValidationError:
            messages.error(request, "الرابط الأكاديمي غير صالح (يجب أن يبدأ بـ https:// أو http://).")
            return _redirect_profile_tab('info')

    user.first_name = first_name
    user.last_name = last_name
    user.email = email
    user.phone = phone
    user.national_id = national_id
    user.academic_title = academic_title
    user.job_title = job_title
    user.highest_degree = highest_degree
    user.specialization = specialization
    user.years_of_experience = years_val
    user.city = city
    user.bio = bio
    user.academic_profile_url = academic_profile_url
    user.profile_updated_at = timezone.now()
    user.save(update_fields=[
        'first_name', 'last_name', 'email', 'phone', 'national_id',
        'academic_title', 'job_title', 'highest_degree', 'specialization',
        'years_of_experience', 'city', 'bio', 'academic_profile_url',
        'profile_updated_at',
    ])

    record_audit_log(
        user=user,
        action='PROFILE_INFO_UPDATED',
        target_model='User',
        target_id=user.pk,
        details=f"قام المستخدم (@{user.username}) بتحديث بياناته الشخصية والأكاديمية في الملف الشخصي.",
        request=request,
    )
    messages.success(request, "تم حفظ وتحديث بياناتك الشخصية والأكاديمية بنجاح.")
    return _redirect_profile_tab('info')


@login_required
@require_POST
def profile_upload_avatar(request):
    user = request.user
    uploaded = request.FILES.get('profile_photo')
    try:
        clean_file = validate_and_prepare_avatar(uploaded, user_id=user.pk)
    except ProfileValidationError as exc:
        messages.error(request, str(exc))
        return _redirect_profile_tab('avatar')

    _safe_delete_storage_file(user.profile_photo)
    user.profile_photo.save(clean_file.name, clean_file, save=False)
    user.profile_updated_at = timezone.now()
    user.save(update_fields=['profile_photo', 'profile_updated_at'])

    record_audit_log(
        user=user,
        action='PROFILE_AVATAR_UPDATED',
        target_model='User',
        target_id=user.pk,
        details=f"قام المستخدم (@{user.username}) بتحديث صورته الشخصية.",
        request=request,
    )
    messages.success(request, "تم رفع وتحديث صورتك الشخصية بنجاح.")
    return _redirect_profile_tab('avatar')


@login_required
@require_POST
def profile_delete_avatar(request):
    user = request.user
    if user.has_profile_photo:
        _safe_delete_storage_file(user.profile_photo)
        user.profile_photo = None
        user.profile_updated_at = timezone.now()
        user.save(update_fields=['profile_photo', 'profile_updated_at'])
        record_audit_log(
            user=user,
            action='PROFILE_AVATAR_DELETED',
            target_model='User',
            target_id=user.pk,
            details=f"قام المستخدم (@{user.username}) بإزالة صورته الشخصية.",
            request=request,
        )
        messages.info(request, "تمت إزالة الصورة الشخصية بنجاح.")
    return _redirect_profile_tab('avatar')


@login_required
@require_POST
def profile_upload_cv(request):
    user = request.user
    uploaded = request.FILES.get('cv_file')
    visibility = (request.POST.get('cv_visibility') or User.ProfileVisibility.AUTHORIZED_LEADERS).strip()
    if visibility not in set(User.ProfileVisibility.values):
        visibility = User.ProfileVisibility.AUTHORIZED_LEADERS

    try:
        clean_file, orig_name, size_bytes = validate_and_prepare_cv_file(uploaded, user_id=user.pk)
    except ProfileValidationError as exc:
        messages.error(request, str(exc))
        return _redirect_profile_tab('cv')

    _safe_delete_storage_file(user.cv_file)
    user.cv_file.save(clean_file.name, clean_file, save=False)
    user.cv_original_filename = orig_name
    user.cv_size_bytes = size_bytes
    user.cv_visibility = visibility
    user.cv_updated_at = timezone.now()
    user.profile_updated_at = timezone.now()
    user.save(update_fields=[
        'cv_file', 'cv_original_filename', 'cv_size_bytes',
        'cv_visibility', 'cv_updated_at', 'profile_updated_at',
    ])

    record_audit_log(
        user=user,
        action='PROFILE_CV_UPDATED',
        target_model='User',
        target_id=user.pk,
        details=f"قام المستخدم (@{user.username}) برفع/تحديث ملف السيرة الذاتية ({orig_name}) بخصوصية ({visibility}).",
        request=request,
    )
    messages.success(request, f"تم حفظ ملف السيرة الذاتية ({orig_name}) بنجاح.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_update_cv_visibility(request):
    user = request.user
    visibility = (request.POST.get('cv_visibility') or '').strip()
    if visibility not in set(User.ProfileVisibility.values):
        messages.error(request, "خيار الخصوصية غير صالح.")
        return _redirect_profile_tab('cv')

    user.cv_visibility = visibility
    user.profile_updated_at = timezone.now()
    user.save(update_fields=['cv_visibility', 'profile_updated_at'])

    record_audit_log(
        user=user,
        action='PROFILE_CV_VISIBILITY_UPDATED',
        target_model='User',
        target_id=user.pk,
        details=f"عدّل المستخدم (@{user.username}) خصوصية السيرة الذاتية إلى ({visibility}).",
        request=request,
    )
    messages.success(request, "تم تحديث إعداد خصوصية السيرة الذاتية بنجاح.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_delete_cv(request):
    user = request.user
    if user.has_cv:
        _safe_delete_storage_file(user.cv_file)
        user.cv_file = None
        user.cv_original_filename = ''
        user.cv_size_bytes = 0
        user.cv_updated_at = None
        user.profile_updated_at = timezone.now()
        user.save(update_fields=[
            'cv_file', 'cv_original_filename', 'cv_size_bytes',
            'cv_updated_at', 'profile_updated_at',
        ])
        record_audit_log(
            user=user,
            action='PROFILE_CV_DELETED',
            target_model='User',
            target_id=user.pk,
            details=f"قام المستخدم (@{user.username}) بحذف ملف السيرة الذاتية.",
            request=request,
        )
        messages.info(request, "تم حذف ملف السيرة الذاتية بنجاح.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_upload_document(request):
    user = request.user
    title = (request.POST.get('title') or '').strip()[:200]
    category = (request.POST.get('category') or UserProfileDocument.DocumentCategory.OTHER).strip()
    issuing_authority = (request.POST.get('issuing_authority') or '').strip()[:150]
    issue_date = _parse_optional_date(request.POST.get('issue_date'))
    expiry_date = _parse_optional_date(request.POST.get('expiry_date'))
    notes = (request.POST.get('notes') or '').strip()[:1000]
    visibility = (request.POST.get('visibility') or '').strip()

    if not title:
        messages.error(request, "يرجى إدخال عنوان الوثيقة.")
        return _redirect_profile_tab('cv')

    if category not in set(UserProfileDocument.DocumentCategory.values):
        category = UserProfileDocument.DocumentCategory.OTHER

    if visibility not in set(User.ProfileVisibility.values):
        visibility = (
            User.ProfileVisibility.PRIVATE
            if category == UserProfileDocument.DocumentCategory.IDENTITY_DOC
            else User.ProfileVisibility.AUTHORIZED_LEADERS
        )

    uploaded = request.FILES.get('document_file')
    try:
        clean_file, orig_name, size_bytes = validate_and_prepare_profile_document(uploaded, user_id=user.pk)
    except ProfileValidationError as exc:
        messages.error(request, str(exc))
        return _redirect_profile_tab('cv')

    doc = UserProfileDocument.objects.create(
        user=user,
        category=category,
        title=title,
        issuing_authority=issuing_authority,
        issue_date=issue_date,
        expiry_date=expiry_date,
        notes=notes,
        file=clean_file,
        original_filename=orig_name,
        file_size_bytes=size_bytes,
        visibility=visibility,
    )
    user.profile_updated_at = timezone.now()
    user.save(update_fields=['profile_updated_at'])

    record_audit_log(
        user=user,
        action='PROFILE_DOCUMENT_UPLOADED',
        target_model='UserProfileDocument',
        target_id=doc.pk,
        details=f"رفع المستخدم (@{user.username}) وثيقة شخصية [{doc.get_category_display()}]: {doc.title} ({visibility}).",
        request=request,
    )
    messages.success(request, f"تم إضافة الوثيقة «{doc.title}» إلى محفظة وثائقك بنجاح.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_toggle_document_visibility(request, doc_id):
    doc = get_object_or_404(UserProfileDocument, pk=doc_id, user=request.user)
    if doc.visibility == User.ProfileVisibility.PRIVATE:
        doc.visibility = User.ProfileVisibility.AUTHORIZED_LEADERS
    else:
        doc.visibility = User.ProfileVisibility.PRIVATE
    doc.save(update_fields=['visibility', 'updated_at'])

    record_audit_log(
        user=request.user,
        action='PROFILE_DOCUMENT_VISIBILITY_UPDATED',
        target_model='UserProfileDocument',
        target_id=doc.pk,
        details=f"بدّل المستخدم (@{request.user.username}) خصوصية الوثيقة «{doc.title}» إلى ({doc.visibility}).",
        request=request,
    )
    messages.success(request, f"تم تحديث خصوصية الوثيقة «{doc.title}» إلى: {doc.get_visibility_display()}.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_delete_document(request, doc_id):
    doc = get_object_or_404(UserProfileDocument, pk=doc_id, user=request.user)
    title = doc.title
    _safe_delete_storage_file(doc.file)
    doc.delete()

    record_audit_log(
        user=request.user,
        action='PROFILE_DOCUMENT_DELETED',
        target_model='UserProfileDocument',
        target_id=doc_id,
        details=f"حذف المستخدم (@{request.user.username}) الوثيقة الشخصية «{title}».",
        request=request,
    )
    messages.info(request, f"تم حذف الوثيقة «{title}» من ملفك الشخصي.")
    return _redirect_profile_tab('cv')


@login_required
@require_POST
def profile_change_password(request):
    user = request.user
    current_password = request.POST.get('current_password') or ''
    new_password = request.POST.get('new_password') or ''
    confirm_password = request.POST.get('confirm_password') or ''

    if not user.check_password(current_password):
        messages.error(request, "كلمة المرور الحالية غير صحيحة.")
        return _redirect_profile_tab('security')

    from apps.accounts.middleware import validate_password_strength
    pwd_ok, pwd_err = validate_password_strength(new_password)
    if not pwd_ok:
        messages.error(request, pwd_err)
        return _redirect_profile_tab('security')

    if new_password != confirm_password:
        messages.error(request, "كلمتا المرور الجديدتان غير متطابقتين.")
        return _redirect_profile_tab('security')

    if new_password == current_password:
        messages.error(request, "يرجى اختيار كلمة مرور جديدة مختلفة عن كلمة المرور الحالية.")
        return _redirect_profile_tab('security')

    user.set_password(new_password)
    user.save(update_fields=['password'])
    update_session_auth_hash(request, user)

    record_audit_log(
        user=user,
        action='PROFILE_PASSWORD_CHANGED',
        target_model='User',
        target_id=user.pk,
        details=f"قام المستخدم (@{user.username}) بتغيير كلمة المرور الخاصة بحسابه بنجاح.",
        request=request,
    )
    messages.success(request, "تم تغيير كلمة المرور بنجاح مع الإبقاء على جلستك الحالية نشطة.")
    return _redirect_profile_tab('security')


@login_required
def profile_printable_cv_view(request, user_id=None):
    """
    Renders a clean, official printable auto-generated CV based on the user's profile data,
    photo, and permitted documents. Works for self (/profile/cv/print/) or authorized leaders.
    """
    if user_id is None:
        target_user = request.user
    else:
        target_user = get_object_or_404(User.objects.select_related('institution', 'college'), pk=user_id)
        if not can_view_user_profile_page(request.user, target_user):
            return HttpResponseForbidden("غير مصرح لك بالاطلاع على السيرة الذاتية لهذا المستخدم.")

    all_docs = list(target_user.profile_documents.all().order_by('category', '-issue_date', '-uploaded_at'))
    visible_docs = [
        d for d in all_docs
        if can_view_user_profile_assets(request.user, target_user, d.visibility)
    ]
    can_see_cv_file = target_user.has_cv and can_view_user_profile_assets(
        request.user, target_user, target_user.cv_visibility
    )

    return render(request, 'accounts/profile_printable_cv.html', {
        'target_user': target_user,
        'visible_documents': visible_docs,
        'can_see_cv_file': can_see_cv_file,
        'is_self_view': request.user.pk == target_user.pk,
    })


@login_required
def user_official_dossier_view(request, user_id):
    """
    Read-only Official User/Expert Dossier for authorized leadership (Council Chairman,
    SecGen, DG Evaluation/Quality/Accreditation, University President for own staff,
    College Dean for own college staff, System Admin/IT Director).
    Strictly filters out PRIVATE CV/documents from anyone other than owner & System Admin.
    """
    target_user = get_object_or_404(User.objects.select_related('institution', 'college'), pk=user_id)
    if not can_view_user_profile_page(request.user, target_user):
        record_audit_log(
            user=request.user,
            action='USER_DOSSIER_ACCESS_DENIED',
            target_model='User',
            target_id=target_user.pk,
            details=f"منع وصول المستخدم (@{request.user.username}) إلى الملف الشخصي للمستخدم (@{target_user.username}).",
            request=request,
        )
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على الملف الشخصي لهذا المستخدم.")

    all_docs = list(target_user.profile_documents.all().order_by('-uploaded_at'))
    visible_docs = [
        d for d in all_docs
        if can_view_user_profile_assets(request.user, target_user, d.visibility)
    ]
    can_see_cv_file = target_user.has_cv and can_view_user_profile_assets(
        request.user, target_user, target_user.cv_visibility
    )

    return render(request, 'accounts/user_official_dossier.html', {
        'target_user': target_user,
        'visible_documents': visible_docs,
        'can_see_cv_file': can_see_cv_file,
        'is_self_view': request.user.pk == target_user.pk,
    })
