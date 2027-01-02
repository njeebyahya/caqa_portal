import uuid
from io import BytesIO
from django.db import models
from django.conf import settings
from django.utils import timezone
from django.core.files.base import ContentFile
from apps.standards.models import AcademicSector

class Institution(models.Model):
    class InstitutionType(models.TextChoices):
        PUBLIC_UNIVERSITY = 'PUBLIC_UNIVERSITY', 'جامعة حكومية'
        PRIVATE_UNIVERSITY = 'PRIVATE_UNIVERSITY', 'جامعة أهلية / خاصة'
        UNIVERSITY_COLLEGE = 'UNIVERSITY_COLLEGE', 'كلية جامعية مجتمعية'
        HIGHER_INSTITUTE = 'HIGHER_INSTITUTE', 'معهد عالي'

    class StructureType(models.TextChoices):
        MULTI_COLLEGE = 'MULTI_COLLEGE', 'جامعة متعددة الكليات والأقسام'
        SINGLE_COLLEGE = 'SINGLE_COLLEGE', 'كلية جامعية / مؤسسة تخصصية (كلية واحدة مدمجة)'

    name = models.CharField(max_length=255, verbose_name='اسم المؤسسة التعليمية')
    name_en = models.CharField(max_length=255, blank=True, verbose_name='اسم المؤسسة بالإنجليزية')
    code = models.CharField(max_length=50, unique=True, verbose_name='الرمز التعريفي للمؤسسة')
    institution_type = models.CharField(
        max_length=30,
        choices=InstitutionType.choices,
        default=InstitutionType.PUBLIC_UNIVERSITY,
        verbose_name='نوع المؤسسة'
    )
    structure_type = models.CharField(
        max_length=30,
        choices=StructureType.choices,
        default=StructureType.MULTI_COLLEGE,
        verbose_name='نوع الهيكل التنظيمي للمؤسسة'
    )
    decree_number = models.CharField(max_length=100, blank=True, verbose_name='رقم وتاريخ قرار الإنشاء الجمهوري/الوزاري')
    establishment_year = models.PositiveIntegerField(null=True, blank=True, verbose_name='سنة التأسيس')
    governorate = models.CharField(max_length=100, verbose_name='المحافظة')
    city = models.CharField(max_length=100, blank=True, verbose_name='المدينة')
    address = models.TextField(blank=True, verbose_name='العنوان والمقر الرئيسي')
    website = models.URLField(blank=True, verbose_name='الموقع الإلكتروني الرسمي')
    official_email = models.EmailField(verbose_name='البريد الإلكتروني الرسمي')
    official_phone = models.CharField(max_length=50, verbose_name='الهاتف الرسمي')
    president_name = models.CharField(max_length=150, verbose_name='اسم رئيس الجامعة / عميد المؤسسة')
    quality_center_dean = models.CharField(max_length=150, blank=True, verbose_name='عميد / مدير مركز التطوير وضمان الجودة')
    logo = models.FileField(
        upload_to='branding/institutions/%Y/',
        null=True,
        blank=True,
        verbose_name='الشعار الرسمي للمؤسسة التعليمية / الجامعة'
    )
    logo_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ تحديث شعار الجامعة'
    )
    created_at = models.DateTimeField(auto_now_add=True, verbose_name='تاريخ التسجيل بالبوابة')

    class Meta:
        verbose_name = 'مؤسسة تعليم عالي'
        verbose_name_plural = 'مؤسسات التعليم العالي'
        ordering = ['name']

    def __str__(self):
        return f"{self.name} ({self.get_institution_type_display()})"

    @property
    def logo_url(self):
        try:
            return self.logo.url if (self.logo and self.logo.name) else ''
        except Exception:
            return ''

    @property
    def license_number(self):
        """Safe alias for decree_number to ensure template and backward compatibility."""
        return self.decree_number

    @property
    def is_single_college(self):
        """True if the institution is configured as a single college or has only 1 college."""
        return self.structure_type == self.StructureType.SINGLE_COLLEGE or self.colleges.count() <= 1


class College(models.Model):
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name='colleges',
        verbose_name='المؤسسة التابعة لها'
    )
    name = models.CharField(max_length=255, verbose_name='اسم الكلية')
    establishment_year = models.PositiveIntegerField(null=True, blank=True, verbose_name='سنة التأسيس')
    dean_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chaired_colleges',
        verbose_name='عميد الكلية (حساب البوابة)'
    )
    dean_name = models.CharField(max_length=150, blank=True, verbose_name='اسم عميد الكلية')
    quality_officer_user = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='quality_managed_colleges',
        verbose_name='مسؤول وحدة ضمان الجودة بالكلية (حساب البوابة)'
    )
    email = models.EmailField(blank=True, verbose_name='البريد الإلكتروني للكلية')
    phone = models.CharField(max_length=50, blank=True, verbose_name='هاتف الكلية')
    logo = models.FileField(
        upload_to='branding/colleges/%Y/',
        null=True,
        blank=True,
        verbose_name='الشعار الرسمي للكلية'
    )
    logo_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ تحديث شعار الكلية'
    )
    ministry_license_number = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رقم الترخيص الرسمي بافتتاح الكلية من وزير التعليم العالي'
    )
    ministry_license_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ قرار الترخيص الوزاري بافتتاح الكلية'
    )
    ministry_license_file = models.FileField(
        upload_to='institutions/licenses/colleges/%Y/',
        null=True,
        blank=True,
        verbose_name='وثيقة الترخيص الرسمي بافتتاح الكلية (PDF / صورة)'
    )
    electronic_license_ref = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='مرجع الترخيص الإلكتروني (من دورة طلب الافتتاح)'
    )
    linked_license = models.ForeignKey(
        'HigherEducationLicense',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='linked_colleges',
        verbose_name='شهادة الترخيص الوزاري المرتبطة (من خزنة التراخيص)'
    )

    class Meta:
        verbose_name = 'كلية'
        verbose_name_plural = 'الكليات'
        ordering = ['institution', 'name']
        unique_together = ('institution', 'name')

    def __str__(self):
        return f"{self.name} - {self.institution.name}"

    @property
    def effective_dean_name(self):
        if self.dean_user:
            return self.dean_user.get_full_name() or self.dean_user.username
        return self.dean_name or 'لم يُعين عميد بعد'

    @property
    def effective_quality_officer_name(self):
        if self.quality_officer_user:
            return self.quality_officer_user.get_full_name() or self.quality_officer_user.username
        return 'لم يُحدد مسؤول جودة بعد'

    @property
    def logo_url(self):
        try:
            return self.logo.url if (self.logo and self.logo.name) else ''
        except Exception:
            return ''


class Department(models.Model):
    college = models.ForeignKey(
        College,
        on_delete=models.CASCADE,
        related_name='departments',
        verbose_name='الكلية التابع لها'
    )
    name = models.CharField(max_length=255, verbose_name='اسم القسم الأكاديمي')
    head_name = models.CharField(max_length=150, blank=True, verbose_name='رئيس القسم')
    establishment_year = models.PositiveIntegerField(null=True, blank=True, verbose_name='سنة التأسيس')
    ministry_license_number = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رقم الترخيص الرسمي بافتتاح القسم من وزير التعليم العالي'
    )
    ministry_license_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ قرار الترخيص الوزاري بافتتاح القسم'
    )
    ministry_license_file = models.FileField(
        upload_to='institutions/licenses/departments/%Y/',
        null=True,
        blank=True,
        verbose_name='وثيقة الترخيص الرسمي بافتتاح القسم (PDF / صورة)'
    )
    electronic_license_ref = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='مرجع الترخيص الإلكتروني (من دورة طلب الافتتاح)'
    )
    linked_license = models.ForeignKey(
        'HigherEducationLicense',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='linked_departments',
        verbose_name='شهادة الترخيص الوزاري المرتبطة (من خزنة التراخيص)'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'قسم أكاديمي'
        verbose_name_plural = 'الأقسام الأكاديمية'
        ordering = ['college__institution', 'college', 'name']
        unique_together = ('college', 'name')

    def __str__(self):
        prefix = '' if self.name.strip().startswith('قسم') else 'قسم '
        return f"{prefix}{self.name} - {self.college.name}"


class AcademicProgram(models.Model):
    class DegreeLevel(models.TextChoices):
        DIPLOMA_2Y = 'DIPLOMA_2Y', 'دبلوم (سنتان)'
        DIPLOMA_3Y = 'DIPLOMA_3Y', 'دبلوم (3 سنوات)'
        DIPLOMA = 'DIPLOMA', 'دبلوم عالي'
        BACHELOR = 'BACHELOR', 'بكالوريوس'
        MASTER = 'MASTER', 'ماجستير'
        PHD = 'PHD', 'دكتوراه'

    class StudySystem(models.TextChoices):
        CREDIT_HOURS = 'CREDIT_HOURS', 'نظام الساعات المعتمدة'
        SEMESTER = 'SEMESTER', 'نظام الفصول الدراسية'
        YEARLY = 'YEARLY', 'النظام السنوي التقليدي'

    class AdmissionsStatus(models.TextChoices):
        OPEN = 'OPEN', 'مفتوح للتنسيق والقبول الموحد'
        REDUCED = 'REDUCED', 'مخفّض الطاقة الاستيعابية (إجراء تقويمي)'
        SUSPENDED = 'SUSPENDED', 'موقوف القبول مؤقتاً (بقرار وزاري / اعتماد)'
        REVOKED = 'REVOKED', 'مسحوب الترخيص ومغلق نهائياً'

    college = models.ForeignKey(
        College,
        on_delete=models.CASCADE,
        related_name='programs',
        verbose_name='الكلية'
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='programs',
        verbose_name='القسم الأكاديمي (اختياري)'
    )
    name = models.CharField(max_length=255, verbose_name='اسم البرنامج الأكاديمي')
    code = models.CharField(max_length=50, blank=True, verbose_name='رمز البرنامج')
    academic_sector = models.CharField(
        max_length=30,
        choices=AcademicSector.choices,
        default=AcademicSector.GENERAL,
        verbose_name='القطاع الأكاديمي التخصصي (طبي / هندسي / إنساني / علوم)'
    )
    degree_level = models.CharField(
        max_length=20,
        choices=DegreeLevel.choices,
        default=DegreeLevel.BACHELOR,
        verbose_name='المستوى والدرجة الممنوحة'
    )
    study_system = models.CharField(
        max_length=20,
        choices=StudySystem.choices,
        default=StudySystem.CREDIT_HOURS,
        verbose_name='نظام الدراسة'
    )
    study_duration_years = models.DecimalField(
        max_digits=3,
        decimal_places=1,
        default=4.0,
        verbose_name='مدة الدراسة المقررة (بالسنوات)'
    )
    total_credit_hours = models.PositiveIntegerField(default=130, verbose_name='إجمالي الساعات المعتمدة')
    department_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس القسم الأكاديمي')
    ministry_approval_decree = models.CharField(max_length=150, blank=True, verbose_name='رقم وتاريخ قرار فتح البرنامج من الوزارة')
    ministry_license_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ قرار الترخيص الوزاري بافتتاح البرنامج'
    )
    ministry_license_file = models.FileField(
        upload_to='institutions/licenses/programs/%Y/',
        null=True,
        blank=True,
        verbose_name='وثيقة الترخيص الرسمي بافتتاح البرنامج (PDF / صورة)'
    )
    electronic_license_ref = models.CharField(
        max_length=100,
        blank=True,
        verbose_name='مرجع الترخيص الإلكتروني (من دورة طلب الافتتاح)'
    )
    linked_license = models.ForeignKey(
        'HigherEducationLicense',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='linked_programs',
        verbose_name='شهادة الترخيص الوزاري المرتبطة (من خزنة التراخيص)'
    )
    graduates_count_last_year = models.PositiveIntegerField(default=0, verbose_name='عدد خريجي آخر دفعة')
    active_students_count = models.PositiveIntegerField(default=0, verbose_name='عدد الطلاب المقيدين حالياً')

    # Unified Admissions Portal & Seat Capacity Governance (MOHE <-> CAQA Interoperability)
    approved_seat_capacity = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='الطاقة الاستيعابية السنوية المعتمدة (مقعد)'
    )
    admissions_status = models.CharField(
        max_length=25,
        choices=AdmissionsStatus.choices,
        default=AdmissionsStatus.OPEN,
        db_index=True,
        verbose_name='حالة القبول في بوابة التنسيق الموحد'
    )
    admissions_portal_code = models.CharField(
        max_length=80,
        blank=True,
        verbose_name='رمز البرنامج في بوابة التنسيق والقبول الموحد'
    )
    admissions_status_reason = models.TextField(
        blank=True,
        verbose_name='مبرر / قرار تعديل السعة أو إيقاف القبول'
    )
    admissions_updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_program_admissions',
        verbose_name='المسؤول المحدّث لحالة القبول والسعة'
    )
    admissions_updated_at = models.DateTimeField(
        null=True,
        blank=True,
        verbose_name='تاريخ آخر تحديث لحالة القبول والسعة'
    )

    class Meta:
        verbose_name = 'برنامج أكاديمي'
        verbose_name_plural = 'البرامج الأكاديمية'
        ordering = ['college__institution', 'college', 'name']

    def __str__(self):
        return f"{self.name} ({self.get_degree_level_display()}) - {self.college.name}"

    @property
    def is_admissions_blocked(self):
        return self.admissions_status in (
            self.AdmissionsStatus.SUSPENDED,
            self.AdmissionsStatus.REVOKED,
        )

    @property
    def has_valid_final_license(self):
        if self.linked_license_id:
            lic = self.linked_license
            return (
                lic.license_type == HigherEducationLicense.LicenseType.FINAL
                and lic.status == HigherEducationLicense.LicenseStatus.ACTIVE
            )
        return bool(self.ministry_approval_decree or self.electronic_license_ref)


# ==============================================================================
# PHASE 2: PROGRAM ESTABLISHMENT & LICENSING CYCLE (دورة استحداث برنامج أكاديمي — دليل 2023م)
# ==============================================================================

class OpeningReadinessStandard(models.Model):
    """
    The 8 Weighted Main Standards of the Official Yemeni CAQA
    «Program Establishment Guide — May 2023» (دليل استحداث برنامج أكاديمي 2023م):
      1. رسالة البرنامج وأهدافه ومخرجات التعلم (12%)
      2. البرنامج الأكاديمي والمقررات الدراسية (16%)
      3. إدارة البرنامج الأكاديمي (10%)
      4. أعضاء هيئة التدريس (20% — معيار حرج مانع للافتتاح)
      5. الطلبة (10%)
      6. مرافق ومنشآت البرنامج الأكاديمي (18% — مع قواعد إعادة التوزيع)
      7. موارد البرنامج الأكاديمي المالية (8%)
      8. ضمان الجودة والتحسين المستمر (6%)
    Total = 100.00%
    """
    code = models.CharField(max_length=30, unique=True, verbose_name='رمز المعيار')
    title = models.CharField(max_length=255, verbose_name='عنوان المعيار')
    description = models.TextField(blank=True, verbose_name='وصف المعيار')
    weight_percent = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name='الوزن النسبي للمعيار (%)'
    )
    order = models.PositiveIntegerField(default=1, verbose_name='الترتيب')
    is_active = models.BooleanField(default=True, verbose_name='مفعّل في دليل استحداث البرامج')
    governing_policy = models.ForeignKey(
        'decisions.CouncilPolicy',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opening_standards',
        verbose_name='اللائحة الوزارية الحاكمة'
    )

    class Meta:
        verbose_name = 'معيار استحداث برنامج أكاديمي (2023م)'
        verbose_name_plural = 'معايير دليل استحداث البرامج الأكاديمية (8 معايير موزونة — 2023م)'
        ordering = ['order', 'code']

    def __str__(self):
        return f"{self.code} - {self.title} ({self.weight_percent}%)"


class OpeningReadinessIndicator(models.Model):
    """
    Detailed Weighted Indicators under the 8 Main Standards & 42 Sub-Standards
    of the Official 2023 Program Establishment Guide (~126 Indicators, each Standard = 100 pts):
      - ALL_CORE: Baseline indicators applicable to all newly established programs
      - BACHELOR_PROGRAM: Program-level indicators (2-yr Diploma / 3-yr Diploma / Bachelor)
      - FacilityGroup & AcademicSector drive Standard 6 automatic redistribution rules:
          * WORKSHOPS_ENG (6-4, 10 pts) for Engineering
          * FARMS_AGRI (6-9, 10 pts) for Agricultural
          * HOSPITALS_MED (6-10, 10 pts) for Medical/Health
          * Otherwise +10 pts redistributed to CLASSROOMS (6-2)
          * If has_labs=False, LABS (6-3, 25 pts) redistributed across remaining Std 6 indicators.
      - is_critical_veto: Hard-veto indicators in Standard 4 (Faculty) that block opening unconditionally.
    """
    class EntityScope(models.TextChoices):
        ALL_CORE = 'ALL_CORE', 'أساسي لجميع البرامج المستحدثة (دليل 2023م)'
        BACHELOR_PROGRAM = 'BACHELOR_PROGRAM', 'خاص باستحداث برنامج أكاديمي (دبلوم / بكالوريوس)'

    class FacilityGroup(models.TextChoices):
        NONE = 'NONE', 'معيار عام (خارج قواعد إعادة توزيع المعيار 6)'
        CLASSROOMS = 'CLASSROOMS', 'قاعات التدريس (6-2 — تتلقى +10 في غير الهندسة/الزراعة/الطب)'
        LABS = 'LABS', 'المختبرات والمعامل والمراسم (6-3 — تُوزَّع الـ 25 عند عدم وجود مختبرات)'
        WORKSHOPS_ENG = 'WORKSHOPS_ENG', 'الورش الهندسية (6-4 — خاص بالتخصصات الهندسية — 10 درجات)'
        FARMS_AGRI = 'FARMS_AGRI', 'المزارع الحقلية (6-9 — خاص بالتخصصات الزراعية — 10 درجات)'
        HOSPITALS_MED = 'HOSPITALS_MED', 'المستشفيات التعليمية (6-10 — خاص بالتخصصات الطبية — 10 درجات)'
        OTHER_FACILITY = 'OTHER_FACILITY', 'مرافق ومنشآت عامة أخرى بالمعيار 6'

    standard = models.ForeignKey(
        OpeningReadinessStandard,
        on_delete=models.CASCADE,
        related_name='indicators',
        verbose_name='المعيار المرجعي'
    )
    sub_standard_code = models.CharField(max_length=20, blank=True, db_index=True, verbose_name='رمز المعيار الفرعي')
    sub_standard_title = models.CharField(max_length=255, blank=True, verbose_name='عنوان المعيار الفرعي')
    sub_standard_description = models.TextField(blank=True, verbose_name='نص ووصف المعيار الفرعي')
    code = models.CharField(max_length=35, unique=True, verbose_name='رمز المؤشر')
    title = models.TextField(verbose_name='نص المؤشر')
    max_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        default=0,
        verbose_name='الدرجة النهائية للمؤشر (ضمن 100 درجة للمعيار)'
    )
    is_critical_veto = models.BooleanField(
        default=False,
        verbose_name='مؤشر حرج مانع للافتتاح (فيتو قاطع — المعيار 4)'
    )
    facility_group = models.CharField(
        max_length=25,
        choices=FacilityGroup.choices,
        default=FacilityGroup.NONE,
        verbose_name='مجموعة إعادة التوزيع (المعيار 6)'
    )
    entity_scope = models.CharField(
        max_length=25,
        choices=EntityScope.choices,
        default=EntityScope.ALL_CORE,
        verbose_name='نطاق تطبيق المؤشر'
    )
    academic_sector = models.CharField(
        max_length=30,
        choices=AcademicSector.choices,
        default=AcademicSector.GENERAL,
        verbose_name='القطاع التخصصي المستهدف (عام / طبي / هندسي / زراعي / إنساني)'
    )
    suggested_evidences = models.TextField(
        blank=True,
        verbose_name='ملخص الأدلة والوثائق المطلوبة لإثبات الجاهزية'
    )
    is_mandatory = models.BooleanField(default=True, verbose_name='مؤشر إلزامي')
    is_active = models.BooleanField(default=True, verbose_name='مؤشر مفعّل')
    order = models.PositiveIntegerField(default=1, verbose_name='الترتيب')

    class Meta:
        verbose_name = 'مؤشر استحداث برنامج أكاديمي'
        verbose_name_plural = 'مؤشرات دليل استحداث البرامج الأكاديمية (2023م)'
        ordering = ['standard__order', 'order', 'code']

    def __str__(self):
        return f"[{self.code}] ({self.max_score} د) {self.title[:70]}"


class OpeningRequiredEvidence(models.Model):
    """
    Official Numbered Required Evidence & Document Checklist Items (~190 items)
    per Sub-Standard from «دليل استحداث برنامج أكاديمي نسخة 2023م».
    """
    standard = models.ForeignKey(
        OpeningReadinessStandard,
        on_delete=models.CASCADE,
        related_name='required_evidences',
        verbose_name='المعيار المرجعي'
    )
    sub_standard_code = models.CharField(max_length=20, db_index=True, verbose_name='رمز المعيار الفرعي')
    sub_standard_title = models.CharField(max_length=255, blank=True, verbose_name='عنوان المعيار الفرعي')
    code = models.CharField(max_length=35, unique=True, verbose_name='رمز الدليل')
    title = models.TextField(verbose_name='نص الدليل والوثيقة المطلوبة')
    facility_group = models.CharField(
        max_length=25,
        choices=OpeningReadinessIndicator.FacilityGroup.choices,
        default=OpeningReadinessIndicator.FacilityGroup.NONE,
        verbose_name='مجموعة المرافق (المعيار 6)'
    )
    academic_sector = models.CharField(
        max_length=30,
        choices=AcademicSector.choices,
        default=AcademicSector.GENERAL,
        verbose_name='القطاع التخصصي المستهدف'
    )
    order = models.PositiveIntegerField(default=1, verbose_name='الترتيب')
    is_active = models.BooleanField(default=True, verbose_name='دليل مفعّل')

    class Meta:
        verbose_name = 'دليل ووثيقة مطلوبة (استحداث برنامج 2023م)'
        verbose_name_plural = 'قائمة الأدلة والوثائق المطلوبة لاستحداث البرامج (190 دليلاً — 2023م)'
        ordering = ['standard__order', 'sub_standard_code', 'order', 'code']

    def __str__(self):
        return f"[{self.code}] {self.title[:70]}"


class OpeningRequest(models.Model):
    """
    Independent 6-Stage Opening & Licensing Readiness Request Cycle:
      Stage 1: University submits form + 4 core files + Readiness Indicators & Evidences -> Ministry.
      Stage 2: Ministry of Higher Education preliminary screening -> Reject OR Refer to CAQA Secretariat.
      Stage 3: CAQA Secretariat issues fee notice -> University pays & uploads receipt -> Desk Review (Deficiency OR Pass).
      Stage 4: Technical Committee Site Visit -> On-site check & Field Readiness Report -> Secretariat.
      Stage 5: Secretariat Final Readiness Memo -> Council Board issues Technical Recommendation -> Minister.
      Stage 6: H.E. Minister issues Ministerial Opening License Decree + Approved Seat Capacity + Admission Portal Notice + Licensed Registry.
    """
    class EntityType(models.TextChoices):
        BACHELOR_PROGRAM = 'BACHELOR_PROGRAM', 'برنامج بكالوريوس (استحداث برنامج — دليل 2023م)'
        DIPLOMA_3Y_PROGRAM = 'DIPLOMA_3Y_PROGRAM', 'برنامج دبلوم — 3 سنوات (استحداث برنامج — دليل 2023م)'
        DIPLOMA_2Y_PROGRAM = 'DIPLOMA_2Y_PROGRAM', 'برنامج دبلوم — سنتان (استحداث برنامج — دليل 2023م)'

    class ProgramFacilityTrack(models.TextChoices):
        GENERAL_SCIENTIFIC = 'GENERAL_SCIENTIFIC', 'تخصص علمي/تطبيقي عام (سعة ابتدائية 40 طالباً)'
        HUMANITIES_ADMIN = 'HUMANITIES_ADMIN', 'تخصص إنساني / إداري / تربوي / شرعي (سعة ابتدائية 60 طالباً)'
        ENGINEERING_TECH = 'ENGINEERING_TECH', 'تخصص هندسي وتقني (يُفعّل الورش الهندسية 6-4)'
        AGRICULTURAL = 'AGRICULTURAL', 'تخصص زراعي (يُفعّل المزارع الحقلية 6-9)'
        MEDICAL_HEALTH = 'MEDICAL_HEALTH', 'تخصص طبي وصحي عام — صيدلة/أسنان/تمريض/مختبرات (يُفعّل المستشفيات 6-10)'
        MEDICAL_SURGERY = 'MEDICAL_SURGERY', 'تخصص الطب البشري والجراحة (المستشفيات 6-10 + قاعدة 10+10 دكتوراه الحرجة)'

    class AccreditationScope(models.TextChoices):
        GENERAL_ACCREDITATION = 'GENERAL_ACCREDITATION', 'اعتماد عام (للمؤسسة / الكلية الجديدة)'
        SPECIAL_ACCREDITATION = 'SPECIAL_ACCREDITATION', 'اعتماد خاص (للبرنامج / التخصص الأكاديمي)'
        GENERAL_AND_SPECIAL = 'GENERAL_AND_SPECIAL', 'اعتماد عام وخاص معاً (كلية جديدة مع برامجها التأسيسية)'

    class Stage(models.TextChoices):
        STAGE_1_DRAFT = 'STAGE_1_DRAFT', 'المرحلة 1 (أ): مسودة قيد الإعداد لدى مسؤول/عميد الجودة'
        STAGE_1_PENDING_DEAN = 'STAGE_1_PENDING_DEAN', 'المرحلة 1 (ب): بانتظار توقيع واعتماد عميد الكلية'
        STAGE_1_PENDING_PRESIDENT = 'STAGE_1_PENDING_PRESIDENT', 'المرحلة 1 (ج): بانتظار توقيع واعتماد رئيس الجامعة للرفع للوزارة'
        STAGE_2_MINISTRY_SCREENING = 'STAGE_2_MINISTRY_SCREENING', 'المرحلة 2 (أ): الفحص المبدئي والضمان البنكي (قطاع الشؤون التعليمية/الأهلي)'
        STAGE_2_PENDING_INITIAL_LICENSE = 'STAGE_2_PENDING_INITIAL_LICENSE', 'المرحلة 2 (ب): مرفوع لمعالي الوزير لإصدار قرار الترخيص الأولي (المبدئي)'
        STAGE_2_INITIAL_LICENSED_PREPARATION = 'STAGE_2_INITIAL_LICENSED_PREPARATION', 'المرحلة 2 (ج): مرخّص أولياً — مهلة التجهيز (يُحظر القبول قبل النهائي)'
        STAGE_2_MINISTRY_REJECTED = 'STAGE_2_MINISTRY_REJECTED', 'المرحلة 2: مرفوض مبدئياً من وزارة التعليم العالي'
        STAGE_3_FEES_PENDING = 'STAGE_3_FEES_PENDING', 'المرحلة 3 (أ): بانتظار إشعار وسداد رسوم التقييم (المالية / الجامعة)'
        STAGE_3_FEE_VERIFICATION = 'STAGE_3_FEE_VERIFICATION', 'المرحلة 3 (ب): بانتظار التحقق المالي واعتماد الإبراء من الشؤون المالية'
        STAGE_3_DESK_REVIEW = 'STAGE_3_DESK_REVIEW', 'المرحلة 3 (ج): الفحص المكتبي للمؤشرات (مدير عام الاعتماد والترخيص)'
        STAGE_3_DEFICIENCY = 'STAGE_3_DEFICIENCY', 'المرحلة 3: معاد للجامعة لاستكمال نواقص الفحص المكتبي'
        STAGE_4_COMMITTEE_ASSIGNMENT = 'STAGE_4_COMMITTEE_ASSIGNMENT', 'المرحلة 4 (أ): تشكيل اللجنة الفنية وتعيين رئيسها (مدير عام الاعتماد والترخيص)'
        STAGE_4_COI_PENDING = 'STAGE_4_COI_PENDING', 'المرحلة 4 (ب): بوابة توقيع إقرار النزاهة وعدم تضارب المصالح (COI)'
        STAGE_4_VISIT_PLAN = 'STAGE_4_VISIT_PLAN', 'المرحلة 4 (ج): إنشاء واعتماد خطة الزيارة الميدانية (مدير عام الاعتماد والترخيص)'
        STAGE_4_SITE_VISIT = 'STAGE_4_SITE_VISIT', 'المرحلة 4 (د): تنفيذ الزيارة الميدانية وتقييم المؤشرات ورفع التقرير'
        STAGE_4_DG_TECHNICAL_REVIEW = 'STAGE_4_DG_TECHNICAL_REVIEW', 'المرحلة 4 (هـ): المراجعة الفنية السريعة وتجميع الملف الجامع (مدير عام الاعتماد والترخيص)'
        STAGE_5_SECRETARIAT_MEMO = 'STAGE_5_SECRETARIAT_MEMO', 'المرحلة 5 (أرشيف قديم): تجميع سكرتارية الأمانة'
        STAGE_5_SECGEN_REVIEW = 'STAGE_5_SECGEN_REVIEW', 'المرحلة 5 (أرشيف قديم): مراجعة الأمين العام'
        STAGE_5_BOARD_RECOMMENDATION = 'STAGE_5_BOARD_RECOMMENDATION', 'المرحلة 5: لدى رئيس ومجلس الإدارة لإدراج الجلسة وإصدار التوصية الفنية'
        STAGE_5_CONDITIONAL_FULFILLMENT = 'STAGE_5_CONDITIONAL_FULFILLMENT', 'المرحلة 5 (د): جاهزية مشروطة — بانتظار استيفاء شروط الجامعة'
        STAGE_5_CONDITIONAL_VERIFICATION = 'STAGE_5_CONDITIONAL_VERIFICATION', 'المرحلة 5 (هـ): التحقق الفني من استيفاء شروط الجاهزية المشروطة'
        STAGE_6_SUPREME_COUNCIL_APPROVAL = 'STAGE_6_SUPREME_COUNCIL_APPROVAL', 'المرحلة 6 (أ): بانتظار مصادقة المجلس الأعلى للتعليم العالي / الجامعات'
        STAGE_6_MINISTRY_FINAL_LICENSE = 'STAGE_6_MINISTRY_FINAL_LICENSE', 'المرحلة 6 (ب): مرفوع لمعالي الوزير لإصدار القرار الوزاري بالترخيص النهائي'
        STAGE_6_LICENSED = 'STAGE_6_LICENSED', 'المرحلة 6 (مرخّص نهائياً): صدر القرار الوزاري بالترخيص النهائي والسعة'
        STAGE_6_DENIED = 'STAGE_6_DENIED', 'المرحلة 6 (مرفوض): عدم الجاهزية ورفض الافتتاح'

    class LicenseStatus(models.TextChoices):
        ACTIVE = 'ACTIVE', 'ساري المفعول ومفتوح للقبول'
        ADMISSIONS_SUSPENDED = 'ADMISSIONS_SUSPENDED', 'إيقاف القبول مؤقتاً (بقرار وزاري)'
        REVOKED = 'REVOKED', 'ترخيص مسحوب / ملغى نهائياً'

    class BoardRecommendation(models.TextChoices):
        FULL_READINESS = 'FULL_READINESS', 'الجاهزية التامة للافتتاح'
        CONDITIONAL_READINESS = 'CONDITIONAL_READINESS', 'الجاهزية المشروطة باستكمال تجهيزات بسيطة قبل بدء الدراسة'
        NOT_READY_REJECT = 'NOT_READY_REJECT', 'عدم الجاهزية (رفض الافتتاح لقصور جوهري)'

    request_number = models.CharField(max_length=60, unique=True, verbose_name='رقم طلب الافتتاح')
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name='opening_requests',
        verbose_name='المؤسسة التعليمية (الجامعة)'
    )
    target_college = models.ForeignKey(
        College,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opening_requests',
        verbose_name='الكلية الحاضنة (في حال افتتاح قسم أو برنامج)'
    )
    entity_type = models.CharField(
        max_length=25,
        choices=EntityType.choices,
        default=EntityType.BACHELOR_PROGRAM,
        verbose_name='نوع الكيان المطلوب افتتاحه'
    )
    proposed_name = models.CharField(max_length=255, verbose_name='اسم الكلية / القسم / البرنامج المقترح افتتاحه')
    proposed_code = models.CharField(max_length=50, blank=True, verbose_name='الرمز المقترح')
    academic_sector = models.CharField(
        max_length=30,
        choices=AcademicSector.choices,
        default=AcademicSector.GENERAL,
        verbose_name='القطاع الأكاديمي التخصصي (عام / طبي / هندسي / إنساني / علوم)'
    )
    program_facility_track = models.CharField(
        max_length=30,
        choices=ProgramFacilityTrack.choices,
        default=ProgramFacilityTrack.GENERAL_SCIENTIFIC,
        verbose_name='مسار التخصص والمرافق (دليل استحداث البرامج 2023م)'
    )
    has_labs = models.BooleanField(
        default=True,
        verbose_name='هل يتطلب البرنامج مختبرات / معامل / مراسم (6-3)؟'
    )
    # Phase 2 (2023 Guide): 4 Official Introductory Tables + Qualification Copies + Statistical Annexes
    intro_tables_data = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='الجداول التمهيدية الأربعة الرسمية (المؤسسة، رئيس الجامعة، البرنامج، رئيس القسم — دليل 2023م)'
    )
    president_qualification_file = models.FileField(
        upload_to='institutions/opening/qualifications/%Y/',
        null=True,
        blank=True,
        verbose_name='صورة وثيقة المؤهل العلمي لرئيس الجامعة (الجدول التمهيدي 2)'
    )
    dept_chair_qualification_file = models.FileField(
        upload_to='institutions/opening/qualifications/%Y/',
        null=True,
        blank=True,
        verbose_name='صورة وثيقة المؤهل العلمي لرئيس القسم المشرف (الجدول التمهيدي 4)'
    )
    statistical_annexes_data = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='الجداول الإحصائية الملحقة بالمعايير (المجالس، الكادر التدريسي والعبء، المرافق — دليل 2023م)'
    )
    # Phase 3 (2023 Guide): Per-Standard Strengths/Weaknesses + Computed Weighted Summary, Veto & Capacity
    standard_evaluations_data = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='نقاط القوة ومواطن الضعف وملاحظات لجنة التقييم لكل معيار (1–8)'
    )
    weighted_total_score = models.DecimalField(
        max_digits=6,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='الدرجة النهائية الموزونة من 100% (دليل 2023م)'
    )
    passed_80_threshold = models.BooleanField(
        default=False,
        verbose_name='اجتاز عتبة التوصية بالاستحداث (≥ 80%)'
    )
    critical_faculty_veto_triggered = models.BooleanField(
        default=False,
        verbose_name='تفعيل الفيتو الحرج لأعضاء هيئة التدريس (مانع للافتتاح)'
    )
    calculated_capacity_guidance = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='الطاقة الاستيعابية المحسوبة استرشادياً (دليل 2023م)'
    )
    specialization_field = models.CharField(max_length=150, blank=True, verbose_name='المجال التخصصي (طبي / هندسي / إداري / علوم...)')
    degree_level = models.CharField(
        max_length=20,
        choices=AcademicProgram.DegreeLevel.choices,
        blank=True,
        verbose_name='الدرجة العلمية (إن كان برنامجاً)'
    )
    proposed_capacity = models.PositiveIntegerField(default=50, verbose_name='الطاقة الاستيعابية المقترحة (عدد المقاعد)')
    academic_year = models.CharField(max_length=30, default='2026/2027', verbose_name='العام الجامعي المستهدف لبدء الدراسة')
    stage = models.CharField(
        max_length=50,
        choices=Stage.choices,
        default=Stage.STAGE_1_DRAFT,
        verbose_name='المرحلة الحالية في دورة الافتتاح'
    )

    # Stage 1: 4 Mandatory Core Documents
    university_council_decree_file = models.FileField(
        upload_to='institutions/opening/core/%Y/',
        null=True,
        blank=True,
        verbose_name='1. قرار مجلس الجامعة بالموافقة على الافتتاح'
    )
    feasibility_study_file = models.FileField(
        upload_to='institutions/opening/core/%Y/',
        null=True,
        blank=True,
        verbose_name='2. دراسة الجدوى الاقتصادية والمجتمعية واحتياج سوق العمل'
    )
    curriculum_nars_file = models.FileField(
        upload_to='institutions/opening/core/%Y/',
        null=True,
        blank=True,
        verbose_name='3. الخطة الدراسية وتوصيف المقررات وفق (NARS)'
    )
    faculty_equipment_file = models.FileField(
        upload_to='institutions/opening/core/%Y/',
        null=True,
        blank=True,
        verbose_name='4. كشوفات الكادر الأكاديمي المتفرغ والتجهيزات المادية'
    )
    submission_notes = models.TextField(blank=True, verbose_name='ملخص ومبررات طلب الافتتاح')
    submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submitted_opening_requests',
        verbose_name='مُقدّم الطلب (الجامعة)'
    )
    submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرسال الطلب للوزارة')

    # Stage 1: University Internal Endorsements & Private Institution Law 13/2005 Requirements
    accreditation_scope = models.CharField(
        max_length=30,
        choices=AccreditationScope.choices,
        default=AccreditationScope.SPECIAL_ACCREDITATION,
        verbose_name='نطاق الاعتماد المطلوب (عام / خاص)'
    )
    founding_programs_summary = models.TextField(
        blank=True,
        verbose_name='الأقسام / البرامج التأسيسية المقترحة مع الكلية الجديدة (برنامجين على الأقل)'
    )
    # Private Institution Requirements (Law No. 13/2005 Art. 6 — Bank Guarantee 10% + Bylaws + Premises)
    declared_capital_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='رأس المال المصرح به للكلية / المشروع (للتعليم الأهلي)'
    )
    bank_guarantee_amount = models.DecimalField(
        max_digits=14,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='قيمة خطاب الضمان البنكي (10% من رأس المال تحت تصرف الوزارة)'
    )
    bank_guarantee_number = models.CharField(
        max_length=120,
        blank=True,
        verbose_name='رقم خطاب الضمان البنكي غير المشروط'
    )
    bank_guarantee_bank_name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='اسم البنك المُصدِر للضمان'
    )
    bank_guarantee_file = models.FileField(
        upload_to='institutions/opening/private_docs/%Y/',
        null=True,
        blank=True,
        verbose_name='خطاب الضمان البنكي (10% تحت تصرف الوزارة — PDF / صورة)'
    )
    bylaws_statute_file = models.FileField(
        upload_to='institutions/opening/private_docs/%Y/',
        null=True,
        blank=True,
        verbose_name='مشروع النظام الأساسي واللوائح الداخلية (للتعليم الأهلي)'
    )
    premises_ownership_file = models.FileField(
        upload_to='institutions/opening/private_docs/%Y/',
        null=True,
        blank=True,
        verbose_name='وثائق ملكية أو إيجار المباني والمرافق المعتمدة'
    )

    # University Internal Sign-Off Chain (Dean -> University President)
    dean_endorsed = models.BooleanField(default=False, verbose_name='موقّع ومعتمد من عميد الكلية')
    dean_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dean_endorsed_opening_requests',
        verbose_name='عميد الكلية الموقّع'
    )
    dean_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ توقيع عميد الكلية')
    dean_decree_ref = models.CharField(max_length=120, blank=True, verbose_name='رقم محضر / إحالة مجلس الكلية')
    dean_notes = models.TextField(blank=True, verbose_name='ملاحظات وتوصية عميد الكلية')

    president_endorsed = models.BooleanField(default=False, verbose_name='موقّع ومعتمد من رئيس الجامعة')
    president_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='president_endorsed_opening_requests',
        verbose_name='رئيس الجامعة الموقّع'
    )
    president_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد رئيس الجامعة')
    president_decree_ref = models.CharField(max_length=120, blank=True, verbose_name='رقم قرار مجلس الجامعة / التوقيع الرئاسي')
    president_notes = models.TextField(blank=True, verbose_name='توجيهات واعتماد رئيس الجامعة')

    # Stage 2: Ministry Preliminary Screening + Initial (Provisional) License Decree
    market_saturation_checked = models.BooleanField(default=False, verbose_name='تم التحقق من عدم تشبع سوق العمل')
    national_plan_aligned = models.BooleanField(default=False, verbose_name='متوافق مع الخطة الوطنية للتعليم العالي')
    legal_status_verified = models.BooleanField(default=False, verbose_name='سلامة الوضع القانوني للجامعة')
    bank_guarantee_verified = models.BooleanField(default=False, verbose_name='التحقق من خطاب الضمان البنكي (10%) والنظام الأساسي للتعليم الأهلي')
    ministry_screening_notes = models.TextField(blank=True, verbose_name='ملاحظات/أسباب قرار قطاع الشؤون التعليمية بالوزارة')
    ministry_screened_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='screened_opening_requests',
        verbose_name='المسؤول بقطاع الشؤون التعليمية / التعليم الأهلي'
    )
    ministry_screened_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الفحص المبدئي بالوزارة')

    # Stage 2 (B & C): Initial (Provisional) Opening License by H.E. Minister (Strictly NO student admission)
    initial_license_number = models.CharField(max_length=150, blank=True, verbose_name='رقم قرار الترخيص الأولي (المبدئي)')
    initial_license_date = models.DateField(null=True, blank=True, verbose_name='تاريخ صدور الترخيص الأولي')
    initial_license_expiry_date = models.DateField(null=True, blank=True, verbose_name='تاريخ انتهاء مهلة التجهيز للترخيص الأولي')
    initial_license_notes = models.TextField(blank=True, verbose_name='توجيهات وشروط الترخيص الأولي (مع حظر القبول والتدريس قبل النهائي)')
    initial_licensed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='initial_licensed_opening_requests',
        verbose_name='معالي الوزير المصدر للترخيص الأولي'
    )
    initial_licensed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ ووقت صدور الترخيص الأولي')
    preparation_completion_notes = models.TextField(blank=True, verbose_name='تقرير الجامعة باستكمال التجهيزات الميدانية وطلب الاعتماد العام/الخاص')
    preparation_submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ تقديم طلب التقييم والترخيص النهائي بعد التجهيز')

    # Stage 3: CAQA Secretariat Fees & Desk Review
    evaluation_fee_amount = models.DecimalField(
        max_digits=12,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='رسوم تقييم جاهزية الافتتاح المقررة'
    )
    fee_invoice_number = models.CharField(max_length=80, blank=True, verbose_name='رقم إشعار رسوم الافتتاح')
    fee_receipt_file = models.FileField(
        upload_to='institutions/opening/fees/%Y/',
        null=True,
        blank=True,
        verbose_name='سند سداد رسوم تقييم الافتتاح'
    )
    fee_paid_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إرفاق سند السداد')
    fee_verified = models.BooleanField(default=False, verbose_name='تم التحقق المالي واعتماد الإبراء من الشؤون المالية')
    fee_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_opening_fees',
        verbose_name='المسؤول المالي المعتمد للسند (DG Finance)'
    )
    fee_verified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد الإبراء المالي')
    fee_verification_notes = models.TextField(blank=True, verbose_name='ملاحظات التحقق والإبراء المالي')
    desk_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='desk_reviewed_opening_requests',
        verbose_name='المراجع المكتبي (الأمانة العامة)'
    )
    desk_reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الفحص المكتبي')
    desk_review_notes = models.TextField(blank=True, verbose_name='ملاحظات الفحص المكتبي / نواقص الاستكمال')

    # Stage 4: Technical Committee Formation -> COI Gate -> Visit Plan -> Execution & Chair Report -> DG Quick Review
    technical_committee = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='assigned_opening_visits',
        verbose_name='أعضاء اللجنة الفنية للجاهزية الميدانية'
    )
    committee_chair = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='chaired_opening_committees',
        verbose_name='رئيس اللجنة الفنية الميدانية'
    )
    committee_coi_declared_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='opening_coi_declarations',
        verbose_name='أعضاء اللجنة الفنية الذين وقّعوا إقرار الحياد وعدم تضارب المصالح (COI)'
    )
    committee_coi_declined_by = models.ManyToManyField(
        settings.AUTH_USER_MODEL,
        blank=True,
        related_name='declined_opening_coi',
        verbose_name='الأعضاء المعتذرون لتضارب المصالح'
    )
    committee_coi_decline_notes = models.JSONField(
        default=dict,
        blank=True,
        verbose_name='سجل اعتذارات تضارب المصالح (COI)'
    )
    visit_date = models.DateField(null=True, blank=True, verbose_name='تاريخ بداية زيارة الجاهزية الميدانية')
    visit_end_date = models.DateField(null=True, blank=True, verbose_name='تاريخ نهاية الزيارة الميدانية')
    visit_schedule_notes = models.TextField(blank=True, verbose_name='البرنامج والجدول الزمني لخطة الزيارة الميدانية')
    visit_plan_facilities_targets = models.TextField(
        blank=True,
        verbose_name='المرافق والقاعات والمعامل المستهدفة بالفحص الميداني'
    )
    visit_plan_interviews_targets = models.TextField(
        blank=True,
        verbose_name='المقابلات المستهدفة (القيادة الأكاديمية، الكادر التدريسي، المختبرات)'
    )
    visit_plan_file = models.FileField(
        upload_to='institutions/opening/visit_plans/%Y/',
        null=True,
        blank=True,
        verbose_name='مرفق خطة الزيارة الميدانية (PDF اختياري)'
    )
    visit_plan_created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_opening_visit_plans',
        verbose_name='مُعد ومعتمد خطة الزيارة (مدير عام الاعتماد والترخيص)'
    )
    visit_plan_created_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد خطة الزيارة الميدانية')
    field_readiness_report = models.TextField(blank=True, verbose_name='تقرير جاهزية الافتتاح الميداني (اللجنة الفنية)')
    field_halls_labs_findings = models.TextField(blank=True, verbose_name='نتائج فحص القاعات والمعامل والمكتبة والسلامة')
    field_faculty_interviews_findings = models.TextField(blank=True, verbose_name='نتائج مقابلات الكادر الأكاديمي المتفرغ')
    field_recommended_capacity = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='الطاقة الاستيعابية المقترحة ميدانياً (من اللجنة الفنية)'
    )
    field_capacity_justification = models.TextField(
        blank=True,
        verbose_name='مسوغات احتساب الطاقة الاستيعابية الميدانية (القاعات / المعامل / نسبة الكادر)'
    )
    field_report_submitted_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='submitted_opening_field_reports',
        verbose_name='رئيس اللجنة الفنية رافع التقرير'
    )
    field_report_submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ رفع التقرير الميداني')

    # Stage 4 (E): Quick Technical Review & Direct Dossier Elevation by DG Accreditation -> Council Chairman
    dg_technical_review_notes = models.TextField(
        blank=True,
        verbose_name='مذكرة ومراجعة مدير عام الاعتماد والترخيص للرفع لرئيس المجلس'
    )
    dg_technical_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='dg_reviewed_opening_requests',
        verbose_name='مدير عام الاعتماد والترخيص المراجع'
    )
    dg_technical_reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد الرفع لرئيس المجلس')

    # Stage 5: Secretariat Central Hub -> SecGen Endorsement -> Council Board -> Conditional Fulfillment Gate
    secretariat_final_memo = models.TextField(blank=True, verbose_name='مذكرة التقييم الفني النهائي للجاهزية (سكرتارية الأمانة)')
    secretariat_memo_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='memoed_opening_requests',
        verbose_name='مُعد مذكرة التقييم الفني (سكرتارية الأمانة)'
    )
    secretariat_memo_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ إعداد مذكرة السكرتارية')
    secgen_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='secgen_endorsed_opening_requests',
        verbose_name='أمين عام المجلس (الرفع لمجلس الإدارة)'
    )
    secgen_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ اعتماد الأمين العام للرفع للمجلس')
    secgen_endorsement_notes = models.TextField(blank=True, verbose_name='توصية وملاحظات الأمين العام لمجلس الإدارة')

    board_recommendation = models.CharField(
        max_length=30,
        choices=BoardRecommendation.choices,
        blank=True,
        verbose_name='التوصية الفنية الصادرة عن مجلس الإدارة'
    )
    board_conditions_notes = models.TextField(blank=True, verbose_name='حيثيات وشروط التوصية الفنية للمجلس')
    board_decree_ref = models.CharField(max_length=120, blank=True, verbose_name='رقم قرار التوصية الفنية لمجلس الإدارة')
    board_decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='board_decided_opening_requests',
        verbose_name='رئيس المجلس الموقّع على التوصية'
    )
    board_decided_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ التوصية الفنية')

    # Stage 5 (C — Mandatory Collective Council Board Meeting & Secret Voting Gate)
    docketed_meeting = models.ForeignKey(
        'decisions.CouncilMeeting',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opening_requests',
        verbose_name='جلسة مجلس الإدارة المدرج فيها طلب الافتتاح'
    )
    docketed_agenda_item = models.ForeignKey(
        'decisions.CouncilAgendaItem',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opening_requests',
        verbose_name='بند جدول الأعمال المرتبط'
    )
    docketed_ballot = models.ForeignKey(
        'decisions.CouncilBallot',
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='opening_requests',
        verbose_name='جلسة التصويت السري المرتبطة'
    )

    # Stage 5 (D & E): Conditional Readiness Fulfillment & Technical Verification Gate
    conditional_fulfillment_notes = models.TextField(blank=True, verbose_name='إفادة الجامعة باستيفاء شروط الجاهزية المشروطة')
    conditional_fulfillment_file = models.FileField(
        upload_to='institutions/opening/conditional/%Y/',
        null=True,
        blank=True,
        verbose_name='ملف شواهد استيفاء شروط الجاهزية المشروطة'
    )
    conditional_submitted_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ رفع شواهد استيفاء الشروط')
    conditions_verified_met = models.BooleanField(default=False, verbose_name='تم التحقق الفني من استيفاء كافة شروط الجاهزية المشروطة')
    conditions_verified_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='verified_conditional_openings',
        verbose_name='المسؤول الفني المتحقق من استيفاء الشروط'
    )
    conditions_verified_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ التحقق من استيفاء الشروط')
    conditions_verification_notes = models.TextField(blank=True, verbose_name='ملاحظات التحقق الفني من استيفاء الشروط')

    # Stage 6 (A): Supreme Council of Higher Education / Universities Ratification (Law 13/2005 Art. 10)
    supreme_council_approved = models.BooleanField(default=False, verbose_name='مصادق عليه من المجلس الأعلى للتعليم العالي')
    supreme_council_decree_ref = models.CharField(max_length=150, blank=True, verbose_name='رقم قرار مصادقة المجلس الأعلى للتعليم العالي')
    supreme_council_notes = models.TextField(blank=True, verbose_name='حيثيات وتوجيهات المجلس الأعلى للتعليم العالي')
    supreme_council_decided_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='supreme_council_decided_openings',
        verbose_name='مسؤول المجلس الأعلى للتعليم العالي'
    )
    supreme_council_decided_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مصادقة المجلس الأعلى')

    # Stage 6 (B): Minister Final Opening License Decree & Seat Capacity
    ministerial_license_number = models.CharField(max_length=150, blank=True, verbose_name='رقم القرار الوزاري بالترخيص بالافتتاح')
    ministerial_license_date = models.DateField(null=True, blank=True, verbose_name='تاريخ القرار الوزاري بالترخيص')
    approved_seat_capacity = models.PositiveIntegerField(null=True, blank=True, verbose_name='الطاقة الاستيعابية المعتمدة (عدد المقاعد)')
    ministerial_license_notes = models.TextField(blank=True, verbose_name='نص وتوجيهات القرار الوزاري بالترخيص')
    admission_portal_notified = models.BooleanField(default=False, verbose_name='تم إخطار القبول والتسجيل وبوابة التنسيق الموحد')
    licensed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='licensed_opening_requests',
        verbose_name='معالي الوزير المصدر للترخيص'
    )
    licensed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ صدور الترخيص الوزاري')

    # Stage 6 (C): Unified Admissions Portal Activation (MOHE_ADMISSIONS_DIRECTOR) & Post-License Status Management
    admissions_activated = models.BooleanField(default=False, verbose_name='تم التفعيل والإدراج الفعلي في بوابة التنسيق الموحد')
    admissions_portal_code = models.CharField(max_length=80, blank=True, verbose_name='رمز البرنامج/الكلية في بوابة التنسيق والقبول الموحد')
    admissions_activated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='admissions_activated_openings',
        verbose_name='مدير عام القبول والتنسيق المفعّل'
    )
    admissions_activated_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ التفعيل ببوابة التنسيق الموحد')
    admissions_notes = models.TextField(blank=True, verbose_name='ملاحظات الإدارة العامة للقبول والتنسيق')

    license_status = models.CharField(
        max_length=30,
        choices=LicenseStatus.choices,
        default=LicenseStatus.ACTIVE,
        verbose_name='الحالة التنظيمية للترخيص النهائي'
    )
    license_status_reason = models.TextField(blank=True, verbose_name='مبررات تعديل السعة أو إيقاف القبول أو سحب الترخيص')
    license_status_updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='license_status_updated_openings',
        verbose_name='المسؤول الوزاري المعدّل لحالة الترخيص'
    )
    license_status_updated_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ آخر تحديث لحالة الترخيص')

    # Linked Registered Entity once auto-registered in University Structure
    registered_college = models.ForeignKey(College, on_delete=models.SET_NULL, null=True, blank=True, related_name='source_opening_requests')
    registered_department = models.ForeignKey(Department, on_delete=models.SET_NULL, null=True, blank=True, related_name='source_opening_requests')
    registered_program = models.ForeignKey(AcademicProgram, on_delete=models.SET_NULL, null=True, blank=True, related_name='source_opening_requests')

    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'طلب افتتاح وترخيص كيان أكاديمي'
        verbose_name_plural = 'طلبات افتتاح الكليات والأقسام والبرامج (دورة الافتتاح)'
        ordering = ['-created_at']

    def __str__(self):
        return f"[{self.request_number}] {self.proposed_name} ({self.get_entity_type_display()})"

    @property
    def is_private_institution(self):
        """True for non-public institutions subject to Law No. 13/2005 (Bank Guarantee 10%, Bylaws, General/Special Accreditation)."""
        if not self.institution_id:
            return False
        return self.institution.institution_type != Institution.InstitutionType.PUBLIC_UNIVERSITY

    @property
    def requires_dean_approval(self):
        """
        Multi-college institutions require College Dean endorsement before University President sign-off
        when establishing a new academic program under an existing college.
        """
        if not self.institution_id:
            return False
        if self.institution.structure_type == Institution.StructureType.SINGLE_COLLEGE:
            return False
        return self.target_college_id is not None

    @property
    def has_initial_license(self):
        return bool(self.initial_license_number and self.initial_licensed_at)

    @property
    def requires_supreme_council_approval(self):
        """
        Law No. 13/2005 Art. 10 & Yemeni Universities Law:
        Public University program establishments require ratification by the Supreme Council
        of Higher Education / Universities before H.E. Minister issues the Final Opening License.
        """
        if self.institution_id and self.institution.institution_type == Institution.InstitutionType.PUBLIC_UNIVERSITY:
            return True
        return False

    @property
    def is_board_vote_completed(self):
        """Strict collective governance gate: Board recommendation requires a concluded CouncilMeeting + closed secret CouncilBallot."""
        if not self.docketed_meeting_id or not self.docketed_ballot_id:
            return False
        from apps.decisions.models import CouncilMeeting, CouncilBallot
        return (
            self.docketed_meeting.status in [
                CouncilMeeting.MeetingStatus.COMPLETED,
                CouncilMeeting.MeetingStatus.ADJOURNED,
                CouncilMeeting.MeetingStatus.MINUTES_RATIFIED,
            ]
            and self.docketed_ballot.status == CouncilBallot.BallotStatus.CLOSED
        )

    @property
    def stage_number(self):
        mapping = {
            self.Stage.STAGE_1_DRAFT: 1,
            self.Stage.STAGE_1_PENDING_DEAN: 1,
            self.Stage.STAGE_1_PENDING_PRESIDENT: 1,
            self.Stage.STAGE_2_MINISTRY_SCREENING: 2,
            self.Stage.STAGE_2_PENDING_INITIAL_LICENSE: 2,
            self.Stage.STAGE_2_INITIAL_LICENSED_PREPARATION: 2,
            self.Stage.STAGE_2_MINISTRY_REJECTED: 2,
            self.Stage.STAGE_3_FEES_PENDING: 3,
            self.Stage.STAGE_3_FEE_VERIFICATION: 3,
            self.Stage.STAGE_3_DESK_REVIEW: 3,
            self.Stage.STAGE_3_DEFICIENCY: 3,
            self.Stage.STAGE_4_COMMITTEE_ASSIGNMENT: 4,
            self.Stage.STAGE_4_COI_PENDING: 4,
            self.Stage.STAGE_4_VISIT_PLAN: 4,
            self.Stage.STAGE_4_SITE_VISIT: 4,
            self.Stage.STAGE_4_DG_TECHNICAL_REVIEW: 4,
            self.Stage.STAGE_5_SECRETARIAT_MEMO: 5,
            self.Stage.STAGE_5_SECGEN_REVIEW: 5,
            self.Stage.STAGE_5_BOARD_RECOMMENDATION: 5,
            self.Stage.STAGE_5_CONDITIONAL_FULFILLMENT: 5,
            self.Stage.STAGE_5_CONDITIONAL_VERIFICATION: 5,
            self.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL: 6,
            self.Stage.STAGE_6_MINISTRY_FINAL_LICENSE: 6,
            self.Stage.STAGE_6_LICENSED: 6,
            self.Stage.STAGE_6_DENIED: 6,
        }
        return mapping.get(self.stage, 1)

    @property
    def all_committee_coi_signed(self):
        """True only when at least one committee member is assigned and EVERY active member has signed COI."""
        member_ids = set(self.technical_committee.values_list('pk', flat=True))
        if not member_ids:
            return False
        if self.committee_chair_id and self.committee_chair_id not in member_ids:
            return False
        signed_ids = set(self.committee_coi_declared_by.values_list('pk', flat=True))
        return member_ids.issubset(signed_ids)

    @property
    def visit_plan_approved(self):
        """True once DG Accreditation has created and approved the formal Site Visit Plan."""
        return bool(self.visit_date and (self.visit_plan_created_at or self.visit_schedule_notes))


class OpeningIndicatorResponse(models.Model):
    """
    Per-Indicator University Readiness Response, Uploaded Evidence, Desk Check,
    and Technical Committee Field Verification for an OpeningRequest.
    """
    class UniSelfStatus(models.TextChoices):
        PENDING = 'PENDING', 'غير محدد بعد'
        MET = 'MET', 'مستوفٍ'
        PARTIALLY_MET = 'PARTIALLY_MET', 'مستوفٍ جزئياً'
        NOT_MET = 'NOT_MET', 'غير مستوفٍ'

    class DeskCheck(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار الفحص المكتبي'
        MET = 'MET', 'مستوفٍ مكتبياً'
        NEEDS_COMPLETION = 'NEEDS_COMPLETION', 'ناقص — مطلوب استكمال'

    class CommitteeCheck(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار التحقق الميداني'
        VERIFIED_MET = 'VERIFIED_MET', 'مستوفٍ ميدانياً بالكامل'
        PARTIALLY_MET = 'PARTIALLY_MET', 'مستوفٍ جزئياً (بشرط استكمال)'
        NOT_MET = 'NOT_MET', 'غير مستوفٍ ميدانياً'

    opening_request = models.ForeignKey(
        OpeningRequest,
        on_delete=models.CASCADE,
        related_name='indicator_responses',
        verbose_name='طلب استحداث البرنامج'
    )
    indicator = models.ForeignKey(
        OpeningReadinessIndicator,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name='مؤشر الجاهزية'
    )
    university_self_status = models.CharField(
        max_length=20,
        choices=UniSelfStatus.choices,
        default=UniSelfStatus.PENDING,
        verbose_name='التحقق الذاتي للجامعة (مستوفٍ / جزئياً / غير مستوفٍ)'
    )
    university_response = models.TextField(blank=True, verbose_name='بيان وملاحظات تحقق المؤشر (الجامعة)')
    evidence_title = models.CharField(max_length=255, blank=True, verbose_name='عنوان الشاهد المرفق')
    evidence_file = models.FileField(
        upload_to='institutions/opening/evidences/%Y/',
        null=True,
        blank=True,
        verbose_name='ملف الشاهد (PDF / صورة)'
    )
    desk_review_status = models.CharField(
        max_length=25,
        choices=DeskCheck.choices,
        default=DeskCheck.PENDING,
        verbose_name='حالة الفحص المكتبي'
    )
    desk_notes = models.TextField(blank=True, verbose_name='ملاحظات الفحص المكتبي على المؤشر')
    committee_score = models.DecimalField(
        max_digits=5,
        decimal_places=2,
        null=True,
        blank=True,
        verbose_name='درجة المؤشر الممنوحة من لجنة التقييم'
    )
    tool_document_review = models.BooleanField(default=False, verbose_name='أداة التحقق 1: فحص الوثائق')
    tool_observation = models.BooleanField(default=False, verbose_name='أداة التحقق 2: الملاحظة')
    tool_individual_interview = models.BooleanField(default=False, verbose_name='أداة التحقق 3: مقابلة فردية')
    tool_group_interview = models.BooleanField(default=False, verbose_name='أداة التحقق 4: مقابلة جماعية')
    attachment_ref = models.CharField(max_length=80, blank=True, verbose_name='رقم المرفق (لجنة التقييم)')
    committee_verification_status = models.CharField(
        max_length=25,
        choices=CommitteeCheck.choices,
        default=CommitteeCheck.PENDING,
        verbose_name='نتيجة التحقق الميداني للجنة الفنية'
    )
    committee_notes = models.TextField(blank=True, verbose_name='ملاحظات الأمانة / اللجنة الفنية')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'استجابة وشاهد مؤشر جاهزية افتتاح'
        verbose_name_plural = 'استجابات وشواهد مؤشرات جاهزية الافتتاح'
        unique_together = ('opening_request', 'indicator')
        ordering = ['indicator__standard__order', 'indicator__order', 'indicator__code']

    def __str__(self):
        return f"{self.opening_request.request_number} - {self.indicator.code}"


class OpeningEvidenceResponse(models.Model):
    """
    Per-Request Tracking of the ~190 Official Numbered Evidences & Documents
    from «دليل استحداث برنامج أكاديمي نسخة 2023م»:
      - University fills: متوفر / غير متوفر + رقم المرفق (+ optional file upload)
      - Evaluation Committee fills: مطابق (✓) / غير مطابق (✗) + ملاحظات
    """
    class CommitteeMatch(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار مطابقة اللجنة'
        MATCHED = 'MATCHED', 'مطابق (✓)'
        NOT_MATCHED = 'NOT_MATCHED', 'غير مطابق (✗)'

    opening_request = models.ForeignKey(
        OpeningRequest,
        on_delete=models.CASCADE,
        related_name='evidence_responses',
        verbose_name='طلب استحداث البرنامج'
    )
    required_evidence = models.ForeignKey(
        OpeningRequiredEvidence,
        on_delete=models.CASCADE,
        related_name='responses',
        verbose_name='الدليل والوثيقة المطلوبة'
    )
    is_available = models.BooleanField(default=False, verbose_name='متوفر لدى الجامعة')
    attachment_ref = models.CharField(max_length=80, blank=True, verbose_name='رقم المرفق')
    evidence_file = models.FileField(
        upload_to='institutions/opening/evidences_2023/%Y/',
        null=True,
        blank=True,
        verbose_name='ملف المرفق (PDF / صورة)'
    )
    committee_match = models.CharField(
        max_length=20,
        choices=CommitteeMatch.choices,
        default=CommitteeMatch.PENDING,
        verbose_name='مطابقة لجنة التقييم (✓ / ✗)'
    )
    committee_notes = models.TextField(blank=True, verbose_name='ملاحظات لجنة التقييم على الدليل')
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'حالة دليل ووثيقة (استحداث برنامج 2023م)'
        verbose_name_plural = 'حالات الأدلة والوثائق المرقّمة لطلبات استحداث البرامج'
        unique_together = ('opening_request', 'required_evidence')
        ordering = ['required_evidence__standard__order', 'required_evidence__sub_standard_code', 'required_evidence__order']

    def __str__(self):
        return f"{self.opening_request.request_number} - {self.required_evidence.code}"


# ==============================================================================
# STAGE 5: HIGHER EDUCATION LICENSES VAULT (شهادات تراخيص التعليم العالي الأولية والنهائية)
# ==============================================================================

class HigherEducationLicense(models.Model):
    """
    Official Verifiable Higher Education License Certificate Vault.
    Stores both:
      1) INITIAL (Provisional) Licenses — issued by H.E. Minister for preparation only (NO admissions allowed).
      2) FINAL Licenses — issued by H.E. Minister after CAQA Readiness Assessment (+ Supreme Council ratification
         when required), authorizing active operations, student admissions, and linking to any system workflow.
    Also allows universities to archive legacy paper Ministry licenses for centralized reuse across the portal.
    """
    class LicenseType(models.TextChoices):
        INITIAL = 'INITIAL', 'ترخيص أولي (مبدئي) للتجهيز — محظور القبول'
        FINAL = 'FINAL', 'ترخيص نهائي معتمد لبدء الدراسة والقبول'

    class LicenseStatus(models.TextChoices):
        ACTIVE = 'ACTIVE', 'ساري ونافذ المفعول'
        EXPIRED = 'EXPIRED', 'منتهي المهلة / المدة'
        ADMISSIONS_SUSPENDED = 'ADMISSIONS_SUSPENDED', 'موقوف القبول مؤقتاً'
        REVOKED = 'REVOKED', 'مسحوب وملغى نهائياً'
        SUPERSEDED_BY_FINAL = 'SUPERSEDED_BY_FINAL', 'مُستبدل بالترخيص النهائي'

    class EntityScope(models.TextChoices):
        INSTITUTION = 'INSTITUTION', 'مؤسسة تعليم عالي / جامعة (قرار إنشاء أو ترخيص عام)'
        COLLEGE = 'COLLEGE', 'كلية جديدة'
        DEPARTMENT = 'DEPARTMENT', 'قسم أكاديمي'
        BACHELOR_PROGRAM = 'BACHELOR_PROGRAM', 'برنامج بكالوريوس'
        POSTGRAD_PROGRAM = 'POSTGRAD_PROGRAM', 'برنامج دراسات عليا (ماجستير / دكتوراه)'

    verification_uuid = models.UUIDField(
        default=uuid.uuid4,
        editable=False,
        unique=True,
        verbose_name='المعرف الرقمي الموثق (QR)'
    )
    license_type = models.CharField(
        max_length=20,
        choices=LicenseType.choices,
        default=LicenseType.FINAL,
        verbose_name='نوع الترخيص (أولي / نهائي)'
    )
    license_number = models.CharField(
        max_length=150,
        verbose_name='رقم القرار / شهادة الترخيص الوزاري'
    )
    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name='higher_ed_licenses',
        verbose_name='المؤسسة التعليمية (الجامعة)'
    )
    college = models.ForeignKey(
        College,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='higher_ed_licenses',
        verbose_name='الكلية المرتبطة (إن وجدت)'
    )
    department = models.ForeignKey(
        Department,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='higher_ed_licenses',
        verbose_name='القسم المرتبط (إن وجد)'
    )
    program = models.ForeignKey(
        AcademicProgram,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='higher_ed_licenses',
        verbose_name='البرنامج المرتبط (إن وجد)'
    )
    opening_request = models.ForeignKey(
        OpeningRequest,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='issued_licenses',
        verbose_name='طلب الافتتاح المصدر منه الترخيص'
    )
    entity_type = models.CharField(
        max_length=30,
        choices=EntityScope.choices,
        default=EntityScope.BACHELOR_PROGRAM,
        verbose_name='نوع الكيان المرخص'
    )
    entity_name = models.CharField(
        max_length=255,
        verbose_name='اسم الكيان المرخص (الجامعة / الكلية / القسم / البرنامج)'
    )
    accreditation_scope = models.CharField(
        max_length=30,
        choices=OpeningRequest.AccreditationScope.choices,
        blank=True,
        verbose_name='نطاق الاعتماد (عام / خاص)'
    )
    issue_date = models.DateField(
        default=timezone.localdate,
        verbose_name='تاريخ صدور الترخيص'
    )
    expiry_date = models.DateField(
        null=True,
        blank=True,
        verbose_name='تاريخ انتهاء المهلة / السريان (إن وجد)'
    )
    approved_seat_capacity = models.PositiveIntegerField(
        null=True,
        blank=True,
        verbose_name='الطاقة الاستيعابية المعتمدة (مقعد)'
    )
    admissions_portal_code = models.CharField(
        max_length=80,
        blank=True,
        verbose_name='رمز بوابة التنسيق والقبول الموحد'
    )
    supreme_council_decree_ref = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رقم مصادقة المجلس الأعلى للتعليم العالي'
    )
    board_decree_ref = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رقم توصية مجلس الاعتماد الأكاديمي'
    )
    status = models.CharField(
        max_length=30,
        choices=LicenseStatus.choices,
        default=LicenseStatus.ACTIVE,
        verbose_name='حالة سريان الترخيص'
    )
    status_notes = models.TextField(
        blank=True,
        verbose_name='ملاحظات وتعديلات حالة الترخيص'
    )
    license_document_file = models.FileField(
        upload_to='institutions/licenses_vault/%Y/',
        null=True,
        blank=True,
        verbose_name='نسخة وثيقة الترخيص الوزاري (PDF / صورة)'
    )
    qr_code_image = models.FileField(
        upload_to='institutions/licenses_vault/qr/%Y/',
        null=True,
        blank=True,
        verbose_name='رمز التحقق السريع QR'
    )
    is_verified_electronic = models.BooleanField(
        default=True,
        verbose_name='موثّق إلكترونياً من وزارة التعليم العالي'
    )
    issued_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='issued_higher_ed_licenses',
        verbose_name='المسؤول الوزاري المُصدر / الموثّق'
    )
    archived_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='archived_higher_ed_licenses',
        verbose_name='المستخدم المُضيف للأرشيف'
    )
    notes = models.TextField(blank=True, verbose_name='نص القرار والملاحظات التنظيمية')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'شهادة ترخيص تعليم عالي (أولي / نهائي)'
        verbose_name_plural = 'خزنة شهادات تراخيص التعليم العالي الأولية والنهائية'
        unique_together = ('license_number', 'license_type')
        ordering = ['-issue_date', '-created_at']

    def __str__(self):
        return f"[{self.get_license_type_display()}] {self.license_number} — {self.entity_name}"

    @property
    def is_initial(self):
        return self.license_type == self.LicenseType.INITIAL

    @property
    def is_final(self):
        return self.license_type == self.LicenseType.FINAL

    @property
    def is_usable_for_academic_operations(self):
        """
        Law No. 13/2005: ONLY an ACTIVE FINAL license permits opening an academic structure,
        admitting students, or applying for programmatic/institutional accreditation.
        Initial licenses are strictly prohibited for admissions/active registration.
        """
        return self.license_type == self.LicenseType.FINAL and self.status == self.LicenseStatus.ACTIVE

    def generate_qr_code(self, verification_url):
        try:
            import qrcode
            qr = qrcode.QRCode(
                version=1,
                error_correction=qrcode.constants.ERROR_CORRECT_L,
                box_size=8,
                border=2,
            )
            qr.add_data(verification_url)
            qr.make(fit=True)
            img = qr.make_image(fill_color="black", back_color="white")
            buffer = BytesIO()
            img.save(buffer, format='PNG')
            file_name = f"lic_qr_{self.verification_uuid}.png"
            self.qr_code_image.save(file_name, ContentFile(buffer.getvalue()), save=False)
        except Exception:
            pass


# ==============================================================================
# أدوات نظام الجودة الداخلي للجامعات (قرار 16/2020 + مصفوفة PILOs ص41 + خطة التحسين 7 أعمدة ص51)
# ==============================================================================

class InstitutionQACenterProfile(models.Model):
    """
    ملف مركز التطوير وضمان الجودة الجامعي وهيكله التنظيمي ذو الوحدات الخمس الإلزامية
    وفق القرار الوزاري رقم (16) لسنة 2020م ودليل نظام الجودة والاعتماد الأكاديمي (أبريل 2022 ص11–14).
    """
    institution = models.OneToOneField(
        Institution,
        on_delete=models.CASCADE,
        related_name='qa_center_profile',
        verbose_name='المؤسسة التعليمية'
    )
    center_name = models.CharField(
        max_length=255,
        default='مركز التطوير الأكاديمي وضمان الجودة',
        verbose_name='اسم المركز الجامعي'
    )
    establishment_decree_number = models.CharField(max_length=120, blank=True, verbose_name='رقم قرار إنشاء المركز (وفق قرار 16/2020)')
    establishment_date = models.DateField(null=True, blank=True, verbose_name='تاريخ تأسيس المركز')
    director_name = models.CharField(max_length=150, blank=True, verbose_name='عميد / مدير مركز ضمان الجودة')
    decree_document_file = models.FileField(
        upload_to='internal_qa/center_decrees/%Y/',
        null=True,
        blank=True,
        verbose_name='وثيقة قرار إنشاء المركز واللائحة التنظيمية (PDF/صورة)'
    )
    annual_plan_summary = models.TextField(
        blank=True,
        verbose_name='ملخص الخطة السنوية لأنشطة مركز ضمان الجودة (معيار 9-1-3)'
    )
    institutional_graduate_attributes = models.TextField(
        blank=True,
        verbose_name='المواصفات العامة لخريجي المؤسسة ومخرجات التعلم المؤسسية ILOs (معيار 3-2-1)'
    )

    # الوحدات الخمس الإلزامية في القرار الوزاري رقم 16 لسنة 2020م (دليل نظام الجودة والاعتماد الأكاديمي أبريل 2022 ص31)
    unit_academic_accreditation_active = models.BooleanField(default=True, verbose_name='1. وحدة التخطيط الاستراتيجي (مفعّلة)')
    unit_academic_accreditation_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس وحدة التخطيط الاستراتيجي')
    unit_training_development_active = models.BooleanField(default=True, verbose_name='2. وحدة البرامج والدعم الفني (مفعّلة)')
    unit_training_development_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس وحدة البرامج والدعم الفني')
    unit_measurement_evaluation_active = models.BooleanField(default=True, verbose_name='3. وحدة القياس والتقويم (مفعّلة)')
    unit_measurement_evaluation_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس وحدة القياس والتقويم')
    unit_studies_research_active = models.BooleanField(default=True, verbose_name='4. وحدة البرامج الأكاديمية (مفعّلة)')
    unit_studies_research_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس وحدة البرامج الأكاديمية')
    unit_info_systems_db_active = models.BooleanField(default=True, verbose_name='5. وحدة التوثيق والمعلومات (مفعّلة)')
    unit_info_systems_db_head = models.CharField(max_length=150, blank=True, verbose_name='رئيس وحدة التوثيق والمعلومات')

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_qa_center_profiles',
        verbose_name='آخر محدث'
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'ملف مركز ضمان الجودة الجامعي (قرار 16/2020)'
        verbose_name_plural = 'ملفات مراكز ضمان الجودة الجامعية (الوحدات الـ 5)'

    def __str__(self):
        return f"{self.center_name} — {self.institution.name}"

    @property
    def active_units_count(self):
        return sum(1 for flag in [
            self.unit_academic_accreditation_active,
            self.unit_training_development_active,
            self.unit_measurement_evaluation_active,
            self.unit_studies_research_active,
            self.unit_info_systems_db_active,
        ] if flag)

    @property
    def compliance_percent(self):
        return int(round((self.active_units_count / 5) * 100))

    @property
    def units_list(self):
        """القائمة المنظمة للوحدات الخمس الرسمية وفق القرار الوزاري 16/2020 (دليل أبريل 2022 ص31)."""
        return [
            {'num': 1, 'name': 'وحدة التخطيط الاستراتيجي', 'active': self.unit_academic_accreditation_active, 'head': self.unit_academic_accreditation_head},
            {'num': 2, 'name': 'وحدة البرامج والدعم الفني', 'active': self.unit_training_development_active, 'head': self.unit_training_development_head},
            {'num': 3, 'name': 'وحدة القياس والتقويم', 'active': self.unit_measurement_evaluation_active, 'head': self.unit_measurement_evaluation_head},
            {'num': 4, 'name': 'وحدة البرامج الأكاديمية', 'active': self.unit_studies_research_active, 'head': self.unit_studies_research_head},
            {'num': 5, 'name': 'وحدة التوثيق والمعلومات', 'active': self.unit_info_systems_db_active, 'head': self.unit_info_systems_db_head},
        ]

    @property
    def named_heads_count(self):
        return sum(1 for u in self.units_list if (u['head'] or '').strip())


class CollegeQAUnitProfile(models.Model):
    """
    ملف وحدة ضمان الجودة والتطوير على مستوى الكلية
    وفق المعيار التاسع المؤسسي (9-1-1، 9-1-4 ص22) والمعيار الثامن البرامجي (8-2 ص19):
    تعمل وحدة الجودة في الكلية والقسم العلمي تحت إشراف عميد الكلية والإشراف الفني لمركز جودة الجامعة.
    """
    class CenterReviewStatus(models.TextChoices):
        DRAFT = 'DRAFT', 'مسودة وحدة الجودة بالكلية'
        SUBMITTED_TO_CENTER = 'SUBMITTED_TO_CENTER', 'مصادق من عميد الكلية ومرفوع لمركز الجودة'
        APPROVED_BY_CENTER = 'APPROVED_BY_CENTER', 'معتمد من مركز التطوير وضمان الجودة بالجامعة'
        RETURNED_FOR_REVISION = 'RETURNED_FOR_REVISION', 'مُعاد بملاحظات مركز الجودة بالجامعة'

    college = models.OneToOneField(
        College,
        on_delete=models.CASCADE,
        related_name='qa_unit_profile',
        verbose_name='الكلية'
    )
    unit_name = models.CharField(
        max_length=255,
        default='وحدة ضمان الجودة والتطوير الأكاديمي بالكلية',
        verbose_name='مسمى وحدة الجودة بالكلية'
    )
    establishment_decree_number = models.CharField(
        max_length=120,
        blank=True,
        verbose_name='رقم قرار تشكيل وحدة الجودة بالكلية'
    )
    establishment_date = models.DateField(null=True, blank=True, verbose_name='تاريخ تشكيل الوحدة')
    decree_document_file = models.FileField(
        upload_to='internal_qa/college_decrees/%Y/',
        null=True,
        blank=True,
        verbose_name='وثيقة قرار تشكيل وحدة الجودة بالكلية (PDF/صورة)'
    )
    coordinator_name = models.CharField(
        max_length=150,
        blank=True,
        verbose_name='رئيس / مسؤول وحدة ضمان الجودة بالكلية'
    )
    department_committees_active = models.BooleanField(
        default=False,
        verbose_name='تفعيل لجان/منسقي الجودة في الأقسام العلمية (معيار 8-2)'
    )
    department_committees_summary = models.TextField(
        blank=True,
        verbose_name='بيان لجان ومنسقي الجودة في الأقسام العلمية بالكلية'
    )
    annual_plan_summary = models.TextField(
        blank=True,
        verbose_name='الخطة السنوية والفصلية لأنشطة وحدة الجودة بالكلية'
    )
    self_eval_reports_summary = models.TextField(
        blank=True,
        verbose_name='ملخص تقارير التقويم الذاتي الدوري وتقييم المقررات بالكلية (معيار 8-2-4)'
    )

    # مصادقة عميد الكلية
    dean_endorsed = models.BooleanField(default=False, verbose_name='مصادقة عميد الكلية')
    dean_endorsed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='endorsed_college_qa_units',
        verbose_name='عميد الكلية المصادق'
    )
    dean_endorsed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مصادقة عميد الكلية')
    dean_notes = models.TextField(blank=True, verbose_name='ملاحظات وتوجيهات عميد الكلية')

    # مراجعة واعتماد مركز التطوير وضمان الجودة بالجامعة
    center_review_status = models.CharField(
        max_length=30,
        choices=CenterReviewStatus.choices,
        default=CenterReviewStatus.DRAFT,
        verbose_name='حالة الاعتماد لدى مركز جودة الجامعة'
    )
    center_reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_college_qa_units',
        verbose_name='المراجع بمركز جودة الجامعة'
    )
    center_reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مراجعة مركز الجودة')
    center_review_notes = models.TextField(blank=True, verbose_name='ملاحظات وتوجيهات مركز جودة الجامعة')

    updated_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='updated_college_qa_units',
        verbose_name='آخر محدث'
    )
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'ملف وحدة ضمان الجودة بالكلية (معيار 8-2 / 9-1)'
        verbose_name_plural = 'ملفات وحدات ضمان الجودة بالكليات'

    def __str__(self):
        return f"{self.unit_name} — {self.college.name}"

    @property
    def compliance_percent(self):
        score = 0
        if (self.establishment_decree_number or '').strip():
            score += 20
        if (self.coordinator_name or '').strip():
            score += 20
        if self.department_committees_active:
            score += 20
        if (self.annual_plan_summary or '').strip():
            score += 20
        if self.center_review_status == self.CenterReviewStatus.APPROVED_BY_CENTER:
            score += 20
        elif self.dean_endorsed:
            score += 10
        return score


class ProgramLearningOutcome(models.Model):
    """
    مصفوفة نواتج التعلم المستهدفة للبرنامج الأكاديمي (PILOs — دليل أبريل 2022 ص41)
    المقسمة إلى المجالات الأربعة الرسمية: المعرفة والفهم، المهارات الذهنية، المهنية والعملية، والعامة.
    """
    class OutcomeDomain(models.TextChoices):
        KNOWLEDGE = 'KNOWLEDGE', '1. المعرفة والفهم (Knowledge & Understanding)'
        COGNITIVE = 'COGNITIVE', '2. المهارات الذهنية (Cognitive / Intellectual Skills)'
        PROFESSIONAL = 'PROFESSIONAL', '3. المهارات المهنية والعملية (Professional & Practical Skills)'
        GENERAL = 'GENERAL', '4. المهارات العامة والمنقولة (General & Transferable Skills)'

    class ReviewStatus(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار مراجعة مركز الجودة'
        APPROVED = 'APPROVED', 'معتمد من مركز الجودة'
        NEEDS_REVISION = 'NEEDS_REVISION', 'مُعاد للتعديل بملاحظات'

    program = models.ForeignKey(
        AcademicProgram,
        on_delete=models.CASCADE,
        related_name='pilos',
        verbose_name='البرنامج الأكاديمي'
    )
    domain = models.CharField(max_length=20, choices=OutcomeDomain.choices, verbose_name='مجال ناتج التعلم (المجالات الـ 4 — ص41)')
    code = models.CharField(max_length=20, verbose_name='رمز الناتج (مثل K1 / C1 / P1 / G1)')
    statement = models.TextField(verbose_name='صياغة ناتج التعلم المستهدف للبرنامج (PILO)')
    teaching_strategies = models.CharField(max_length=255, blank=True, verbose_name='استراتيجيات التعليم والتعلم')
    assessment_methods = models.CharField(max_length=255, blank=True, verbose_name='أساليب القياس والتقويم')
    mapped_courses = models.CharField(max_length=255, blank=True, verbose_name='المقررات الدراسية المحققة للناتج')
    nars_alignment_ref = models.CharField(max_length=200, blank=True, verbose_name='مرجع المواءمة مع NARS / المعايير المرجعية')
    review_status = models.CharField(
        max_length=20,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
        verbose_name='حالة اعتماد مركز جودة الجامعة'
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_pilos',
        verbose_name='المعتمد بمركز الجودة'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ الاعتماد')
    review_notes = models.CharField(max_length=255, blank=True, verbose_name='ملاحظات مركز الجودة')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_pilos',
        verbose_name='المُدخل'
    )
    created_at = models.DateTimeField(auto_now_add=True)

    class Meta:
        verbose_name = 'ناتج تعلم مستهدف للبرنامج (PILO)'
        verbose_name_plural = 'مصفوفة نواتج التعلم المستهدفة للبرامج (PILOs — ص41)'
        unique_together = ('program', 'code')
        ordering = ['domain', 'code']

    def __str__(self):
        return f"[{self.code}] {self.program.name} — {self.statement[:50]}"


class InternalImprovementPlanItem(models.Model):
    """
    نموذج خطة التحسين الذاتية الرسمية ذات الأعمدة السبعة (دليل نظام الجودة والاعتماد الأكاديمي أبريل 2022 ص51):
    (1) جوانب التحسين (المعيار/المجال ونقطة الضعف) | (2) مقترحات التحسين | (3) آليات التنفيذ |
    (4) مؤشرات التنفيذ | (5) فترة التنفيذ [بداية / نهاية] | (6) الجهة المسؤولة | (7) الموارد المطلوبة.
    """
    class ItemStatus(models.TextChoices):
        PLANNED = 'PLANNED', 'مخطط للتنفيذ'
        IN_PROGRESS = 'IN_PROGRESS', 'قيد التنفيذ'
        COMPLETED = 'COMPLETED', 'مكتمل وموثّق'

    class ScopeLevel(models.TextChoices):
        INSTITUTIONAL = 'INSTITUTIONAL', 'مستوى الجامعة (مؤسسي عام)'
        COLLEGE = 'COLLEGE', 'مستوى الكلية'
        PROGRAM = 'PROGRAM', 'مستوى البرنامج الأكاديمي'

    class ReviewStatus(models.TextChoices):
        PENDING = 'PENDING', 'بانتظار مراجعة مركز الجودة'
        APPROVED = 'APPROVED', 'معتمد من مركز الجودة'
        NEEDS_REVISION = 'NEEDS_REVISION', 'مُعاد للتعديل بملاحظات'

    institution = models.ForeignKey(
        Institution,
        on_delete=models.CASCADE,
        related_name='internal_improvement_items',
        verbose_name='المؤسسة التعليمية'
    )
    college = models.ForeignKey(
        College,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='internal_improvement_items',
        verbose_name='الكلية (لبنود الكلية أو البرنامج)'
    )
    program = models.ForeignKey(
        AcademicProgram,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='internal_improvement_items',
        verbose_name='البرنامج الأكاديمي (اختياري)'
    )
    scope_level = models.CharField(
        max_length=20,
        choices=ScopeLevel.choices,
        default=ScopeLevel.INSTITUTIONAL,
        verbose_name='نطاق البند (جامعة / كلية / برنامج)'
    )
    standard_field = models.CharField(max_length=200, verbose_name='1. جوانب التحسين (المعيار / المجال)')
    weakness_point = models.TextField(blank=True, verbose_name='تفاصيل جانب التحسين / الفجوة')
    required_improvement = models.TextField(verbose_name='2. مقترحات التحسين المطلوب')
    implementation_activities = models.TextField(verbose_name='3. آليات وأنشطة التنفيذ')
    performance_indicator = models.CharField(max_length=255, verbose_name='4. مؤشرات التنفيذ والأداء')
    responsible_party = models.CharField(max_length=200, verbose_name='6. الجهة المسؤولة عن التنفيذ')
    target_timeframe = models.CharField(max_length=120, verbose_name='5. فترة التنفيذ (ملخص نصي)')
    start_date = models.DateField(null=True, blank=True, verbose_name='5أ. تاريخ بداية التنفيذ')
    end_date = models.DateField(null=True, blank=True, verbose_name='5ب. تاريخ نهاية التنفيذ')
    required_resources = models.CharField(max_length=255, blank=True, verbose_name='7. الموارد المطلوبة (المادية والبشرية — ص51)')
    status = models.CharField(max_length=20, choices=ItemStatus.choices, default=ItemStatus.PLANNED, verbose_name='حالة التنفيذ')
    progress_percent = models.PositiveSmallIntegerField(default=0, verbose_name='نسبة الإنجاز (%)')
    completion_evidence_file = models.FileField(
        upload_to='internal_qa/improvement_evidences/%Y/',
        null=True,
        blank=True,
        verbose_name='شاهد ووثيقة إثبات التنفيذ (PDF/صورة)'
    )
    completion_notes = models.TextField(blank=True, verbose_name='ملاحظات التنفيذ والإنجاز')
    review_status = models.CharField(
        max_length=20,
        choices=ReviewStatus.choices,
        default=ReviewStatus.PENDING,
        verbose_name='حالة اعتماد مركز جودة الجامعة'
    )
    reviewed_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='reviewed_internal_improvement_items',
        verbose_name='المعتمد بمركز الجودة'
    )
    reviewed_at = models.DateTimeField(null=True, blank=True, verbose_name='تاريخ مراجعة المركز')
    center_review_notes = models.CharField(max_length=255, blank=True, verbose_name='ملاحظات مركز الجودة')
    created_by = models.ForeignKey(
        settings.AUTH_USER_MODEL,
        on_delete=models.SET_NULL,
        null=True,
        blank=True,
        related_name='created_internal_improvement_items',
        verbose_name='المُدخل'
    )
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        verbose_name = 'بند خطة تحسين ذاتية (7 أعمدة — ص51)'
        verbose_name_plural = 'جدول خطة التحسين الذاتية الرسمي (7 أعمدة — ص51)'
        ordering = ['-created_at']

    def save(self, *args, **kwargs):
        if self.program_id:
            if not self.college_id:
                self.college_id = self.program.college_id
            self.scope_level = self.ScopeLevel.PROGRAM
        elif self.college_id:
            self.scope_level = self.ScopeLevel.COLLEGE
        else:
            self.scope_level = self.ScopeLevel.INSTITUTIONAL
        if self.status == self.ItemStatus.COMPLETED and self.progress_percent < 100:
            self.progress_percent = 100
        elif self.status == self.ItemStatus.PLANNED and self.progress_percent > 0:
            self.progress_percent = 0
        super().save(*args, **kwargs)

    def __str__(self):
        return f"{self.standard_field} — {self.institution.name}"

    @property
    def timeframe_display(self):
        if self.start_date and self.end_date:
            return f"{self.start_date.strftime('%Y-%m-%d')} ← {self.end_date.strftime('%Y-%m-%d')}"
        if self.start_date:
            return f"من {self.start_date.strftime('%Y-%m-%d')}"
        if self.end_date:
            return f"حتى {self.end_date.strftime('%Y-%m-%d')}"
        return self.target_timeframe or '—'
