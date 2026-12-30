"""
اختبارات شاملة لإعادة تنظيم وتطوير لوحات التحكم وصلاحيات مستهدفي النظام (2024–2026)
====================================================================================
يتحقق من:
  1. عمل جميع الأقسام في كافة لوحات التحكم التسع (رئيس المجلس، عضو المجلس، موظفو الأمانة الـ 6، رئيس وعضو فريق التقييم الخارجي).
  2. ظهور كافة العمليات المطوّرة حديثاً في أماكنها النظامية فقط:
     - نظام الشكاوى الرسمي ضد المؤسسات المعتمدة (دليل أبريل 2022 ص64–65).
     - لجان المراجعة الفنية للتقارير النهائية والمحضر المشترك (ص61–62).
     - سجل الزيارات الـ 7 الرسمية والزيارات المفاجئة (ص66–68).
     - طابور إعادة التحقق بعد 6 أشهر (نموذج 2024م) + نافذة اعتراض الجامعة (7 أيام — ص59).
     - روابط طباعة وتحميل اتفاقية التقييم والاعتماد الرسمية (A4 / Word).
     - رصد مراكز ضمان الجودة الداخلية (قرار 16/2020 + PILOs + خطة 7 أعمدة) للمدير العام للجودة وفريق التقييم الخارجي.
  3. إزالة/قفل الصلاحيات غير المصرح بها:
     - منع مدير عام الشؤون المالية من إنشاء/تعديل لوائح الرسوم يدوياً (403) وحصرها برئيس المجلس/مدير النظام.
     - تحويل مسار /accreditation/dg-evaluation-hub/ التراثي إلى بوابة مدير عام الاعتماد الموحّدة.
     - عزل الصلاحيات الصارم (403) بين جميع الأدوار، وفصل صلاحيات رئيس الفريق عن عضو الفريق.
"""
from datetime import timedelta
from django.test import TestCase, Client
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
from apps.accreditation.models import (
    AccreditationApplication,
    AccreditationAgreement,
    ApplicationStatus,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    InitialReadinessCheck,
    ReviewTeam,
    ReviewTeamMember,
    TechnicalReportReviewCommittee,
)
from apps.grievances.models import InstitutionComplaint
from apps.site_visits.models import AccreditationVisitRecord


class DashboardsRBACAndFeatures2024Tests(TestCase):
    @classmethod
    def setUpTestData(cls):
        cls.inst = Institution.objects.create(
            name='جامعة صنعاء الاختبارية',
            code='SU-DASH-2026',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            decree_number='DEC-1970-01',
        )
        cls.college = College.objects.create(
            institution=cls.inst,
            name='كلية الهندسة',
        )
        cls.program = AcademicProgram.objects.create(
            college=cls.college,
            name='هندسة البرمجيات',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )

        # Internal QA Center (Decree 16/2020 + PILOs + 7-col plan)
        InstitutionQACenterProfile.objects.create(
            institution=cls.inst,
            establishment_decree_number='DEC-QA-16-2020',
            director_name='أ.د. مدير الجودة',
            unit_academic_accreditation_active=True,
            unit_training_development_active=True,
            unit_measurement_evaluation_active=True,
            unit_studies_research_active=True,
            unit_info_systems_db_active=True,
        )
        ProgramLearningOutcome.objects.create(
            program=cls.program,
            code='A1',
            domain=ProgramLearningOutcome.OutcomeDomain.KNOWLEDGE,
            statement='إتقان أساسيات هندسة البرمجيات',
            teaching_strategies='محاضرات ومختبرات',
            assessment_methods='اختبارات ومشاريع',
        )
        InternalImprovementPlanItem.objects.create(
            institution=cls.inst,
            program=cls.program,
            standard_field='المعيار السادس: المرافق والتجهيزات',
            weakness_point='تحديث مختبرات البرمجة',
            required_improvement='توريد 30 حاسوباً حديثاً',
            implementation_activities='طرح مناقصة وتجهيز المختبر',
            performance_indicator='تجهيز 100% من المختبرات',
            responsible_party='عمادة الكلية',
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=90),
            required_resources='ميزانية التجهيز',
        )

        def _mk(username, role, inst=None):
            return User.objects.create_user(
                username=username,
                password='password123',
                role=role,
                institution=inst,
                is_active=True,
                approval_status=User.ApprovalStatus.APPROVED,
            )

        cls.chairman = _mk('test_chair', User.Roles.COUNCIL_CHAIRMAN)
        cls.board_member = _mk('test_bm', User.Roles.BOARD_MEMBER)
        cls.dg_acc = _mk('test_dg_acc', User.Roles.DG_ACCREDITATION)
        cls.dg_fin = _mk('test_dg_fin', User.Roles.DG_FINANCE_ADMIN)
        cls.secgen = _mk('test_secgen', User.Roles.COUNCIL_SECRETARY_GENERAL)
        cls.secretary = _mk('test_sec', User.Roles.COUNCIL_SECRETARY)
        cls.dg_quality = _mk('test_dg_q', User.Roles.DG_QUALITY)
        cls.legal_dir = _mk('test_legal', User.Roles.LEGAL_DIRECTOR)
        cls.rev_chair = _mk('test_rev_chair', User.Roles.EXTERNAL_REVIEWER)
        cls.rev_member = _mk('test_rev_member', User.Roles.EXTERNAL_REVIEWER)
        cls.uni_officer = _mk('test_uni_qa', User.Roles.INSTITUTION_OFFICER, inst=cls.inst)
        cls.grievance_ext = _mk('test_grv_ext', User.Roles.GRIEVANCE_COMMITTEE_MEMBER)

        # Accreditation Application + Agreement + Readiness 6M + Panel Objection + ReviewTeam + TechReviewCommittee
        cls.app = AccreditationApplication.objects.create(
            application_number='CAQA-INST-2026-9901',
            institution=cls.inst,
            applicant_user=cls.uni_officer,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2026/2027',
            status=ApplicationStatus.FINAL_REPORT_READY,
            is_renewal=True,
            installment_1_cleared=True,
            installment_2_cleared=True,
        )
        cls.agreement = AccreditationAgreement.objects.create(
            application=cls.app,
            agreement_number='CAQA-AGR-2026-9901',
            agreement_text='نص الاتفاقية الرسمي',
            status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
            prepared_by=cls.dg_acc,
            duration_months=6,
            expires_at=timezone.localdate() + timedelta(days=20),
        )
        cls.readiness_6m = InitialReadinessCheck.objects.create(
            application=cls.app,
            checked_by=cls.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.DEFER_6M_REVERIFY,
            report_summary='تأجيل 6 أشهر للزيارة الثانية للتحقق',
            reverify_until_date=timezone.localdate() + timedelta(days=180),
        )
        cls.proposal = ExternalPanelProposal.objects.create(
            application=cls.app,
            proposal_number='PROP-2026-9901',
            proposed_by=cls.dg_acc,
            status=ExternalPanelProposal.ProposalStatus.APPROVED,
            university_response_status=ExternalPanelProposal.UniversityResponseStatus.OBJECTED,
            university_objection_deadline=timezone.localdate() + timedelta(days=7),
            university_objection_reason='تضارب مصالح مسبّب',
        )
        ExternalPanelProposalMember.objects.create(
            proposal=cls.proposal,
            user=cls.rev_chair,
            is_chair=True,
            status=ExternalPanelProposalMember.MemberStatus.APPROVED,
        )
        ExternalPanelProposalMember.objects.create(
            proposal=cls.proposal,
            user=cls.rev_member,
            is_chair=False,
            status=ExternalPanelProposalMember.MemberStatus.APPROVED,
        )

        cls.team = ReviewTeam.objects.create(
            application=cls.app,
            decree_number='CAQA-TEAM-2026-9901',
            formation_date=timezone.localdate(),
            chairperson=cls.rev_chair,
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(
            team=cls.team,
            user=cls.rev_chair,
            role_in_team=ReviewTeamMember.PanelRole.CHAIRPERSON,
            conflict_of_interest_signed=True,
        )
        ReviewTeamMember.objects.create(
            team=cls.team,
            user=cls.rev_member,
            role_in_team=ReviewTeamMember.PanelRole.QUALITY_EXPERT,
            conflict_of_interest_signed=True,
        )

        cls.tech_review = TechnicalReportReviewCommittee.objects.create(
            application=cls.app,
            chair_member=cls.board_member,
            formed_by=cls.chairman,
            status=TechnicalReportReviewCommittee.ReviewStatus.FORMED,
        )
        cls.tech_review.committee_members.add(cls.board_member)

        # Official Complaint (pp. 64-65)
        cls.complaint = InstitutionComplaint.objects.create(
            complaint_number='COMP-2026-9901',
            institution=cls.inst,
            program=cls.program,
            complainant_full_name='د. أحمد الشاكي',
            complainant_contact_phone='777123456',
            keep_complainant_confidential=True,
            subject='شكوى حول نقص معامل التدريب العملي',
            description='تفاصيل الشكوى الموثقة بالشواهد.',
            evidence_summary='محضر وصور ميدانية موثقة.',
            status=InstitutionComplaint.ComplaintStatus.UNDER_INVESTIGATION,
            investigation_chair=cls.dg_acc,
            investigation_legal_member=cls.legal_dir,
            committee_report_deadline=timezone.localdate() + timedelta(days=10),
            council_decision_deadline=timezone.localdate() + timedelta(days=60),
        )
        cls.complaint.investigation_reviewers.add(cls.rev_chair, cls.rev_member)

        # Official 7-Type Visit (pp. 66-68)
        cls.official_visit = AccreditationVisitRecord.objects.create(
            visit_code='VIS-SURP-2026-9901',
            institution=cls.inst,
            application=cls.app,
            visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
            is_unannounced=True,
            planned_duration_days=2,
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=2),
            objectives_and_scope='تحقق ميداني مفاجئ من المعامل',
            ordered_by=cls.chairman,
        )
        cls.official_visit.assigned_visitors.add(cls.rev_chair, cls.rev_member)

    def setUp(self):
        self.client = Client()

    def test_chairman_and_board_member_hubs_all_sections_and_new_features(self):
        self.client.force_login(self.chairman)
        for sec in range(1, 7):
            r = self.client.get(f'/decisions/chairman-hub/?section={sec}')
            self.assertEqual(r.status_code, 200, f'chairman sec {sec} failed')
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(self.agreement.agreement_number, body)
                self.assertIn(f'/accreditation/{self.app.pk}/phase1/agreement/document/', body)
            elif sec == 2:
                self.assertIn('لجان المراجعة الفنية لتقارير المراجعة الخارجية', body)
                self.assertIn(self.app.application_number, body)
            elif sec == 4:
                self.assertIn(self.complaint.complaint_number, body)
                self.assertIn('شاكي سري', body)
            elif sec == 5:
                self.assertIn(self.official_visit.visit_code, body)

        self.client.force_login(self.board_member)
        for sec in range(1, 5):
            r = self.client.get(f'/decisions/board-member-hub/?section={sec}')
            self.assertEqual(r.status_code, 200, f'board_member sec {sec} failed')
            if sec == 3:
                body = r.content.decode('utf-8')
                self.assertIn('تكليفاتي في لجان المراجعة الفنية', body)
                self.assertIn(self.app.application_number, body)

    def test_six_secretariat_hubs_all_sections_and_new_features(self):
        # 1. DG Accreditation (5 sections)
        self.client.force_login(self.dg_acc)
        for sec in range(1, 6):
            r = self.client.get(f'/accreditation/dg-accreditation-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(f'/accreditation/{self.app.pk}/phase1/agreement/document/', body)
            elif sec == 2:
                self.assertIn('طابور إعادة التحقق', body)
                self.assertIn(self.proposal.proposal_number, body)
                self.assertIn(self.official_visit.visit_code, body)
            elif sec == 4:
                self.assertIn(self.complaint.complaint_number, body)

        # 2. DG Finance (4 sections — strictly read-only national fee schedules)
        self.client.force_login(self.dg_fin)
        for sec in range(1, 5):
            r = self.client.get(f'/accreditation/dg-finance-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 3:
                self.assertNotIn('إضافة رسم لائحي جديد', body)
        # DG Finance MUST be forbidden from creating fee schedules manually
        r_forbid = self.client.post('/accreditation/dg-finance-hub/fee-schedule/create/', {
            'service_name': 'رسم يدوي ممنوع',
            'amount_yer': '999999',
        })
        self.assertEqual(r_forbid.status_code, 403)
        # Chairman CAN create national fee schedule
        self.client.force_login(self.chairman)
        r_allow = self.client.post('/accreditation/dg-finance-hub/fee-schedule/create/', {
            'service_name': 'رسم وطني معتمد من المجلس',
            'track': AccreditationTrackType.INSTITUTIONAL,
            'amount_yer': '150000',
        })
        self.assertEqual(r_allow.status_code, 302)

        # 3. Secretary General (4 sections)
        self.client.force_login(self.secgen)
        for sec in range(1, 5):
            r = self.client.get(f'/accreditation/secgen-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 2:
                self.assertIn(self.complaint.complaint_number, body)
            elif sec == 3:
                self.assertIn(self.agreement.agreement_number, body)
                self.assertIn(self.official_visit.visit_code, body)

        # 4. Administrative Secretariat (10 sections — no legacy cost buttons)
        self.client.force_login(self.secretary)
        for sec in range(1, 11):
            r = self.client.get(f'/accreditation/secretariat-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(f'/accreditation/{self.app.pk}/phase1/agreement/document/', body)
            elif sec == 3:
                self.assertIn(self.official_visit.visit_code, body)
            elif sec == 6:
                self.assertIn(self.complaint.complaint_number, body)
            elif sec == 8:
                self.assertNotIn('إرسال للمالية لتحديد التكلفة', body)

        # 5. DG Quality (5 sections — Internal QA centers monitoring)
        self.client.force_login(self.dg_quality)
        for sec in range(1, 6):
            r = self.client.get(f'/accreditation/dg-quality-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            if sec == 2:
                body = r.content.decode('utf-8')
                self.assertIn(self.inst.name, body)
                self.assertIn(f'/institutions/{self.inst.pk}/internal-qa/', body)

        # 6. Legal Director (4 sections — Complaints + Agreements legal review)
        self.client.force_login(self.legal_dir)
        for sec in range(1, 5):
            r = self.client.get(f'/accreditation/legal-hub/?section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(self.complaint.complaint_number, body)
            elif sec == 2:
                self.assertIn(self.agreement.agreement_number, body)

    def test_external_reviewer_chair_vs_member_separation_and_new_features(self):
        # Chair (4 sections)
        self.client.force_login(self.rev_chair)
        for sec in range(1, 5):
            r = self.client.get(f'/accreditation/reviewer-hub/?mode=chair&section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(self.complaint.complaint_number, body)
            elif sec == 2:
                self.assertIn(f'/institutions/{self.inst.pk}/internal-qa/', body)
            elif sec == 3:
                self.assertIn(self.official_visit.visit_code, body)
            elif sec == 4:
                self.assertIn('لجنة المراجعة الفنية للتقرير النهائي والمحضر المشترك', body)

        # Member (strictly 3 sections — NEVER sees Chair Section 4)
        self.client.force_login(self.rev_member)
        for sec in range(1, 4):
            r = self.client.get(f'/accreditation/reviewer-hub/?mode=member&section={sec}')
            self.assertEqual(r.status_code, 200)
            body = r.content.decode('utf-8')
            if sec == 1:
                self.assertIn(self.complaint.complaint_number, body)
            elif sec == 2:
                self.assertIn(f'/institutions/{self.inst.pk}/internal-qa/', body)
            elif sec == 3:
                self.assertIn(self.official_visit.visit_code, body)
                self.assertNotIn('إصدار وإرسال التقرير النهائي', body)

        # Requesting section=4 as member falls back to section 1 (no Chair section 4 leak!)
        r_m4 = self.client.get('/accreditation/reviewer-hub/?mode=member&section=4')
        self.assertEqual(r_m4.status_code, 200)
        self.assertNotIn('القسم الرابع (حصري لرئيس الفريق)', r_m4.content.decode('utf-8'))

    def test_obsolete_dg_evaluation_redirect_and_strict_rbac_403_isolation(self):
        # Obsolete dg-evaluation-hub redirects cleanly to dg-accreditation-hub
        self.client.force_login(self.dg_acc)
        r_old = self.client.get('/accreditation/dg-evaluation-hub/')
        self.assertEqual(r_old.status_code, 302)
        self.assertIn('/accreditation/dg-accreditation-hub/', r_old['Location'])

        # Grievance external member & University QA officer blocked (403) from ALL 9 internal hubs
        all_hub_urls = [
            '/decisions/chairman-hub/',
            '/decisions/board-member-hub/',
            '/accreditation/dg-accreditation-hub/',
            '/accreditation/dg-finance-hub/',
            '/accreditation/secgen-hub/',
            '/accreditation/secretariat-hub/',
            '/accreditation/dg-quality-hub/',
            '/accreditation/legal-hub/',
            '/accreditation/reviewer-hub/',
        ]
        for outsider in [self.uni_officer, self.grievance_ext]:
            self.client.force_login(outsider)
            for url in all_hub_urls:
                self.assertEqual(
                    self.client.get(url).status_code,
                    403,
                    f'{outsider.role} must receive 403 on {url}',
                )
