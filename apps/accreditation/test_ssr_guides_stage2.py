from django.core.management import call_command
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    SelfStudyEvidenceChecklistItem,
    SelfStudyIndicatorResponse,
    SelfStudyReport,
    StageChoices,
)
from apps.institutions.models import AcademicProgram, College, Institution
from apps.standards.models import (
    AcademicSector,
    AccreditationTrackType,
    StandardIndicator,
    StandardRequiredEvidence,
    StandardVersion,
)


class SSRGuidesStage2Tests(TestCase):
    """اختبارات المرحلة 2: المقياس الخماسي للمؤسسي، قائمة تحقق الشواهد المرجعية، والجداول التمهيدية الرسمية."""

    def setUp(self):
        call_command('seed_official_caqa_standards', quiet=True)
        self.client = Client()

        self.inst = Institution.objects.create(
            name='جامعة اختبار أدلة التقييم الذاتي',
            code='SSR-STG2-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(institution=self.inst, name='كلية الآداب')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='بكالوريوس الإدارة العامة',
            academic_sector=AcademicSector.HUMANITIES_ADMIN,
        )

        self.qo = User.objects.create_user(
            username='ssr2_qo',
            password='password123',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.outsider = User.objects.create_user(
            username='ssr2_outsider',
            password='password123',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

        self.v_inst = StandardVersion.resolve_active_for(AccreditationTrackType.INSTITUTIONAL)
        self.v_prog = StandardVersion.resolve_active_for(AccreditationTrackType.PROGRAMMATIC)

        self.inst_app = AccreditationApplication.objects.create(
            application_number='CAQA-SSR2-INST-01',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.inst,
            applicant_user=self.qo,
            standard_version=self.v_inst,
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
            installment_1_cleared=True,
        )
        self.prog_app = AccreditationApplication.objects.create(
            application_number='CAQA-SSR2-PROG-01',
            track=AccreditationTrackType.PROGRAMMATIC,
            institution=self.inst,
            college=self.college,
            program=self.program,
            applicant_user=self.qo,
            standard_version=self.v_prog,
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.SELF_EVALUATION_IN_PROGRESS,
            installment_1_cleared=True,
        )

    def test_institutional_likert_scale_and_preliminary_tables_and_checklist(self):
        self.client.force_login(self.qo)

        # 1) عرض المساحة المؤسسية والتأكد من ظهور المقياس الخماسي وقائمة الشواهد المرقّمة
        r = self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.inst_app.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode('utf-8')
        self.assertIn('المقياس الخماسي 1–5', html)
        self.assertIn('ATT-001', html)
        self.assertIn('جدول فريق التقييم الذاتي وتوزيع المعايير الرئيسة الـ 9', html)

        # 2) حفظ تقييم مؤشر مؤسسي بالمقياس الخماسي (5 = قوية جداً، ثم 3 = متوسطة، ثم 2 = ضعيفة)
        ind1 = StandardIndicator.objects.get(category__version=self.v_inst, code='1-1-1')
        r_save = self.client.post(
            reverse('accreditation:phase2_save_indicator_evidence', args=[self.inst_app.pk]),
            {
                'action_type': 'SAVE_INDICATOR',
                'indicator_id': ind1.id,
                'institutional_likert_rating': '5',
                'justification': 'رؤية معتمدة ومنشورة بالتشارك مع الشركاء.',
            },
        )
        self.assertEqual(r_save.status_code, 302)
        ssr = SelfStudyReport.objects.get(application=self.inst_app)
        resp_obj = SelfStudyIndicatorResponse.objects.get(report=ssr, indicator=ind1)
        self.assertEqual(resp_obj.institutional_likert_rating, 5)
        self.assertEqual(resp_obj.compliance_level, SelfStudyIndicatorResponse.ComplianceLevel.MET)

        ind2 = StandardIndicator.objects.get(category__version=self.v_inst, code='2-1-1')
        self.client.post(
            reverse('accreditation:phase2_save_indicator_evidence', args=[self.inst_app.pk]),
            {'action_type': 'SAVE_INDICATOR', 'indicator_id': ind2.id, 'institutional_likert_rating': '3'},
        )
        self.assertEqual(
            SelfStudyIndicatorResponse.objects.get(report=ssr, indicator=ind2).compliance_level,
            SelfStudyIndicatorResponse.ComplianceLevel.PARTIALLY_MET,
        )

        # 3) حفظ الجداول التمهيدية المؤسسية (16 حقلاً للمؤسسة + 7 للرئيس + التوجهات + فريق التقييم الذاتي)
        r_pre = self.client.post(
            reverse('accreditation:phase2_save_preliminary_tables', args=[self.inst_app.pk]),
            {
                'section': 'INSTITUTIONAL_CORE',
                'owner_name': 'الجمهورية اليمنية',
                'colleges_count': '14',
                'president_full_name': 'أ.د. رئيس الجامعة الاختباري',
                'strategic_vision': 'الريادة الأكاديمية الوطنية والإقليمية.',
            },
        )
        self.assertEqual(r_pre.status_code, 302)
        self.client.post(
            reverse('accreditation:phase2_save_preliminary_tables', args=[self.inst_app.pk]),
            {
                'section': 'ADD_SSR_TEAM_MEMBER',
                'member_full_name': 'د. أحمد محمد علي',
                'member_qualification': 'دكتوراه إدارة جودة',
                'member_role': 'عضو ومقرر',
                'member_assigned_standards': 'المعيار 1، المعيار 9',
            },
        )
        ssr.refresh_from_db()
        self.assertEqual(ssr.preliminary_data['institution_info']['colleges_count'], '14')
        self.assertEqual(ssr.preliminary_data['president_info']['full_name'], 'أ.د. رئيس الجامعة الاختباري')
        self.assertEqual(len(ssr.preliminary_data['ssr_team_members']), 1)

        # 4) حفظ شاهد مرجعي مرقّم في قائمة تحقق الشواهد الرسمية (ATT-001)
        att1 = StandardRequiredEvidence.objects.get(category__version=self.v_inst, code='ATT-001')
        r_chk = self.client.post(
            reverse('accreditation:phase2_save_evidence_checklist', args=[self.inst_app.pk]),
            {
                'required_evidence_id': att1.id,
                'availability': SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE,
                'attachment_ref': 'مرفق رقم (1) - مجلد التخطيط',
            },
        )
        self.assertEqual(r_chk.status_code, 302)
        chk = SelfStudyEvidenceChecklistItem.objects.get(application=self.inst_app, required_evidence=att1)
        self.assertEqual(chk.availability, SelfStudyEvidenceChecklistItem.AvailabilityStatus.AVAILABLE)
        self.assertEqual(chk.attachment_ref, 'مرفق رقم (1) - مجلد التخطيط')

        # 5) فصل الصلاحيات: منع المستخدم غير المخوّل من التعديل
        self.client.force_login(self.outsider)
        r_forbid = self.client.post(
            reverse('accreditation:phase2_save_evidence_checklist', args=[self.inst_app.pk]),
            {'required_evidence_id': att1.id, 'availability': 'AVAILABLE'},
        )
        self.assertEqual(r_forbid.status_code, 403)

    def test_programmatic_preliminary_tables_faculty_stats_and_has_labs_toggle(self):
        self.client.force_login(self.qo)

        # حفظ بيانات البرنامج وتعطيل المختبرات (برنامج نظري لتفعيل إعادة توزيع المعيار 6.3)
        self.client.post(
            reverse('accreditation:phase2_save_preliminary_tables', args=[self.prog_app.pk]),
            {
                'section': 'PROGRAMMATIC_CORE',
                'prog_launch_year': '2018',
                'prog_degree_granted': 'بكالوريوس إدارة عامة',
                'prog_credit_hours': '132',
                'has_program_labs': '0',
            },
        )
        # إضافة أعضاء هيئة تدريس (2 دكتوراه أساسي + 1 ماجستير أساسي -> 50% نسبة الماجستير للدكتوراه)
        for name, qual in [('د. خالد', 'دكتوراه'), ('د. سلمى', 'دكتوراه'), ('أ. نبيل', 'ماجستير')]:
            self.client.post(
                reverse('accreditation:phase2_save_preliminary_tables', args=[self.prog_app.pk]),
                {
                    'section': 'ADD_FACULTY_MEMBER',
                    'fac_full_name': name,
                    'fac_specialization': 'إدارة عامة',
                    'fac_appointment_type': 'أساسي',
                    'fac_qualification': qual,
                    'fac_weekly_load': '12',
                },
            )
        # إضافة مكتب (المعيار 6.1)
        self.client.post(
            reverse('accreditation:phase2_save_preliminary_tables', args=[self.prog_app.pk]),
            {
                'section': 'ADD_FACILITY_OFFICE',
                'office_category': 'مكاتب قيادة وهيئة تدريس',
                'office_location': 'الدور الثاني - مكتب 204',
                'office_area_sqm': '24',
                'office_occupants': '2',
            },
        )

        ssr = SelfStudyReport.objects.get(application=self.prog_app)
        self.assertFalse(ssr.has_program_labs)
        self.assertEqual(len(ssr.preliminary_data['faculty_members']), 3)
        self.assertEqual(len(ssr.preliminary_data['facilities_offices']), 1)

        r = self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.prog_app.pk]))
        self.assertEqual(r.status_code, 200)
        html = r.content.decode('utf-8')
        self.assertEqual(r.context['faculty_stats']['msc_to_phd_pct'], 50.0)
        self.assertIn('دكتوراه أساسي: 2', html)
        self.assertIn('ماجستير أساسي: 1', html)
        self.assertIn('الدور الثاني - مكتب 204', html)
