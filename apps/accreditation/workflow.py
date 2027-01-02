"""
CAQA Accreditation Workflow Engine
Manages state transitions, role authorizations, validation guards, and historical auditing.
"""
from django.utils import timezone
from django.core.exceptions import ValidationError
from apps.accounts.models import User, record_audit_log
from .models import (
    AccreditationApplication,
    StageChoices,
    ApplicationStatus,
    ApplicationStatusHistory,
    DeskReviewEvaluation,
    ReviewTeam,
    ExternalReviewReport,
)

class WorkflowEngine:
    # State transition definitions:
    # (current_status, target_status): {
    #     'allowed_roles': [...],
    #     'target_stage': StageChoices,
    #     'guard': callable(app) -> (bool, error_msg)
    # }
    
    @staticmethod
    def _guard_submitted(app):
        if not hasattr(app, 'self_study_report'):
            return False, "لا يمكن تسليم الطلب رسمياً قبل إنشاء وحفظ تقرير الدراسة الذاتية (SSR)."
        if app.evidences.count() == 0:
            return False, "يجب رفع وثيقة أو شاهد واحد على الأقل في بنك الأدلة قبل التسليم."
        return True, ""

    @staticmethod
    def _guard_self_study_submitted(app):
        if not hasattr(app, 'self_study_report'):
            return False, "يجب إنشاء وحفظ تقرير الدراسة الذاتية أولاً."
        return True, ""

    @staticmethod
    def _guard_desk_accepted(app):
        latest_desk = app.desk_reviews.order_by('-reviewed_at').first()
        if not latest_desk or not latest_desk.is_completed:
            return False, "يجب إكمال واعتماد استمارة الفحص المكتبي الأولي أولاً."
        if latest_desk.decision != DeskReviewEvaluation.DeskDecision.ACCEPTED:
            return False, "قرار الفحص المكتبي الحالي لا يجيز الانتقال للمرحلة التالية."
        return True, ""

    @staticmethod
    def _guard_panel_assigned(app):
        if not hasattr(app, 'review_team'):
            return False, "يجب إصدار قرار تشكيل لجنة المراجعة والتقييم وتعيين رئيس الفريق أولاً."
        return True, ""

    @staticmethod
    def _guard_final_report_ready(app):
        if not hasattr(app, 'external_report'):
            return False, "يجب حفظ تقرير المراجعة الخارجية أولاً."
        return True, ""

    @staticmethod
    def _guard_decision_issued(app):
        if not hasattr(app, 'council_decision'):
            return False, "لا يمكن إتمام هذه المرحلة قبل تسجيل وتوثيق قرار مجلس الإدارة الرسمي."
        return True, ""

    @staticmethod
    def _guard_dean_signed_if_required(app):
        if app.requires_dean_approval and not app.dean_endorsed:
            return False, "يجب توقيع واعتماد عميد الكلية المعنية أولاً قبل رفع الطلب لرئيس الجامعة."
        return True, ""

    @staticmethod
    def _guard_all_uni_signatures(app):
        if app.requires_dean_approval and not app.dean_endorsed:
            return False, "طلب الاعتماد يفتقر إلى توقيع عميد الكلية المعنية."
        if not app.president_endorsed:
            return False, "طلب الاعتماد يفتقر إلى توقيع واعتماد رئيس الجامعة."
        return True, ""

    @staticmethod
    def _guard_finance_cost_determined(app):
        if not app.finance_cost_determined or not app.cost_amount or app.cost_amount <= 0:
            return False, "لا يمكن الموافقة على الطلب قبل تحديد التكلفة المالية من قِبل مدير عام الشؤون المالية والإدارية."
        return True, ""

    @staticmethod
    def _guard_installment_1_cleared(app):
        if not app.installment_1_cleared:
            return False, "لا يمكن الانتقال قبل سداد الدفعة الأولى (30%) وتأكيد المطابقة وإصدار سند الاستلام الإلكتروني من مدير عام الشؤون المالية."
        return True, ""

    @staticmethod
    def _guard_installment_2_cleared(app):
        if not app.installment_2_cleared:
            return False, "حظر مالي: لا يمكن إعداد خطة الزيارة أو النزول الميداني قبل سداد الدفعة الثانية (40%) وتأكيد المطابقة المالية."
        return True, ""

    @staticmethod
    def _guard_installment_3_cleared(app):
        from apps.operations.fee_service import is_certificate_financially_cleared
        if not is_certificate_financially_cleared(app):
            return False, "حظر مالي صارم: لا يجوز إصدار شهادة الاعتماد الرسمية قبل سداد الدفعة الثالثة والأخيرة (30%) وصدور إشعار براءة الذمة النهائية من مدير عام الشؤون المالية."
        return True, ""

    @staticmethod
    def _guard_agreement_exists(app):
        if not hasattr(app, 'agreement') or not app.agreement:
            return False, "يجب إعداد اتفاقية التقييم والاعتماد أولاً."
        return True, ""

    @staticmethod
    def _guard_agreement_uni_signed(app):
        agr = getattr(app, 'agreement', None)
        if not agr or not agr.president_signed_at:
            return False, "يجب توقيع رئيس الجامعة على اتفاقية التقييم والاعتماد أولاً قبل التوقيع النهائي لرئيس المجلس."
        if not app.installment_1_cleared:
            return False, "حظر مالي (البند 5 من الاتفاقية): يجب سداد الدفعة الأولى (30%) ومطابقتها وإصدار سند الاستلام الإلكتروني من الشؤون المالية عند توقيع الاتفاقية قبل التوقيع النهائي لرئيس المجلس."
        return True, ""

    @staticmethod
    def _guard_dg_app_signed(app):
        if not app.dg_app_approved or not app.dg_app_signed_by_id:
            return False, "لا يمكن التوقيع النهائي لرئيس المجلس على الطلب قبل فحص وموافقة وتوقيع مدير عام الاعتماد والتراخيص أولاً."
        return True, ""

    @staticmethod
    def _guard_agreement_not_expired(app):
        agr = getattr(app, 'agreement', None)
        if agr and agr.is_expired_now:
            return False, (
                f"اتفاقية الدعم الفني للتأهل ({agr.agreement_number}) منتهية الصلاحية وتُعدّ لاغية تلقائياً (ص56) "
                f"لتجاوز تاريخ الانتهاء ({agr.expires_at}). يرجى طلب التمديد (إن لم يُستخدم) أو التقدم بطلب جديد."
            )
        return True, ""

    @staticmethod
    def _guard_preliminary_desk_team_formed(app):
        if not hasattr(app, 'preliminary_desk_team'):
            return False, "يجب تشكيل فريق المراجعة المكتبية الأولية (المرحلة ت) بواسطة رئيس المجلس أولاً."
        return True, ""

    @staticmethod
    def _guard_university_panel_cleared(app):
        prop = app.panel_proposals.order_by('-proposed_at').first()
        if not prop:
            return False, "لا يوجد مقترح فريق مراجعة خارجية معتمد لهذا الطلب."
        if prop.university_response_status == prop.UniversityResponseStatus.NOT_NOTIFIED:
            return False, "حظر إجرائي (دليل 2022 ص58–59): يجب إخطار المؤسسة بأسماء فريق المراجعة الخارجية أولاً ومنحها مهلة الأسبوع (7 أيام) وتوقيع سياسة عدم تضارب المصالح."
        if not prop.is_university_cleared_for_appointment:
            return False, "حظر إجرائي (ص59): بانتظار موافقة المؤسسة وتوقيع سياسة عدم تضارب المصالح أو انقضاء مهلة الـ 7 أيام."
        return True, ""

    @staticmethod
    def _guard_technical_review_joint_minutes_ready(app):
        from .models import TechnicalReportReviewCommittee
        tr = getattr(app, 'technical_report_review', None)
        if not tr or tr.status != TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY:
            return False, (
                "حظر إجرائي (دليل 2022 ص61–62): يجب استكمال تدقيق «لجنة المراجعة الفنية» لتقرير الفصول الأربعة "
                "وإصدار «المحضر المشترك لمناقشة رد الجامعة مع فريق المراجعة الخارجية» قبل رفع الملف الجامع للمرحلة (خ)."
            )
        return True, ""

    @classmethod
    def get_seven_letter_stepper(cls, application):
        """
        يُرجع المخطط الرسمي ذي المراحل السبع بالرموز العربية (أ، ب، ت، ث، ج، ح، خ)
        وفق دليل نظام جودة التعليم العالي (أبريل 2022م — ص56–62) لعرضه في ملف الدورة وشاشات المراحل.
        """
        st = application.status
        stage_status_map = {
            # (أ)
            ApplicationStatus.DRAFT: 1,
            ApplicationStatus.PENDING_DEAN_APPROVAL: 1,
            ApplicationStatus.PENDING_PRESIDENT_APPROVAL: 1,
            ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG: 1,
            ApplicationStatus.PENDING_DG_APPLICATION_REVIEW: 1,
            ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN: 1,
            ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT: 1,
            ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION: 1,
            ApplicationStatus.PENDING_AGREEMENT_PREPARATION: 1,
            ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH: 1,
            ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN: 1,
            ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN: 1,
            ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED: 1,
            # (ب)
            ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION: 2,
            ApplicationStatus.SELF_EVALUATION_IN_PROGRESS: 2,
            ApplicationStatus.SELF_EVALUATION_SUBMITTED: 2,
            ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN: 2,
            ApplicationStatus.INITIAL_READINESS_CHECK: 2,
            ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL: 2,
            ApplicationStatus.READINESS_DEFICIENCY_RETURNED: 2,
            ApplicationStatus.INELIGIBLE_1Y_COOLDOWN: 2,
            # (ت)
            ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION: 3,
            ApplicationStatus.TECHNICAL_DESK_REVIEW: 3,
            ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN: 3,
            ApplicationStatus.PRELIMINARY_REPORT_ISSUED: 3,
            # (ث)
            ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN: 4,
            ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL: 4,
            ApplicationStatus.PANEL_REPLACEMENT_REQUIRED: 4,
            ApplicationStatus.PANEL_PENDING_COI: 4,
            # (ج)
            ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT: 5,
            ApplicationStatus.PENDING_VISIT_PLAN: 5,
            ApplicationStatus.SITE_VISIT_SCHEDULED: 5,
            ApplicationStatus.SITE_VISIT_COMPLETED: 5,
            # (ح)
            ApplicationStatus.DRAFT_REPORT_ISSUED: 6,
            ApplicationStatus.WAITING_INSTITUTION_RESPONSE: 6,
            ApplicationStatus.RESPONSE_SUBMITTED: 6,
            ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING: 6,
            ApplicationStatus.FINAL_REPORT_READY: 6,
            # (خ)
            ApplicationStatus.COMPREHENSIVE_DOSSIER_READY: 7,
            ApplicationStatus.IN_COUNCIL_REVIEW: 7,
            ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT: 7,
            ApplicationStatus.CERTIFICATE_ISSUED: 7,
            ApplicationStatus.FULL_ACCREDITATION: 7,
            ApplicationStatus.CONDITIONAL_ACCREDITATION: 7,
            ApplicationStatus.DENIED: 7,
        }
        active_idx = stage_status_map.get(st, application.current_stage or 1)
        is_terminal_done = st in {
            ApplicationStatus.CERTIFICATE_ISSUED,
            ApplicationStatus.FULL_ACCREDITATION,
            ApplicationStatus.CONDITIONAL_ACCREDITATION,
        }
        pk = application.pk
        defs = [
            (1, 'أ', 'التقدم والتحقق من التأهل واتفاقية الدعم الفني', f'/accreditation/{pk}/phase1/'),
            (2, 'ب', 'الجاهزية للاعتماد: التقييم الذاتي ولجنة التحقق (≤30ي)', f'/accreditation/{pk}/phase2/'),
            (3, 'ت', 'المراجعة المكتبية والتقرير الأولي (فريق رئيس المجلس ≤30ي)', f'/accreditation/{pk}/phase4-5/'),
            (4, 'ث', 'تشكيل فريق المراجعين، إخطار الجامعة (7أ)، الالتزامات الـ8', f'/accreditation/{pk}/phase3/'),
            (5, 'ج', 'الزيارة الميدانية (الدفعة 2، الجدولة ≤3ش، المرافق والمقابلات)', f'/accreditation/{pk}/phase4-5/#siteVisitCard'),
            (6, 'ح', 'التقرير النهائي (4 فصول ≤14ي)، اللجنة الفنية والمحضر المشترك', f'/accreditation/{pk}/phase4-5/#finalReportCard'),
            (7, 'خ', 'الملف الجامع، جلسة القرار، الدفعة 3 (30%)، والشهادة', f'/accreditation/{pk}/phase6/'),
        ]
        result = []
        for idx, letter, title, url in defs:
            if is_terminal_done or idx < active_idx:
                state = 'done'
            elif idx == active_idx:
                state = 'active'
            else:
                state = 'pending'
            result.append({
                'index': idx,
                'letter': letter,
                'code': f'({letter})',
                'title': title,
                'url': url,
                'state': state,
            })
        return result

    @classmethod
    def get_transition_rule(cls, from_status, to_status):
        rules = {
            # =====================================================================
            # PHASE 1: STRICT STAKEHOLDER WORKFLOW (المرحلة الأولى المعتمدة)
            # =====================================================================
            # 1a. Quality Officer -> College Dean (Multi-college universities)
            (ApplicationStatus.DRAFT, ApplicationStatus.PENDING_DEAN_APPROVAL): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'إرسال تقرير طلب الاعتماد إلى عميد الكلية للتوقيع'
            },
            # 1b. Quality Officer -> University President directly (Single-college private universities or university-wide)
            (ApplicationStatus.DRAFT, ApplicationStatus.PENDING_PRESIDENT_APPROVAL): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'إرسال تقرير طلب الاعتماد مباشرة إلى رئيس الجامعة للتوقيع'
            },
            # 2. College Dean signs & forwards -> University President
            (ApplicationStatus.PENDING_DEAN_APPROVAL, ApplicationStatus.PENDING_PRESIDENT_APPROVAL): {
                'allowed_roles': [User.Roles.COLLEGE_DEAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'توقيع عميد الكلية وإرسال تقرير الطلب إلى رئيس الجامعة'
            },
            # =====================================================================
            # NEW ORGANIZED STAGE 1 (رئيس الجامعة -> رئيس المجلس أولاً -> إحالة لمدير عام الاعتماد
            # -> فحص وموافقة وتوقيع مدير عام الاعتماد -> التوقيع النهائي لرئيس المجلس -> الاتفاقية + الدفعة 1 30%)
            # =====================================================================
            (ApplicationStatus.PENDING_PRESIDENT_APPROVAL, ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG): {
                'allowed_roles': [User.Roles.UNIVERSITY_PRESIDENT],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_dean_signed_if_required,
                'label': 'توقيع رئيس الجامعة وإرسال طلب الاعتماد إلى رئيس المجلس أولاً'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG, ApplicationStatus.PENDING_DG_APPLICATION_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_all_uni_signatures,
                'label': 'إحالة رئيس المجلس لطلب الاعتماد إلى مدير عام الاعتماد والتراخيص للفحص والموافقة والتوقيع'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض/إعادة طلب الاعتماد من رئيس المجلس مع توضيح السبب'
            },
            (ApplicationStatus.PENDING_DG_APPLICATION_REVIEW, ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_all_uni_signatures,
                'label': 'فحص وموافقة وتوقيع مدير عام الاعتماد والتراخيص على تقرير الطلب ورفعه للتوقيع النهائي لرئيس المجلس'
            },
            (ApplicationStatus.PENDING_DG_APPLICATION_REVIEW, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض/إعادة طلب الاعتماد من مدير عام الاعتماد والتراخيص للجامعة لاستكمال النواقص'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN, ApplicationStatus.PENDING_AGREEMENT_PREPARATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_dg_app_signed,
                'label': 'التوقيع النهائي لرئيس المجلس على الطلب وتفعيل إعداد اتفاقية الدعم الفني والدفعة الأولى (30%)'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض الطلب وإعادته للجامعة مع الملاحظات'
            },
            # Legacy Phase 1 Transitions (kept for backward compatibility with older records/tests)
            (ApplicationStatus.PENDING_PRESIDENT_APPROVAL, ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT): {
                'allowed_roles': [User.Roles.UNIVERSITY_PRESIDENT],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_dean_signed_if_required,
                'label': 'توقيع رئيس الجامعة ورفع الطلب إلى رئيس المجلس مع إصدار الدفعة الأولى (30%) آلياً'
            },
            (ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT, ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION): {
                'allowed_roles': [User.Roles.DG_FINANCE_ADMIN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_installment_1_cleared,
                'label': 'التحقق المالي وإصدار سند استلام الدفعة الأولى (30%) وتفعيل عرض الطلب على رئيس المجلس'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION, ApplicationStatus.PENDING_AGREEMENT_PREPARATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_installment_1_cleared,
                'label': 'قبول رئيس المجلس المبدئي للطلب وتوقيعه وإحالته إلى مدير عام الاعتماد والترخيص لإعداد الاتفاقية'
            },
            (ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض رئيس المجلس للطلب وإعادته للجامعة مع توضيح السبب والملاحظات'
            },
            (ApplicationStatus.PENDING_AGREEMENT_PREPARATION, ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_agreement_exists,
                'label': 'إعداد اتفاقية التقييم والاعتماد الرسمية وإعادتها إلى رئيس المجلس'
            },
            (ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH, ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_agreement_exists,
                'label': 'إرسال رئيس المجلس لاتفاقية التقييم والاعتماد إلى الجامعة للمراجعة والتوقيع'
            },
            (ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN, ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN): {
                'allowed_roles': [User.Roles.UNIVERSITY_PRESIDENT],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_agreement_exists,
                'label': 'توقيع رئيس الجامعة على اتفاقية التقييم والاعتماد وإعادتها إلى رئيس المجلس'
            },
            (ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN, ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_agreement_uni_signed,
                'label': 'التوقيع النهائي لرئيس المجلس على الاتفاقية وبدء مرحلة إعداد التقييم الذاتي والشواهد'
            },

            # =====================================================================
            # NEW CAQA YEMEN OFFICIAL PHASE 2 (التقييم الذاتي والشواهد والدعم الفني -> رئيس المجلس -> مدير عام الاعتماد)
            # =====================================================================
            (ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.SELF_EVALUATION_IN_PROGRESS): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'بدء إعداد التقييم الذاتي وتجميع وربط الشواهد'
            },
            (ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_self_study_submitted,
                'label': 'تسليم ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس'
            },
            (ApplicationStatus.SELF_EVALUATION_IN_PROGRESS, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_self_study_submitted,
                'label': 'تسليم ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس'
            },
            (ApplicationStatus.READINESS_DEFICIENCY_RETURNED, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_self_study_submitted,
                'label': 'إعادة تسليم ملف التقييم الذاتي والشواهد بعد استكمال النواقص إلى رئيس المجلس'
            },
            (ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN, ApplicationStatus.INITIAL_READINESS_CHECK): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': cls._guard_self_study_submitted,
                'label': 'إحالة رئيس المجلس لملف التقييم الذاتي والشواهد إلى مدير عام الاعتماد والترخيص للفحص الأولي للجاهزية'
            },

            # =====================================================================
            # OFFICIAL 7-LETTER PHASES TRANSITIONS (أ ← ب ← ت ← ث ← ج ← ح ← خ — دليل 2022 ص56–62)
            # =====================================================================
            (ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN, User.Roles.DG_ACCREDITATION, User.Roles.ADMIN],
                'strict_role': False,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'إلغاء تلقائي لاتفاقية الدعم الفني لانتهاء المدة النظامية دون استكمال الإجراءات (ص56)'
            },
            (ApplicationStatus.SELF_EVALUATION_IN_PROGRESS, ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN, User.Roles.DG_ACCREDITATION, User.Roles.ADMIN],
                'strict_role': False,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'إلغاء تلقائي لاتفاقية الدعم الفني لانتهاء المدة النظامية دون تسليم التقييم الذاتي (ص56)'
            },
            # (ب) لجنة التحقق المشكّلة من رئيس المجلس ترفع التوصية إلى رئيس المجلس للاعتماد (ص58 — مفصولة عن مدير عام الاعتماد)
            (ApplicationStatus.INITIAL_READINESS_CHECK, ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL): {
                'allowed_roles': [
                    User.Roles.EXTERNAL_REVIEWER,
                    User.Roles.BOARD_MEMBER,
                    User.Roles.COUNCIL_VICE_CHAIRMAN,
                    User.Roles.DG_QUALITY,
                ],
                'strict_role': False,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'رفع توصية لجنة التحقق من الجاهزية إلى رئيس المجلس للاعتماد (ب — ص58)'
            },
            (ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL, ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'اعتماد رئيس المجلس لتوصية الجاهزية والانتقال لتشكيل فريق المراجعة المكتبية (ب ← ت)'
            },
            (ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL, ApplicationStatus.READINESS_DEFICIENCY_RETURNED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'اعتماد رئيس المجلس لتأجيل السير لاستكمال نواقص الجاهزية (≤ 3 أشهر / ≤ 6 أشهر — ص58)'
            },
            (ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL, ApplicationStatus.INELIGIBLE_1Y_COOLDOWN): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'اعتماد رئيس المجلس لعدم الأهلية حالياً ومنح فرصة عام للتأهيل والدعم الفني (ص58)'
            },
            (ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL, ApplicationStatus.INITIAL_READINESS_CHECK): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إعادة رئيس المجلس لتقرير لجنة التحقق من الجاهزية للاستكمال والمراجعة'
            },
            (ApplicationStatus.INITIAL_READINESS_CHECK, ApplicationStatus.INELIGIBLE_1Y_COOLDOWN): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'قرار عدم أهلية المؤسسة حالياً ومنح فرصة عام للتأهيل وإعادة التقدم لاتفاقية الدعم الفني (ص58)'
            },
            # (ت) رئيس المجلس يشكّل فريق المراجعة المكتبية الأولية (وليس مدير عام الاعتماد) -> الفريق يسلّم التقرير الأولي لرئيس المجلس
            (ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION, ApplicationStatus.TECHNICAL_DESK_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': cls._guard_preliminary_desk_team_formed,
                'label': 'تشكيل رئيس المجلس لفريق المراجعة المكتبية الأولية ومنسق المجلس لبدء الفحص (ت — ≤ 30 يوماً)'
            },
            (ApplicationStatus.TECHNICAL_DESK_REVIEW, ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER, User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_VICE_CHAIRMAN, User.Roles.DG_QUALITY],
                'strict_role': False,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'تسليم فريق المراجعة المكتبية للتقرير الأولي مباشرة إلى رئيس المجلس (ت — ص58)'
            },
            # (ت — إرجاع) إرجاع التقرير الأولي من رئيس المجلس لفريق المراجعة الأولية لاستكمال الملاحظات
            (ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN, ApplicationStatus.TECHNICAL_DESK_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرجاع التقرير الأولي من رئيس المجلس لفريق المراجعة المكتبية الأولية لاستكمال الملاحظات (ت)'
            },
            # (ت ← ث) بعد استلام التقرير الأولي، مدير عام الاعتماد يرفع مقترح فريق المراجعين الخارجيين
            (ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN, ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_4,
                'guard': None,
                'label': 'رفع مقترح تشكيل فريق المراجعين الخارجيين مشفوعاً بتقرير مضمون الملفات إلى رئيس المجلس (ث — ص58)'
            },
            # (ث ← ج) بعد إخطار الجامعة وتوقيع COI والالتزامات الـ 8 -> بدء المرحلة (ج) الدفعة الثانية والزيارة الميدانية
            (ApplicationStatus.PANEL_PENDING_COI, ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': cls._guard_panel_assigned,
                'label': 'اكتمال إقرارات النزاهة والالتزامات الـ 8 وإصدار الدفعة الثانية (40%) لبدء المرحلة (ج)'
            },
            # (ج ← ح) تسليم التقرير النهائي ذي الفصول الـ 4 لرئيس المجلس خلال 14 يوماً -> اللجنة الفنية ورد الجامعة والمحضر المشترك -> (خ)
            (ApplicationStatus.SITE_VISIT_COMPLETED, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'تسليم التقرير النهائي ذي الفصول الأربعة مباشرة لرئيس المجلس خلال 14 يوماً (ح — ص61–62)'
            },
            (ApplicationStatus.WAITING_INSTITUTION_RESPONSE, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'تسليم التقرير النهائي ذي الفصول الأربعة لرئيس المجلس وإحالته للجنة المراجعة الفنية الإلزامية (ح — ص61–62)'
            },
            (ApplicationStatus.RESPONSE_SUBMITTED, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'تسليم التقرير النهائي ذي الفصول الأربعة لرئيس المجلس وإحالته للجنة المراجعة الفنية الإلزامية (ح — ص61–62)'
            },
            (ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING, ApplicationStatus.FINAL_REPORT_READY): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN, User.Roles.COUNCIL_VICE_CHAIRMAN, User.Roles.BOARD_MEMBER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_technical_review_joint_minutes_ready,
                'label': 'اعتماد تقرير اللجنة الفنية والمحضر المشترك لمناقشة رد الجامعة وفتح الملف الجامع (ح ← خ)'
            },

            # =====================================================================
            # NEW CAQA YEMEN OFFICIAL PHASE 3 (فحص الجاهزية -> مقترح الفريق -> تصويت المجلس -> إقرار النزاهة -> إطلاق الملفات)
            # =====================================================================
            (ApplicationStatus.INITIAL_READINESS_CHECK, ApplicationStatus.READINESS_DEFICIENCY_RETURNED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إعادة ملف التقييم الذاتي والشواهد للجامعة لاستكمال نواقص الفحص الأولي للجاهزية'
            },
            (ApplicationStatus.INITIAL_READINESS_CHECK, ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'رفع مقترح تشكيل فريق التقييم الخارجي إلى رئيس المجلس'
            },
            (ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN, ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إدراج مقترح فريق التقييم الخارجي للتصويت في جلسة مجلس الإدارة'
            },
            (ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN, ApplicationStatus.PANEL_REPLACEMENT_REQUIRED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرجاع مقترح فريق التقييم الخارجي من رئيس المجلس إلى مدير عام الاعتماد للتعديل/الاستبدال قبل الجلسة'
            },
            (ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL, ApplicationStatus.PANEL_REPLACEMENT_REQUIRED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'نتيجة تصويت المجلس: رفض عضو/أعضاء ومطلوب استبدالهم من مدير عام الاعتماد والترخيص'
            },
            (ApplicationStatus.PANEL_REPLACEMENT_REQUIRED, ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'رفع اسم البديل/البدلاء إلى رئيس المجلس للاعتماد (بجلسة أو بالتمرير)'
            },
            (ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL, ApplicationStatus.PANEL_PENDING_COI): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'اعتماد مجلس الإدارة النهائي لفريق التقييم الخارجي وفتح مرحلة التكليف وإقرار النزاهة'
            },
            (ApplicationStatus.PANEL_PENDING_COI, ApplicationStatus.PANEL_REPLACEMENT_REQUIRED): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER, User.Roles.DG_ACCREDITATION],
                'strict_role': False,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'اعتذار عضو لوجود تعارض مصالح - مطلوب استبداله واعتماد البديل'
            },
            (ApplicationStatus.PANEL_PENDING_COI, ApplicationStatus.TECHNICAL_DESK_REVIEW): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_4,
                'guard': cls._guard_panel_assigned,
                'label': 'اكتمال إقرارات النزاهة وإرسال ملفات التقييم الذاتي والشواهد لفريق التقييم الخارجي لبدء المراجعة المكتبية'
            },

            # =====================================================================
            # NEW CAQA YEMEN OFFICIAL PHASES 4 & 5 (المراجعة المكتبية -> الدفعة 2 (40%) -> الزيارة الميدانية -> حق الرد -> التقرير النهائي)
            # =====================================================================
            (ApplicationStatus.TECHNICAL_DESK_REVIEW, ApplicationStatus.PRELIMINARY_REPORT_ISSUED): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_4,
                'guard': None,
                'label': 'إصدار التقرير الأولي للمراجعة المكتبية الفنية وإرسال ملاحظات الفريق للجامعة'
            },
            (ApplicationStatus.PRELIMINARY_REPORT_ISSUED, ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION, User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إغلاق مهلة استكمال الجامعة وإصدار مطالبة الدفعة الثانية (40%) آلياً قبل الزيارة الميدانية'
            },
            (ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT, ApplicationStatus.PENDING_VISIT_PLAN): {
                'allowed_roles': [User.Roles.DG_FINANCE_ADMIN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': cls._guard_installment_2_cleared,
                'label': 'التحقق المالي من سداد الدفعة الثانية (40%) وإصدار السند المالي وإتاحة خطة الزيارة الميدانية'
            },
            (ApplicationStatus.PENDING_VISIT_PLAN, ApplicationStatus.SITE_VISIT_SCHEDULED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': cls._guard_installment_2_cleared,
                'label': 'إعداد خطة الزيارة الميدانية وإرسالها إلى فريق التقييم الخارجي والجامعة'
            },
            (ApplicationStatus.SITE_VISIT_SCHEDULED, ApplicationStatus.SITE_VISIT_COMPLETED): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER, User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'اكتمال تنفيذ الزيارة الميدانية (اللقاء التحضيري، المعاينة، المقابلات، واللقاء الختامي)'
            },
            (ApplicationStatus.SITE_VISIT_COMPLETED, ApplicationStatus.WAITING_INSTITUTION_RESPONSE): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إصدار مسودة تقرير الزيارة الميدانية وإرسالها للجامعة لممارسة حق الرد الميداني'
            },
            (ApplicationStatus.WAITING_INSTITUTION_RESPONSE, ApplicationStatus.RESPONSE_SUBMITTED): {
                'allowed_roles': [User.Roles.UNIVERSITY_PRESIDENT, User.Roles.INSTITUTION_OFFICER, User.Roles.COLLEGE_QUALITY_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'تقديم رد وتوضيحات الجامعة على مسودة تقرير الزيارة الميدانية (حق الرد)'
            },
            (ApplicationStatus.RESPONSE_SUBMITTED, ApplicationStatus.FINAL_REPORT_READY): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إصدار التقرير النهائي للزيارة الميدانية وإرساله إلى مدير عام الاعتماد والترخيص'
            },
            (ApplicationStatus.WAITING_INSTITUTION_RESPONSE, ApplicationStatus.FINAL_REPORT_READY): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إصدار التقرير النهائي للزيارة الميدانية بعد انتهاء مهلة حق الرد وإرساله لمدير عام الاعتماد'
            },

            # =====================================================================
            # NEW CAQA YEMEN OFFICIAL PHASE 6 (الملف الجامع -> جلسة القرار النهائي -> الدفعة 3 (30%) وبراءة الذمة -> الشهادة والسجل الوطني)
            # =====================================================================
            (ApplicationStatus.FINAL_REPORT_READY, ApplicationStatus.COMPREHENSIVE_DOSSIER_READY): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'تجميع الملف الجامع (6 مكونات) من مدير عام الاعتماد والترخيص وإرساله إلى رئيس المجلس'
            },
            (ApplicationStatus.COMPREHENSIVE_DOSSIER_READY, ApplicationStatus.IN_COUNCIL_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'إدراج الملف الجامع في جدول أعمال جلسة القرار النهائي بمجلس الإدارة ودعوة الأعضاء'
            },
            (ApplicationStatus.IN_COUNCIL_REVIEW, ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_decision_issued,
                'label': 'صدور قرار مجلس الإدارة بمنح الاعتماد وإصدار مطالبة الدفعة الثالثة (30%) آلياً قبل إصدار الشهادة'
            },
            (ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT, ApplicationStatus.FULL_ACCREDITATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_installment_3_cleared,
                'label': 'استيفاء الدفعة الثالثة وبراءة الذمة النهائية وإصدار شهادة الاعتماد الكامل ونشرها بالسجل الوطني'
            },
            (ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT, ApplicationStatus.CONDITIONAL_ACCREDITATION): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_installment_3_cleared,
                'label': 'استيفاء الدفعة الثالثة وبراءة الذمة النهائية وإصدار شهادة الاعتماد المشروط ونشرها بالسجل الوطني'
            },
            (ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT, ApplicationStatus.CERTIFICATE_ISSUED): {
                'allowed_roles': [User.Roles.COUNCIL_CHAIRMAN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_installment_3_cleared,
                'label': 'استيفاء الدفعة الثالثة وبراءة الذمة النهائية وإصدار الشهادة الرسمية'
            },

            # 3. University President signs & officially submits (Legacy fallback kept for historical compatibility)
            (ApplicationStatus.PENDING_PRESIDENT_APPROVAL, ApplicationStatus.PENDING_REVIEW): {
                'allowed_roles': [User.Roles.UNIVERSITY_PRESIDENT],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_dean_signed_if_required,
                'label': 'توقيع رئيس الجامعة والإرسال الرسمي إلى مدير عام الاعتماد والتراخيص'
            },
            # 4. DG Accreditation verifies signatures & completeness -> refers to DG Finance & Admin
            (ApplicationStatus.PENDING_REVIEW, ApplicationStatus.PENDING_FINANCE_ESTIMATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_all_uni_signatures,
                'label': 'تحقق مدير عام الاعتماد وإحالة تقرير الطلب إلى مدير عام الشؤون المالية والإدارية لتحديد التكلفة'
            },
            # 5. DG Finance determines cost -> sends back to DG Accreditation
            (ApplicationStatus.PENDING_FINANCE_ESTIMATION, ApplicationStatus.PENDING_DG_FINAL_DECISION): {
                'allowed_roles': [User.Roles.DG_FINANCE_ADMIN],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_finance_cost_determined,
                'label': 'تحديد التكلفة المالية وإعادة تقرير الطلب إلى مدير عام الاعتماد والتراخيص'
            },
            # 6a. DG Accreditation approves (after Finance cost determination) -> notifies President + Dean + Quality Officer
            (ApplicationStatus.PENDING_DG_FINAL_DECISION, ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': cls._guard_finance_cost_determined,
                'label': 'موافقة مدير عام الاعتماد والتراخيص على الطلب مع التكلفة وإرساله للجامعة'
            },
            # 6b. DG Accreditation rejects (with Rejection Report) -> notifies President + Dean + Quality Officer
            (ApplicationStatus.PENDING_DG_FINAL_DECISION, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض طلب الاعتماد مع تقرير أسباب الرفض من مدير عام الاعتماد والتراخيص'
            },
            (ApplicationStatus.PENDING_REVIEW, ApplicationStatus.REJECTED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'رفض طلب الاعتماد لعدم الاستيفاء مع تقرير أسباب الرفض من مدير عام الاعتماد والتراخيص'
            },
            # Resubmission after Phase 1 rejection (Quality Officer restarts Phase 1)
            (ApplicationStatus.REJECTED, ApplicationStatus.PENDING_DEAN_APPROVAL): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'تعديل وإعادة إرسال الطلب إلى عميد الكلية'
            },
            (ApplicationStatus.REJECTED, ApplicationStatus.PENDING_PRESIDENT_APPROVAL): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'تعديل وإعادة إرسال الطلب إلى رئيس الجامعة'
            },
            (ApplicationStatus.REJECTED, ApplicationStatus.DRAFT): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_1,
                'guard': None,
                'label': 'إعادة فتح الطلب للتعديل كمسودة'
            },
            # =====================================================================
            # PHASE 2: STRICT EVALUATION CYCLE WORKFLOW (المرحلة الثانية المعتمدة)
            # =====================================================================
            (ApplicationStatus.SELF_EVALUATION_IN_PROGRESS, ApplicationStatus.SELF_EVALUATION_SUBMITTED): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_self_study_submitted,
                'label': 'إرسال التقييم الذاتي والأدلة والشواهد إلى مدير عام الاعتماد وسكرتارية الأمانة'
            },
            (ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.SELF_EVALUATION_SUBMITTED): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_self_study_submitted,
                'label': 'إرسال التقييم الذاتي والأدلة والشواهد إلى مدير عام الاعتماد وسكرتارية الأمانة'
            },
            (ApplicationStatus.SELF_EVALUATION_SUBMITTED, ApplicationStatus.DESK_UNDER_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_SECRETARY],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'بدء إجراءات الفحص المكتبي بواسطة سكرتارية الأمانة'
            },
            (ApplicationStatus.DESK_UNDER_REVIEW, ApplicationStatus.DESK_DEFICIENCY): {
                'allowed_roles': [User.Roles.COUNCIL_SECRETARY],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إشعار المؤسسة بوجود نواقص في الفحص المكتبي'
            },
            (ApplicationStatus.DESK_DEFICIENCY, ApplicationStatus.SELF_EVALUATION_SUBMITTED): {
                'allowed_roles': [User.Roles.COLLEGE_QUALITY_OFFICER, User.Roles.INSTITUTION_OFFICER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إعادة إرسال التقييم الذاتي والشواهد بعد استكمال النواقص'
            },
            (ApplicationStatus.DESK_UNDER_REVIEW, ApplicationStatus.DESK_ACCEPTED): {
                'allowed_roles': [User.Roles.COUNCIL_SECRETARY],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_desk_accepted,
                'label': 'اعتماد الفحص المكتبي من سكرتارية الأمانة'
            },
            # DG Accreditation sends App Report + SSR + Evidences -> DG Evaluation (2 separate notifications)
            (ApplicationStatus.SELF_EVALUATION_SUBMITTED, ApplicationStatus.REFERRED_TO_EVALUATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرسال تقرير الطلب والتقييم الذاتي والشواهد إلى مدير عام التقييم والمراجعة الخارجية'
            },
            (ApplicationStatus.DESK_UNDER_REVIEW, ApplicationStatus.REFERRED_TO_EVALUATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرسال تقرير الطلب والتقييم الذاتي والشواهد إلى مدير عام التقييم والمراجعة الخارجية'
            },
            (ApplicationStatus.DESK_ACCEPTED, ApplicationStatus.REFERRED_TO_EVALUATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرسال تقرير الطلب والتقييم الذاتي والشواهد إلى مدير عام التقييم والمراجعة الخارجية'
            },
            (ApplicationStatus.FINANCIAL_CLEARED, ApplicationStatus.REFERRED_TO_EVALUATION): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'إرسال تقرير الطلب والتقييم الذاتي والشواهد إلى مدير عام التقييم والمراجعة الخارجية'
            },
            # DG Evaluation ONLY selects Chairperson & Team Members
            (ApplicationStatus.REFERRED_TO_EVALUATION, ApplicationStatus.PANEL_ASSIGNED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': cls._guard_panel_assigned,
                'label': 'اختيار وتكليف رئيس وأعضاء فريق التقييم الخارجي'
            },
            (ApplicationStatus.DESK_ACCEPTED, ApplicationStatus.PANEL_ASSIGNED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': cls._guard_panel_assigned,
                'label': 'اختيار وتكليف رئيس وأعضاء فريق التقييم الخارجي'
            },
            (ApplicationStatus.FINANCIAL_CLEARED, ApplicationStatus.PANEL_ASSIGNED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_3,
                'guard': cls._guard_panel_assigned,
                'label': 'اختيار وتكليف رئيس وأعضاء فريق التقييم الخارجي'
            },
            # DG Evaluation ONLY creates Visit Plan & dispatches Visit Plan + SSR & Evidences to Team
            (ApplicationStatus.PANEL_ASSIGNED, ApplicationStatus.SITE_VISIT_SCHEDULED): {
                'allowed_roles': [User.Roles.DG_ACCREDITATION],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_4,
                'guard': None,
                'label': 'اعتماد خطة الزيارة وإرسالها مع التقييم الذاتي والشواهد لفريق التقييم الخارجي'
            },
            # Final External Evaluation Report submitted by Chairperson to DG Evaluation
            (ApplicationStatus.SITE_VISIT_SCHEDULED, ApplicationStatus.FINAL_REPORT_READY): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إرسال التقرير النهائي للتقييم الخارجي إلى مدير عام التقييم والمراجعة الخارجية'
            },
            (ApplicationStatus.SITE_VISIT_COMPLETED, ApplicationStatus.FINAL_REPORT_READY): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER],
                'strict_role': True,
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إرسال التقرير النهائي للتقييم الخارجي إلى مدير عام التقييم والمراجعة الخارجية'
            },

            # Legacy & Direct Transitions (Preserved for backwards compatibility)
            (ApplicationStatus.DRAFT, ApplicationStatus.SUBMITTED): {
                'allowed_roles': [User.Roles.INSTITUTION_OFFICER, User.Roles.COLLEGE_QUALITY_OFFICER],
                'target_stage': StageChoices.STAGE_2,
                'guard': cls._guard_submitted,
                'label': 'تسليم التقرير رسمياً للأمانة الفنية'
            },
            (ApplicationStatus.SUBMITTED, ApplicationStatus.DESK_UNDER_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_SECRETARY],
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'بدء إجراءات الفحص المكتبي'
            },
            (ApplicationStatus.DESK_DEFICIENCY, ApplicationStatus.SUBMITTED): {
                'allowed_roles': [User.Roles.INSTITUTION_OFFICER, User.Roles.COLLEGE_QUALITY_OFFICER],
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إعادة إرسال الملف بعد استكمال النواقص'
            },
            (ApplicationStatus.DESK_DEFICIENCY, ApplicationStatus.DESK_UNDER_REVIEW): {
                'allowed_roles': [User.Roles.COUNCIL_SECRETARY],
                'target_stage': StageChoices.STAGE_2,
                'guard': None,
                'label': 'إعادة فحص الملف مكتبياً بعد استكمال النواقص'
            },
            (ApplicationStatus.DESK_ACCEPTED, ApplicationStatus.FINANCIAL_CLEARED): {
                'allowed_roles': [User.Roles.DG_FINANCE_ADMIN],
                'target_stage': StageChoices.STAGE_3,
                'guard': None,
                'label': 'تأكيد السداد وإصدار سند الإبراء المالي للطلب'
            },
            (ApplicationStatus.SITE_VISIT_COMPLETED, ApplicationStatus.DRAFT_REPORT_ISSUED): {
                'allowed_roles': [User.Roles.EXTERNAL_REVIEWER, User.Roles.ADMIN],
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إصدار مسودة تقرير المراجعة الخارجية'
            },
            (ApplicationStatus.DRAFT_REPORT_ISSUED, ApplicationStatus.WAITING_INSTITUTION_RESPONSE): {
                'allowed_roles': [
                    User.Roles.EXTERNAL_REVIEWER,
                    User.Roles.DG_ACCREDITATION,
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.COUNCIL_SECRETARY,
                    User.Roles.ADMIN
                ],
                'target_stage': StageChoices.STAGE_5,
                'guard': None,
                'label': 'إرسال المسودة للمؤسسة لممارسة حق الرد'
            },
            (ApplicationStatus.FINAL_REPORT_READY, ApplicationStatus.IN_COUNCIL_REVIEW): {
                'allowed_roles': [
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.DG_ACCREDITATION,
                    User.Roles.COUNCIL_CHAIRMAN,
                    User.Roles.COUNCIL_VICE_CHAIRMAN,
                    User.Roles.BOARD_MEMBER,
                    User.Roles.COUNCIL_SECRETARY,
                    User.Roles.ADMIN
                ],
                'target_stage': StageChoices.STAGE_6,
                'guard': None,
                'label': 'إدراج الملف في جلسة مداولات المجلس'
            },
            (ApplicationStatus.IN_COUNCIL_REVIEW, ApplicationStatus.FULL_ACCREDITATION): {
                'allowed_roles': [
                    User.Roles.COUNCIL_CHAIRMAN,
                    User.Roles.COUNCIL_VICE_CHAIRMAN,
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.COUNCIL_SECRETARY,
                    User.Roles.ADMIN
                ],
                'target_stage': StageChoices.STAGE_7,
                'guard': cls._guard_decision_issued,
                'label': 'منح الاعتماد الأكاديمي الكامل (5 سنوات)'
            },
            (ApplicationStatus.IN_COUNCIL_REVIEW, ApplicationStatus.CONDITIONAL_ACCREDITATION): {
                'allowed_roles': [
                    User.Roles.COUNCIL_CHAIRMAN,
                    User.Roles.COUNCIL_VICE_CHAIRMAN,
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.COUNCIL_SECRETARY,
                    User.Roles.ADMIN
                ],
                'target_stage': StageChoices.STAGE_7,
                'guard': cls._guard_decision_issued,
                'label': 'منح الاعتماد المشروط مع خطة تصحيحية'
            },
            (ApplicationStatus.IN_COUNCIL_REVIEW, ApplicationStatus.DENIED): {
                'allowed_roles': [
                    User.Roles.COUNCIL_CHAIRMAN,
                    User.Roles.COUNCIL_VICE_CHAIRMAN,
                    User.Roles.COUNCIL_SECRETARY_GENERAL,
                    User.Roles.COUNCIL_SECRETARY,
                    User.Roles.ADMIN
                ],
                'target_stage': StageChoices.STAGE_6,
                'guard': cls._guard_decision_issued,
                'label': 'تأجيل أو رفض منح الاعتماد'
            },
        }
        return rules.get((from_status, to_status))

    @classmethod
    def can_transition(cls, application, target_status, user):
        """
        Validates whether user is allowed to transition application to target_status.
        Returns: (is_allowed: bool, reason: str)
        """
        if not user or not user.is_authenticated:
            return False, "يجب تسجيل الدخول أولاً لتنفيذ هذه العملية."

        # If user is university/college stakeholder, check strict institution & college isolation
        if user.role in [
            User.Roles.INSTITUTION_OFFICER,
            User.Roles.UNIVERSITY_PRESIDENT,
            User.Roles.COLLEGE_DEAN,
            User.Roles.COLLEGE_QUALITY_OFFICER,
        ]:
            if application.institution_id != user.institution_id:
                return False, "غير مصرح لك: هذا الطلب يتبع مؤسسة تعليمية أخرى."
            if user.role in [User.Roles.COLLEGE_DEAN, User.Roles.COLLEGE_QUALITY_OFFICER]:
                eff_college = application.effective_college
                if eff_college and user.college_id and eff_college.id != user.college_id:
                    # Also allow if user is explicitly designated as dean_user or quality_officer_user of that college
                    is_designated = (
                        (user.role == User.Roles.COLLEGE_DEAN and eff_college.dean_user_id == user.id) or
                        (user.role == User.Roles.COLLEGE_QUALITY_OFFICER and eff_college.quality_officer_user_id == user.id)
                    )
                    if not is_designated:
                        return False, "غير مصرح لك: هذا الطلب يتبع كلية أخرى داخل الجامعة."

        # If user is EXTERNAL_REVIEWER, check if assigned to this panel, Stage (ب) Readiness Committee, OR Stage (ت) Preliminary Desk Review Team
        if user.role == User.Roles.EXTERNAL_REVIEWER and not user.is_staff:
            has_membership = hasattr(application, 'review_team') and application.review_team.members.filter(user=user).exists()
            is_chair = hasattr(application, 'review_team') and application.review_team.chairperson_id == user.id
            readiness_comm = getattr(application, 'readiness_verification_committee', None)
            is_readiness_member = bool(readiness_comm and readiness_comm.is_member(user))
            prelim_team = getattr(application, 'preliminary_desk_team', None)
            is_prelim_member = bool(prelim_team and prelim_team.is_member(user))
            if not (has_membership or is_chair or is_readiness_member or is_prelim_member):
                return False, "غير مصرح لك: لست عضواً في لجنة التحقق من الجاهزية أو فريق المراجعة الأولية أو فريق المحكمين المكلف بهذا الطلب."

        rule = cls.get_transition_rule(application.status, target_status)
        if not rule:
            return False, f"الانتقال الإجرائي من حالة ({application.get_status_display()}) إلى ({target_status}) غير مسموح به في دورة العمل."

        # Check role permission (strict_role enforces exact role match without superuser bypass)
        is_strict = rule.get('strict_role', False)
        if is_strict:
            if user.role not in rule['allowed_roles']:
                return False, "ليس لديك الصلاحية الإدارية المخولة لتنفيذ هذه الخطوة؛ هذه العملية مخصصة حصراً للجهة المستهدفة في المرحلة الأولى."
        else:
            if user.role not in rule['allowed_roles'] and not user.is_superuser:
                req_perm = rule.get('required_permission')
                if not (req_perm and (user.has_perm_code(req_perm) or user.has_permission(req_perm, resource=application))):
                    return False, "ليس لديك الصلاحية الإدارية المخولة لتنفيذ هذا الانتقال."

        # Execute guard check if present
        if rule['guard']:
            valid, err = rule['guard'](application)
            if not valid:
                return False, err

        return True, ""

    @classmethod
    def execute_transition(cls, application, target_status, user, reason="", request=None):
        """
        Executes and records the state transition in database with full audit trail.
        """
        can_move, error_msg = cls.can_transition(application, target_status, user)
        if not can_move:
            raise ValidationError(error_msg)

        rule = cls.get_transition_rule(application.status, target_status)
        old_status = application.status
        old_stage = application.current_stage
        new_stage = rule['target_stage']

        # Update application model
        application.status = target_status
        application.current_stage = new_stage
        if target_status == ApplicationStatus.SUBMITTED and not application.submission_date:
            application.submission_date = timezone.now()
        application.save()

        # Record history entry
        ApplicationStatusHistory.objects.create(
            application=application,
            from_stage=old_stage,
            to_stage=new_stage,
            from_status=old_status,
            to_status=target_status,
            changed_by=user,
            reason=reason or rule.get('label', '')
        )

        # Record system audit log
        record_audit_log(
            user=user,
            action='WORKFLOW_TRANSITION',
            target_model='AccreditationApplication',
            target_id=application.pk,
            details=f"الانتقال من [{old_status} - مرحلة {old_stage}] إلى [{target_status} - مرحلة {new_stage}]. السبب: {reason}",
            request=request
        )

        # Record Central Sovereign Transaction movement
        try:
            from apps.decisions.models import SovereignTransaction
            SovereignTransaction.record_lifecycle_movement(
                transaction_type=SovereignTransaction.TransactionType.OFFICIAL_MEMO,
                subject=f"{rule.get('label', 'انتقال حالة الطلب')} - ({application.application_number})",
                description=f"الانتقال من [{old_status}] إلى [{target_status}]. البيان: {reason or rule.get('label', '')}",
                sender=user,
                sending_authority=application.institution.name if getattr(user, 'is_institution_rep', False) else 'الأمانة العامة لمجلس الاعتماد',
                receiving_authority='مجلس الاعتماد الأكاديمي' if getattr(user, 'is_institution_rep', False) else application.institution.name,
                status=SovereignTransaction.TransactionStatus.COMPLETED,
                action_reason=reason or rule.get('label', ''),
                from_status=old_status,
                application=application,
                prefix='WFL',
            )
        except Exception:
            pass

        return True, f"تم بنجاح تغيير حالة الطلب إلى ({application.get_status_display()})."
