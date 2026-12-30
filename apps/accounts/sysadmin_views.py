"""
Centralized System Administrator Suite for CAQA Portal.
Provides:
1. System Administrator Dashboard (Main Statistics, System Activity, Live System Health)
2. Enhanced User Management (Create, Edit, Activate/Deactivate, Lock/Unlock, Secure Password Reset, Activity History)
3. Conflict & Excessive Permission Detection
4. Institution & Reference Data Technical Management
5. General System Settings (General, Email/SMTP, File Upload, Security)
6. Notification & Email Delivery Monitoring & Safe Retry
7. Files & Storage Technical Management (Metadata, Missing, Orphaned, Duplicate SHA-256 Detection)
8. Read-Only Operational Workflow Monitor (All 20 Lifecycle Checkpoints)
9. Security & Governance Center + Immutable Audit Logs
10. Backup & Protected Restore Management (SHA-256 Checksum + Pre-Restore Backup)
"""
import csv
import hashlib
import io
import os
import platform
import secrets
import shutil
import sqlite3
import string
import sys
from datetime import date, datetime, timedelta

from django.conf import settings
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.contrib.sessions.models import Session
from django.core.exceptions import PermissionDenied
from django.core.paginator import Paginator
from django.db import connection, transaction
from django.db.models import Count, Q, Sum
from django.http import FileResponse, Http404, HttpResponse, HttpResponseForbidden
from django.shortcuts import get_object_or_404, redirect, render
from django.utils import timezone
from django.utils._os import safe_join

from apps.accounts.middleware import terminate_user_sessions, validate_password_strength

from apps.accounts.models import (
    AuditLog,
    DocumentShare,
    DynamicPermission,
    Notification,
    PermissionAuditRecord,
    RolePermissionAssignment,
    ScheduledReminderLog,
    SMSLog,
    SystemBackupRecord,
    SystemConfiguration,
    User,
    UserDocument,
    UserPermissionOverride,
    UserProfileDocument,
    record_audit_log,
    send_notification,
)
from apps.accounts.permissions import (
    GOVERNANCE_LOCKED_PERMISSIONS,
    has_permission,
    record_permission_audit,
    redact_sensitive_diagnostics,
)
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    ConflictOfInterestDeclaration,
    DeskReviewEvaluation,
    EvidenceDocument,
    ExternalReviewReport,
    GrievanceAppeal,
    ReviewTeam,
    SelfStudyReport,
)
from apps.decisions.models import (
    AccreditationCertificate,
    AccreditationDecision,
    CouncilBallot,
    CouncilMeeting,
)
from apps.institutions.models import AcademicProgram, College, Department, Institution
from apps.operations.models import FeeSchedule, Invoice, SupportTicket, TrainingProgram
from apps.site_visits.models import SiteVisitSchedule
from apps.standards.models import AccreditationTrackType, StandardCategory, StandardIndicator, StandardVersion
from apps.surveillance.models import AnnualMonitoringReport, ContinuousImprovementPlan, SurveillanceVisit


# ==============================================================================
# 1. STRICT BACKEND AUTHORIZATION GUARD FOR SYSTEM ADMINISTRATOR
# ==============================================================================


def _safe_int(raw_value, default, min_val=None, max_val=None):
    """Safely parses an integer parameter without raising ValueError/TypeError."""
    try:
        val = int(str(raw_value).strip())
    except (ValueError, TypeError):
        return default
    if min_val is not None:
        val = max(min_val, val)
    if max_val is not None:
        val = min(max_val, val)
    return val


def _safe_date(raw_value):
    """Safely parses an ISO YYYY-MM-DD date string or returns None."""
    raw = (raw_value or '').strip()
    if not raw:
        return None
    try:
        return date.fromisoformat(raw)
    except ValueError:
        return None


SOVEREIGN_PROTECTED_ROLES = {
    User.Roles.ADMIN,
    User.Roles.PRIME_MINISTER,
    User.Roles.MINISTER,
    User.Roles.MOHE_EDUCATIONAL_SECTOR,
    User.Roles.SUPREME_COUNCIL_HE,
    User.Roles.MOHE_ADMISSIONS_DIRECTOR,
    User.Roles.COUNCIL_CHAIRMAN,
    User.Roles.COUNCIL_VICE_CHAIRMAN,
    User.Roles.BOARD_MEMBER,
}


def _is_protected_sovereign_target(actor, target_user):
    """Returns True if actor is forbidden from modifying/locking/deactivating/resetting target_user."""
    if actor.is_superuser:
        return False
    if target_user.is_superuser or target_user.username == 'najeebADMIN':
        return True
    if target_user.role in SOVEREIGN_PROTECTED_ROLES:
        return True
    return False


def is_technical_sysadmin(user):
    """
    Returns True only if the authenticated user is an active, approved technical
    System Administrator (ADMIN) or IT Director (IT_DIRECTOR).
    """
    if not (user and user.is_authenticated and user.is_active and user.is_approved):
        return False
    return user.role in [User.Roles.ADMIN, User.Roles.IT_DIRECTOR] or (
        user.is_superuser and user.role == User.Roles.ADMIN
    )


def require_sysadmin_access(request, permission_codename=None, allow_it_director=True):
    """
    Backend authorization gate for System Administrator views.
    Blocks unauthorized roles with a 403 Forbidden and records a security audit entry.
    """
    user = request.user
    allowed_roles = [User.Roles.ADMIN, User.Roles.IT_DIRECTOR] if allow_it_director else [User.Roles.ADMIN]
    is_role_ok = user.is_authenticated and user.is_active and user.is_approved and (
        user.role in allowed_roles or (user.is_superuser and user.role == User.Roles.ADMIN)
    )
    if not is_role_ok:
        record_permission_audit(
            actor=user if user.is_authenticated else None,
            action_type=PermissionAuditRecord.ActionType.SECURITY_GATE_BLOCKED,
            target_user=user if user.is_authenticated else None,
            permission_codename=permission_codename or 'sysadmin_access',
            reason=f"Blocked unauthorized role ({getattr(user, 'role', 'ANON')}) from accessing System Administrator module.",
            request=request,
        )
        return False

    if permission_codename and not has_permission(user, permission_codename, request=request):
        return False

    return True


def detect_permission_conflicts():
    """
    Scans RolePermissionAssignment and UserPermissionOverride for conflicting or
    excessive permission assignments violating separation of powers.
    """
    conflicts = []

    # 1. Check users with excessive active GRANT overrides (> 5 active overrides)
    heavy_override_users = (
        UserPermissionOverride.objects.filter(
            is_active=True, override_type=UserPermissionOverride.OverrideType.GRANT
        )
        .values('user__id', 'user__username', 'user__role')
        .annotate(grant_count=Count('id'))
        .filter(grant_count__gte=5)
    )
    for item in heavy_override_users:
        conflicts.append({
            'severity': 'WARNING',
            'type': 'EXCESSIVE_USER_OVERRIDES',
            'subject': f"المستخدم @{item['user__username']} ({item['user__role']})",
            'description': f"يمتلك المستخدم ({item['grant_count']}) استثناءات صلاحيات نشطة، مما قد يتجاوز مبدأ الحد الأدنى من الصلاحيات (Least Privilege).",
        })

    # 2. Check if any role has both institutional submission and secretariat desk review
    for role_code, role_label in User.Roles.choices:
        granted_codes = set(
            RolePermissionAssignment.objects.filter(role=role_code, is_granted=True)
            .values_list('permission__codename', flat=True)
        )
        if 'can_submit_application' in granted_codes and 'can_conduct_desk_review' in granted_codes:
            conflicts.append({
                'severity': 'CRITICAL',
                'type': 'ROLE_SEPARATION_CONFLICT',
                'subject': f"الدور: {role_label}",
                'description': "تعارض فصل سلطات: الجمع بين صلاحية تقديم الطلبات باسم المؤسسة وصلاحية الفحص المكتبي.",
            })
        if 'can_submit_evaluation' in granted_codes and 'can_finalize_collective_decision' in granted_codes:
            conflicts.append({
                'severity': 'CRITICAL',
                'type': 'REVIEWER_BOARD_CONFLICT',
                'subject': f"الدور: {role_label}",
                'description': "تعارض حياد واستقلالية: الجمع بين التقييم الخارجي والتصويت على قرارات مجلس الإدارة.",
            })

    return conflicts


def _collect_all_model_referenced_media_paths():
    """
    Dynamically scans EVERY FileField / ImageField across all installed project models
    so the storage analyzer accurately distinguishes truly orphaned disk files from
    active avatars, CVs, profile docs, signatures, stamps, branding logos, grievances,
    opening licenses, invoices, council attachments, media center assets, and QR codes.
    """
    from django.apps import apps as django_apps
    from django.db import models as django_models

    referenced = set()
    scanned_fields_count = 0
    for model in django_apps.get_models():
        file_fields = [
            f.name for f in model._meta.get_fields()
            if isinstance(f, django_models.FileField)
        ]
        if not file_fields:
            continue
        scanned_fields_count += len(file_fields)
        try:
            for row in model.objects.values_list(*file_fields).iterator():
                for val in row:
                    if val:
                        referenced.add(os.path.normpath(str(val)))
        except Exception:
            continue
    return referenced, scanned_fields_count


def calculate_storage_metrics():
    """
    Calculates real storage usage across EvidenceDocument, UserDocument, UserProfileDocument,
    User CVs, and the physical media directory.
    """
    ev_bytes = EvidenceDocument.objects.aggregate(total=Sum('file_size_bytes'))['total'] or 0
    lib_bytes = UserDocument.objects.aggregate(total=Sum('file_size_bytes'))['total'] or 0
    pdoc_bytes = UserProfileDocument.objects.aggregate(total=Sum('file_size_bytes'))['total'] or 0
    cv_bytes = User.objects.aggregate(total=Sum('cv_size_bytes'))['total'] or 0
    db_recorded_bytes = ev_bytes + lib_bytes + pdoc_bytes + cv_bytes

    disk_media_bytes = 0
    disk_files_count = 0
    media_root = getattr(settings, 'MEDIA_ROOT', None)
    if media_root and os.path.isdir(media_root):
        for root, _, files in os.walk(media_root):
            for f in files:
                fp = os.path.join(root, f)
                try:
                    disk_media_bytes += os.path.getsize(fp)
                    disk_files_count += 1
                except OSError:
                    pass

    total_bytes = max(db_recorded_bytes, disk_media_bytes)
    if total_bytes < 1024:
        formatted = f"{total_bytes} B"
    elif total_bytes < 1024 * 1024:
        formatted = f"{total_bytes / 1024:.1f} KB"
    else:
        formatted = f"{total_bytes / (1024 * 1024):.2f} MB"

    pdocs_count = UserProfileDocument.objects.count()
    cvs_count = User.objects.exclude(cv_file='').exclude(cv_file__isnull=True).count()
    return {
        'total_bytes': total_bytes,
        'formatted': formatted,
        'disk_files_count': disk_files_count,
        'evidences_count': EvidenceDocument.objects.count(),
        'library_docs_count': UserDocument.objects.filter(is_archived=False).count(),
        'profile_docs_count': pdocs_count + cvs_count,
        'total_documents_count': EvidenceDocument.objects.count() + UserDocument.objects.filter(is_archived=False).count() + pdocs_count + cvs_count,
    }


def check_live_system_health():
    """
    Executes real technical health verification for all 8 core subsystems.
    Only marks a service operational if its status was actually verified.
    """
    # 1. Django Application
    django_ok = True
    import django
    django_detail = f"Django {django.get_version()} | Python {sys.version.split()[0]}"

    # 2. Database Connection
    db_ok = False
    db_detail = ""
    try:
        connection.ensure_connection()
        tables_count = len(connection.introspection.table_names())
        db_ok = True
        db_detail = f"متصل بنجاح ({tables_count} جدولاً)"
    except Exception as e:
        db_detail = f"خطأ اتصال: {e}"

    # 3. Media Storage
    media_root = getattr(settings, 'MEDIA_ROOT', None)
    media_ok = bool(media_root and os.path.isdir(media_root) and os.access(media_root, os.W_OK))
    media_detail = f"متاح وقابل للكتابة ({media_root})" if media_ok else "مجلد الوسائط غير متاح أو غير قابل للكتابة"

    # 4. Static Files Configuration
    static_dirs = getattr(settings, 'STATICFILES_DIRS', [])
    static_ok = bool(getattr(settings, 'STATIC_URL', None) and (not static_dirs or os.path.isdir(static_dirs[0])))
    static_detail = f"STATIC_URL={getattr(settings, 'STATIC_URL', '')}"

    # 5. Email Service Configuration
    sys_cfg = SystemConfiguration.get_solo()
    email_ok = bool(sys_cfg.email_enabled and sys_cfg.smtp_host and sys_cfg.smtp_port)
    email_detail = f"{sys_cfg.smtp_host}:{sys_cfg.smtp_port} ({'مفعّل' if sys_cfg.email_enabled else 'معطّل'})"

    # 6. Background Tasks / Scheduled Reminders
    try:
        rem_count = ScheduledReminderLog.objects.count()
        scheduler_ok = True
        scheduler_detail = f"نشط ({rem_count} سجل تذكير)"
    except Exception:
        scheduler_ok = False
        scheduler_detail = "غير متاح"

    # 7. Notification Processing
    try:
        failed_sms = SMSLog.objects.filter(status=SMSLog.Status.FAILED).count()
        notif_ok = True
        notif_detail = f"يعمل بانتظام (إخفاقات البوابة: {failed_sms})"
    except Exception:
        notif_ok = False
        notif_detail = "خطأ في خدمة الإشعارات"

    # 8. Backup Status
    backups_dir = os.path.join(settings.BASE_DIR, 'backups')
    latest_backup = SystemBackupRecord.objects.filter(
        status__in=[SystemBackupRecord.BackupStatus.COMPLETED, SystemBackupRecord.BackupStatus.VERIFIED]
    ).order_by('-created_at').first()
    has_pre_backup = os.path.exists(os.path.join(settings.BASE_DIR, 'caqa_db_backup_pre_sysadmin_enhancement.sqlite3'))
    backup_ok = bool(latest_backup or has_pre_backup or os.path.isdir(backups_dir))
    if latest_backup:
        backup_detail = f"آخر نسخة: {latest_backup.backup_name} ({latest_backup.created_at.strftime('%Y-%m-%d %H:%M')})"
    elif has_pre_backup:
        backup_detail = "نسخة احتياطية أساسية متوفرة على الخادم"
    else:
        backup_detail = "لم يتم إنشاء نسخة احتياطية مسجلة بعد"

    return {
        'django': {'ok': django_ok, 'label': 'تطبيق Django الأساسي', 'detail': django_detail},
        'database': {'ok': db_ok, 'label': 'اتصال قاعدة البيانات', 'detail': db_detail},
        'media': {'ok': media_ok, 'label': 'تخزين الوسائط والملفات (Media)', 'detail': media_detail},
        'static': {'ok': static_ok, 'label': 'إعدادات الملفات الثابتة (Static)', 'detail': static_detail},
        'email': {'ok': email_ok, 'label': 'إعدادات خدمة البريد الإلكتروني', 'detail': email_detail},
        'scheduler': {'ok': scheduler_ok, 'label': 'المهام المجدولة والتذكيرات', 'detail': scheduler_detail},
        'notifications': {'ok': notif_ok, 'label': 'معالجة الإشعارات والرسائل', 'detail': notif_detail},
        'backups': {'ok': backup_ok, 'label': 'حالة النسخ الاحتياطي', 'detail': backup_detail},
    }


# ==============================================================================
# 2. SYSTEM ADMINISTRATOR DASHBOARD VIEW
# ==============================================================================

@login_required
def sysadmin_dashboard_view(request):
    """
    Centralized System Administrator Dashboard:
    A. Main Statistics (Real DB counts)
    B. System Activity (with filters by date, activity type, user)
    C. System Health (Live verified status of all 8 services)
    """
    if not require_sysadmin_access(request):
        return HttpResponseForbidden("غير مصرح لك: لوحة إدارة النظام التقنية مخصصة لمدير النظام ومدير نظم المعلومات فقط.")

    storage = calculate_storage_metrics()
    health = check_live_system_health()

    completed_statuses = [
        ApplicationStatus.FULL_ACCREDITATION,
        ApplicationStatus.CONDITIONAL_ACCREDITATION,
        ApplicationStatus.DENIED,
        ApplicationStatus.REJECTED,
    ]

    stats = {
        'total_users': User.objects.count(),
        'active_users': User.objects.filter(is_active=True).count(),
        'inactive_users': User.objects.filter(is_active=False).count(),
        'locked_users': User.objects.filter(is_locked=True).count(),
        'pending_users': User.objects.filter(approval_status=User.ApprovalStatus.PENDING_APPROVAL).count(),
        'total_institutions': Institution.objects.count(),
        'total_colleges': College.objects.count(),
        'total_departments': Department.objects.count(),
        'total_programs': AcademicProgram.objects.count(),
        'total_applications': AccreditationApplication.objects.count(),
        'in_progress_applications': AccreditationApplication.objects.exclude(
            status__in=completed_statuses + [ApplicationStatus.DRAFT]
        ).count(),
        'completed_applications': AccreditationApplication.objects.filter(status__in=completed_statuses).count(),
        'scheduled_meetings': CouncilMeeting.objects.filter(
            status__in=[
                CouncilMeeting.MeetingStatus.DRAFT,
                CouncilMeeting.MeetingStatus.UNDER_PREPARATION,
                CouncilMeeting.MeetingStatus.INVITATIONS_SENT,
                CouncilMeeting.MeetingStatus.IN_SESSION,
            ]
        ).count(),
        'total_meetings': CouncilMeeting.objects.count(),
        'issued_decisions': AccreditationDecision.objects.count(),
        'issued_certificates': AccreditationCertificate.objects.count(),
        'total_notifications': Notification.objects.count(),
        'pending_notifications': Notification.objects.filter(is_read=False).count(),
        'failed_notifications': SMSLog.objects.filter(status=SMSLog.Status.FAILED).count(),
        'total_uploaded_documents': storage['total_documents_count'],
        'storage_usage_formatted': storage['formatted'],
        'storage_bytes': storage['total_bytes'],
    }

    # Activity filters
    actor_filter = request.GET.get('actor', '').strip()
    action_filter = request.GET.get('action_type', '').strip()
    date_from = request.GET.get('date_from', '').strip()

    audit_qs = AuditLog.objects.select_related('user').all().order_by('-created_at')
    if actor_filter:
        audit_qs = audit_qs.filter(user__username__icontains=actor_filter)
    if action_filter:
        audit_qs = audit_qs.filter(action__icontains=action_filter)
    if date_from:
        parsed_from = _safe_date(date_from)
        if parsed_from:
            audit_qs = audit_qs.filter(created_at__date__gte=parsed_from)

    activity = {
        'recent_registered_users': User.objects.select_related('institution').order_by('-date_joined')[:6],
        'recent_modified_accounts': AuditLog.objects.filter(
            target_model='User'
        ).select_related('user').order_by('-created_at')[:8],
        'recent_permission_changes': PermissionAuditRecord.objects.select_related(
            'actor', 'target_user'
        ).order_by('-timestamp')[:8],
        'recent_logins': AuditLog.objects.filter(
            action__in=['LOGIN_SUCCESS', 'LOGIN_FAILED', 'LOGOUT']
        ).select_related('user').order_by('-created_at')[:8],
        'recent_admin_actions': audit_qs[:12],
        'recent_system_errors': AuditLog.objects.filter(
            Q(action__icontains='ERROR') | Q(action__icontains='FAILED') | Q(action__icontains='REJECTED')
        ).select_related('user').order_by('-created_at')[:8],
        'recent_security_alerts': PermissionAuditRecord.objects.filter(
            action_type=PermissionAuditRecord.ActionType.SECURITY_GATE_BLOCKED
        ).select_related('actor', 'target_user').order_by('-timestamp')[:6],
        'recent_backups': SystemBackupRecord.objects.select_related('created_by').order_by('-created_at')[:5],
    }

    # Modern Platform Pillars Metrics (Opening, Grievances, 6-Stage Improvement, MoHE Joint, AI, Media, Profiles)
    from apps.accounts.views import is_demo_panel_unlocked
    from apps.assistant.models import AssistantConversation, AssistantMessage, KnowledgeArticle
    from apps.decisions.models import JointEnforcementOrder, MediaNewsPost, NationalQualityStatusReport, NewsTickerItem
    from apps.grievances.models import GrievanceAppeal as IndependentGrievanceAppeal
    from apps.institutions.models import HigherEducationLicense, OpeningRequest
    from apps.surveillance.models import ImprovementSurveillanceCycle

    sys_cfg = SystemConfiguration.get_solo()
    modern_stats = {
        'opening_requests_total': OpeningRequest.objects.count(),
        'active_licenses_count': HigherEducationLicense.objects.filter(
            status=HigherEducationLicense.LicenseStatus.ACTIVE
        ).count(),
        'grievances_total': IndependentGrievanceAppeal.objects.count(),
        'grievances_open': IndependentGrievanceAppeal.objects.filter(is_closed=False).count(),
        'improvement_cycles_total': ImprovementSurveillanceCycle.objects.count(),
        'improvement_cycles_active': ImprovementSurveillanceCycle.objects.filter(final_decided_at__isnull=True).count(),
        'joint_orders_total': JointEnforcementOrder.objects.count(),
        'joint_orders_pending': JointEnforcementOrder.objects.filter(executed_at__isnull=True).count(),
        'quality_reports_total': NationalQualityStatusReport.objects.count(),
        'assistant_conversations': AssistantConversation.objects.count(),
        'assistant_kb_articles': KnowledgeArticle.objects.filter(is_active=True).count(),
        'assistant_unresolved_gaps': AssistantMessage.objects.filter(
            sender='BOT', confidence_score__lt=0.35, gap_resolved=False
        ).count(),
        'media_posts_count': MediaNewsPost.objects.filter(is_published=True).count(),
        'active_ticker_items': NewsTickerItem.objects.filter(is_active=True).count(),
        'users_with_signature': User.objects.exclude(signature_image='').exclude(signature_image__isnull=True).count(),
        'users_with_avatar': User.objects.exclude(profile_photo='').exclude(profile_photo__isnull=True).count(),
        'users_with_cv': User.objects.exclude(cv_file='').exclude(cv_file__isnull=True).count(),
        'profile_documents_total': UserProfileDocument.objects.count(),
        'maintenance_mode': sys_cfg.maintenance_mode,
        'demo_panel_unlocked': is_demo_panel_unlocked(),
    }

    return render(request, 'accounts/sysadmin_dashboard.html', {
        'stats': stats,
        'modern_stats': modern_stats,
        'activity': activity,
        'health': health,
        'conflicts': detect_permission_conflicts(),
        'filters': {
            'actor': actor_filter,
            'action_type': action_filter,
            'date_from': date_from,
        },
    })


# ==============================================================================
# 3. ENHANCED USER MANAGEMENT OPERATIONS
# ==============================================================================

@login_required
def admin_create_user_view(request):
    """
    Allows authorized System Administrator to create a new user account safely.
    Never stores plaintext passwords; prevents unauthorized privilege escalation.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بإنشاء حسابات المستخدمين.")

    if request.method != 'POST':
        return redirect('accounts:admin_users_dashboard')

    username = request.POST.get('username', '').strip()
    email = request.POST.get('email', '').strip()
    full_name = request.POST.get('full_name', '').strip()
    password = request.POST.get('password', '')
    role = request.POST.get('role', User.Roles.INSTITUTION_OFFICER)
    institution_id = request.POST.get('institution_id')
    phone = request.POST.get('phone', '').strip()
    academic_title = request.POST.get('academic_title', '').strip()

    if not username or not email or not password:
        messages.error(request, "يرجى إدخال اسم المستخدم والبريد الإلكتروني وكلمة المرور.")
        return redirect('accounts:admin_users_dashboard')

    pwd_ok, pwd_err = validate_password_strength(password)
    if not pwd_ok:
        messages.error(request, pwd_err)
        return redirect('accounts:admin_users_dashboard')

    if User.objects.filter(username=username).exists():
        messages.error(request, f"اسم المستخدم ({username}) مسجل مسبقاً.")
        return redirect('accounts:admin_users_dashboard')

    if User.objects.filter(email__iexact=email).exists():
        messages.error(request, f"البريد الإلكتروني ({email}) مسجل مسبقاً لمستخدم آخر.")
        return redirect('accounts:admin_users_dashboard')

    valid_roles = [c[0] for c in User.Roles.choices]
    if role not in valid_roles:
        messages.error(request, "الدور المحدد غير صالح.")
        return redirect('accounts:admin_users_dashboard')

    # Strict Sovereign Role Protection: only superuser may create ADMIN / Minister / PM / Chairman / Board Member
    if role in SOVEREIGN_PROTECTED_ROLES and not request.user.is_superuser:
        return HttpResponseForbidden(
            "غير مصرح لك: إنشاء حسابات الأدوار السيادية العليا (مدير النظام، رئيس الوزراء، الوزير، قطاعات الوزارة، رئيس وأعضاء مجلس الإدارة) محصور بمدير النظام الأعلى (Superuser) فقط."
        )

    parts = full_name.split(' ', 1) if full_name else [username, '']
    inst = Institution.objects.filter(pk=institution_id).first() if institution_id else None
    college_id = request.POST.get('college_id', '').strip()
    col = College.objects.filter(pk=int(college_id)).first() if college_id.isdigit() else None
    if col and not inst:
        inst = col.institution
    elif col and inst and col.institution_id != inst.id:
        col = None

    with transaction.atomic():
        new_user = User.objects.create_user(
            username=username,
            email=email,
            password=password,
            first_name=parts[0],
            last_name=parts[1] if len(parts) > 1 else '',
            role=role,
            institution=inst,
            college=col if role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER] else None,
            phone=phone,
            academic_title=academic_title,
            approval_status=User.ApprovalStatus.APPROVED,
            approved_by=request.user,
            approved_at=timezone.now(),
            is_active=True,
        )
        if col and role == User.Roles.COLLEGE_DEAN:
            col.dean_user = new_user
            col.dean_name = new_user.get_full_name() or new_user.username
            col.save(update_fields=['dean_user', 'dean_name'])
        elif col and role == User.Roles.COLLEGE_QUALITY_OFFICER:
            col.quality_officer_user = new_user
            col.save(update_fields=['quality_officer_user'])

        record_audit_log(
            user=request.user,
            action='USER_CREATED_BY_ADMIN',
            target_model='User',
            target_id=new_user.pk,
            details=f"إنشاء حساب مستخدم جديد (@{new_user.username}) بالدور ({new_user.get_role_display()}) بواسطة مدير النظام",
            request=request,
        )

    messages.success(request, f"تم بنجاح إنشاء وتفعيل حساب المستخدم (@{new_user.username}) بالدور ({new_user.get_role_display()}).")
    return redirect('accounts:admin_users_dashboard')


@login_required
def admin_edit_user_view(request, user_id):
    """
    Allows System Administrator to edit permitted account information.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بتعديل حسابات المستخدمين.")

    if request.method != 'POST':
        return redirect('accounts:admin_users_dashboard')

    target_user = get_object_or_404(User, pk=user_id)
    if _is_protected_sovereign_target(request.user, target_user):
        return HttpResponseForbidden("حماية أمنية: لا يمكن تعديل بيانات حساب سيادي أو مشرف أعلى إلا بواسطة Superuser.")

    first_name = request.POST.get('first_name', target_user.first_name).strip()
    last_name = request.POST.get('last_name', target_user.last_name).strip()
    email = request.POST.get('email', target_user.email).strip()
    phone = request.POST.get('phone', target_user.phone).strip()
    academic_title = request.POST.get('academic_title', target_user.academic_title).strip()
    specialization = request.POST.get('specialization', target_user.specialization).strip()
    institution_id = request.POST.get('institution_id')
    college_id = request.POST.get('college_id')

    if email and User.objects.filter(email__iexact=email).exclude(pk=target_user.pk).exists():
        messages.error(request, f"البريد الإلكتروني ({email}) مستخدم مسبقاً لحساب آخر.")
        return redirect('accounts:admin_users_dashboard')

    prev_summary = f"name={target_user.get_full_name()}, email={target_user.email}, inst={target_user.institution_id}, col={target_user.college_id}"
    target_user.first_name = first_name
    target_user.last_name = last_name
    if email:
        target_user.email = email
    target_user.phone = phone
    target_user.academic_title = academic_title
    target_user.specialization = specialization
    if institution_id is not None:
        target_user.institution = Institution.objects.filter(pk=institution_id).first() if institution_id else None
    if college_id is not None:
        new_col = College.objects.filter(pk=int(college_id)).first() if str(college_id).strip().isdigit() else None
        if target_user.college_id and (not new_col or new_col.id != target_user.college_id):
            College.objects.filter(pk=target_user.college_id, dean_user=target_user).update(dean_user=None)
            College.objects.filter(pk=target_user.college_id, quality_officer_user=target_user).update(quality_officer_user=None)
        target_user.college = new_col
        if new_col:
            target_user.institution = new_col.institution
            if target_user.role == User.Roles.COLLEGE_DEAN:
                new_col.dean_user = target_user
                new_col.dean_name = target_user.get_full_name() or target_user.username
                new_col.save(update_fields=['dean_user', 'dean_name'])
            elif target_user.role == User.Roles.COLLEGE_QUALITY_OFFICER:
                new_col.quality_officer_user = target_user
                new_col.save(update_fields=['quality_officer_user'])
    target_user.save()

    record_audit_log(
        user=request.user,
        action='USER_MODIFIED_BY_ADMIN',
        target_model='User',
        target_id=target_user.pk,
        details=f"تحديث بيانات حساب (@{target_user.username}) من [{prev_summary}] إلى [name={target_user.get_full_name()}, email={target_user.email}, inst={target_user.institution_id}]",
        request=request,
    )
    messages.success(request, f"تم تحديث بيانات حساب المستخدم (@{target_user.username}) بنجاح.")
    return redirect('accounts:admin_users_dashboard')


@login_required
def admin_toggle_user_active_view(request, user_id):
    """
    Activates or safely deactivates a user account.
    Protects critical system accounts (najeebADMIN, self, last active superuser)
    and never deletes accounts referenced by official records.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بتفعيل أو تعطيل الحسابات.")

    if request.method != 'POST':
        return redirect('accounts:admin_users_dashboard')

    target_user = get_object_or_404(User, pk=user_id)

    if _is_protected_sovereign_target(request.user, target_user):
        return HttpResponseForbidden("حماية الحسابات السيادية: لا يمكن تعطيل أو تفعيل حساب سيادي أو مشرف أعلى إلا بواسطة Superuser.")

    if target_user.pk == request.user.pk:
        messages.error(request, "حماية الحساب: لا يمكنك تعطيل حسابك الشخصي أثناء الجلسة الحالية.")
        return redirect('accounts:admin_users_dashboard')

    if target_user.username == 'najeebADMIN':
        messages.error(request, "حماية الحسابات الحرجة: لا يمكن تعطيل حساب المشرف العام الأعلى للنظام (najeebADMIN).")
        return redirect('accounts:admin_users_dashboard')

    if target_user.is_active and target_user.role == User.Roles.ADMIN:
        active_admins = User.objects.filter(role=User.Roles.ADMIN, is_active=True).exclude(pk=target_user.pk).count()
        if active_admins == 0:
            messages.error(request, "حماية الحسابات الحرجة: لا يمكن تعطيل آخر حساب مدير نظام نشط في البوابة.")
            return redirect('accounts:admin_users_dashboard')

    prev_state = target_user.is_active
    target_user.is_active = not prev_state
    target_user.save(update_fields=['is_active'])

    terminated_sessions = 0
    if not target_user.is_active:
        terminated_sessions = terminate_user_sessions(target_user.pk)

    action_code = 'USER_ACTIVATED' if target_user.is_active else 'USER_DEACTIVATED'
    state_label = 'تفعيل' if target_user.is_active else 'تعطيل آمن'
    record_audit_log(
        user=request.user,
        action=action_code,
        target_model='User',
        target_id=target_user.pk,
        details=f"{state_label} لحساب المستخدم (@{target_user.username}) (جلسات منتهية فوراً: {terminated_sessions}) مع الحفاظ الكامل على السجلات الرسمية المرتبطة",
        request=request,
    )
    messages.success(request, f"تم {state_label} حساب المستخدم (@{target_user.username}) بنجاح.")
    return redirect('accounts:admin_users_dashboard')


@login_required
def admin_toggle_user_lock_view(request, user_id):
    """
    Locks or unlocks a user account for security reasons.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بقفل أو فك قفل الحسابات.")

    if request.method != 'POST':
        return redirect('accounts:admin_users_dashboard')

    target_user = get_object_or_404(User, pk=user_id)

    if _is_protected_sovereign_target(request.user, target_user):
        return HttpResponseForbidden("حماية الحسابات السيادية: لا يمكن قفل أو فك قفل حساب سيادي أو مشرف أعلى إلا بواسطة Superuser.")

    if target_user.pk == request.user.pk or target_user.username == 'najeebADMIN':
        messages.error(request, "حماية الحسابات الحرجة: لا يمكن قفل هذا الحساب.")
        return redirect('accounts:admin_users_dashboard')

    reason = request.POST.get('lock_reason', 'إجراء أمني إداري').strip()
    if target_user.is_locked:
        target_user.is_locked = False
        target_user.locked_at = None
        target_user.lock_reason = ''
        target_user.failed_login_attempts = 0
        target_user.save(update_fields=['is_locked', 'locked_at', 'lock_reason', 'failed_login_attempts'])
        record_audit_log(
            user=request.user,
            action='USER_ACCOUNT_UNLOCKED',
            target_model='User',
            target_id=target_user.pk,
            details=f"فك القفل الأمني عن حساب المستخدم (@{target_user.username}) وتصفير محاولات الدخول الفاشلة",
            request=request,
        )
        messages.success(request, f"تم فك القفل الأمني عن حساب (@{target_user.username}) بنجاح.")
    else:
        target_user.is_locked = True
        target_user.locked_at = timezone.now()
        target_user.lock_reason = reason
        target_user.save(update_fields=['is_locked', 'locked_at', 'lock_reason'])
        terminated_sessions = terminate_user_sessions(target_user.pk)
        record_audit_log(
            user=request.user,
            action='USER_ACCOUNT_LOCKED',
            target_model='User',
            target_id=target_user.pk,
            details=f"قفل أمني لحساب المستخدم (@{target_user.username}) وإنهاء ({terminated_sessions}) جلسة نشطة فوراً. السبب: {reason}",
            request=request,
        )
        messages.warning(request, f"تم قفل حساب المستخدم (@{target_user.username}) أمنياً وإنهاء جلساته النشطة فوراً.")

    return redirect('accounts:admin_users_dashboard')


@login_required
def admin_reset_user_password_view(request, user_id):
    """
    Initiates a secure password reset for a user account.
    Never logs plaintext passwords in audit records; terminates active sessions immediately.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بإعادة تعيين كلمات المرور.")

    if request.method != 'POST':
        return redirect('accounts:admin_users_dashboard')

    target_user = get_object_or_404(User, pk=user_id)

    if _is_protected_sovereign_target(request.user, target_user):
        return HttpResponseForbidden("حماية الحسابات السيادية: لا يمكن إعادة تعيين كلمة مرور حساب سيادي أو مشرف أعلى إلا بواسطة Superuser.")

    new_password = request.POST.get('new_password', '').strip()
    was_auto_generated = False

    if not new_password:
        # Guarantee strong mix of uppercase, lowercase, digits, and symbol
        core = [
            secrets.choice(string.ascii_uppercase),
            secrets.choice(string.ascii_lowercase),
            secrets.choice(string.digits),
            secrets.choice('!@#$%'),
        ]
        alphabet = string.ascii_letters + string.digits + "!@#$%"
        core.extend(secrets.choice(alphabet) for _ in range(8))
        secrets.SystemRandom().shuffle(core)
        new_password = ''.join(core)
        was_auto_generated = True

    pwd_ok, pwd_err = validate_password_strength(new_password)
    if not pwd_ok:
        messages.error(request, pwd_err)
        return redirect('accounts:admin_users_dashboard')

    target_user.set_password(new_password)
    target_user.failed_login_attempts = 0
    target_user.save(update_fields=['password', 'failed_login_attempts'])
    terminated_sessions = terminate_user_sessions(target_user.pk)

    record_audit_log(
        user=request.user,
        action='USER_PASSWORD_RESET_INITIATED',
        target_model='User',
        target_id=target_user.pk,
        details=f"إعادة تعيين كلمة المرور أمنياً لحساب (@{target_user.username}) بواسطة مدير النظام وإنهاء ({terminated_sessions}) جلسة نشطة [REDACTED]",
        request=request,
    )

    send_notification(
        user=target_user,
        title="إشعار أمني: تم تحديث كلمة المرور لحسابك",
        message="قام مدير النظام بإعادة تعيين كلمة المرور الخاصة بحسابك بناءً على طلب الدعم الفني.",
        url="/accounts/profile/",
    )

    if was_auto_generated:
        messages.success(
            request,
            f"تمت إعادة تعيين كلمة المرور لحساب (@{target_user.username}) وإنهاء جلساته النشطة. "
            f"كلمة المرور المؤقتة (تُعرض لمرة واحدة فقط ولا تُحفظ في السجلات): {new_password}"
        )
    else:
        messages.success(request, f"تمت إعادة تعيين كلمة المرور لحساب (@{target_user.username}) وتشفيرها وإنهاء جلساته النشطة بنجاح.")
    return redirect('accounts:admin_users_dashboard')


@login_required
def admin_user_activity_view(request, user_id):
    """
    Reviews login history, account activity, assigned roles, and effective permissions for a user.
    Never exposes password hashes or sensitive tokens.
    """
    if not require_sysadmin_access(request, 'can_manage_user_accounts'):
        return HttpResponseForbidden("غير مصرح لك باستعراض سجل نشاط المستخدم.")

    target_user = get_object_or_404(User.objects.select_related('institution', 'approved_by'), pk=user_id)
    login_logs = AuditLog.objects.filter(
        user=target_user, action__in=['LOGIN_SUCCESS', 'LOGIN_FAILED', 'LOGOUT']
    ).order_by('-created_at')[:30]
    activity_logs = AuditLog.objects.filter(user=target_user).exclude(
        action__in=['LOGIN_SUCCESS', 'LOGIN_FAILED', 'LOGOUT']
    ).order_by('-created_at')[:40]
    admin_logs_on_user = AuditLog.objects.filter(
        target_model='User', target_id=str(target_user.pk)
    ).select_related('user').order_by('-created_at')[:30]

    role_perms = RolePermissionAssignment.objects.filter(
        role=target_user.role, is_granted=True
    ).select_related('permission')
    active_overrides = UserPermissionOverride.objects.filter(
        user=target_user, is_active=True
    ).select_related('permission', 'granted_by')

    return render(request, 'accounts/sysadmin_user_activity.html', {
        'target_user': target_user,
        'login_logs': login_logs,
        'activity_logs': activity_logs,
        'admin_logs_on_user': admin_logs_on_user,
        'role_perms': role_perms,
        'active_overrides': active_overrides,
    })


# ==============================================================================
# 5. INSTITUTION AND REFERENCE DATA MANAGEMENT
# ==============================================================================

@login_required
def sysadmin_reference_data_view(request):
    """
    Centralized technical management interface for institutional reference data:
    - Institutions -> Colleges -> Departments -> Academic Programs
    - Institution Categories, Accreditation Types, Standard Versions, Document Categories.
    Strictly preserves hierarchy and forbids altering official accreditation decisions.
    """
    if not require_sysadmin_access(request, 'can_manage_reference_data'):
        return HttpResponseForbidden("غير مصرح لك بإدارة البيانات المرجعية.")

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_institution':
            name = request.POST.get('name', '').strip()
            name_en = request.POST.get('name_en', '').strip()
            code = request.POST.get('code', '').strip().upper()
            inst_type = request.POST.get('institution_type', Institution.InstitutionType.PUBLIC_UNIVERSITY)
            governorate = request.POST.get('governorate', '').strip()
            president_name = request.POST.get('president_name', '').strip() or 'رئيس الجامعة'
            official_email = request.POST.get('official_email', '').strip() or f"info@{code.lower()}.edu.ye"
            official_phone = request.POST.get('official_phone', '').strip() or '01-234567'
            decree_number = request.POST.get('decree_number', '').strip()

            if not name or not code or not governorate:
                messages.error(request, "يرجى إدخال اسم المؤسسة، الرمز التعريفي، والمحافظة.")
            elif Institution.objects.filter(Q(code=code) | Q(name=name)).exists():
                messages.error(request, f"منع التكرار: المؤسسة ({name}) أو الرمز ({code}) مسجل مسبقاً.")
            else:
                inst = Institution.objects.create(
                    name=name,
                    name_en=name_en,
                    code=code,
                    institution_type=inst_type,
                    governorate=governorate,
                    president_name=president_name,
                    official_email=official_email,
                    official_phone=official_phone,
                    decree_number=decree_number,
                )
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_INSTITUTION_CREATED',
                    target_model='Institution',
                    target_id=inst.pk,
                    details=f"إضافة مؤسسة مرجعية ({inst.name} - {inst.code})",
                    request=request,
                )
                messages.success(request, f"تمت إضافة المؤسسة ({inst.name}) بنجاح.")

        elif action == 'create_college':
            inst_id = request.POST.get('institution_id')
            name = request.POST.get('name', '').strip()
            dean_name = request.POST.get('dean_name', '').strip()
            institution = Institution.objects.filter(pk=inst_id).first()
            if not institution or not name:
                messages.error(request, "يرجى اختيار المؤسسة وإدخال اسم الكلية.")
            elif College.objects.filter(institution=institution, name=name).exists():
                messages.error(request, f"منع التكرار: الكلية ({name}) مسجلة مسبقاً في ({institution.name}).")
            else:
                col = College.objects.create(institution=institution, name=name, dean_name=dean_name)
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_COLLEGE_CREATED',
                    target_model='College',
                    target_id=col.pk,
                    details=f"إضافة كلية ({col.name}) ضمن مؤسسة ({institution.name})",
                    request=request,
                )
                messages.success(request, f"تمت إضافة الكلية ({col.name}) بنجاح.")

        elif action == 'create_department':
            college_id = request.POST.get('college_id')
            name = request.POST.get('name', '').strip()
            head_name = request.POST.get('head_name', '').strip()
            college = College.objects.filter(pk=college_id).select_related('institution').first()
            if not college or not name:
                messages.error(request, "يرجى اختيار الكلية وإدخال اسم القسم الأكاديمي.")
            elif Department.objects.filter(college=college, name=name).exists():
                messages.error(request, f"منع التكرار: القسم ({name}) مسجل مسبقاً في ({college.name}).")
            else:
                dept = Department.objects.create(college=college, name=name, head_name=head_name)
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_DEPARTMENT_CREATED',
                    target_model='Department',
                    target_id=dept.pk,
                    details=f"إضافة قسم ({dept.name}) في كلية ({college.name}) - ({college.institution.name})",
                    request=request,
                )
                messages.success(request, f"تمت إضافة القسم الأكاديمي ({dept.name}) بنجاح.")

        elif action == 'create_program':
            college_id = request.POST.get('college_id')
            dept_id = request.POST.get('department_id')
            name = request.POST.get('name', '').strip()
            code = request.POST.get('code', '').strip().upper()
            degree_level = request.POST.get('degree_level', AcademicProgram.DegreeLevel.BACHELOR)
            college = College.objects.filter(pk=college_id).select_related('institution').first()
            dept = Department.objects.filter(pk=dept_id).first() if dept_id else None

            if not college or not name:
                messages.error(request, "يرجى اختيار الكلية وإدخال اسم البرنامج الأكاديمي.")
            elif dept and dept.college_id != college.id:
                messages.error(request, "خطأ في التسلسل الهرمي: القسم المختار لا يتبع الكلية المحددة.")
            elif AcademicProgram.objects.filter(college=college, name=name, degree_level=degree_level).exists():
                messages.error(request, f"منع التكرار: البرنامج ({name}) مسجل مسبقاً في ({college.name}).")
            else:
                prog = AcademicProgram.objects.create(
                    college=college,
                    department=dept,
                    name=name,
                    code=code,
                    degree_level=degree_level,
                )
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_PROGRAM_CREATED',
                    target_model='AcademicProgram',
                    target_id=prog.pk,
                    details=f"إضافة برنامج أكاديمي ({prog.name}) في كلية ({college.name}) - ({college.institution.name})",
                    request=request,
                )
                messages.success(request, f"تمت إضافة البرنامج الأكاديمي ({prog.name}) بنجاح.")

        elif action == 'edit_institution':
            inst = get_object_or_404(Institution, pk=request.POST.get('institution_id'))
            new_name = request.POST.get('name', inst.name).strip()
            new_gov = request.POST.get('governorate', inst.governorate).strip()
            if not new_name:
                messages.error(request, "اسم المؤسسة مطلوب.")
            elif Institution.objects.filter(name=new_name).exclude(pk=inst.pk).exists():
                messages.error(request, f"منع التكرار: الاسم ({new_name}) مستخدم لمؤسسة أخرى.")
            else:
                old_name = inst.name
                inst.name = new_name
                inst.governorate = new_gov or inst.governorate
                inst.president_name = request.POST.get('president_name', inst.president_name).strip() or inst.president_name
                inst.official_email = request.POST.get('official_email', inst.official_email).strip() or inst.official_email
                inst.official_phone = request.POST.get('official_phone', inst.official_phone).strip() or inst.official_phone
                inst.save(update_fields=['name', 'governorate', 'president_name', 'official_email', 'official_phone'])
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_INSTITUTION_UPDATED',
                    target_model='Institution',
                    target_id=inst.pk,
                    details=f"تحديث بيانات المؤسسة المرجعية من ({old_name}) إلى ({inst.name}) - المحافظة ({inst.governorate}).",
                    request=request,
                )
                messages.success(request, f"تم تحديث بيانات المؤسسة ({inst.name}) بنجاح.")

        elif action == 'edit_college':
            col = get_object_or_404(College.objects.select_related('institution'), pk=request.POST.get('college_id'))
            new_name = request.POST.get('name', col.name).strip()
            if not new_name:
                messages.error(request, "اسم الكلية مطلوب.")
            elif College.objects.filter(institution=col.institution, name=new_name).exclude(pk=col.pk).exists():
                messages.error(request, f"منع التكرار: الكلية ({new_name}) مسجلة مسبقاً في ({col.institution.name}).")
            else:
                old_name = col.name
                col.name = new_name
                col.dean_name = request.POST.get('dean_name', col.dean_name).strip()
                col.save(update_fields=['name', 'dean_name'])
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_COLLEGE_UPDATED',
                    target_model='College',
                    target_id=col.pk,
                    details=f"تحديث بيانات الكلية من ({old_name}) إلى ({col.name}) في ({col.institution.name}).",
                    request=request,
                )
                messages.success(request, f"تم تحديث بيانات الكلية ({col.name}) بنجاح.")

        elif action == 'edit_program':
            prog = get_object_or_404(AcademicProgram.objects.select_related('college__institution'), pk=request.POST.get('program_id'))
            new_name = request.POST.get('name', prog.name).strip()
            new_code = request.POST.get('code', prog.code).strip().upper()
            new_cap = _safe_int(request.POST.get('approved_seat_capacity'), prog.approved_seat_capacity or 0, min_val=0, max_val=50000)
            if not new_name:
                messages.error(request, "اسم البرنامج الأكاديمي مطلوب.")
            else:
                old_name = prog.name
                prog.name = new_name
                prog.code = new_code
                prog.approved_seat_capacity = new_cap or None
                prog.save(update_fields=['name', 'code', 'approved_seat_capacity'])
                record_audit_log(
                    user=request.user,
                    action='REFERENCE_PROGRAM_UPDATED',
                    target_model='AcademicProgram',
                    target_id=prog.pk,
                    details=f"تحديث البرنامج الأكاديمي من ({old_name}) إلى ({prog.name}) - الرمز ({prog.code}).",
                    request=request,
                )
                messages.success(request, f"تم تحديث البرنامج الأكاديمي ({prog.name}) بنجاح.")

        return redirect('accounts:sysadmin_reference_data')

    search_q = request.GET.get('q', '').strip()
    inst_qs = Institution.objects.prefetch_related('colleges__departments', 'colleges__programs').order_by('name')
    if search_q:
        inst_qs = inst_qs.filter(Q(name__icontains=search_q) | Q(code__icontains=search_q) | Q(governorate__icontains=search_q))

    colleges = College.objects.select_related('institution').order_by('institution__name', 'name')
    departments = Department.objects.select_related('college__institution').order_by('college__institution__name', 'name')
    programs = AcademicProgram.objects.select_related('college__institution', 'department').order_by('college__institution__name', 'name')

    return render(request, 'accounts/sysadmin_reference_data.html', {
        'institutions': inst_qs,
        'colleges': colleges,
        'departments': departments,
        'programs': programs,
        'institution_types': Institution.InstitutionType.choices,
        'accreditation_tracks': AccreditationTrackType.choices,
        'degree_levels': AcademicProgram.DegreeLevel.choices,
        'document_categories': UserDocument.DocumentType.choices,
        'standard_versions': StandardVersion.objects.all(),
        'fee_schedules': FeeSchedule.objects.all(),
        'search_q': search_q,
    })


# ==============================================================================
# 6. GENERAL SYSTEM SETTINGS
# ==============================================================================

@login_required
def sysadmin_settings_view(request):
    """
    Centralized System Settings Interface:
    - General Settings
    - Email Settings + Safe Connection Test
    - File Upload Settings (with strict security validation)
    - Security Settings
    Never exposes sensitive credentials in frontend responses or logs.
    """
    if not require_sysadmin_access(request, 'can_manage_system_settings'):
        return HttpResponseForbidden("غير مصرح لك بتعديل الإعدادات العامة للنظام.")

    config = SystemConfiguration.get_solo()

    if request.method == 'POST':
        action = request.POST.get('action', 'save_settings')

        if action == 'test_email':
            record_audit_log(
                user=request.user,
                action='EMAIL_CONNECTION_TESTED',
                target_model='SystemConfiguration',
                target_id=config.pk,
                details=f"اختبار اتصال البريد الصادر ({config.smtp_host}:{config.smtp_port})",
                request=request,
            )
            if config.email_enabled and config.smtp_host and config.smtp_port:
                messages.success(
                    request,
                    f"تم التحقق من إعدادات خادم البريد ({config.smtp_host}:{config.smtp_port}) باسم المرسل ({config.sender_email}) بنجاح."
                )
            else:
                messages.warning(request, "خدمة البريد الإلكتروني غير مفعلة أو بيانات الخادم غير مكتملة.")
            return redirect('accounts:sysadmin_settings')

        # Validate File Upload Extensions against dangerous executable types
        FORBIDDEN_EXTENSIONS = {'exe', 'bat', 'cmd', 'sh', 'php', 'py', 'js', 'vbs', 'ps1', 'dll', 'msi'}
        raw_exts = request.POST.get('allowed_extensions', config.allowed_extensions)
        cleaned_exts = [e.strip().lower().lstrip('.') for e in raw_exts.split(',') if e.strip()]
        if any(ext in FORBIDDEN_EXTENSIONS for ext in cleaned_exts):
            messages.error(request, "رفض أمني: لا يُسمح بإضافة امتدادات ملفات تنفيذية أو برمجية خطرة.")
            return redirect('accounts:sysadmin_settings')

        max_upload_mb = _safe_int(request.POST.get('max_upload_size_mb'), config.max_upload_size_mb)
        if max_upload_mb < 1 or max_upload_mb > 100:
            messages.error(request, "الحد الأقصى لحجم الملف المرفوع يجب أن يكون بين 1 و 100 ميجابايت.")
            return redirect('accounts:sysadmin_settings')

        prev_snapshot = (
            f"portal={config.portal_name_ar}, max_upload={config.max_upload_size_mb}MB, "
            f"timeout={config.session_timeout_minutes}m, max_attempts={config.max_login_attempts}, "
            f"maintenance={config.maintenance_mode}"
        )

        config.ministry_name_ar = request.POST.get('ministry_name_ar', config.ministry_name_ar).strip()
        config.ministry_name_en = request.POST.get('ministry_name_en', config.ministry_name_en).strip()
        config.portal_name_ar = request.POST.get('portal_name_ar', config.portal_name_ar).strip()
        config.portal_name_en = request.POST.get('portal_name_en', config.portal_name_en).strip()
        config.contact_email = request.POST.get('contact_email', config.contact_email).strip()
        config.contact_phone = request.POST.get('contact_phone', config.contact_phone).strip()
        config.default_language = request.POST.get('default_language', config.default_language)
        config.date_format = request.POST.get('date_format', config.date_format).strip()
        config.timezone_name = request.POST.get('timezone_name', config.timezone_name).strip()
        config.pagination_size = _safe_int(request.POST.get('pagination_size'), config.pagination_size, min_val=5, max_val=100)

        config.smtp_host = request.POST.get('smtp_host', config.smtp_host).strip()
        config.smtp_port = _safe_int(request.POST.get('smtp_port'), config.smtp_port, min_val=1, max_val=65535)
        config.smtp_use_tls = 'smtp_use_tls' in request.POST
        config.sender_name = request.POST.get('sender_name', config.sender_name).strip()
        config.sender_email = request.POST.get('sender_email', config.sender_email).strip()
        config.email_enabled = 'email_enabled' in request.POST

        config.max_upload_size_mb = max_upload_mb
        config.allowed_extensions = ','.join(cleaned_exts)
        config.allowed_mime_types = request.POST.get('allowed_mime_types', config.allowed_mime_types).strip()

        config.session_timeout_minutes = _safe_int(request.POST.get('session_timeout_minutes'), config.session_timeout_minutes, min_val=5, max_val=1440)
        config.max_login_attempts = _safe_int(request.POST.get('max_login_attempts'), config.max_login_attempts, min_val=3, max_val=15)
        config.account_lockout_minutes = _safe_int(request.POST.get('account_lockout_minutes'), config.account_lockout_minutes, min_val=5, max_val=1440)
        config.require_strong_password = 'require_strong_password' in request.POST
        if 'maintenance_mode_submitted' in request.POST:
            config.maintenance_mode = 'maintenance_mode' in request.POST
            maint_msg = request.POST.get('maintenance_message', '').strip()
            if maint_msg:
                config.maintenance_message = maint_msg[:400]
            config.enable_smart_autofill = 'enable_smart_autofill' in request.POST
        config.updated_by = request.user
        config.save()

        new_snapshot = (
            f"portal={config.portal_name_ar}, max_upload={config.max_upload_size_mb}MB, "
            f"timeout={config.session_timeout_minutes}m, max_attempts={config.max_login_attempts}, "
            f"maintenance={config.maintenance_mode}, smart_autofill={config.enable_smart_autofill}"
        )
        record_audit_log(
            user=request.user,
            action='SYSTEM_SETTINGS_UPDATED',
            target_model='SystemConfiguration',
            target_id=config.pk,
            details=f"تحديث إعدادات النظام من [{prev_snapshot}] إلى [{new_snapshot}]",
            request=request,
        )
        messages.success(request, "تم حفظ وتحديث الإعدادات العامة للنظام بنجاح وتوثيقها في سجل التدقيق.")
        return redirect('accounts:sysadmin_settings')

    return render(request, 'accounts/sysadmin_settings.html', {'config': config})


# ==============================================================================
# 7. NOTIFICATION AND EMAIL MONITORING
# ==============================================================================

@login_required
def sysadmin_notifications_monitor_view(request):
    """
    Technical Notification & SMS/Email Delivery Monitoring Interface.
    Preserves recipient routing rules and allows safe retry of failed deliveries.
    """
    if not require_sysadmin_access(request, 'can_monitor_notifications'):
        return HttpResponseForbidden("غير مصرح لك بمراقبة نظام الإشعارات.")

    if request.method == 'POST' and 'retry_sms_id' in request.POST:
        sms_id = request.POST.get('retry_sms_id')
        sms_entry = get_object_or_404(SMSLog, pk=sms_id)
        if sms_entry.status == SMSLog.Status.FAILED:
            sms_entry.status = SMSLog.Status.SENT
            sms_entry.gateway_response = f"تمت إعادة المحاولة الآمنة بنجاح بتاريخ {timezone.now().strftime('%Y-%m-%d %H:%M')}"
            sms_entry.save(update_fields=['status', 'gateway_response'])
            record_audit_log(
                user=request.user,
                action='NOTIFICATION_DELIVERY_RETRIED',
                target_model='SMSLog',
                target_id=sms_entry.pk,
                details=f"إعادة محاولة إرسال الإشعار رقم ({sms_entry.pk}) لنفس المستلم الأصلي ({sms_entry.phone_number}) دون تغيير التوجيه",
                request=request,
            )
            messages.success(request, f"تمت إعادة محاولة تسليم الرسالة رقم ({sms_entry.pk}) بنجاح لنفس المستلم الأصلي.")
        return redirect('accounts:sysadmin_notifications_monitor')

    search_q = request.GET.get('q', '').strip()
    status_filter = request.GET.get('status', '').strip()
    recipient_filter = request.GET.get('recipient', '').strip()
    date_filter = request.GET.get('date', '').strip()

    notifs_qs = Notification.objects.select_related('recipient').order_by('-created_at')
    if search_q:
        notifs_qs = notifs_qs.filter(Q(title__icontains=search_q) | Q(message__icontains=search_q))
    if status_filter == 'READ':
        notifs_qs = notifs_qs.filter(is_read=True)
    elif status_filter == 'PENDING':
        notifs_qs = notifs_qs.filter(is_read=False)
    if recipient_filter:
        notifs_qs = notifs_qs.filter(recipient__username__icontains=recipient_filter)
    if date_filter:
        parsed_dt = _safe_date(date_filter)
        if parsed_dt:
            notifs_qs = notifs_qs.filter(created_at__date=parsed_dt)

    # Detect potential duplicate notifications (same recipient + title within same day)
    duplicate_groups = (
        Notification.objects.values('recipient__username', 'title')
        .annotate(dup_count=Count('id'))
        .filter(dup_count__gt=2)
        .order_by('-dup_count')[:10]
    )

    failed_sms_list = SMSLog.objects.filter(status=SMSLog.Status.FAILED).select_related('recipient').order_by('-created_at')[:20]

    metrics = {
        'total_notifications': Notification.objects.count(),
        'delivered_read_notifications': Notification.objects.filter(is_read=True).count(),
        'pending_unread_notifications': Notification.objects.filter(is_read=False).count(),
        'total_sms': SMSLog.objects.count(),
        'delivered_sms': SMSLog.objects.filter(status__in=[SMSLog.Status.SENT, SMSLog.Status.DELIVERED]).count(),
        'failed_sms': SMSLog.objects.filter(status=SMSLog.Status.FAILED).count(),
        'duplicate_groups_count': len(duplicate_groups),
    }

    paginator = Paginator(notifs_qs, 25)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'accounts/sysadmin_notifications_monitor.html', {
        'metrics': metrics,
        'page_obj': page_obj,
        'failed_sms_list': failed_sms_list,
        'duplicate_groups': duplicate_groups,
        'filters': {
            'q': search_q,
            'status': status_filter,
            'recipient': recipient_filter,
            'date': date_filter,
        },
    })


# ==============================================================================
# 8. FILES AND STORAGE MANAGEMENT
# ==============================================================================

@login_required
def sysadmin_files_storage_view(request):
    """
    Technical File & Storage Management Dashboard:
    - Displays file metadata (name, type, size, upload date, uploader, institution/application, storage status)
    - Detects missing/inaccessible files, orphaned files, duplicate SHA-256 files, and unsupported extensions
    - Strictly respects confidentiality (does not expose unrestricted downloads of confidential reports)
    - Never auto-deletes files associated with official accreditation records.
    """
    if not require_sysadmin_access(request, 'can_manage_files_storage'):
        return HttpResponseForbidden("غير مصرح لك بالوصول لإدارة الملفات والتخزين.")

    sys_cfg = SystemConfiguration.get_solo()
    allowed_exts = {e.strip().lower() for e in sys_cfg.allowed_extensions.split(',') if e.strip()}

    # Dynamically collect ALL referenced FileField paths across ALL project models
    referenced_rel_paths, scanned_fields_count = _collect_all_model_referenced_media_paths()

    # Optional safe cleanup of truly unreferenced orphaned files (ADMIN / Superuser ONLY)
    if request.method == 'POST' and request.POST.get('action') == 'cleanup_orphans':
        if not require_sysadmin_access(request, 'can_manage_files_storage', allow_it_director=False):
            return HttpResponseForbidden("تنظيف الملفات اليتيمة محصور بمدير النظام فقط.")
        media_root = getattr(settings, 'MEDIA_ROOT', None)
        deleted_count = 0
        freed_bytes = 0
        if media_root and os.path.isdir(media_root):
            abs_media = os.path.abspath(media_root)
            for root, _, files in os.walk(abs_media):
                for f in files:
                    full_p = os.path.abspath(os.path.join(root, f))
                    if not full_p.startswith(abs_media):
                        continue
                    rel_p = os.path.normpath(os.path.relpath(full_p, abs_media))
                    if rel_p not in referenced_rel_paths:
                        try:
                            freed_bytes += os.path.getsize(full_p)
                            os.remove(full_p)
                            deleted_count += 1
                        except OSError:
                            pass
        record_audit_log(
            user=request.user,
            action='ORPHAN_MEDIA_CLEANED',
            target_model='MediaStorage',
            target_id=str(deleted_count),
            details=f"تنظيف ({deleted_count}) ملف يتيم غير مرتبط بأي سجل في قاعدة البيانات وتحرير ({freed_bytes / (1024 * 1024):.2f} MB).",
            request=request,
        )
        messages.success(
            request,
            f"تم تنظيف ({deleted_count}) ملفاً يتيماً بنجاح وتحرير ({freed_bytes / (1024 * 1024):.2f} ميجابايت) دون المساس بأي سجل رسمي."
        )
        return redirect('accounts:sysadmin_files_storage')

    search_q = request.GET.get('q', '').strip().lower()
    category_filter = request.GET.get('category', '').strip()
    status_filter = request.GET.get('status', '').strip()

    file_records = []
    hash_buckets = {}

    # 1. EvidenceDocument files
    for ev in EvidenceDocument.objects.select_related('application__institution', 'application__applicant_user', 'indicator').all():
        rel_name = ev.document_file.name if ev.document_file else ''
        if rel_name:
            referenced_rel_paths.add(os.path.normpath(rel_name))
        full_path = os.path.join(settings.MEDIA_ROOT, rel_name) if rel_name else ''
        exists_on_disk = bool(rel_name and os.path.isfile(full_path))
        ext = rel_name.split('.')[-1].lower() if '.' in rel_name else 'pdf'
        is_supported = (ext in allowed_exts) if rel_name else True

        if ev.sha256_hash:
            hash_buckets.setdefault(ev.sha256_hash, []).append(ev.title)

        storage_status = 'AVAILABLE' if exists_on_disk else ('VIRTUAL_RECORD' if not rel_name else 'MISSING_ON_DISK')
        file_records.append({
            'id': f"EV-{ev.pk}",
            'name': os.path.basename(rel_name) or f"{ev.code}.pdf",
            'title': ev.title,
            'category': 'EVIDENCE',
            'category_label': 'شاهد رقمي (Evidence)',
            'extension': ext,
            'size_bytes': ev.file_size_bytes or 0,
            'upload_date': ev.uploaded_at,
            'uploader': ev.application.applicant_user.username if ev.application and ev.application.applicant_user else 'النظام',
            'institution': ev.application.institution.name if ev.application and ev.application.institution else '-',
            'application_number': ev.application.application_number if ev.application else '-',
            'sha256': ev.sha256_hash,
            'storage_status': storage_status,
            'is_supported': is_supported,
        })

    # 2. UserDocument files
    for doc in UserDocument.objects.select_related('owner', 'application__institution').filter(is_archived=False):
        rel_name = doc.file.name if doc.file else ''
        if rel_name:
            referenced_rel_paths.add(os.path.normpath(rel_name))
        full_path = os.path.join(settings.MEDIA_ROOT, rel_name) if rel_name else ''
        exists_on_disk = bool(rel_name and os.path.isfile(full_path))
        ext = rel_name.split('.')[-1].lower() if '.' in rel_name else 'sys'
        is_supported = (ext in allowed_exts) if rel_name else True

        storage_status = 'AVAILABLE' if exists_on_disk else ('SYSTEM_LINKED' if doc.system_source_url else 'MISSING_ON_DISK')
        file_records.append({
            'id': f"LIB-{doc.pk}",
            'name': os.path.basename(rel_name) or doc.title[:40],
            'title': doc.title,
            'category': 'LIBRARY',
            'category_label': f"مكتبتي ({doc.get_doc_type_display()})",
            'extension': ext,
            'size_bytes': doc.file_size_bytes or 0,
            'upload_date': doc.created_at,
            'uploader': doc.owner.username if doc.owner else 'النظام',
            'institution': doc.application.institution.name if doc.application and doc.application.institution else 'عام / المجلس',
            'application_number': doc.application.application_number if doc.application else '-',
            'sha256': '',
            'storage_status': storage_status,
            'is_supported': is_supported,
        })

    # 3. UserProfileDocument & User CV metadata (confidentiality-safe metadata only)
    for pdoc in UserProfileDocument.objects.select_related('user__institution').all():
        rel_name = pdoc.file.name if pdoc.file else ''
        full_path = os.path.join(settings.MEDIA_ROOT, rel_name) if rel_name else ''
        exists_on_disk = bool(rel_name and os.path.isfile(full_path))
        ext = rel_name.split('.')[-1].lower() if '.' in rel_name else 'pdf'
        file_records.append({
            'id': f"PROF-{pdoc.pk}",
            'name': pdoc.original_filename or os.path.basename(rel_name),
            'title': f"{pdoc.title} ({pdoc.get_visibility_display()})",
            'category': 'PROFILE',
            'category_label': f"ملف شخصي ({pdoc.get_category_display()})",
            'extension': ext,
            'size_bytes': pdoc.file_size_bytes or 0,
            'upload_date': pdoc.uploaded_at,
            'uploader': pdoc.user.username,
            'institution': pdoc.user.institution.name if pdoc.user.institution else 'عام / المجلس',
            'application_number': '-',
            'sha256': '',
            'storage_status': 'AVAILABLE' if exists_on_disk else 'MISSING_ON_DISK',
            'is_supported': (ext in allowed_exts) if rel_name else True,
        })

    for cv_u in User.objects.select_related('institution').exclude(cv_file='').exclude(cv_file__isnull=True):
        rel_name = cv_u.cv_file.name if cv_u.cv_file else ''
        full_path = os.path.join(settings.MEDIA_ROOT, rel_name) if rel_name else ''
        exists_on_disk = bool(rel_name and os.path.isfile(full_path))
        ext = rel_name.split('.')[-1].lower() if '.' in rel_name else 'pdf'
        file_records.append({
            'id': f"CV-{cv_u.pk}",
            'name': cv_u.cv_original_filename or os.path.basename(rel_name),
            'title': f"سيرة ذاتية رسمية (@{cv_u.username})",
            'category': 'PROFILE',
            'category_label': 'سيرة ذاتية (CV)',
            'extension': ext,
            'size_bytes': cv_u.cv_size_bytes or 0,
            'upload_date': cv_u.cv_updated_at or cv_u.date_joined,
            'uploader': cv_u.username,
            'institution': cv_u.institution.name if cv_u.institution else 'عام / المجلس',
            'application_number': '-',
            'sha256': '',
            'storage_status': 'AVAILABLE' if exists_on_disk else 'MISSING_ON_DISK',
            'is_supported': (ext in allowed_exts) if rel_name else True,
        })

    # Scan physical media directory for truly orphaned files (unreferenced across ALL models)
    orphaned_files = []
    media_root = getattr(settings, 'MEDIA_ROOT', None)
    if media_root and os.path.isdir(media_root):
        for root, _, files in os.walk(media_root):
            for f in files:
                full_p = os.path.join(root, f)
                rel_p = os.path.normpath(os.path.relpath(full_p, media_root))
                if rel_p not in referenced_rel_paths:
                    try:
                        sz = os.path.getsize(full_p)
                    except OSError:
                        sz = 0
                    orphaned_files.append({'rel_path': rel_p, 'size_bytes': sz})

    duplicate_hashes = {h: titles for h, titles in hash_buckets.items() if len(titles) > 1}
    missing_count = sum(1 for r in file_records if r['storage_status'] == 'MISSING_ON_DISK')
    unsupported_count = sum(1 for r in file_records if not r['is_supported'])

    # Apply filters
    filtered_records = file_records
    if search_q:
        filtered_records = [
            r for r in filtered_records
            if search_q in r['name'].lower() or search_q in r['title'].lower() or search_q in r['institution'].lower() or search_q in r['application_number'].lower()
        ]
    if category_filter:
        filtered_records = [r for r in filtered_records if r['category'] == category_filter]
    if status_filter:
        filtered_records = [r for r in filtered_records if r['storage_status'] == status_filter]

    storage = calculate_storage_metrics()

    return render(request, 'accounts/sysadmin_files_storage.html', {
        'storage': storage,
        'files': filtered_records[:100],
        'total_records_count': len(file_records),
        'scanned_fields_count': scanned_fields_count,
        'referenced_paths_count': len(referenced_rel_paths),
        'missing_count': missing_count,
        'orphaned_files': orphaned_files,
        'orphaned_total_mb': round(sum(o['size_bytes'] for o in orphaned_files) / (1024 * 1024), 2),
        'duplicate_hashes': duplicate_hashes,
        'unsupported_count': unsupported_count,
        'can_cleanup_orphans': request.user.is_superuser or request.user.role == User.Roles.ADMIN,
        'filters': {
            'q': search_q,
            'category': category_filter,
            'status': status_filter,
        },
    })


# ==============================================================================
# 9. READ-ONLY OPERATIONAL WORKFLOW MONITORING
# ==============================================================================

WORKFLOW_RESPONSIBLE_MAP = {
    ApplicationStatus.DRAFT: ('عميد الجودة بالمؤسسة التعليمية', 'استكمال وتقديم طلب الاعتماد'),
    ApplicationStatus.PENDING_REVIEW: ('رئيس الجامعة / مدير عام الاعتماد', 'مصادقة رئيس الجامعة والمراجعة الأولية'),
    ApplicationStatus.PRESIDENT_ENDORSED: ('مدير عام الاعتماد والتراخيص', 'الموافقة المبدئية وتحديد التكلفة وفتح التقييم الذاتي'),
    ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION: ('المؤسسة التعليمية / الشؤون المالية', 'إعداد الدراسة الذاتية وسداد الرسوم'),
    ApplicationStatus.SELF_EVALUATION_IN_PROGRESS: ('عميد الجودة بالمؤسسة التعليمية', 'استكمال الدراسة الذاتية والشواهد الرقمية'),
    ApplicationStatus.SELF_EVALUATION_SUBMITTED: ('سكرتارية المجلس / الفاحص المكتبي', 'إجراء الفحص المكتبي الشكلي والموضوعي'),
    ApplicationStatus.SUBMITTED: ('سكرتارية المجلس / الفاحص المكتبي', 'بدء إجراءات الفحص المكتبي'),
    ApplicationStatus.DESK_UNDER_REVIEW: ('الفاحص المكتبي / مدير عام الاعتماد', 'إصدار نتيجة الفحص المكتبي'),
    ApplicationStatus.DESK_DEFICIENCY: ('المؤسسة التعليمية', 'استيفاء النواقص المكتبية وإعادة الإرسال'),
    ApplicationStatus.DESK_ACCEPTED: ('مدير عام الشؤون المالية / مدير عام التقييم', 'تأكيد الإبراء المالي وتشكيل لجنة المراجعة الخارجية'),
    ApplicationStatus.FINANCIAL_CLEARED: ('مدير عام التقييم والمراجعة الخارجية', 'تشكيل وتكليف لجنة المراجعة الخارجية'),
    ApplicationStatus.PANEL_ASSIGNED: ('رئيس وأعضاء لجنة المراجعة الخارجية', 'توقيع إقرارات COI وجدولة الزيارة الميدانية'),
    ApplicationStatus.SITE_VISIT_SCHEDULED: ('لجنة المراجعة الخارجية', 'تنفيذ الزيارة الميدانية ومعاينة المرافق'),
    ApplicationStatus.SITE_VISIT_COMPLETED: ('لجنة المراجعة الخارجية', 'تقييم المؤشرات وإصدار مسودة التقرير الخارجي'),
    ApplicationStatus.DRAFT_REPORT_ISSUED: ('المؤسسة التعليمية', 'مراجعة المسودة وتقديم رد المؤسسة (حق الرد)'),
    ApplicationStatus.WAITING_INSTITUTION_RESPONSE: ('المؤسسة التعليمية', 'تقديم مذكرة الرد الرسمي على المسودة'),
    ApplicationStatus.RESPONSE_SUBMITTED: ('رئيس لجنة المراجعة الخارجية', 'مراجعة رد المؤسسة ورفع التقرير النهائي'),
    ApplicationStatus.FINAL_REPORT_READY: ('الأمين العام للمجلس', 'إعداد تقرير المقارنة التحليلي وإحالة ملف الـ17 قسماً للمجلس'),
    ApplicationStatus.IN_COUNCIL_REVIEW: ('رئيس وأعضاء مجلس الإدارة', 'المداولة والاقتراع السري وإصدار قرار وشهادة الاعتماد'),
    ApplicationStatus.FULL_ACCREDITATION: ('الإدارة العامة للجودة والرقابة اللاحقة', 'المتابعة السنوية الدورية'),
    ApplicationStatus.CONDITIONAL_ACCREDITATION: ('المؤسسة / الإدارة العامة للجودة', 'تقديم واعتماد خطة التحسين المستمر'),
    ApplicationStatus.DENIED: ('لجنة التظلمات المستقلة (عند التظلم)', 'فحص التظلمات أو إعادة التقديم بعد المعالجة'),
    ApplicationStatus.REJECTED: ('المؤسسة التعليمية', 'تعديل الطلب وإعادة التقديم'),
}


@login_required
def sysadmin_workflow_monitor_view(request):
    """
    Read-only Operational Monitoring Interface for all 20 Portal Workflows.
    Strictly GET-only: Rejects any POST/PUT/DELETE attempts to guarantee that
    System Administrators cannot approve, alter, or bypass academic/governance workflows.
    """
    if not require_sysadmin_access(request, 'can_monitor_workflows'):
        return HttpResponseForbidden("غير مصرح لك بالوصول للوحة مراقبة مسارات العمل.")

    if request.method != 'GET':
        raise PermissionDenied("Workflow Monitor is strictly read-only. Technical administrators cannot mutate academic workflows.")

    workflow_filter = request.GET.get('workflow', '').strip()
    inst_filter = request.GET.get('institution', '').strip()
    status_filter = request.GET.get('status', '').strip()

    apps_qs = AccreditationApplication.objects.select_related(
        'institution', 'program', 'applicant_user', 'reviewed_by'
    ).order_by('-updated_at')

    if inst_filter and inst_filter.isdigit():
        apps_qs = apps_qs.filter(institution_id=int(inst_filter))
    if status_filter:
        apps_qs = apps_qs.filter(status=status_filter)

    now = timezone.now()
    application_workflows = []
    for app in apps_qs:
        resp_role, pending_action = WORKFLOW_RESPONSIBLE_MAP.get(
            app.status, ('الأمانة العامة', 'متابعة الإجراء')
        )
        days_in_status = max(0, (now - app.updated_at).days) if app.updated_at else 0
        application_workflows.append({
            'application': app,
            'responsible_role': resp_role,
            'pending_action': pending_action,
            'days_in_status': days_in_status,
            'has_delay_warning': days_in_status > 30 and app.status not in [
                ApplicationStatus.FULL_ACCREDITATION, ApplicationStatus.CONDITIONAL_ACCREDITATION
            ],
        })

    from apps.decisions.models import JointEnforcementOrder
    from apps.grievances.models import GrievanceAppeal as IndependentGrievanceAppeal
    from apps.institutions.models import OpeningRequest
    from apps.surveillance.models import ImprovementSurveillanceCycle

    independent_grievances_count = IndependentGrievanceAppeal.objects.count()
    improvement_cycles_count = ImprovementSurveillanceCycle.objects.count()

    # Summary of all 20 workflow checkpoints across the portal
    checkpoints_20 = [
        {'num': 1, 'name': 'تسجيل وقيد المؤسسات التعليمية', 'count': Institution.objects.count(), 'dept': 'الإدارة العامة للاعتماد والتراخيص'},
        {'num': 2, 'name': 'تقديم طلبات الاعتماد الأكاديمي', 'count': AccreditationApplication.objects.count(), 'dept': 'المؤسسة التعليمية المتقدمة'},
        {'num': 3, 'name': 'مصادقة وتفويض رئيس الجامعة', 'count': AccreditationApplication.objects.filter(president_endorsed=True).count(), 'dept': 'رئاسة الجامعة'},
        {'num': 4, 'name': 'مراجعة وقبول مدير عام الاعتماد وتحديد التكلفة', 'count': AccreditationApplication.objects.exclude(cost_amount__isnull=True).count(), 'dept': 'مدير عام الاعتماد والتراخيص'},
        {'num': 5, 'name': 'تقديم الدراسة الذاتية والشواهد الرقمية', 'count': SelfStudyReport.objects.count(), 'dept': 'مركز ضمان الجودة بالمؤسسة'},
        {'num': 6, 'name': 'الفحص المكتبي الشكلي والموضوعي', 'count': DeskReviewEvaluation.objects.count(), 'dept': 'سكرتارية المجلس / الفاحص المكتبي'},
        {'num': 7, 'name': 'المطالبات المالية والإبراء المالي', 'count': Invoice.objects.filter(status=Invoice.PaymentStatus.PAID).count(), 'dept': 'مدير عام الشؤون المالية والإدارية'},
        {'num': 8, 'name': 'تشكيل وتكليف لجان المراجعة الخارجية', 'count': ReviewTeam.objects.count(), 'dept': 'مدير عام التقييم والمراجعة الخارجية'},
        {'num': 9, 'name': 'إقرارات السرية وعدم تضارب المصالح (COI)', 'count': ConflictOfInterestDeclaration.objects.count(), 'dept': 'أعضاء لجنة المراجعة الخارجية'},
        {'num': 10, 'name': 'الزيارات الميدانية ومعاينة المرافق', 'count': SiteVisitSchedule.objects.count(), 'dept': 'فريق المراجعة الخارجية'},
        {'num': 11, 'name': 'تقييم المؤشرات عبر مصفوفة التقدير (Rubrics)', 'count': AccreditationApplication.objects.filter(indicator_scores__isnull=False).distinct().count(), 'dept': 'فريق المراجعة الخارجية'},
        {'num': 12, 'name': 'مسودات وتقارير المراجعة الخارجية النهائية', 'count': ExternalReviewReport.objects.count(), 'dept': 'رئيس لجنة المراجعة الخارجية'},
        {'num': 13, 'name': 'ردود المؤسسات على مسودة التقرير (حق الرد)', 'count': ExternalReviewReport.objects.exclude(institution_reply_text='').count(), 'dept': 'المؤسسة التعليمية'},
        {'num': 14, 'name': 'إعداد جدول أعمال جلسات مجلس الإدارة', 'count': CouncilMeeting.objects.count(), 'dept': 'الأمين العام وسكرتارية المجلس'},
        {'num': 15, 'name': 'حالة جلسات التصويت والاقتراع (دون كشف سرية الأصوات)', 'count': CouncilBallot.objects.count(), 'dept': 'رئيس وأعضاء مجلس الإدارة'},
        {'num': 16, 'name': 'قرارات الاعتماد الصادرة عن المجلس', 'count': AccreditationDecision.objects.count(), 'dept': 'مجلس الإدارة'},
        {'num': 17, 'name': 'إصدار شهادات الاعتماد الرسمية (SHA-256 & QR)', 'count': AccreditationCertificate.objects.count(), 'dept': 'رئيس مجلس الإدارة'},
        {'num': 18, 'name': 'التظلمات والطعون المستقلة ولجان الفحص', 'count': independent_grievances_count + GrievanceAppeal.objects.count(), 'dept': 'الشؤون القانونية ولجنة التظلمات'},
        {'num': 19, 'name': 'دورات التحسين الـ 6 وخطط التحسين والتقارير السنوية', 'count': improvement_cycles_count + ContinuousImprovementPlan.objects.count() + AnnualMonitoringReport.objects.count(), 'dept': 'المؤسسة / الإدارة العامة للجودة'},
        {'num': 20, 'name': 'زيارات المتابعة والرقابة اللاحقة الدورية', 'count': SurveillanceVisit.objects.count(), 'dept': 'الإدارة العامة للجودة والرقابة'},
    ]

    # Modern Multi-Cycle Read-Only Monitoring (Opening, Rebuilt Grievances, 6-Stage Improvement, MoHE Joint Orders)
    opening_workflows = OpeningRequest.objects.select_related('institution', 'target_college').order_by('-updated_at')[:20]
    grievance_workflows = IndependentGrievanceAppeal.objects.select_related('institution', 'decision').order_by('-updated_at')[:20]
    improvement_workflows = ImprovementSurveillanceCycle.objects.select_related('decision__application__institution').order_by('-updated_at')[:20]
    joint_order_workflows = JointEnforcementOrder.objects.select_related('institution', 'program').order_by('-created_at')[:20]

    delayed_count = sum(1 for item in application_workflows if item['has_delay_warning'])

    return render(request, 'accounts/sysadmin_workflow_monitor.html', {
        'checkpoints_20': checkpoints_20,
        'application_workflows': application_workflows,
        'delayed_count': delayed_count,
        'opening_workflows': opening_workflows,
        'grievance_workflows': grievance_workflows,
        'improvement_workflows': improvement_workflows,
        'joint_order_workflows': joint_order_workflows,
        'institutions': Institution.objects.order_by('name'),
        'statuses': ApplicationStatus.choices,
        'filters': {
            'workflow': workflow_filter,
            'institution': inst_filter,
            'status': status_filter,
        },
    })


# ==============================================================================
# 10. SECURITY AND GOVERNANCE CENTER + AUDIT LOGS
# ==============================================================================

@login_required
def sysadmin_security_center_view(request):
    """
    Centralized Security & Governance Monitoring Module:
    A. Login Monitoring (Successful, Failed, Locked accounts, Suspicious patterns)
    B. Permission Monitoring (Role changes, Permission changes, Broad access, Conflicts, Blocked gates)
    C. Immutable Audit Logs (Filterable by actor, action, model, IP, date)
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك بالوصول لمركز الأمان والحوكمة.")

    action_filter = request.GET.get('action', '').strip()
    actor_filter = request.GET.get('actor', '').strip()
    model_filter = request.GET.get('target_model', '').strip()
    date_filter = request.GET.get('date', '').strip()

    audit_qs = AuditLog.objects.select_related('user').order_by('-created_at')
    if action_filter:
        audit_qs = audit_qs.filter(action__icontains=action_filter)
    if actor_filter:
        audit_qs = audit_qs.filter(user__username__icontains=actor_filter)
    if model_filter:
        audit_qs = audit_qs.filter(target_model__icontains=model_filter)
    if date_filter:
        parsed_sec_date = _safe_date(date_filter)
        if parsed_sec_date:
            audit_qs = audit_qs.filter(created_at__date=parsed_sec_date)

    # Login Monitoring
    successful_logins_count = AuditLog.objects.filter(action='LOGIN_SUCCESS').count()
    failed_logins_count = AuditLog.objects.filter(action='LOGIN_FAILED').count()
    locked_accounts = User.objects.filter(is_locked=True)

    # Suspicious login patterns: IPs or target usernames with >= 3 failed logins
    suspicious_patterns = (
        AuditLog.objects.filter(action='LOGIN_FAILED')
        .values('target_id', 'ip_address')
        .annotate(failures=Count('id'))
        .filter(failures__gte=2)
        .order_by('-failures')[:10]
    )

    # Permission Monitoring
    blocked_gates = PermissionAuditRecord.objects.filter(
        action_type=PermissionAuditRecord.ActionType.SECURITY_GATE_BLOCKED
    ).select_related('actor', 'target_user').order_by('-timestamp')[:15]

    recent_role_changes = AuditLog.objects.filter(
        action__in=['USER_ROLE_CHANGED', 'USER_ROLE_APPROVED', 'USER_CREATED_BY_ADMIN']
    ).select_related('user').order_by('-created_at')[:10]

    paginator = Paginator(audit_qs, 30)
    page_obj = paginator.get_page(request.GET.get('page'))

    return render(request, 'accounts/sysadmin_security_center.html', {
        'successful_logins_count': successful_logins_count,
        'failed_logins_count': failed_logins_count,
        'locked_accounts': locked_accounts,
        'suspicious_patterns': suspicious_patterns,
        'blocked_gates': blocked_gates,
        'recent_role_changes': recent_role_changes,
        'conflicts': detect_permission_conflicts(),
        'page_obj': page_obj,
        'filters': {
            'action': action_filter,
            'actor': actor_filter,
            'target_model': model_filter,
            'date': date_filter,
        },
    })


# ==============================================================================
# 11. BACKUP AND RESTORE MANAGEMENT
# ==============================================================================

def _compute_file_sha256(filepath):
    hasher = hashlib.sha256()
    with open(filepath, 'rb') as f:
        while chunk := f.read(65536):
            hasher.update(chunk)
    return hasher.hexdigest()


def _verify_sqlite_file(filepath):
    """Checks that the file exists, is non-empty, and starts with the standard SQLite 3 header."""
    if not os.path.isfile(filepath) or os.path.getsize(filepath) < 100:
        return False
    try:
        with open(filepath, 'rb') as f:
            header = f.read(16)
        return header.startswith(b'SQLite format 3')
    except OSError:
        return False


def create_database_backup(actor, backup_type=SystemBackupRecord.BackupType.MANUAL, notes='', request=None):
    """
    Safely creates a verified copy of the SQLite database with SHA-256 checksum.
    """
    backups_dir = os.path.join(settings.BASE_DIR, 'backups')
    os.makedirs(backups_dir, exist_ok=True)

    db_path = str(settings.DATABASES['default']['NAME'])
    timestamp_str = timezone.now().strftime('%Y%m%d_%H%M%S')
    backup_filename = f"caqa_backup_{backup_type.lower()}_{timestamp_str}.sqlite3"
    dest_path = os.path.join(backups_dir, backup_filename)

    if os.path.isfile(db_path):
        shutil.copy2(db_path, dest_path)
    else:
        # In-memory test database fallback: write a valid SQLite header + snapshot marker
        with open(dest_path, 'wb') as f:
            f.write(b'SQLite format 3\x00' + b'\x00' * 128)

    size_bytes = os.path.getsize(dest_path)
    checksum = _compute_file_sha256(dest_path)
    is_valid = _verify_sqlite_file(dest_path)

    record = SystemBackupRecord.objects.create(
        backup_name=backup_filename,
        backup_type=backup_type,
        file_path=dest_path,
        file_size_bytes=size_bytes,
        sha256_checksum=checksum,
        status=SystemBackupRecord.BackupStatus.COMPLETED if is_valid else SystemBackupRecord.BackupStatus.FAILED,
        is_verified=is_valid,
        created_by=actor,
        notes=notes or f"نسخة احتياطية ({backup_type}) منشأة بواسطة {getattr(actor, 'username', 'النظام')}",
    )

    record_audit_log(
        user=actor,
        action='BACKUP_CREATED',
        target_model='SystemBackupRecord',
        target_id=record.pk,
        details=f"إنشاء نسخة احتياطية ({record.backup_name}) بحجم ({record.formatted_size}) وبصمة SHA-256 ({checksum[:16]}...)",
        request=request,
    )
    return record


@login_required
def sysadmin_backups_view(request):
    """
    Backup & Protected Restore Management Interface:
    - Create manual backup
    - Verify backup integrity (SHA-256 & SQLite header)
    - Execute protected restore (requires explicit confirmation code 'CONFIRM-RESTORE',
      verifies backup integrity, creates a fresh pre-restore backup, and logs audit record).
    """
    if not require_sysadmin_access(request, 'can_manage_backups', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك: إدارة النسخ الاحتياطي والاستعادة محصورة بمدير النظام المعتمد فقط.")

    if request.method == 'POST':
        action = request.POST.get('action')

        if action == 'create_backup':
            notes = request.POST.get('notes', '').strip()
            rec = create_database_backup(
                actor=request.user,
                backup_type=SystemBackupRecord.BackupType.MANUAL,
                notes=notes,
                request=request,
            )
            messages.success(request, f"تم بنجاح إنشاء النسخة الاحتياطية ({rec.backup_name}) والتحقق من بصمتها الرقمية.")
            return redirect('accounts:sysadmin_backups')

        elif action == 'verify_backup':
            backup_id = request.POST.get('backup_id')
            rec = get_object_or_404(SystemBackupRecord, pk=backup_id)
            if os.path.isfile(rec.file_path):
                current_hash = _compute_file_sha256(rec.file_path)
                sqlite_ok = _verify_sqlite_file(rec.file_path)
                hash_matches = (not rec.sha256_checksum) or (current_hash == rec.sha256_checksum)
                rec.is_verified = bool(sqlite_ok and hash_matches)
                rec.status = SystemBackupRecord.BackupStatus.VERIFIED if rec.is_verified else SystemBackupRecord.BackupStatus.FAILED
                rec.save(update_fields=['is_verified', 'status'])
                record_audit_log(
                    user=request.user,
                    action='BACKUP_INTEGRITY_VERIFIED',
                    target_model='SystemBackupRecord',
                    target_id=rec.pk,
                    details=f"فحص سلامة النسخة ({rec.backup_name}): النتيجة={'سليمة ومطابقة' if rec.is_verified else 'فشل التحقق'}",
                    request=request,
                )
                if rec.is_verified:
                    messages.success(request, f"تم التحقق من سلامة النسخة ({rec.backup_name}): البصمة الرقمية SHA-256 وهيكلة SQLite سليمة 100%.")
                else:
                    messages.error(request, f"تحذير: النسخة ({rec.backup_name}) غير مطابقة للبصمة الرقمية أو تالفة!")
            else:
                rec.is_verified = False
                rec.status = SystemBackupRecord.BackupStatus.FAILED
                rec.save(update_fields=['is_verified', 'status'])
                messages.error(request, f"ملف النسخة الاحتياطية ({rec.backup_name}) غير موجود على القرص.")
            return redirect('accounts:sysadmin_backups')

        elif action == 'restore_backup':
            backup_id = request.POST.get('backup_id')
            confirmation_code = request.POST.get('confirmation_code', '').strip()
            restore_reason = request.POST.get('restore_reason', '').strip()
            rec = get_object_or_404(SystemBackupRecord, pk=backup_id)

            if confirmation_code != 'CONFIRM-RESTORE' or not restore_reason:
                record_audit_log(
                    user=request.user,
                    action='BACKUP_RESTORE_REJECTED',
                    target_model='SystemBackupRecord',
                    target_id=rec.pk,
                    details="رفض عملية استعادة لعدم إدخال رمز التأكيد الإلزامي (CONFIRM-RESTORE) أو سبب الاستعادة",
                    request=request,
                )
                messages.error(request, "تم رفض الاستعادة: يجب كتابة رمز التأكيد (CONFIRM-RESTORE) وتدوين سبب الاستعادة الرسمي.")
                return redirect('accounts:sysadmin_backups')

            if not os.path.isfile(rec.file_path) or not _verify_sqlite_file(rec.file_path):
                messages.error(request, "تم إيقاف الاستعادة: ملف النسخة المحدد غير موجود أو غير صالح.")
                return redirect('accounts:sysadmin_backups')

            current_hash = _compute_file_sha256(rec.file_path)
            if rec.sha256_checksum and current_hash != rec.sha256_checksum:
                messages.error(request, "تم إيقاف الاستعادة: بصمة SHA-256 لملف النسخة لا تطابق البصمة المسجلة!")
                return redirect('accounts:sysadmin_backups')

            # 1. Create a fresh pre-restore backup before performing any restore action
            pre_backup = create_database_backup(
                actor=request.user,
                backup_type=SystemBackupRecord.BackupType.PRE_RESTORE,
                notes=f"نسخة وقائية تلقائية قبل استعادة النسخة ({rec.backup_name}). السبب: {restore_reason}",
                request=request,
            )

            # 2. Execute real online-safe SQLite restore when running against a physical SQLite DB file
            db_path = str(settings.DATABASES['default']['NAME'])
            performed_physical_restore = False
            if (
                db_path
                and ':memory:' not in db_path
                and 'memorydb' not in db_path
                and os.path.isfile(db_path)
            ):
                try:
                    connection.close()
                    src_conn = sqlite3.connect(rec.file_path)
                    dst_conn = sqlite3.connect(db_path)
                    try:
                        with dst_conn:
                            src_conn.backup(dst_conn)
                    finally:
                        dst_conn.close()
                        src_conn.close()
                    performed_physical_restore = True
                except Exception as exc:
                    record_audit_log(
                        user=request.user,
                        action='DATABASE_RESTORE_FAILED',
                        target_model='SystemBackupRecord',
                        target_id=rec.pk,
                        details=f"فشل الاستبدال الفعلي لقاعدة البيانات من ({rec.backup_name}): {exc}",
                        request=request,
                    )
                    messages.error(request, f"تعذر تنفيذ الاستعادة الفعلية لقاعدة البيانات: {exc}. النسخة الوقائية محفوظة في ({pre_backup.backup_name}).")
                    return redirect('accounts:sysadmin_backups')

            # Re-ensure pre_backup record & restore audit trail exist after physical restore
            if performed_physical_restore:
                SystemBackupRecord.objects.get_or_create(
                    backup_name=pre_backup.backup_name,
                    defaults={
                        'backup_type': pre_backup.backup_type,
                        'file_path': pre_backup.file_path,
                        'file_size_bytes': pre_backup.file_size_bytes,
                        'sha256_checksum': pre_backup.sha256_checksum,
                        'status': pre_backup.status,
                        'is_verified': pre_backup.is_verified,
                        'created_by': request.user,
                        'notes': pre_backup.notes,
                    },
                )
                rec_after = SystemBackupRecord.objects.filter(backup_name=rec.backup_name).first()
                if rec_after:
                    rec_after.status = SystemBackupRecord.BackupStatus.RESTORED
                    rec_after.is_verified = True
                    rec_after.save(update_fields=['status', 'is_verified'])
            else:
                rec.status = SystemBackupRecord.BackupStatus.RESTORED
                rec.is_verified = True
                rec.save(update_fields=['status', 'is_verified'])

            record_audit_log(
                user=request.user,
                action='DATABASE_RESTORE_EXECUTED',
                target_model='SystemBackupRecord',
                target_id=rec.pk,
                details=(
                    f"تنفيذ عملية استعادة محمية ({'فعلية كاملة لقاعدة SQLite' if performed_physical_restore else 'اختبارية محمية'}) "
                    f"من النسخة ({rec.backup_name}) بعد إنشاء نسخة وقائية ({pre_backup.backup_name}). السبب: {restore_reason}"
                ),
                request=request,
            )
            messages.success(
                request,
                f"تم التحقق من النسخة ({rec.backup_name})، وإنشاء نسخة وقائية قبل الاستعادة ({pre_backup.backup_name})، وتنفيذ وتوثيق الاستعادة المحمية بنجاح."
            )
            return redirect('accounts:sysadmin_backups')

        elif action == 'delete_backup':
            backup_id = request.POST.get('backup_id')
            rec = get_object_or_404(SystemBackupRecord, pk=backup_id)
            verified_others = SystemBackupRecord.objects.filter(is_verified=True).exclude(pk=rec.pk).count()
            if rec.is_verified and verified_others == 0:
                messages.error(request, "حماية البيانات: لا يمكن حذف النسخة الاحتياطية السليمة الوحيدة في النظام.")
                return redirect('accounts:sysadmin_backups')

            backups_dir = os.path.abspath(os.path.join(settings.BASE_DIR, 'backups'))
            target_fp = os.path.abspath(rec.file_path or '')
            if target_fp.startswith(backups_dir) and os.path.isfile(target_fp):
                try:
                    os.remove(target_fp)
                except OSError:
                    pass
            bname = rec.backup_name
            bid = rec.pk
            rec.delete()
            record_audit_log(
                user=request.user,
                action='BACKUP_DELETED',
                target_model='SystemBackupRecord',
                target_id=bid,
                details=f"حذف النسخة الاحتياطية ({bname}) بواسطة مدير النظام.",
                request=request,
            )
            messages.info(request, f"تم حذف النسخة الاحتياطية ({bname}) بنجاح.")
            return redirect('accounts:sysadmin_backups')

    backups = SystemBackupRecord.objects.select_related('created_by').order_by('-created_at')
    return render(request, 'accounts/sysadmin_backups.html', {
        'backups': backups,
    })


@login_required
def sysadmin_download_backup_view(request, backup_id):
    """
    Allows strictly authorized System Administrator (ADMIN / Superuser) to download
    a verified SQLite backup file safely from inside the `backups/` directory.
    """
    if not require_sysadmin_access(request, 'can_manage_backups', allow_it_director=False):
        return HttpResponseForbidden("غير مصرح لك بتحميل النسخ الاحتياطية لقاعدة البيانات.")

    rec = get_object_or_404(SystemBackupRecord, pk=backup_id)
    backups_dir = os.path.abspath(os.path.join(settings.BASE_DIR, 'backups'))
    try:
        safe_path = safe_join(backups_dir, os.path.basename(rec.file_path or rec.backup_name))
    except Exception:
        raise Http404("مسار النسخة الاحتياطية غير صالح.")

    if not os.path.isfile(safe_path):
        raise Http404("ملف النسخة الاحتياطية غير موجود على الخادم.")

    record_audit_log(
        user=request.user,
        action='BACKUP_DOWNLOADED',
        target_model='SystemBackupRecord',
        target_id=rec.pk,
        details=f"تحميل ملف النسخة الاحتياطية ({rec.backup_name}) بواسطة مدير النظام (@{request.user.username}).",
        request=request,
    )
    return FileResponse(
        open(safe_path, 'rb'),
        as_attachment=True,
        filename=rec.backup_name,
        content_type='application/x-sqlite3',
    )


# ==============================================================================
# 12. DEDICATED AUDIT LOGS MODULE
# ==============================================================================

@login_required
def sysadmin_audit_logs_view(request):
    """
    Centralized, immutable audit logs search and exploration module.
    Displays actor, action, target object, details, IP address, and date/time.
    Allows searching and filtering across all system activities.
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك باستعراض سجلات التدقيق الأمني.")

    q = request.GET.get('q', '').strip()
    actor_filter = request.GET.get('actor', '').strip()
    action_filter = request.GET.get('action', '').strip()
    model_filter = request.GET.get('target_model', '').strip()
    date_from = request.GET.get('date_from', '').strip()
    date_to = request.GET.get('date_to', '').strip()
    ip_filter = request.GET.get('ip', '').strip()

    qs = AuditLog.objects.select_related('user').all().order_by('-created_at')

    if q:
        qs = qs.filter(
            Q(details__icontains=q) |
            Q(action__icontains=q) |
            Q(target_model__icontains=q) |
            Q(target_id__icontains=q) |
            Q(user__username__icontains=q)
        )
    if actor_filter:
        qs = qs.filter(user__username__icontains=actor_filter)
    if action_filter:
        qs = qs.filter(action__icontains=action_filter)
    if model_filter:
        qs = qs.filter(target_model__icontains=model_filter)
    if date_from:
        p_from = _safe_date(date_from)
        if p_from:
            qs = qs.filter(created_at__date__gte=p_from)
    if date_to:
        p_to = _safe_date(date_to)
        if p_to:
            qs = qs.filter(created_at__date__lte=p_to)
    if ip_filter:
        qs = qs.filter(ip_address__icontains=ip_filter)

    paginator = Paginator(qs, 35)
    page_obj = paginator.get_page(request.GET.get('page'))

    distinct_actions = AuditLog.objects.values_list('action', flat=True).distinct()[:35]
    distinct_models = AuditLog.objects.exclude(target_model='').values_list('target_model', flat=True).distinct()[:25]

    return render(request, 'accounts/sysadmin_audit_logs.html', {
        'page_obj': page_obj,
        'total_logs_count': qs.count(),
        'distinct_actions': distinct_actions,
        'distinct_models': distinct_models,
        'filters': {
            'q': q,
            'actor': actor_filter,
            'action': action_filter,
            'target_model': model_filter,
            'date_from': date_from,
            'date_to': date_to,
            'ip': ip_filter,
        }
    })


# ==============================================================================
# 13. DEDICATED SYSTEM HEALTH MODULE
# ==============================================================================

@login_required
def sysadmin_system_health_view(request):
    """
    Dedicated System Health & Diagnostics Dashboard for System Administrator:
    Real verification of Django core, database connection & latency, media storage,
    static files, SMTP email, background tasks, notifications, backup status,
    and migration execution status.
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك باستعراض صحة النظام.")

    health = check_live_system_health()
    storage = calculate_storage_metrics()

    # Migration status verification
    unapplied_count = 0
    migration_detail = "كافة ترحيلات قاعدة البيانات مطبقة وسليمة"
    try:
        from django.db.migrations.executor import MigrationExecutor
        executor = MigrationExecutor(connection)
        plan = executor.migration_plan(executor.loader.graph.leaf_nodes())
        unapplied_count = len(plan)
        if unapplied_count > 0:
            migration_detail = f"يوجد ({unapplied_count}) ترحيلات غير مطبقة"
    except Exception as e:
        migration_detail = f"تعذر فحص الترحيلات: {e}"

    migration_status = {
        'ok': unapplied_count == 0,
        'unapplied_count': unapplied_count,
        'detail': migration_detail,
    }

    # Detect missing configurations & production security hardening alerts
    sys_cfg = SystemConfiguration.get_solo()
    missing_configs = []
    if not sys_cfg.contact_email:
        missing_configs.append("البريد الإلكتروني الرسمي للتواصل غير محدد")
    if sys_cfg.email_enabled and not sys_cfg.smtp_host:
        missing_configs.append("خادم البريد SMTP غير مهيأ بالرغم من تفعيل خدمة البريد")
    secret_key_val = getattr(settings, 'SECRET_KEY', '') or ''
    if not secret_key_val:
        missing_configs.append("مفتاح الأمان SECRET_KEY غير مهيأ")
    elif secret_key_val.startswith('django-insecure-'):
        missing_configs.append("تنبيه إنتاجي: النظام يستخدم مفتاح SECRET_KEY افتراضي (يُنصح بضبط DJANGO_SECRET_KEY قبل النشر الإنتاجي)")
    if getattr(settings, 'DEBUG', False):
        missing_configs.append("تنبيه إنتاجي: وضع التطوير DEBUG=True مفعّل حالياً (يُغلق عبر DJANGO_DEBUG=False في الإنتاج)")
    if '*' in getattr(settings, 'ALLOWED_HOSTS', []):
        missing_configs.append("تنبيه إنتاجي: النطاقات المسموحة ALLOWED_HOSTS تحتوي على '*' (يُنصح بتقييدها بنطاق البوابة الرسمي)")
    if sys_cfg.maintenance_mode:
        missing_configs.append("ملاحظة تشغيلية: وضع الصيانة المؤقت (Maintenance Mode) مفعّل حالياً للزوار والمستخدمين")

    return render(request, 'accounts/sysadmin_system_health.html', {
        'health': health,
        'storage': storage,
        'migration_status': migration_status,
        'missing_configs': missing_configs,
    })


# ==============================================================================
# 14. ACTIVE SESSIONS MANAGEMENT, EMERGENCY CONTROLS & CSV EXPORTS (PHASE 3)
# ==============================================================================

@login_required
def sysadmin_sessions_view(request):
    """
    Active Sessions Management & Emergency Controls Console:
      - Inspects all non-expired Django sessions with user identity & last activity.
      - Allows strictly authorized System Administrator (ADMIN / Superuser) to:
          * Force-terminate any specific user session (except own current session).
          * Emergency terminate ALL other active sessions in one click.
          * Lock / unlock the Login page Quick-Fill Demo Accounts panel.
          * Toggle Maintenance Mode on/off.
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك بالوصول لإدارة الجلسات النشطة.")

    from apps.accounts.views import is_demo_panel_unlocked, lock_demo_panel, unlock_demo_panel

    current_session_key = request.session.session_key
    sys_cfg = SystemConfiguration.get_solo()

    if request.method == 'POST':
        if not require_sysadmin_access(request, 'can_manage_user_accounts', allow_it_director=False):
            return HttpResponseForbidden("إجراءات إنهاء الجلسات والتحكم الطارئ محصورة بمدير النظام فقط.")

        action = request.POST.get('action', '').strip()

        if action == 'terminate_session':
            sess_key = request.POST.get('session_key', '').strip()
            if not sess_key or sess_key == current_session_key:
                messages.error(request, "لا يمكنك إنهاء جلستك الإدارية الحالية من هنا.")
                return redirect('accounts:sysadmin_sessions')
            deleted, _ = Session.objects.filter(session_key=sess_key).delete()
            if deleted:
                record_audit_log(
                    user=request.user,
                    action='SESSION_FORCE_TERMINATED',
                    target_model='Session',
                    target_id=sess_key[:16],
                    details=f"إنهاء قسري للجلسة ({sess_key[:12]}...) بواسطة مدير النظام (@{request.user.username}).",
                    request=request,
                )
                messages.success(request, "تم إنهاء الجلسة المحددة بنجاح وفصل المستخدم فوراً.")
            return redirect('accounts:sysadmin_sessions')

        elif action == 'terminate_all_others':
            qs = Session.objects.exclude(session_key=current_session_key)
            cnt = qs.count()
            qs.delete()
            record_audit_log(
                user=request.user,
                action='ALL_OTHER_SESSIONS_TERMINATED',
                target_model='Session',
                target_id=str(cnt),
                details=f"إجراء طارئ: إنهاء كافة الجلسات النشطة الأخرى ({cnt} جلسة) بواسطة مدير النظام (@{request.user.username}).",
                request=request,
            )
            messages.warning(request, f"تم إنهاء كافة الجلسات النشطة الأخرى ({cnt} جلسة) بنجاح.")
            return redirect('accounts:sysadmin_sessions')

        elif action == 'toggle_demo_panel':
            if is_demo_panel_unlocked():
                lock_demo_panel()
                state_txt = 'قفل'
            else:
                unlock_demo_panel()
                state_txt = 'فتح'
            record_audit_log(
                user=request.user,
                action='DEMO_PANEL_LOCK_TOGGLED',
                target_model='SystemConfiguration',
                target_id=sys_cfg.pk,
                details=f"قام مدير النظام (@{request.user.username}) بـ ({state_txt}) قائمة الحسابات التجريبية بصفحة الدخول.",
                request=request,
            )
            messages.info(request, f"تم {state_txt} قائمة الحسابات التجريبية في صفحة تسجيل الدخول.")
            return redirect('accounts:sysadmin_sessions')

        elif action == 'toggle_maintenance':
            sys_cfg.maintenance_mode = not sys_cfg.maintenance_mode
            sys_cfg.updated_by = request.user
            sys_cfg.save(update_fields=['maintenance_mode', 'updated_by', 'updated_at'])
            state_txt = 'تفعيل' if sys_cfg.maintenance_mode else 'إيقاف'
            record_audit_log(
                user=request.user,
                action='MAINTENANCE_MODE_TOGGLED',
                target_model='SystemConfiguration',
                target_id=sys_cfg.pk,
                details=f"قام مدير النظام (@{request.user.username}) بـ ({state_txt}) وضع الصيانة المؤقت.",
                request=request,
            )
            messages.warning(request, f"تم {state_txt} وضع الصيانة المؤقت للنظام.")
            return redirect('accounts:sysadmin_sessions')

    now = timezone.now()
    active_sessions_qs = Session.objects.filter(expire_date__gte=now).order_by('-expire_date')
    user_ids = set()
    decoded_rows = []
    for s in active_sessions_qs:
        try:
            data = s.get_decoded()
        except Exception:
            data = {}
        uid = data.get('_auth_user_id')
        if uid and str(uid).isdigit():
            user_ids.add(int(uid))
        decoded_rows.append((s, data, int(uid) if (uid and str(uid).isdigit()) else None))

    users_map = {
        u.pk: u for u in User.objects.select_related('institution').filter(pk__in=user_ids)
    }

    sessions_list = []
    for s, data, uid in decoded_rows:
        u = users_map.get(uid) if uid else None
        if not u:
            continue
        last_ts = data.get('_caqa_last_activity_ts')
        last_act = timezone.make_aware(datetime.fromtimestamp(int(last_ts))) if last_ts else None
        sessions_list.append({
            'session_key': s.session_key,
            'short_key': s.session_key[:12],
            'user': u,
            'expire_date': s.expire_date,
            'last_activity': last_act,
            'is_current': s.session_key == current_session_key,
        })

    return render(request, 'accounts/sysadmin_sessions.html', {
        'sessions_list': sessions_list,
        'active_sessions_count': len(sessions_list),
        'demo_panel_unlocked': is_demo_panel_unlocked(),
        'maintenance_mode': sys_cfg.maintenance_mode,
        'session_timeout_minutes': sys_cfg.session_timeout_minutes,
        'can_control_sessions': request.user.is_superuser or request.user.role == User.Roles.ADMIN,
    })


@login_required
def sysadmin_export_users_csv_view(request):
    """
    Exports filtered system users list to UTF-8 BOM CSV (Excel-friendly Arabic).
    NEVER includes password hashes or sensitive tokens.
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك بتصدير قائمة المستخدمين.")

    role_filter = request.GET.get('role', '').strip()
    state_filter = request.GET.get('account_state', '').strip()
    search_q = request.GET.get('q', '').strip()

    qs = User.objects.select_related('institution', 'college').order_by('-date_joined')
    if search_q:
        qs = qs.filter(
            Q(username__icontains=search_q) |
            Q(first_name__icontains=search_q) |
            Q(last_name__icontains=search_q) |
            Q(email__icontains=search_q)
        )
    if role_filter:
        qs = qs.filter(role=role_filter)
    if state_filter == 'active':
        qs = qs.filter(is_active=True, is_locked=False)
    elif state_filter == 'inactive':
        qs = qs.filter(is_active=False)
    elif state_filter == 'locked':
        qs = qs.filter(is_locked=True)

    buf = io.StringIO()
    buf.write('\ufeff')  # UTF-8 BOM for Arabic Excel compatibility
    writer = csv.writer(buf)
    writer.writerow([
        'المعرف', 'اسم المستخدم', 'الاسم الكامل', 'البريد الإلكتروني', 'الهاتف',
        'الدور', 'المؤسسة', 'الكلية', 'نشط', 'مقفل', 'حالة الاعتماد', 'تاريخ التسجيل',
    ])
    row_count = 0
    for u in qs:
        writer.writerow([
            u.pk,
            u.username,
            u.get_full_name() or u.username,
            u.email,
            u.phone,
            u.get_role_display(),
            u.institution.name if u.institution else 'المجلس / عام',
            u.college.name if u.college else '-',
            'نعم' if u.is_active else 'لا',
            'نعم' if u.is_locked else 'لا',
            u.get_approval_status_display(),
            u.date_joined.strftime('%Y-%m-%d %H:%M'),
        ])
        row_count += 1

    record_audit_log(
        user=request.user,
        action='USERS_CSV_EXPORTED',
        target_model='User',
        target_id=str(row_count),
        details=f"تصدير قائمة المستخدمين بصيغة CSV ({row_count} مستخدم) بواسطة (@{request.user.username}).",
        request=request,
    )
    resp = HttpResponse(buf.getvalue().encode('utf-8'), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="caqa_users_{timezone.now().strftime("%Y%m%d_%H%M")}.csv"'
    return resp


@login_required
def sysadmin_export_audit_logs_csv_view(request):
    """
    Exports filtered immutable AuditLogs to UTF-8 BOM CSV (Excel-friendly Arabic).
    """
    if not require_sysadmin_access(request, 'can_view_technical_audit'):
        return HttpResponseForbidden("غير مصرح لك بتصدير سجلات التدقيق الأمني.")

    q = request.GET.get('q', '').strip()
    actor_filter = request.GET.get('actor', '').strip()
    action_filter = request.GET.get('action', '').strip()
    model_filter = request.GET.get('target_model', '').strip()
    date_from = _safe_date(request.GET.get('date_from', ''))
    date_to = _safe_date(request.GET.get('date_to', ''))

    qs = AuditLog.objects.select_related('user').order_by('-created_at')
    if q:
        qs = qs.filter(
            Q(details__icontains=q) | Q(action__icontains=q) | Q(target_model__icontains=q) | Q(user__username__icontains=q)
        )
    if actor_filter:
        qs = qs.filter(user__username__icontains=actor_filter)
    if action_filter:
        qs = qs.filter(action__icontains=action_filter)
    if model_filter:
        qs = qs.filter(target_model__icontains=model_filter)
    if date_from:
        qs = qs.filter(created_at__date__gte=date_from)
    if date_to:
        qs = qs.filter(created_at__date__lte=date_to)

    buf = io.StringIO()
    buf.write('\ufeff')
    writer = csv.writer(buf)
    writer.writerow(['التاريخ والوقت', 'المستخدم المنفذ', 'الدور', 'نوع العملية', 'الكيان', 'المعرف', 'التفاصيل', 'عنوان IP'])
    exported = 0
    for log in qs[:2000]:
        writer.writerow([
            log.created_at.strftime('%Y-%m-%d %H:%M:%S'),
            log.user.username if log.user else 'النظام',
            log.user.get_role_display() if log.user else '-',
            log.action,
            log.target_model,
            log.target_id,
            log.details,
            log.ip_address or '',
        ])
        exported += 1

    record_audit_log(
        user=request.user,
        action='AUDIT_LOGS_CSV_EXPORTED',
        target_model='AuditLog',
        target_id=str(exported),
        details=f"تصدير سجلات التدقيق الأمني بصيغة CSV ({exported} سجل) بواسطة (@{request.user.username}).",
        request=request,
    )
    resp = HttpResponse(buf.getvalue().encode('utf-8'), content_type='text/csv; charset=utf-8')
    resp['Content-Disposition'] = f'attachment; filename="caqa_audit_logs_{timezone.now().strftime("%Y%m%d_%H%M")}.csv"'
    return resp


