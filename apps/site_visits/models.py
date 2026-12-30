from django.db import models
from django.conf import settings

class SiteVisitSchedule(models.Model):
    class VisitStatus(models.TextChoices):
        SCHEDULED = 'SCHEDULED', 'مجدولة ومؤكدة'
        IN_PROGRESS = 'IN_PROGRESS', 'الزيارة جارية حالياً على أرض الواقع'
        COMPLETED = 'COMPLETED', 'اكتملت الزيارة الميدانية'
        POSTPONED = 'POSTPONED', 'مؤجلة'

    application = models.OneToOneField(
        'accreditation.AccreditationApplication',
        on_delete=models.CASCADE,
        related_name='site_visit',
        verbose_name='طلب الاعتماد'
    )
    plan_title = models.CharField(
        max_length=255,
        default='الزيارة الأولية ومطابقة التقييم الذاتي والشواهد',
        verbose_name='مسمى / نوع خطة الزيارة'
    )
    start_date = models.DateField(verbose_name='تاريخ بدء الزيارة الميدانية')
    end_date = models.DateField(verbose_name='تاريخ اختتام الزيارة الميدانية')
    visit_location = models.CharField(max_length=255, verbose_name='المقر الرئيسي والمنشآت المشمولة بالزيارة')
    agenda_details = models.TextField(verbose_name='البرنامج الزمني والجدول اليومي للزيارة الميدانية')
    logistics_coordinator = models.CharField(max_length=150, blank=True, verbose_name='منسق الزيارة والمسؤول اللوجستي من المؤسسة')
    # ضوابط دليل 2022 ص61: تكليف منسق المؤسسة + المدة الرسمية (3 أيام برامجي / 1-2 أسبوع مؤسسي) + التمديد + المصادر التعليمية
    university_appointed_coordinator = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='uni_coordinated_site_visits',
        verbose_name='حساب منسق الزيارة المكلّف من المؤسسة (ص61)'
    )
    university_coordinator_phone = models.CharField(
        max_length=50,
        blank=True,
        verbose_name='هاتف منسق الزيارة من المؤسسة'
    )
    planned_duration_days = models.PositiveSmallIntegerField(
        default=3,
        verbose_name='مدة الزيارة المخططة بالأيام (3 أيام برامجي / 7–14 يوماً مؤسسي — ص61)'
    )
    extension_requested_days = models.PositiveSmallIntegerField(
        default=0,
        verbose_name='أيام التمديد المطلوبة من فريق التقييم (ص61)'
    )
    extension_request_reason = models.TextField(
        blank=True,
        verbose_name='مبررات طلب تمديد مدة الزيارة الميدانية'
    )
    extension_approved = models.BooleanField(
        default=False,
        verbose_name='تمت الموافقة على تمديد مدة الزيارة الميدانية'
    )
    extension_approved_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='approved_site_visit_extensions',
        verbose_name='معتمد تمديد الزيارة الميدانية'
    )
    extension_approved_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ اعتماد التمديد'
    )
    educational_resources_evaluation = models.TextField(
        blank=True,
        verbose_name='تقييم المصادر التعليمية (الكتب والمراجع والدوريات، وسائل الاختبارات، ومشروعات التخرج — ص61)'
    )
    scheduling_within_3_months = models.BooleanField(
        default=True,
        verbose_name='التزام الجدولة خلال مدة لا تتعدى 3 أشهر من استلام الدراسة الذاتية (ص61)'
    )
    status = models.CharField(
        max_length=20,
        choices=VisitStatus.choices,
        default=VisitStatus.SCHEDULED,
        verbose_name='حالة الزيارة'
    )
    final_exit_meeting_notes = models.TextField(blank=True, verbose_name='محضر اللقاء الختامي الشفوي مع قيادة المؤسسة')
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'جدول الزيارة الميدانية'
        verbose_name_plural = 'جداول الزيارات الميدانية'

    def __str__(self):
        return f"زيارة ميدانية لطلب ({self.application.application_number}) من {self.start_date} إلى {self.end_date}"


class FacilityInspection(models.Model):
    class FacilityCategory(models.TextChoices):
        CLASSROOMS = 'CLASSROOMS', 'القاعات والمدرجات الدراسية'
        LABS = 'LABS', 'المعامل والمختبرات والورش التخصصية'
        LIBRARY = 'LIBRARY', 'المكتبة المركزية ومصادر التعلم وقواعد البيانات'
        CLINICAL_TRAINING = 'CLINICAL_TRAINING', 'المستشفيات والمراكز السريرية والتدريب الميداني'
        IT_INFRASTRUCTURE = 'IT_INFRASTRUCTURE', 'البنية التحتية لتكنولوجيا المعلومات والشبكات'
        STUDENT_SERVICES = 'STUDENT_SERVICES', 'المرافق الطلابية والخدمات العامة والسلامة'

    class AdequacyLevel(models.TextChoices):
        EXCELLENT = 'EXCELLENT', 'ممتاز ومطابق لأعلى المعايير'
        ADEQUATE = 'ADEQUATE', 'كافي ومستوفٍ للحد الأدنى المطلوب'
        NEEDS_IMPROVEMENT = 'NEEDS_IMPROVEMENT', 'بحاجة إلى تجهيزات وصيانة إضافية'
        INADEQUATE = 'INADEQUATE', 'غير ملائم ولا يلبي متطلبات البرنامج/المؤسسة'

    visit = models.ForeignKey(
        SiteVisitSchedule,
        on_delete=models.CASCADE,
        related_name='facility_inspections',
        verbose_name='الزيارة الميدانية'
    )
    category = models.CharField(
        max_length=30,
        choices=FacilityCategory.choices,
        verbose_name='نوع المرفق'
    )
    facility_name = models.CharField(max_length=200, verbose_name='اسم المرفق / المعمل / القاعة')
    inspector = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='عضو الفريق المعاين'
    )
    capacity_students = models.PositiveIntegerField(default=30, verbose_name='السعة الاستيعابية التقديرية')
    adequacy_rating = models.CharField(
        max_length=25,
        choices=AdequacyLevel.choices,
        default=AdequacyLevel.ADEQUATE,
        verbose_name='مستوى الملاءمة والتجهيز'
    )
    safety_compliance = models.BooleanField(default=True, verbose_name='مستوفي شروط السلامة المهنية والإخلاء')
    detailed_observations = models.TextField(verbose_name='الملاحظات التفصيلية للمعاينة')
    inspection_date = models.DateField(auto_now_add=True, verbose_name='تاريخ المعاينة')

    class Meta:
        verbose_name = 'معاينة مرفق / معمل'
        verbose_name_plural = 'معاينات المرافق والمعامل'

    def __str__(self):
        return f"{self.facility_name} ({self.get_category_display()}) - {self.get_adequacy_rating_display()}"


class StakeholderInterview(models.Model):
    class StakeholderGroup(models.TextChoices):
        LEADERSHIP = 'LEADERSHIP', 'القيادات الأكاديمية ورؤساء الأقسام والعمداء'
        FACULTY = 'FACULTY', 'أعضاء هيئة التدريس والهيئة المعاونة'
        CURRENT_STUDENTS = 'CURRENT_STUDENTS', 'الطلاب المقيدون في مختلف المستويات'
        ADMIN_STAFF = 'ADMIN_STAFF', 'الكادر الإداري والفني والتقني'
        ALUMNI = 'ALUMNI', 'الخريجون من الدفعات السابقة'
        EMPLOYERS = 'EMPLOYERS', 'أرباب العمل وممثلو سوق العمل والجهات التدريبية'
        SSR_PREPARATION_TEAM = 'SSR_PREPARATION_TEAM', 'معدّو دراسة التقييم الذاتي (اللجنتان الإشرافية والتنفيذية — ص61)'

    visit = models.ForeignKey(
        SiteVisitSchedule,
        on_delete=models.CASCADE,
        related_name='interviews',
        verbose_name='الزيارة الميدانية'
    )
    target_group = models.CharField(
        max_length=30,
        choices=StakeholderGroup.choices,
        verbose_name='الفئة المستهدفة في المقابلة'
    )
    conducted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='المحكّم الذي أدار المقابلة'
    )
    attendees_count = models.PositiveIntegerField(default=10, verbose_name='عدد الحاضرين في جلسة المقابلة')
    interview_date = models.DateTimeField(verbose_name='موعد المقابلة')
    key_themes_discussed = models.TextField(verbose_name='محاور النقاش والأسئلة المطروحة')
    feedback_summary = models.TextField(verbose_name='ملخص إفادات وانطباعات الحاضرين')
    satisfaction_level = models.CharField(
        max_length=30,
        default='عالٍ عموماً مع ملاحظات',
        verbose_name='مستوى الرضا العام للفئة'
    )

    class Meta:
        verbose_name = 'محضر مقابلة أصحاب المصلحة'
        verbose_name_plural = 'محاضر مقابلات أصحاب المصلحة'

    def __str__(self):
        return f"مقابلة: {self.get_target_group_display()} (عدد: {self.attendees_count})"


class AcademicAuditRecord(models.Model):
    class AuditType(models.TextChoices):
        EXAM_PAPERS = 'EXAM_PAPERS', 'عينات من نماذج الاختبارات والسلالم التصحيحية'
        STUDENT_WORK = 'STUDENT_WORK', 'عينات من أعمال ومشاريع الطلاب والتكاليف'
        COURSE_PORTFOLIO = 'COURSE_PORTFOLIO', 'ملفات المقررات الدراسية (Course Files)'
        FACULTY_FILES = 'FACULTY_FILES', 'ملفات أعضاء هيئة التدريس والإنتاج العلمي'
        GRADE_RECORDS = 'GRADE_RECORDS', 'سجلات ومطابقة رصد الدرجات والكنترول'

    class ComplianceLevel(models.TextChoices):
        FULLY_COMPLIANT = 'FULLY_COMPLIANT', 'مطابق تماماً لمعايير نتاجات التعلم والنزاهة'
        MINOR_ISSUES = 'MINOR_ISSUES', 'مطابق بشكل عام مع ملاحظات فنية بسيطة'
        NON_COMPLIANT = 'NON_COMPLIANT', 'غير مطابق أو يفتقر لأدلة القياس والتوثيق'

    visit = models.ForeignKey(
        SiteVisitSchedule,
        on_delete=models.CASCADE,
        related_name='academic_audits',
        verbose_name='الزيارة الميدانية'
    )
    audit_type = models.CharField(
        max_length=30,
        choices=AuditType.choices,
        verbose_name='نوع الفحص الأكاديمي'
    )
    course_or_subject = models.CharField(max_length=200, verbose_name='المقرر أو العينة التي تم فحصها')
    sampling_details = models.CharField(max_length=255, verbose_name='حجم وتفاصيل العينة العشوائية المفحوصة')
    auditor = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.PROTECT,
        verbose_name='المحكّم الفاحص'
    )
    compliance_rating = models.CharField(
        max_length=25,
        choices=ComplianceLevel.choices,
        default=ComplianceLevel.FULLY_COMPLIANT,
        verbose_name='مستوى المطابقة الأكاديمية'
    )
    findings_and_evidence = models.TextField(verbose_name='النتائج والشواهد المرصودة')
    audit_date = models.DateField(auto_now_add=True)

    class Meta:
        verbose_name = 'سجل تدقيق وفحص أكاديمي'
        verbose_name_plural = 'سجلات التدقيق الأكاديمي'

    def __str__(self):
        return f"تدقيق {self.get_audit_type_display()} - {self.course_or_subject}"


class AccreditationVisitRecord(models.Model):
    """
    السجل المتعدد للزيارات الميدانية السبع الرسمية المعتمدة في دليل أبريل 2022 (ص66–68):
    1) زيارة الدعم الفني
    2) زيارة فريق التحقق (الفحص الأولي للجاهزية)
    3) الزيارة التتابعية (المتابعة واستيفاء النواقص)
    4) زيارة فريق المراجعين الخارجيين (3 أيام برامجي / 1-2 أسبوع مؤسسي + تمديد)
    5) الزيارة المفاجئة غير المجدولة (قبل قرار الاعتماد أو بعده دون إشعار مسبق)
    6) زيارة رفع الاعتماد المشروط
    7) زيارة المتابعة السنوية الدورية
    """
    class OfficialVisitType(models.TextChoices):
        TECHNICAL_SUPPORT = 'TECHNICAL_SUPPORT', '1. زيارة الدعم الفني والتأهيل'
        VERIFICATION_TEAM = 'VERIFICATION_TEAM', '2. زيارة فريق التحقق (الفحص الأولي للجاهزية)'
        SEQUENTIAL_FOLLOWUP = 'SEQUENTIAL_FOLLOWUP', '3. الزيارة التتابعية (المتابعة واستيفاء النواقص)'
        EXTERNAL_REVIEWERS = 'EXTERNAL_REVIEWERS', '4. زيارة فريق المراجعين الخارجيين (3 أيام برامجي / 1-2 أسبوع مؤسسي)'
        SURPRISE_UNSCHEDULED = 'SURPRISE_UNSCHEDULED', '5. الزيارة المفاجئة غير المجدولة (دون إشعار مسبق — ص68)'
        CONDITIONAL_LIFT = 'CONDITIONAL_LIFT', '6. زيارة رفع الاعتماد المشروط'
        ANNUAL_FOLLOWUP = 'ANNUAL_FOLLOWUP', '7. زيارة المتابعة السنوية الدورية'

    class TimingContext(models.TextChoices):
        PRE_DECISION = 'PRE_DECISION', 'قبل صدور قرار الاعتماد'
        POST_DECISION = 'POST_DECISION', 'بعد صدور قرار الاعتماد (رقابة ومتابعة)'

    class RecordStatus(models.TextChoices):
        SCHEDULED = 'SCHEDULED', 'مجدولة / مكلفة'
        IN_PROGRESS = 'IN_PROGRESS', 'قيد التنفيذ الميداني'
        COMPLETED = 'COMPLETED', 'مكتملة ومرفوع تقريرها'
        CANCELLED = 'CANCELLED', 'ملغاة'

    visit_code = models.CharField(max_length=50, unique=True, verbose_name='الرقم المرجعي للزيارة')
    institution = models.ForeignKey(
        'institutions.Institution',
        on_delete=models.CASCADE,
        related_name='official_visits',
        verbose_name='المؤسسة التعليمية'
    )
    application = models.ForeignKey(
        'accreditation.AccreditationApplication',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='official_visit_records',
        verbose_name='طلب الاعتماد المرتبط (اختياري للزيارات المفاجئة العامة)'
    )
    visit_type = models.CharField(
        max_length=30,
        choices=OfficialVisitType.choices,
        db_index=True,
        verbose_name='نوع الزيارة الرسمي (الأنواع السبعة — ص66–68)'
    )
    timing_context = models.CharField(
        max_length=20,
        choices=TimingContext.choices,
        default=TimingContext.PRE_DECISION,
        verbose_name='توقيت الزيارة (قبل القرار / بعد القرار)'
    )
    is_unannounced = models.BooleanField(
        default=False,
        verbose_name='زيارة مفاجئة بدون إشعار مسبق للمؤسسة'
    )
    planned_duration_days = models.PositiveSmallIntegerField(
        default=3,
        verbose_name='المدة المقررة للزيارة (أيام)'
    )
    extension_days = models.PositiveSmallIntegerField(
        default=0,
        verbose_name='أيام التمديد المضافة للزيارة (ص67)'
    )
    extension_reason = models.TextField(blank=True, verbose_name='مبرر تمديد مدة الزيارة')
    start_date = models.DateField(verbose_name='تاريخ بدء الزيارة')
    end_date = models.DateField(verbose_name='تاريخ انتهاء الزيارة')
    visit_location = models.CharField(max_length=255, blank=True, verbose_name='المقر والمنشآت المشمولة بالزيارة')
    objectives_and_scope = models.TextField(verbose_name='أهداف ونطاق الزيارة الميدانية')
    findings_report = models.TextField(blank=True, verbose_name='تقرير ونتائج الزيارة الميدانية')
    recommendations = models.TextField(blank=True, verbose_name='التوصيات المرفوعة للمجلس')
    status = models.CharField(
        max_length=20,
        choices=RecordStatus.choices,
        default=RecordStatus.SCHEDULED,
        db_index=True,
        verbose_name='حالة الزيارة'
    )
    ordered_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='ordered_official_visits',
        verbose_name='المصدر لأمر الزيارة'
    )
    assigned_visitors = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='assigned_official_visits',
        verbose_name='أعضاء فريق الزيارة المكلفون'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    completed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اكتمال الزيارة')

    class Meta:
        verbose_name = 'سجل زيارة رسمية (الأنواع السبعة)'
        verbose_name_plural = 'سجلات الزيارات السبع الرسمية والمفاجئة'
        ordering = ['-start_date', '-created_at']

    def __str__(self):
        return f"[{self.visit_code}] {self.get_visit_type_display()} — {self.institution.name}"

    @property
    def total_duration_days(self):
        return (self.planned_duration_days or 0) + (self.extension_days or 0)
