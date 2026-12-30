"""
Unified Council Sessions, Voting & Decisions Pipeline Action Views
==================================================================
نقاط التحكم السيادية الحصرية لرئيس مجلس الاعتماد الأكاديمي لإدارة دورة الجلسات الموحّدة:
  - إنشاء جلسة وحفظها كمسودة حسب النوع (القسم الفرعي 2)
  - تعديل وحذف الجلسة المحفوظة (القسم الفرعي 2)
  - إدراج ملف من القسم الفرعي 1 في جلسة محفوظة/جاهزة (ينقل المسودة تلقائياً للقسم الفرعي 3)
  - سحب ملف من جلسة قبل الانعقاد (يعيده للقسم الفرعي 1 ويعيد الجلسة لمسودة إن فرغت)
  - إرجاع ملف واصل إلى الجهة المرسلة بسبب مكتوب وإشعار فوري
  - اتخاذ القرار النهائي على دليل المعايير وتغيير/تعليق/سحب درجة شهادة الاعتماد (القسم الفرعي 5)
"""
from django.contrib import messages
from django.contrib.auth.decorators import login_required
from django.core.exceptions import ValidationError
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.shortcuts import get_object_or_404, redirect
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, record_audit_log
from apps.standards.models import StandardVersion
from .models import AccreditationDecision, CouncilAgendaItem, CouncilMeeting
from .session_pipeline_service import (
    apply_certificate_status_or_tier_decision,
    attach_file_to_meeting,
    create_saved_draft_meeting,
    delete_saved_meeting,
    detach_agenda_item_from_meeting,
    return_incoming_file_to_sender,
    update_saved_meeting,
)


def _is_chairman_pipeline_controller(user):
    return bool(
        user.is_authenticated
        and (user.is_superuser or user.role == User.Roles.COUNCIL_CHAIRMAN)
    )


def _hub_redirect(sub=1, scope='all'):
    url = f"{reverse('decisions:chairman_hub')}?section=1&sub={sub}"
    if scope and scope != 'all':
        url += f"&scope={scope}"
    return redirect(url)


@login_required
def pipeline_create_draft_meeting(request):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: إنشاء وحفظ الجلسات مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    try:
        meeting = create_saved_draft_meeting(request.POST, actor=request.user, request=request)
        messages.success(
            request,
            f"تم إنشاء وحفظ الجلسة ({meeting.display_name}) في قسم «الجلسات المحفوظة (مسودات)» بنجاح. يمكنك الآن إضافة ملفات من القسم الأول أو تعديل بياناتها."
        )
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=2)


@login_required
def pipeline_update_meeting(request, meeting_pk):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: تعديل بيانات الجلسة مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    target_sub = request.POST.get('return_sub', '2')
    try:
        update_saved_meeting(meeting, request.POST, actor=request.user, request=request)
        messages.success(request, f"تم تحديث بيانات الجلسة ({meeting.display_name}) بنجاح.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=target_sub)


@login_required
def pipeline_delete_draft_meeting(request, meeting_pk):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: حذف الجلسات المحفوظة مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    try:
        num = delete_saved_meeting(meeting, actor=request.user, request=request)
        messages.success(request, f"تم حذف الجلسة المحفوظة ({num}) بنجاح.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=2)


@login_required
def pipeline_attach_file(request):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: إدراج الملفات في الجلسات مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    meeting_id = request.POST.get('meeting_id', '').strip()
    file_type = request.POST.get('file_type', '').strip()
    file_id = request.POST.get('file_id', '').strip()
    return_sub = request.POST.get('return_sub', '3').strip() or '3'

    if not meeting_id.isdigit() or not file_id.isdigit():
        messages.error(request, "يرجى اختيار الجلسة والملف بشكل صحيح قبل الإدراج.")
        return _hub_redirect(sub=1)

    meeting = get_object_or_404(CouncilMeeting, pk=int(meeting_id))
    was_draft = meeting.status == CouncilMeeting.MeetingStatus.DRAFT
    try:
        ag_item = attach_file_to_meeting(
            meeting=meeting,
            file_type=file_type,
            file_id=int(file_id),
            actor=request.user,
            request=request,
        )
        if was_draft:
            messages.success(
                request,
                f"تم إدراج «{ag_item.title}» في الجلسة ({meeting.display_name}) ونقل الجلسة تلقائياً إلى قسم «الجلسات الجاهزة» لدعوة الأعضاء."
            )
            return _hub_redirect(sub=3)
        messages.success(request, f"تم إدراج «{ag_item.title}» في الجلسة ({meeting.display_name}) بنجاح.")
        return _hub_redirect(sub=return_sub)
    except ValidationError as exc:
        messages.error(request, exc.message)
        return _hub_redirect(sub=1)


@login_required
def pipeline_detach_item(request, meeting_pk, item_pk):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: سحب الملفات من الجلسات مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    meeting = get_object_or_404(CouncilMeeting, pk=meeting_pk)
    try:
        title = detach_agenda_item_from_meeting(meeting, item_pk, actor=request.user, request=request)
        if meeting.status == CouncilMeeting.MeetingStatus.DRAFT:
            messages.info(
                request,
                f"تم سحب «{title}» وإعادته لقسم الملفات الواصلة، وعادت الجلسة ({meeting.meeting_number}) إلى قسم الجلسات المحفوظة (فارغة)."
            )
            return _hub_redirect(sub=2)
        messages.info(request, f"تم سحب «{title}» من الجلسة وإعادته لقسم الملفات الواصلة.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=3)


@login_required
def pipeline_return_file(request):
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: إرجاع الملفات الواصلة مخصص حصراً لرئيس مجلس الاعتماد.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    file_type = request.POST.get('file_type', '').strip()
    file_id = request.POST.get('file_id', '').strip()
    reason = request.POST.get('return_reason', '').strip()
    if not file_id.isdigit():
        messages.error(request, "معرّف الملف غير صالح.")
        return _hub_redirect(sub=1)
    try:
        label = return_incoming_file_to_sender(
            file_type=file_type,
            file_id=int(file_id),
            reason=reason,
            actor=request.user,
            request=request,
        )
        messages.success(request, f"تم إرجاع {label} إلى الجهة المرسلة مع تسجيل السبب وإرسال الإشعار الرسمي.")
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=1)


@login_required
def pipeline_decide_standard_version(request, sv_pk):
    """Final Board decision from Subsection 5 to Approve/Activate or Return a StandardVersion."""
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: اعتماد أدلة المعايير الوطنية مخصص حصراً لرئيس المجلس.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    sv = get_object_or_404(StandardVersion, pk=sv_pk)
    action = request.POST.get('standard_action', 'APPROVE').strip().upper()
    decree = request.POST.get('adoption_decree', '').strip() or f"قرار-معايير-{timezone.localdate().year}-{sv.pk}"
    notes = request.POST.get('decision_notes', '').strip()

    if action == 'ACTIVATE':
        sv.status = StandardVersion.VersionStatus.ACTIVE
        sv.adoption_decree = decree
        sv.effective_date = timezone.localdate()
        sv.issue_date = sv.issue_date or timezone.localdate()
        msg = f"تم اعتماد وتفعيل دليل المعايير ({sv.title} v{sv.version_number}) رسمياً بقرار ({decree})."
    elif action == 'APPROVE':
        sv.status = StandardVersion.VersionStatus.APPROVED
        sv.adoption_decree = decree
        sv.issue_date = sv.issue_date or timezone.localdate()
        msg = f"تم اعتماد دليل المعايير ({sv.title} v{sv.version_number}) من مجلس الإدارة بقرار ({decree})."
    else:
        sv.status = StandardVersion.VersionStatus.DRAFT
        msg = f"تمت إعادة دليل المعايير ({sv.title}) كمسودة للمراجعة."

    if notes:
        sv.changelog = (sv.changelog or '') + f"\n[قرار مجلس الإدارة — {decree}]: {notes}"
    sv.save()
    CouncilAgendaItem.objects.filter(standard_version=sv).update(status=CouncilAgendaItem.ItemStatus.DECIDED)
    record_audit_log(
        user=request.user,
        action='SESSION_PIPELINE_STANDARD_DECIDED',
        target_model='StandardVersion',
        target_id=sv.pk,
        details=msg,
        request=request,
    )
    messages.success(request, msg)
    return _hub_redirect(sub=5)


@login_required
def pipeline_certificate_tier_decision(request, decision_pk):
    """Final Board decision from Subsection 5 to change certificate tier, suspend, revoke, or maintain validity."""
    if not _is_chairman_pipeline_controller(request.user):
        return HttpResponseForbidden("غير مصرح لك: إصدار قرار تغيير أو تعليق أو سحب الشهادة مخصص حصراً لرئيس المجلس.")
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    decision_obj = get_object_or_404(AccreditationDecision.objects.select_related('application__institution'), pk=decision_pk)
    action_type = request.POST.get('certificate_action', '').strip().upper()
    new_tier = request.POST.get('new_accreditation_tier', '').strip().upper()
    decree = request.POST.get('decree_number', '').strip()
    notes = request.POST.get('decision_notes', '').strip()
    try:
        summary = apply_certificate_status_or_tier_decision(
            decision_obj=decision_obj,
            action_type=action_type,
            new_tier=new_tier,
            decree_number=decree,
            notes=notes,
            actor=request.user,
            request=request,
        )
        messages.success(request, summary)
    except ValidationError as exc:
        messages.error(request, exc.message)
    return _hub_redirect(sub=5)
