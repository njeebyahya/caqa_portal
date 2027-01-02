"""
اختبارات نظام ضمان الجودة الداخلي الهرمي (مركز جودة الجامعة vs وحدة جودة الكلية):
- الفصل الصارم في الصلاحيات (403 عند أي تجاوز بين الكلية والجامعة أو بين كليتين).
- مسار مصادقة عميد الكلية ثم اعتماد مركز التطوير وضمان الجودة بالجامعة.
- التحديث والاعتماد وتقارير A4 والتكامل الآلي مع جسر الاعتماد.
"""
from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User, Notification
from apps.institutions.models import (
    Institution,
    College,
    AcademicProgram,
    InstitutionQACenterProfile,
    CollegeQAUnitProfile,
    ProgramLearningOutcome,
    InternalImprovementPlanItem,
)
from apps.accreditation.internal_qa_bridge import build_internal_qa_snapshot


class InternalQAHierarchyRBACTests(TestCase):
    def setUp(self):
        self.uni = Institution.objects.create(
            name='جامعة اختبار الفصل الهرمي للجودة',
            code='UNI-HIER-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='صنعاء',
        )
        self.col_a = College.objects.create(institution=self.uni, name='كلية الطب والعلوم الصحية')
        self.col_b = College.objects.create(institution=self.uni, name='كلية الهندسة')
        self.prog_a = AcademicProgram.objects.create(
            college=self.col_a, name='الطب والجراحة', degree_level=AcademicProgram.DegreeLevel.BACHELOR
        )
        self.prog_b = AcademicProgram.objects.create(
            college=self.col_b, name='الهندسة المدنية', degree_level=AcademicProgram.DegreeLevel.BACHELOR
        )

        self.uni_qo = User.objects.create_user(
            username='hier_uni_qo', password='pw',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.col_a_qo = User.objects.create_user(
            username='hier_col_a_qo', password='pw',
            role=User.Roles.COLLEGE_QUALITY_OFFICER, institution=self.uni, college=self.col_a,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.col_a_dean = User.objects.create_user(
            username='hier_col_a_dean', password='pw',
            role=User.Roles.COLLEGE_DEAN, institution=self.uni, college=self.col_a,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.col_b_qo = User.objects.create_user(
            username='hier_col_b_qo', password='pw',
            role=User.Roles.COLLEGE_QUALITY_OFFICER, institution=self.uni, college=self.col_b,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.client = Client()

    def test_strict_isolation_college_cannot_edit_university_center_or_other_college(self):
        # 1. College A QA Officer is strictly blocked (403) from editing University QA Center (Decree 16/2020)
        self.client.force_login(self.col_a_qo)
        r = self.client.post(
            reverse('institutions:save_qa_center_profile', args=[self.uni.pk]),
            {'center_name': 'محاولة تعديل غير مصرح بها'},
        )
        self.assertEqual(r.status_code, 403)

        # 2. College A QA Officer visiting /internal-qa/ is redirected to College A's own QA hub
        r_redir = self.client.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk]))
        self.assertEqual(r_redir.status_code, 302)
        self.assertIn(f'/college/{self.col_a.pk}/', r_redir['Location'])

        # 3. College A QA Officer can view University Center READ-ONLY with ?view=center
        r_ro = self.client.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk]) + '?view=center')
        self.assertEqual(r_ro.status_code, 200)
        self.assertFalse(r_ro.context['can_manage_center'])

        # 4. College A QA Officer is blocked (403) from viewing or editing College B's QA unit
        self.assertEqual(
            self.client.get(reverse('institutions:college_internal_qa_hub', args=[self.uni.pk, self.col_b.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('institutions:save_college_qa_unit', args=[self.uni.pk, self.col_b.pk]), {'unit_name': 'X'}).status_code,
            403,
        )

        # 5. College A QA Officer is blocked (403) from adding PILO to College B's program
        r_pilo_b = self.client.post(
            reverse('institutions:add_program_pilo', args=[self.uni.pk]),
            {
                'program_id': str(self.prog_b.pk),
                'domain': ProgramLearningOutcome.OutcomeDomain.KNOWLEDGE,
                'code': 'K99',
                'statement': 'غير مصرح',
            },
        )
        self.assertEqual(r_pilo_b.status_code, 403)

        # 6. College A QA Officer is blocked (403) from creating an INSTITUTIONAL-level or College B improvement item
        r_inst_imp = self.client.post(
            reverse('institutions:add_internal_improvement_item', args=[self.uni.pk]),
            {
                'scope_level': InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL,
                'standard_field': 'الحوكمة المؤسسية',
                'required_improvement': 'تحديث',
                'implementation_activities': 'ورشة',
                'performance_indicator': 'تقرير',
                'responsible_party': 'رئاسة الجامعة',
                'target_timeframe': '2026',
            },
        )
        self.assertEqual(r_inst_imp.status_code, 403)

        # 7. College A QA Officer cannot endorse as Dean or approve as University QA Center
        self.assertEqual(
            self.client.post(reverse('institutions:dean_endorse_college_qa_unit', args=[self.uni.pk, self.col_a.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('institutions:center_review_college_qa_unit', args=[self.uni.pk, self.col_a.pk]), {'decision': 'APPROVE'}).status_code,
            403,
        )

    def test_full_hierarchical_lifecycle_college_to_dean_to_university_center_and_reports(self):
        # 1. University QA Officer configures University QA Center (Decree 16/2020 + 5 units + ILOs)
        self.client.force_login(self.uni_qo)
        r_center = self.client.post(
            reverse('institutions:save_qa_center_profile', args=[self.uni.pk]),
            {
                'center_name': 'مركز التطوير الأكاديمي وضمان الجودة',
                'establishment_decree_number': 'قرار-16-2020-رقم-10',
                'director_name': 'أ.د. هدى العماد',
                'institutional_graduate_attributes': 'خريج مؤهل مهنياً وبحثياً.',
                'annual_plan_summary': 'خطة سنوية شاملة لتدريب وحدات الكليات.',
                'unit_academic_accreditation_active': '1',
                'unit_academic_accreditation_head': 'د. التخطيط',
                'unit_training_development_active': '1',
                'unit_training_development_head': 'د. الدعم الفني',
                'unit_measurement_evaluation_active': '1',
                'unit_measurement_evaluation_head': 'د. القياس',
                'unit_studies_research_active': '1',
                'unit_studies_research_head': 'د. البرامج',
                'unit_info_systems_db_active': '1',
                'unit_info_systems_db_head': 'د. التوثيق',
            },
        )
        self.assertEqual(r_center.status_code, 302)
        prof = InstitutionQACenterProfile.objects.get(institution=self.uni)
        self.assertEqual(prof.active_units_count, 5)
        self.assertEqual(prof.compliance_percent, 100)

        # University QA Officer creates an INSTITUTIONAL-level 7-col improvement item
        r_uimp = self.client.post(
            reverse('institutions:add_internal_improvement_item', args=[self.uni.pk]),
            {
                'standard_field': 'المعيار 1: التخطيط الاستراتيجي',
                'required_improvement': 'تحديث الخطة الاستراتيجية للجامعة',
                'implementation_activities': 'ورش تشاركية مع الكليات',
                'performance_indicator': 'خطة معتمدة',
                'responsible_party': 'مركز ضمان الجودة',
                'target_timeframe': '2026',
            },
        )
        self.assertEqual(r_uimp.status_code, 302)
        u_item = InternalImprovementPlanItem.objects.get(institution=self.uni, scope_level=InternalImprovementPlanItem.ScopeLevel.INSTITUTIONAL)
        self.assertEqual(u_item.review_status, InternalImprovementPlanItem.ReviewStatus.APPROVED)

        # 2. College A QA Officer saves College A unit, adds PILO for Prog A, adds College A improvement item & updates status
        self.client.force_login(self.col_a_qo)
        r_save_col = self.client.post(
            reverse('institutions:save_college_qa_unit', args=[self.uni.pk, self.col_a.pk]),
            {
                'unit_name': 'وحدة ضمان الجودة بكلية الطب',
                'establishment_decree_number': 'قرار-كلية-طب-12',
                'coordinator_name': 'د. منسق جودة الطب',
                'department_committees_active': '1',
                'department_committees_summary': 'لجان جودة في 8 أقسام علمية',
                'annual_plan_summary': 'تقييم المقررات فصلياً',
            },
        )
        self.assertEqual(r_save_col.status_code, 302)

        r_pilo_a = self.client.post(
            reverse('institutions:add_program_pilo', args=[self.uni.pk]),
            {
                'program_id': str(self.prog_a.pk),
                'domain': ProgramLearningOutcome.OutcomeDomain.KNOWLEDGE,
                'code': 'K1',
                'statement': 'يستوعب العلوم الطبية الأساسية والسريرية.',
                'teaching_strategies': 'محاضرات وحالات سريرية',
                'assessment_methods': 'اختبارات تحريرية وOSCE',
                'mapped_courses': 'MED101, MED201',
                'nars_alignment_ref': 'WFME-1.3',
            },
        )
        self.assertEqual(r_pilo_a.status_code, 302)
        pilo_a = ProgramLearningOutcome.objects.get(program=self.prog_a, code='K1')
        self.assertEqual(pilo_a.review_status, ProgramLearningOutcome.ReviewStatus.PENDING)

        r_cimp = self.client.post(
            reverse('institutions:add_internal_improvement_item', args=[self.uni.pk]),
            {
                'college_id': str(self.col_a.pk),
                'program_id': str(self.prog_a.pk),
                'standard_field': 'المعيار 6: المعامل السريرية',
                'required_improvement': 'تطوير معمل المهارات السريرية',
                'implementation_activities': 'تحديث الدمى التعليمية',
                'performance_indicator': 'نسبة جاهزية 95%',
                'responsible_party': 'عمادة كلية الطب',
                'target_timeframe': 'الفصل الثاني 2026',
            },
        )
        self.assertEqual(r_cimp.status_code, 302)
        c_item = InternalImprovementPlanItem.objects.get(program=self.prog_a)
        self.assertEqual(c_item.college_id, self.col_a.pk)
        self.assertEqual(c_item.scope_level, InternalImprovementPlanItem.ScopeLevel.PROGRAM)

        # College A QA Officer updates progress of College A item, but is blocked from updating University item!
        r_upd_ok = self.client.post(
            reverse('institutions:update_internal_improvement_item', args=[self.uni.pk, c_item.pk]),
            {'status': InternalImprovementPlanItem.ItemStatus.IN_PROGRESS, 'progress_percent': '65'},
        )
        self.assertEqual(r_upd_ok.status_code, 302)
        c_item.refresh_from_db()
        self.assertEqual(c_item.progress_percent, 65)

        r_upd_blocked = self.client.post(
            reverse('institutions:update_internal_improvement_item', args=[self.uni.pk, u_item.pk]),
            {'status': InternalImprovementPlanItem.ItemStatus.COMPLETED, 'progress_percent': '100'},
        )
        self.assertEqual(r_upd_blocked.status_code, 403)

        # 3. College A Dean endorses College A unit -> notifies University QA Center
        self.client.force_login(self.col_a_dean)
        r_dean = self.client.post(
            reverse('institutions:dean_endorse_college_qa_unit', args=[self.uni.pk, self.col_a.pk]),
            {'dean_notes': 'معتمد ومرفوع لمركز ضمان الجودة بالجامعة'},
        )
        self.assertEqual(r_dean.status_code, 302)
        unit_a = CollegeQAUnitProfile.objects.get(college=self.col_a)
        self.assertTrue(unit_a.dean_endorsed)
        self.assertEqual(unit_a.center_review_status, CollegeQAUnitProfile.CenterReviewStatus.SUBMITTED_TO_CENTER)
        self.assertTrue(Notification.objects.filter(recipient=self.uni_qo).exists())

        # 4. University QA Center approves College A unit, PILO, and Improvement Item
        self.client.force_login(self.uni_qo)
        r_appr = self.client.post(
            reverse('institutions:center_review_college_qa_unit', args=[self.uni.pk, self.col_a.pk]),
            {'decision': 'APPROVE', 'center_review_notes': 'وحدة مكتملة ومعتمدة'},
        )
        self.assertEqual(r_appr.status_code, 302)
        unit_a.refresh_from_db()
        self.assertEqual(unit_a.center_review_status, CollegeQAUnitProfile.CenterReviewStatus.APPROVED_BY_CENTER)
        self.assertEqual(unit_a.compliance_percent, 100)

        self.assertEqual(
            self.client.post(reverse('institutions:review_program_pilo', args=[self.uni.pk, pilo_a.pk]), {'decision': 'APPROVE'}).status_code,
            302,
        )
        pilo_a.refresh_from_db()
        self.assertEqual(pilo_a.review_status, ProgramLearningOutcome.ReviewStatus.APPROVED)

        # 5. Official A4 Printable Reports render 200 OK for both University & College scopes
        self.assertEqual(self.client.get(reverse('institutions:internal_qa_report_print', args=[self.uni.pk])).status_code, 200)
        self.assertEqual(
            self.client.get(reverse('institutions:internal_qa_report_print', args=[self.uni.pk]) + f'?college_id={self.col_a.pk}').status_code,
            200,
        )

        # 6. Accreditation Bridge Snapshot reflects both University & Program/College scopes accurately
        snap_uni = build_internal_qa_snapshot(self.uni)
        self.assertEqual(snap_uni['approved_college_units_count'], 1)
        self.assertEqual(snap_uni['total_colleges_count'], 2)

        snap_prog = build_internal_qa_snapshot(self.uni, program=self.prog_a)
        self.assertEqual(snap_prog['college_unit_profile'].pk, unit_a.pk)
        self.assertIn(f'/college/{self.col_a.pk}/', snap_prog['hub_url'])
