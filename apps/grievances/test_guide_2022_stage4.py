"""
اختبارات المرحلة الرابعة من المواءمة مع دليل نظام الجودة والاعتماد الأكاديمي (أبريل 2022م):
1. نظام الشكاوى الرسمي ضد المؤسسات المعتمدة (ص64–65):
   - رفض الشكاوى المجهولة والشكاوى دون شواهد.
   - حفظ سرية هوية الشاكي بالكامل عن رئيس الجامعة عند تفعيل خيار السرية.
   - مهلة 14 يوماً لرد رئيس الجامعة -> تشكيل لجنة تحقيق برئاسة مدير عام الاعتماد + القانونية + مراجعَين (مهلة 10 أيام).
   - قرار المجلس خلال 60 يوماً + سحب الاعتماد وتحديث السجل الوطني فوراً.
2. أدوات نظام الجودة الداخلي للجامعات (قرار 16/2020 ذو الوحدات الـ 5 + مصفوفة PILOs ص41 + خطة التحسين 7 أعمدة ص51).
"""
from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.institutions.models import (
    Institution,
    College,
    AcademicProgram,
    InstitutionQACenterProfile,
    ProgramLearningOutcome,
    InternalImprovementPlanItem,
)
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import AccreditationApplication, ApplicationStatus
from apps.decisions.models import (
    CouncilMeeting,
    AccreditationDecision,
    AccreditationCertificate,
    AccreditationTier,
)
from apps.grievances.models import InstitutionComplaint
from apps.site_visits.models import AccreditationVisitRecord


class Guide2022Stage4Tests(TestCase):
    def setUp(self):
        self.uni = Institution.objects.create(
            name='جامعة اختبار المرحلة الرابعة',
            code='UNI-S4-01',
            institution_type=Institution.InstitutionType.PRIVATE_UNIVERSITY,
            governorate='صنعاء',
        )
        self.other_uni = Institution.objects.create(
            name='جامعة أخرى معزولة',
            code='UNI-S4-02',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='تعز',
        )
        self.college = College.objects.create(institution=self.uni, name='كلية الهندسة')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='هندسة البرمجيات',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )
        self.chairman = User.objects.create_user(
            username='s4_chair', password='pw',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='s4_dg_acc', password='pw',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.legal = User.objects.create_user(
            username='s4_legal', password='pw',
            role=User.Roles.LEGAL_DIRECTOR,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev1 = User.objects.create_user(
            username='s4_rev1', password='pw',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev2 = User.objects.create_user(
            username='s4_rev2', password='pw',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_pres = User.objects.create_user(
            username='s4_pres', password='pw',
            role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_qa = User.objects.create_user(
            username='s4_qa', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.other_qa = User.objects.create_user(
            username='s4_other_qa', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.other_uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.student = User.objects.create_user(
            username='s4_student', password='pw',
            role=User.Roles.PUBLIC_VERIFIER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        meeting = CouncilMeeting.objects.create(
            meeting_number='CM-S4-01',
            meeting_date=timezone.localdate(),
            status=CouncilMeeting.MeetingStatus.COMPLETED,
            chairperson_name='رئيس المجلس',
        )
        app = AccreditationApplication.objects.create(
            application_number='CAQA-S4-001',
            institution=self.uni,
            applicant_user=self.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2026-2027',
            status=ApplicationStatus.FULL_ACCREDITATION,
        )
        dec = AccreditationDecision.objects.create(
            application=app,
            meeting=meeting,
            decree_number='DEC-S4-001',
            decision_type=AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            accreditation_tier=AccreditationTier.GOLD,
            decision_date=timezone.localdate(),
            validity_years=7,
            legal_justifications='اعتماد كامل',
        )
        self.cert = AccreditationCertificate.objects.create(
            decision=dec,
            national_registry_code='CAQA-YE-S4-0001',
            issue_date=timezone.localdate(),
            status=AccreditationCertificate.CertificateStatus.ACTIVE,
        )

    def test_01_official_complaints_lifecycle_confidentiality_and_revocation(self):
        c_stu = Client()
        c_stu.force_login(self.student)

        # 1) رفض الشكوى المجهولة (ص65)
        c_stu.post(reverse('grievances:complaint_create'), {
            'institution_id': self.uni.pk,
            'complainant_full_name': 'مجهول',
            'complainant_contact_phone': '777000111',
            'subject': 'شكوى مجهولة',
            'description': 'تفاصيل',
            'evidence_summary': 'شاهد',
        })
        self.assertEqual(InstitutionComplaint.objects.count(), 0)

        # 2) قبول شكوى بهوية كاملة وشواهد مع طلب السرية عن المؤسسة
        c_stu.post(reverse('grievances:complaint_create'), {
            'institution_id': self.uni.pk,
            'certificate_id': self.cert.pk,
            'complainant_full_name': 'أحمد محمد السالمي',
            'complainant_capacity': InstitutionComplaint.ComplainantCapacity.STUDENT,
            'complainant_contact_phone': '777123456',
            'keep_complainant_confidential': '1',
            'subject': 'إغلاق معامل الحاسوب الأساسية بعد الاعتماد',
            'description': 'تم إغلاق 3 معامل رئيسية مباشرة بعد صدور شهادة الاعتماد.',
            'evidence_summary': 'تعميم إداري داخلي + صور موثقة للجدول الدراسي.',
        })
        comp = InstitutionComplaint.objects.get()
        self.assertEqual(comp.council_decision_deadline, timezone.localdate() + timedelta(days=60))
        self.assertTrue(comp.keep_complainant_confidential)

        # 3) إرسال نسخة لرئيس الجامعة للرد خلال 14 يوماً
        c_chair = Client()
        c_chair.force_login(self.chairman)
        c_chair.post(reverse('grievances:complaint_send_to_institution', args=[comp.pk]))
        comp.refresh_from_db()
        self.assertEqual(comp.status, InstitutionComplaint.ComplaintStatus.SENT_TO_INSTITUTION)
        self.assertEqual(comp.institution_reply_deadline, timezone.localdate() + timedelta(days=14))

        # 4) التحقق الصارم من سرية هوية الشاكي: رئيس الجامعة لا يرى الاسم أو الهاتف!
        c_pres = Client()
        c_pres.force_login(self.uni_pres)
        r_pres = c_pres.get(reverse('grievances:complaint_detail', args=[comp.pk]))
        self.assertEqual(r_pres.status_code, 200)
        self.assertNotContains(r_pres, 'أحمد محمد السالمي')
        self.assertNotContains(r_pres, '777123456')
        self.assertContains(r_pres, 'محجوبة بسرية')

        # 5) رئيس الجامعة يرد على الشكوى
        c_pres.post(reverse('grievances:complaint_institution_reply', args=[comp.pk]), {
            'institution_reply_text': 'كانت المعامل في صيانة دورية مؤقتة.',
        })
        comp.refresh_from_db()
        self.assertEqual(comp.status, InstitutionComplaint.ComplaintStatus.INSTITUTION_REPLIED)

        # 6) رئيس المجلس يشكّل لجنة التحقيق (مدير عام الاعتماد رئيساً + القانونية + مراجعَين — مهلة 10 أيام)
        c_chair.post(reverse('grievances:complaint_form_committee', args=[comp.pk]), {
            'investigation_chair_id': self.dg_acc.pk,
            'investigation_legal_member_id': self.legal.pk,
            'investigation_reviewer_ids': [self.rev1.pk, self.rev2.pk],
        })
        comp.refresh_from_db()
        self.assertEqual(comp.status, InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION)
        self.assertEqual(comp.investigation_chair, self.dg_acc)
        self.assertEqual(comp.committee_report_deadline, timezone.localdate() + timedelta(days=10))

        # 7) لجنة التحقيق ترفع تقريرها (مزيد فحص -> ينشئ تلقائياً زيارة مفاجئة غير معلنة!)
        c_dg = Client()
        c_dg.force_login(self.dg_acc)
        c_dg.post(reverse('grievances:complaint_submit_report', args=[comp.pk]), {
            'committee_recommendation': InstitutionComplaint.CommitteeRecommendation.FURTHER_INSPECTION_VISIT,
            'committee_findings_report': 'تبين وجود إخلال جسيم يستوجب زيارة مفاجئة وعرض السحب على المجلس.',
        })
        comp.refresh_from_db()
        self.assertEqual(comp.status, InstitutionComplaint.ComplaintStatus.COMMITTEE_REPORT_SUBMITTED)
        self.assertTrue(AccreditationVisitRecord.objects.filter(
            institution=self.uni,
            visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
            is_unannounced=True,
        ).exists())

        # 8) قرار المجلس بسحب الاعتماد -> تحديث السجل الوطني فوراً
        c_chair.post(reverse('grievances:complaint_council_decision', args=[comp.pk]), {
            'council_final_outcome': InstitutionComplaint.CouncilOutcome.REVOKE_ACCREDITATION,
            'council_decision_decree': 'قرار-سحب-شكوى-2026-01',
            'council_decision_notes': 'ثبوت الإخلال الجسيم بشروط الاعتماد.',
        })
        comp.refresh_from_db()
        self.cert.refresh_from_db()
        self.assertEqual(comp.status, InstitutionComplaint.ComplaintStatus.RESOLVED_REVOKED)
        self.assertEqual(self.cert.status, AccreditationCertificate.CertificateStatus.REVOKED)
        self.assertTrue(self.cert.is_revoked)

    def test_02_internal_qa_tools_decree_16_pilos_and_7col_plan(self):
        # عزل المؤسسة: جامعة أخرى تُمنع (403)
        c_other = Client()
        c_other.force_login(self.other_qa)
        self.assertEqual(c_other.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk])).status_code, 403)

        c_qa = Client()
        c_qa.force_login(self.uni_qa)

        # 1) تحديث مركز ضمان الجودة والوحدات الخمس (قرار 16/2020)
        c_qa.post(reverse('institutions:save_qa_center_profile', args=[self.uni.pk]), {
            'center_name': 'مركز التطوير الأكاديمي وضمان الجودة',
            'establishment_decree_number': 'قرار-16-2020-م',
            'director_name': 'أ.د. عميد الجودة',
            'unit_academic_accreditation_active': '1',
            'unit_training_development_active': '1',
            'unit_measurement_evaluation_active': '1',
            'unit_studies_research_active': '1',
            'unit_info_systems_db_active': '1',
        })
        prof = InstitutionQACenterProfile.objects.get(institution=self.uni)
        self.assertEqual(prof.active_units_count, 5)
        self.assertEqual(prof.compliance_percent, 100)

        # 2) إضافة ناتج تعلم مستهدف للبرنامج (PILO — ص41)
        c_qa.post(reverse('institutions:add_program_pilo', args=[self.uni.pk]), {
            'program_id': self.program.pk,
            'domain': ProgramLearningOutcome.OutcomeDomain.PROFESSIONAL,
            'code': 'P1',
            'statement': 'تصميم وتطوير أنظمة برمجية آمنة وفق المعايير الهندسية.',
            'teaching_strategies': 'مختبرات عملية ومشاريع تخرج',
            'assessment_methods': 'تقارير المشاريع والاختبارات العملية',
            'mapped_courses': 'SE301, SE402',
        })
        self.assertTrue(ProgramLearningOutcome.objects.filter(program=self.program, code='P1').exists())

        # 3) إضافة بند في جدول خطة التحسين الذاتية (7 أعمدة — ص51)
        c_qa.post(reverse('institutions:add_internal_improvement_item', args=[self.uni.pk]), {
            'program_id': self.program.pk,
            'standard_field': 'المعيار الرابع: البرنامج الأكاديمي',
            'weakness_point': 'غياب ربط مصفوفة المقررات بـ PILOs',
            'required_improvement': 'بناء مصفوفة ربط مكتملة واعتمادها بمجلس الكلية',
            'implementation_activities': 'ورشة عمل لأعضاء هيئة التدريس وتحديث التوصيفات',
            'performance_indicator': 'نسبة المقررات المربوطة 100%',
            'responsible_party': 'رئيس قسم هندسة البرمجيات ووحدة الجودة',
            'target_timeframe': 'الفصل الثاني 2026/2027',
        })
        self.assertEqual(InternalImprovementPlanItem.objects.filter(institution=self.uni).count(), 1)

        r = c_qa.get(reverse('institutions:internal_qa_hub', args=[self.uni.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'P1')
        self.assertContains(r, 'المعيار الرابع: البرنامج الأكاديمي')
