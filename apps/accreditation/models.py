from django.db import models
from django.conf import settings
from django.utils import timezone
from apps.standards.models import (
    AccreditationTrackType,
    StandardCategory,
    StandardIndicator,
    StandardRequiredEvidence,
    RubricEvaluationLevel,
)

class StageChoices(models.IntegerChoices):
    STAGE_1 = 1, 'المرحلة (أ): التقدم والتحقق من التأهل واتفاقية الدعم الفني والدفعة 1'
    STAGE_2 = 2, 'المرحلة (ب): الجاهزية للاعتماد، التقييم الذاتي، ولجنة التحقق (≤ 30 يوماً)'
    STAGE_3 = 3, 'المرحلة (ت): المراجعة المكتبية الفنية والتقرير الأولي (فريق مشكّل من رئيس المجلس ≤ 30 يوماً)'
    STAGE_4 = 4, 'المرحلة (ث): فريق المراجعين الخارجيين (التشكيل، إخطار الجامعة 7 أيام، الالتزامات الـ 8 والحقوق الـ 7)'
    STAGE_5 = 5, 'المرحلة (ج): الزيارة الميدانية للمراجعة الخارجية (الدفعة 2، الجدولة ≤ 3 أشهر، المدة والتمديد)'
    STAGE_6 = 6, 'المرحلة (ح): التقرير النهائي ذو الفصول الـ 4، لجنة المراجعة الفنية، رد الجامعة، والمحضر المشترك'
    STAGE_7 = 7, 'المرحلة (خ): الملف الجامع، قرار المجلس، الدفعة الثالثة (30%)، الشهادة والسجل الوطني'

class ApplicationStatus(models.TextChoices):
    # --- المرحلة (أ): التقدم والتحقق من التأهل، الدفعة الأولى، وإبرام اتفاقية الدعم الفني ---
    DRAFT = 'DRAFT', 'مسودة قيد الإعداد'
    PENDING_DEAN_APPROVAL = 'PENDING_DEAN_APPROVAL', 'بانتظار توقيع واعتماد عميد الكلية'
    PENDING_PRESIDENT_APPROVAL = 'PENDING_PRESIDENT_APPROVAL', 'بانتظار توقيع واعتماد رئيس الجامعة'
    PENDING_CHAIRMAN_REFERRAL_TO_DG = 'PENDING_CHAIRMAN_REFERRAL_TO_DG', 'وصل إلى رئيس المجلس — بانتظار الإحالة إلى مدير عام الاعتماد والتراخيص'
    PENDING_DG_APPLICATION_REVIEW = 'PENDING_DG_APPLICATION_REVIEW', 'محال لمدير عام الاعتماد والتراخيص — قيد الفحص والموافقة والتوقيع على الطلب'
    PENDING_CHAIRMAN_FINAL_APP_SIGN = 'PENDING_CHAIRMAN_FINAL_APP_SIGN', 'وافق ووقّع عليه مدير عام الاعتماد — بانتظار التوقيع النهائي لرئيس المجلس'
    PENDING_INSTALLMENT_1_PAYMENT = 'PENDING_INSTALLMENT_1_PAYMENT', 'بانتظار سداد الدفعة الأولى (30%) ومطابقة الشؤون المالية'
    PENDING_CHAIRMAN_INITIAL_DECISION = 'PENDING_CHAIRMAN_INITIAL_DECISION', 'تم سداد الدفعة الأولى - بانتظار قرار رئيس المجلس المبدئي'
    PENDING_AGREEMENT_PREPARATION = 'PENDING_AGREEMENT_PREPARATION', 'بانتظار إعداد اتفاقية الدعم الفني للتأهل للاعتماد (مدير عام الاعتماد والترخيص)'
    PENDING_AGREEMENT_CHAIRMAN_DISPATCH = 'PENDING_AGREEMENT_CHAIRMAN_DISPATCH', 'بانتظار مراجعة وإرسال الاتفاقية للجامعة (رئيس المجلس)'
    PENDING_AGREEMENT_UNIVERSITY_SIGN = 'PENDING_AGREEMENT_UNIVERSITY_SIGN', 'الاتفاقية لدى الجامعة للمراجعة وتوقيع رئيس الجامعة'
    PENDING_AGREEMENT_FINAL_SIGN = 'PENDING_AGREEMENT_FINAL_SIGN', 'وقّعها رئيس الجامعة - بانتظار التوقيع النهائي لرئيس المجلس'
    AGREEMENT_EXPIRED_CANCELLED = 'AGREEMENT_EXPIRED_CANCELLED', 'لاغية تلقائياً لانتهاء مدة اتفاقية الدعم الفني (6–9 أشهر + التمديد)'

    # --- حالات تاريخية محفوظة للتوافق مع السجلات السابقة ---
    PENDING_REVIEW = 'PENDING_REVIEW', 'تم الإرسال لمدير عام الاعتماد والتراخيص (مسار سابق)'
    PENDING_FINANCE_ESTIMATION = 'PENDING_FINANCE_ESTIMATION', 'محال للشؤون المالية (مسار سابق)'
    PENDING_DG_FINAL_DECISION = 'PENDING_DG_FINAL_DECISION', 'بانتظار قرار مدير عام الاعتماد (مسار سابق)'
    PRESIDENT_ENDORSED = 'PRESIDENT_ENDORSED', 'معتمد ومصادق عليه من رئيس الجامعة'
    ACCEPTED_PENDING_SELF_EVALUATION = 'ACCEPTED_PENDING_SELF_EVALUATION', 'تم توقيع الاتفاقية وفتح المرحلة (ب) للتقييم الذاتي'

    # --- المرحلة (ب): التقييم الذاتي والشواهد ولجنة التحقق من الجاهزية (≤ 30 يوماً) ---
    SELF_EVALUATION_IN_PROGRESS = 'SELF_EVALUATION_IN_PROGRESS', 'التقييم الذاتي وتجميع الشواهد قيد الإعداد (ب)'
    SELF_EVALUATION_SUBMITTED = 'SELF_EVALUATION_SUBMITTED', 'تم تسليم التقييم الذاتي والشواهد رسمياً'
    SSR_SUBMITTED_TO_CHAIRMAN = 'SSR_SUBMITTED_TO_CHAIRMAN', 'ملف التقييم الذاتي والشواهد لدى رئيس المجلس لتشكيل/إحالة لجنة التحقق (ب)'
    INITIAL_READINESS_CHECK = 'INITIAL_READINESS_CHECK', 'قيد التحقق من الجاهزية لدى لجنة التحقق (≤ 30 يوماً — ب)'
    READINESS_PENDING_CHAIRMAN_APPROVAL = 'READINESS_PENDING_CHAIRMAN_APPROVAL', 'توصية لجنة التحقق من الجاهزية مرفوعة لرئيس المجلس للاعتماد (ب)'
    READINESS_DEFICIENCY_RETURNED = 'READINESS_DEFICIENCY_RETURNED', 'تأجيل السير لاستكمال نواقص الجاهزية (≤ 3 أشهر / ≤ 6 أشهر — ب)'
    INELIGIBLE_1Y_COOLDOWN = 'INELIGIBLE_1Y_COOLDOWN', 'عدم أهلية المؤسسة حالياً — فرصة عام للتأهيل وإعادة التقدم لاتفاقية الدعم الفني (ص58)'

    # --- المرحلة (ت): المراجعة المكتبية الفنية والتقرير الأولي (فريق مشكّل من رئيس المجلس ≤ 30 يوماً) ---
    PENDING_DESK_REVIEW_TEAM_FORMATION = 'PENDING_DESK_REVIEW_TEAM_FORMATION', 'اعتمدت الجاهزية — بانتظار تشكيل رئيس المجلس لفريق المراجعة المكتبية (ت)'
    TECHNICAL_DESK_REVIEW = 'TECHNICAL_DESK_REVIEW', 'قيد الفحص والمراجعة المكتبية الفنية من فريق المراجعة المشكّل من رئيس المجلس (ت)'
    PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN = 'PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN', 'تم تسليم التقرير الأولي للمراجعة المكتبية إلى رئيس المجلس (جاهز للمرحلة ث)'
    PRELIMINARY_REPORT_ISSUED = 'PRELIMINARY_REPORT_ISSUED', 'صدر التقرير الأولي للمراجعة المكتبية (مهلة استكمال ملاحظات الجامعة)'

    # --- المرحلة (ث): تشكيل فريق المراجعين الخارجيين، إخطار المؤسسة (7 أيام)، والتكليف ---
    PANEL_PROPOSED_TO_CHAIRMAN = 'PANEL_PROPOSED_TO_CHAIRMAN', 'تم رفع مقترح فريق المراجعين الخارجيين لرئيس المجلس (ث)'
    PANEL_PENDING_BOARD_APPROVAL = 'PANEL_PENDING_BOARD_APPROVAL', 'مقترح فريق المراجعين الخارجيين معروض للتصويت في جلسة المجلس (ث)'
    PANEL_REPLACEMENT_REQUIRED = 'PANEL_REPLACEMENT_REQUIRED', 'مطلوب استبدال عضو/أعضاء مرفوضين أو مقبول الاعتراض عليهم (ث)'
    PANEL_PENDING_COI = 'PANEL_PENDING_COI', 'بانتظار إخطار الجامعة (7 أيام) وقبول التكليف وتوقيع إقرار النزاهة والالتزامات الـ 8 (ث)'

    # --- المرحلة (ج): الدفعة الثانية والزيارة الميدانية للمراجعة الخارجية ---
    PENDING_INSTALLMENT_2_PAYMENT = 'PENDING_INSTALLMENT_2_PAYMENT', 'بانتظار سداد الدفعة الثانية (40%) ومطابقة الشؤون المالية قبل الزيارة (ج)'
    PENDING_VISIT_PLAN = 'PENDING_VISIT_PLAN', 'تم سداد الدفعة الثانية - بانتظار جدولة خطة الزيارة الميدانية ≤ 3 أشهر (ج)'
    SITE_VISIT_SCHEDULED = 'SITE_VISIT_SCHEDULED', 'الزيارة الميدانية مجدولة ومبلّغة للفريق والجامعة (ج)'
    SITE_VISIT_COMPLETED = 'SITE_VISIT_COMPLETED', 'اكتملت الزيارة الميدانية وجارٍ إعداد التقرير النهائي ذي الفصول الأربعة خلال 14 يوماً (ج ← ح)'
    DRAFT_REPORT_ISSUED = 'DRAFT_REPORT_ISSUED', 'صدرت مسودة تقرير الزيارة الميدانية'
    WAITING_INSTITUTION_RESPONSE = 'WAITING_INSTITUTION_RESPONSE', 'بانتظار رد المؤسسة على التوصيات / مسودة التقرير (ح)'
    RESPONSE_SUBMITTED = 'RESPONSE_SUBMITTED', 'تم استلام رد المؤسسة وجاهز للمناقشة المشتركة والمحضر المشترك (ح)'

    # --- المرحلة (ح): التقرير النهائي ذو الفصول الأربعة، لجنة المراجعة الفنية، رد الجامعة، والمحضر المشترك ---
    TECH_REVIEW_AND_UNI_REPLY_PENDING = 'TECH_REVIEW_AND_UNI_REPLY_PENDING', 'التقرير النهائي (4 فصول) لدى رئيس المجلس ولجنة المراجعة الفنية ومخاطبة الجامعة بالتوصيات (ح)'
    FINAL_REPORT_READY = 'FINAL_REPORT_READY', 'اكتمل التقرير النهائي والمراجعة الفنية والمحضر المشترك — جاهز للملف الجامع (ح ← خ)'

    # --- المرحلة (خ): الملف الجامع، القرار النهائي، الدفعة الثالثة، الشهادة والسجل الوطني ---
    COMPREHENSIVE_DOSSIER_READY = 'COMPREHENSIVE_DOSSIER_READY', 'اكتمل الملف الجامع وأُرسل لرئيس المجلس (خ)'
    IN_COUNCIL_REVIEW = 'IN_COUNCIL_REVIEW', 'الملف الجامع معروض على جلسة المجلس للتصويت والقرار النهائي (خ)'
    PENDING_INSTALLMENT_3_PAYMENT = 'PENDING_INSTALLMENT_3_PAYMENT', 'صدر قرار المنح - بانتظار سداد الدفعة الثالثة (30%) وبراءة الذمة لإصدار الشهادة (خ)'
    CERTIFICATE_ISSUED = 'CERTIFICATE_ISSUED', 'تم استيفاء الدفعة الثالثة وإصدار شهادة الاعتماد الرسمية (خ)'
    FULL_ACCREDITATION = 'FULL_ACCREDITATION', 'حاصل على الاعتماد الكامل (7 سنوات — دليل أبريل 2022م)'
    CONDITIONAL_ACCREDITATION = 'CONDITIONAL_ACCREDITATION', 'حاصل على الاعتماد المشروط'
    DENIED = 'DENIED', 'تأجيل أو رفض الاعتماد'

    # --- حالات مساندة / تاريخية ---
    REJECTED = 'REJECTED', 'طلب اعتماد مرفوض'
    SUBMITTED = 'SUBMITTED', 'تم التقديم رسمياً للأمانة'
    DESK_UNDER_REVIEW = 'DESK_UNDER_REVIEW', 'قيد الفحص المكتبي'
    DESK_DEFICIENCY = 'DESK_DEFICIENCY', 'نقص وثائق مطلوب استكماله'
    DESK_ACCEPTED = 'DESK_ACCEPTED', 'مستوفي للشروط والأهلية'
    REFERRED_TO_EVALUATION = 'REFERRED_TO_EVALUATION', 'محال لإدارة الاعتماد والمراجعة الخارجية'
    FINANCIAL_CLEARED = 'FINANCIAL_CLEARED', 'مستوفي السداد والإبراء المالي'
    PANEL_ASSIGNED = 'PANEL_ASSIGNED', 'تم تشكيل واعتماد لجنة التقييم الخارجي'


class AccreditationApplication(models.Model):
    application_number = models.CharField(max_length=50, unique=True, verbose_name='رقم الطلب الرسمي')
    track = models.CharField(
        max_length=30,
        choices=AccreditationTrackType.choices,
        verbose_name='نوع ومسار الاعتماد'
    )
    institution = models.ForeignKey(
        'institutions.Institution',
        on_delete=models.CASCADE,
        related_name='accreditation_applications',
        verbose_name='المؤسسة المتقدمة'
    )
    college = models.ForeignKey(
        'institutions.College',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='accreditation_applications',
        verbose_name='الكلية المعنية بالطلب'
    )
    program = models.ForeignKey(
        'institutions.AcademicProgram',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='program_applications',
        verbose_name='البرنامج الأكاديمي المعني (في حال الاعتماد البرامجي أو الطبي)'
    )
    applicant_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='submitted_applications',
        verbose_name='المسؤول مقدم الطلب'
    )
    standard_version = models.ForeignKey(
        'standards.StandardVersion',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='applications',
        verbose_name='إصدار المعايير المطبق على الطلب'
    )
    academic_year = models.CharField(max_length=20, default='2025/2026', verbose_name='العام الأكاديمي')
    current_stage = models.IntegerField(
        choices=StageChoices.choices,
        default=StageChoices.STAGE_1,
        verbose_name='المرحلة الحالية من دورة العمل'
    )
    status = models.CharField(
        max_length=55,
        choices=ApplicationStatus.choices,
        default=ApplicationStatus.DRAFT,
        verbose_name='حالة الطلب التفصيلية'
    )
    submission_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ التقديم الرسمي')
    
    # Pricing & Acceptance by Council Board
    cost_amount = models.DecimalField(max_digits=12, decimal_places=2, null=True, blank=True, verbose_name='تكلفة الاعتماد المعتمدة (ريال يمني/دولار)')
    cost_currency = models.CharField(max_length=15, default='YER', verbose_name='العملة')
    cost_breakdown_notes = models.TextField(blank=True, verbose_name='تفاصيل وبنود تكلفة الاعتماد')
    council_approval_notes = models.TextField(blank=True, verbose_name='رسالة وتوجيهات المجلس للمؤسسة عند القبول')
    
    # Rejection by Council Board
    rejection_reason = models.TextField(blank=True, verbose_name='سبب رفض الطلب الرسمي')
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_applications',
        verbose_name='المسؤول المراجع بالمجلس'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مراجعة وقرار الطلب')

    # College Dean Endorsement (توقيع واعتماد عميد الكلية - للجامعات متعددة الكليات)
    dean_endorsed = models.BooleanField(default=False, verbose_name='موقّع ومعتمد من عميد الكلية')
    dean_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dean_endorsed_applications',
        verbose_name='عميد الكلية الموقّع'
    )
    dean_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع عميد الكلية')
    dean_decree_ref = models.CharField(max_length=150, blank=True, verbose_name='رقم قرار / إحالة عميد الكلية')
    dean_notes = models.TextField(blank=True, verbose_name='ملاحظات وتوصية عميد الكلية')

    # University President Sovereign Endorsement
    president_endorsed = models.BooleanField(default=False, verbose_name='معتمد وموقع من رئيس الجامعة')
    president_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='endorsed_applications',
        verbose_name='رئيس الجامعة المعتمد'
    )
    president_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد رئيس الجامعة')
    president_decree_ref = models.CharField(max_length=150, blank=True, verbose_name='قرار / تفويض رئيس الجامعة')

    # DG Accreditation Verification & Referral to Finance (تحقق مدير عام الاعتماد وإحالته للمالية)
    dg_verified_signatures = models.BooleanField(default=False, verbose_name='تم التحقق من التوقيعات واستيفاء التقرير')
    referred_to_finance_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='finance_referred_applications',
        verbose_name='محال للمالية بواسطة (مدير عام الاعتماد)'
    )
    referred_to_finance_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإحالة للشؤون المالية')
    dg_finance_referral_notes = models.TextField(blank=True, verbose_name='ملاحظات مدير عام الاعتماد عند الإحالة للمالية')

    # DG Finance & Admin Cost Determination (تحديد التكلفة المالية بواسطة مدير عام الشؤون المالية والإدارية)
    finance_cost_determined = models.BooleanField(default=False, verbose_name='تم تحديد التكلفة من الشؤون المالية')
    finance_estimated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='finance_estimated_applications',
        verbose_name='محدّد التكلفة (مدير عام الشؤون المالية)'
    )
    finance_estimated_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تحديد التكلفة المالية')

    # Phase 2: DG Accreditation Referral of SSR + Evidences + App Report to DG Evaluation
    referred_to_evaluation_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='evaluation_referred_applications',
        verbose_name='محال للتقييم الخارجي بواسطة (مدير عام الاعتماد)'
    )
    referred_to_evaluation_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإحالة لمدير عام التقييم')
    dg_evaluation_referral_notes = models.TextField(blank=True, verbose_name='ملاحظات مدير عام الاعتماد عند الإحالة للتقييم الخارجي')

    # Contact & Additional Details
    contact_person_name = models.CharField(max_length=150, blank=True, verbose_name='اسم مسؤول التواصل')
    contact_phone = models.CharField(max_length=50, blank=True, verbose_name='هاتف مسؤول التواصل')
    contact_email = models.EmailField(blank=True, verbose_name='البريد الإلكتروني لمسؤول التواصل')
    notes = models.TextField(blank=True, verbose_name='ملاحظات وبيانات إضافية')
    initial_license_document = models.FileField(upload_to='applications/licenses/%Y/', blank=True, null=True, verbose_name='وثيقة الترخيص أو قرار الإنشاء')
    linked_license = models.ForeignKey(
        'institutions.HigherEducationLicense',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='accreditation_applications',
        verbose_name='شهادة الترخيص الوزاري المرتبطة (من خزنة التراخيص)'
    )

    # --- ضوابط الأهلية التنظيمية قبل التقديم (الترخيص النهائي وتخريج دفعة أولى) ---
    has_valid_final_license_confirmed = models.BooleanField(
        default=False,
        verbose_name='إقرار سريان الترخيص الوزاري النهائي'
    )
    graduated_first_cohort_confirmed = models.BooleanField(
        default=False,
        verbose_name='إقرار تخريج دفعة أولى على الأقل (للاعتماد البرامجي)'
    )
    first_cohort_graduation_year = models.CharField(
        max_length=20,
        blank=True,
        verbose_name='سنة تخرج الدفعة الأولى'
    )

    # --- دورة تجديد الاعتماد الأكاديمي (دليل أبريل 2022 ص66: الشهر الأول من السنة السابعة + تقرير آخر زيارة) ---
    is_renewal = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name='طلب تجديد اعتماد أكاديمي (دليل 2022 ص66)'
    )
    renewed_from_certificate = models.ForeignKey(
        'decisions.AccreditationCertificate',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='renewal_applications',
        verbose_name='شهادة الاعتماد السابقة محل التجديد'
    )
    last_accreditation_report_file = models.FileField(
        upload_to='applications/renewal_reports/%Y/',
        blank=True,
        null=True,
        verbose_name='تقرير آخر زيارة / اعتماد سابق (مرفق التجديد — ص66)'
    )
    renewal_window_checked_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ التحقق من نافذة التجديد (السنة السابعة)'
    )

    # --- أعلام استيفاء الدفعات المالية الثلاث الآلية (30% / 40% / 30%) ---
    installment_1_cleared = models.BooleanField(
        default=False,
        verbose_name='استيفاء الدفعة الأولى (30% عند تقديم الطلب)'
    )
    installment_2_cleared = models.BooleanField(
        default=False,
        verbose_name='استيفاء الدفعة الثانية (40% قبل الزيارة الميدانية)'
    )
    installment_3_cleared = models.BooleanField(
        default=False,
        verbose_name='استيفاء الدفعة الثالثة والأخيرة (30% قبل إصدار الشهادة)'
    )

    # --- قرار رئيس المجلس المبدئي (المرحلة الأولى) ---
    chairman_initial_decision_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chairman_initial_decisions',
        verbose_name='رئيس المجلس متخذ القرار المبدئي'
    )
    chairman_initial_decision_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ القرار المبدئي لرئيس المجلس'
    )
    chairman_initial_notes = models.TextField(
        blank=True,
        verbose_name='ملاحظات وتوجيهات رئيس المجلس عند القبول/الرفض أو التوقيع النهائي على الطلب'
    )

    # --- مسار المرحلة الأولى المنظّم: إحالة رئيس المجلس -> فحص وموافقة وتوقيع مدير عام الاعتماد -> توقيع رئيس المجلس النهائي ---
    chairman_referred_to_dg_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chairman_referred_apps_to_dg',
        verbose_name='رئيس المجلس المحيل للطلب إلى مدير عام الاعتماد'
    )
    chairman_referred_to_dg_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ إحالة رئيس المجلس للطلب إلى مدير عام الاعتماد'
    )
    chairman_referral_notes = models.TextField(
        blank=True,
        verbose_name='توجيه وملاحظات رئيس المجلس عند الإحالة لمدير عام الاعتماد'
    )
    dg_app_approved = models.BooleanField(
        default=False,
        verbose_name='موافقة وتوقيع مدير عام الاعتماد والتراخيص على تقرير الطلب'
    )
    dg_app_signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dg_signed_applications',
        verbose_name='مدير عام الاعتماد والتراخيص الموقّع على الطلب'
    )
    dg_app_signed_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ موافقة وتوقيع مدير عام الاعتماد والتراخيص على الطلب'
    )
    dg_app_review_notes = models.TextField(
        blank=True,
        verbose_name='نتائج فحص وملاحظات مدير عام الاعتماد والتراخيص على تقرير الطلب'
    )

    # --- بيانات «بروفايل البرنامج الأكاديمي» (ملف Word الرسمي) المعبأة ضمن طلب الاعتماد ---
    program_profile_data = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='بيانات بروفايل البرنامج الأكاديمي (15 حقلاً أساسياً + تواريخ الدورة)'
    )

    # --- مهلة استكمال الجامعة بعد التقرير الأولي للمراجعة المكتبية (المرحلة الرابعة) ---
    desk_revision_deadline = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='الموعد النهائي لمهلة استكمال الجامعة بعد المراجعة المكتبية'
    )
    desk_revision_locked_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ إغلاق وتثبيت نسخة التقييم الذاتي قبل الزيارة الميدانية'
    )

    # --- الملف الجامع (المرحلة السادسة) ---
    comprehensive_dossier_ready_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ استكمال وإرسال الملف الجامع لرئيس المجلس'
    )
    comprehensive_dossier_notes = models.TextField(
        blank=True,
        verbose_name='مذكرة مدير عام الاعتماد والترخيص المرافقة للملف الجامع'
    )
    # دليل 2022 ص56 و ص58: خيار التأهل بقرار وزاري خاص + منسق المجلس مع المؤسسة
    ministerial_eligibility_decree_ref = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رقم وتاريخ القرار الوزاري الخاص بالتأهل للاعتماد (إن وُجد — ص56)'
    )
    ministerial_eligibility_decree_file = models.FileField(
        upload_to='accreditation/ministerial_decrees/%Y/',
        blank=True,
        null=True,
        verbose_name='مرفق القرار الوزاري الخاص بالتأهل (ص56)'
    )
    council_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='coordinated_accreditation_applications',
        verbose_name='منسق المجلس مع المؤسسة (قناة التواصل الرسمية لطلب الأدلة — ص58)'
    )

    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ إنشاء الطلب')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')

    class Meta:
        verbose_name = 'طلب اعتماد'
        verbose_name_plural = 'طلبات الاعتماد'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['institution', 'status'], name='idx_app_inst_stat'),
            models.Index(fields=['status', 'current_stage'], name='idx_app_stat_stg'),
            models.Index(fields=['-created_at'], name='idx_app_created'),
        ]

    def __str__(self):
        target = f"{self.program.name} ({self.institution.name})" if self.program else self.institution.name
        return f"[{self.application_number}] {self.get_track_display()} - {target}"

    @property
    def is_programmatic(self):
        return self.track in [AccreditationTrackType.PROGRAMMATIC, AccreditationTrackType.MEDICAL_PROGRAMMATIC]

    @property
    def is_medical(self):
        return self.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC

    @property
    def is_institutional(self):
        return self.track == AccreditationTrackType.INSTITUTIONAL

    @property
    def establishment_decree_number(self):
        """Safe property returning the institution's establishment decree number if present."""
        if self.institution and self.institution.decree_number:
            return self.institution.decree_number
        return ""

    @property
    def license_file(self):
        """Safe property alias for initial_license_document."""
        return self.initial_license_document

    @property
    def effective_college(self):
        """Returns the linked college directly or via the associated academic program."""
        if self.college_id:
            return self.college
        if self.program_id and self.program.college_id:
            return self.program.college
        return None

    @property
    def resolved_academic_sector(self):
        """Resolves the exact AcademicSector for this application (General / Medical / Engineering / Humanities / Postgrad)."""
        from apps.standards.models import AcademicSector
        if self.track == AccreditationTrackType.INSTITUTIONAL:
            return AcademicSector.GENERAL
        if self.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
            return AcademicSector.MEDICAL_HEALTH
        if self.program_id and self.program:
            if getattr(self.program, 'academic_sector', AcademicSector.GENERAL) != AcademicSector.GENERAL:
                return self.program.academic_sector
            if getattr(self.program, 'degree_level', '') in ('MASTER', 'PHD'):
                return AcademicSector.POSTGRADUATE
        return AcademicSector.GENERAL

    def get_applicable_categories(self):
        """
        Returns the exact active StandardCategory queryset bound to this application's
        `standard_version` (strictly isolating disciplinary sectors & versions!).
        Falls back cleanly to the active version for (track, resolved_academic_sector)
        or legacy track-based categories if no version is bound yet.
        """
        from apps.standards.models import StandardCategory, StandardVersion

        if self.standard_version_id:
            qs = StandardCategory.objects.filter(
                version_id=self.standard_version_id,
                is_active=True,
            ).prefetch_related('indicators').order_by('order', 'code')
            if qs.exists():
                return qs

        resolved_ver = StandardVersion.resolve_active_for(self.track, self.resolved_academic_sector)
        if resolved_ver:
            qs = StandardCategory.objects.filter(
                version=resolved_ver,
                is_active=True,
            ).prefetch_related('indicators').order_by('order', 'code')
            if qs.exists():
                return qs

        qs = StandardCategory.objects.filter(
            track=self.track,
            is_active=True,
        ).prefetch_related('indicators').order_by('order', 'code')
        if not qs.exists() and self.track == AccreditationTrackType.MEDICAL_PROGRAMMATIC:
            qs = StandardCategory.objects.filter(
                track=AccreditationTrackType.PROGRAMMATIC,
                is_active=True,
            ).prefetch_related('indicators').order_by('order', 'code')
        return qs

    def get_applicable_indicators(self):
        """Returns the exact ordered StandardIndicator queryset for this application's StandardVersion."""
        cats = self.get_applicable_categories()
        return StandardIndicator.objects.filter(
            category__in=cats
        ).select_related('category').order_by('category__order', 'order', 'code')

    @property
    def requires_dean_approval(self):
        """
        Determines whether this application must first be signed by a College Dean before going to the University President.
        - Single-college institutions (structure_type == SINGLE_COLLEGE): False (goes straight to University President).
        - Multi-college institutions (structure_type == MULTI_COLLEGE): True when linked to a college/program.
        """
        if not self.institution_id:
            return False
        if self.institution.structure_type == self.institution.StructureType.SINGLE_COLLEGE:
            return False
        return self.effective_college is not None

    @property
    def is_phase1_in_progress(self):
        return self.status in [
            ApplicationStatus.DRAFT,
            ApplicationStatus.PENDING_DEAN_APPROVAL,
            ApplicationStatus.PENDING_PRESIDENT_APPROVAL,
            ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG,
            ApplicationStatus.PENDING_DG_APPLICATION_REVIEW,
            ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN,
            ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
            ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION,
            ApplicationStatus.PENDING_AGREEMENT_PREPARATION,
            ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH,
            ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN,
            ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN,
            ApplicationStatus.PENDING_REVIEW,
            ApplicationStatus.PENDING_FINANCE_ESTIMATION,
            ApplicationStatus.PENDING_DG_FINAL_DECISION,
        ]

    @property
    def can_start_self_study(self):
        allowed_statuses = [
            ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
            ApplicationStatus.SELF_EVALUATION_SUBMITTED,
            ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN,
            ApplicationStatus.READINESS_DEFICIENCY_RETURNED,
            ApplicationStatus.PRELIMINARY_REPORT_ISSUED,
            ApplicationStatus.SUBMITTED,
            ApplicationStatus.DESK_UNDER_REVIEW,
            ApplicationStatus.DESK_DEFICIENCY,
            ApplicationStatus.DESK_ACCEPTED,
        ]
        return self.status in allowed_statuses


class SelfStudyReport(models.Model):
    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='self_study_report',
        verbose_name='طلب الاعتماد المرتبط'
    )
    executive_summary = models.TextField(verbose_name='الملخص التنفيذي للدراسة الذاتية')
    historical_background = models.TextField(blank=True, verbose_name='الخلفية التاريخية والتعريفية')
    internal_committee_names = models.TextField(verbose_name='أعضاء لجنة التقييم الذاتي الداخلية ورتبهم')
    methodology = models.TextField(blank=True, verbose_name='المنهجية المتبعة وآليات جمع وتحليل البيانات')
    strengths_overview = models.TextField(blank=True, verbose_name='أبرز نقاط القوة بحسب التقييم الداخلي')
    weaknesses_and_challenges = models.TextField(blank=True, verbose_name='التحديات ومواطن التحسين المطلوبة')
    has_program_labs = models.BooleanField(
        default=True,
        verbose_name='يتضمن البرنامج مختبرات/معامل تطبيقية (قاعدة إعادة توزيع المعيار 6)'
    )
    preliminary_data = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='الجداول التمهيدية والبيانات المؤسسية/البرامجية الرسمية (دليل 2021 / مارس 2022)'
    )
    # ضوابط إعداد وتسليم التقييم الذاتي (دليل 2022 ص57-58 — المرحلة ب)
    supervisory_committee_names = models.TextField(
        blank=True,
        verbose_name='اللجنة الإشرافية لإعداد دراسة التقييم الذاتي (ص57)'
    )
    executive_committee_names = models.TextField(
        blank=True,
        verbose_name='اللجنة التنفيذية وممثلو كل معيار من معايير الاعتماد (ص57)'
    )
    evidence_collection_schedule = models.TextField(
        blank=True,
        verbose_name='الجدول الزمني الدقيق لجمع الأدلة والشواهد وإعداد الدراسة (ص57)'
    )
    initial_results_discussion_summary = models.TextField(
        blank=True,
        verbose_name='توثيق مناقشة النتائج الأولية على أوسع نطاق (الإدارة، التدريس، الطلبة، الخريجون — ص57)'
    )
    hard_copies_5_delivered_confirmed = models.BooleanField(
        default=False,
        verbose_name='تأكيد تسليم خمس (5) نسخ ورقية مطبوعة للمجلس (ص58)'
    )
    electronic_copy_delivered_confirmed = models.BooleanField(
        default=False,
        verbose_name='تأكيد تسليم النسخة الإلكترونية ونسخة الشواهد والأدلة (ص58)'
    )
    president_data_accuracy_letter = models.TextField(
        blank=True,
        verbose_name='خطاب رئيس المؤسسة إلى رئيس المجلس يفيد بصحة كافة البيانات الواردة بالدراسة (ص58)'
    )
    president_accuracy_letter_file = models.FileField(
        upload_to='ssr/accuracy_letters/%Y/',
        blank=True,
        null=True,
        verbose_name='مرفق خطاب رئيس المؤسسة بصحة البيانات (PDF/صورة — ص58)'
    )
    ssr_submitted_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ التسليم الرسمي لدراسة التقييم الذاتي للمجلس (ضابط الـ 9 أشهر والـ 3 أشهر للزيارة)'
    )
    is_locked = models.BooleanField(default=False, verbose_name='مغلق بعد التسليم النهائي')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    @property
    def is_submitted(self):
        """Returns True if the self study report has been finalized and locked for submission."""
        return self.is_locked

    class Meta:
        verbose_name = 'تقرير الدراسة الذاتية (SSR)'
        verbose_name_plural = 'تقارير الدراسة الذاتية'

    def __str__(self):
        return f"دراسة ذاتية لطلب: {self.application.application_number}"


class SelfStudyIndicatorResponse(models.Model):
    class ComplianceLevel(models.TextChoices):
        MET = 'MET', 'مستوفى بالكامل'
        PARTIALLY_MET = 'PARTIALLY_MET', 'مستوفى جزئياً'
        NOT_MET = 'NOT_MET', 'غير مستوفى'
        INSUFFICIENT_EVIDENCE = 'INSUFFICIENT_EVIDENCE', 'غير متاح له دليل كافٍ'

    class InstitutionalLikertRating(models.IntegerChoices):
        VERY_WEAK = 1, '1 — ضعيفة جداً'
        WEAK = 2, '2 — ضعيفة'
        MODERATE = 3, '3 — متوسطة'
        STRONG = 4, '4 — قوية'
        VERY_STRONG = 5, '5 — قوية جداً'

    report = models.ForeignKey(
        SelfStudyReport,
        on_delete=models.CASCADE,
        related_name='indicator_responses',
        verbose_name='تقرير الدراسة الذاتية'
    )
    indicator = models.ForeignKey(
        StandardIndicator,
        on_delete=models.CASCADE,
        related_name='self_study_responses',
        verbose_name='المؤشر'
    )
    compliance_level = models.CharField(
        max_length=30,
        choices=ComplianceLevel.choices,
        default=ComplianceLevel.MET,
        verbose_name='مستوى تحقق المتطلب (المسار البرامجي)'
    )
    institutional_likert_rating = models.PositiveSmallIntegerField(
        choices=InstitutionalLikertRating.choices,
        null=True,
        blank=True,
        verbose_name='التقدير الخماسي للمؤسسة (1 ضعيفة جداً ← 5 قوية جداً — دليل المؤسسي مارس 2022 ص13)'
    )
    justification = models.TextField(blank=True, verbose_name='التبرير وشرح واقع المؤسسة')
    strengths = models.TextField(blank=True, verbose_name='نقاط القوة')
    gaps_and_weaknesses = models.TextField(blank=True, verbose_name='جوانب القصور والفجوات')
    corrective_actions = models.TextField(blank=True, verbose_name='الإجراءات التصحيحية وخطط التحسين')
    responsible_party = models.CharField(max_length=150, blank=True, verbose_name='المسؤول عن التنفيذ')
    target_completion_date = models.DateField(null=True, blank=True, verbose_name='الموعد المستهدف للتحسين')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'تقييم مؤشر في الدراسة الذاتية'
        verbose_name_plural = 'تقييمات مؤشرات الدراسة الذاتية'
        unique_together = ('report', 'indicator')

    def save(self, *args, **kwargs):
        if self.institutional_likert_rating in (1, 2, 3, 4, 5):
            if self.institutional_likert_rating >= 4:
                self.compliance_level = self.ComplianceLevel.MET
            elif self.institutional_likert_rating == 3:
                self.compliance_level = self.ComplianceLevel.PARTIALLY_MET
            else:
                self.compliance_level = self.ComplianceLevel.NOT_MET
        super().save(*args, **kwargs)

    def __str__(self):
        if self.institutional_likert_rating:
            return f"{self.indicator.code} - {self.get_institutional_likert_rating_display()}"
        return f"{self.indicator.code} - {self.get_compliance_level_display()}"


class SelfStudyEvidenceChecklistItem(models.Model):
    """
    قائمة تحقق الشواهد المرجعية الرسمية المرقّمة لكل طلب اعتماد:
    - تعبئ الجامعة: (متوفر / غير متوفر / لا ينطبق + رقم المرفق + ملف الشاهد).
    - تطابق لجنة المقيمين الخارجيين: (مطابق ✓ / غير مطابق ✗ + ملاحظات اللجنة).
    """
    class AvailabilityStatus(models.TextChoices):
        AVAILABLE = 'AVAILABLE', 'متوفر'
        NOT_AVAILABLE = 'NOT_AVAILABLE', 'غير متوفر'
        NOT_APPLICABLE = 'NOT_APPLICABLE', 'لا ينطبق'

    class ReviewerMatchStatus(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار المطابقة'
        MATCHED = 'MATCHED', 'مطابق ✓'
        NOT_MATCHED = 'NOT_MATCHED', 'غير مطابق ✗'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='evidence_checklist_items',
        verbose_name='طلب الاعتماد'
    )
    required_evidence = models.ForeignKey(
        StandardRequiredEvidence,
        on_delete=models.CASCADE,
        related_name='application_checklist_items',
        verbose_name='الشاهد المرجعي الرسمي'
    )
    availability = models.CharField(
        max_length=20,
        choices=AvailabilityStatus.choices,
        default=AvailabilityStatus.NOT_AVAILABLE,
        verbose_name='حالة التوفر (تعبأ من الجامعة)'
    )
    attachment_ref = models.CharField(
        max_length=80,
        blank=True,
        verbose_name='رقم المرفق / رمز الحفظ في ملف الجامعة'
    )
    evidence_file = models.FileField(
        upload_to='evidences/checklist/%Y/%m/',
        blank=True,
        null=True,
        verbose_name='ملف الشاهد المرفق (اختياري)'
    )
    university_notes = models.TextField(blank=True, verbose_name='ملاحظات الجامعة')
    reviewer_match = models.CharField(
        max_length=20,
        choices=ReviewerMatchStatus.choices,
        default=ReviewerMatchStatus.PENDING,
        verbose_name='مطابقة لجنة المقيمين الخارجيين (مطابق ✓ / غير مطابق ✗)'
    )
    reviewer_notes = models.TextField(blank=True, verbose_name='ملاحظات لجنة المقيمين الخارجيين')
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_checklist_evidences',
        verbose_name='المقيم المطابق'
    )
    verified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ المطابقة')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'بند قائمة تحقق الشواهد الرسمية'
        verbose_name_plural = 'قوائم تحقق الشواهد الرسمية'
        unique_together = ('application', 'required_evidence')
        ordering = ['required_evidence__category__order', 'required_evidence__order']
        indexes = [
            models.Index(fields=['application', 'reviewer_match'], name='idx_chk_app_match'),
        ]

    def __str__(self):
        return f"{self.application.application_number} | {self.required_evidence.code} ({self.get_availability_display()})"


class EvidenceDocument(models.Model):
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='evidences',
        verbose_name='طلب الاعتماد'
    )
    indicator = models.ForeignKey(
        StandardIndicator,
        on_delete=models.CASCADE,
        related_name='uploaded_evidences',
        verbose_name='المؤشر المرتبط بالشاهد'
    )
    code = models.CharField(max_length=50, verbose_name='رمز الشاهد / الوثيقة')
    title = models.CharField(max_length=255, verbose_name='عنوان الشاهد والدليل الثبوتي')
    description = models.TextField(blank=True, verbose_name='شرح الدليل ومحتواه')
    document_file = models.FileField(upload_to='evidences/%Y/%m/', blank=True, null=True, verbose_name='الملف المرفق')
    sha256_hash = models.CharField(max_length=64, blank=True, verbose_name='البصمة الرقمية للتحقق SHA-256')
    file_size_bytes = models.BigIntegerField(default=0, verbose_name='حجم الملف (بايت)')
    mime_type = models.CharField(max_length=100, blank=True, verbose_name='نوع الملف')
    is_verified = models.BooleanField(default=True, verbose_name='متحقق من سلامة البصمة')
    external_url = models.URLField(blank=True, verbose_name='رابط إلكتروني خارجي (إن وجد)')
    uploaded_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الرفع')

    class Meta:
        verbose_name = 'وثيقة شاهد / دليل ثبوتي'
        verbose_name_plural = 'شواهد وأدلة الاعتماد'
        ordering = ['indicator__category__order', 'indicator__order', 'code']

    def save(self, *args, **kwargs):
        if self.document_file and not self.sha256_hash:
            try:
                import hashlib
                hasher = hashlib.sha256()
                for chunk in self.document_file.chunks():
                    hasher.update(chunk)
                self.sha256_hash = hasher.hexdigest()
                self.file_size_bytes = self.document_file.size
            except Exception:
                pass
        super().save(*args, **kwargs)

    def __str__(self):
        return f"[{self.code}] {self.title} - مؤشر ({self.indicator.code})"


class DeskReviewEvaluation(models.Model):
    class DeskDecision(models.TextChoices):
        ACCEPTED = 'ACCEPTED', 'استيفاء الشروط والموافقة على الانتقال للتقييم الميداني'
        NEEDS_COMPLETION = 'NEEDS_COMPLETION', 'وجود نواقص واستيفاءات مطلوبة قبل الاستمرار'
        REJECTED = 'REJECTED', 'عدم استيفاء شروط الأهلية والحد الأدنى ورفض الطلب'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='desk_reviews',
        verbose_name='طلب الاعتماد'
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='conducted_desk_reviews',
        verbose_name='عضو الفريق الفني للمجلس'
    )
    decision = models.CharField(
        max_length=25,
        choices=DeskDecision.choices,
        default=DeskDecision.NEEDS_COMPLETION,
        verbose_name='قرار الفحص المكتبي الأولي'
    )
    formal_criteria_met = models.BooleanField(default=True, verbose_name='استيفاء المعايير الشكلية والتنظيمية')
    completeness_percentage = models.PositiveIntegerField(default=75, verbose_name='نسبة اكتمال الوثائق والأدلة (%)')
    technical_remarks = models.TextField(verbose_name='ملاحظات الفحص المكتبي الموضوعية')
    deficiencies_requested = models.TextField(blank=True, verbose_name='قائمة النواقص المطلوب من المؤسسة استكمالها')
    institution_feedback = models.TextField(blank=True, verbose_name='إفادة وتوضيح المؤسسة حول استكمال النواقص')
    is_completed = models.BooleanField(default=False, verbose_name='تم إنجاز واعتماد الفحص')
    reviewed_at = models.DateTimeField(auto_now=True, verbose_name='تاريخ المراجعة')

    class Meta:
        verbose_name = 'فحص مكتبي أولي'
        verbose_name_plural = 'الفحوصات المكتبية الأولية'

    def __str__(self):
        return f"فحص مكتبي ({self.application.application_number}) - {self.get_decision_display()}"


class ReviewTeam(models.Model):
    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='review_team',
        verbose_name='طلب الاعتماد'
    )
    decree_number = models.CharField(max_length=100, verbose_name='رقم وتاريخ قرار تشكيل اللجنة الصادر من الأمانة العامة')
    formation_date = models.DateField(verbose_name='تاريخ التشكيل الرسمي')
    chairperson = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='chaired_panels',
        verbose_name='رئيس فريق المراجعة والتقييم'
    )
    dossier_dispatched_to_team = models.BooleanField(
        default=False,
        verbose_name='تم إرسال خطة الزيارة والتقييم الذاتي والشواهد للفريق'
    )
    dossier_dispatched_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال خطة الزيارة والملفات للفريق')
    dossier_dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dispatched_review_teams',
        verbose_name='مُرسِل خطة الزيارة والملفات (مدير عام التقييم)'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'لجنة المراجعة والتقييم الخارجي'
        verbose_name_plural = 'لجان المراجعة والتقييم الخارجي'

    def __str__(self):
        return f"لجنة المراجعة الخارجية لطلب ({self.application.application_number})"


class ReviewTeamMember(models.Model):
    class PanelRole(models.TextChoices):
        CHAIRPERSON = 'CHAIRPERSON', 'رئيس الفريق'
        QUALITY_EXPERT = 'QUALITY_EXPERT', 'خبير ومحكّم ضمان جودة'
        SUBJECT_SPECIALIST = 'SUBJECT_SPECIALIST', 'خبير ومحكّم في التخصص الدقيق'
        RAPPORTEUR = 'RAPPORTEUR', 'مقرر الفريق'

    team = models.ForeignKey(
        ReviewTeam,
        on_delete=models.CASCADE,
        related_name='members',
        verbose_name='فريق المراجعة'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='team_memberships',
        verbose_name='المحكّم / الخبير'
    )
    role_in_team = models.CharField(
        max_length=30,
        choices=PanelRole.choices,
        default=PanelRole.QUALITY_EXPERT,
        verbose_name='المهمة داخل الفريق'
    )
    conflict_of_interest_signed = models.BooleanField(
        default=False,
        verbose_name='تم توقيع إقرار النزاهة وعدم تعارض المصالح'
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'عضو لجنة التقييم الخارجي'
        verbose_name_plural = 'أعضاء لجنة التقييم الخارجي'
        unique_together = ('team', 'user')

    def __str__(self):
        return f"{self.user} - {self.get_role_in_team_display()}"


class IndicatorEvaluationScore(models.Model):
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='indicator_scores',
        verbose_name='طلب الاعتماد'
    )
    indicator = models.ForeignKey(
        StandardIndicator,
        on_delete=models.CASCADE,
        related_name='scores',
        verbose_name='المؤشر'
    )
    evaluator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='given_scores',
        verbose_name='المحكّم المقيم'
    )
    score_level = models.CharField(
        max_length=25,
        choices=RubricEvaluationLevel.choices,
        default=RubricEvaluationLevel.SUBSTANTIALLY_MET,
        verbose_name='درجة الاستيفاء وفق سلم التقدير'
    )
    awarded_score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='الدرجة المستحقة الرقمية للمؤشر (من الدرجة النهائية)'
    )
    # أدوات التحقق الأربع للجنة المقيمين الخارجيين (دليل 2021 ومارس 2022)
    source_document_review = models.BooleanField(default=False, verbose_name='فحص الوثائق')
    source_observation = models.BooleanField(default=False, verbose_name='ملاحظة')
    source_individual_interview = models.BooleanField(default=False, verbose_name='مقابلة فردية')
    source_group_interview = models.BooleanField(default=False, verbose_name='مقابلة جماعية')
    attachment_ref = models.CharField(max_length=80, blank=True, verbose_name='رقم المرفق الذي تم فحصه')
    strengths = models.TextField(blank=True, verbose_name='نقاط القوة المرصودة')
    weaknesses = models.TextField(blank=True, verbose_name='نقاط الضعف وفرص التحسين')
    evidence_verification_notes = models.TextField(blank=True, verbose_name='ملاحظات التحقق الميداني من الأدلة')
    evaluated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'تقييم مؤشر'
        verbose_name_plural = 'تقييمات المؤشرات'
        unique_together = ('application', 'indicator', 'evaluator')
        indexes = [
            models.Index(fields=['application', 'indicator'], name='idx_score_app_ind'),
        ]

    def __str__(self):
        return f"{self.indicator.code} - {self.get_score_level_display()} بواسطة ({self.evaluator.username})"


class StandardCategoryEvaluationSummary(models.Model):
    """
    خلاصة وتوصيات لجنة المقيمين الخارجيين لكل معيار رئيسي (دليل البرامجي 2021 والمؤسسي مارس 2022):
    تشمل الحكم اللفظي (مستوفٍ / مستوفٍ جزئياً / غير مستوفٍ) + نقاط القوة + نقاط الضعف + مقترحات التحسين.
    """
    class VerbalJudgment(models.TextChoices):
        MET = 'MET', 'مستوفٍ'
        PARTIALLY_MET = 'PARTIALLY_MET', 'مستوفٍ جزئياً'
        NOT_MET = 'NOT_MET', 'غير مستوفٍ'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='category_evaluation_summaries',
        verbose_name='طلب الاعتماد'
    )
    category = models.ForeignKey(
        StandardCategory,
        on_delete=models.CASCADE,
        related_name='application_evaluation_summaries',
        verbose_name='المعيار الرئيسي'
    )
    verbal_judgment = models.CharField(
        max_length=20,
        choices=VerbalJudgment.choices,
        default=VerbalJudgment.PARTIALLY_MET,
        verbose_name='الحكم اللفظي للجنة على المعيار'
    )
    strengths = models.TextField(blank=True, verbose_name='نقاط القوة للمعيار الرئيسي')
    weaknesses = models.TextField(blank=True, verbose_name='نقاط الضعف ومواطن القصور للمعيار')
    improvement_suggestions = models.TextField(blank=True, verbose_name='مقترحات التحسين للمعيار الرئيسي')
    committee_notes = models.TextField(blank=True, verbose_name='ملاحظات المقيمين الخارجيين الإجمالية على المعيار')
    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='authored_category_summaries',
        verbose_name='المقيّم المحرر للخلاصة'
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'خلاصة تقييم معيار رئيسي'
        verbose_name_plural = 'خلاصات تقييم المعايير الرئيسية'
        unique_together = ('application', 'category')
        ordering = ['category__order']

    def __str__(self):
        return f"{self.application.application_number} | {self.category.code} ({self.get_verbal_judgment_display()})"


class ExternalReviewReport(models.Model):
    class FinalRecommendation(models.TextChoices):
        FULL_ACCREDITATION = 'FULL_ACCREDITATION', 'التوصية بمنح الاعتماد الكامل (7 سنوات)'
        CONDITIONAL_ACCREDITATION = 'CONDITIONAL_ACCREDITATION', 'التوصية بمنح الاعتماد المشروط مع خطة تصحيحية'
        POSTPONE_OR_DENY = 'POSTPONE_OR_DENY', 'التوصية بتأجيل أو حجب الاعتماد لعدم استيفاء المتطلبات الأساسية'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='external_report',
        verbose_name='طلب الاعتماد'
    )
    # Draft Phase
    draft_executive_summary = models.TextField(verbose_name='الملخص التنفيذي لمسودة التقرير')
    draft_findings_per_standard = models.TextField(verbose_name='نتائج تقييم المعايير ونقاط القوة والضعف (مسودة)')
    draft_report_file = models.FileField(upload_to='reports/drafts/%Y/', blank=True, null=True, verbose_name='ملف مسودة التقرير الكامل')
    draft_sent_to_institution_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال المسودة للمؤسسة')
    response_deadline = models.DateField(null=True, blank=True, verbose_name='الموعد النهائي لحق الرد للمؤسسة')

    # Right to Reply Phase
    institution_reply_text = models.TextField(blank=True, verbose_name='رد وتوضيحات المؤسسة (حق الرد حول الأخطاء المادية)')
    institution_reply_file = models.FileField(upload_to='reports/replies/%Y/', blank=True, null=True, verbose_name='مرفقات رد المؤسسة')
    institution_reply_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تسليم رد المؤسسة')

    # Preliminary Findings Phase (المخرج 5: تقرير النتائج الأولية للتقييم الخارجي بعد الزيارة الميدانية وقبل التقرير النهائي)
    preliminary_summary = models.TextField(blank=True, verbose_name='الملخص التنفيذي للنتائج الأولية')
    preliminary_strengths = models.TextField(blank=True, verbose_name='نقاط القوة والممارسات الجيدة المرصودة')
    preliminary_gaps = models.TextField(blank=True, verbose_name='جوانب القصور والفجوات أو النواقص')
    preliminary_critical_issues = models.TextField(blank=True, verbose_name='الملاحظات الجوهرية المؤثرة في التوصية')
    preliminary_report_file = models.FileField(upload_to='reports/preliminary/%Y/', blank=True, null=True, verbose_name='ملف تقرير النتائج الأولية')
    preliminary_submitted_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد وتوثيق النتائج الأولية')

    # Final Report Phase
    team_response_to_reply = models.TextField(blank=True, verbose_name='موقف ومناقشة لجنة المحكمين حيال رد المؤسسة')
    final_report_text = models.TextField(blank=True, verbose_name='نص التقرير النهائي المعتمد')
    final_report_file = models.FileField(upload_to='reports/final/%Y/', blank=True, null=True, verbose_name='ملف التقرير النهائي النهائي المعتمد')
    final_recommendation = models.CharField(
        max_length=35,
        choices=FinalRecommendation.choices,
        default=FinalRecommendation.FULL_ACCREDITATION,
        verbose_name='التوصية الختامية لفريق التقييم الخارجي'
    )
    final_submitted_to_council_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الرفع النهائي للأمانة والمجلس')

    class Meta:
        verbose_name = 'تقرير المراجعة الخارجية والردود'
        verbose_name_plural = 'تقارير المراجعة الخارجية والردود'

    def __str__(self):
        return f"تقرير المراجعة الخارجية لطلب: {self.application.application_number}"


class ReviewerDeskReport(models.Model):
    """
    المخرج 2: تقرير المراجعة المكتبية الأولي (Preliminary Desk Review Report).
    يعده فريق التقييم الخارجي بعد دراسة الدراسة الذاتية والأدلة وقبل تنفيذ الزيارة الميدانية.
    """
    class ReportStatus(models.TextChoices):
        DRAFT = 'DRAFT', 'مسودة داخلية قيد الإعداد'
        SUBMITTED = 'SUBMITTED', 'مرفوع رسمياً للأمانة العامة والإدارة الفنية'
        APPROVED = 'APPROVED', 'معتمد للبدء في ترتيبات النزول الميداني'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='reviewer_desk_report',
        verbose_name='طلب الاعتماد'
    )
    author = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='authored_desk_reports',
        verbose_name='المحكّم المعد للتقرير / رئيس الفريق'
    )
    scope_and_basic_data = models.TextField(verbose_name='البيانات الأساسية ونطاق المراجعة')
    received_documents_analysis = models.TextField(verbose_name='قائمة الوثائق المستلمة ومدى كفايتها لكل معيار')
    desk_findings = models.TextField(verbose_name='نتائج فحص المعايير والمؤشرات المكتبية')
    identified_deficiencies = models.TextField(blank=True, verbose_name='النواقص والوثائق والمعلومات غير المتوفرة')
    clarification_inquiries = models.TextField(blank=True, verbose_name='الاستفسارات والأسئلة التي تحتاج إلى إجابات')
    critical_issues_for_visit = models.TextField(blank=True, verbose_name='الموضوعات الحرجة التي تحتاج إلى تحقق ميداني')
    visit_recommendations = models.TextField(blank=True, verbose_name='توصيات الزيارة الميدانية (المقابلات والمرافق المطلوبة)')
    report_file = models.FileField(upload_to='reports/desk_preliminary/%Y/', blank=True, null=True, verbose_name='ملف التقرير المكتبي الكامل')
    status = models.CharField(
        max_length=25,
        choices=ReportStatus.choices,
        default=ReportStatus.DRAFT,
        verbose_name='حالة التقرير المكتبي'
    )
    submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الرفع للأمانة العامة')
    # ضوابط المرحلة (ت) دليل 2022 ص58: مهلة ≤ 30 يوماً وتسليم التقرير الأولي مباشرة لرئيس المجلس
    received_ssr_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ استلام فريق المراجعة لوثائق التقرير الذاتي')
    preliminary_due_date = models.DateField(null=True, blank=True, verbose_name='آخر موعد لتسليم التقرير الأولي (≤ 30 يوماً من الاستلام — ص58)')
    submitted_to_chairman_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تسليم التقرير الأولي إلى رئيس المجلس')
    chairman_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_preliminary_desk_reports',
        verbose_name='رئيس المجلس المستلم للتقرير الأولي'
    )
    chairman_reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اطلاع وتوجيه رئيس المجلس')
    chairman_review_notes = models.TextField(blank=True, verbose_name='توجيهات وملاحظات رئيس المجلس على التقرير الأولي')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'تقرير المراجعة المكتبية الأولي للمحكمين'
        verbose_name_plural = 'تقارير المراجعة المكتبية الأولية للمحكمين'

    def __str__(self):
        return f"التقرير المكتبي الأولي لطلب ({self.application.application_number})"


class ReviewerClarificationRequest(models.Model):
    """
    المخرج 3: تقرير طلب الأدلة والاستفسارات الإضافية (Additional Evidence & Clarification Request).
    ينشئه فريق التحكيم الخارجي عند اكتشاف نواقص في الأدلة أو الحاجة لإيضاحات قبل أو أثناء الزيارة الميدانية.
    """
    class RequestStatus(models.TextChoices):
        DRAFT = 'DRAFT', 'مسودة داخلية للفريق'
        SUBMITTED_TO_COUNCIL = 'SUBMITTED_TO_COUNCIL', 'مرفوع للأمانة العامة لإحالته للجامعة'
        FORWARDED_TO_INSTITUTION = 'FORWARDED', 'محال رسمياً لمنسق المؤسسة التعليمية'
        REPLIED = 'REPLIED', 'تم تقديم الرد والوثائق من الجامعة'
        SATISFIED = 'SATISFIED', 'تم فحص الرد واعتماده من فريق التقييم'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='clarification_requests',
        verbose_name='طلب الاعتماد'
    )
    indicator = models.ForeignKey(
        StandardIndicator,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='clarification_requests',
        verbose_name='المعيار / المؤشر المرتبط'
    )
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='filed_clarifications',
        verbose_name='المحكّم مقدم الطلب'
    )
    document_name = models.CharField(max_length=255, verbose_name='اسم الوثيقة أو الإيضاح المطلوب')
    request_reason = models.TextField(verbose_name='سبب وضرورة طلب الوثيقة')
    inquiry_text = models.TextField(verbose_name='السؤال أو الاستفسار المطلوب توضيحه بالتفصيل')
    responsible_department = models.CharField(max_length=200, blank=True, verbose_name='الجهة أو العمادة المسؤولة عن الرد بالجامعة')
    deadline = models.DateField(null=True, blank=True, verbose_name='الموعد النهائي لتقديم المطلوب')
    status = models.CharField(
        max_length=30,
        choices=RequestStatus.choices,
        default=RequestStatus.DRAFT,
        verbose_name='حالة الطلب'
    )
    # رد الجامعة
    institution_response_text = models.TextField(blank=True, verbose_name='إيضاحات ورد الجامعة الرسمي')
    response_attachment = models.FileField(upload_to='clarifications/replies/%Y/', blank=True, null=True, verbose_name='الوثيقة أو المرفق التوضيحي')
    replied_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ استلام رد الجامعة')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'طلب دليل واستفسار إضافي'
        verbose_name_plural = 'طلبات الأدلة والاستفسارات الإضافية'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.application.application_number}] {self.document_name} ({self.get_status_display()})"


class ReviewerVisitMinutes(models.Model):
    """
    المخرج 4: محضر ونتائج الزيارة الميدانية (Site Visit Findings & Minutes).
    يوثق مجريات الزيارة الميدانية والمقابلات والمرافق المفحوصة والملاحظات الميدانية.
    """
    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='visit_minutes',
        verbose_name='طلب الاعتماد'
    )
    visit_schedule = models.ForeignKey(
        'site_visits.SiteVisitSchedule',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='minutes_records',
        verbose_name='جدول الزيارة المرتبط'
    )
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='recorded_visit_minutes',
        verbose_name='مقرر / رئيس الفريق المدوّن'
    )
    interviews_summary = models.TextField(verbose_name='محاضر وملخص المقابلات مع القيادات وهيئة التدريس والطلبة')
    facilities_inspected_summary = models.TextField(verbose_name='المرافق والمعامل والمكتبات التي تمت معاينتها')
    audited_records_summary = models.TextField(verbose_name='السجلات الأكاديمية ونماذج الاختبارات التي تم فحصها')
    field_observations = models.TextField(verbose_name='الملاحظات والنتائج الميدانية المباشرة')
    critical_findings_needing_verification = models.TextField(blank=True, verbose_name='المسائل التي تحتاج إلى تحقق إضافي')
    incidents_or_obstacles = models.TextField(blank=True, verbose_name='أي أحداث أو عوائق أثرت في عملية التقييم')
    minutes_document_file = models.FileField(upload_to='site_visits/minutes/%Y/', blank=True, null=True, verbose_name='ملف المحضر الموقّع')
    is_signed_by_chair = models.BooleanField(default=False, verbose_name='معتمد وموقع من رئيس الفريق')
    is_submitted_to_council = models.BooleanField(default=False, verbose_name='مرفوع رسمياً للأمانة العامة')
    submitted_at = models.DateTimeField(null=True, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'محضر ونتائج الزيارة الميدانية'
        verbose_name_plural = 'محاضر ونتائج الزيارات الميدانية'

    def __str__(self):
        return f"محضر الزيارة الميدانية لطلب ({self.application.application_number})"


class FinalExternalEvaluationReport(models.Model):
    """
    المخرج رقم (7): التقرير النهائي للتقييم الخارجي (Final External Evaluation Report).
    الوثيقة الفنية الختامية الكبرى لفريق المراجعين الخارجيين بعد انتهاء الزيارة واستلام رد المؤسسة وتصحيح الوقائع،
    وتتضمن الأقسام الاثنا عشر المنصوص عليها، وتمر بالمسار التنظيمي الخماسي المعتمد حتى مناقشة مجلس الإدارة.
    """
    class RecommendationType(models.TextChoices):
        FULL_ACCREDITATION = 'FULL_ACCREDITATION', 'التوصية بمنح الاعتماد الأكاديمي الكامل (7 سنوات)'
        CONDITIONAL_ACCREDITATION = 'CONDITIONAL_ACCREDITATION', 'التوصية بمنح الاعتماد الأكاديمي المشروط (سنتان مع خطة تحسين)'
        DENIAL_OR_POSTPONEMENT = 'DENIAL', 'التوصية بحجب أو تأجيل الاعتماد لعدم استيفاء المتطلبات الأساسية'

    class WorkflowStep(models.TextChoices):
        DRAFT = '1_DRAFT', '1. مسودة نهائية قيد الصياغة والتوافق بين أعضاء الفريق'
        SUBMITTED_TO_DG = '2_SUBMITTED_TO_DG', '2. أرسله رئيس الفريق إلى الإدارة العامة للاعتماد والتراخيص / التقييم'
        REGISTERED_AND_REFERRED = '3_REFERRED_TO_SECRETARIAT', '3. استلمته وسجلته الإدارة الفنية وأحالته للأمانة العامة'
        PREPARED_FOR_COUNCIL = '4_PREPARED_FOR_COUNCIL', '4. راجعته الأمانة العامة وأدرجته في جدول أعمال مجلس الإدارة'
        DISCUSSED_IN_COUNCIL = '5_DISCUSSED_IN_COUNCIL', '5. ناقشه مجلس الإدارة بحضور الفريق واستكمل إجراءات اتخاذ القرار'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='final_evaluation_report',
        verbose_name='طلب الاعتماد'
    )
    
    # 1. الغلاف والبيانات الأساسية
    cover_title = models.CharField(max_length=255, verbose_name='عنوان التقرير الختامي')
    academic_year = models.CharField(max_length=50, default='2025/2026', verbose_name='العام الأكاديمي')
    
    # 2. الملخص التنفيذي
    executive_summary = models.TextField(verbose_name='الملخص التنفيذي وخلاصة التقييم')
    
    # 3. فريق التقييم
    team_composition_and_expertise = models.TextField(verbose_name='بيان فريق التقييم وتخصصاتهم وخبراتهم ومهمة كل عضو')
    
    # 4. منهجية التقييم
    evaluation_methodology = models.TextField(verbose_name='منهجية التقييم وكيفية تنفيذ المراجعة وفحص الأدلة')
    
    # 5. نتائج المعايير
    standards_evaluation_results = models.TextField(verbose_name='نتائج تقييم جميع المعايير والمؤشرات الوطنية')
    
    # 6. تحليل الأدلة
    evidence_analysis = models.TextField(verbose_name='تحليل الأدلة والشواهد الثبوتية التي استند إليها الفريق')
    
    # 7. نقاط القوة
    key_strengths = models.TextField(verbose_name='نقاط القوة والممارسات الإيجابية المتميزة')
    
    # 8. أوجه القصور
    deficiencies_and_gaps = models.TextField(verbose_name='أوجه القصور والفجوات والملاحظات الحرجة')
    
    # 9. التوصيات الفنية
    actionable_recommendations = models.TextField(verbose_name='التوصيات الفنية والإجراءات التطويرية المطلوبة')
    
    # 10. الرأي الفني والتوصية الختامية
    technical_opinion = models.TextField(verbose_name='الرأي الفني المسبب للفريق وفق معايير الاعتماد')
    final_recommendation = models.CharField(
        max_length=40,
        choices=RecommendationType.choices,
        default=RecommendationType.FULL_ACCREDITATION,
        verbose_name='التوصية الختامية بالاعتماد'
    )
    
    # 11. المرفقات
    attachments_index = models.TextField(blank=True, verbose_name='فهرس المحاضر والأدلة والنماذج المرفقة')
    report_pdf_file = models.FileField(upload_to='reports/final_external/%Y/', blank=True, null=True, verbose_name='ملف التقرير النهائي المعتمد (PDF)')
    
    # 12. التوقيعات والاعتماد الرقمي
    is_signed_by_chair = models.BooleanField(default=False, verbose_name='توقيع واعتماد رئيس الفريق')
    chair_signature_date = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع رئيس الفريق')
    team_concurrence_confirmed = models.BooleanField(default=False, verbose_name='إقرار توافق ومصادقة أعضاء الفريق')
    
    # المسار التنظيمي الخماسي
    workflow_stage = models.CharField(
        max_length=40,
        choices=WorkflowStep.choices,
        default=WorkflowStep.DRAFT,
        verbose_name='المرحلة في المسار التنظيمي'
    )
    submitted_to_dg_at = models.DateTimeField(null=True, blank=True, verbose_name='1. تاريخ إرسال رئيس الفريق للإدارة الفنية')
    registered_by_dg_at = models.DateTimeField(null=True, blank=True, verbose_name='2. تاريخ تسجيل وإحالة الإدارة الفنية للأمانة')
    docketed_for_council_at = models.DateTimeField(null=True, blank=True, verbose_name='3. تاريخ إدراج الأمانة للتقرير في جدول أعمال المجلس')
    council_discussion_date = models.DateField(null=True, blank=True, verbose_name='4. تاريخ مناقشة المجلس للتقرير')
    council_discussion_notes = models.TextField(blank=True, verbose_name='5. محضر وملاحظات مناقشة المجلس بحضور الفريق')
    # ضوابط المرحلة (ح) دليل 2022 ص61–62: الفصول الأربعة الرسمية + مهلة الأسبوعين (14 يوماً) + مخاطبة الجامعة بالتوصيات وردها
    chapter_1_intro = models.TextField(
        blank=True,
        verbose_name='الفصل الأول: الوصف التعريفي للمؤسسة أو البرنامج (ص62)'
    )
    chapter_2_standards_compliance = models.TextField(
        blank=True,
        verbose_name='الفصل الثاني: تحديد مدى استيفاء المؤسسة أو البرنامج لمعايير الاعتماد (ص62)'
    )
    chapter_3_strengths_and_proposals = models.TextField(
        blank=True,
        verbose_name='الفصل الثالث: نتائج المراجعة ومواطن القوة والمقترحات التطويرية (ص62)'
    )
    chapter_4_accreditation_recommendations = models.TextField(
        blank=True,
        verbose_name='الفصل الرابع: توصيات الاعتماد الأكاديمي (ص62)'
    )
    delivery_deadline_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='آخر موعد لتسليم التقرير النهائي لرئيس المجلس (أسبوعان / 14 يوماً من انتهاء الزيارة — ص61)'
    )
    submitted_to_chairman_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ تسليم التقرير النهائي مباشرة إلى رئيس المجلس (ص61)'
    )
    council_sent_recommendations_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ مخاطبة المجلس للجامعة بالتوصيات الواردة في التقرير (ص61)'
    )
    council_recommendations_memo = models.TextField(
        blank=True,
        verbose_name='مخاطبة المجلس للجامعة بالتوصيات الواردة في التقرير النهائي'
    )
    uni_recommendations_reply_text = models.TextField(
        blank=True,
        verbose_name='رد الجامعة على التوصيات المرسلة من المجلس (ص62)'
    )
    uni_recommendations_reply_file = models.FileField(
        upload_to='reports/uni_rec_replies/%Y/',
        blank=True,
        null=True,
        verbose_name='مرفق رد الجامعة على توصيات التقرير النهائي'
    )
    uni_recommendations_reply_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ استلام المجلس لرد الجامعة على التوصيات (ص62)'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'التقرير النهائي للتقييم الخارجي (المخرج 7)'
        verbose_name_plural = 'التقارير النهائية للتقييم الخارجي (المخرج 7)'

    def __str__(self):
        return f"التقرير النهائي للتقييم الخارجي - {self.application.application_number} ({self.get_workflow_stage_display()})"


class DeskReviewChecklistItem(models.Model):
    class ItemStatus(models.TextChoices):
        MET = 'MET', 'مستوفى ومكتمل'
        DEFICIENT = 'DEFICIENT', 'ناقص / به ملاحظات'
        NOT_APPLICABLE = 'NOT_APPLICABLE', 'لا ينطبق'

    desk_review = models.ForeignKey(
        DeskReviewEvaluation,
        on_delete=models.CASCADE,
        related_name='checklist_items',
        verbose_name='الفحص المكتبي'
    )
    item_title = models.CharField(max_length=255, verbose_name='بند التحقق الشكلي / القانوني')
    regulatory_reference = models.CharField(max_length=150, blank=True, verbose_name='المرجع اللائحي أو القانوني')
    is_mandatory = models.BooleanField(default=True, verbose_name='متطلب إلزامي شرطي')
    status = models.CharField(
        max_length=20,
        choices=ItemStatus.choices,
        default=ItemStatus.MET,
        verbose_name='حالة الاستيفاء'
    )
    notes = models.TextField(blank=True, verbose_name='ملاحظات الفاحص الفني')
    checked_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'بند فحص مكتبي'
        verbose_name_plural = 'بنود الفحص المكتبي التفصيلية'

    def __str__(self):
        return f"{self.item_title} ({self.get_status_display()})"


class ApplicationStatusHistory(models.Model):
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='status_history',
        verbose_name='طلب الاعتماد'
    )
    from_stage = models.IntegerField(choices=StageChoices.choices, verbose_name='من مرحلة')
    to_stage = models.IntegerField(choices=StageChoices.choices, verbose_name='إلى مرحلة')
    from_status = models.CharField(max_length=55, choices=ApplicationStatus.choices, verbose_name='من حالة')
    to_status = models.CharField(max_length=55, choices=ApplicationStatus.choices, verbose_name='إلى حالة')
    changed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        verbose_name='المستخدم المنفذ'
    )
    reason = models.TextField(blank=True, verbose_name='سبب ومبررات الانتقال')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ ووقت الانتقال')

    class Meta:
        verbose_name = 'سجل انتقال حالة الطلب'
        verbose_name_plural = 'سجلات انتقالات حالات الطلبات'
        ordering = ['-created_at']
        indexes = [
            models.Index(fields=['application', '-created_at'], name='idx_hist_app_dt'),
        ]

    def __str__(self):
        return f"[{self.created_at.strftime('%Y-%m-%d %H:%M')}] {self.application.application_number}: {self.from_status} -> {self.to_status}"


class ConflictOfInterestDeclaration(models.Model):
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='coi_declarations',
        verbose_name='طلب الاعتماد'
    )
    reviewer = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='coi_declarations',
        verbose_name='المحكّم المصرح'
    )
    has_taught_in_institution = models.BooleanField(
        default=False,
        verbose_name='هل سبق لك التدريس أو العمل بالمؤسسة/البرنامج خلال آخر 5 سنوات؟'
    )
    has_relatives_or_graduates = models.BooleanField(
        default=False,
        verbose_name='هل لديك أقارب حتى الدرجة الرابعة أو طلاب أشرفت عليهم بالبرنامج؟'
    )
    has_financial_or_consulting = models.BooleanField(
        default=False,
        verbose_name='هل لديك مصالح مالية، استشارات، أو شراكات بحثية مع المؤسسة؟'
    )
    other_conflict_details = models.TextField(
        blank=True,
        verbose_name='أي مبررات أو روابط أخرى قد تؤثر على الحيدة والموضوعية'
    )
    is_conflict_acknowledged = models.BooleanField(
        default=False,
        verbose_name='يوجد تعارض مصالح فعلي يستوجب الاعتذار عن التحكيم'
    )
    signature_statement = models.CharField(
        max_length=255,
        default='أقر أنا المحكّم المذكور بصحة ما ورد والتزامي بالنزاهة والحياد التام وفق لوائح المجلس.',
        verbose_name='نص الإقرار والتعهد'
    )
    ip_address = models.GenericIPAddressField(null=True, blank=True, verbose_name='عنوان IP أثناء التوقيع')
    signed_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ وساعة التوقيع')

    class Meta:
        verbose_name = 'إقرار تعارض المصالح والنزاهة'
        verbose_name_plural = 'إقرارات تعارض المصالح والنزاهة'
        unique_together = ('application', 'reviewer')

    def __str__(self):
        status = "تعارض قائم (معتذر)" if self.is_conflict_acknowledged else "مستوفٍ وخالٍ من التعارض"
        return f"إقرار نزاهة: {self.reviewer.get_full_name() or self.reviewer.username} ({status})"


class GrievanceAppeal(models.Model):
    class AppealStatus(models.TextChoices):
        SUBMITTED = 'SUBMITTED', 'تظلم مقدم قيد القيد'
        UNDER_COMMITTEE_REVIEW = 'UNDER_COMMITTEE_REVIEW', 'قيد دراسة وفحص لجنة التظلمات المستقلة'
        ACCEPTED_RECONSIDERATION = 'ACCEPTED_RECONSIDERATION', 'قبول التظلم وإعادة النظر في التقييم'
        DECISION_MODIFIED = 'DECISION_MODIFIED', 'قبول التظلم مع تعديل قرار الاعتماد'
        RETURNED_ADDITIONAL_REVIEW = 'RETURNED_ADDITIONAL_REVIEW', 'معاد لفريق المحكمين لمراجعة تكميلية'
        REJECTED_DECISION_UPHELD = 'REJECTED_DECISION_UPHELD', 'رفض التظلم وتأييد قرار المجلس السابق'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='grievances',
        verbose_name='طلب الاعتماد المتظلم منه'
    )
    appellant_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='مقدم التظلم (ممثل المؤسسة)'
    )
    appeal_number = models.CharField(max_length=60, unique=True, verbose_name='رقم قيد التظلم الرسمي')
    submission_date = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ قيد التظلم')
    grounds_of_appeal = models.TextField(verbose_name='أسباب وحيثيات التظلم (الأخطاء الإجرائية أو الموضوعية المدعاة)')
    supporting_document = models.FileField(
        upload_to='appeals/%Y/',
        blank=True,
        null=True,
        verbose_name='المذكرة القانونية والمستندات الثبوتية المؤيدة للتظلم'
    )
    status = models.CharField(
        max_length=30,
        choices=AppealStatus.choices,
        default=AppealStatus.SUBMITTED,
        verbose_name='حالة نظر التظلم'
    )
    committee_report = models.TextField(blank=True, verbose_name='تقرير وتوصية لجنة التظلمات المحايدة')
    committee_chair_report = models.FileField(
        upload_to='appeals/reports/%Y/',
        blank=True,
        null=True,
        verbose_name='وثيقة تقرير لجنة التظلمات المستقلة'
    )
    final_resolution_notes = models.TextField(blank=True, verbose_name='القرار النهائي للبت في التظلم')
    resolved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='resolved_grievances',
        verbose_name='المعتمد لقرار البت بالتظلم'
    )
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الفصل في التظلم')

    class Meta:
        verbose_name = 'تظلم واعتراض رسمي'
        verbose_name_plural = 'التظلمات والاعتراضات الرسمية'
        ordering = ['-submission_date']

    def __str__(self):
        return f"تظلم ({self.appeal_number}) - {self.application.institution.name}"


class SecretariatAssessmentComparisonReport(models.Model):
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='comparison_reports',
        verbose_name='طلب الاعتماد المرتبط'
    )
    generated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='generated_comparisons',
        verbose_name='الموظف / المسؤول معد المقارنة'
    )
    title = models.CharField(max_length=255, verbose_name='عنوان تقرير المقارنة التحليلي')
    comparison_data_json = models.JSONField(
        default=dict,
        verbose_name='بيانات المقارنة ومصفوفة الدرجات التفصيلية (JSON)'
    )
    secretariat_analytical_summary = models.TextField(
        blank=True,
        verbose_name='الملخص التحليلي للأمانة الفنية والفروقات المرصودة'
    )
    attached_to_council_briefing = models.BooleanField(
        default=True,
        verbose_name='مرفق رسمياً ضمن المذكرة المرفوعة للمجلس'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء والتوثيق')

    class Meta:
        verbose_name = 'تقرير مقارنة التقييم الذاتي بالمراجعة الخارجية'
        verbose_name_plural = 'تقارير مقارنة التقييم الذاتي بالمراجعة الخارجية'
        ordering = ['-created_at']

    def __str__(self):
        return f"مقارنة تحليلي للطلب ({self.application.application_number}) - {self.created_at.strftime('%Y-%m-%d')}"


class ReviewerTaskAssignment(models.Model):
    """
    تكليفات رئيس فريق التقييم الخارجي لأعضاء الفريق بمهام محددة خلال دورة التقييم،
    ورفع تقارير إنجاز كل عضو إلى رئيس الفريق لتجميعها في التقرير النهائي للتقييم الخارجي.
    """
    class TaskStatus(models.TextChoices):
        ASSIGNED = 'ASSIGNED', 'مكلّف وبانتظار التنفيذ'
        SUBMITTED = 'SUBMITTED', 'تم التنفيذ والإرسال لرئيس الفريق'
        ACCEPTED = 'ACCEPTED', 'معتمد ومضمّن في التقرير النهائي'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='reviewer_tasks',
        verbose_name='طلب الاعتماد'
    )
    review_team = models.ForeignKey(
        ReviewTeam,
        on_delete=models.CASCADE,
        related_name='task_assignments',
        verbose_name='فريق التقييم الخارجي'
    )
    assigned_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='assigned_reviewer_tasks',
        verbose_name='رئيس الفريق المكلِّف'
    )
    assigned_to = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='received_reviewer_tasks',
        verbose_name='عضو الفريق المكلَّف'
    )
    standard_category = models.ForeignKey(
        'standards.StandardCategory',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewer_tasks',
        verbose_name='المعيار المرتبط بالتكليف (اختياري)'
    )
    standard_categories = models.ManyToManyField(
        'standards.StandardCategory',
        blank=True,
        related_name='multi_reviewer_tasks',
        verbose_name='المعايير المكلف بها (متعدد)'
    )
    assigned_indicators = models.ManyToManyField(
        'standards.StandardIndicator',
        blank=True,
        related_name='reviewer_tasks',
        verbose_name='المؤشرات المحددة المكلف بها (متعدد)'
    )
    title = models.CharField(max_length=255, verbose_name='عنوان التكليف')
    assigned_works = models.TextField(
        blank=True,
        verbose_name='قائمة الأعمال والمهام التفصيلية المسندة (عمل في كل سطر)'
    )
    instructions = models.TextField(verbose_name='تفاصيل ومطلوبات التكليف')
    include_ssr = models.BooleanField(default=True, verbose_name='إرسال وإتاحة تقرير التقييم الذاتي (SSR)')
    include_evidences = models.BooleanField(default=True, verbose_name='إرسال وإتاحة بنك الأدلة والشواهد')
    include_visit_plan = models.BooleanField(default=True, verbose_name='إرسال وإتاحة خطة الزيارة الأولية')
    due_date = models.DateField(null=True, blank=True, verbose_name='تاريخ التسليم المطلوب')
    status = models.CharField(
        max_length=20,
        choices=TaskStatus.choices,
        default=TaskStatus.ASSIGNED,
        verbose_name='حالة التكليف'
    )
    member_report_content = models.TextField(blank=True, verbose_name='تقرير وإنجاز عضو الفريق')
    member_findings = models.TextField(blank=True, verbose_name='الملاحظات ونقاط القوة والقصور والأدلة المرصودة')
    evidence_title = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='عنوان الدليل / الشاهد المضاف من عضو الفريق'
    )
    member_attachment = models.FileField(
        upload_to='reviewer_tasks/%Y/%m/',
        blank=True,
        null=True,
        verbose_name='ملف الدليل / المرفق من عضو الفريق'
    )
    submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تسليم التقرير لرئيس الفريق')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ التكليف')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='آخر تحديث')

    class Meta:
        verbose_name = 'تكليف عضو فريق تقييم خارجي'
        verbose_name_plural = 'تكليفات أعضاء فريق التقييم الخارجي'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.application.application_number}] {self.title} -> {self.assigned_to.get_full_name() or self.assigned_to.username}"

    def get_works_list(self):
        return [line.strip() for line in (self.assigned_works or '').splitlines() if line.strip()]

    def get_target_indicators(self):
        """Returns the distinct ordered list of indicators assigned to this task (explicit indicators + categories)."""
        from apps.standards.models import StandardIndicator
        ind_ids = set(self.assigned_indicators.values_list('id', flat=True))
        cat_ids = set(self.standard_categories.values_list('id', flat=True))
        if self.standard_category_id:
            cat_ids.add(self.standard_category_id)
        if cat_ids:
            ind_ids.update(
                StandardIndicator.objects.filter(category_id__in=cat_ids).values_list('id', flat=True)
            )
        if not ind_ids:
            return StandardIndicator.objects.none()
        return StandardIndicator.objects.filter(id__in=ind_ids).select_related('category').order_by('category__order', 'order')


class SecretariatHubState(models.Model):
    """
    المركز الوسيط الموحد لسكرتارية الأمانة العامة (9 أقسام):
    يتتبع بدقة حركة كل طلب وتقرير عبر سكرتارية الأمانة العامة كوسيط مركزي وحيد
    بين الجامعات والمقيمين الخارجيين ومدراء عموم الأمانة العامة حتى رفعه للأمين العام.
    """
    class AppIntakeStatus(models.TextChoices):
        NONE = 'NONE', 'غير وارد للسكرتارية بعد'
        RECEIVED_FROM_UNI = 'RECEIVED_FROM_UNI', 'وارد من الجامعة — بانتظار إجراء السكرتارية'
        REJECTED_BY_SEC = 'REJECTED_BY_SEC', 'مرفوض من السكرتارية ومُعاد للجامعة'
        SENT_TO_DG_ACC = 'SENT_TO_DG_ACC', 'مُرسل إلى مدير عام الاعتماد والتراخيص للتوقيع'
        DG_ACC_SIGNED = 'DG_ACC_SIGNED', 'موقّع من مدير عام الاعتماد — محفوظ بقسم التكليفات المالية'
        DG_ACC_REJECTED = 'DG_ACC_REJECTED', 'مرفوض التوقيع من مدير عام الاعتماد — عاد للسكرتارية'
        REJECTION_SENT_TO_UNI = 'REJECTION_SENT_TO_UNI', 'تم إرسال إشعار وتقرير الرفض للجامعة'

    class FinanceStatus(models.TextChoices):
        NONE = 'NONE', 'غير محال للقسم المالي بعد'
        READY_FOR_FINANCE = 'READY_FOR_FINANCE', 'جاهز للإرسال إلى مدير عام الشؤون المالية لتحديد التكلفة'
        SENT_TO_DG_FINANCE = 'SENT_TO_DG_FINANCE', 'مُرسل إلى مدير عام الشؤون المالية والإدارية لتحديد التكلفة'
        COST_RECEIVED_FROM_FINANCE = 'COST_RECEIVED_FROM_FINANCE', 'تم تحديد التكلفة وعاد للسكرتارية — جاهز للإرسال للمؤسسة'
        SENT_COST_TO_UNI = 'SENT_COST_TO_UNI', 'تم إرسال التكلفة للمؤسسة — بانتظار التسديد'
        PAID_PENDING_CLEARANCE = 'PAID_PENDING_CLEARANCE', 'تم التسديد من رئيس الجامعة — بانتظار تأكيد الإخلاء المالي'
        FINANCIALLY_CLEARED = 'FINANCIALLY_CLEARED', 'تم التسديد واعتماد الإخلاء المالي رسمياً'

    class UniReportStatus(models.TextChoices):
        NONE = 'NONE', 'لم يرد تقرير تقييم ذاتي بعد'
        SSR_RECEIVED_FROM_UNI = 'SSR_RECEIVED_FROM_UNI', 'وارد من الجامعة (التقييم الذاتي والشواهد) — بانتظار الإحالة للفحص المكتبي'
        REFERRED_TO_DESK_REVIEW = 'REFERRED_TO_DESK_REVIEW', 'تمت الإحالة والحفظ في القسم الرابع (إدارة الفحص المكتبي)'

    class DeskReviewFlowStatus(models.TextChoices):
        NONE = 'NONE', 'غير مدرج بالفحص المكتبي بعد'
        PENDING_DESK_REVIEW = 'PENDING_DESK_REVIEW', 'محال للفحص المكتبي — بانتظار إجراء الفحص'
        DESK_COMPLETED = 'DESK_COMPLETED', 'اكتمل الفحص المكتبي — جاهز للإرسال لمدير عام الاعتماد للتوقيع'
        SENT_TO_DG_ACC_FOR_SIGN = 'SENT_TO_DG_ACC_FOR_SIGN', 'مُرسل لمدير عام الاعتماد والتراخيص للتوقيع'
        DG_ACC_SIGNED_SSR = 'DG_ACC_SIGNED_SSR', 'موقّع من مدير عام الاعتماد وعاد للسكرتارية — جاهز للإرسال لمدير عام التقييم'
        DG_ACC_REJECTED_SSR = 'DG_ACC_REJECTED_SSR', 'رفض مدير عام الاعتماد التوقيع — عاد للسكرتارية'
        SENT_TO_DG_EVAL = 'SENT_TO_DG_EVAL', 'مُرسل لمدير عام التقييم والمراجعة الخارجية لتشكيل الفريق'
        TEAM_ASSIGNED_AT_SEC = 'TEAM_ASSIGNED_AT_SEC', 'تم تعيين رئيس وأعضاء الفريق — جاهز لإرسال التكليف والتوجيه إليهم'
        TEAM_DISPATCHED_FOR_COI = 'TEAM_DISPATCHED_FOR_COI', 'تم إرسال التكليف للفريق — بانتظار القبول وإقرار النزاهة (COI)'
        COI_ACCEPTED_READY_FOR_SSR = 'COI_ACCEPTED_READY_FOR_SSR', 'تم قبول الفريق وإقرار النزاهة — جاهز لإرسال التقييم الذاتي والشواهد للفريق'
        SSR_SENT_TO_TEAM = 'SSR_SENT_TO_TEAM', 'تم إرسال التقييم الذاتي والشواهد للفريق — بانتظار خطة الزيارة'
        VISIT_PLAN_RECEIVED_FROM_DG_EVAL = 'VISIT_PLAN_RECEIVED_FROM_DG_EVAL', 'وصلت خطة الزيارة من مدير عام التقييم — جاهزة للإرسال لرئيس الفريق'
        VISIT_PLAN_SENT_TO_CHAIR = 'VISIT_PLAN_SENT_TO_CHAIR', 'تم إرسال خطة الزيارة إلى رئيس فريق التقييم الخارجي المكلف'

    class ExternalReportBrokerStatus(models.TextChoices):
        NONE = 'NONE', 'لم يرد بعد'
        RECEIVED_FROM_CHAIR = 'RECEIVED_FROM_CHAIR', 'وارد من رئيس فريق التقييم الخارجي'
        ARCHIVED_BY_SEC = 'ARCHIVED_BY_SEC', 'محفوظ وموثق بالتقارير الجاهزة'
        SENT_TO_DG_EVAL = 'SENT_TO_DG_EVAL', 'تم الإرسال إلى مدير عام التقييم والمراجعة الخارجية'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='secretariat_hub',
        verbose_name='طلب الاعتماد المرتبط'
    )

    # القسم 1: إدارة طلبات الاعتماد من الجامعات
    app_intake_status = models.CharField(
        max_length=35,
        choices=AppIntakeStatus.choices,
        default=AppIntakeStatus.NONE,
        verbose_name='حالة الطلب في القسم 1 (طلبات الجامعات)'
    )
    app_received_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود الطلب للسكرتارية')
    app_sent_to_dg_acc_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال الطلب لمدير عام الاعتماد')
    dg_acc_app_signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sec_signed_applications',
        verbose_name='مدير عام الاعتماد الموقّع على الطلب'
    )
    dg_acc_app_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع/رفض مدير عام الاعتماد على الطلب')
    dg_acc_app_notes = models.TextField(blank=True, verbose_name='ملاحظات/قرار مدير عام الاعتماد على الطلب')

    # القسم 8: إدارة التكليفات المالية والإخلاءات
    finance_status = models.CharField(
        max_length=35,
        choices=FinanceStatus.choices,
        default=FinanceStatus.NONE,
        verbose_name='حالة التكليف والإخلاء المالي (القسم 8)'
    )
    sent_to_finance_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإرسال للمدير المالي')
    cost_received_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود التكلفة من المدير المالي')
    cost_sent_to_uni_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال التكلفة للمؤسسة')
    clearance_confirmed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد الإخلاء المالي')
    clearance_confirmed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sec_confirmed_clearances',
        verbose_name='معتمد الإخلاء المالي'
    )

    # القسم 2: إدارة تقارير الجامعات
    uni_report_status = models.CharField(
        max_length=35,
        choices=UniReportStatus.choices,
        default=UniReportStatus.NONE,
        verbose_name='حالة تقارير الجامعة (القسم 2)'
    )
    ssr_received_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود التقييم الذاتي والشواهد للسكرتارية')
    referred_to_desk_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإحالة للقسم الرابع (الفحص المكتبي)')
    uni_reply_received_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود آخر رد أو ملاحظة من الجامعة')
    uni_reply_notes = models.TextField(blank=True, verbose_name='ملخص ملاحظات وردود الجامعة')

    # القسم 4: إدارة الفحص المكتبي والتنسيق مع التقييم الخارجي
    desk_status = models.CharField(
        max_length=40,
        choices=DeskReviewFlowStatus.choices,
        default=DeskReviewFlowStatus.NONE,
        verbose_name='حالة الفحص المكتبي والتنسيق (القسم 4)'
    )
    dg_acc_ssr_signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sec_signed_ssrs',
        verbose_name='مدير عام الاعتماد الموقّع على الفحص المكتبي'
    )
    dg_acc_ssr_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع/رفض مدير عام الاعتماد على الفحص المكتبي')
    dg_acc_ssr_notes = models.TextField(blank=True, verbose_name='ملاحظات مدير عام الاعتماد على الفحص المكتبي والتقييم الذاتي')
    sent_to_dg_eval_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإرسال لمدير عام التقييم والمراجعة')
    team_assigned_notified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود إشعار تشكيل الفريق للسكرتارية')
    team_dispatched_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال السكرتارية للتكليف للفريق')
    coi_notified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود إقرار النزاهة والقبول للسكرتارية')
    ssr_sent_to_team_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال التقييم الذاتي والشواهد للفريق')
    visit_plan_received_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ورود خطة الزيارة من مدير عام التقييم')
    visit_plan_sent_to_chair_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال خطة الزيارة لرئيس الفريق المكلف')

    # القسم 3: إدارة تقارير فريق المقيم الخارجي
    prelim_report_status = models.CharField(
        max_length=30,
        choices=ExternalReportBrokerStatus.choices,
        default=ExternalReportBrokerStatus.NONE,
        verbose_name='حالة التقرير الأولي للمقيم الخارجي (القسم 3)'
    )
    site_visit_evidence_status = models.CharField(
        max_length=30,
        choices=ExternalReportBrokerStatus.choices,
        default=ExternalReportBrokerStatus.NONE,
        verbose_name='حالة شواهد ومحاضر الزيارة الميدانية (القسم 3)'
    )
    final_report_status = models.CharField(
        max_length=30,
        choices=ExternalReportBrokerStatus.choices,
        default=ExternalReportBrokerStatus.NONE,
        verbose_name='حالة التقرير النهائي للمقيم الخارجي (القسم 3)'
    )

    # القسم 5 (التقارير الجاهزة والنهائية) والقسم 9 (الملفات الجاهزة للأمين العام)
    archived_in_ready_reports = models.BooleanField(default=False, verbose_name='محفوظ في القسم 5 (التقارير الجاهزة والنهائية)')
    archived_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الحفظ بالتقارير الجاهزة')
    ready_for_secgen = models.BooleanField(default=False, verbose_name='جاهز في القسم 9 للإرسال لأمين عام الأمانة')
    sent_to_secgen = models.BooleanField(default=False, verbose_name='تم إرسال الملف الكامل لأمين عام الأمانة')
    sent_to_secgen_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإرسال لأمين عام الأمانة')
    sent_to_secgen_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='sec_dispatched_to_secgen',
        verbose_name='موظف السكرتارية المُرسِل للأمين العام'
    )

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'سجل وساطة سكرتارية الأمانة العامة'
        verbose_name_plural = 'سجلات وساطة سكرتارية الأمانة العامة (9 أقسام)'
        ordering = ['-updated_at']

    def __str__(self):
        return f"ملف وساطة السكرتارية [{self.application.application_number}]"

    @classmethod
    def for_app(cls, application):
        hub, _ = cls.objects.get_or_create(application=application)
        return hub

    @property
    def is_complete_for_secgen(self):
        return bool(
            self.ready_for_secgen or (
                self.app_intake_status == self.AppIntakeStatus.DG_ACC_SIGNED and
                self.final_report_status in [
                    self.ExternalReportBrokerStatus.ARCHIVED_BY_SEC,
                    self.ExternalReportBrokerStatus.SENT_TO_DG_EVAL,
                ]
            )
        )


class SecretariatItemDispatch(models.Model):
    """
    سجل توجيه وإرسال التظلمات (القسم 6) واللوائح والسياسات والترشيحات (القسم 7)
    عبر سكرتارية الأمانة العامة كوسيط رسمي موحد.
    """
    class ItemKind(models.TextChoices):
        GRIEVANCE_TO_CHAIR = 'GRIEVANCE_TO_CHAIR', 'إرسال تظلم لرئيس لجنة التظلمات والطعون'
        GRIEVANCE_RULING_TO_UNI = 'GRIEVANCE_RULING_TO_UNI', 'إرسال قرار التظلم النهائي للمؤسسة المتظلمة'
        POLICY_DISPATCH = 'POLICY_DISPATCH', 'توجيه وإرسال لائحة أو سياسة لجهة عليا'
        NOMINATION_DISPATCH = 'NOMINATION_DISPATCH', 'توجيه وإرسال ترشيح عضوية مجلس لجهة عليا'

    section_number = models.PositiveSmallIntegerField(default=6, verbose_name='رقم القسم (6 أو 7)')
    item_kind = models.CharField(max_length=35, choices=ItemKind.choices, verbose_name='نوع الإرسال والتوجيه')
    grievance = models.ForeignKey(
        'grievances.GrievanceAppeal',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='secretariat_dispatches',
        verbose_name='التظلم المرتبط'
    )
    policy = models.ForeignKey(
        'decisions.CouncilPolicy',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='secretariat_dispatches',
        verbose_name='اللائحة أو السياسة المرتبطة'
    )
    nomination = models.ForeignKey(
        'decisions.BoardNomination',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='secretariat_dispatches',
        verbose_name='الترشيح المرتبط'
    )
    target_role = models.CharField(max_length=50, blank=True, verbose_name='الدور / الجهة المستلمة')
    target_label = models.CharField(max_length=150, blank=True, verbose_name='مسمى الجهة المستلمة')
    dispatched_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='secretariat_item_dispatches',
        verbose_name='المُرسِل (سكرتارية الأمانة)'
    )
    notes = models.TextField(blank=True, verbose_name='مذكرة وملاحظات التوجيه')
    dispatched_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ وساعة الإرسال')

    class Meta:
        verbose_name = 'توجيه سكرتارية (تظلمات / لوائح وترشيحات)'
        verbose_name_plural = 'توجيهات السكرتارية (القسمين 6 و7)'
        ordering = ['-dispatched_at']

    def __str__(self):
        return f"قسم {self.section_number} - {self.get_item_kind_display()} ({self.target_label})"


class SecretariatActionLog(models.Model):
    """سجل تفصيلي لحركات الوساطة والإرسال داخل أقسام سكرتارية الأمانة التسعة."""
    section_number = models.PositiveSmallIntegerField(verbose_name='رقم القسم (1-9)')
    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='secretariat_action_logs',
        verbose_name='طلب الاعتماد'
    )
    action_code = models.CharField(max_length=60, verbose_name='رمز الإجراء')
    title = models.CharField(max_length=255, verbose_name='وصف الحركة والإجراء')
    actor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='secretariat_actions_performed',
        verbose_name='المنفذ'
    )
    target_role = models.CharField(max_length=60, blank=True, verbose_name='الجهة المرسل إليها')
    notes = models.TextField(blank=True, verbose_name='ملاحظات')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='التاريخ والوقت')

    class Meta:
        verbose_name = 'سجل حركة سكرتارية الأمانة'
        verbose_name_plural = 'سجلات حركات سكرتارية الأمانة'
        ordering = ['-created_at']

    def __str__(self):
        return f"[قسم {self.section_number}] {self.title}"


# ==============================================================================
# نماذج دورة الاعتماد الأكاديمي المحدّثة (6 مراحل رسمية - مجلس الاعتماد اليمني)
# ==============================================================================

class AccreditationAgreement(models.Model):
    """
    المرحلة الأولى (الخطوة 4): اتفاقية التقييم والاعتماد الرسمية وفق نموذج مجلس الاعتماد اليمني.
    يعدّها مدير عام الاعتماد والترخيص → رئيس المجلس → الجامعة للمراجعة وتوقيع رئيس الجامعة
    → رئيس المجلس للتوقيع النهائي وبدء دورة التقييم الذاتي.
    """
    class AgreementStatus(models.TextChoices):
        DRAFT = 'DRAFT', 'مسودة قيد الإعداد (مدير عام الاعتماد والترخيص)'
        SENT_TO_CHAIRMAN = 'SENT_TO_CHAIRMAN', 'مُرسلة لرئيس المجلس للمراجعة والتوجيه للجامعة'
        SENT_TO_UNIVERSITY = 'SENT_TO_UNIVERSITY', 'مُرسلة للجامعة (رئيس الجامعة ومسؤول الجودة) للمراجعة والتوقيع'
        SIGNED_BY_UNIVERSITY = 'SIGNED_BY_UNIVERSITY', 'موقّعة من رئيس الجامعة - بانتظار التوقيع النهائي لرئيس المجلس'
        FULLY_EXECUTED = 'FULLY_EXECUTED', 'اتفاقية نافذة وموقّعة نهائياً من الطرفين'
        EXPIRED_CANCELLED = 'EXPIRED_CANCELLED', 'لاغية تلقائياً لانتهاء المدة النظامية (6–9 أشهر + تمديد 3 أشهر كحد أقصى)'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='agreement',
        verbose_name='طلب الاعتماد المرتبط'
    )
    agreement_number = models.CharField(max_length=60, unique=True, verbose_name='رقم اتفاقية التقييم والاعتماد')
    agreement_text = models.TextField(verbose_name='نص وبنود اتفاقية التقييم والاعتماد المعتمدة')
    status = models.CharField(
        max_length=30,
        choices=AgreementStatus.choices,
        default=AgreementStatus.DRAFT,
        db_index=True,
        verbose_name='حالة الاتفاقية'
    )
    prepared_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='prepared_agreements',
        verbose_name='مُعدّ الاتفاقية (مدير عام الاعتماد والترخيص)'
    )
    prepared_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إعداد الاتفاقية')
    chairman_sent_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال رئيس المجلس للجامعة')
    uni_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_uni_agreements',
        verbose_name='المراجع في الجامعة (مسؤول الجودة)'
    )
    uni_review_notes = models.TextField(blank=True, verbose_name='ملاحظات مراجعة الجامعة للاتفاقية')
    president_signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='president_signed_agreements',
        verbose_name='رئيس الجامعة الموقّع'
    )
    president_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع رئيس الجامعة')
    chairman_signed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chairman_signed_agreements',
        verbose_name='رئيس المجلس الموقّع نهائياً'
    )
    chairman_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ التوقيع النهائي لرئيس المجلس')
    # ضوابط المدة القانونية للاتفاقية (دليل أبريل 2022 ص56: 6-9 أشهر + تمديد وحيد ≤3 أشهر ثم إلغاء تلقائي)
    duration_months = models.PositiveSmallIntegerField(
        default=6,
        verbose_name='مدة الاتفاقية النظامية بالأشهر (من 6 إلى 9 أشهر)'
    )
    extension_months = models.PositiveSmallIntegerField(
        default=0,
        verbose_name='مدة التمديد الممنوح بالأشهر (حد أقصى 3 أشهر لمرة واحدة)'
    )
    extension_reason = models.TextField(blank=True, verbose_name='مبررات تمديد الاتفاقية')
    extended_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد التمديد')
    expires_at = models.DateField(null=True, blank=True, verbose_name='تاريخ انتهاء سريان الاتفاقية')
    secgen_notes = models.TextField(blank=True, verbose_name='ملاحظات المتابعة التنفيذية للأمين العام')

    # خيار مصدر الاتفاقية (قالب المجلس الرسمي المطابق للـ PDF أو ملف اتفاقية مرفوع من الجهاز)
    class AgreementSource(models.TextChoices):
        TEMPLATE = 'TEMPLATE', 'اتفاقية رسمية مولّدة من قالب المجلس (مطابقة للنموذج المعتمد)'
        UPLOADED = 'UPLOADED', 'ملف اتفاقية مرفوع من جهاز مدير عام الاعتماد (PDF / DOCX / صورة)'

    agreement_source = models.CharField(
        max_length=20,
        choices=AgreementSource.choices,
        default=AgreementSource.TEMPLATE,
        verbose_name='مصدر وثيقة الاتفاقية'
    )
    uploaded_agreement_file = models.FileField(
        upload_to='accreditation/agreements/%Y/',
        blank=True,
        null=True,
        verbose_name='ملف الاتفاقية المرفوع من الجهاز (اختياري — يُعتمد كنسخة الاتفاقية عند اختيار الرفع)'
    )
    hijri_date_label = models.CharField(
        max_length=120,
        blank=True,
        verbose_name='التاريخ الهجري للاتفاقية (اختياري)'
    )
    covered_programs_label = models.CharField(
        max_length=500,
        blank=True,
        verbose_name='البرامج / التخصصات المشمولة في الاتفاقية'
    )
    total_fee_words_ar = models.CharField(
        max_length=255,
        blank=True,
        verbose_name='إجمالي رسوم الدعم الفني بالحروف العربية'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'اتفاقية التقييم والاعتماد'
        verbose_name_plural = 'اتفاقيات التقييم والاعتماد'
        ordering = ['-created_at']

    def __str__(self):
        return f"اتفاقية [{self.agreement_number}] - {self.application.application_number}"

    @property
    def has_uploaded_file(self):
        try:
            return bool(self.uploaded_agreement_file and self.uploaded_agreement_file.name)
        except Exception:
            return False

    @property
    def is_uploaded_mode(self):
        return self.agreement_source == self.AgreementSource.UPLOADED and self.has_uploaded_file

    @property
    def is_expired_now(self):
        if self.status == self.AgreementStatus.EXPIRED_CANCELLED:
            return True
        if self.expires_at and self.status == self.AgreementStatus.FULLY_EXECUTED:
            return timezone.localdate() > self.expires_at
        return False


class ApplicationEligibilityAttachment(models.Model):
    """
    ملاحق ووثائق شروط التأهل المرفوعة من جهاز المؤسسة ضمن تقرير طلب الاعتماد في المرحلة الأولى
    (قرار الإنشاء، الترخيص النهائي الساري، إثبات تخريج الدفعة الأولى، دليل نظام الجودة الداخلي، قرار فتح البرنامج، إلخ).
    """
    class RequirementType(models.TextChoices):
        ESTABLISHMENT_DECREE = 'ESTABLISHMENT_DECREE', 'وثيقة قرار الإنشاء / التأسيس الجمهوري أو الوزاري'
        FINAL_LICENSE = 'FINAL_LICENSE', 'وثيقة الترخيص الوزاري النهائي الساري للجامعة / البرنامج'
        FIRST_COHORT_PROOF = 'FIRST_COHORT_PROOF', 'إثبات تخريج الدفعة الأولى على الأقل (قرار/كشف الخريجين)'
        INTERNAL_QA_MANUAL = 'INTERNAL_QA_MANUAL', 'دليل نظام الجودة الداخلي للمؤسسة'
        MINISTERIAL_DECREE = 'MINISTERIAL_DECREE', 'القرار الوزاري الخاص بالتقدم للاعتماد'
        PROGRAM_OPENING_DECREE = 'PROGRAM_OPENING_DECREE', 'قرار فتح واستحداث البرنامج الأكاديمي ومسمى الشهادة'
        ACADEMIC_STRUCTURE = 'ACADEMIC_STRUCTURE', 'الهيكل التنظيمي وبيانات الكليات والأقسام والهيئة التدريسية'
        OTHER = 'OTHER', 'ملحق / وثيقة داعمة إضافية'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='eligibility_attachments',
        verbose_name='طلب الاعتماد'
    )
    requirement_type = models.CharField(
        max_length=35,
        choices=RequirementType.choices,
        default=RequirementType.OTHER,
        verbose_name='تصنيف الشرط / الملحق'
    )
    title = models.CharField(max_length=255, verbose_name='عنوان الملحق / الوثيقة')
    reference_number = models.CharField(max_length=120, blank=True, verbose_name='رقم وتاريخ الوثيقة (اختياري)')
    file = models.FileField(
        upload_to='applications/eligibility_attachments/%Y/',
        verbose_name='ملف الملحق المرفوع من الجهاز'
    )
    notes = models.CharField(max_length=300, blank=True, verbose_name='ملاحظة مختصرة')
    uploaded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uploaded_eligibility_attachments',
        verbose_name='رافع الملحق'
    )
    uploaded_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'ملحق شرط أهلية لطلب اعتماد'
        verbose_name_plural = 'ملاحق شروط الأهلية لطلبات الاعتماد'
        ordering = ['requirement_type', 'uploaded_at']

    def __str__(self):
        return f"{self.get_requirement_type_display()} — {self.title}"


class TechnicalSupportEngagement(models.Model):
    """
    المرحلة الثانية (مسار الدعم الفني الاختياري):
    طلب دعم فني اختياري من الجامعة ← رسم ثابت منفصل من اللائحة المالية ← اتفاقية الدعم الفني
    ← تشكيل فريق الدعم الفني (برئاسة رئيس المجلس أو عضو مجلس + خبراء المجلس)
    ← توثيق النزولات الميدانية والورش التدريبية والاستشارات الفنية.
    """
    class EngagementStatus(models.TextChoices):
        REQUESTED = 'REQUESTED', 'تم تقديم طلب الدعم الفني من الجامعة'
        FEE_PENDING = 'FEE_PENDING', 'بانتظار سداد رسم الدعم الفني الثابت ومطابقة المالية'
        AGREEMENT_SIGNED = 'AGREEMENT_SIGNED', 'تم توقيع اتفاقية الدعم الفني وتشكيل الفريق'
        IN_PROGRESS = 'IN_PROGRESS', 'مسار الدعم الفني قيد التنفيذ (نزولات/ورش/استشارات)'
        COMPLETED = 'COMPLETED', 'اكتمل الدعم الفني وجاهز لتسليم التقييم الذاتي'
        CANCELLED = 'CANCELLED', 'ملغى'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='technical_support_engagements',
        verbose_name='طلب الاعتماد المرتبط'
    )
    engagement_number = models.CharField(max_length=60, unique=True, verbose_name='رقم ملف الدعم الفني')
    request_letter_text = models.TextField(verbose_name='نص رسالة طلب الدعم الفني الرسمية من الجامعة')
    requested_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='requested_tech_supports',
        verbose_name='مقدم الطلب (مسؤول الجودة بالجامعة)'
    )
    requested_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ طلب الدعم الفني')
    fee_invoice = models.ForeignKey(
        'operations.Invoice',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='tech_support_engagements',
        verbose_name='مطالبة رسم الدعم الفني الثابت'
    )
    fee_cleared = models.BooleanField(default=False, verbose_name='تم سداد ومطابقة رسم الدعم الفني')
    agreement_text = models.TextField(blank=True, verbose_name='نص اتفاقية الدعم الفني والتأهيل للاعتماد')
    agreement_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إبرام اتفاقية الدعم الفني')
    team_chair = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chaired_tech_support_engagements',
        verbose_name='رئيس فريق الدعم الفني (رئيس المجلس أو أحد أعضائه)'
    )
    status = models.CharField(
        max_length=25,
        choices=EngagementStatus.choices,
        default=EngagementStatus.REQUESTED,
        db_index=True,
        verbose_name='حالة مسار الدعم الفني'
    )
    completion_report = models.TextField(blank=True, verbose_name='تقرير ختام الدعم الفني والتوصيات التأهيلية')
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ انتهاء مسار الدعم الفني')

    class Meta:
        verbose_name = 'مسار دعم فني وتأهيل للاعتماد'
        verbose_name_plural = 'مسارات الدعم الفني والتأهيل للاعتماد'
        ordering = ['-requested_at']

    def __str__(self):
        return f"دعم فني [{self.engagement_number}] - {self.application.application_number}"

    @classmethod
    def get_conflicted_user_ids(cls, application) -> set:
        """
        جدار حماية تضارب المصالح (COI Firewall):
        يُرجع معرفات جميع المستخدمين الذين شاركوا (رئيساً أو عضواً) في أي فريق دعم فني
        لنفس طلب الاعتماد (أو لنفس الجامعة/البرنامج في نفس العام الأكاديمي)،
        لحظر ترشيحهم تلقائياً في فريق التقييم الخارجي المحايد.
        """
        engagements = cls.objects.filter(
            application=application
        ).exclude(status=cls.EngagementStatus.CANCELLED)
        user_ids = set(
            engagements.exclude(team_chair_id__isnull=True).values_list('team_chair_id', flat=True)
        )
        member_ids = TechnicalSupportMember.objects.filter(
            engagement__in=engagements
        ).values_list('user_id', flat=True)
        user_ids.update(member_ids)
        return user_ids


class TechnicalSupportMember(models.Model):
    """عضو في فريق الدعم الفني والتأهيل للاعتماد."""
    engagement = models.ForeignKey(
        TechnicalSupportEngagement,
        on_delete=models.CASCADE,
        related_name='members',
        verbose_name='ملف الدعم الفني'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='tech_support_memberships',
        verbose_name='الخبير / المختص'
    )
    role_title = models.CharField(
        max_length=120,
        default='خبير ومختص تقييم وضمان جودة',
        verbose_name='الصفة في فريق الدعم الفني'
    )
    assigned_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'عضو فريق دعم فني'
        verbose_name_plural = 'أعضاء فرق الدعم الفني'
        unique_together = ('engagement', 'user')

    def __str__(self):
        return f"{self.user.get_full_name() or self.user.username} ({self.engagement.engagement_number})"


class TechnicalSupportActivity(models.Model):
    """أنشطة ومخرجات الدعم الفني (نزولات ميدانية، ورش تدريبية، استشارات وتوجيه فني)."""
    class ActivityType(models.TextChoices):
        FIELD_VISIT = 'FIELD_VISIT', 'نزول ميداني تشخيصي للجامعة/الكلية'
        TRAINING_WORKSHOP = 'TRAINING_WORKSHOP', 'ورشة تدريبية لكوادر الجامعة ومركز الجودة'
        CONSULTATION = 'CONSULTATION', 'جلسة استشارات وتوجيه فني للقيادات والأقسام'

    engagement = models.ForeignKey(
        TechnicalSupportEngagement,
        on_delete=models.CASCADE,
        related_name='activities',
        verbose_name='ملف الدعم الفني'
    )
    activity_type = models.CharField(
        max_length=25,
        choices=ActivityType.choices,
        default=ActivityType.CONSULTATION,
        verbose_name='نوع النشاط التأهيلي'
    )
    title = models.CharField(max_length=255, verbose_name='عنوان النشاط')
    activity_date = models.DateField(verbose_name='تاريخ التنفيذ')
    summary = models.TextField(verbose_name='ملخص ما تم تنفيذه وما لوحظ')
    recommendations = models.TextField(blank=True, verbose_name='التوجيهات وتنبيهات النواقص للجامعة')
    recorded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='recorded_tech_support_activities',
        verbose_name='مسجّل النشاط'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'نشاط دعم فني'
        verbose_name_plural = 'أنشطة الدعم الفني'
        ordering = ['-activity_date', '-created_at']

    def __str__(self):
        return f"{self.get_activity_type_display()} - {self.title}"


class InitialReadinessCheck(models.Model):
    """
    المرحلة الثالثة (الخطوة 1): تقرير الفحص الإداري الأولي للجاهزية واستيفاء الشكل والمرفقات
    قبل تشكيل فريق المراجعين الخارجيين — يصدره مدير عام الاعتماد والترخيص.
    يدعم خيار القبول للانتقال لاقتراح الفريق، أو الإعادة للجامعة لاستكمال النواقص خلال مهلة محددة.
    """
    class ReadinessResult(models.TextChoices):
        READY = 'READY', 'مستوفٍ وجاهز — السير في استكمال إجراءات الاعتماد (الانتقال لتشكيل الفريق)'
        DEFICIENCY_RETURNED = 'DEFICIENCY_RETURNED', 'تأجيل السير حتى استكمال النواقص (بما لا يزيد عن 3 أشهر — ص58)'
        DEFER_6M_REVERIFY = 'DEFER_6M_REVERIFY', 'تأجيل السير ≤ 6 أشهر ونزول لجنة التحقق للمرة الثانية (نموذج 2024م)'
        INELIGIBLE_1Y = 'INELIGIBLE_1Y', 'عدم أهلية المؤسسة حالياً / لا يمكن التسليم في الوقت الراهن (فرصة عام للتأهيل)'

    class SSRProgressStage(models.IntegerChoices):
        STAGE_1_TEAM = 1, 'المرحلة الأولى: تشكيل الفريق لإعداد الدراسة الذاتية'
        STAGE_2_DATA = 2, 'المرحلة الثانية: تجهيز البيانات'
        STAGE_3_WRITING = 3, 'المرحلة الثالثة: كتابة تقرير الدراسة الذاتية'
        STAGE_4_DELIVERY = 4, 'المرحلة الرابعة: تسليم وثائق التقييم الذاتي والتقرير'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='initial_readiness_checks',
        verbose_name='طلب الاعتماد'
    )
    checked_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='performed_readiness_checks',
        verbose_name='الفاحص (مدير عام الاعتماد والترخيص)'
    )
    docs_complete = models.BooleanField(default=True, verbose_name='اكتمال الوثائق والمرفقات الأساسية')
    standards_formally_linked = models.BooleanField(default=True, verbose_name='ارتباط الشواهد شكلياً بالمعايير الوطنية المعتمدة')
    attachments_verified = models.BooleanField(default=True, verbose_name='سلامة الملفات المرفقة وقابليتها للفتح والعرض')
    result = models.CharField(
        max_length=25,
        choices=ReadinessResult.choices,
        default=ReadinessResult.READY,
        verbose_name='نتيجة الفحص الأولي للجاهزية'
    )
    report_summary = models.TextField(verbose_name='ملخص تقرير الفحص الأولي للجاهزية')
    deficiency_notes = models.TextField(blank=True, verbose_name='تفاصيل النواقص المطلوب استكمالها (في حال الإعادة)')
    recommend_technical_support = models.BooleanField(
        default=False,
        verbose_name='توصية للجامعة بالاستفادة من مسار الدعم الفني'
    )
    completion_deadline_days = models.PositiveSmallIntegerField(
        default=14,
        verbose_name='مهلة الاستكمال الممنوحة للجامعة (بالأيام — بحد أقصى 90 يوماً)'
    )
    check_deadline_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='الموعد النظامي لفحص الجاهزية (خلال 30 يوماً من تسليم الوثائق — ص58)'
    )
    deferral_until_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ انتهاء مهلة التأجيل (≤ 3 أشهر)'
    )
    ineligible_until_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ انتهاء فرصة إعادة التأهيل بعدم الأهلية (عام كامل — ص58)'
    )
    reverify_until_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ انتهاء مهلة الستة أشهر للزيارة الثانية للجنة التحقق (نموذج 2024م)'
    )
    # --- حقول نموذج ولجنة التحقق الميداني من الجاهزية (أكتوبر 2024م) ---
    readiness_visit_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ زيارة لجنة التحقق من الجاهزية'
    )
    is_second_verification_visit = models.BooleanField(
        default=False,
        verbose_name='زيارة تحقق ثانية (بعد مهلة الستة أشهر)'
    )
    committee_chair_name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رئيس لجنة التحقق من الجاهزية'
    )
    committee_members_list = models.JSONField(
        default=list,
        blank=True,
        verbose_name='أعضاء لجنة التحقق من الجاهزية (الاسم والصفة)'
    )
    ssr_progress_stage = models.PositiveSmallIntegerField(
        choices=SSRProgressStage.choices,
        default=SSRProgressStage.STAGE_4_DELIVERY,
        verbose_name='مرحلة إنجاز الدراسة الذاتية (1–4)'
    )
    legal_status_checklist = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='نموذج التحقق من الوضع القانوني (3 بنود: متوفرة / إلى حد ما / غير متوفرة)'
    )
    ssr_readiness_18_items = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='تقييم جاهزية الدراسة الذاتية (18 بنداً بمقياس ثلاثي)'
    )
    foundational_attachments_check = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='فحص المرفقات التأسيسية الستة (أ–و)'
    )
    is_draft = models.BooleanField(
        default=False,
        verbose_name='مسودة فحص أولي قيد الاستكمال'
    )
    basic_info_snapshot = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='جدول المعلومات الأساسية (T2 — نموذج 2024م)'
    )
    legal_status_notes = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='ملاحظات بنود الوضع القانوني (T3)'
    )
    ssr_readiness_18_notes = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='ملاحظات بنود الجاهزية الـ 18 (T4)'
    )
    foundational_attachments_notes = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='ملاحظات المرفقات التأسيسية الستة أ–و (T8)'
    )
    indicator_checks = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='نتائج الفحص الأولي لكل مؤشر على حدة (نموذج 1–9)'
    )
    evidence_checks = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='نتائج الفحص الأولي لكل شاهد مرجعي مرقّم (مرفق 1–300 / 1–187)'
    )
    computed_readiness_summary = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='خلاصة نسب الجاهزية والمقارنة والإنذارات المحسوبة آلياً'
    )
    class ChairmanApprovalStatus(models.TextChoices):
        PENDING_CHAIRMAN = 'PENDING_CHAIRMAN', 'مرفوع إلى رئيس المجلس للاعتماد (ص58)'
        APPROVED = 'APPROVED', 'معتمد بقرار رئيس المجلس'
        RETURNED = 'RETURNED', 'مُعاد من رئيس المجلس للمراجعة'

    chairman_approval_status = models.CharField(
        max_length=25,
        choices=ChairmanApprovalStatus.choices,
        default=ChairmanApprovalStatus.APPROVED,
        verbose_name='موقف رئيس المجلس من توصية لجنة التحقق (ص58)'
    )
    chairman_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_readiness_checks',
        verbose_name='رئيس المجلس المعتمد لتوصية الجاهزية'
    )
    chairman_approved_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد رئيس المجلس')
    chairman_approval_notes = models.TextField(blank=True, verbose_name='توجيهات وقرار رئيس المجلس بشأن الجاهزية')
    checked_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الفحص وإصدار التقرير')
    updated_at = models.DateTimeField(auto_now=True, verbose_name='تاريخ آخر تحديث')

    class Meta:
        verbose_name = 'تقرير فحص أولي للجاهزية'
        verbose_name_plural = 'تقارير الفحص الأولي للجاهزية'
        ordering = ['-checked_at']

    def __str__(self):
        return f"فحص جاهزية [{self.application.application_number}] - {self.get_result_display()}"


class ExternalPanelProposal(models.Model):
    """
    المرحلة الثالثة (الخطوات 2–4): مقترح تشكيل فريق التقييم (المراجعين) الخارجي.
    يرفعه مدير عام الاعتماد والترخيص لرئيس المجلس ← يُدرج في جلسة مجلس (أو تصويت بالتمرير للبدلاء)
    ← تصويت أعضاء المجلس على الموافقة/الاعتراض لكل عضو ← استبدال المرفوضين
    ← إرسال خطابات التكليف ← توقيع إقرارات النزاهة ← إطلاق ملفات التقييم الذاتي للفريق.
    """
    class VotingMode(models.TextChoices):
        BOARD_SESSION = 'BOARD_SESSION', 'جلسة مجلس رسمية مكتملة النصاب'
        CIRCULATION_VOTE = 'CIRCULATION_VOTE', 'التصويت بالتمرير (وفق اللائحة لاستكمال البديل)'

    class ProposalStatus(models.TextChoices):
        SUBMITTED_TO_CHAIRMAN = 'SUBMITTED_TO_CHAIRMAN', 'مرفوع لرئيس المجلس لإدراجه في جلسة'
        IN_BOARD_VOTING = 'IN_BOARD_VOTING', 'معروض للتصويت على أعضاء الفريق في المجلس'
        PARTIALLY_REJECTED_NEEDS_REPLACEMENT = 'PARTIALLY_REJECTED_NEEDS_REPLACEMENT', 'يوجد عضو/أعضاء مرفوضون ومطلوب استبدالهم'
        APPROVED = 'APPROVED', 'معتمد نهائياً بقرار مجلس الإدارة'
        APPOINTMENT_SENT = 'APPOINTMENT_SENT', 'تم إرسال خطابات التكليف وبانتظار إقرارات النزاهة'
        RELEASED_TO_PANEL = 'RELEASED_TO_PANEL', 'اكتملت إقرارات النزاهة وأُرسلت الملفات للفريق'

    application = models.ForeignKey(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='panel_proposals',
        verbose_name='طلب الاعتماد'
    )
    proposal_number = models.CharField(max_length=60, unique=True, verbose_name='رقم مقترح تشكيل الفريق')
    proposed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submitted_panel_proposals',
        verbose_name='رافع المقترح (مدير عام الاعتماد والترخيص)'
    )
    proposed_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ رفع المقترح')
    voting_mode = models.CharField(
        max_length=25,
        choices=VotingMode.choices,
        default=VotingMode.BOARD_SESSION,
        verbose_name='آلية الاعتماد والتصويت'
    )
    council_meeting = models.ForeignKey(
        'decisions.CouncilMeeting',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='external_panel_proposals',
        verbose_name='جلسة المجلس التي نوقش فيها المقترح'
    )
    status = models.CharField(
        max_length=40,
        choices=ProposalStatus.choices,
        default=ProposalStatus.SUBMITTED_TO_CHAIRMAN,
        db_index=True,
        verbose_name='حالة المقترح'
    )
    class UniversityResponseStatus(models.TextChoices):
        NOT_NOTIFIED = 'NOT_NOTIFIED', 'لم تُخطر الجامعة بعد بأسماء الفريق'
        PENDING = 'PENDING', 'أُخطرت الجامعة — بانتظار الموافقة أو الاعتراض المسبب (مهلة 7 أيام)'
        APPROVED = 'APPROVED', 'وافقت الجامعة ووقّعت سياسة عدم تضارب المصالح'
        OBJECTED = 'OBJECTED', 'اعترضت الجامعة بتبرير مسبب — مطلوب إعادة تشكيل/استبدال'
        DEEMED_APPROVED = 'DEEMED_APPROVED', 'موافقة ضمنية (انقضاء مهلة الأسبوع دون اعتراض — ص59)'

    proposal_rationale = models.TextField(blank=True, verbose_name='مبررات وبيانات اختيار الفريق المقترح')
    decision_summary = models.TextField(blank=True, verbose_name='نتائج وقرار جلسة المجلس بشأن الفريق')
    approved_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الاعتماد النهائي للفريق')
    # حق الجامعة في الموافقة أو الاعتراض المسبب على أسماء الفريق خلال 7 أيام (دليل أبريل 2022 ص55، 58-59)
    university_notified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إخطار الجامعة بأسماء فريق المراجعة')
    university_objection_deadline = models.DateField(null=True, blank=True, verbose_name='آخر موعد لرد الجامعة أو اعتراضها (7 أيام من الإخطار)')
    university_response_status = models.CharField(
        max_length=25,
        choices=UniversityResponseStatus.choices,
        default=UniversityResponseStatus.NOT_NOTIFIED,
        verbose_name='موقف الجامعة من أسماء فريق المراجعة'
    )
    university_coi_policy_signed = models.BooleanField(default=False, verbose_name='توقيع الجامعة على سياسة عدم تضارب المصالح')
    university_objection_reason = models.TextField(blank=True, verbose_name='مبررات اعتراض الجامعة على أحد أعضاء الفريق')
    university_responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='responded_panel_proposals',
        verbose_name='ممثل الجامعة المجيب'
    )
    university_responded_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ رد الجامعة')
    # دليل 2022 ص59: قرار المجلس في قبول أو رفض اعتراض الجامعة المسبب + عداد إعادة الإخطار بعد التعديل
    class ObjectionCouncilDecision(models.TextChoices):
        NONE = 'NONE', 'لا يوجد اعتراض'
        PENDING_COUNCIL = 'PENDING_COUNCIL', 'اعتراض الجامعة مرفوع للمجلس للبت فيه (ص59)'
        UPHELD_REPLACE = 'UPHELD_REPLACE', 'وافق المجلس على الاعتراض — مطلوب استبدال وإعادة إخطار الجامعة'
        OVERRULED_KEEP = 'OVERRULED_KEEP', 'رفض المجلس الاعتراض لعدم كفاية المبرر — إبقاء الفريق المعتمد'

    objection_council_decision = models.CharField(
        max_length=25,
        choices=ObjectionCouncilDecision.choices,
        default=ObjectionCouncilDecision.NONE,
        verbose_name='قرار المجلس بشأن اعتراض الجامعة المسبب (ص59)'
    )
    objection_decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='decided_panel_objections',
        verbose_name='معتمد قرار المجلس في الاعتراض'
    )
    objection_decided_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ البت في اعتراض الجامعة')
    objection_decision_notes = models.TextField(blank=True, verbose_name='حيثيات قرار المجلس في اعتراض الجامعة')
    objected_member_id_snapshot = models.PositiveIntegerField(null=True, blank=True, verbose_name='معرّف العضو المعترض عليه')
    re_notification_count = models.PositiveSmallIntegerField(default=0, verbose_name='عدد مرات إعادة إخطار الجامعة بعد التعديل')

    class Meta:
        verbose_name = 'مقترح تشكيل فريق تقييم خارجي'
        verbose_name_plural = 'مقترحات تشكيل فرق التقييم الخارجي'
        ordering = ['-proposed_at']

    def __str__(self):
        return f"مقترح فريق [{self.proposal_number}] - {self.application.application_number}"

    @property
    def is_university_cleared_for_appointment(self):
        """الموافقة الصريحة أو الموافقة الضمنية بعد انقضاء 7 أيام (ص59)، مع التوافق العكسي إذا لم تُفعّل نافذة الإخطار بعد."""
        if self.university_response_status in (
            self.UniversityResponseStatus.APPROVED,
            self.UniversityResponseStatus.DEEMED_APPROVED,
        ):
            return True
        if (
            self.university_response_status == self.UniversityResponseStatus.PENDING
            and self.university_objection_deadline
            and timezone.localdate() > self.university_objection_deadline
        ):
            return True
        return False


class ExternalPanelProposalMember(models.Model):
    """عضو مرشح ضمن مقترح تشكيل فريق التقييم الخارجي، مع تتبع التصويت والاستبدال والتكليف وإقرار النزاهة."""
    class MemberStatus(models.TextChoices):
        PROPOSED = 'PROPOSED', 'مرشح بانتظار تصويت المجلس'
        APPROVED = 'APPROVED', 'معتمد من مجلس الإدارة'
        REJECTED = 'REJECTED', 'مرفوض / مُعترض عليه في جلسة المجلس'
        REPLACED = 'REPLACED', 'تم استبداله بمرشح بديل'

    proposal = models.ForeignKey(
        ExternalPanelProposal,
        on_delete=models.CASCADE,
        related_name='proposed_members',
        verbose_name='مقترح الفريق'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='panel_proposal_nominations',
        verbose_name='الخبير / المحكّم المرشح'
    )
    is_chair = models.BooleanField(default=False, verbose_name='مرشح لرئاسة الفريق')
    specialization_note = models.CharField(max_length=255, blank=True, verbose_name='التخصص والخبرة الأكاديمية')
    academic_experience_years = models.PositiveSmallIntegerField(
        default=5,
        verbose_name='سنوات الخبرة في العمل الأكاديمي (لا تقل عن 5 سنوات — ص59)'
    )
    held_public_dept_head_or_higher = models.BooleanField(
        default=True,
        verbose_name='شغل منصباً قيادياً حكومياً لا يقل عن رئيس قسم (شرط رئيس الفريق — ص59)'
    )
    status = models.CharField(
        max_length=20,
        choices=MemberStatus.choices,
        default=MemberStatus.PROPOSED,
        db_index=True,
        verbose_name='حالة الاعتماد'
    )
    is_replacement = models.BooleanField(default=False, verbose_name='مرشح بديل عن عضو مرفوض')
    replaces_member = models.ForeignKey(
        'self',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='replacements',
        verbose_name='العضو المرفوض الذي حلّ محله'
    )
    appointment_sent_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال خطاب التكليف')
    accepted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ قبول التكليف')
    coi_signed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع إقرار النزاهة')
    # دليل 2022 ص59–61: التحقق من الكشف المعتمد + التعهّد بالالتزامات الـ 8 + الحقوق الـ 7 (التدريب واللوجستيات)
    certified_evaluator_verified = models.BooleanField(
        default=True,
        verbose_name='تم التحقق من اجتياز البرنامج التدريبي والانضمام لكشف المراجعين المعتمدين (ص59)'
    )
    obligations_8_acknowledged = models.BooleanField(
        default=False,
        verbose_name='إقرار والتزام المراجع بالالتزامات الثمانية (السرية، الحياد، عدم الاستشارة، تسليم الوثائق — ص60)'
    )
    refresher_training_completed = models.BooleanField(
        default=False,
        verbose_name='تأكيد حصول العضو على التدريب التذكيري والجدول التفصيلي قبل البدء (ص60)'
    )
    logistics_support_confirmed = models.BooleanField(
        default=False,
        verbose_name='تأمين الدعم المهني والإداري واللوجستي (السكن والضيافة والتنقل خارج العاصمة — ص61)'
    )

    class Meta:
        verbose_name = 'مرشح في مقترح فريق التقييم الخارجي'
        verbose_name_plural = 'المرشحون في مقترحات فرق التقييم الخارجي'
        ordering = ['-is_chair', 'id']

    def __str__(self):
        role_txt = 'رئيس الفريق' if self.is_chair else 'عضو فريق'
        return f"{self.user.get_full_name() or self.user.username} ({role_txt}) - {self.get_status_display()}"


class PanelMemberBoardVote(models.Model):
    """تصويت عضو مجلس الإدارة (موافق / معترض) على كل عضو مرشح في فريق التقييم الخارجي."""
    class VoteChoice(models.TextChoices):
        APPROVE = 'APPROVE', 'موافق على العضو'
        OBJECT = 'OBJECT', 'معترض / رفض العضو'

    proposal_member = models.ForeignKey(
        ExternalPanelProposalMember,
        on_delete=models.CASCADE,
        related_name='board_votes',
        verbose_name='المرشح محل التصويت'
    )
    voter = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='panel_member_votes',
        verbose_name='عضو مجلس الإدارة المصوّت'
    )
    vote = models.CharField(
        max_length=15,
        choices=VoteChoice.choices,
        verbose_name='التصويت'
    )
    reason = models.TextField(blank=True, verbose_name='سبب الاعتراض أو الملاحظة')
    voted_at = models.DateTimeField(auto_now_add=True, verbose_name='وقت التصويت')

    class Meta:
        verbose_name = 'تصويت مجلس الإدارة على عضو فريق تقييم'
        verbose_name_plural = 'تصويتات مجلس الإدارة على أعضاء فرق التقييم'
        unique_together = ('proposal_member', 'voter')

    def __str__(self):
        return f"{self.voter} -> {self.proposal_member.user}: {self.get_vote_display()}"


class TechnicalReportReviewCommittee(models.Model):
    """
    لجنة المراجعة الفنية لتقرير المراجعة الخارجية والمحضر المشترك مع فريق المراجعة (دليل أبريل 2022 ص55، 61-62):
    - تُشكّل من أعضاء مجلس الإدارة لتدقيق التقرير النهائي لفريق المراجعة (الفصول الـ 4 الرسمية).
    - توثق محضر مناقشة رد الجامعة على التوصيات مع فريق المراجعة الخارجية قبل رفع الأوليات للتصويت النهائي.
    """
    class ReviewStatus(models.TextChoices):
        FORMED = 'FORMED', 'تم تشكيل لجنة المراجعة الفنية'
        REVIEW_SUBMITTED = 'REVIEW_SUBMITTED', 'تم رفع تقرير المراجعة الفنية لرئيس المجلس'
        JOINT_MINUTES_READY = 'JOINT_MINUTES_READY', 'اكتمل المحضر المشترك لمناقشة رد الجامعة وجاهز للمجلس'

    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='technical_report_review',
        verbose_name='طلب الاعتماد'
    )
    chair_member = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chaired_tech_report_reviews',
        verbose_name='رئيس لجنة المراجعة الفنية (عضو مجلس الإدارة)'
    )
    committee_members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='tech_report_review_memberships',
        verbose_name='أعضاء لجنة المراجعة الفنية'
    )
    formed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='formed_tech_report_reviews',
        verbose_name='المشكّل (رئيس المجلس)'
    )
    formed_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ تشكيل اللجنة')
    # التحقق من الفصول الأربعة الرسمية لتقرير المراجعة الخارجية (ص62)
    ch1_intro_verified = models.BooleanField(default=True, verbose_name='الفصل 1: الوصف التعريفي للمؤسسة/البرنامج')
    ch2_compliance_verified = models.BooleanField(default=True, verbose_name='الفصل 2: مدى استيفاء معايير الاعتماد')
    ch3_strengths_recs_verified = models.BooleanField(default=True, verbose_name='الفصل 3: مواطن القوة والتوصيات والمقترحات')
    ch4_accreditation_rec_verified = models.BooleanField(default=True, verbose_name='الفصل 4: توصيات الاعتماد')
    report_delivery_within_2weeks = models.BooleanField(default=True, verbose_name='التزام الفريق بتسليم التقرير خلال أسبوعين من الزيارة')
    technical_review_findings = models.TextField(blank=True, verbose_name='تقرير لجنة المراجعة الفنية المرفوع لرئيس المجلس')
    joint_discussion_minutes = models.TextField(blank=True, verbose_name='محضر مناقشة رد الجامعة على التوصيات مع فريق المراجعة الخارجية')
    status = models.CharField(
        max_length=25,
        choices=ReviewStatus.choices,
        default=ReviewStatus.FORMED,
        verbose_name='حالة المراجعة الفنية والمحضر المشترك'
    )
    submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد التقرير والمحضر ورفعه للمجلس')

    class Meta:
        verbose_name = 'لجنة المراجعة الفنية لتقرير المراجعة الخارجية'
        verbose_name_plural = 'لجان المراجعة الفنية لتقارير المراجعة الخارجية'

    def __str__(self):
        return f"لجنة مراجعة فنية [{self.application.application_number}] - {self.get_status_display()}"


class ReadinessVerificationCommittee(models.Model):
    """
    المرحلة (ب) — لجنة التحقق من جاهزية البرنامج/المؤسسة (دليل أبريل 2022م ص58 + نموذج أكتوبر 2024م):
    يشكّلها «رئيس مجلس الاعتماد الأكاديمي» حصراً بحسابات حقيقية (من المحكمين/الخبراء أو أعضاء المجلس)
    مع تطبيق جدار حظر تضارب المصالح (COI Firewall) ضد أعضاء فريق الدعم الفني ومنسوبي المؤسسة.
    تتولى هذه اللجنة حصراً تعبئة استمارة التحقق الميداني والمكتبي الشاملة (نموذج 2024م)
    ورفع التوصية إلى رئيس المجلس خلال مدة ≤ 30 يوماً — بفصل تام عن مدير عام الاعتماد والترخيص.
    """
    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='readiness_verification_committee',
        verbose_name='طلب الاعتماد'
    )
    formed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='formed_readiness_committees',
        verbose_name='المشكّل (رئيس مجلس الاعتماد)'
    )
    chair_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='chaired_readiness_committees',
        verbose_name='رئيس لجنة التحقق من الجاهزية'
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='readiness_committee_memberships',
        verbose_name='أعضاء لجنة التحقق من الجاهزية'
    )
    due_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='آخر موعد لرفع توصية لجنة التحقق لرئيس المجلس (≤ 30 يوماً — ص58)'
    )
    formation_notes = models.TextField(blank=True, verbose_name='قرار وملاحظات رئيس المجلس بتشكيل لجنة التحقق')
    formed_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'لجنة التحقق من الجاهزية (المرحلة ب)'
        verbose_name_plural = 'لجان التحقق من الجاهزية (المرحلة ب)'

    def __str__(self):
        return f"لجنة التحقق من الجاهزية ({self.application.application_number})"

    def is_member(self, user):
        if not user or not user.is_authenticated:
            return False
        if self.chair_user_id == user.id:
            return True
        return self.members.filter(pk=user.id).exists()

    def get_all_users(self):
        users = []
        seen = set()
        if self.chair_user_id:
            users.append(self.chair_user)
            seen.add(self.chair_user_id)
        for m in self.members.all():
            if m.id not in seen:
                users.append(m)
                seen.add(m.id)
        return users


class PreliminaryDeskReviewTeam(models.Model):
    """
    المرحلة (ت) — فريق المراجعة المكتبية الفنية والتقرير الأولي (دليل 2022 ص58):
    يشكّله رئيس المجلس بعد اجتياز المرحلة (ب) واعتماد جاهزية المؤسسة (وليس مدير عام الاعتماد والترخيص).
    يتولى هذا الفريق فحص ملفات التقييم الذاتي والشواهد، وطلب المزيد من الأدلة عبر منسق المجلس،
    وإعداد وتسليم التقرير الأولي مباشرة إلى رئيس المجلس خلال مدة ≤ شهر (30 يوماً) ليُدرج لاحقاً في الملف الجامع.
    """
    application = models.OneToOneField(
        AccreditationApplication,
        on_delete=models.CASCADE,
        related_name='preliminary_desk_team',
        verbose_name='طلب الاعتماد'
    )
    formed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='formed_preliminary_desk_teams',
        verbose_name='المشكّل (رئيس مجلس الاعتماد)'
    )
    chair_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        related_name='chaired_preliminary_desk_teams',
        verbose_name='رئيس فريق المراجعة المكتبية الأولية'
    )
    members = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='preliminary_desk_team_memberships',
        verbose_name='أعضاء فريق المراجعة المكتبية الأولية'
    )
    council_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='coordinated_preliminary_desk_teams',
        verbose_name='منسق المجلس مع المؤسسة للتواصل وطلب الأدلة الإضافية (ص58)'
    )
    ssr_received_at = models.DateTimeField(
        default=timezone.now,
        verbose_name='تاريخ استلام الفريق لوثائق التقرير الذاتي'
    )
    preliminary_due_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='آخر موعد لتسليم التقرير الأولي لرئيس المجلس (≤ 30 يوماً — ص58)'
    )
    formation_notes = models.TextField(blank=True, verbose_name='قرار وملاحظات رئيس المجلس بتشكيل فريق المراجعة المكتبية')
    formed_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'فريق المراجعة المكتبية الأولية (المرحلة ت)'
        verbose_name_plural = 'فرق المراجعة المكتبية الأولية (المرحلة ت)'

    def __str__(self):
        return f"فريق المراجعة المكتبية (ت) — {self.application.application_number}"

    def is_member(self, user):
        if not user or not user.is_authenticated:
            return False
        if user.is_superuser:
            return True
        return self.chair_user_id == user.id or self.members.filter(pk=user.pk).exists()







