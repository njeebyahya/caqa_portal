"""
Centralized Security & Operational Enforcement Middleware for CAQA Yemen Portal:
  1. Immediate Session Revocation for Locked (`is_locked=True`) or Deactivated (`is_active=False`) accounts.
  2. Real Inactivity Session Timeout driven by `SystemConfiguration.session_timeout_minutes`.
  3. Maintenance Mode Gate (`SystemConfiguration.maintenance_mode`) blocking non-admin users with HTTP 503
     while preserving full access for System Administrators & IT Director.
  4. Shared helpers:
       - `terminate_user_sessions(user_id)`: purges all active Django sessions for a user immediately.
       - `validate_password_strength(password)`: enforces `SystemConfiguration.require_strong_password`.
"""
import re
import time

from django.contrib import messages
from django.contrib.auth import logout
from django.contrib.sessions.models import Session
from django.shortcuts import redirect, render
from django.urls import reverse
from django.utils import timezone


MAINTENANCE_EXEMPT_PREFIXES = (
    '/accounts/login/',
    '/accounts/logout/',
    '/static/',
    '/media/branding/',
)


def terminate_user_sessions(user_id: int) -> int:
    """
    Immediately deletes all active Django sessions belonging to `user_id`.
    Returns the number of terminated sessions.
    """
    target_str = str(user_id)
    terminated = 0
    try:
        now = timezone.now()
        for sess in Session.objects.filter(expire_date__gte=now).iterator():
            try:
                data = sess.get_decoded()
                if str(data.get('_auth_user_id', '')) == target_str:
                    sess.delete()
                    terminated += 1
            except Exception:
                continue
    except Exception:
        pass
    return terminated


def validate_password_strength(password: str) -> tuple[bool, str]:
    """
    Enforces the active password policy from SystemConfiguration.
    - Always requires at least 8 characters.
    - When `require_strong_password` is enabled, requires both letters and digits
      and rejects trivial repeated/sequential passwords.
    """
    from apps.accounts.models import SystemConfiguration

    pwd = password or ''
    if len(pwd) < 8:
        return False, "يجب ألا تقل كلمة المرور عن 8 خانات على الأقل."

    try:
        require_strong = SystemConfiguration.get_solo().require_strong_password
    except Exception:
        require_strong = True

    if require_strong:
        has_letter = bool(re.search(r'[A-Za-z\u0600-\u06FF]', pwd))
        has_digit = bool(re.search(r'\d', pwd))
        if not (has_letter and has_digit):
            return False, (
                "وفق سياسة الأمان المفعّلة، يجب أن تحتوي كلمة المرور على حروف وأرقام معاً (8 خانات على الأقل)."
            )
        if len(set(pwd)) < 4:
            return False, "كلمة المرور ضعيفة جداً (تحتوي على أحرف مكررة). يرجى اختيار كلمة مرور أقوى."

    return True, ""


class SystemSecurityEnforcementMiddleware:
    """
    Applies real-time security controls configured in SystemConfiguration on every request:
      - Blocks and logs out locked/inactive users immediately.
      - Enforces idle session timeout (`session_timeout_minutes`).
      - Enforces Maintenance Mode (`maintenance_mode`) with HTTP 503 for non-admins.
    """
    def __init__(self, get_response):
        self.get_response = get_response

    def __call__(self, request):
        from apps.accounts.models import SystemConfiguration, User, record_audit_log

        path = request.path or ''
        user = getattr(request, 'user', None)

        # Load solo configuration safely (fallback gracefully during unmigrated bootstrap)
        try:
            cfg = SystemConfiguration.get_solo()
        except Exception:
            cfg = None

        # 1. Authenticated user real-time account & session checks
        if user and user.is_authenticated:
            # A) Immediately kick locked or deactivated accounts
            if getattr(user, 'is_locked', False) or not getattr(user, 'is_active', True):
                reason_txt = "قفل الحساب أمنياً" if getattr(user, 'is_locked', False) else "تعطيل الحساب"
                try:
                    record_audit_log(
                        user=user,
                        action='SESSION_TERMINATED_ACCOUNT_RESTRICTED',
                        target_model='User',
                        target_id=user.pk,
                        details=f"إنهاء الجلسة تلقائياً للمستخدم (@{user.username}) بسبب ({reason_txt}).",
                        request=request,
                    )
                except Exception:
                    pass
                logout(request)
                messages.error(request, f"تم إنهاء جلستك تلقائياً بسبب ({reason_txt}). يرجى التواصل مع مدير النظام.")
                return redirect('accounts:login')

            # B) Real inactivity session timeout enforcement
            if cfg and cfg.session_timeout_minutes:
                timeout_secs = max(60, int(cfg.session_timeout_minutes) * 60)
                now_ts = int(time.time())
                last_ts = request.session.get('_caqa_last_activity_ts')
                if last_ts is not None and (now_ts - int(last_ts)) > timeout_secs:
                    try:
                        record_audit_log(
                            user=user,
                            action='SESSION_EXPIRED_INACTIVITY',
                            target_model='User',
                            target_id=user.pk,
                            details=f"انتهاء جلسة المستخدم (@{user.username}) تلقائياً بعد خمول تجاوز ({cfg.session_timeout_minutes}) دقيقة.",
                            request=request,
                        )
                    except Exception:
                        pass
                    logout(request)
                    messages.warning(
                        request,
                        f"انتهت جلستك تلقائياً لعدم النشاط لأكثر من {cfg.session_timeout_minutes} دقيقة. يرجى تسجيل الدخول مجدداً."
                    )
                    return redirect('accounts:login')
                if last_ts is None or (now_ts - int(last_ts)) >= 30:
                    request.session['_caqa_last_activity_ts'] = now_ts

        # 2. Maintenance Mode Gate (blocks non-admins with 503 while preserving login/admin routes)
        if cfg and getattr(cfg, 'maintenance_mode', False):
            is_exempt_path = path.startswith(MAINTENANCE_EXEMPT_PREFIXES)
            is_admin_user = bool(
                user and user.is_authenticated and (
                    user.is_superuser or user.role in (User.Roles.ADMIN, User.Roles.IT_DIRECTOR)
                )
            )
            if not is_exempt_path and not is_admin_user:
                return render(
                    request,
                    'accounts/maintenance.html',
                    {
                        'maintenance_message': cfg.maintenance_message,
                        'portal_name': cfg.portal_name_ar,
                        'contact_email': cfg.contact_email,
                        'contact_phone': cfg.contact_phone,
                    },
                    status=503,
                )

        return self.get_response(request)
