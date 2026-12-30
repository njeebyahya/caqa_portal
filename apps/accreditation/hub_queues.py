"""
خدمة طوابير العمل الموحّدة لدورة الاعتماد الأكاديمي ذات المراحل الست (مجلس الاعتماد الأكاديمي اليمني)
===================================================================================================
تُغذّي لوحات تحكم جميع المستهدفين (رئيس المجلس، أعضاء المجلس، مدير عام الاعتماد والترخيص الموحّد،
مدير عام الشؤون المالية، الأمين العام، السكرتارية، مدير عام ضمان الجودة والتأهيل، مدير الشؤون القانونية،
فريق التقييم الخارجي، وقيادات ومراكز جودة الجامعات) بالمهام المباشرة، المؤشرات العددية، وروابط الإجراءات
الحية وفق أحدث الأدلة الرسمية (أبريل 2022م + نموذج التحقق الميداني 2024م + أدوات الجودة الداخلية).
"""
from datetime import timedelta
from django.db.models import Q
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.operations.models import Invoice, FinancialDisbursement
from apps.operations.fee_service import is_certificate_financially_cleared
from apps.grievances.models import InstitutionComplaint
from apps.site_visits.models import AccreditationVisitRecord
from apps.institutions.models import InstitutionQACenterProfile
from .models import (
    AccreditationApplication,
    AccreditationAgreement,
    ApplicationStatus,
    InitialReadinessCheck,
    ReadinessVerificationCommittee,
    PreliminaryDeskReviewTeam,
    ReviewerClarificationRequest,
    TechnicalSupportEngagement,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    TechnicalReportReviewCommittee,
)


def _app_label(app):
    target = f"{app.institution.name}"
    if app.program_id:
        target += f" — {app.program.name}"
    if getattr(app, 'is_renewal', False):
        target = f"[تجديد] {target}"
    return target


def get_caqa_6phase_queues_for_user(user) -> dict:
    """
    تُرجع قاموساً موحّداً جاهزاً للعرض في لوحة تحكم أي مستهدف عبر القالب الموحّد
    `accreditation/includes/caqa_6phase_hub_panel.html`:
      - role_banner: وصف الدور وحدود صلاحياته في الدورة الستية والتطويرات الحديثة
      - total_action_items: عدد المهام العاجلة المطلوبة من المستخدم الآن
      - summary_pills: بطاقات إحصائية سريعة
      - action_items: قائمة المهام المباشرة (عنوان، رقم الطلب، المرحلة، الحالة، رابط الإجراء، لون الشارة)
    """
    if not user or not user.is_authenticated:
        return {'total_action_items': 0, 'action_items': [], 'summary_pills': [], 'role_banner': ''}

    role = user.role
    items = []
    pills = []
    role_banner = ''
    today = timezone.localdate()

    base_apps = AccreditationApplication.objects.select_related(
        'institution', 'college', 'program__college', 'agreement'
    ).order_by('-updated_at')

    # =========================================================================
    # 1. رئيس مجلس الاعتماد الأكاديمي (COUNCIL_CHAIRMAN)
    # =========================================================================
    if role == User.Roles.COUNCIL_CHAIRMAN:
        role_banner = (
            "صلاحيات رئيس المجلس: القرار المبدئي بعد الدفعة 1 (30%)، إرسال وتوقيع وتمديد الاتفاقية (≤3م)، "
            "اتفاقية وفريق الدعم الفني، إحالة التقييم الذاتي، جلسات اعتماد الفرق ولجنة المراجعة الفنية (ص61–62) "
            "وجلسات القرار النهائي (سلم 2022)، توقيع الشهادة بعد براءة ذمة الدفعة 3 (30%)، والشكاوى ضد المؤسسات المعتمدة (ص64–65) والزيارات الـ 7."
        )
        p1_decide = list(base_apps.filter(status=ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION))
        p1_dispatch = list(base_apps.filter(status=ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH))
        p1_final_sign = list(base_apps.filter(status=ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN))
        p1_expiring_agrs = list(
            AccreditationAgreement.objects.filter(
                status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
                extension_months=0,
                expires_at__isnull=False,
                expires_at__lte=today + timedelta(days=30),
                expires_at__gte=today,
            ).select_related('application__institution', 'application__program')
        )
        p2_ssr = list(base_apps.filter(status=ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN))
        p2_need_readiness_comm = list(
            base_apps.filter(
                status=ApplicationStatus.INITIAL_READINESS_CHECK,
                readiness_verification_committee__isnull=True,
            )
        )
        p2_readiness_approve = list(base_apps.filter(status=ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL))
        p3_prelim_team = list(base_apps.filter(status=ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION))
        p3_prelim_report_review = list(
            base_apps.filter(
                status=ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
                reviewer_desk_report__chairman_reviewed_at__isnull=True,
            )
        )
        p3_uni_objections_pending = list(
            ExternalPanelProposal.objects.filter(
                university_response_status=ExternalPanelProposal.UniversityResponseStatus.OBJECTED,
                objection_council_decision='PENDING',
            ).select_related('application__institution', 'application__program')[:15]
        )
        p2_ts = list(
            TechnicalSupportEngagement.objects.filter(
                fee_cleared=True,
                status__in=[
                    TechnicalSupportEngagement.EngagementStatus.FEE_PENDING,
                    TechnicalSupportEngagement.EngagementStatus.REQUESTED,
                ],
            ).select_related('application__institution', 'application__program')
        )
        p3_panel = list(base_apps.filter(status__in=[
            ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN,
            ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL,
        ]))
        # تقارير نهائية لم تُشكّل لها لجنة المراجعة الفنية الإلزامية بعد (ص61–62 — المرحلة ح)
        p5_need_tech_comm = list(
            base_apps.filter(
                status__in=[
                    ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING,
                    ApplicationStatus.FINAL_REPORT_READY,
                    ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
                ],
                technical_report_review__isnull=True,
            )[:15]
        )
        p6_decision = list(base_apps.filter(status__in=[
            ApplicationStatus.COMPREHENSIVE_DOSSIER_READY,
            ApplicationStatus.IN_COUNCIL_REVIEW,
        ]))
        p6_cert_ready = [
            a for a in base_apps.filter(status=ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT)
            if is_certificate_financially_cleared(a)
        ]
        # الشكاوى ضد المؤسسات المعتمدة التي تتطلب إجراء رئيس المجلس (ص64–65)
        chair_complaints = list(
            InstitutionComplaint.objects.filter(
                status__in=[
                    InstitutionComplaint.ComplaintStatus.SUBMITTED,
                    InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED,
                    InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED,
                ]
            ).select_related('institution').order_by('council_decision_deadline')[:15]
        )
        visits_count = AccreditationVisitRecord.objects.count()

        for a in p1_decide:
            items.append({'phase': 'المرحلة 1', 'badge': 'warning', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'قرار رئيس المجلس المبدئي (الدفعة 1 مسددة 30%)', 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
        for a in p1_dispatch:
            items.append({'phase': 'المرحلة 1', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'مراجعة وإرسال اتفاقية التأهل للاعتماد للجامعة', 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
        for a in p1_final_sign:
            items.append({'phase': 'المرحلة 1', 'badge': 'success', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'التوقيع النهائي على الاتفاقية وفتح التقييم الذاتي', 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
        for agr in p1_expiring_agrs:
            items.append({'phase': 'اتفاقية قريبة الانتهاء', 'badge': 'warning', 'app_number': agr.agreement_number, 'target': _app_label(agr.application), 'action_title': f"تنتهي بتاريخ {agr.expires_at} — متاح التمديد الوحيد ≤ 3 أشهر (ص56)", 'url': reverse('accreditation:caqa_phase1_console', args=[agr.application_id])})
        for ts in p2_ts:
            items.append({'phase': 'المرحلة 2 — دعم فني', 'badge': 'warning', 'app_number': ts.engagement_number, 'target': _app_label(ts.application), 'action_title': 'إبرام اتفاقية الدعم الفني وتشكيل الفريق (الرسم الثابت مسدد)', 'url': reverse('accreditation:technical_support_console', args=[ts.application_id])})
        for a in p2_ssr:
            items.append({'phase': 'المرحلة (ب)', 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'تشكيل لجنة التحقق من الجاهزية وإحالة ملف التقييم الذاتي (≤ 30 يوماً)', 'url': reverse('accreditation:caqa_phase2_workspace', args=[a.pk])})
        for a in p2_need_readiness_comm:
            items.append({'phase': 'المرحلة (ب) — تشكيل لجنة الجاهزية', 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'تسمية رئيس وأعضاء لجنة التحقق من الجاهزية (مفصولة عن مدير الاعتماد — ≤ 30ي)', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p2_readiness_approve:
            items.append({'phase': 'المرحلة (ب) — اعتماد الجاهزية', 'badge': 'warning', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'اعتماد توصية لجنة التحقق من الجاهزية (السير للمرحلة ت / تأجيل / عدم أهلية عام — ص58)', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p3_prelim_team:
            items.append({'phase': 'المرحلة (ت) — تشكيل فريق أولي', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'تشكيل فريق المراجعة المكتبية الأولية وتعيين منسّق المجلس (≤ 30 يوماً)', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p3_prelim_report_review:
            items.append({'phase': 'المرحلة (ت) — استلام التقرير الأولي', 'badge': 'warning', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'استلام التقرير الأولي من فريق المراجعة الأولية وفتح المرحلة (ث)', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for obj_p in p3_uni_objections_pending:
            items.append({'phase': 'المرحلة (ث) — بتّ اعتراض جامعة', 'badge': 'danger', 'app_number': obj_p.proposal_number, 'target': _app_label(obj_p.application), 'action_title': 'البتّ في اعتراض المؤسسة المسبب على تشكيل فريق المراجعة الخارجية (ص59)', 'url': reverse('accreditation:caqa_phase3_console', args=[obj_p.application_id])})
        for a in p3_panel:
            items.append({'phase': 'المرحلة 3', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'جلسة اعتماد مقترح فريق التقييم الخارجي / التصويت بالتمرير', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p5_need_tech_comm:
            items.append({'phase': 'م5 — مراجعة فنية', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'تشكيل لجنة المراجعة الفنية للتقرير النهائي والمحضر المشترك (ص61–62)', 'url': reverse('accreditation:caqa_phase4_5_console', args=[a.pk])})
        for a in p6_decision:
            items.append({'phase': 'المرحلة 6', 'badge': 'dark', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'جلسة القرار النهائي والتصويت السري (سلم 2022 الموحّد)', 'url': reverse('accreditation:caqa_phase6_console', args=[a.pk])})
        for a in p6_cert_ready:
            items.append({'phase': 'المرحلة 6 — شهادة', 'badge': 'success', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'توقيع وإصدار الشهادة الرسمية (تمت براءة ذمة الدفعة 3)', 'url': reverse('accreditation:caqa_phase6_console', args=[a.pk])})
        for comp in chair_complaints:
            items.append({'phase': 'شكوى رسمية (ص64)', 'badge': 'danger', 'app_number': comp.complaint_number, 'target': comp.institution.name, 'action_title': f"{comp.get_status_display()} — مهلة البت: {comp.council_decision_deadline}", 'url': reverse('grievances:complaint_detail', args=[comp.pk])})

        pills = [
            {'label': 'قرارات مبدئية / اتفاقيات (أ)', 'count': len(p1_decide) + len(p1_dispatch) + len(p1_final_sign), 'color': 'primary'},
            {'label': 'تقييم ذاتي ولجان/اعتماد جاهزية (ب)', 'count': len(p2_ssr) + len(p2_need_readiness_comm) + len(p2_readiness_approve) + len(p2_ts), 'color': 'warning'},
            {'label': 'فرق مراجعة أولية وخارجية (ت–ح)', 'count': len(p3_prelim_team) + len(p3_panel) + len(p5_need_tech_comm), 'color': 'info'},
            {'label': 'قرارات نهائية وشهادات (خ)', 'count': len(p6_decision) + len(p6_cert_ready), 'color': 'success'},
            {'label': 'شكاوى معتمدين (ص64–65)', 'count': len(chair_complaints), 'color': 'danger'},
            {'label': 'سجل الزيارات الـ 7', 'count': visits_count, 'color': 'dark'},
        ]

    # =========================================================================
    # 2. أعضاء مجلس الإدارة ونائب الرئيس (BOARD_MEMBER / COUNCIL_VICE_CHAIRMAN)
    # =========================================================================
    elif role in (User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN):
        role_banner = (
            "صلاحيات عضو مجلس الإدارة: تأكيد النصاب والتصويت الفردي على أعضاء فرق التقييم الخارجي (م3)، "
            "عضوية لجان المراجعة الفنية للتقرير النهائي والمحضر المشترك (ص61–62)، التصويت السري في جلسات القرار النهائي (م6)، "
            "ورئاسة/عضوية فرق الدعم الفني الاختياري."
        )
        p3_votes = list(base_apps.filter(status=ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL))
        p6_votes = list(base_apps.filter(status=ApplicationStatus.IN_COUNCIL_REVIEW))
        my_ts = list(
            TechnicalSupportEngagement.objects.filter(
                Q(team_chair=user) | Q(members__user=user),
                status=TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS,
            ).select_related('application__institution', 'application__program').distinct()
        )
        my_readiness_comms = list(
            ReadinessVerificationCommittee.objects.filter(
                Q(chair_user=user) | Q(members=user),
                application__status=ApplicationStatus.INITIAL_READINESS_CHECK,
            ).select_related('application__institution', 'application__program').distinct()
        )
        my_tech_reviews = list(
            TechnicalReportReviewCommittee.objects.filter(
                Q(chair_member=user) | Q(committee_members=user)
            ).exclude(
                status=TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
            ).select_related('application__institution', 'application__program').distinct()
        )
        for rc in my_readiness_comms:
            items.append({'phase': 'المرحلة (ب) — لجنة الجاهزية', 'badge': 'warning', 'app_number': rc.application.application_number, 'target': _app_label(rc.application), 'action_title': 'تعبئة استمارة التحقق من الجاهزية (2024م) ورفع التوصية لرئيس المجلس (≤ 30ي)', 'url': reverse('accreditation:phase3_readiness_workspace', args=[rc.application_id])})
        for a in p3_votes:
            items.append({'phase': 'المرحلة 3', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'التصويت على أسماء فريق التقييم الخارجي المقترح', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for tr in my_tech_reviews:
            items.append({'phase': 'م5 — لجنة مراجعة فنية', 'badge': 'warning', 'app_number': tr.application.application_number, 'target': _app_label(tr.application), 'action_title': 'المراجعة الفنية للتقرير النهائي وإعداد المحضر المشترك (ص61–62)', 'url': reverse('accreditation:caqa_phase4_5_console', args=[tr.application_id])})
        for a in p6_votes:
            items.append({'phase': 'المرحلة 6', 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'حضور جلسة القرار النهائي والتصويت السري (سلم 2022)', 'url': reverse('accreditation:caqa_phase6_console', args=[a.pk])})
        for ts in my_ts:
            items.append({'phase': 'المرحلة 2 — دعم فني', 'badge': 'warning', 'app_number': ts.engagement_number, 'target': _app_label(ts.application), 'action_title': 'متابعة وتوثيق أنشطة فريق الدعم الفني (تطبق قاعدة COI)', 'url': reverse('accreditation:technical_support_console', args=[ts.application_id])})

        pills = [
            {'label': 'لجان التحقق من الجاهزية (ب)', 'count': len(my_readiness_comms), 'color': 'warning'},
            {'label': 'تصويت فرق التقييم (م3)', 'count': len(p3_votes), 'color': 'info'},
            {'label': 'لجان المراجعة الفنية (ص61)', 'count': len(my_tech_reviews), 'color': 'secondary'},
            {'label': 'جلسات القرار النهائي (م6)', 'count': len(p6_votes), 'color': 'primary'},
            {'label': 'فرق الدعم الفني (م2)', 'count': len(my_ts), 'color': 'success'},
        ]

    # =========================================================================
    # 3. مدير عام الاعتماد والترخيص الموحّد (DG_ACCREDITATION)
    # =========================================================================
    elif role == User.Roles.DG_ACCREDITATION:
        role_banner = (
            "الاختصاص الموحّد لمدير عام الاعتماد والترخيص: إعداد الاتفاقيات (أ) ← اقتراح فرق المراجعين المعتمدين ومهلة اعتراض الجامعة (7 أيام) "
            "والتكليفات وإطلاق الملفات بعد COI (ث) ← خطة الزيارة الميدانية (ج) ← تجميع الملف الجامع بـ 7 مكونات (خ) "
            "← رئاسة لجان التحقيق في الشكاوى (ص65 — 10 أيام). (ملاحظة: لجنتا الجاهزية (ب) والمراجعة الأولية (ت) تُشكَّلان بواسطة رئيس المجلس حصراً)."
        )
        p1_agr = list(base_apps.filter(status=ApplicationStatus.PENDING_AGREEMENT_PREPARATION))
        p3_open_stage_th = list(
            base_apps.filter(
                status=ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
                reviewer_desk_report__chairman_reviewed_at__isnull=False,
                panel_proposals__isnull=True,
            )
        )
        p3_deferred_6m = list(
            InitialReadinessCheck.objects.filter(
                result=InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
                application__status__in=[
                    ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
                    ApplicationStatus.INITIAL_READINESS_CHECK,
                ],
            ).select_related('application__institution', 'application__program').order_by('-checked_at')[:15]
        )
        p3_replace = list(base_apps.filter(status=ApplicationStatus.PANEL_REPLACEMENT_REQUIRED))
        p3_coi = list(base_apps.filter(status=ApplicationStatus.PANEL_PENDING_COI))
        # فرق معتمدة من المجلس تنتظر إخطار الجامعة أو رد الجامعة خلال مهلة 7 أيام (ص58–59)
        p3_uni_objection = list(
            ExternalPanelProposal.objects.filter(
                status=ExternalPanelProposal.ProposalStatus.APPROVED,
                university_response_status__in=[
                    ExternalPanelProposal.UniversityResponseStatus.NOT_NOTIFIED,
                    ExternalPanelProposal.UniversityResponseStatus.PENDING,
                    ExternalPanelProposal.UniversityResponseStatus.OBJECTED,
                ],
            ).select_related('application__institution', 'application__program').order_by('-approved_at')[:15]
        )
        p4_lock = list(base_apps.filter(status=ApplicationStatus.PRELIMINARY_REPORT_ISSUED))
        p5_plan = list(base_apps.filter(status=ApplicationStatus.PENDING_VISIT_PLAN))
        p6_dossier = list(base_apps.filter(status=ApplicationStatus.FINAL_REPORT_READY))
        # رئاسة لجان التحقيق في الشكاوى (ص65 — مهلة 10 أيام)
        dg_complaints = list(
            InstitutionComplaint.objects.filter(
                status=InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
            ).filter(
                Q(investigation_chair=user) | Q(investigation_chair__isnull=True)
            ).select_related('institution').order_by('committee_report_deadline')[:15]
        )
        visits_count = AccreditationVisitRecord.objects.count()

        for a in p1_agr:
            items.append({'phase': 'المرحلة 1', 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'إعداد اتفاقية التأهل للاعتماد وإعادتها لرئيس المجلس', 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
        for a in p3_open_stage_th:
            items.append({'phase': 'المرحلة (ث) — مقترح الفريق', 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'رفع مقترح فريق المراجعين الخارجيين المعتمدين (≥ 3 برامجي / ≥ 5 مؤسسي)', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for rc in p3_deferred_6m:
            items.append({'phase': 'تأجيل ≤ 6 أشهر', 'badge': 'warning', 'app_number': rc.application.application_number, 'target': _app_label(rc.application), 'action_title': f"متابعة التأجيل لـ 6 أشهر وزيارة التحقق الثانية (حتى {rc.reverify_deadline_date or '—'})", 'url': reverse('accreditation:caqa_phase3_console', args=[rc.application_id])})
        for prop in p3_uni_objection:
            items.append({'phase': 'م3 — مهلة 7 أيام', 'badge': 'info', 'app_number': prop.proposal_number, 'target': _app_label(prop.application), 'action_title': f"إخطار/رد الجامعة على الفريق الخارجي ({prop.get_university_response_status_display()})", 'url': reverse('accreditation:caqa_phase3_console', args=[prop.application_id])})
        for a in p3_replace:
            items.append({'phase': 'المرحلة 3', 'badge': 'danger', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'استبدال عضو مرفوض في فريق التقييم الخارجي ورفع البديل', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p3_coi:
            items.append({'phase': 'المرحلة 3', 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'إرسال خطابات التكليف / إطلاق التقييم الذاتي بعد اكتمال COI', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in p4_lock:
            items.append({'phase': 'المرحلة 4', 'badge': 'secondary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'إغلاق مهلة الاستكمال وإصدار الدفعة الثانية (40%) آلياً', 'url': reverse('accreditation:caqa_phase4_5_console', args=[a.pk])})
        for a in p5_plan:
            items.append({'phase': 'المرحلة 5', 'badge': 'success', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'إعداد وإرسال خطة الزيارة الميدانية للفريق والجامعة (الدفعة 2 مسددة)', 'url': reverse('accreditation:caqa_phase4_5_console', args=[a.pk])})
        for a in p6_dossier:
            items.append({'phase': 'المرحلة (خ)', 'badge': 'dark', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'تجميع الملف الجامع (7 مكونات رسمية أ–ح) وإرساله لرئيس المجلس', 'url': reverse('accreditation:caqa_phase6_console', args=[a.pk])})
        for comp in dg_complaints:
            items.append({'phase': 'لجنة تحقيق شكوى (ص65)', 'badge': 'danger', 'app_number': comp.complaint_number, 'target': comp.institution.name, 'action_title': f"رئاسة لجنة التحقيق ورفع التقرير خلال 10 أيام (مهلة: {comp.committee_report_deadline})", 'url': reverse('grievances:complaint_detail', args=[comp.pk])})

        pills = [
            {'label': 'اتفاقيات بانتظار الإعداد (أ)', 'count': len(p1_agr), 'color': 'primary'},
            {'label': 'فرق خارجية / 7 أيام / COI (ث)', 'count': len(p3_open_stage_th) + len(p3_deferred_6m) + len(p3_uni_objection) + len(p3_replace) + len(p3_coi), 'color': 'warning'},
            {'label': 'مراجعة مكتبية وخطط زيارة (ج)', 'count': len(p4_lock) + len(p5_plan), 'color': 'info'},
            {'label': 'ملفات جامعة بانتظار الرفع (خ)', 'count': len(p6_dossier), 'color': 'success'},
            {'label': 'رئاسة لجان الشكاوى (ص65)', 'count': len(dg_complaints), 'color': 'danger'},
            {'label': 'سجل الزيارات الـ 7', 'count': visits_count, 'color': 'dark'},
        ]

    # =========================================================================
    # 4. مدير عام الشؤون المالية والإدارية (DG_FINANCE_ADMIN — رسوم آلية 100%)
    # =========================================================================
    elif role == User.Roles.DG_FINANCE_ADMIN:
        role_banner = (
            "ضابط الحوكمة المالية الصارم: لا يتم تحديد أو تعديل قيمة رسوم الاعتماد يدوياً؛ جميع الدفعات الثلاث "
            "(30% عند الطلب / 40% قبل الزيارة / 30% قبل الشهادة) ورسم الدعم الفني الثابت تُحتسب آلياً من اللوائح المالية الوطنية. "
            "دورك: التحقق والمطابقة البنكية، إصدار سندات الاستلام الإلكترونية وبراءة الذمة النهائية، وصرف مستحقات الفرق والزيارات."
        )
        i1 = list(Invoice.objects.filter(installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION, status=Invoice.PaymentStatus.UNPAID).select_related('application__institution', 'application__program'))
        ts_invs = list(Invoice.objects.filter(installment_stage=Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE, status=Invoice.PaymentStatus.UNPAID).select_related('application__institution', 'application__program'))
        i2 = list(Invoice.objects.filter(installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT, status=Invoice.PaymentStatus.UNPAID).select_related('application__institution', 'application__program'))
        i3 = list(Invoice.objects.filter(installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE, status=Invoice.PaymentStatus.UNPAID).select_related('application__institution', 'application__program'))
        disb_count = FinancialDisbursement.objects.count()

        for inv in i1:
            items.append({'phase': 'الدفعة 1 (30%)', 'badge': 'warning', 'app_number': inv.invoice_number, 'target': _app_label(inv.application), 'action_title': f"مطابقة الدفعة الأولى ({inv.total_amount:,.0f} ر.ي) وإصدار السند الإلكتروني", 'url': reverse('accreditation:caqa_phase1_console', args=[inv.application_id])})
        for inv in ts_invs:
            items.append({'phase': 'رسم دعم فني ثابت', 'badge': 'info', 'app_number': inv.invoice_number, 'target': _app_label(inv.application), 'action_title': f"مطابقة رسم الدعم الفني الثابت ({inv.total_amount:,.0f} ر.ي)", 'url': reverse('accreditation:technical_support_console', args=[inv.application_id])})
        for inv in i2:
            items.append({'phase': 'الدفعة 2 (40%)', 'badge': 'primary', 'app_number': inv.invoice_number, 'target': _app_label(inv.application), 'action_title': f"مطابقة الدفعة الثانية ({inv.total_amount:,.0f} ر.ي) وإتاحة الصرف وخطة الزيارة", 'url': reverse('accreditation:caqa_phase4_5_console', args=[inv.application_id])})
        for inv in i3:
            items.append({'phase': 'الدفعة 3 (30% - الشهادة)', 'badge': 'danger', 'app_number': inv.invoice_number, 'target': _app_label(inv.application), 'action_title': f"مطابقة الدفعة الثالثة ({inv.total_amount:,.0f} ر.ي) وإصدار براءة الذمة النهائية", 'url': reverse('accreditation:caqa_phase6_console', args=[inv.application_id])})

        pills = [
            {'label': 'دفعة 1 (30%) بانتظار المطابقة', 'count': len(i1), 'color': 'warning'},
            {'label': 'رسوم دعم فني ثابتة', 'count': len(ts_invs), 'color': 'info'},
            {'label': 'دفعة 2 (40%) قبل الزيارة', 'count': len(i2), 'color': 'primary'},
            {'label': 'دفعة 3 (30%) براءة ذمة الشهادة', 'count': len(i3), 'color': 'danger'},
            {'label': 'أوامر الصرف المسجلة', 'count': disb_count, 'color': 'success'},
        ]

    # =========================================================================
    # 5. الأمين العام للمجلس والسكرتارية الإدارية (SECGEN & SECRETARIAT)
    # =========================================================================
    elif role in (User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY):
        if role == User.Roles.COUNCIL_SECRETARY_GENERAL:
            role_banner = (
                "دور الأمين العام للمجلس: الإشراف الإداري والتنفيذي والتنسيقي على الإدارات العامة، مراجعة جداول أعمال "
                "ومحاضر جلسات المجلس، متابعة تنفيذ القرارات والاتفاقيات والزيارات الـ 7 والشكاوى (ص64–65)، وتسلم التقارير إدارياً "
                "(دون تدخل في الفحص الفني التخصصي الذي يختص به فريق التقييم الخارجي)."
            )
        else:
            role_banner = (
                "دور السكرتارية الإدارية: إدارة المراسلات والصادر والوارد، تنسيق مواعيد وجداول أعمال الجلسات وتدوين المحاضر، "
                "فهرسة وأرشفة جميع وثائق المراحل الست والزيارات والسندات المالية الآلية، ومتابعة المعاملات والمهل."
            )
        active_6p = list(base_apps.exclude(status__in=[ApplicationStatus.DRAFT, ApplicationStatus.REJECTED, ApplicationStatus.DENIED])[:12])
        for a in active_6p:
            phase_url = (
                reverse('accreditation:caqa_phase1_console', args=[a.pk]) if a.current_stage == 1
                else reverse('accreditation:caqa_phase2_workspace', args=[a.pk]) if a.current_stage == 2
                else reverse('accreditation:caqa_phase3_console', args=[a.pk]) if a.current_stage == 3
                else reverse('accreditation:caqa_phase4_5_console', args=[a.pk]) if a.current_stage in (4, 5)
                else reverse('accreditation:caqa_phase6_console', args=[a.pk])
            )
            items.append({'phase': f"المرحلة {a.current_stage}", 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': phase_url})

        open_complaints_cnt = InstitutionComplaint.objects.exclude(
            status__in=[
                InstitutionComplaint.ComplaintStatus.RESOLVED_DISMISSED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_WARNING,
                InstitutionComplaint.ComplaintStatus.RESOLVED_MODIFIED,
                InstitutionComplaint.ComplaintStatus.RESOLVED_REVOKED,
            ]
        ).count()
        visits_cnt = AccreditationVisitRecord.objects.count()

        pills = [
            {'label': 'م1 (اتفاقيات/دفعة 1)', 'count': base_apps.filter(current_stage=1).count(), 'color': 'primary'},
            {'label': 'م2 (تقييم ذاتي/دعم فني)', 'count': base_apps.filter(current_stage=2).count(), 'color': 'success'},
            {'label': 'م3 (تحقق 2024/فرق)', 'count': base_apps.filter(current_stage=3).count(), 'color': 'info'},
            {'label': 'م4–5 (مراجعة/زيارة)', 'count': base_apps.filter(current_stage__in=[4, 5]).count(), 'color': 'warning'},
            {'label': 'م6 (ملف جامع/شهادة)', 'count': base_apps.filter(current_stage=6).count(), 'color': 'dark'},
            {'label': 'شكاوى نشطة (ص64)', 'count': open_complaints_cnt, 'color': 'danger'},
            {'label': 'الزيارات الـ 7 الرسمية', 'count': visits_cnt, 'color': 'secondary'},
        ]

    # =========================================================================
    # 6. مدير الشؤون القانونية والطعون (LEGAL_DIRECTOR)
    # =========================================================================
    elif role == User.Roles.LEGAL_DIRECTOR:
        role_banner = (
            "دور مدير الشؤون القانونية: فحص وتوقيع ملفات التظلمات والطعون (النقاط الـ 3)، المراجعة القانونية للوائح "
            "والترشيحات والاتفاقيات، وعضوية لجان التحقيق في الشكاوى الرسمية ضد المؤسسات المعتمدة (دليل 2022 ص65 — مهلة 10 أيام)."
        )
        legal_complaints = list(
            InstitutionComplaint.objects.filter(
                status=InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
            ).filter(
                Q(investigation_legal_member=user) | Q(investigation_legal_member__isnull=True)
            ).select_related('institution').order_by('committee_report_deadline')[:15]
        )
        for comp in legal_complaints:
            items.append({'phase': 'لجنة تحقيق شكوى (ص65)', 'badge': 'danger', 'app_number': comp.complaint_number, 'target': comp.institution.name, 'action_title': f"العضو القانوني بلجنة التحقيق — مهلة التقرير: {comp.committee_report_deadline}", 'url': reverse('grievances:complaint_detail', args=[comp.pk])})

        pills = [
            {'label': 'شكاوى قيد التحقيق (عضو قانوني)', 'count': len(legal_complaints), 'color': 'danger'},
        ]

    # =========================================================================
    # 7. مدير عام ضمان الجودة والتأهيل والتدريب (DG_QUALITY)
    # =========================================================================
    elif role == User.Roles.DG_QUALITY:
        role_banner = (
            "دور مدير عام ضمان الجودة والتأهيل: الإشراف على خطط التحسين وتقارير المتابعة السنوية، متابعة وتأهيل "
            "مراكز التطوير وضمان الجودة بالجامعات (قرار 16/2020 ذو الوحدات الـ 5 + PILOs + خطة الـ 7 أعمدة)، وبرامج التدريب والمعايير الوطنية."
        )
        active_ts = list(
            TechnicalSupportEngagement.objects.filter(
                status__in=[
                    TechnicalSupportEngagement.EngagementStatus.AGREEMENT_SIGNED,
                    TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS,
                ]
            ).select_related('application__institution', 'application__program')[:12]
        )
        for ts in active_ts:
            items.append({'phase': 'دعم فني وتأهيل (م2)', 'badge': 'info', 'app_number': ts.engagement_number, 'target': _app_label(ts.application), 'action_title': f"متابعة أنشطة التأهيل والدعم الفني ({ts.get_status_display()})", 'url': reverse('accreditation:technical_support_console', args=[ts.application_id])})

        qa_centers_cnt = InstitutionQACenterProfile.objects.count()
        pills = [
            {'label': 'مراكز جودة جامعية مسجلة (16/2020)', 'count': qa_centers_cnt, 'color': 'primary'},
            {'label': 'برامج دعم فني نشطة (م2)', 'count': len(active_ts), 'color': 'info'},
        ]

    # =========================================================================
    # 8. فريق التقييم الخارجي (EXTERNAL_REVIEWER)
    # =========================================================================
    elif role == User.Roles.EXTERNAL_REVIEWER:
        role_banner = (
            "دور رئيس وعضو فريق التقييم الخارجي: قبول التكليف وتوقيع إقرار النزاهة (م3) "
            "← المراجعة المكتبية الموحّدة بـ 4 أدوات تحقق والجدول الموزون وإصدار التقرير الأولي (م4) "
            "← الزيارة الميدانية والمسودة وحق الرد والتقرير النهائي والمحضر المشترك مع لجنة المراجعة الفنية (م5) "
            "← وتكليفات لجان التحقيق بالشكاوى (ص65)."
        )
        pending_coi = list(
            ExternalPanelProposalMember.objects.filter(
                user=user,
                status=ExternalPanelProposalMember.MemberStatus.APPROVED,
                proposal__status=ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT,
                coi_signed_at__isnull=True,
            ).select_related('proposal__application__institution', 'proposal__application__program')
        )
        my_readiness_comms = list(
            ReadinessVerificationCommittee.objects.filter(
                Q(chair_user=user) | Q(members=user),
                application__status=ApplicationStatus.INITIAL_READINESS_CHECK,
            ).select_related('application__institution', 'application__program').distinct()
        )
        my_apps = list(
            base_apps.filter(
                Q(review_team__chairperson=user)
                | Q(review_team__members__user=user)
                | Q(preliminary_desk_team__chair_user=user)
                | Q(preliminary_desk_team__members=user)
            ).distinct()
        )
        my_complaints = list(
            InstitutionComplaint.objects.filter(
                status=InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
                investigation_reviewers=user,
            ).select_related('institution').order_by('committee_report_deadline')[:10]
        )
        my_visits_cnt = AccreditationVisitRecord.objects.filter(
            assigned_visitors=user
        ).distinct().count()

        for rc in my_readiness_comms:
            items.append({'phase': 'المرحلة (ب) — لجنة الجاهزية', 'badge': 'warning', 'app_number': rc.application.application_number, 'target': _app_label(rc.application), 'action_title': 'تعبئة استمارة التحقق من الجاهزية (2024م) ورفع التوصية لرئيس المجلس (≤ 30ي)', 'url': reverse('accreditation:phase3_readiness_workspace', args=[rc.application_id])})
        for pm in pending_coi:
            a = pm.proposal.application
            items.append({'phase': 'المرحلة 3 — COI', 'badge': 'danger', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'قبول خطاب التكليف وتوقيع إقرار النزاهة لفتح الملفات', 'url': reverse('accreditation:caqa_phase3_console', args=[a.pk])})
        for a in my_apps:
            if a.status in [
                ApplicationStatus.TECHNICAL_DESK_REVIEW,
                ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN,
                ApplicationStatus.PRELIMINARY_REPORT_ISSUED,
                ApplicationStatus.SITE_VISIT_SCHEDULED,
                ApplicationStatus.SITE_VISIT_COMPLETED,
                ApplicationStatus.WAITING_INSTITUTION_RESPONSE,
                ApplicationStatus.RESPONSE_SUBMITTED,
                ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING,
            ]:
                items.append({'phase': f"المرحلة {a.current_stage}", 'badge': 'primary', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': reverse('accreditation:caqa_phase4_5_console', args=[a.pk])})
        for comp in my_complaints:
            items.append({'phase': 'لجنة تحقيق شكوى (ص65)', 'badge': 'danger', 'app_number': comp.complaint_number, 'target': comp.institution.name, 'action_title': f"خبير مراجعة في لجنة التحقيق — مهلة: {comp.committee_report_deadline}", 'url': reverse('grievances:complaint_detail', args=[comp.pk])})

        pills = [
            {'label': 'لجان التحقق من الجاهزية (ب)', 'count': len(my_readiness_comms), 'color': 'warning'},
            {'label': 'تكليفات بانتظار COI (ث)', 'count': len(pending_coi), 'color': 'danger'},
            {'label': 'ملفات مراجعة وزيارات نشطة (ت–ح)', 'count': sum(1 for x in items if x['phase'].startswith('المرحلة 4') or x['phase'].startswith('المرحلة 5')), 'color': 'primary'},
            {'label': 'لجان تحقيق شكاوى (ص65)', 'count': len(my_complaints), 'color': 'secondary'},
            {'label': 'زياراتي الرسمية المسجلة', 'count': my_visits_cnt, 'color': 'dark'},
        ]

    # =========================================================================
    # 9. مستهدفو الجامعة (رئيس الجامعة، مركز الجودة، عميد الكلية، وحدة جودة الكلية)
    # =========================================================================
    elif role in (
        User.Roles.UNIVERSITY_PRESIDENT,
        User.Roles.INSTITUTION_OFFICER,
        User.Roles.COLLEGE_DEAN,
        User.Roles.COLLEGE_QUALITY_OFFICER,
    ) and user.institution_id:
        role_banner = (
            "مسار جامعتكم في الدورة الستية المحدّثة: تجهيز أدوات الجودة الداخلية ← تقديم الطلب والأهلية وسداد الدفعة 1 (30%) "
            "وتوقيع الاتفاقية (م1) ← التقييم الذاتي والشواهد والدعم الفني الاختياري (م2) ← مهلة الرد على الفريق (7 أيام — م3) "
            "← الدفعة 2 (40%) وحق الرد الميداني (م4–5) ← الدفعة 3 (30%) وبراءة الذمة واستلام الشهادة بالسجل الوطني (م6)."
        )
        uni_qs = base_apps.filter(institution_id=user.institution_id)
        if role in (User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER) and user.college_id:
            uni_qs = uni_qs.filter(Q(college_id=user.college_id) | Q(program__college_id=user.college_id))
        uni_apps = list(uni_qs[:15])

        for a in uni_apps:
            if a.status in (ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT, ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN):
                items.append({'phase': 'المرحلة (أ)', 'badge': 'warning', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
            elif a.status in (ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED, ApplicationStatus.INELIGIBLE_1Y_COOLDOWN):
                items.append({'phase': 'تنبيه نظامي (أ/ب)', 'badge': 'danger', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': reverse('accreditation:caqa_phase1_console', args=[a.pk])})
            elif a.status in (ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.SELF_EVALUATION_IN_PROGRESS, ApplicationStatus.READINESS_DEFICIENCY_RETURNED):
                items.append({'phase': 'المرحلة (ب)', 'badge': 'success', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': reverse('accreditation:caqa_phase2_workspace', args=[a.pk])})
            elif a.status in (ApplicationStatus.PRELIMINARY_REPORT_ISSUED, ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT, ApplicationStatus.WAITING_INSTITUTION_RESPONSE, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING):
                items.append({'phase': f"المرحلة ({a.current_stage})", 'badge': 'info', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': a.get_status_display(), 'url': reverse('accreditation:caqa_phase4_5_console', args=[a.pk])})
            elif a.status == ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT:
                items.append({'phase': 'المرحلة (خ) — دفعة 3', 'badge': 'danger', 'app_number': a.application_number, 'target': _app_label(a), 'action_title': 'سداد الدفعة الثالثة (30%) لاستلام الشهادة الرسمية', 'url': reverse('accreditation:caqa_phase6_console', args=[a.pk])})

        # إشعارات الشكاوى الموجهة للجامعة للرد خلال 14 يوماً (لرئيس الجامعة)
        if role == User.Roles.UNIVERSITY_PRESIDENT:
            uni_complaints = list(
                InstitutionComplaint.objects.filter(
                    institution_id=user.institution_id,
                    status=InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION,
                ).order_by('institution_reply_deadline')[:10]
            )
            for comp in uni_complaints:
                items.append({'phase': 'شكوى للرد (14 يوماً)', 'badge': 'danger', 'app_number': comp.complaint_number, 'target': comp.institution.name, 'action_title': f"مطلوب رد رئيس الجامعة قبل {comp.institution_reply_deadline}", 'url': reverse('grievances:complaint_detail', args=[comp.pk])})

        # طلبات شواهد إضافية محالة للجامعة من منسّق المجلس في المرحلة (ت)
        uni_clarifications = list(
            ReviewerClarificationRequest.objects.filter(
                application__in=uni_qs,
                status=ReviewerClarificationRequest.RequestStatus.FORWARDED_TO_INSTITUTION,
            ).select_related('application__institution', 'application__program').order_by('deadline')[:10]
        )
        for cr in uni_clarifications:
            items.append({
                'phase': 'المرحلة (ت) — طلب شواهد من منسّق المجلس',
                'badge': 'danger',
                'app_number': cr.application.application_number,
                'target': _app_label(cr.application),
                'action_title': f"مطلوب الرد وإرفاق الشواهد ({cr.document_name}) قبل {cr.deadline or 'الموعد المحدد'}",
                'url': reverse('accreditation:caqa_phase4_5_console', args=[cr.application_id]) + '#coordinatorBox',
            })

        pills = [
            {'label': 'إجمالي طلبات مؤسستكم', 'count': uni_qs.count(), 'color': 'primary'},
            {'label': 'إجراءات مطلوبة منكم الآن', 'count': len(items), 'color': 'warning'},
        ]

    # =========================================================================
    # مهام عابرة للأدوار: منسّق المجلس وفريق المراجعة المكتبية الأولية (المرحلة ت)
    # =========================================================================
    coord_teams = list(
        PreliminaryDeskReviewTeam.objects.filter(
            Q(council_coordinator=user) | Q(application__council_coordinator=user),
            application__status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
        ).select_related('application__institution', 'application__program').distinct()[:15]
    )
    for pt in coord_teams:
        to_fwd = ReviewerClarificationRequest.objects.filter(
            application=pt.application,
            status=ReviewerClarificationRequest.RequestStatus.SUBMITTED_TO_COUNCIL,
        ).count()
        replied = ReviewerClarificationRequest.objects.filter(
            application=pt.application,
            status=ReviewerClarificationRequest.RequestStatus.REPLIED,
        ).count()
        if to_fwd:
            title_txt = f"منسّق المجلس: ({to_fwd}) طلب شواهد بانتظار الإحالة للجامعة (دليل 2022م ص58)"
            badge_c = 'danger'
        elif replied:
            title_txt = f"منسّق المجلس: وصل رد الجامعة على ({replied}) طلب — بانتظار توثيق التسليم للفريق"
            badge_c = 'warning'
        else:
            title_txt = "منسّق المجلس مع المؤسسة (المرحلة ت): متابعة قناة طلبات الشواهد الإضافية"
            badge_c = 'info'
        items.append({
            'phase': 'المرحلة (ت) — منسّق المجلس',
            'badge': badge_c,
            'app_number': pt.application.application_number,
            'target': _app_label(pt.application),
            'action_title': title_txt,
            'url': reverse('accreditation:caqa_phase4_5_console', args=[pt.application_id]) + '#coordinatorBox',
        })

    if role != User.Roles.EXTERNAL_REVIEWER:
        my_prelim_teams = list(
            PreliminaryDeskReviewTeam.objects.filter(
                Q(chair_user=user) | Q(members=user),
                application__status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
            ).select_related('application__institution', 'application__program').distinct()[:15]
        )
        for pt in my_prelim_teams:
            items.append({
                'phase': 'المرحلة (ت) — المراجعة الأولية',
                'badge': 'info',
                'app_number': pt.application.application_number,
                'target': _app_label(pt.application),
                'action_title': f"فحص التقييم الذاتي والشواهد وتسليم التقرير الأولي قبل {pt.preliminary_due_date or '30 يوماً'}",
                'url': reverse('accreditation:caqa_phase4_5_console', args=[pt.application_id]),
            })

    return {
        'role_banner': role_banner,
        'total_action_items': len(items),
        'summary_pills': pills,
        'action_items': items,
    }
