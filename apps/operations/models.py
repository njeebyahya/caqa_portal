from decimal import Decimal, ROUND_HALF_UP
from django.db import models
from django.conf import settings
from apps.standards.models import AccreditationTrackType

class TrainingProgram(models.Model):
    class ProgramKind(models.TextChoices):
        WORKSHOP = 'WORKSHOP', 'دورة تدريبية / ورشة عمل جودة'
        QUALIFICATION_AGREEMENT = 'QUALIFICATION_AGREEMENT', 'اتفاقية تأهيل ودعم فني مشتركة للاعتماد'
        QUALITY_WEEK = 'QUALITY_WEEK', 'فعالية أسبوع الجودة الوطني'

    title = models.CharField(max_length=255, verbose_name='عنوان البرنامج التدريبي أو ورشة العمل')
    program_kind = models.CharField(
        max_length=30,
        choices=ProgramKind.choices,
        default=ProgramKind.WORKSHOP,
        db_index=True,
        verbose_name='تصنيف الفعالية / الاتفاقية'
    )
    is_ministry_sponsored = models.BooleanField(
        default=False,
        db_index=True,
        verbose_name='برعاية وإشراف مشترك مع وزارة التعليم العالي والبحث العلمي'
    )
    partner_institution = models.ForeignKey(
        'institutions.Institution',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='qualification_agreements',
        verbose_name='المؤسسة التعليمية الشريكة (لاتفاقيات التأهيل)'
    )
    track = models.CharField(
        max_length=25,
        choices=AccreditationTrackType.choices,
        blank=True,
        null=True,
        verbose_name='المسار الأكاديمي المستهدف'
    )
    trainer_name = models.CharField(max_length=150, verbose_name='المدرب أو الخبير المحاضر')
    start_date = models.DateField(verbose_name='تاريخ بدء التدريب')
    end_date = models.DateField(verbose_name='تاريخ ختام التدريب')
    location_or_online = models.CharField(max_length=200, default='مقر المجلس - قاعة التدريب', verbose_name='مكان الانعقاد أو الرابط الافتراضي')
    target_audience = models.CharField(max_length=200, verbose_name='الفئة المستهدفة (عمداء جودة، مقيمون، منسقو برامج)')
    materials_url = models.URLField(blank=True, verbose_name='رابط المواد والحقائب التدريبية')
    is_active = models.BooleanField(default=True, verbose_name='متاح للتسجيل والمشاركة')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'برنامج تدريب وورشة عمل'
        verbose_name_plural = 'برامج التدريب والتأهيل'
        ordering = ['-start_date']

    def __str__(self):
        return f"{self.title} ({self.start_date})"


class TrainingParticipant(models.Model):
    program = models.ForeignKey(
        TrainingProgram,
        on_delete=models.CASCADE,
        related_name='participants',
        verbose_name='البرنامج التدريبي'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='attended_training_programs',
        verbose_name='المشارك'
    )
    attendance_rate = models.PositiveIntegerField(default=100, verbose_name='نسبة الحضور (%)')
    certificate_issued = models.BooleanField(default=False, verbose_name='صدرت شهادة مشاركة رسمية')
    registration_date = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'مشارك في برنامج تدريبي'
        verbose_name_plural = 'المشاركون في برامج التدريب'
        unique_together = ('program', 'user')

    def __str__(self):
        return f"{self.user} - {self.program.title}"


class SupportTicket(models.Model):
    class TicketCategory(models.TextChoices):
        TECHNICAL = 'TECHNICAL', 'دعم فني واستخدام المنصة'
        PROCEDURAL = 'PROCEDURAL', 'استفسار إجرائي ولائحي'
        STANDARDS = 'STANDARDS', 'استفسار حول المعايير والشواهد'
        FINANCIAL = 'FINANCIAL', 'استفسار مالي أو رسوم'
        QUALITY_COMPLAINT = 'QUALITY_COMPLAINT', 'بلاغ أو شكوى جودة أكاديمية (طالب/جمهور)'
        VERIFICATION_REQUEST = 'VERIFICATION_REQUEST', 'طلب تحقق رسمي ومصادقة على اعتماد مؤهل (أرباب عمل)'

    class TicketStatus(models.TextChoices):
        OPEN = 'OPEN', 'مفتوحة / جديدة'
        IN_PROGRESS = 'IN_PROGRESS', 'قيد المعالجة من الفريق الفني'
        RESOLVED = 'RESOLVED', 'تم الرد والحل'
        CLOSED = 'CLOSED', 'مغلقة'

    institution = models.ForeignKey(
        'institutions.Institution',
        on_delete=models.CASCADE,
        null=True,
        blank=True,
        related_name='support_tickets',
        verbose_name='المؤسسة التعليمية المعنية'
    )
    user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.CASCADE,
        related_name='created_support_tickets',
        verbose_name='المستخدم مقدم التذكرة'
    )
    ticket_number = models.CharField(max_length=50, unique=True, verbose_name='رقم التذكرة')
    target_institution_name = models.CharField(max_length=200, blank=True, verbose_name='اسم الجامعة أو الكلية المشكو في حقها / المستفسر عنها')
    verification_code = models.CharField(max_length=100, blank=True, verbose_name='رقم الشهادة / كود التحقق المطلوب مطابقتها')
    category = models.CharField(
        max_length=25,
        choices=TicketCategory.choices,
        default=TicketCategory.TECHNICAL,
        verbose_name='تصنيف الطلب'
    )
    subject = models.CharField(max_length=255, verbose_name='عنوان الاستفسار أو المشكلة')
    message = models.TextField(verbose_name='تفاصيل الاستفسار أو الطلب')
    status = models.CharField(
        max_length=20,
        choices=TicketStatus.choices,
        default=TicketStatus.OPEN,
        verbose_name='حالة التذكرة'
    )
    response_notes = models.TextField(blank=True, verbose_name='رد فريق الدعم الفني للمجلس')
    responded_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='handled_support_tickets',
        verbose_name='الموظف المجيب'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')
    resolved_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الإغلاق والحل')

    class Meta:
        verbose_name = 'طلب دعم فني واستفسار'
        verbose_name_plural = 'طلبات الدعم الفني والاستفسارات'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.ticket_number}] {self.subject} ({self.get_status_display()})"


class FeeSchedule(models.Model):
    class FeeCategory(models.TextChoices):
        ACCREDITATION = 'ACCREDITATION', 'رسوم الاعتماد الأكاديمي (مؤسسي / برامجي / طبي)'
        TECHNICAL_SUPPORT = 'TECHNICAL_SUPPORT', 'رسوم مسار الدعم الفني والتأهيل للاعتماد (رسم ثابت)'
        OPENING_READINESS = 'OPENING_READINESS', 'رسوم تقييم جاهزية الافتتاح والتراخيص'
        GRIEVANCE_APPEAL = 'GRIEVANCE_APPEAL', 'رسوم تقديم ونظر التظلمات والطعون'

    service_name = models.CharField(max_length=255, verbose_name='اسم الخدمة أو مسار الاعتماد')
    fee_category = models.CharField(
        max_length=25,
        choices=FeeCategory.choices,
        default=FeeCategory.ACCREDITATION,
        db_index=True,
        verbose_name='تصنيف بند الرسوم'
    )
    track = models.CharField(
        max_length=25,
        choices=AccreditationTrackType.choices,
        default=AccreditationTrackType.INSTITUTIONAL,
        blank=True,
        verbose_name='نوع ومسار الاعتماد'
    )
    regulatory_reference = models.CharField(max_length=200, verbose_name='السند القانوني ولائحة الرسوم الوزارية المعتمدة')
    amount_yer = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='الرسم القانوني المعتمد (ريال يمني)')
    installment_1_pct = models.PositiveSmallIntegerField(
        default=30,
        verbose_name='نسبة الدفعة الأولى عند تقديم الطلب (%)'
    )
    installment_2_pct = models.PositiveSmallIntegerField(
        default=40,
        verbose_name='نسبة الدفعة الثانية قبل الزيارة الميدانية (%)'
    )
    installment_3_pct = models.PositiveSmallIntegerField(
        default=30,
        verbose_name='نسبة الدفعة الثالثة قبل إصدار الشهادة (%)'
    )
    is_active = models.BooleanField(default=True, verbose_name='ساري المفعول')
    notes = models.TextField(blank=True, verbose_name='ملاحظات تنظيمية')

    class Meta:
        verbose_name = 'لائحة رسوم معتمدة'
        verbose_name_plural = 'لوائح الرسوم المعتمدة'

    def __str__(self):
        return f"{self.service_name} ({self.amount_yer:,.0f} ر.ي)"

    def calculate_installment(self, stage: str) -> tuple[Decimal, int]:
        """
        يحسب قيمة الدفعة آلياً وفق اللوائح المالية الوطنية دون أي تعديل يدوي.
        يُرجع (المبلغ بالريال اليمني، النسبة المئوية).
        """
        total = Decimal(self.amount_yer or 0)
        if stage in (
            Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE,
            Invoice.InstallmentStage.GRIEVANCE_FEE,
            Invoice.InstallmentStage.SINGLE_FULL,
        ):
            return total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 100

        pct1 = int(self.installment_1_pct or 30)
        pct2 = int(self.installment_2_pct or 40)
        pct3 = int(self.installment_3_pct or 30)

        amt1 = (total * Decimal(pct1) / Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        amt2 = (total * Decimal(pct2) / Decimal(100)).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
        if stage == Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION:
            return amt1, pct1
        if stage == Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT:
            return amt2, pct2
        if stage == Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE:
            # الدفعة الثالثة تغلق الرصيد بالكامل لضمان تطابق المجموع 100% دون فروقات تقريب
            amt3 = (total - amt1 - amt2).quantize(Decimal('0.01'), rounding=ROUND_HALF_UP)
            return amt3, pct3
        return total.quantize(Decimal('0.01'), rounding=ROUND_HALF_UP), 100


class Invoice(models.Model):
    class PaymentStatus(models.TextChoices):
        UNPAID = 'UNPAID', 'بانتظار السداد'
        PARTIALLY_PAID = 'PARTIALLY_PAID', 'مسدد جزئياً'
        PAID = 'PAID', 'مسدد بالكامل'
        EXEMPTED = 'EXEMPTED', 'معفى بقرار وزاري'

    class InstallmentStage(models.TextChoices):
        INSTALLMENT_1_APPLICATION = 'INSTALLMENT_1_APPLICATION', 'الدفعة الأولى (30% - عند تقديم الطلب)'
        INSTALLMENT_2_SITE_VISIT = 'INSTALLMENT_2_SITE_VISIT', 'الدفعة الثانية (40% - قبل الزيارة الميدانية)'
        INSTALLMENT_3_CERTIFICATE = 'INSTALLMENT_3_CERTIFICATE', 'الدفعة الثالثة والأخيرة (30% - قبل إصدار الشهادة)'
        TECHNICAL_SUPPORT_FEE = 'TECHNICAL_SUPPORT_FEE', 'رسوم مسار الدعم الفني والتأهيل للاعتماد (رسم ثابت)'
        GRIEVANCE_FEE = 'GRIEVANCE_FEE', 'رسوم تقديم ونظر التظلم'
        SINGLE_FULL = 'SINGLE_FULL', 'سداد دفعة واحدة (مسار آخر)'

    invoice_number = models.CharField(max_length=50, unique=True, verbose_name='رقم المطالبة المالية')
    application = models.ForeignKey(
        'accreditation.AccreditationApplication',
        on_delete=models.CASCADE,
        related_name='invoices',
        verbose_name='طلب الاعتماد المرتبط'
    )
    fee_schedule = models.ForeignKey(
        FeeSchedule,
        on_delete=models.PROTECT,
        verbose_name='بند الرسوم المعتمد'
    )
    installment_stage = models.CharField(
        max_length=35,
        choices=InstallmentStage.choices,
        default=InstallmentStage.SINGLE_FULL,
        db_index=True,
        verbose_name='مرحلة الدفعة المالية'
    )
    installment_percentage = models.PositiveSmallIntegerField(
        default=100,
        verbose_name='نسبة الدفعة من إجمالي الرسم (%)'
    )
    is_auto_calculated = models.BooleanField(
        default=True,
        verbose_name='محتسبة آلياً وفق اللوائح المالية الوطنية'
    )
    total_amount = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='إجمالي المبلغ المطلوب (ر.ي)')
    status = models.CharField(
        max_length=25,
        choices=PaymentStatus.choices,
        default=PaymentStatus.UNPAID,
        verbose_name='حالة السداد'
    )
    payment_reference = models.CharField(max_length=150, blank=True, verbose_name='رقم وتاريخ إشعار التوريد البنكي')
    proof_of_payment = models.FileField(
        upload_to='invoices/receipts/%Y/',
        blank=True,
        null=True,
        verbose_name='سند التوريد البنكي الرسمي'
    )
    receipt_voucher_number = models.CharField(
        max_length=60,
        blank=True,
        verbose_name='رقم سند/إيصال الاستلام الإلكتروني الصادر من الشؤون المالية'
    )
    financial_clearance_issued = models.BooleanField(
        default=False,
        verbose_name='صدر إشعار براءة الذمة / تأكيد السداد النهائي'
    )
    financial_clearance_number = models.CharField(
        max_length=60,
        blank=True,
        verbose_name='رقم إشعار براءة الذمة النهائية'
    )
    financial_clearance_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ إصدار براءة الذمة النهائية'
    )
    finance_notes = models.TextField(blank=True, verbose_name='ملاحظات التدقيق والمطابقة المالية')
    verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_invoices',
        verbose_name='المسؤول المالي المراجع'
    )
    issued_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ إصدار المطالبة')
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تأكيد السداد')

    class Meta:
        verbose_name = 'مطالبة وسداد مالي'
        verbose_name_plural = 'المطالبات والرسوم المالية'
        ordering = ['-issued_at']
        indexes = [
            models.Index(fields=['application', 'installment_stage', 'status'], name='idx_inv_app_stg_stat'),
            models.Index(fields=['status', '-issued_at'], name='idx_inv_stat_iss'),
        ]

    def __str__(self):
        return f"مطالبة ({self.invoice_number}) - {self.application.institution.name} ({self.get_status_display()})"

    @property
    def amount_due(self):
        return self.total_amount


class FinancialDisbursement(models.Model):
    """
    أمر صرف مالي لمستحقات وأجور فرق التقييم الخارجي، ومصروفات الزيارات الميدانية،
    ومستحقات فرق الدعم الفني واللجان وفق اللوائح المالية الوطنية المعتمدة.
    """
    class DisbursementType(models.TextChoices):
        REVIEWER_ALLOWANCE = 'REVIEWER_ALLOWANCE', 'مستحقات ومكافآت عضو فريق التقييم الخارجي'
        SITE_VISIT_EXPENSE = 'SITE_VISIT_EXPENSE', 'مصروفات وتكاليف النزول والزيارة الميدانية'
        TECH_SUPPORT_ALLOWANCE = 'TECH_SUPPORT_ALLOWANCE', 'مستحقات فريق الدعم الفني والتأهيل'
        COMMITTEE_ALLOWANCE = 'COMMITTEE_ALLOWANCE', 'مكافآت اللجان الفنية والتظلمات'

    class DisbursementStatus(models.TextChoices):
        PENDING = 'PENDING', 'قيد التجهيز المالي'
        APPROVED = 'APPROVED', 'معتمد للصرف'
        PAID = 'PAID', 'تم الصرف والتحويل'
        CANCELLED = 'CANCELLED', 'ملغى'

    disbursement_number = models.CharField(max_length=50, unique=True, verbose_name='رقم أمر الصرف')
    application = models.ForeignKey(
        'accreditation.AccreditationApplication',
        on_delete=models.CASCADE,
        related_name='financial_disbursements',
        verbose_name='طلب الاعتماد المرتبط'
    )
    linked_invoice = models.ForeignKey(
        Invoice,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='disbursements',
        verbose_name='المطالبة الممولة للصرف (غالباً الدفعة الثانية أو الدعم الفني)'
    )
    disbursement_type = models.CharField(
        max_length=30,
        choices=DisbursementType.choices,
        default=DisbursementType.REVIEWER_ALLOWANCE,
        verbose_name='بند الصرف'
    )
    recipient_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='received_disbursements',
        verbose_name='المستفيد المسجل بالنظام'
    )
    recipient_name = models.CharField(max_length=200, verbose_name='اسم المستفيد / الجهة')
    amount_yer = models.DecimalField(max_digits=12, decimal_places=2, verbose_name='مبلغ الصرف (ر.ي)')
    status = models.CharField(
        max_length=20,
        choices=DisbursementStatus.choices,
        default=DisbursementStatus.PENDING,
        verbose_name='حالة الصرف'
    )
    voucher_number = models.CharField(max_length=60, blank=True, verbose_name='رقم سند الصرف المالي')
    approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_disbursements',
        verbose_name='المعتمد للصرف (مدير عام الشؤون المالية)'
    )
    paid_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تنفيذ الصرف')
    notes = models.TextField(blank=True, verbose_name='بيان وملاحظات الصرف')
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ الإنشاء')

    class Meta:
        verbose_name = 'أمر صرف ومستحقات مالية'
        verbose_name_plural = 'أوامر الصرف ومستحقات اللجان والزيارات'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.disbursement_number}] {self.recipient_name} ({self.amount_yer:,.0f} ر.ي)"
