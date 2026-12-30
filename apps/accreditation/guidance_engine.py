from apps.accounts.models import User
from apps.accreditation.models import StageChoices, ApplicationStatus

QUALITY_OFFICER_ROLES = (User.Roles.INSTITUTION_OFFICER, User.Roles.COLLEGE_QUALITY_OFFICER)


def get_contextual_guidance(user, application):
    """
    Contextual Action Engine for CAQA Yemen.
    Strictly aligned 1-to-1 with StageChoices (1..7) and ApplicationStatus:
      - STAGE_1: التهيئة وطلب الاعتماد والدراسة الذاتية ورفع الشواهد
      - STAGE_2: الفحص المكتبي الأولي واستيفاء الشروط
      - STAGE_3: تشكيل لجان المراجعة والتقييم الخارجي وإقرار النزاهة
      - STAGE_4: الزيارة الميدانية والمعاينة الواقعية
      - STAGE_5: مسودة التقرير، حق الرد، والتقرير النهائي
      - STAGE_6: مداولات المجلس وقرار الاعتماد والشهادة
      - STAGE_7: المتابعة السنوية الدورية ودورة التحسين المستمر (6 مراحل)
    """
    if not user or not application:
        return None

    role = getattr(user, 'role', '')
    stage = application.current_stage
    status = application.status

    role_label = user.get_role_display() if hasattr(user, 'get_role_display') else 'مستخدم النظام'
    stage_label = application.get_current_stage_display()

    guidance = {
        'role_title': role_label,
        'role_code': role,
        'current_stage_title': stage_label,
        'stage_number': 1,
        'is_my_turn': False,
        'urgency_level': 'INFORMATIONAL',
        'headline': '',
        'tasks': [],
        'improvement_tip': '',
        'legal_reference': 'القرار الجمهوري رقم (210) لسنة 2009 ولائحته التنفيذية',
        'primary_btn': None,
    }

    stage_map = {
        StageChoices.STAGE_1: 1,
        StageChoices.STAGE_2: 2,
        StageChoices.STAGE_3: 3,
        StageChoices.STAGE_4: 4,
        StageChoices.STAGE_5: 5,
        StageChoices.STAGE_6: 6,
        StageChoices.STAGE_7: 7,
    }
    guidance['stage_number'] = stage_map.get(stage, 1)

    is_qo = role in QUALITY_OFFICER_ROLES
    review_team = getattr(application, 'review_team', None)
    readiness_comm = getattr(application, 'readiness_verification_committee', None)
    prelim_team = getattr(application, 'preliminary_desk_team', None)
    desk_report = getattr(application, 'reviewer_desk_report', None)
    tech_comm = getattr(application, 'technical_report_review', None)
    is_chair = bool(review_team and review_team.chairperson_id == getattr(user, 'id', None))
    is_readiness_member = bool(
        readiness_comm
        and readiness_comm.is_member(user)
        and role != User.Roles.DG_ACCREDITATION
    )
    is_prelim_member = bool(prelim_team and prelim_team.is_member(user))
    is_prelim_chair = bool(prelim_team and prelim_team.chair_user_id == getattr(user, 'id', None))
    is_tech_comm_member = bool(
        tech_comm and (
            tech_comm.chair_member_id == getattr(user, 'id', None)
            or tech_comm.committee_members.filter(pk=getattr(user, 'id', None)).exists()
        )
    )
    coi_clean = application.coi_declarations.filter(reviewer=user, is_conflict_acknowledged=False).exists()
    dossier_dispatched = bool(review_team and review_team.dossier_dispatched_to_team)
    prelim_chairman_accepted = bool(desk_report and desk_report.chairman_reviewed_at)

    # =========================================================================
    # التوجيه الذكي الموحّد لحالات دورة الاعتماد الرسمية (المراحل السبع أ–خ — دليل 2022م)
    # =========================================================================
    pk = application.pk
    is_uni_rep = is_qo or role == User.Roles.UNIVERSITY_PRESIDENT
    is_board_voter = role in (
        User.Roles.COUNCIL_CHAIRMAN,
        User.Roles.COUNCIL_VICE_CHAIRMAN,
        User.Roles.BOARD_MEMBER,
    )

    rebuilt_guidance_map = {
        ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): الدفعة الأولى (30%)',
            'actors': [
                (is_uni_rep, 'المرحلة (أ) — مطلوب من الجامعة: سداد الدفعة الأولى الآلية (30%) ورفع سند التوريد البنكي', 'رفع سند سداد الدفعة الأولى (30%)', 'btn-primary'),
                (role == User.Roles.DG_FINANCE_ADMIN, 'المرحلة (أ) — مطلوب من الشؤون المالية: مطابقة سند الدفعة الأولى (30%) وإصدار سند الاستلام الإلكتروني', 'التحقق المالي وإصدار سند الاستلام', 'btn-success'),
            ],
            'info': 'المرحلة (أ): بانتظار سداد الدفعة الأولى الآلية (30%) ومطابقتها مالياً لعرض الطلب على رئيس المجلس.',
        },
        ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): قرار رئيس المجلس المبدئي',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (أ) — مطلوب قرار رئيس المجلس المبدئي: التحقق من متطلبات التأهل والقبول وإحالته لمدير عام الاعتماد لإعداد الاتفاقية', 'اتخاذ القرار المبدئي (المرحلة أ)', 'btn-primary'),
            ],
            'info': 'تم استيفاء الدفعة الأولى (30%) مالياً والطلب معروض على رئيس المجلس لاتخاذ القرار المبدئي.',
        },
        ApplicationStatus.PENDING_AGREEMENT_PREPARATION: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): إعداد اتفاقية الدعم الفني والتأهل',
            'actors': [
                (role == User.Roles.DG_ACCREDITATION, 'المرحلة (أ) — مطلوب من مدير عام الاعتماد والترخيص: إعداد اتفاقية الدعم الفني والتأهل (6–9 أشهر) وإعادتها لرئيس المجلس', 'إعداد اتفاقية التقييم والاعتماد', 'btn-primary'),
            ],
            'info': 'وافق رئيس المجلس مبدئياً وأحال الطلب لمدير عام الاعتماد والترخيص لإعداد اتفاقية الدعم الفني والتأهل (6–9 أشهر).',
        },
        ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): إرسال الاتفاقية للجامعة',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (أ) — مطلوب من رئيس المجلس: مراجعة الاتفاقية وإرسالها للجامعة للتدقيق وتوقيع رئيس الجامعة', 'إرسال الاتفاقية للجامعة', 'btn-primary'),
            ],
            'info': 'أعدّ مدير عام الاعتماد الاتفاقية وهي بانتظار إرسالها من رئيس المجلس إلى الجامعة.',
        },
        ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): مراجعة وتوقيع الاتفاقية',
            'actors': [
                (role == User.Roles.UNIVERSITY_PRESIDENT, 'المرحلة (أ) — مطلوب من رئيس الجامعة: توقيع اتفاقية التقييم والاعتماد وإعادتها لرئيس المجلس', 'توقيع اتفاقية الاعتماد الآن', 'btn-success'),
                (is_qo, 'المرحلة (أ) — مطلوب من مسؤول الجودة: مراجعة وتدقيق بنود الاتفاقية وإشعار رئيس الجامعة بالتوقيع', 'تدقيق الاتفاقية وتسجيل الملاحظات', 'btn-outline-primary'),
            ],
            'info': 'الاتفاقية لدى الجامعة للتدقيق وتوقيع رئيس الجامعة وإعادتها لرئيس المجلس.',
        },
        ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'فتح المرحلة (أ): التوقيع النهائي لرئيس المجلس',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (أ) — مطلوب من رئيس المجلس: التوقيع النهائي على الاتفاقية لبدء المرحلة (ب): التقييم الذاتي والشواهد', 'التوقيع النهائي وإطلاق المرحلة (ب)', 'btn-success'),
            ],
            'info': 'وقّع رئيس الجامعة الاتفاقية وهي بانتظار التوقيع النهائي لرئيس المجلس لبدء المرحلة (ب).',
        },
        ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED: {
            'url': f"/accreditation/{pk}/phase1/",
            'phase_btn': 'عرض حالة إلغاء الاتفاقية (المرحلة أ)',
            'actors': [
                (is_uni_rep, 'تنبيه نظامي (دليل 2022م ص56): انتهت مدة الاتفاقية (6–9 أشهر + التمديد الوحيد ≤ 3 أشهر) دون استكمال الإجراءات وتُعد الاتفاقية ملغاة', 'عرض تفاصيل إلغاء الاتفاقية', 'btn-danger'),
            ],
            'info': 'انتهت مدة اتفاقية الدعم الفني والتأهل دون استكمال الإجراءات، وأُلغيت الاتفاقية نظامياً وفق دليل أبريل 2022م (ص56).',
        },
        ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION: {
            'url': f"/accreditation/{pk}/phase2/",
            'phase_btn': 'فتح المرحلة (ب): التقييم الذاتي والشواهد والدعم الفني',
            'actors': [
                (is_qo, 'المرحلة (ب) — مطلوب من مسؤول الجودة: تشكيل اللجنتين (الإشرافية والتنفيذية) وإعداد التقييم الذاتي وربط الشواهد وتوثيق النسخ الخمس وخطاب صحة البيانات', 'فتح مساحة التقييم الذاتي والشواهد', 'btn-success'),
            ],
            'info': 'أُبرمت الاتفاقية وبدأت المرحلة (ب): إعداد دراسة التقييم الذاتي والشواهد المدمجة (مع خيار الدعم الفني الاختياري).',
        },
        ApplicationStatus.SELF_EVALUATION_IN_PROGRESS: {
            'url': f"/accreditation/{pk}/phase2/",
            'phase_btn': 'فتح المرحلة (ب): استكمال التقييم الذاتي',
            'actors': [
                (is_qo, 'المرحلة (ب) — مطلوب من مسؤول الجودة: استكمال مؤشرات التقييم الذاتي والشواهد وتسليم النسخ الخمس + النسخة الإلكترونية + خطاب صحة البيانات لرئيس المجلس', 'متابعة التقييم الذاتي والتسليم', 'btn-success'),
            ],
            'info': 'المرحلة (ب): دراسة التقييم الذاتي وتجميع الشواهد قيد الإعداد لدى مركز الجودة بالجامعة.',
        },
        ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN: {
            'url': f"/accreditation/{pk}/phase2/",
            'phase_btn': 'فتح المرحلة (ب): تشكيل لجنة التحقق وإحالة الملف',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ب) — مطلوب من رئيس المجلس حصراً: تشكيل «لجنة التحقق من الجاهزية» وإحالة ملف التقييم الذاتي والشواهد لها (مهلة ≤ 30 يوماً — ص58)', 'تشكيل لجنة التحقق وإحالة الملف', 'btn-primary'),
            ],
            'info': 'سلّمت الجامعة ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس بانتظار تشكيل لجنة التحقق من الجاهزية وإحالة الملف لها (≤ 30 يوماً).',
        },
        ApplicationStatus.INITIAL_READINESS_CHECK: {
            'url': (
                f"/accreditation/{pk}/phase3/readiness-form/"
                if is_readiness_member
                else f"/accreditation/{pk}/phase3/"
            ),
            'phase_btn': 'فتح المرحلة (ب): لجنة التحقق من الجاهزية (≤ 30 يوماً)',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN and readiness_comm is None, 'المرحلة (ب) — مطلوب من رئيس المجلس حصراً: تسمية رئيس وأعضاء «لجنة التحقق من الجاهزية» (مع جدار COI وفصل تام عن مدير عام الاعتماد)', 'تشكيل لجنة التحقق من الجاهزية الآن', 'btn-warning text-dark'),
                (is_readiness_member, 'المرحلة (ب) — مطلوب من لجنة التحقق من الجاهزية (المشكّلة من رئيس المجلس): تعبئة استمارة الفحص الميداني والمكتبي (نموذج أكتوبر 2024م) ورفع التوصية إلى رئيس المجلس خلال ≤ 30 يوماً', 'فتح استمارة التحقق من الجاهزية (2024م)', 'btn-primary'),
            ],
            'info': (
                'المرحلة (ب): الملف لدى لجنة التحقق من الجاهزية المشكّلة من رئيس المجلس لفحص الوثائق ورفع التوصية إلى رئيس المجلس خلال ≤ 30 يوماً (مفصولة عن مدير عام الاعتماد).'
                if readiness_comm
                else 'المرحلة (ب): بانتظار تشكيل «لجنة التحقق من الجاهزية» بواسطة رئيس المجلس لبدء الفحص المكتبي والميداني (≤ 30 يوماً).'
            ),
        },
        ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ب): قرار رئيس المجلس على توصية الجاهزية',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ب) — مطلوب القرار السيادي لرئيس المجلس على توصية لجنة التحقق من الجاهزية: (السير للمرحلة ت / تأجيل ≤ 3 أو 6 أشهر / عدم أهلية عام — ص58)', 'اعتماد قرار الجاهزية الآن', 'btn-warning text-dark'),
            ],
            'info': 'رفعت لجنة التحقق من الجاهزية توصيتها إلى رئيس المجلس للاعتماد النهائي قبل الانتقال إلى المرحلة (ت).',
        },
        ApplicationStatus.READINESS_DEFICIENCY_RETURNED: {
            'url': f"/accreditation/{pk}/phase2/",
            'phase_btn': 'فتح المرحلة (ب): استكمال نواقص الجاهزية',
            'actors': [
                (is_qo, 'المرحلة (ب) — مطلوب من مسؤول الجودة: استكمال النواقص المحددة في قرار رئيس المجلس/لجنة الجاهزية خلال مهلة التأجيل وإعادة التسليم', 'استكمال النواقص وإعادة التسليم', 'btn-warning text-dark'),
            ],
            'info': 'تقرر تأجيل السير في الاعتماد مؤقتاً وإعادة فتح ملف التقييم الذاتي للجامعة لاستكمال النواقص المحددة.',
        },
        ApplicationStatus.INELIGIBLE_1Y_COOLDOWN: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'عرض قرار عدم الأهلية (حظر عام كامل — ص58)',
            'actors': [
                (is_uni_rep, 'قرار رئيس المجلس (دليل 2022م ص58): عدم أهلية المؤسسة/البرنامج للاعتماد حالياً ومنح فرصة عام كامل قبل إعادة التقدم لعقد اتفاقية دعم فني من جديد', 'عرض تقرير الجاهزية والقرار', 'btn-danger'),
            ],
            'info': 'أصدر رئيس المجلس قراراً بعدم أهلية المؤسسة/البرنامج حالياً مع منح فرصة عام كامل قبل إعادة التقدم (دليل 2022م ص58).',
        },
        ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ت): تشكيل فريق المراجعة المكتبية الأولية',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ت) — مطلوب من رئيس المجلس حصراً: تشكيل فريق المراجعة المكتبية الأولية وتعيين منسّق المجلس مع المؤسسة (مهلة التقرير الأولي ≤ 30 يوماً — ص58)', 'تشكيل فريق المرحلة (ت) الآن', 'btn-info text-dark'),
            ],
            'info': 'اجتاز الطلب فحص الجاهزية ودخل المرحلة (ت): بانتظار قيام رئيس المجلس بتشكيل فريق المراجعة المكتبية الأولية وتعيين منسّق المجلس.',
        },
        ApplicationStatus.TECHNICAL_DESK_REVIEW: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ت): المراجعة المكتبية الأولية والتقرير الأولي',
            'actors': [
                (is_prelim_member, 'المرحلة (ت) — مطلوب من فريق المراجعة المكتبية الأولية (المشكّل من رئيس المجلس): دراسة التقييم الذاتي والشواهد، وطلب أي أدلة إضافية عبر منسّق المجلس، وتسليم التقرير الأولي لرئيس المجلس خلال ≤ 30 يوماً', 'فتح شاشة المراجعة المكتبية (المرحلة ت)', 'btn-primary'),
                (role == User.Roles.EXTERNAL_REVIEWER and coi_clean and dossier_dispatched and not prelim_team, 'مطلوب من فريق التقييم الخارجي: تنفيذ الفحص والمراجعة المكتبية الفنية وإصدار التقرير الأولي', 'بدء المراجعة المكتبية وإصدار التقرير الأولي', 'btn-primary'),
            ],
            'info': 'المرحلة (ت): يجري فريق المراجعة المكتبية الأولية (المشكّل من رئيس المجلس) فحص ملف التقييم الذاتي والشواهد لإعداد التقرير الأولي خلال ≤ 30 يوماً وتسليمه لرئيس المجلس.',
        },
        ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلتين (ت ← ث): استلام التقرير الأولي وتشكيل الفريق الخارجي',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN and not prelim_chairman_accepted, 'المرحلة (ت) — مطلوب من رئيس المجلس: استلام واعتماد التقرير الأولي من فريق المراجعة الأولية للضم في الملف الجامع (خ) وتوجيه فتح المرحلة (ث)', 'استلام التقرير الأولي وفتح المرحلة (ث)', 'btn-warning text-dark'),
                (role == User.Roles.DG_ACCREDITATION and prelim_chairman_accepted, 'المرحلة (ث) — مطلوب من مدير عام الاعتماد والترخيص: رفع مقترح تشكيل فريق المراجعين الخارجيين المعتمدين (≥ 3 برامجي / ≥ 5 مؤسسي) إلى رئيس المجلس للتصويت', 'رفع مقترح فريق المراجعة الخارجية (ث)', 'btn-primary'),
            ],
            'info': (
                'استلم رئيس المجلس التقرير الأولي (ت) وفتح المرحلة (ث): بانتظار رفع مقترح فريق المراجعين الخارجيين من مدير عام الاعتماد.'
                if prelim_chairman_accepted
                else 'المرحلة (ت): سلّم فريق المراجعة المكتبية الأولية التقرير الأولي إلى رئيس المجلس بانتظار استلامه وتوجيه فتح المرحلة (ث).'
            ),
        },
        ApplicationStatus.PANEL_PROPOSED_TO_CHAIRMAN: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ث): إدراج مقترح الفريق في جلسة المجلس',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ث) — مطلوب من رئيس المجلس: إدراج مقترح فريق المراجعة الخارجية في جلسة مجلس الإدارة ودعوة الأعضاء للتصويت', 'فتح جلسة اعتماد الفريق (ث)', 'btn-primary'),
            ],
            'info': 'المرحلة (ث): رفع مدير عام الاعتماد مقترح فريق المراجعة الخارجية لرئيس المجلس لإدراجه في جلسة الاعتماد.',
        },
        ApplicationStatus.PANEL_PENDING_BOARD_APPROVAL: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ث): جلسة التصويت على الفريق الخارجي',
            'actors': [
                (is_board_voter, 'المرحلة (ث) — مطلوب من أعضاء مجلس الإدارة: تأكيد الحضور والتصويت الفردي (موافق / معترض) على أعضاء فريق المراجعة الخارجية المقترح', 'دخول جلسة التصويت على الفريق', 'btn-primary'),
            ],
            'info': 'المرحلة (ث): مقترح فريق المراجعة الخارجية معروض للتصويت في جلسة مجلس الإدارة المكتملة النصاب.',
        },
        ApplicationStatus.PANEL_REPLACEMENT_REQUIRED: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ث): ترشيح بديل للعضو المرفوض/المعترض عليه',
            'actors': [
                (role == User.Roles.DG_ACCREDITATION, 'المرحلة (ث) — مطلوب من مدير عام الاعتماد والترخيص: استبدال العضو المرفوض/المعتذر/المقبول اعتراض الجامعة عليه ورفع البديل للمجلس', 'ترشيح بديل ورفعه للمجلس', 'btn-warning text-dark'),
            ],
            'info': 'المرحلة (ث): بانتظار ترشيح بديل للعضو المرفوض أو المعتذر وإعادة التصويت عليه لاستكمال اعتماد الفريق.',
        },
        ApplicationStatus.PANEL_PENDING_COI: {
            'url': f"/accreditation/{pk}/phase3/",
            'phase_btn': 'فتح المرحلة (ث): إخطار الجامعة (7 أيام)، التكليف، وإقرار النزاهة',
            'actors': [
                (is_uni_rep, 'المرحلة (ث) — مهلة 7 أيام (ص58–59): مراجعة أسماء فريق المراجعة الخارجية وتوقيع عدم تضارب المصالح والموافقة (أو تقديم اعتراض مسبب)', 'الرد على تشكيل الفريق (7 أيام)', 'btn-warning text-dark'),
                (role == User.Roles.DG_ACCREDITATION, 'المرحلة (ث) — مطلوب من مدير عام الاعتماد: إخطار الجامعة بأسماء الفريق (مهلة 7 أيام) ثم إرسال خطابات التكليف وإطلاق الملفات بعد اكتمال COI والالتزامات الـ 8', 'إدارة إخطار الجامعة والتكليف (ث)', 'btn-primary'),
                (role == User.Roles.EXTERNAL_REVIEWER, 'المرحلة (ث) — مطلوب من عضو الفريق الخارجي: قبول التكليف وتوقيع إقرار النزاهة والالتزامات الـ 8 (ص59–60)', 'قبول التكليف وتوقيع النزاهة والالتزامات', 'btn-success'),
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ث) — متابعة إخطار الجامعة والبت في أي اعتراض مسبب على تشكيل الفريق الخارجي', 'متابعة المرحلة (ث) والاعتراضات', 'btn-info text-dark'),
            ],
            'info': 'المرحلة (ث): تم اعتماد الفريق الخارجي من المجلس؛ جارٍ استكمال إخطار الجامعة (7 أيام) وتوقيع إقرارات النزاهة والالتزامات الثمانية قبل إطلاق الملف.',
        },
        ApplicationStatus.PRELIMINARY_REPORT_ISSUED: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ج): تثبيت النسخة وإطلاق الدفعة 2 (40%)',
            'actors': [
                (is_qo, 'ملاحظات التقرير الأولي متاحة: يجوز للجامعة استكمال ملفاتها اختيارياً قبل إغلاق المهلة وإصدار الدفعة الثانية (40%)', 'استكمال ملفات المرحلة (ب) اختيارياً', 'btn-warning text-dark'),
                (role == User.Roles.DG_ACCREDITATION or is_chair, 'الانتقال للمرحلة (ج): إغلاق مهلة الاستكمال وتثبيت النسخة وإصدار مطالبة الدفعة الثانية الآلية (40%) للزيارة الميدانية', 'تثبيت النسخة وإصدار الدفعة 2 (40%)', 'btn-primary'),
            ],
            'info': 'صدر التقرير الأولي؛ بانتظار تثبيت النسخة وإصدار الدفعة الثانية الآلية (40%) لبدء المرحلة (ج): الزيارة الميدانية.',
        },
        ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ج): الدفعة الثانية (40%)',
            'actors': [
                (is_uni_rep, 'المرحلة (ج) — مطلوب من الجامعة: سداد الدفعة الثانية الآلية (40%) ورفع السند البنكي كشرط لبدء إجراءات الزيارة الميدانية', 'رفع سند الدفعة الثانية (40%)', 'btn-primary'),
                (role == User.Roles.DG_FINANCE_ADMIN, 'المرحلة (ج) — مطلوب من الشؤون المالية: التحقق من سداد الدفعة الثانية (40%) وإتاحة الصرف المالي وخطة الزيارة', 'مطابقة الدفعة 2 وإتاحة الصرف', 'btn-success'),
            ],
            'info': 'المرحلة (ج): بانتظار سداد الدفعة الثانية الآلية (40%) ومطابقتها مالياً لفتح خطة الزيارة الميدانية.',
        },
        ApplicationStatus.PENDING_VISIT_PLAN: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ج): خطة الزيارة الميدانية (خلال ≤ 3 أشهر)',
            'actors': [
                (role == User.Roles.DG_ACCREDITATION, 'المرحلة (ج) — مطلوب من مدير عام الاعتماد والترخيص: إعداد وإرسال الجدول الزمني للزيارة الميدانية (مدة 3–6 أيام وخلال ≤ 3 أشهر — ص60)', 'إعداد وإرسال خطة الزيارة الميدانية', 'btn-primary'),
                (role == User.Roles.DG_FINANCE_ADMIN, 'تم فتح الصرف المالي: يمكنك تسجيل أوامر صرف مستحقات فريق التقييم والزيارة الميدانية', 'إدارة أوامر صرف الزيارة', 'btn-outline-success'),
            ],
            'info': 'اكتمل سداد الدفعة الثانية (40%) وبانتظار إعداد وإرسال خطة الزيارة الميدانية من مدير عام الاعتماد (المرحلة ج).',
        },
        ApplicationStatus.RESPONSE_SUBMITTED: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ح): إصدار التقرير النهائي ذي الفصول الأربعة',
            'actors': [
                (is_chair, 'المرحلة (ح) — مطلوب من رئيس الفريق الخارجي: إصدار التقرير النهائي ذي الفصول الأربعة وتقديمه لرئيس المجلس خلال ≤ 14 يوماً من انتهاء الزيارة (ص61)', 'إصدار التقرير النهائي (الفصول الـ 4)', 'btn-success'),
            ],
            'info': 'المرحلة (ح): استُلم رد الجامعة الميداني وبانتظار إصدار رئيس الفريق الخارجي للتقرير النهائي ذي الفصول الأربعة وتقديمه لرئيس المجلس (≤ 14 يوماً).',
        },
        ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING: {
            'url': f"/accreditation/{pk}/phase4-5/",
            'phase_btn': 'فتح المرحلة (ح): التوصيات، رد الجامعة، ولجنة المراجعة الفنية',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (ح) — مطلوب من رئيس المجلس: إرسال مذكرة التوصيات للجامعة + تشكيل لجنة المراجعة الفنية الإلزامية من أعضاء المجلس (ص61–62)', 'إدارة المرحلة (ح) واللجنة الفنية', 'btn-primary'),
                (is_uni_rep, 'المرحلة (ح) — مطلوب من الجامعة: استلام مذكرة توصيات المجلس وتقديم الرد الرسمي على التوصيات (ص61)', 'تقديم رد الجامعة على التوصيات', 'btn-warning text-dark'),
                (is_tech_comm_member, 'المرحلة (ح) — مطلوب من لجنة المراجعة الفنية: مراجعة التقرير النهائي ذي الفصول الأربعة وإعداد واعتماد المحضر المشترك مع الفريق الخارجي (ص61–62)', 'إعداد واعتماد المحضر المشترك (ح)', 'btn-success'),
            ],
            'info': 'المرحلة (ح): قيد استكمال إرسال توصيات المجلس ورد الجامعة عليها واعتماد المحضر المشترك للجنة المراجعة الفنية الإلزامية قبل تجميع الملف الجامع.',
        },
        ApplicationStatus.FINAL_REPORT_READY: {
            'url': f"/accreditation/{pk}/phase6/",
            'phase_btn': 'فتح المرحلة (خ): تجميع الملف الجامع (7 مكونات)',
            'actors': [
                (role == User.Roles.DG_ACCREDITATION, 'المرحلة (خ) — مطلوب من مدير عام الاعتماد والترخيص: تجميع الملف الجامع ذي المكونات السبعة الرسمية (أ–ح) وإرساله لرئيس المجلس للتصويت', 'تجميع وإرسال الملف الجامع (7 مكونات)', 'btn-primary'),
            ],
            'info': 'المرحلة (خ): اكتمل المحضر المشترك للجنة المراجعة الفنية وأصبح الملف جاهزاً لتجميع المكونات السبعة وإرساله لرئيس المجلس.',
        },
        ApplicationStatus.COMPREHENSIVE_DOSSIER_READY: {
            'url': f"/decisions/chairman-hub/?section=1",
            'phase_btn': 'فتح المرحلة (خ): بوابة الجلسات والملف الجامع (7 مكونات)',
            'actors': [
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (خ) — مطلوب من رئيس المجلس: إدراج الملف الجامع (7 مكونات رسمية أ–ح) في جلسة مجلس الإدارة ودعوة الأعضاء للتصويت السري المشفّر', 'فتح منظومة الجلسات والتصويت (خ)', 'btn-primary'),
            ],
            'info': 'المرحلة (خ): اكتمل الملف الجامع ذو المكونات السبعة وهو لدى رئيس المجلس لإدراجه في جلسة القرار النهائي والتصويت السري.',
        },
        ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT: {
            'url': f"/accreditation/{pk}/phase6/",
            'phase_btn': 'فتح المرحلة (خ): الدفعة الثالثة (30%) وبراءة الذمة والشهادة',
            'actors': [
                (is_uni_rep, 'المرحلة (خ) — مطلوب من الجامعة: سداد الدفعة الثالثة والأخيرة (30%) لفتح قفل إصدار شهادة الاعتماد الرسمية', 'رفع سند الدفعة الثالثة (30%)', 'btn-primary'),
                (role == User.Roles.DG_FINANCE_ADMIN, 'المرحلة (خ) — مطلوب من الشؤون المالية: تأكيد سداد الدفعة الثالثة (30%) وإصدار إشعار براءة الذمة النهائية (FIN-CLR)', 'إصدار براءة الذمة النهائية', 'btn-success'),
                (role == User.Roles.COUNCIL_CHAIRMAN, 'المرحلة (خ) — بعد صدور براءة الذمة النهائية من الشؤون المالية، يمكنك توقيع وإصدار الشهادة الرسمية ونشرها بالسجل الوطني ورمز QR', 'إصدار الشهادة والنشر بالسجل الوطني', 'btn-warning text-dark'),
            ],
            'info': 'صدر قرار منح الاعتماد وبانتظار سداد الدفعة الثالثة (30%) وصدور براءة الذمة النهائية قبل إصدار الشهادة الرسمية.',
        },
    }

    if status in rebuilt_guidance_map:
        cfg = rebuilt_guidance_map[status]
        matched = False
        for cond, headline, btn_label, btn_cls in cfg['actors']:
            if cond:
                guidance['is_my_turn'] = True
                guidance['urgency_level'] = 'ACTION_REQUIRED'
                guidance['headline'] = headline
                guidance['tasks'] = [
                    {'text': headline, 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': cfg['url'],
                    'label': btn_label,
                    'icon': 'fa-solid fa-arrow-left',
                    'class': btn_cls,
                }
                matched = True
                break
        if not matched:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'INFORMATIONAL'
            guidance['headline'] = cfg['info']
            guidance['primary_btn'] = {
                'url': cfg['url'],
                'label': cfg['phase_btn'],
                'icon': 'fa-solid fa-eye',
                'class': 'btn-outline-primary',
            }
        return guidance

    # -------------------------------------------------------------------------
    # STAGE 1: التهيئة وطلب الاعتماد + الدراسة الذاتية والشواهد
    # -------------------------------------------------------------------------
    if stage == StageChoices.STAGE_1:
        if status == ApplicationStatus.DRAFT and is_qo:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            target_next = 'عميد الكلية' if application.requires_dean_approval else 'رئيس الجامعة'
            guidance['headline'] = f'مطلوب منك: مراجعة تقرير الطلب وإرساله إلى {target_next} للتوقيع'
            guidance['tasks'] = [
                {'text': 'التحقق من نوع ومسار الطلب وبيانات الكلية/البرنامج.', 'done': True},
                {'text': f'إرسال تقرير الطلب إلى {target_next} للتوقيع والاعتماد.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': f'فتح تقرير الطلب وإرساله إلى {target_next}',
                'icon': 'fa-solid fa-paper-plane',
                'class': 'btn-success',
            }
        elif status == ApplicationStatus.PENDING_DEAN_APPROVAL and role == User.Roles.COLLEGE_DEAN:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: مراجعة وتوقيع عميد الكلية وإرسال الطلب لرئيس الجامعة'
            guidance['tasks'] = [
                {'text': 'تم إنشاء الطلب من مسؤول جودة الكلية.', 'done': True},
                {'text': 'فتح تقرير الطلب والتوقيع عليه وإرساله إلى رئيس الجامعة.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'فتح تقرير الطلب للتوقيع والإرسال لرئيس الجامعة',
                'icon': 'fa-solid fa-file-signature',
                'class': 'btn-success',
            }
        elif status == ApplicationStatus.PENDING_PRESIDENT_APPROVAL and role == User.Roles.UNIVERSITY_PRESIDENT:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: توقيع رئيس الجامعة والإرسال الرسمي للأمانة العامة'
            guidance['tasks'] = [
                {'text': 'توقيع عميد الكلية (للجامعات متعددة الكليات).', 'done': application.dean_endorsed or not application.requires_dean_approval},
                {'text': 'فتح تقرير الطلب والتوقيع عليه وإرساله رسمياً.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'فتح تقرير الطلب للتوقيع والإرسال الرسمي',
                'icon': 'fa-solid fa-stamp',
                'class': 'btn-primary',
            }
        elif status == ApplicationStatus.PENDING_REVIEW and role in [User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: التحقق من التوقيعات واستيفاء التقرير وإحالته للشؤون المالية'
            guidance['tasks'] = [
                {'text': 'التحقق من توقيع عميد الكلية (إن وجد) وتوقيع رئيس الجامعة.', 'done': application.president_endorsed},
                {'text': 'إحالة تقرير الطلب إلى الشؤون المالية لتحديد التكلفة.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'فتح تقرير الطلب والإحالة للشؤون المالية',
                'icon': 'fa-solid fa-share-from-square',
                'class': 'btn-primary',
            }
        elif status == ApplicationStatus.PENDING_FINANCE_ESTIMATION and role == User.Roles.DG_FINANCE_ADMIN:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: تحديد التكلفة المالية وإعادة تقرير الطلب لمدير عام الاعتماد'
            guidance['tasks'] = [
                {'text': 'دراسة مسار الطلب وتحديد التكلفة المالية وبنودها.', 'done': False},
                {'text': 'إعادة إرسال تقرير الطلب مع التكلفة المعتمدة.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'فتح تقرير الطلب وتحديد التكلفة المالية',
                'icon': 'fa-solid fa-coins',
                'class': 'btn-warning text-dark',
            }
        elif status == ApplicationStatus.PENDING_DG_FINAL_DECISION and role == User.Roles.DG_ACCREDITATION:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: اتخاذ قرار الموافقة أو الرفض بعد تحديد التكلفة المالية'
            guidance['tasks'] = [
                {'text': 'تم تحديد التكلفة المالية من مدير عام الشؤون المالية والإدارية.', 'done': application.finance_cost_determined},
                {'text': 'إصدار قرار الموافقة أو الرفض مع تقرير السبب.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'فتح تقرير الطلب واتخاذ قرار الموافقة أو الرفض',
                'icon': 'fa-solid fa-gavel',
                'class': 'btn-success',
            }
        elif status in [ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION, ApplicationStatus.SELF_EVALUATION_IN_PROGRESS] and is_qo:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب منك: تعبئة دراسة التقييم الذاتي (SSR) ورفع وثائق الشواهد والأدلة'
            guidance['tasks'] = [
                {'text': 'تعبئة استجابة المؤسسة لكافة المعايير الوطنية والمؤشرات التفصيلية المعتمدة.', 'done': False},
                {'text': 'رفع وثائق الأدلة والشواهد الثبوتية لكل مؤشر.', 'done': application.evidences.exists()},
                {'text': 'صياغة التقرير التنفيذي للدراسة الذاتية وإرساله رسمياً لسكرتارية الأمانة العامة.', 'done': False},
            ]
            guidance['improvement_tip'] = 'الدراسة الذاتية أداة تطوير مؤسسي مستمر لتحديد نقاط القوة ومجالات التحسين (SWOT Analysis).'
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/self-study/indicators/",
                'label': 'تعبئة مؤشرات التقييم الذاتي ورفع الشواهد',
                'icon': 'fa-solid fa-list-check',
                'class': 'btn-success',
            }
        elif status == ApplicationStatus.REJECTED and is_qo:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب تعديل تقرير الطلب وإعادة إرساله وفق ملاحظات مدير عام الاعتماد'
            guidance['tasks'] = [
                {'text': 'مراجعة أسباب الرفض والملاحظات الواردة في التقرير.', 'done': True},
                {'text': 'تعديل البيانات والمرفقات وإعادة إرسال الطلب لبدء دورة التوقيعات.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/resubmit/",
                'label': 'تعديل تقرير الطلب وإعادة الإرسال',
                'icon': 'fa-solid fa-file-pen',
                'class': 'btn-danger',
            }
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'WAITING'
            guidance['headline'] = f'حالة الطلب الحالية: {application.get_status_display()}'
            guidance['tasks'] = [
                {'text': 'الطلب قيد المعالجة وفق التسلسل الرسمي للمرحلة الأولى.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/report/",
                'label': 'استعراض تقرير طلب الاعتماد',
                'icon': 'fa-solid fa-file-invoice',
                'class': 'btn-outline-primary',
            }

    # -------------------------------------------------------------------------
    # STAGE 2: الفحص والتدقيق المكتبي واستيفاء الشروط (Desk Review)
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_2:
        if role in [User.Roles.COUNCIL_SECRETARY, User.Roles.DG_ACCREDITATION, User.Roles.ADMIN]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: تدقيق الشواهد وإصدار نتيجة الفحص المكتبي'
            guidance['tasks'] = [
                {'text': 'فحص كفاية وموثوقية الأدلة المرفوعة من المؤسسة لكل معيار ومؤشر.', 'done': False},
                {'text': 'تحديد النواقص والملاحظات الواجب استيفاؤها من الجامعة (إن وجدت).', 'done': False},
                {'text': 'إصدار قرار الفحص المكتبي (مستوفٍ ومقبول / يتطلب استيفاء نواقص / مرفوض).', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/desk-review/",
                'label': 'إجراء واعتماد الفحص المكتبي',
                'icon': 'fa-solid fa-file-circle-check',
                'class': 'btn-primary',
            }
        elif role == User.Roles.DG_FINANCE_ADMIN:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'متابعة سداد الرسوم المالية وتكاليف الزيارة الميدانية'
            guidance['tasks'] = [
                {'text': 'التحقق من إيداع المبالغ في الحساب البنكي الرسمي وإصدار إفادة الإبراء المالي.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': "/operations/invoices/",
                'label': 'إدارة الفواتير والتحصيل المالي',
                'icon': 'fa-solid fa-file-invoice-dollar',
                'class': 'btn-success',
            }
        elif is_qo:
            if status == ApplicationStatus.DESK_DEFICIENCY:
                guidance['is_my_turn'] = True
                guidance['urgency_level'] = 'ACTION_REQUIRED'
                guidance['headline'] = 'تنبيه عاجل: يتطلب الطلب استيفاء نواقص في الشواهد والتقييم الذاتي'
                guidance['tasks'] = [
                    {'text': 'الاطلاع على قائمة الملاحظات والنواقص الصادرة عن الفحص المكتبي.', 'done': True},
                    {'text': 'استكمال ورفع الوثائق والشواهد التكميلية وإعادة الإرسال.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/self-study/indicators/",
                    'label': 'استيفاء النواقص وإعادة إرسال التقييم الذاتي',
                    'icon': 'fa-solid fa-cloud-arrow-up',
                    'class': 'btn-warning text-dark',
                }
            else:
                guidance['is_my_turn'] = False
                guidance['urgency_level'] = 'WAITING'
                guidance['headline'] = 'الملف قيد الفحص والتدقيق المكتبي لدى الأمانة العامة'
                guidance['tasks'] = [
                    {'text': 'تم استلام ملف التقييم الذاتي والشواهد ويجري فحصه مكتبياً.', 'done': True},
                    {'text': 'ستتلقى إشعاراً فورياً بنتيجة الفحص أو بأي نواقص مطلوبة.', 'done': False},
                ]
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'WAITING'
            guidance['headline'] = 'الطلب في مرحلة الفحص المكتبي الأولي'
            guidance['tasks'] = [
                {'text': 'يجري التدقيق المكتبي على التقييم الذاتي والشواهد المرفوعة.', 'done': False},
            ]

    # -------------------------------------------------------------------------
    # STAGE 3: تشكيل لجان المراجعة والتقييم الخارجي وإقرار النزاهة (Panel & COI)
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_3:
        if role in [User.Roles.DG_ACCREDITATION, User.Roles.COUNCIL_SECRETARY]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: تشكيل فريق التقييم الخارجي وتوجيه التكليف وخطة الزيارة'
            guidance['tasks'] = [
                {'text': 'اختيار رئيس وأعضاء فريق المراجعة الخارجية من السجل الوطني للمحكمين.', 'done': review_team is not None},
                {'text': 'توجيه التكليف عبر السكرتارية واستكمال توقيع إقرارات النزاهة (COI).', 'done': False},
                {'text': 'اعتماد وإرسال خطة الزيارة الأولية وملفات التقييم الذاتي والشواهد للفريق.', 'done': dossier_dispatched},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/assign-team/" if role == User.Roles.DG_ACCREDITATION else "/accreditation/secretariat-hub/?section=4",
                'label': 'تشكيل لجنة التقييم الخارجي' if role == User.Roles.DG_ACCREDITATION else 'إدارة التكليفات بالسكرتارية',
                'icon': 'fa-solid fa-user-plus',
                'class': 'btn-primary',
            }
        elif role == User.Roles.EXTERNAL_REVIEWER:
            if not coi_clean:
                guidance['is_my_turn'] = True
                guidance['urgency_level'] = 'ACTION_REQUIRED'
                guidance['headline'] = 'مطلوب إجراء فوري: توقيع إقرار النزاهة وعدم تعارض المصالح (COI)'
                guidance['tasks'] = [
                    {'text': 'قراءة ضوابط النزاهة وحيادية التقييم الأكاديمي المعتمدة.', 'done': False},
                    {'text': 'توقيع إقرار عدم تعارض المصالح لفتح صلاحية استلام ملفات التقييم الذاتي والشواهد.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/coi/",
                    'label': 'توقيع إقرار النزاهة وعدم تعارض المصالح',
                    'icon': 'fa-solid fa-signature',
                    'class': 'btn-warning text-dark',
                }
            else:
                guidance['is_my_turn'] = False
                guidance['urgency_level'] = 'WAITING'
                guidance['headline'] = 'تم توقيع إقرار النزاهة بنجاح — بانتظار إرسال الملفات وخطة الزيارة الأولية'
                guidance['tasks'] = [
                    {'text': 'توقيع إقرار النزاهة وخلو تعارض المصالح.', 'done': True},
                    {'text': 'استلام التقييم الذاتي والشواهد وخطة الزيارة الأولية من سكرتارية الأمانة.', 'done': dossier_dispatched},
                ]
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'INFORMATIONAL'
            guidance['headline'] = 'جاري تشكيل وتكليف لجنة التقييم الخارجي المستقلة'
            guidance['tasks'] = [
                {'text': 'يتم اختيار المحكمين المستقلين واستيفاء إقرارات عدم تعارض المصالح.', 'done': review_team is not None},
            ]

    # -------------------------------------------------------------------------
    # STAGE 4: الزيارة الميدانية والمعاينة الواقعية (Site Visit & Rubrics)
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_4:
        if role == User.Roles.EXTERNAL_REVIEWER:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            if not coi_clean:
                guidance['headline'] = 'مطلوب إجراء فوري: توقيع إقرار النزاهة وعدم تعارض المصالح (COI)'
                guidance['tasks'] = [
                    {'text': 'توقيع إقرار عدم تعارض المصالح قبل الاطلاع على أي شواهد أو مهام.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/coi/",
                    'label': 'توقيع إقرار النزاهة (COI)',
                    'icon': 'fa-solid fa-signature',
                    'class': 'btn-warning text-dark',
                }
            elif is_chair:
                guidance['headline'] = 'مطلوب منك (رئيس الفريق): قيادة الزيارة الميدانية وتوزيع المهام وتقييم المؤشرات'
                guidance['tasks'] = [
                    {'text': 'تعبئة استمارة التقييم المعياري ومطابقة الشواهد (Rubrics).', 'done': False},
                    {'text': 'توزيع المهام على أعضاء الفريق وتوثيق محضر الزيارة الميدانية.', 'done': False},
                    {'text': 'إعداد التقرير الأولي المقارن ورفع مخرجات الزيارة للسكرتارية.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/evaluation-rubrics/",
                    'label': 'استمارة التقييم المعياري ومطابقة الشواهد',
                    'icon': 'fa-solid fa-star-half-stroke',
                    'class': 'btn-success',
                }
            else:
                guidance['headline'] = 'مطلوب منك (عضو الفريق): تنفيذ مهامك المسندة ورصد تقييم المؤشرات'
                guidance['tasks'] = [
                    {'text': 'مراجعة التقييم الذاتي والشواهد وتنفيذ المهام الموكلة من رئيس الفريق.', 'done': False},
                    {'text': 'رصد درجات الروباركس للمؤشرات المسندة ورفع تقرير المهمة لرئيس الفريق.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/team-tasks/",
                    'label': 'مهامي المسندة من رئيس الفريق',
                    'icon': 'fa-solid fa-clipboard-list',
                    'class': 'btn-primary',
                }
        elif is_qo or role in [User.Roles.COLLEGE_DEAN, User.Roles.UNIVERSITY_PRESIDENT]:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'INFORMATIONAL'
            guidance['headline'] = 'البرنامج في مرحلة الزيارة الميدانية والتقييم الخارجي'
            guidance['tasks'] = [
                {'text': 'تسهيل مهام لجنة الخبراء والمحكمين الميدانيين وتوفير القاعات والمعامل والوثائق الأصلية.', 'done': True},
                {'text': 'الاستجابة لأي طلبات استيضاح أو ملاحظات عدم تطابق واردة من رئيس الفريق.', 'done': False},
            ]
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'INFORMATIONAL'
            guidance['headline'] = 'فريق التقييم الخارجي ينفذ الزيارة الميدانية وتدقيق المؤشرات'
            guidance['tasks'] = [
                {'text': 'متابعة تنفيذ خطة الزيارة الميدانية واستلام المحاضر الأولية.', 'done': False},
            ]

    # -------------------------------------------------------------------------
    # STAGE 5: مسودة التقرير، حق الرد، والتقرير النهائي
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_5:
        if role == User.Roles.EXTERNAL_REVIEWER and is_chair:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب منك (رئيس الفريق): صياغة وتجميع التقرير النهائي للتقييم الخارجي (12 قسماً)'
            guidance['tasks'] = [
                {'text': 'مراجعة تقارير أعضاء الفريق وردود المؤسسة على المسودة.', 'done': False},
                {'text': 'تجميع وتوقيع التقرير النهائي للتقييم الخارجي وإرساله للأمانة العامة.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/final-report/edit/",
                'label': 'تجميع وتوقيع التقرير النهائي (12 قسماً)',
                'icon': 'fa-solid fa-file-shield',
                'class': 'btn-danger',
            }
        elif (is_qo or role in [User.Roles.COLLEGE_DEAN, User.Roles.UNIVERSITY_PRESIDENT]) and status in [
            ApplicationStatus.DRAFT_REPORT_ISSUED,
            ApplicationStatus.WAITING_INSTITUTION_RESPONSE,
        ]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: ممارسة حق الرد المؤسسي على مسودة التقرير الخارجي'
            guidance['tasks'] = [
                {'text': 'مراجعة ملاحظات فريق التقييم الخارجي ومسودة التقرير.', 'done': True},
                {'text': 'تسجيل رد المؤسسة الرسمي وإرفاق أي إيضاحات أو تعديلات على التقييم الذاتي.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/external-report/",
                'label': 'تسجيل رد المؤسسة (حق الرد القانوني)',
                'icon': 'fa-solid fa-reply',
                'class': 'btn-warning text-dark',
            }
        elif role in [User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY, User.Roles.DG_ACCREDITATION, User.Roles.ADMIN]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: إعداد التقرير المقارن وملف الاعتماد المتكامل وإحالته لمجلس الإدارة'
            guidance['tasks'] = [
                {'text': 'استعراض التقرير النهائي ومطابقته مع التقييم الذاتي والشواهد.', 'done': False},
                {'text': 'حفظ التقرير المقارن وإدراج الملف في جدول أعمال جلسة المجلس.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': f"/accreditation/{application.pk}/comparison-dashboard/",
                'label': 'إعداد التقرير المقارن التحليلي',
                'icon': 'fa-solid fa-code-compare',
                'class': 'btn-info',
            }
        elif role == User.Roles.LEGAL_DIRECTOR:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'المراجعة القانونية لملف الاعتماد والتأكد من سلامة الإجراءات'
            guidance['tasks'] = [
                {'text': 'التحقق من استيفاء المواعيد وحق الرد والإجراءات القانونية باللائحة.', 'done': False},
            ]
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'INFORMATIONAL'
            guidance['headline'] = 'الملف في مرحلة صياغة التقرير النهائي وحق الرد المؤسسي'
            guidance['tasks'] = [
                {'text': 'يجري استكمال التقرير النهائي ومناقشة ردود المؤسسة تمهيداً للعرض على المجلس.', 'done': False},
            ]

    # -------------------------------------------------------------------------
    # STAGE 6: المداولة وإصدار قرار الاعتماد والشهادة
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_6:
        if role in [User.Roles.BOARD_MEMBER, User.Roles.COUNCIL_CHAIRMAN, User.Roles.COUNCIL_VICE_CHAIRMAN, User.Roles.ADMIN]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مطلوب إجراء فوري: مداولة المجلس والتصويت وإصدار قرار الاعتماد'
            guidance['tasks'] = [
                {'text': 'عقد الجلسة الرسمية لمجلس الإدارة ومداولة نتائج التقييم بالأغلبية القانونية.', 'done': False},
                {'text': 'التصويت الرسمي على منح الاعتماد (كامل / مشروط / رفض).', 'done': False},
                {'text': 'إصدار القرار الرسمي والشهادة الوطنية وتفعيل النشر والإشهار.', 'done': hasattr(application, 'council_decision')},
            ]
            guidance['primary_btn'] = {
                'url': f"/decisions/phase3/dossier/{application.pk}/",
                'label': 'استعراض ملف التقييم الجامع وجلسة القرار',
                'icon': 'fa-solid fa-stamp',
                'class': 'btn-danger',
            }
        elif is_qo or role in [User.Roles.COLLEGE_DEAN, User.Roles.UNIVERSITY_PRESIDENT]:
            if status in [ApplicationStatus.FULL_ACCREDITATION, ApplicationStatus.CONDITIONAL_ACCREDITATION]:
                guidance['is_my_turn'] = False
                guidance['urgency_level'] = 'COMPLETED'
                guidance['headline'] = 'تهانينا! صدر قرار مجلس الاعتماد الأكاديمي رسمياً'
                guidance['tasks'] = [
                    {'text': 'تم منح الاعتماد الأكاديمي بموجب قرار مجلس الإدارة الرسمي.', 'done': True},
                    {'text': 'تحميل وثيقة الشهادة الرسمية برمز التحقق (QR).', 'done': False},
                    {'text': 'البدء في إعداد خطة التحسين المستمر في دورة المتابعة ذات المراحل الست.', 'done': False},
                ]
                if hasattr(application, 'council_decision') and hasattr(application.council_decision, 'certificate'):
                    guidance['primary_btn'] = {
                        'url': f"/decisions/certificate/{application.council_decision.certificate.pk}/",
                        'label': 'استعراض وتحميل شهادة الاعتماد الرسمية',
                        'icon': 'fa-solid fa-award',
                        'class': 'btn-warning text-dark',
                    }
            elif status == ApplicationStatus.DENIED:
                guidance['is_my_turn'] = True
                guidance['urgency_level'] = 'ACTION_REQUIRED'
                guidance['headline'] = 'صدر قرار المجلس برفض/تأجيل الاعتماد — متاح قيد تظلم قانوني'
                guidance['tasks'] = [
                    {'text': 'الاطلاع على الحيثيات والأسباب القانونية والفنية لقرار المجلس.', 'done': True},
                    {'text': 'يحق للمؤسسة قيد تظلم رسمي إلى لجنة التظلمات المستقلة خلال 30 يوماً.', 'done': False},
                ]
                guidance['primary_btn'] = {
                    'url': f"/accreditation/{application.pk}/grievance/create/",
                    'label': 'قيد تظلم وطعن رسمي في قرار المجلس',
                    'icon': 'fa-solid fa-scale-unbalanced-flip',
                    'class': 'btn-danger',
                }

    # -------------------------------------------------------------------------
    # STAGE 7: المتابعة الدورية ودورة التحسين المستمر (6 مراحل)
    # -------------------------------------------------------------------------
    elif stage == StageChoices.STAGE_7:
        decision = getattr(application, 'council_decision', None)
        cycle_url = f"/surveillance/cycle/{decision.pk}/" if decision else "/surveillance/"
        if is_qo or role in [User.Roles.COLLEGE_DEAN, User.Roles.UNIVERSITY_PRESIDENT]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'مرحلة استدامة الجودة: تنفيذ خطة التحسين ورفع تقارير المتابعة الدورية'
            guidance['tasks'] = [
                {'text': 'تقديم الخطة التنفيذية لمعالجة الفجوات والتوصيات المرفقة بقرار الاعتماد.', 'done': False},
                {'text': 'رفع تقارير الإنجاز الدورية والشواهد الدالة على إغلاق الفجوات.', 'done': False},
            ]
            guidance['improvement_tip'] = 'الاعتماد الأكاديمي انطلاقة لثقافة التحسين المستمر وضمان استدامة الجودة.'
            guidance['primary_btn'] = {
                'url': cycle_url,
                'label': 'فتح دورة التحسين والمتابعة (6 مراحل)',
                'icon': 'fa-solid fa-arrows-spin',
                'class': 'btn-success',
            }
        elif role in [User.Roles.DG_QUALITY, User.Roles.COUNCIL_SECRETARY_GENERAL, User.Roles.COUNCIL_SECRETARY]:
            guidance['is_my_turn'] = True
            guidance['urgency_level'] = 'ACTION_REQUIRED'
            guidance['headline'] = 'الإشراف على دورة التحسين المستمر وتقارير المتابعة الدورية'
            guidance['tasks'] = [
                {'text': 'مراجعة خطة التحسين وتقارير الإنجاز الدورية وتنفيذ التحقق الميداني عند اللزوم.', 'done': False},
                {'text': 'رفع تقرير الإغلاق لمجلس الإدارة لاعتماد استمرارية الشهادة.', 'done': False},
            ]
            guidance['primary_btn'] = {
                'url': cycle_url,
                'label': 'إدارة دورة التحسين والمتابعة (6 مراحل)',
                'icon': 'fa-solid fa-sliders',
                'class': 'btn-primary',
            }
        else:
            guidance['is_my_turn'] = False
            guidance['urgency_level'] = 'COMPLETED'
            guidance['headline'] = 'الملف في مرحلة المتابعة الدورية والتحسين المستمر بعد نيل الاعتماد'
            guidance['tasks'] = [
                {'text': 'الشهادة مسجلة وخاضعة لدورة المتابعة والتحسين المستمر.', 'done': True},
            ]

    return guidance
