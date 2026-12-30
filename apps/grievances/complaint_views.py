"""
مسار نظام الشكاوى الرسمي ضد المؤسسات والبرامج المعتمدة (دليل نظام الجودة والاعتماد الأكاديمي أبريل 2022 — ص64–65):
1. تقديم شكوى مكتوبة بهوية كاملة وشواهد (حظر الشكاوى المجهولة + خيار إخفاء هوية الشاكي عن المؤسسة).
2. إرسال نسخة من الشكوى إلى رئيس المؤسسة التعليمية للرد خلال (14 يوماً) مع إخفاء هوية الشاكي إن اختار السرية.
3. تشكيل لجنة تحقيق بقرار رئيس المجلس: برئاسة (مدير عام الاعتماد والترخيص) + ممثل الشؤون القانونية + مراجعَين — تقرير خلال (10 أيام).
4. قرار مجلس الإدارة النهائي خلال (60 يوماً) من تقديم الشكوى (حفظ / إنذار / تعديل القرار / سحب الاعتماد وتحديث السجل الوطني فوراً).
"""
from datetime import timedelta
from django.shortcuts import render, get_object_or_404, redirect
from django.contrib.auth.decorators import login_required
from django.contrib import messages
from django.http import HttpResponseForbidden, HttpResponseNotAllowed
from django.utils import timezone
from django.db import transaction

from apps.accounts.models import User, record_audit_log, send_notification
from apps.institutions.models import Institution, AcademicProgram
from apps.decisions.models import AccreditationCertificate, CertificateRevocationRecord
from apps.site_visits.models import AccreditationVisitRecord
from .models import InstitutionComplaint


COUNCIL_COMPLAINT_ROLES = [
    User.Roles.COUNCIL_CHAIRMAN,
    User.Roles.COUNCIL_VICE_CHAIRMAN,
    User.Roles.BOARD_MEMBER,
    User.Roles.COUNCIL_SECRETARY_GENERAL,
    User.Roles.COUNCIL_SECRETARY,
    User.Roles.DG_ACCREDITATION,
    User.Roles.LEGAL_DIRECTOR,
    User.Roles.ADMIN,
]


def _is_council_complaint_viewer(user):
    return bool(user and user.is_authenticated and (user.is_superuser or user.role in COUNCIL_COMPLAINT_ROLES))


def _is_chairman(user):
    return bool(user and user.is_authenticated and (user.is_superuser or user.role == User.Roles.COUNCIL_CHAIRMAN))


def _is_institution_leader_for(user, institution):
    return bool(
        user and user.is_authenticated
        and user.institution_id == institution.id
        and user.role in [User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER]
    )


def _should_redact_complainant(user, complaint):
    """إذا طلب الشاكي سرية هويته عن المؤسسة المشكو ضدها (ص65)، تُحجب بياناته تماماً عن مستخدمي المؤسسة."""
    if not complaint.keep_complainant_confidential:
        return False
    if _is_council_complaint_viewer(user) or (complaint.complainant_user_id and complaint.complainant_user_id == user.id):
        return False
    if complaint.investigation_chair_id == user.id or complaint.investigation_legal_member_id == user.id:
        return False
    if complaint.investigation_reviewers.filter(pk=user.pk).exists():
        return False
    return True


@login_required
def complaints_list(request):
    """سجل الشكاوى الرسمية ضد المؤسسات المعتمدة — مع عزل صارم حسب الصفة والسرية."""
    user = request.user
    qs = InstitutionComplaint.objects.select_related(
        'institution', 'program', 'certificate', 'investigation_chair', 'investigation_legal_member'
    )

    if _is_council_complaint_viewer(user):
        pass
    elif user.role == User.Roles.EXTERNAL_REVIEWER:
        qs = qs.filter(investigation_reviewers=user)
    elif user.institution_id and user.role in [User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER]:
        qs = qs.filter(institution_id=user.institution_id).exclude(
            status=InstitutionComplaint.ComplaintStatus.SUBMITTED
        )
    else:
        qs = qs.filter(complainant_user=user)

    institutions = Institution.objects.all().order_by('name')
    active_certs = AccreditationCertificate.objects.filter(
        status=AccreditationCertificate.CertificateStatus.ACTIVE
    ).select_related('decision__application__institution', 'decision__application__program').order_by('-issue_date')

    context = {
        'complaints': qs.order_by('-submitted_at'),
        'institutions': institutions,
        'active_certs': active_certs,
        'capacity_choices': InstitutionComplaint.ComplainantCapacity.choices,
        'is_council_viewer': _is_council_complaint_viewer(user),
    }
    return render(request, 'grievances/complaints_list.html', context)


@login_required
def complaint_create(request):
    """
    تقديم شكوى مكتوبة رسمية ضد مؤسسة أو برنامج معتمد (دليل أبريل 2022 ص64–65):
    - تُرفض الشكاوى المجهولة (اسم كامل + هاتف إلزامي) وتُرفض الشكاوى بدون شواهد.
    - يحدد الشاكي اختيارياً حفظ سرية هويته عن المؤسسة المشكو ضدها.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])

    inst_id = request.POST.get('institution_id', '').strip()
    cert_id = request.POST.get('certificate_id', '').strip()
    full_name = request.POST.get('complainant_full_name', '').strip()
    phone = request.POST.get('complainant_contact_phone', '').strip()
    email = request.POST.get('complainant_contact_email', '').strip()
    capacity = request.POST.get('complainant_capacity', InstitutionComplaint.ComplainantCapacity.STUDENT).strip()
    keep_conf = bool(request.POST.get('keep_complainant_confidential'))
    subject = request.POST.get('subject', '').strip()
    description = request.POST.get('description', '').strip()
    evidence_summary = request.POST.get('evidence_summary', '').strip()
    evidence_file = request.FILES.get('evidence_file')

    # حظر الشكاوى المجهولة صراحة (دليل أبريل 2022 ص65)
    if not full_name or len(full_name) < 3 or full_name in ('مجهول', 'فاعل خير', 'anonymous', 'Anonymous'):
        messages.error(request, "ضابط قبول الشكاوى (دليل 2022 ص65): لا تُقبل الشكاوى المجهولة؛ يجب ذكر الاسم الكامل الصحيح لمقدم الشكوى (ويمكنك اختيار إخفاء الهوية عن المؤسسة فقط).")
        return redirect('grievances:complaints_list')
    if not phone:
        messages.error(request, "يجب إدخال رقم هاتف التواصل للشاكي لتوثيق الهوية وإبلاغه بقرار المجلس.")
        return redirect('grievances:complaints_list')
    if not subject or not description:
        messages.error(request, "يرجى كتابة موضوع وتفاصيل الشكوى بشكل واضح.")
        return redirect('grievances:complaints_list')
    if not evidence_summary and not evidence_file:
        messages.error(request, "ضابط الشواهد (دليل 2022 ص65): يجب إرفاق أو توثيق الشواهد والأدلة المؤيدة للشكوى.")
        return redirect('grievances:complaints_list')

    institution = Institution.objects.filter(pk=int(inst_id)).first() if inst_id.isdigit() else None
    cert = AccreditationCertificate.objects.select_related('decision__application__institution', 'decision__application__program').filter(pk=int(cert_id)).first() if cert_id.isdigit() else None
    if not institution and cert:
        institution = cert.decision.application.institution
    if not institution:
        messages.error(request, "يرجى تحديد المؤسسة التعليمية المشكو ضدها.")
        return redirect('grievances:complaints_list')

    today = timezone.localdate()
    with transaction.atomic():
        cnt = InstitutionComplaint.objects.count() + 1
        code = f"CMP-{today.year}-{cnt:04d}"
        while InstitutionComplaint.objects.filter(complaint_number=code).exists():
            cnt += 1
            code = f"CMP-{today.year}-{cnt:04d}"

        complaint = InstitutionComplaint.objects.create(
            complaint_number=code,
            institution=institution,
            program=cert.decision.application.program if cert else None,
            certificate=cert,
            complainant_user=request.user,
            complainant_full_name=full_name,
            complainant_capacity=capacity if capacity in dict(InstitutionComplaint.ComplainantCapacity.choices) else InstitutionComplaint.ComplainantCapacity.STUDENT,
            complainant_contact_phone=phone,
            complainant_contact_email=email,
            keep_complainant_confidential=keep_conf,
            subject=subject,
            description=description,
            evidence_summary=evidence_summary or 'مرفق ملف الشواهد الموثق.',
            evidence_file=evidence_file,
            status=InstitutionComplaint.ComplaintStatus.SUBMITTED,
            council_decision_deadline=today + timedelta(days=60),
        )

        # إشعار رئيس المجلس ومدير عام الاعتماد والترخيص والشؤون القانونية
        leaders = User.objects.filter(
            role__in=[User.Roles.COUNCIL_CHAIRMAN, User.Roles.DG_ACCREDITATION, User.Roles.LEGAL_DIRECTOR],
            is_active=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        for u in leaders:
            send_notification(
                user=u,
                title=f"شكوى رسمية جديدة ضد مؤسسة معتمدة ({complaint.complaint_number})",
                message=f"وردت شكوى مكتوبة وموثقة بالشواهد ضد ({institution.name}) بموضوع: {subject}. آخر موعد لبت المجلس (60 يوماً): {complaint.council_decision_deadline}.",
                url=f"/grievances/complaints/{complaint.pk}/",
            )

        record_audit_log(
            user=request.user,
            action='INSTITUTION_COMPLAINT_SUBMITTED',
            target_model='InstitutionComplaint',
            target_id=complaint.pk,
            details=f"قيد شكوى رسمية ({complaint.complaint_number}) ضد ({institution.name}) | سرية الهوية={keep_conf}.",
            request=request,
        )

    messages.success(request, f"تم قيد شكواكم الرسمية برقم ({complaint.complaint_number}) بنجاح، وسيتم البت فيها خلال 60 يوماً وفق دليل 2022.")
    return redirect('grievances:complaint_detail', pk=complaint.pk)


@login_required
def complaint_detail(request, pk):
    complaint = get_object_or_404(
        InstitutionComplaint.objects.select_related(
            'institution', 'program', 'certificate', 'complainant_user',
            'institution_replied_by', 'investigation_chair', 'investigation_legal_member',
            'committee_formed_by', 'council_decided_by',
        ).prefetch_related('investigation_reviewers'),
        pk=pk,
    )
    user = request.user
    is_council = _is_council_complaint_viewer(user)
    is_chair = _is_chairman(user)
    is_uni_leader = _is_institution_leader_for(user, complaint.institution)
    is_complainant = bool(complaint.complainant_user_id and complaint.complainant_user_id == user.id)
    is_inv_member = bool(
        complaint.investigation_chair_id == user.id
        or complaint.investigation_legal_member_id == user.id
        or complaint.investigation_reviewers.filter(pk=user.pk).exists()
    )

    if not (is_council or is_uni_leader or is_complainant or is_inv_member):
        return HttpResponseForbidden("غير مصرح لك بالاطلاع على ملف هذه الشكوى.")
    if is_uni_leader and not is_council and complaint.status == InstitutionComplaint.ComplaintStatus.SUBMITTED:
        return HttpResponseForbidden("الشكوى لم تُرسل رسمياً للمؤسسة بعد.")

    redact_complainant = _should_redact_complainant(user, complaint)

    dg_acc_users = User.objects.filter(role=User.Roles.DG_ACCREDITATION, is_active=True)
    legal_users = User.objects.filter(role=User.Roles.LEGAL_DIRECTOR, is_active=True)
    reviewers_pool = User.objects.filter(
        role__in=[User.Roles.EXTERNAL_REVIEWER, User.Roles.SURVEILLANCE_AUDITOR],
        is_active=True,
    ).exclude(institution_id=complaint.institution_id)

    can_send_to_uni = (
        (is_chair or user.role in [User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY_GENERAL])
        and complaint.status == InstitutionComplaint.ComplaintStatus.SUBMITTED
    )
    can_uni_reply = (
        (user.is_superuser or (user.institution_id == complaint.institution_id and user.role == User.Roles.UNIVERSITY_PRESIDENT))
        and complaint.status == InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION
    )
    can_form_committee = (
        is_chair
        and complaint.status in [
            InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION,
            InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED,
        ]
    )
    can_submit_inv_report = (
        (is_inv_member or is_chair)
        and complaint.status == InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
    )
    can_council_decide = (
        is_chair
        and complaint.status == InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED
    )

    context = {
        'complaint': complaint,
        'redact_complainant': redact_complainant,
        'can_send_to_uni': can_send_to_uni,
        'can_uni_reply': can_uni_reply,
        'can_form_committee': can_form_committee,
        'can_submit_inv_report': can_submit_inv_report,
        'can_council_decide': can_council_decide,
        'dg_acc_users': dg_acc_users,
        'legal_users': legal_users,
        'reviewers_pool': reviewers_pool,
        'recommendation_choices': InstitutionComplaint.CommitteeRecommendation.choices,
        'outcome_choices': InstitutionComplaint.CouncilOutcome.choices,
    }
    return render(request, 'grievances/complaint_detail.html', context)


@login_required
def complaint_send_to_institution(request, pk):
    """إرسال نسخة من الشكوى إلى رئيس المؤسسة للرد خلال 14 يوماً (مع حفظ السرية إذا اختارها الشاكي — ص65)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not (
        _is_chairman(request.user)
        or request.user.role in [User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY_GENERAL]
    ):
        return HttpResponseForbidden("غير مصرح لك بإرسال نسخة الشكوى إلى المؤسسة.")

    complaint = get_object_or_404(InstitutionComplaint.objects.select_related('institution'), pk=pk)
    if complaint.status != InstitutionComplaint.ComplaintStatus.SUBMITTED:
        messages.warning(request, "تم إرسال نسخة هذه الشكوى للمؤسسة مسبقاً.")
        return redirect('grievances:complaint_detail', pk=pk)

    deadline = timezone.localdate() + timedelta(days=14)
    with transaction.atomic():
        complaint.status = InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION
        complaint.sent_to_institution_at = timezone.now()
        complaint.institution_reply_deadline = deadline
        complaint.save(update_fields=['status', 'sent_to_institution_at', 'institution_reply_deadline'])

        sender_label = "[هوية الشاكي محجوبة بسرية بناءً على طلبه]" if complaint.keep_complainant_confidential else complaint.complainant_full_name
        presidents = User.objects.filter(
            institution=complaint.institution,
            role=User.Roles.UNIVERSITY_PRESIDENT,
            is_active=True,
        )
        for p in presidents:
            send_notification(
                user=p,
                title=f"شكوى رسمية محالة للرد خلال 14 يوماً ({complaint.complaint_number})",
                message=(
                    f"أحال مجلس الاعتماد نسخة من الشكوى رقم ({complaint.complaint_number}) بموضوع ({complaint.subject}) "
                    f"— الشاكي: {sender_label}. يرجى تقديم رد المؤسسة الرسمي وتوضيحاتها خلال 14 يوماً حتى ({deadline})."
                ),
                url=f"/grievances/complaints/{complaint.pk}/",
            )
        record_audit_log(
            user=request.user,
            action='COMPLAINT_SENT_TO_INSTITUTION_14D',
            target_model='InstitutionComplaint',
            target_id=complaint.pk,
            details=f"إرسال نسخة الشكوى ({complaint.complaint_number}) لرئيس جامعة ({complaint.institution.name}) بمهلة 14 يوماً حتى ({deadline}).",
            request=request,
        )

    messages.success(request, f"تم إرسال نسخة الشكوى لرئيس الجامعة بمهلة رد 14 يوماً حتى ({deadline}).")
    return redirect('grievances:complaint_detail', pk=pk)


@login_required
def complaint_institution_reply(request, pk):
    """رئيس الجامعة يقدم رد وتوضيحات المؤسسة على الشكوى خلال مهلة الـ 14 يوماً (ص65)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    complaint = get_object_or_404(InstitutionComplaint.objects.select_related('institution'), pk=pk)
    is_uni_pres = (
        request.user.is_superuser
        or (request.user.institution_id == complaint.institution_id and request.user.role == User.Roles.UNIVERSITY_PRESIDENT)
    )
    if not is_uni_pres:
        return HttpResponseForbidden("غير مصرح لك: الرد الرسمي على الشكاوى مخصص لرئيس الجامعة المعنية فقط.")

    if complaint.status != InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION:
        messages.warning(request, "الشكوى ليست بانتظار رد الجامعة حالياً.")
        return redirect('grievances:complaint_detail', pk=pk)

    reply_text = request.POST.get('institution_reply_text', '').strip()
    if not reply_text:
        messages.error(request, "يرجى كتابة الرد والتوضيحات الرسمية للمؤسسة.")
        return redirect('grievances:complaint_detail', pk=pk)

    with transaction.atomic():
        complaint.institution_reply_text = reply_text
        complaint.institution_replied_by = request.user
        complaint.institution_replied_at = timezone.now()
        complaint.status = InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED
        complaint.save(update_fields=['institution_reply_text', 'institution_replied_by', 'institution_replied_at', 'status'])

        for chair in User.objects.filter(role=User.Roles.COUNCIL_CHAIRMAN, is_active=True):
            send_notification(
                user=chair,
                title=f"ورود رد رئيس الجامعة على الشكوى ({complaint.complaint_number})",
                message=f"قدّم رئيس جامعة ({complaint.institution.name}) رده الرسمي على الشكوى ({complaint.complaint_number}). يرجى تشكيل لجنة التحقيق.",
                url=f"/grievances/complaints/{complaint.pk}/",
            )
    messages.success(request, "تم تسجيل رد رئيس الجامعة على الشكوى وإشعار رئيس المجلس بنجاح.")
    return redirect('grievances:complaint_detail', pk=pk)


@login_required
def complaint_form_investigation_committee(request, pk):
    """
    رئيس المجلس يشكّل لجنة التحقيق في الشكوى (دليل أبريل 2022 ص65):
    - رئيس اللجنة: مدير عام الاعتماد والترخيص
    - الأعضاء: ممثل الشؤون القانونية + مراجعان (2)
    - مهلة رفع التقرير: 10 أيام.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _is_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: تشكيل لجنة التحقيق في الشكاوى مخصص لرئيس المجلس فقط.")

    complaint = get_object_or_404(InstitutionComplaint.objects.select_related('institution'), pk=pk)
    if complaint.status not in [
        InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION,
        InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED,
    ]:
        messages.warning(request, "الشكوى ليست في مرحلة تشكيل لجنة التحقيق حالياً.")
        return redirect('grievances:complaint_detail', pk=pk)

    chair_id = request.POST.get('investigation_chair_id', '').strip()
    legal_id = request.POST.get('investigation_legal_member_id', '').strip()
    reviewer_ids = [int(rid) for rid in request.POST.getlist('investigation_reviewer_ids') if rid.isdigit()]

    inv_chair = User.objects.filter(pk=int(chair_id), role=User.Roles.DG_ACCREDITATION).first() if chair_id.isdigit() else User.objects.filter(role=User.Roles.DG_ACCREDITATION, is_active=True).first()
    inv_legal = User.objects.filter(pk=int(legal_id), role=User.Roles.LEGAL_DIRECTOR).first() if legal_id.isdigit() else User.objects.filter(role=User.Roles.LEGAL_DIRECTOR, is_active=True).first()
    reviewers = list(User.objects.filter(pk__in=reviewer_ids, is_active=True).exclude(institution_id=complaint.institution_id))

    if not inv_chair:
        messages.error(request, "يجب تعيين مدير عام الاعتماد والترخيص رئيساً للجنة التحقيق وفق دليل أبريل 2022 (ص65).")
        return redirect('grievances:complaint_detail', pk=pk)
    if len(reviewers) < 2:
        messages.error(request, "يجب اختيار مراجعَين (2 على الأقل) محايدَين لعضوية لجنة التحقيق إلى جانب مدير عام الاعتماد وممثل الشؤون القانونية (ص65).")
        return redirect('grievances:complaint_detail', pk=pk)

    deadline_10d = timezone.localdate() + timedelta(days=10)
    with transaction.atomic():
        complaint.investigation_chair = inv_chair
        complaint.investigation_legal_member = inv_legal
        complaint.committee_formed_by = request.user
        complaint.committee_formed_at = timezone.now()
        complaint.committee_report_deadline = deadline_10d
        complaint.status = InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION
        complaint.save(update_fields=[
            'investigation_chair', 'investigation_legal_member',
            'committee_formed_by', 'committee_formed_at',
            'committee_report_deadline', 'status',
        ])
        complaint.investigation_reviewers.set(reviewers)

        for target in [inv_chair, inv_legal] + reviewers:
            if target:
                send_notification(
                    user=target,
                    title=f"تكليف بلجنة التحقيق في الشكوى ({complaint.complaint_number}) — مهلة 10 أيام",
                    message=(
                        f"شكّل رئيس المجلس لجنة التحقيق في الشكوى ({complaint.complaint_number}) ضد ({complaint.institution.name}) "
                        f"برئاسة مدير عام الاعتماد وعضوية الشؤون القانونية ومراجعَين. آخر موعد لرفع التقرير: {deadline_10d}."
                    ),
                    url=f"/grievances/complaints/{complaint.pk}/",
                )
        record_audit_log(
            user=request.user,
            action='COMPLAINT_INVESTIGATION_COMMITTEE_FORMED',
            target_model='InstitutionComplaint',
            target_id=complaint.pk,
            details=f"تشكيل لجنة تحقيق في الشكوى ({complaint.complaint_number}) برئاسة ({inv_chair.username}) بمهلة 10 أيام حتى ({deadline_10d}).",
            request=request,
        )

    messages.success(request, f"تم تشكيل لجنة التحقيق برئاسة مدير عام الاعتماد وبمهلة 10 أيام حتى ({deadline_10d}).")
    return redirect('grievances:complaint_detail', pk=pk)


@login_required
def complaint_submit_investigation_report(request, pk):
    """لجنة التحقيق ترفع تقريرها وتوصيتها خلال 10 أيام (حفظ / مزيد فحص وزيارة مفاجئة / إنذار / تعديل / سحب)."""
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    complaint = get_object_or_404(InstitutionComplaint.objects.select_related('institution'), pk=pk)

    is_allowed = (
        _is_chairman(request.user)
        or complaint.investigation_chair_id == request.user.id
        or complaint.investigation_legal_member_id == request.user.id
        or complaint.investigation_reviewers.filter(pk=request.user.pk).exists()
    )
    if not is_allowed:
        return HttpResponseForbidden("غير مصرح لك: رفع تقرير لجنة التحقيق مخصص لأعضاء اللجنة أو رئيسها.")

    if complaint.status != InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION:
        messages.warning(request, "لجنة التحقيق ليست في مرحلة رفع التقرير حالياً.")
        return redirect('grievances:complaint_detail', pk=pk)

    rec = request.POST.get('committee_recommendation', '').strip()
    findings = request.POST.get('committee_findings_report', '').strip()
    if rec not in dict(InstitutionComplaint.CommitteeRecommendation.choices) or not findings:
        messages.error(request, "يرجى اختيار التوصية الرسمية وكتابة نتائج التحقيق.")
        return redirect('grievances:complaint_detail', pk=pk)

    with transaction.atomic():
        complaint.committee_recommendation = rec
        complaint.committee_findings_report = findings
        complaint.committee_reported_at = timezone.now()
        complaint.status = InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED
        complaint.save(update_fields=[
            'committee_recommendation', 'committee_findings_report',
            'committee_reported_at', 'status',
        ])

        # إذا أوصت اللجنة بمزيد من الفحص وزيارة ميدانية -> تُقيد تلقائياً زيارة مفاجئة غير معلنة (ص65 و ص68)!
        if rec == InstitutionComplaint.CommitteeRecommendation.FURTHER_INSPECTION_VISIT:
            today = timezone.localdate()
            cnt = AccreditationVisitRecord.objects.count() + 1
            vcode = f"VST-CMP-{today.year}-{cnt:04d}"
            while AccreditationVisitRecord.objects.filter(visit_code=vcode).exists():
                cnt += 1
                vcode = f"VST-CMP-{today.year}-{cnt:04d}"
            AccreditationVisitRecord.objects.create(
                visit_code=vcode,
                institution=complaint.institution,
                application=complaint.certificate.decision.application if complaint.certificate_id else None,
                visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
                timing_context=AccreditationVisitRecord.TimingContext.POST_DECISION,
                is_unannounced=True,
                planned_duration_days=2,
                start_date=today + timedelta(days=2),
                end_date=today + timedelta(days=4),
                visit_location=complaint.institution.name,
                objectives_and_scope=f"زيارة تحقق مفاجئة بناءً على توصية لجنة التحقيق في الشكوى ({complaint.complaint_number}).",
                ordered_by=request.user,
            )

        for chair in User.objects.filter(role=User.Roles.COUNCIL_CHAIRMAN, is_active=True):
            send_notification(
                user=chair,
                title=f"ورود تقرير لجنة التحقيق في الشكوى ({complaint.complaint_number})",
                message=f"رفعت لجنة التحقيق تقريرها بتوصية ({complaint.get_committee_recommendation_display()}) للبت فيها من المجلس قبل ({complaint.council_decision_deadline}).",
                url=f"/grievances/complaints/{complaint.pk}/",
            )
    messages.success(request, "تم اعتماد ورفع تقرير لجنة التحقيق إلى مجلس الإدارة للبت النهائي.")
    return redirect('grievances:complaint_detail', pk=pk)


@login_required
def complaint_council_decision(request, pk):
    """
    قرار مجلس الإدارة النهائي في الشكوى خلال 60 يوماً (دليل أبريل 2022 ص65):
    - حفظ الشكوى / إنذار / تعديل القرار / سحب الاعتماد وتحديث السجل الوطني فوراً + إشعار الشاكي والمؤسسة والوزير.
    """
    if request.method != 'POST':
        return HttpResponseNotAllowed(['POST'])
    if not _is_chairman(request.user):
        return HttpResponseForbidden("غير مصرح لك: اعتماد وإصدار قرار مجلس الإدارة النهائي في الشكوى مخصص لرئيس المجلس.")

    complaint = get_object_or_404(
        InstitutionComplaint.objects.select_related('institution', 'certificate', 'complainant_user'),
        pk=pk,
    )
    if complaint.status != InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED:
        messages.warning(request, "لا يمكن إصدار قرار المجلس قبل رفع تقرير لجنة التحقيق.")
        return redirect('grievances:complaint_detail', pk=pk)

    outcome = request.POST.get('council_final_outcome', '').strip()
    decree = request.POST.get('council_decision_decree', '').strip() or f"قرار-شكوى-{timezone.now().year}-{complaint.pk:04d}"
    notes = request.POST.get('council_decision_notes', '').strip()
    if outcome not in dict(InstitutionComplaint.CouncilOutcome.choices):
        messages.error(request, "يرجى اختيار قرار مجلس الإدارة الصحيح.")
        return redirect('grievances:complaint_detail', pk=pk)

    status_map = {
        InstitutionComplaint.CouncilOutcome.DISMISS: InstitutionComplaint.ComplaintStatus.RESOLVED_DISMISSED,
        InstitutionComplaint.CouncilOutcome.WARNING: InstitutionComplaint.ComplaintStatus.RESOLVED_WARNING,
        InstitutionComplaint.CouncilOutcome.MODIFY_DECISION: InstitutionComplaint.ComplaintStatus.RESOLVED_MODIFIED,
        InstitutionComplaint.CouncilOutcome.REVOKE_ACCREDITATION: InstitutionComplaint.ComplaintStatus.RESOLVED_REVOKED,
    }
    today = timezone.localdate()
    with transaction.atomic():
        complaint.council_final_outcome = outcome
        complaint.council_decision_decree = decree
        complaint.council_decision_notes = notes
        complaint.council_decided_by = request.user
        complaint.council_decided_at = timezone.now()
        complaint.status = status_map[outcome]
        complaint.save()

        # التنفيذ الفوري في السجل الوطني عند قرار سحب الاعتماد (ص65)
        if outcome == InstitutionComplaint.CouncilOutcome.REVOKE_ACCREDITATION and complaint.certificate_id:
            cert = complaint.certificate
            cert.status = AccreditationCertificate.CertificateStatus.REVOKED
            cert.is_revoked = True
            cert.revocation_date = today
            cert.revocation_decree = decree
            cert.revocation_reason = notes or f"سحب الاعتماد بموجب تحقيق الشكوى الرسمية رقم ({complaint.complaint_number})."
            cert.revoked_by = request.user
            cert.save()
            CertificateRevocationRecord.objects.create(
                certificate=cert,
                action_type='REVOKE',
                decree_reference=decree,
                justification=cert.revocation_reason,
                executed_by=request.user,
            )
            for minister in User.objects.filter(role=User.Roles.MINISTER, is_active=True):
                send_notification(
                    user=minister,
                    title=f"قرار بسحب اعتماد مؤسسة إثر شكوى محقّقة ({decree})",
                    message=f"قرر مجلس الاعتماد سحب الشهادة ({cert.national_registry_code}) لـ ({complaint.institution.name}) بناءً على الشكوى ({complaint.complaint_number}).",
                    url="/decisions/minister-hub/?section=4",
                )

        # إبلاغ الشاكي والمؤسسة بقرار المجلس النهائي (ص65)
        if complaint.complainant_user_id:
            send_notification(
                user=complaint.complainant_user,
                title=f"صدور قرار مجلس الإدارة في شكواكم ({complaint.complaint_number})",
                message=f"أصدر مجلس الاعتماد قراره رقم ({decree}) بشأن شكواكم ضد ({complaint.institution.name}): {complaint.get_council_final_outcome_display()}.",
                url=f"/grievances/complaints/{complaint.pk}/",
            )
        for p in User.objects.filter(institution=complaint.institution, role__in=[User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER], is_active=True):
            send_notification(
                user=p,
                title=f"قرار مجلس الإدارة النهائي في الشكوى ({complaint.complaint_number})",
                message=f"أصدر مجلس الاعتماد قراره رقم ({decree}): {complaint.get_council_final_outcome_display()}. {notes}",
                url=f"/grievances/complaints/{complaint.pk}/",
            )

        record_audit_log(
            user=request.user,
            action=f'COMPLAINT_COUNCIL_DECISION_{outcome}',
            target_model='InstitutionComplaint',
            target_id=complaint.pk,
            details=f"قرار المجلس النهائي ({decree}) في الشكوى ({complaint.complaint_number}): {outcome}.",
            request=request,
        )

    messages.success(request, f"تم اعتماد وتنفيذ قرار المجلس النهائي ({decree}) في الشكوى ({complaint.complaint_number}) بنجاح.")
    return redirect('grievances:complaint_detail', pk=pk)
