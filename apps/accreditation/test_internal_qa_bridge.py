"""
اختبارات جسر التكامل الآلي بين أدوات نظام ضمان الجودة الداخلي ودورة الاعتماد الأكاديمي
====================================================================================
يتحقق هذا الاختبار من:
1. المسميات الحرفية للوحدات الخمس لمركز ضمان الجودة الجامعي (قرار 16/2020 — دليل أبريل 2022 ص31).
2. الأعمدة السبعة الكاملة لجدول خطة التحسين الذاتية (ص51) بما فيها بداية/نهاية فترة التنفيذ والموارد المطلوبة.
3. ظهور مؤشر وبطاقة الجاهزية الداخلية تلقائياً في صفحة تقديم طلب الاعتماد (/accreditation/create/).
4. ظهور بطاقة مخرجات نظام الجودة الداخلي تلقائياً في المراحل: 2، 3، 4–5، 6.
5. عمل زر الاعتماد السريع في المرحلة 2 (POST /accreditation/<pk>/phase2/sync-internal-qa/)
   لكل من المسار المؤسسي والمسار البرامجي، مع التحقق من عزل الصلاحيات (403 لغير المخوّلين وللملف المغلق).
6. صلاحية القراءة فقط للمراجع الخارجي المكلّف عند فتح مركز الجودة الداخلي للجامعة مقابل 403 للمراجع غير المكلّف.
"""
from datetime import date
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, AuditLog
from apps.institutions.models import (
    Institution,
    College,
    AcademicProgram,
    InstitutionQACenterProfile,
    ProgramLearningOutcome,
    InternalImprovementPlanItem,
)
from apps.standards.models import (
    AccreditationTrackType,
    StandardVersion,
    StandardCategory,
    StandardRequiredEvidence,
)
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    SelfStudyEvidenceChecklistItem,
    ReviewTeam,
    ConflictOfInterestDeclaration,
)


class InternalQAAccreditationBridgeTests(TestCase):
    def setUp(self):
        self.uni = Institution.objects.create(
            name='جامعة اختبار ربط الجودة الداخلية',
            code='UNI-IQA-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='صنعاء',
        )
        self.other_uni = Institution.objects.create(
            name='جامعة أخرى معزولة',
            code='UNI-IQA-02',
            institution_type=Institution.InstitutionType.PRIVATE_UNIVERSITY,
            governorate='تعز',
        )
        self.college = College.objects.create(institution=self.uni, name='كلية الحاسوب وتقنية المعلومات')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='علوم الحاسوب',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )

        self.uni_qo = User.objects.create_user(
            username='iqa_uni_qo', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.other_qo = User.objects.create_user(
            username='iqa_other_qo', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.other_uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='iqa_dg_acc', password='pw',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='iqa_chair', password='pw',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.assigned_rev = User.objects.create_user(
            username='iqa_rev_assigned', password='pw',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.other_rev = User.objects.create_user(
            username='iqa_rev_other', password='pw',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

        # إعداد شواهد مرجعية رسمية مختارة للمسارين المؤسسي والبرامجي
        self.inst_ver = StandardVersion.objects.create(
            track=AccreditationTrackType.INSTITUTIONAL,
            version_number='2022.1',
            title='معايير الاعتماد المؤسسي للاختبار',
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.inst_cat3 = StandardCategory.objects.create(
            version=self.inst_ver, code='INST-2022-03', title='البرامج الأكاديمية', order=3, weight_percentage=10,
        )
        self.inst_cat9 = StandardCategory.objects.create(
            version=self.inst_ver, code='INST-2022-09', title='إدارة ضمان الجودة', order=9, weight_percentage=10,
        )
        for idx, (cat, code, title) in enumerate([
            (self.inst_cat9, 'ATT-270', 'قرار رئيس الجامعة بإنشاء مركز التطوير وضمان الجودة'),
            (self.inst_cat9, 'ATT-272', 'الهيكل التنظيمي واللائحة الداخلية للمركز'),
            (self.inst_cat9, 'ATT-273', 'قرار تعيين أو تكليف عميد المركز'),
            (self.inst_cat9, 'ATT-274', 'وثيقة توضح تطبيق خطة نظام جودة فعال'),
            (self.inst_cat9, 'ATT-277', 'قائمة بالكادر الإداري للمركز ووحدات الجودة'),
            (self.inst_cat3, 'ATT-084', 'وثيقة مواصفات المتخرجين ومخرجات التعلم'),
            (self.inst_cat9, 'ATT-286', 'تطبيق المؤسسة تقييم مخرجات التعلم'),
            (self.inst_cat9, 'ATT-295', 'استفادة المؤسسة من نتائج التقييم الذاتي'),
            (self.inst_cat9, 'ATT-297', 'الإجراءات المناسبة لتحسين وتطوير الأداء'),
        ], start=1):
            StandardRequiredEvidence.objects.create(
                category=cat, code=code, title=title, order=idx, is_active=True,
            )

        self.prog_ver = StandardVersion.objects.create(
            track=AccreditationTrackType.PROGRAMMATIC,
            version_number='2021.1',
            title='معايير الاعتماد البرامجي للاختبار',
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.prog_cat8 = StandardCategory.objects.create(
            version=self.prog_ver, code='PROG-2021-08', title='ضمان الجودة والتحسين المستمر', order=8, weight_percentage=12,
        )
        for idx, (code, title) in enumerate([
            ('PEV-1-8-01', 'قرار رئيس الجامعة بإنشاء مركز التطوير وضمان الجودة'),
            ('PEV-1-8-03', 'اللائحة الداخلية والهيكل التنظيمي للمركز'),
            ('PEV-1-8-04', 'قرار تكليف عميد المركز/الوحدة'),
            ('PEV-1-8-05', 'قائمة بالكادر الإداري للمركز/الوحدة'),
            ('PEV-2-8-02', 'استراتيجيات التقييم لمخرجات التعليم'),
            ('PEV-5-8-03', 'نسخة من الخطة التنفيذية المزمنة لتحسين البرنامج'),
        ], start=1):
            StandardRequiredEvidence.objects.create(
                category=self.prog_cat8, code=code, title=title, order=idx, is_active=True,
            )

        # تعبئة أدوات نظام ضمان الجودة الداخلي للجامعة
        self.qa_profile = InstitutionQACenterProfile.objects.create(
            institution=self.uni,
            center_name='مركز التطوير الأكاديمي وضمان الجودة',
            establishment_decree_number='قرار-16-2020-رقم-45',
            director_name='أ.د. هدى العماد',
            unit_academic_accreditation_active=True,
            unit_academic_accreditation_head='د. خالد التخطيط',
            unit_training_development_active=True,
            unit_training_development_head='د. سارة الدعم الفني',
            unit_measurement_evaluation_active=True,
            unit_measurement_evaluation_head='د. علي القياس',
            unit_studies_research_active=True,
            unit_studies_research_head='د. منى البرامج',
            unit_info_systems_db_active=True,
            unit_info_systems_db_head='م. طارق التوثيق',
        )
        for dom, code, stmt in [
            (ProgramLearningOutcome.OutcomeDomain.KNOWLEDGE, 'K1', 'شرح أسس الخوارزميات وهياكل البيانات.'),
            (ProgramLearningOutcome.OutcomeDomain.COGNITIVE, 'C1', 'تحليل المشكلات البرمجية المعقدة.'),
            (ProgramLearningOutcome.OutcomeDomain.PROFESSIONAL, 'P1', 'تصميم وبناء أنظمة برمجية آمنة.'),
            (ProgramLearningOutcome.OutcomeDomain.GENERAL, 'G1', 'العمل ضمن فرق هندسية متعددة التخصصات.'),
        ]:
            ProgramLearningOutcome.objects.create(
                program=self.program,
                domain=dom,
                code=code,
                statement=stmt,
                teaching_strategies='محاضرات ومختبرات تطبيقية',
                assessment_methods='اختبارات ومشاريع عملية',
                mapped_courses='CS101, CS302',
                created_by=self.uni_qo,
            )

    def test_01_hub_literal_5_units_and_7_column_plan_with_dates_and_resources(self):
        c = Client()
        c.force_login(self.uni_qo)

        # إضافة بند خطة تحسين ذاتية بالأعمدة السبعة الكاملة (بداية/نهاية + الموارد المطلوبة ص51)
        resp = c.post(reverse('institutions:add_internal_improvement_item', args=[self.uni.pk]), {
            'program_id': self.program.pk,
            'standard_field': 'المعيار التاسع: إدارة ضمان الجودة',
            'weakness_point': 'تأخر تحديث استبانات الخريجين',
            'required_improvement': 'أتمتة استبانات الخريجين وربطها بمؤشرات الأداء',
            'implementation_activities': 'تطوير نموذج إلكتروني وتوزيعه نهاية كل فصل',
            'performance_indicator': 'نسبة استجابة الخريجين ≥ 75%',
            'start_date': '2026-09-01',
            'end_date': '2027-02-28',
            'responsible_party': 'وحدة القياس والتقويم بالمركز',
            'required_resources': 'خادم إلكتروني + ميزانية 300,000 ر.ي + مبرمج',
            'status': InternalImprovementPlanItem.ItemStatus.IN_PROGRESS,
        })
        self.assertEqual(resp.status_code, 302)
        item = InternalImprovementPlanItem.objects.get(institution=self.uni)
        self.assertEqual(item.start_date, date(2026, 9, 1))
        self.assertEqual(item.end_date, date(2027, 2, 28))
        self.assertIn('300,000', item.required_resources)
        self.assertIn('2026-09-01', item.timeframe_display)

        # التحقق من المسميات الحرفية للوحدات الخمس (ص31) والأعمدة السبعة (ص51) في صفحة المركز
        hub_r = c.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk]))
        self.assertEqual(hub_r.status_code, 200)
        for literal_unit in [
            'وحدة التخطيط الاستراتيجي',
            'وحدة البرامج والدعم الفني',
            'وحدة القياس والتقويم',
            'وحدة البرامج الأكاديمية',
            'وحدة التوثيق والمعلومات',
            '7. الموارد المطلوبة',
            'خادم إلكتروني',
        ]:
            self.assertContains(hub_r, literal_unit)

    def test_02_create_page_and_all_phases_display_snapshot_and_one_click_sync(self):
        # إضافة 3 بنود خطة تحسين للوصول لجاهزية 100%
        for i in range(1, 4):
            InternalImprovementPlanItem.objects.create(
                institution=self.uni,
                program=self.program,
                standard_field=f'المعيار {i}',
                required_improvement=f'تحسين رقم {i}',
                implementation_activities='ورش عمل ومتابعة ميدانية',
                performance_indicator='تحقق بنسبة 90%',
                responsible_party='مركز ضمان الجودة',
                target_timeframe='2026/2027',
                start_date=date(2026, 10, 1),
                end_date=date(2027, 3, 1),
                required_resources='كادر المركز ومخصصات التدريب',
                created_by=self.uni_qo,
            )

        # 1) فحص مؤشر الجاهزية الداخلية في صفحة تقديم الطلب (/accreditation/create/)
        c_qo = Client()
        c_qo.force_login(self.uni_qo)
        r_create = c_qo.get(reverse('accreditation:application_create'))
        self.assertEqual(r_create.status_code, 200)
        self.assertEqual(r_create.context['internal_qa_snapshot']['readiness_score_pct'], 100)
        self.assertContains(r_create, 'الجاهزية الداخلية: 100%')
        self.assertContains(r_create, 'وحدة التخطيط الاستراتيجي')
        self.assertContains(r_create, 'وحدة التوثيق والمعلومات')

        # 2) إنشاء طلب اعتماد مؤسسي في المرحلة 2 واختبار بطاقة المخرجات وزر الاعتماد السريع
        inst_app = AccreditationApplication.objects.create(
            application_number='CAQA-IQA-INST-01',
            institution=self.uni,
            applicant_user=self.uni_qo,
            track=AccreditationTrackType.INSTITUTIONAL,
            standard_version=self.inst_ver,
            academic_year='2026/2027',
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
        )
        SelfStudyReport.objects.create(application=inst_app, executive_summary='ملخص')

        r_p2 = c_qo.get(reverse('accreditation:caqa_phase2_workspace', args=[inst_app.pk]))
        self.assertEqual(r_p2.status_code, 200)
        self.assertContains(r_p2, 'اعتماد وإدراج مخرجات الجودة الداخلية كشواهد رسمية في ملف الطلب')

        # عزل الصلاحيات: مسؤول جودة من جامعة أخرى يُمنع (403)
        c_other = Client()
        c_other.force_login(self.other_qo)
        self.assertEqual(
            c_other.post(reverse('accreditation:phase2_sync_internal_qa', args=[inst_app.pk])).status_code,
            403,
        )

        # تشغيل زر الاعتماد السريع للمسار المؤسسي
        r_sync = c_qo.post(reverse('accreditation:phase2_sync_internal_qa', args=[inst_app.pk]))
        self.assertEqual(r_sync.status_code, 302)
        synced_codes = set(
            SelfStudyEvidenceChecklistItem.objects.filter(
                application=inst_app,
                availability=SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE,
            ).values_list('required_evidence__code', flat=True)
        )
        self.assertTrue({'ATT-270', 'ATT-272', 'ATT-273', 'ATT-274', 'ATT-277', 'ATT-084', 'ATT-286', 'ATT-295', 'ATT-297'}.issubset(synced_codes))
        self.assertTrue(AuditLog.objects.filter(action='INTERNAL_QA_EVIDENCES_SYNCED', target_id=inst_app.pk).exists())

        # تشغيل زر الاعتماد السريع للمسار البرامجي
        prog_app = AccreditationApplication.objects.create(
            application_number='CAQA-IQA-PROG-01',
            institution=self.uni,
            college=self.college,
            program=self.program,
            applicant_user=self.uni_qo,
            track=AccreditationTrackType.PROGRAMMATIC,
            standard_version=self.prog_ver,
            academic_year='2026/2027',
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
        )
        SelfStudyReport.objects.create(application=prog_app, executive_summary='ملخص برامجي')
        r_prog_sync = c_qo.post(reverse('accreditation:phase2_sync_internal_qa', args=[prog_app.pk]))
        self.assertEqual(r_prog_sync.status_code, 302)
        prog_synced = set(
            SelfStudyEvidenceChecklistItem.objects.filter(
                application=prog_app,
                availability=SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE,
            ).values_list('required_evidence__code', flat=True)
        )
        self.assertEqual(prog_synced, {'PEV-1-8-01', 'PEV-1-8-03', 'PEV-1-8-04', 'PEV-1-8-05', 'PEV-2-8-02', 'PEV-5-8-03'})

        # التحقق من المنع عند إغلاق ملف التقييم الذاتي
        ssr = inst_app.self_study_report
        ssr.is_locked = True
        ssr.save(update_fields=['is_locked'])
        self.assertEqual(
            c_qo.post(reverse('accreditation:phase2_sync_internal_qa', args=[inst_app.pk])).status_code,
            403,
        )

        # 3) فحص ظهور بطاقة الجودة الداخلية في المرحلة 3 (لمدير عام الاعتماد)
        c_dg = Client()
        c_dg.force_login(self.dg_acc)
        r_p3 = c_dg.get(reverse('accreditation:caqa_phase3_console', args=[inst_app.pk]))
        self.assertEqual(r_p3.status_code, 200)
        self.assertContains(r_p3, 'مخرجات نظام ضمان الجودة الداخلي للمؤسسة')
        self.assertContains(r_p3, '9 شاهد مُدرج آلياً')

        # 4) فحص ظهور بطاقة الجودة الداخلية في المرحلتين 4-5 + صلاحية المراجع المكلّف لفتح المركز للقراءة فقط
        ReviewTeam.objects.create(
            application=inst_app,
            chairperson=self.assigned_rev,
            formation_date=timezone.localdate(),
            dossier_dispatched_to_team=True,
        )
        ConflictOfInterestDeclaration.objects.create(
            application=inst_app,
            reviewer=self.assigned_rev,
            is_conflict_acknowledged=False,
        )
        c_rev = Client()
        c_rev.force_login(self.assigned_rev)
        r_p45 = c_rev.get(reverse('accreditation:caqa_phase4_5_console', args=[inst_app.pk]))
        self.assertEqual(r_p45.status_code, 200)
        self.assertContains(r_p45, 'مخرجات نظام ضمان الجودة الداخلي للمؤسسة')

        # المراجع الخارجي المكلّف يستطيع فتح المركز للقراءة فقط (200) وغير المكلّف يُمنع (403)
        r_hub_rev = c_rev.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk]))
        self.assertEqual(r_hub_rev.status_code, 200)
        self.assertFalse(r_hub_rev.context['can_edit'])

        c_other_rev = Client()
        c_other_rev.force_login(self.other_rev)
        self.assertEqual(
            c_other_rev.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk])).status_code,
            403,
        )

        # 5) فحص ظهور بطاقة الجودة الداخلية في المرحلة 6 (الملف الجامع لرئيس المجلس)
        c_chair = Client()
        c_chair.force_login(self.chairman)
        r_p6 = c_chair.get(reverse('accreditation:caqa_phase6_console', args=[inst_app.pk]))
        self.assertEqual(r_p6.status_code, 200)
        self.assertContains(r_p6, 'مخرجات نظام ضمان الجودة الداخلي للمؤسسة')
        self.assertContains(r_p6, 'الجاهزية الداخلية: 100%')
