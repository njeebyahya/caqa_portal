"""
خدمة الاحتساب الآلي لرسوم الاعتماد الأكاديمي والدفعات الثلاث (30% / 40% / 30%)
ورسوم الدعم الفني الثابتة وفق اللوائح المالية الوطنية المعتمدة لمجلس الاعتماد الأكاديمي اليمني.

قاعدة حوكمة صارمة:
- لا يتدخل مدير عام الشؤون المالية في تحديد أو تعديل قيمة الرسوم يدوياً إطلاقاً؛
  إذ تُحتسب كافة المطالبات تلقائياً من جداول اللوائح المالية الوطنية (FeeSchedule).
"""
from decimal import Decimal
import uuid
from django.utils import timezone
from apps.operations.models import FeeSchedule, Invoice
from apps.standards.models import AccreditationTrackType


DEFAULT_NATIONAL_FEE_SCHEDULES = [
    {
        'fee_category': FeeSchedule.FeeCategory.ACCREDITATION,
        'track': AccreditationTrackType.INSTITUTIONAL,
        'service_name': 'رسوم الاعتماد المؤسسي الشامل للجامعات (3 دفعات: 30% / 40% / 30%)',
        'regulatory_reference': 'اللائحة المالية الوطنية لرسوم الاعتماد الأكاديمي - مسار الاعتماد المؤسسي',
        'amount_yer': Decimal('10000000.00'),
        'installment_1_pct': 30,
        'installment_2_pct': 40,
        'installment_3_pct': 30,
        'notes': 'تُقسّم آلياً: 30% عند تقديم الطلب، 40% قبل الزيارة الميدانية، 30% قبل إصدار الشهادة.',
    },
    {
        'fee_category': FeeSchedule.FeeCategory.ACCREDITATION,
        'track': AccreditationTrackType.PROGRAMMATIC,
        'service_name': 'رسوم الاعتماد البرامجي الأكاديمي (3 دفعات: 30% / 40% / 30%)',
        'regulatory_reference': 'اللائحة المالية الوطنية لرسوم الاعتماد الأكاديمي - مسار الاعتماد البرامجي',
        'amount_yer': Decimal('4000000.00'),
        'installment_1_pct': 30,
        'installment_2_pct': 40,
        'installment_3_pct': 30,
        'notes': 'تُقسّم آلياً: 30% عند تقديم الطلب، 40% قبل الزيارة الميدانية، 30% قبل إصدار الشهادة.',
    },
    {
        'fee_category': FeeSchedule.FeeCategory.ACCREDITATION,
        'track': AccreditationTrackType.MEDICAL_PROGRAMMATIC,
        'service_name': 'رسوم الاعتماد البرامجي الطبي والصحي - WFME (3 دفعات: 30% / 40% / 30%)',
        'regulatory_reference': 'اللائحة المالية الوطنية لرسوم الاعتماد الأكاديمي - المسار الطبي والصحي',
        'amount_yer': Decimal('5500000.00'),
        'installment_1_pct': 30,
        'installment_2_pct': 40,
        'installment_3_pct': 30,
        'notes': 'تُقسّم آلياً: 30% عند تقديم الطلب، 40% قبل الزيارة الميدانية، 30% قبل إصدار الشهادة.',
    },
    {
        'fee_category': FeeSchedule.FeeCategory.TECHNICAL_SUPPORT,
        'track': AccreditationTrackType.INSTITUTIONAL,
        'service_name': 'رسم مسار الدعم الفني والتأهيل للاعتماد المؤسسي (رسم ثابت منفصل)',
        'regulatory_reference': 'اللائحة المالية الوطنية - بند اتفاقيات الدعم الفني والتأهيل للاعتماد',
        'amount_yer': Decimal('1500000.00'),
        'installment_1_pct': 100,
        'installment_2_pct': 0,
        'installment_3_pct': 0,
        'notes': 'رسم ثابت منفصل لمسار الدعم الفني الاختياري (نزولات ميدانية، ورش تدريبية، استشارات فنية).',
    },
    {
        'fee_category': FeeSchedule.FeeCategory.TECHNICAL_SUPPORT,
        'track': AccreditationTrackType.PROGRAMMATIC,
        'service_name': 'رسم مسار الدعم الفني والتأهيل للاعتماد البرامجي (رسم ثابت منفصل)',
        'regulatory_reference': 'اللائحة المالية الوطنية - بند اتفاقيات الدعم الفني والتأهيل للاعتماد',
        'amount_yer': Decimal('800000.00'),
        'installment_1_pct': 100,
        'installment_2_pct': 0,
        'installment_3_pct': 0,
        'notes': 'رسم ثابت منفصل لمسار الدعم الفني الاختياري للبرامج الأكاديمية.',
    },
    {
        'fee_category': FeeSchedule.FeeCategory.TECHNICAL_SUPPORT,
        'track': AccreditationTrackType.MEDICAL_PROGRAMMATIC,
        'service_name': 'رسم مسار الدعم الفني والتأهيل للبرامج الطبية والصحية (رسم ثابت منفصل)',
        'regulatory_reference': 'اللائحة المالية الوطنية - بند اتفاقيات الدعم الفني والتأهيل للاعتماد الطبي',
        'amount_yer': Decimal('1000000.00'),
        'installment_1_pct': 100,
        'installment_2_pct': 0,
        'installment_3_pct': 0,
        'notes': 'رسم ثابت منفصل لمسار الدعم الفني الاختياري للبرامج الطبية والصحية.',
    },
]


def ensure_default_caqa_fee_schedules():
    """
    يضمن وجود بنود اللوائح المالية الوطنية الافتراضية المفعّلة للدفعات الثلاث (30/40/30)
    ورسوم الدعم الفني الثابتة بشكل آمن دون استبدال البنود المعدّلة مسبقاً.
    """
    created_or_existing = []
    for item in DEFAULT_NATIONAL_FEE_SCHEDULES:
        existing = FeeSchedule.objects.filter(
            fee_category=item['fee_category'],
            track=item['track'],
            is_active=True,
        ).first()
        if existing:
            # ضمان تثبيت نسب الدفعات الثلاث للمسارات الاعتمادية إذا كانت غير مضبوطة
            if item['fee_category'] == FeeSchedule.FeeCategory.ACCREDITATION:
                if (existing.installment_1_pct + existing.installment_2_pct + existing.installment_3_pct) != 100:
                    existing.installment_1_pct = 30
                    existing.installment_2_pct = 40
                    existing.installment_3_pct = 30
                    existing.save(update_fields=['installment_1_pct', 'installment_2_pct', 'installment_3_pct'])
            created_or_existing.append(existing)
        else:
            obj = FeeSchedule.objects.create(is_active=True, **item)
            created_or_existing.append(obj)
    return created_or_existing


def get_active_accreditation_fee_schedule(track: str) -> FeeSchedule:
    """يرجع لائحة رسوم الاعتماد السارية لمسار الطلب (مؤسسي / برامجي / طبي)."""
    schedule = FeeSchedule.objects.filter(
        fee_category=FeeSchedule.FeeCategory.ACCREDITATION,
        track=track,
        is_active=True,
    ).order_by('id').first()
    if not schedule:
        ensure_default_caqa_fee_schedules()
        schedule = FeeSchedule.objects.filter(
            fee_category=FeeSchedule.FeeCategory.ACCREDITATION,
            track=track,
            is_active=True,
        ).order_by('id').first()
    if not schedule:
        schedule = FeeSchedule.objects.filter(
            fee_category=FeeSchedule.FeeCategory.ACCREDITATION,
            is_active=True,
        ).order_by('id').first()
    return schedule


def get_active_technical_support_fee_schedule(track: str = None) -> FeeSchedule:
    """يرجع لائحة الرسم الثابت المنفصل للدعم الفني."""
    qs = FeeSchedule.objects.filter(
        fee_category=FeeSchedule.FeeCategory.TECHNICAL_SUPPORT,
        is_active=True,
    )
    schedule = qs.filter(track=track).order_by('id').first() if track else None
    if not schedule:
        schedule = qs.order_by('id').first()
    if not schedule:
        ensure_default_caqa_fee_schedules()
        qs = FeeSchedule.objects.filter(
            fee_category=FeeSchedule.FeeCategory.TECHNICAL_SUPPORT,
            is_active=True,
        )
        schedule = (qs.filter(track=track).order_by('id').first() if track else None) or qs.order_by('id').first()
    return schedule


def get_application_fee_breakdown(application) -> dict:
    """
    يحسب تفصيل الرسوم الكلي والدفعات الثلاث (30% / 40% / 30%) تلقائياً لطلب الاعتماد.
    """
    schedule = get_active_accreditation_fee_schedule(application.track)
    inst1_amt, inst1_pct = schedule.calculate_installment(Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
    inst2_amt, inst2_pct = schedule.calculate_installment(Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT)
    inst3_amt, inst3_pct = schedule.calculate_installment(Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
    return {
        'fee_schedule': schedule,
        'total_amount': schedule.amount_yer,
        'installment_1': {'amount': inst1_amt, 'pct': inst1_pct},
        'installment_2': {'amount': inst2_amt, 'pct': inst2_pct},
        'installment_3': {'amount': inst3_amt, 'pct': inst3_pct},
    }


def _generate_invoice_number(prefix: str, app_pk: int) -> str:
    year = timezone.now().year
    token = uuid.uuid4().hex[:5].upper()
    return f"INV-{prefix}-{year}-{app_pk:04d}-{token}"


def issue_installment_invoice(application, stage: str) -> Invoice:
    """
    يُصدر مطالبة الدفعة المطلوبة آلياً بالكامل وفق اللوائح المالية الوطنية
    (دون أي تدخل يدوي في المبلغ). يعيد المطالبة القائمة إن وُجدت لنفس المرحلة.
    """
    existing = Invoice.objects.filter(
        application=application,
        installment_stage=stage,
    ).order_by('-issued_at').first()
    if existing:
        return existing

    if stage == Invoice.InstallmentStage.TECHNICAL_SUPPORT_FEE:
        schedule = get_active_technical_support_fee_schedule(application.track)
        prefix = 'TS'
    else:
        schedule = get_active_accreditation_fee_schedule(application.track)
        prefix_map = {
            Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION: 'I1',
            Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT: 'I2',
            Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE: 'I3',
        }
        prefix = prefix_map.get(stage, 'AC')

    amount, pct = schedule.calculate_installment(stage)
    invoice = Invoice.objects.create(
        invoice_number=_generate_invoice_number(prefix, application.pk),
        application=application,
        fee_schedule=schedule,
        installment_stage=stage,
        installment_percentage=pct,
        is_auto_calculated=True,
        total_amount=amount,
        status=Invoice.PaymentStatus.UNPAID,
    )

    # مزامنة التكلفة الكلية للطلب من اللائحة الآلية عند إصدار الدفعة الأولى
    if stage == Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION:
        application.cost_amount = schedule.amount_yer
        application.cost_currency = 'YER'
        application.cost_breakdown_notes = (
            f"محتسبة آلياً وفق: {schedule.regulatory_reference} | "
            f"الإجمالي: {schedule.amount_yer:,.0f} ر.ي "
            f"(الدفعة 1: {schedule.installment_1_pct}%، الدفعة 2: {schedule.installment_2_pct}%، الدفعة 3: {schedule.installment_3_pct}%)"
        )
        application.save(update_fields=['cost_amount', 'cost_currency', 'cost_breakdown_notes'])

    return invoice


def confirm_invoice_payment(invoice: Invoice, finance_user, notes: str = '') -> Invoice:
    """
    يُعتمد السداد المالي للمطالبة بواسطة مدير عام الشؤون المالية،
    ويُصدر سند الاستلام الإلكتروني (وإشعار براءة الذمة النهائية للدفعة الثالثة)،
    ويحدّث أعلام الاستيفاء المالي على طلب الاعتماد.
    """
    now = timezone.now()
    year = now.year
    if not invoice.receipt_voucher_number:
        invoice.receipt_voucher_number = f"RV-{year}-{invoice.pk:05d}"

    invoice.status = Invoice.PaymentStatus.PAID
    invoice.verified_by = finance_user
    invoice.paid_at = now
    if notes:
        invoice.finance_notes = notes

    update_fields = ['status', 'verified_by', 'paid_at', 'receipt_voucher_number', 'finance_notes']
    if invoice.installment_stage == Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE:
        invoice.financial_clearance_issued = True
        if not invoice.financial_clearance_number:
            invoice.financial_clearance_number = f"FIN-CLR-{year}-{invoice.application_id:04d}-{invoice.pk:04d}"
        invoice.financial_clearance_at = now
        update_fields += ['financial_clearance_issued', 'financial_clearance_number', 'financial_clearance_at']

    invoice.save(update_fields=update_fields)

    app = invoice.application
    if invoice.installment_stage == Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION:
        app.installment_1_cleared = True
        app.save(update_fields=['installment_1_cleared'])
    elif invoice.installment_stage == Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT:
        app.installment_2_cleared = True
        app.save(update_fields=['installment_2_cleared'])
    elif invoice.installment_stage == Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE:
        app.installment_3_cleared = True
        app.save(update_fields=['installment_3_cleared'])

    return invoice


def is_certificate_financially_cleared(application) -> bool:
    """
    قفل مالي صارم (Hard Gate):
    لا يجوز إصدار شهادة الاعتماد الرسمية إلا بعد تأكيد مدير عام الشؤون المالية
    لاستيفاء الدفعة الثالثة والأخيرة (30%) وإصدار إشعار براءة الذمة النهائية.
    """
    if getattr(application, 'installment_3_cleared', False):
        return True
    return Invoice.objects.filter(
        application=application,
        installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
        status__in=[Invoice.PaymentStatus.PAID, Invoice.PaymentStatus.EXEMPTED],
        financial_clearance_issued=True,
    ).exists()
