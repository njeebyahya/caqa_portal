from datetime import timedelta
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.utils import timezone
from django.db import transaction
from .models import (
    SiteVisitSchedule,
    FacilityInspection,
    StakeholderInterview,
    AcademicAuditRecord,
    AccreditationVisitRecord,
)
from apps.accreditation.models import AccreditationApplication, StageChoices, ApplicationStatus
from apps.institutions.models import Institution
from apps.accounts.models import User, record_audit_log, send_notification
from apps.accreditation.workflow import WorkflowEngine

@login_required
def site_visit_console(request, app_pk):
    from apps.accreditation.views import _verify_tenant_access, _verify_reviewer_access
    from apps.accreditation.phase2_views import (
        is_assigned_chairperson,
        is_assigned_team_member,
        has_clean_coi,
        is_dossier_dispatched,
    )

    application = get_object_or_404(AccreditationApplication, pk=app_pk)

    # Strict Tenant Isolation Guard (Covers INSTITUTION_OFFICER, COLLEGE_QUALITY_OFFICER, COLLEGE_DEAN, UNIVERSITY_PRESIDENT)
    if not _verify_tenant_access(request, application):
        return HttpResponseForbidden("غير مصرح لك: ملف الزيارة الميدانية يتبع مؤسسة تعليمية أو كلية أخرى.")

    # Strict Reviewer Assignment + COI + Dossier Dispatch Guard (no is_staff bypass)
    if request.user.role == User.Roles.EXTERNAL_REVIEWER and not request.user.is_superuser:
        if not _verify_reviewer_access(request, application):
            return HttpResponseForbidden("غير مصرح لك: لست عضواً مكلفاً بتحكيم هذا الطلب أو لم يتم توجيه التكليف من السكرتارية بعد.")
        if not has_clean_coi(request.user, application):
            return HttpResponseForbidden("يجب توقيع إقرار النزاهة وخلو المصلحة أولاً قبل الوصول لمنصة الزيارة الميدانية.")
        if not is_dossier_dispatched(application):
            return HttpResponseForbidden("بانتظار إرسال ملف التقييم الذاتي والشواهد وخطة الزيارة من سكرتارية الأمانة العامة أولاً.")

    is_panel_chair = is_assigned_chairperson(request.user, application)
    is_panel_member = is_assigned_team_member(request.user, application) and not is_panel_chair
    can_manage_visit_schedule = bool(
        request.user.is_superuser
        or request.user.role in [
            User.Roles.DG_ACCREDITATION,
            User.Roles.COUNCIL_SECRETARY,
            User.Roles.COUNCIL_SECRETARY_GENERAL,
            User.Roles.ADMIN,
        ]
        or is_panel_chair
    )
    can_log_visit_activities = bool(is_panel_chair or is_panel_member or request.user.is_superuser)

    # Do NOT auto-create a SiteVisitSchedule on GET (prevents premature fake schedules in Stages 1-3!)
    visit = SiteVisitSchedule.objects.filter(application=application).first()

    if request.method == 'POST':
        action = request.POST.get('action')
        
        if action == 'update_schedule':
            if not can_manage_visit_schedule:
                return HttpResponseForbidden("غير مصرح لك: تعديل واعتماد جدول الزيارة الميدانية وإتمامها محصور بأمانة المجلس ورئيس فريق التقييم الخارجي فقط.")

            if not visit:
                visit = SiteVisitSchedule.objects.create(
                    application=application,
                    start_date=request.POST.get('start_date') or timezone.now().date(),
                    end_date=request.POST.get('end_date') or (timezone.now().date() + timezone.timedelta(days=3)),
                    visit_location=request.POST.get('visit_location', '') or f"المقر الرئيسي لـ {application.institution.name}",
                    agenda_details=request.POST.get('agenda_details', ''),
                )

            old_start = str(visit.start_date)
            old_end = str(visit.end_date)
            old_status = visit.status

            visit.start_date = request.POST.get('start_date') or visit.start_date
            visit.end_date = request.POST.get('end_date') or visit.end_date
            visit.visit_location = request.POST.get('visit_location', visit.visit_location)
            visit.agenda_details = request.POST.get('agenda_details', visit.agenda_details)
            visit.logistics_coordinator = request.POST.get('logistics_coordinator', '')
            new_status = request.POST.get('status', visit.status)
            visit.status = new_status
            visit.final_exit_meeting_notes = request.POST.get('final_exit_meeting_notes', '')
            visit.save()

            record_audit_log(
                user=request.user,
                action='SITE_VISIT_SCHEDULE_UPDATED',
                target_model='SiteVisitSchedule',
                target_id=visit.pk,
                details=f"تحديث جدول الزيارة الميدانية للطلب ({application.application_number}) بالحالة ({visit.get_status_display()})",
                request=request
            )

            from apps.site_visits.services import (
                notify_site_visit_plan_published,
                notify_site_visit_schedule_changed,
                notify_site_visit_cancelled,
                notify_site_visit_completed,
            )

            if visit.status == SiteVisitSchedule.VisitStatus.COMPLETED:
                try:
                    if application.status == ApplicationStatus.PANEL_ASSIGNED:
                        WorkflowEngine.execute_transition(
                            application=application,
                            target_status=ApplicationStatus.SITE_VISIT_SCHEDULED,
                            user=request.user,
                            reason="تأكيد وجدولة الزيارة الميدانية",
                            request=request
                        )
                    WorkflowEngine.execute_transition(
                        application=application,
                        target_status=ApplicationStatus.SITE_VISIT_COMPLETED,
                        user=request.user,
                        reason="اختتام الزيارة الميدانية وتوثيق محضر اللقاء الختامي",
                        request=request
                    )
                    messages.success(request, "تم تسجيل اكتمال الزيارة الميدانية بنجاح وانتقال الطلب للمرحلة 5.")
                except Exception as e:
                    messages.warning(request, f"تم حفظ الزيارة: {e}")

                # Scenario 31: Site visit completion notification
                notify_site_visit_completed(visit)

            elif visit.status == SiteVisitSchedule.VisitStatus.POSTPONED or 'cancel_visit' in request.POST:
                cancel_reason = request.POST.get('cancel_reason', request.POST.get('final_exit_meeting_notes', '')).strip()
                # Scenario 30: Site visit cancelled / postponed
                notify_site_visit_cancelled(visit, reason=cancel_reason)
                messages.warning(request, "تم تسجيل تأجيل الزيارة الميدانية وإشعار كافة المشاركين والمؤسسة.")

            elif old_start != str(visit.start_date) or old_end != str(visit.end_date):
                if application.status == ApplicationStatus.PANEL_ASSIGNED:
                    try:
                        WorkflowEngine.execute_transition(
                            application=application,
                            target_status=ApplicationStatus.SITE_VISIT_SCHEDULED,
                            user=request.user,
                            reason="تأكيد وجدولة الزيارة الميدانية",
                            request=request
                        )
                    except Exception:
                        pass
                # Scenario 28: Schedule changed
                notify_site_visit_schedule_changed(visit, old_dates=f"{old_start} إلى {old_end}")
                messages.success(request, "تم تحديث مواعيد الزيارة الميدانية وإشعار المؤسسة والمحكمين بالتعديل.")

            else:
                if application.status == ApplicationStatus.PANEL_ASSIGNED:
                    try:
                        WorkflowEngine.execute_transition(
                            application=application,
                            target_status=ApplicationStatus.SITE_VISIT_SCHEDULED,
                            user=request.user,
                            reason="تأكيد وجدولة الزيارة الميدانية",
                            request=request
                        )
                    except Exception:
                        pass
                # Scenario 27: Published / Confirmed site visit plan
                notify_site_visit_plan_published(visit)
                messages.success(request, "تم اعتماد وتثبيت خطة الزيارة الميدانية وإشعار المؤسسة وفريق التقييم.")

            try:
                from apps.accounts.library_service import sync_system_assets_to_library
                sync_system_assets_to_library()
            except Exception:
                pass

            return redirect('site_visits:console', app_pk=application.pk)

        elif action == 'request_correction':
            if not (request.user.is_council or request.user.is_staff):
                messages.error(request, "غير مصرح لك بطلب تصحيحات إدارية.")
                return redirect('site_visits:console', app_pk=application.pk)

            correction_reason = request.POST.get('correction_reason', '').strip()
            reviewer_id = request.POST.get('reviewer_id')
            target_reviewer = User.objects.filter(pk=reviewer_id).first() if reviewer_id else None

            from apps.site_visits.services import notify_assignment_or_visit_requires_correction
            notify_assignment_or_visit_requires_correction(application, target_reviewer=target_reviewer, reason=correction_reason)
            messages.warning(request, "تم تسجيل طلب الاستدراك والتصحيح وإشعار المعنيين.")
            return redirect('site_visits:console', app_pk=application.pk)

        elif action in ['add_facility', 'add_interview', 'add_academic_audit']:
            if not can_log_visit_activities:
                return HttpResponseForbidden("غير مصرح لك: توثيق معاينات المرافق والمعامل ومحاضر المقابلات والتدقيق الأكاديمي خاص بأعضاء فريق المحكمين المكلفين فقط.")
            if not visit:
                messages.error(request, "لا يمكن توثيق أنشطة الزيارة الميدانية قبل جدولة واعتماد خطة الزيارة أولاً.")
                return redirect('site_visits:console', app_pk=application.pk)
            if action == 'add_facility':
                FacilityInspection.objects.create(
                    visit=visit,
                    category=request.POST.get('category'),
                    facility_name=request.POST.get('facility_name'),
                    inspector=request.user,
                    capacity_students=int(request.POST.get('capacity_students', 30)),
                    adequacy_rating=request.POST.get('adequacy_rating'),
                    safety_compliance='safety_compliance' in request.POST,
                    detailed_observations=request.POST.get('detailed_observations', ''),
                )
                messages.success(request, "تمت إضافة سجل معاينة المرفق بنجاح.")
                return redirect('site_visits:console', app_pk=application.pk)

            elif action == 'add_interview':
                StakeholderInterview.objects.create(
                    visit=visit,
                    target_group=request.POST.get('target_group'),
                    conducted_by=request.user,
                    attendees_count=int(request.POST.get('attendees_count', 10)),
                    interview_date=timezone.now(),
                    key_themes_discussed=request.POST.get('key_themes_discussed', ''),
                    feedback_summary=request.POST.get('feedback_summary', ''),
                    satisfaction_level=request.POST.get('satisfaction_level', 'عالٍ'),
                )
                messages.success(request, "تم توثيق محضر مقابلة أصحاب المصلحة بنجاح.")
                return redirect('site_visits:console', app_pk=application.pk)

            elif action == 'add_academic_audit':
                AcademicAuditRecord.objects.create(
                    visit=visit,
                    audit_type=request.POST.get('audit_type'),
                    course_or_subject=request.POST.get('course_or_subject'),
                    sampling_details=request.POST.get('sampling_details', ''),
                    auditor=request.user,
                    compliance_rating=request.POST.get('compliance_rating'),
                    findings_and_evidence=request.POST.get('findings_and_evidence', ''),
                )
                messages.success(request, "تم توثيق سجل التدقيق والفحص الأكاديمي بنجاح.")
                return redirect('site_visits:console', app_pk=application.pk)

    inspections = visit.facility_inspections.all() if visit else FacilityInspection.objects.none()
    interviews = visit.interviews.all() if visit else StakeholderInterview.objects.none()
    audits = visit.academic_audits.all() if visit else AcademicAuditRecord.objects.none()

    context = {
        'app': application,
        'visit': visit,
        'inspections': inspections,
        'interviews': interviews,
        'audits': audits,
        'is_panel_chair': is_panel_chair,
        'is_panel_member': is_panel_member,
        'can_manage_visit_schedule': can_manage_visit_schedule,
        'can_log_visit_activities': can_log_visit_activities,
        'facility_categories': FacilityInspection.FacilityCategory.choices,
        'adequacy_levels': FacilityInspection.AdequacyLevel.choices,
        'stakeholder_groups': StakeholderInterview.StakeholderGroup.choices,
        'audit_types': AcademicAuditRecord.AuditType.choices,
        'compliance_levels': AcademicAuditRecord.ComplianceLevel.choices,
    }
    return render(request, 'site_visits/console.html', context)


# ==============================================================================
# سجل الزيارات السبع الرسمية والزيارات المفاجئة غير المجدولة (دليل أبريل 2022 ص66–68)
# ==============================================================================

VISIT_MANAGER_ROLES = [
    User.Roles.COUNCIL_CHAIRMAN,
    User.Roles.COUNCIL_VICE_CHAIRMAN,
    User.Roles.COUNCIL_SECRETARY_GENERAL,
    User.Roles.DG_ACCREDITATION,
    User.Roles.DG_QUALITY,
    User.Roles.ADMIN,
]


def _can_manage_official_visits(user):
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in VISIT_MANAGER_ROLES))


@login_required
def official_visits_registry(request):
    """
    السجل المركزي للزيارات الميدانية السبع الرسمية (دليل أبريل 2022 ص66–68):
    الدعم الفني، فريق التحقق، التتابعية، المراجعين الخارجيين، المفاجئة، رفع المشروط، والمتابعة السنوية.
    يُخفي الزيارات المفاجئة غير المعلنة عن المؤسسات التعليمية قبل اكتمالها.
    """
    user = request.user
    can_manage = _can_manage_official_visits(user)
    visit_type_filter = request.GET.get('visit_type', '').strip()

    qs = AccreditationVisitRecord.objects.select_related(
        'institution', 'application', 'ordered_by'
    ).prefetch_related('assigned_visitors')

    if can_manage or user.role in [User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_SECRETARY, User.Roles.MINISTER]:
        pass
    elif user.role in [User.Roles.EXTERNAL_REVIEWER, User.Roles.SURVEILLANCE_AUDITOR]:
        qs = qs.filter(assigned_visitors=user)
    elif user.institution_id:
        # إخفاء الزيارات المفاجئة غير المعلنة عن الجامعة حتى اكتمال تنفيذها!
        qs = qs.filter(institution_id=user.institution_id).exclude(
            is_unannounced=True,
            status__in=[
                AccreditationVisitRecord.RecordStatus.SCHEDULED,
                AccreditationVisitRecord.RecordStatus.IN_PROGRESS,
            ],
        )
    else:
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على سجل الزيارات الرسمية.")

    if visit_type_filter and visit_type_filter in dict(AccreditationVisitRecord.OfficialVisitType.choices):
        qs = qs.filter(visit_type=visit_type_filter)

    visitors_pool = User.objects.filter(
        role__in=[
            User.Roles.EXTERNAL_REVIEWER,
            User.Roles.SURVEILLANCE_AUDITOR,
            User.Roles.BOARD_MEMBER,
            User.Roles.DG_ACCREDITATION,
            User.Roles.DG_QUALITY,
        ],
        is_active=True,
        approval_status=User.ApprovalStatus.APPROVED,
    ).order_by('first_name', 'username')

    context = {
        'visits': qs.order_by('-start_date', '-created_at'),
        'visit_types': AccreditationVisitRecord.OfficialVisitType.choices,
        'timing_choices': AccreditationVisitRecord.TimingContext.choices,
        'selected_visit_type': visit_type_filter,
        'can_manage_official_visits': can_manage,
        'institutions': Institution.objects.all().order_by('name') if can_manage else Institution.objects.none(),
        'applications': AccreditationApplication.objects.select_related('institution').order_by('-id')[:60] if can_manage else AccreditationApplication.objects.none(),
        'visitors_pool': visitors_pool,
    }
    return render(request, 'site_visits/official_visits_registry.html', context)


@login_required
def official_visit_create(request):
    """جدولة أو تكليف أي من الزيارات السبع الرسمية (مع قمع الإشعار للجامعة في الزيارات المفاجئة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _can_manage_official_visits(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار أوامر الزيارات السبع الرسمية مخصص لقيادة المجلس والإدارات المختصة.")

    visit_type = request.POST.get('visit_type', '').strip()
    if visit_type not in dict(AccreditationVisitRecord.OfficialVisitType.choices):
        messages.error(request, "يرجى اختيار نوع زيارة صحيح من الأنواع السبعة المعتمدة.")
        return redirect('site_visits:official_visits_registry')

    inst_id = request.POST.get('institution_id', '').strip()
    app_id = request.POST.get('application_id', '').strip()
    application = AccreditationApplication.objects.filter(pk=int(app_id)).select_related('institution').first() if app_id.isdigit() else None
    institution = (
        Institution.objects.filter(pk=int(inst_id)).first()
        if inst_id.isdigit()
        else (application.institution if application else None)
    )
    if not institution:
        messages.error(request, "يرجى تحديد المؤسسة التعليمية أو طلب الاعتماد المستهدف بالزيارة.")
        return redirect('site_visits:official_visits_registry')

    timing_context = request.POST.get('timing_context', AccreditationVisitRecord.TimingContext.PRE_DECISION).strip()
    if timing_context not in dict(AccreditationVisitRecord.TimingContext.choices):
        timing_context = AccreditationVisitRecord.TimingContext.PRE_DECISION

    is_surprise = (visit_type == AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED)
    is_unannounced = True if is_surprise else bool(request.POST.get('is_unannounced'))

    today = timezone.localdate()
    default_days = 7 if (application and not application.program_id and visit_type == AccreditationVisitRecord.OfficialVisitType.EXTERNAL_REVIEWERS) else 3
    try:
        planned_days = max(1, min(21, int(request.POST.get('planned_duration_days') or default_days)))
    except (ValueError, TypeError):
        planned_days = default_days

    start_date_str = request.POST.get('start_date', '').strip() or str(today + timedelta(days=2))
    end_date_str = request.POST.get('end_date', '').strip() or str(today + timedelta(days=2 + planned_days))
    visit_location = request.POST.get('visit_location', '').strip() or institution.name
    objectives = request.POST.get('objectives_and_scope', '').strip()
    visitor_ids = [int(vid) for vid in request.POST.getlist('visitor_ids') if vid.isdigit()]

    if not objectives:
        messages.error(request, "يرجى كتابة أهداف ونطاق الزيارة الميدانية.")
        return redirect('site_visits:official_visits_registry')

    with transaction.atomic():
        cnt = AccreditationVisitRecord.objects.count() + 1
        code = f"VST-{today.year}-{cnt:04d}"
        while AccreditationVisitRecord.objects.filter(visit_code=code).exists():
            cnt += 1
            code = f"VST-{today.year}-{cnt:04d}"

        rec = AccreditationVisitRecord.objects.create(
            visit_code=code,
            institution=institution,
            application=application,
            visit_type=visit_type,
            timing_context=timing_context,
            is_unannounced=is_unannounced,
            planned_duration_days=planned_days,
            start_date=start_date_str,
            end_date=end_date_str,
            visit_location=visit_location,
            objectives_and_scope=objectives,
            ordered_by=request.user,
            status=AccreditationVisitRecord.RecordStatus.SCHEDULED,
        )
        visitors = list(User.objects.filter(pk__in=visitor_ids, is_active=True))
        if visitors:
            rec.assigned_visitors.set(visitors)

        for v in visitors:
            send_notification(
                user=v,
                title=f"تكليف بزيارة رسمية ({rec.get_visit_type_display()}) — {rec.visit_code}",
                message=(
                    f"تم تكليفكم ضمن فريق ({rec.get_visit_type_display()}) لمؤسسة ({institution.name}) "
                    f"خلال الفترة ({rec.start_date} إلى {rec.end_date})."
                    + (" [سرّي — زيارة مفاجئة دون إشعار مسبق للمؤسسة]" if is_unannounced else "")
                ),
                url="/site-visits/official-visits/",
            )

        # في الزيارات المعلنة فقط نُخطر المؤسسة؛ أما الزيارة المفاجئة غير المجدولة (ص68) فيُحظر إخطار المؤسسة مسبقاً!
        if not is_unannounced:
            uni_users = User.objects.filter(
                institution=institution,
                role__in=[User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER],
                is_active=True,
            )
            for u in uni_users:
                send_notification(
                    user=u,
                    title=f"إخطار بموعد زيارة رسمية ({rec.get_visit_type_display()}) — {rec.visit_code}",
                    message=f"حدد المجلس موعد ({rec.get_visit_type_display()}) لمؤسسة ({institution.name}) من ({rec.start_date}) إلى ({rec.end_date}).",
                    url="/site-visits/official-visits/",
                )

        record_audit_log(
            user=request.user,
            action='OFFICIAL_VISIT_RECORD_CREATED',
            target_model='AccreditationVisitRecord',
            target_id=rec.pk,
            details=f"إنشاء زيارة ({rec.visit_code} - {visit_type}) لـ ({institution.name}) | مفاجئة={is_unannounced}.",
            request=request,
        )

    messages.success(
        request,
        f"تم تسجيل وإصدار أمر الزيارة ({rec.visit_code} — {rec.get_visit_type_display()}) بنجاح"
        + (" (سرّية دون إشعار مسبق للجامعة)." if is_unannounced else ".")
    )
    return redirect('site_visits:official_visits_registry')


@login_required
def official_visit_extend(request, visit_pk):
    """تمديد مدة الزيارة الميدانية بناءً على طلب مبرر من فريق المراجعين (دليل أبريل 2022 ص67)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    rec = get_object_or_404(AccreditationVisitRecord, pk=visit_pk)
    if not (_can_manage_official_visits(request.user) or rec.assigned_visitors.filter(pk=request.user.pk).exists()):
        return HttpResponseForbidden("غير مصرح لك بتمديد هذه الزيارة.")

    try:
        add_days = int(request.POST.get('extension_days', 0))
    except (ValueError, TypeError):
        add_days = 0
    reason = request.POST.get('extension_reason', '').strip()
    if add_days < 1 or add_days > 14 or not reason:
        messages.error(request, "يرجى إدخال عدد أيام تمديد صحيح (1–14 يوماً) وتوضيح مبرر التمديد.")
        return redirect('site_visits:official_visits_registry')

    rec.extension_days = (rec.extension_days or 0) + add_days
    rec.extension_reason = (rec.extension_reason + "\n" if rec.extension_reason else "") + reason
    rec.end_date = rec.end_date + timedelta(days=add_days)
    rec.save(update_fields=['extension_days', 'extension_reason', 'end_date'])
    record_audit_log(
        user=request.user,
        action='OFFICIAL_VISIT_EXTENDED',
        target_model='AccreditationVisitRecord',
        target_id=rec.pk,
        details=f"تمديد الزيارة ({rec.visit_code}) بمقدار ({add_days}) أيام حتى ({rec.end_date}). السبب: {reason}",
        request=request,
    )
    messages.success(request, f"تم تمديد الزيارة ({rec.visit_code}) بمقدار ({add_days}) أيام حتى تاريخ ({rec.end_date}).")
    return redirect('site_visits:official_visits_registry')


@login_required
def official_visit_complete(request, visit_pk):
    """توثيق نتائج وتوصيات الزيارة وإغلاقها (مكتملة)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    rec = get_object_or_404(AccreditationVisitRecord, pk=visit_pk)
    if not (_can_manage_official_visits(request.user) or rec.assigned_visitors.filter(pk=request.user.pk).exists()):
        return HttpResponseForbidden("غير مصرح لك برفع تقرير وإغلاق هذه الزيارة.")

    findings = request.POST.get('findings_report', '').strip()
    recs_txt = request.POST.get('recommendations', '').strip()
    if not findings:
        messages.error(request, "يرجى كتابة تقرير ونتائج الزيارة الميدانية قبل إغلاقها.")
        return redirect('site_visits:official_visits_registry')

    rec.findings_report = findings
    rec.recommendations = recs_txt
    rec.status = AccreditationVisitRecord.RecordStatus.COMPLETED
    rec.completed_at = timezone.now()
    rec.save(update_fields=['findings_report', 'recommendations', 'status', 'completed_at'])
    record_audit_log(
        user=request.user,
        action='OFFICIAL_VISIT_COMPLETED',
        target_model='AccreditationVisitRecord',
        target_id=rec.pk,
        details=f"اكتمال وتوثيق نتائج الزيارة ({rec.visit_code} - {rec.visit_type}).",
        request=request,
    )
    messages.success(request, f"تم توثيق نتائج الزيارة ({rec.visit_code}) وإغلاقها بنجاح.")
    return redirect('site_visits:official_visits_registry')
