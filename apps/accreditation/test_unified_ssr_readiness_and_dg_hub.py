from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import Client, TestCase
from django.urls import reverse

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    EvidenceDocument,
    InitialReadinessCheck,
    SelfStudyEvidenceChecklistItem,
    SelfStudyIndicatorResponse,
    SelfStudyReport,
)
from apps.decisions.models import CouncilEvaluationDossier
from apps.institutions.models import College, Institution, OpeningRequest
from apps.site_visits.models import AccreditationVisitRecord
from apps.standards.models import (
    AccreditationTrackType,
    StandardCategory,
    StandardIndicator,
    StandardRequiredEvidence,
    StandardVersion,
)


class UnifiedSSRReadinessAndDGHubTests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name="جامعة الاختبار الوطنية",
            code="TEST-UNI-2026",
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate="أمانة العاصمة",
            president_name="أ.د. رئيس جامعة الاختبار",
        )
        self.college = College.objects.create(
            institution=self.inst,
            name="كلية الحاسوب الاختبارية",
        )
        self.qo = User.objects.create_user(
            username="test_qo_unified",
            password="TestPassword123!",
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.dg_acc = User.objects.create_user(
            username="test_dg_acc_unified",
            password="TestPassword123!",
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.chairman = User.objects.create_user(
            username="test_chairman_unified",
            password="TestPassword123!",
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        self.std_ver = StandardVersion.objects.create(
            title="معايير الاعتماد المؤسسي الاختبارية 2022",
            version_number="2022.T1",
            track=AccreditationTrackType.INSTITUTIONAL,
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.cat1 = StandardCategory.objects.create(
            version=self.std_ver,
            code="STD-1",
            title="التخطيط الاستراتيجي",
            weight_percentage=10,
            order=1,
        )
        self.ind1 = StandardIndicator.objects.create(
            category=self.cat1,
            code="1-1-1",
            title="تمتلك المؤسسة رؤية واضحة وطموحة",
            max_score=5,
            order=1,
        )
        self.ind2 = StandardIndicator.objects.create(
            category=self.cat1,
            code="2-1-1",
            title="تمتلك المؤسسة رسالة معتمدة ومعلنة",
            max_score=5,
            order=2,
        )
        self.rev1 = StandardRequiredEvidence.objects.create(
            category=self.cat1,
            code="EV-1",
            attachment_number=1,
            title="وثيقة الرؤية المعتمدة",
            order=1,
            is_active=True,
        )
        self.rev2 = StandardRequiredEvidence.objects.create(
            category=self.cat1,
            code="EV-2",
            attachment_number=2,
            title="محضر إقرار الرسالة بمجلس الجامعة",
            order=2,
            is_active=True,
        )

        self.app = AccreditationApplication.objects.create(
            application_number="CAQA-TEST-UNIFIED-001",
            institution=self.inst,
            college=self.college,
            applicant_user=self.qo,
            track=AccreditationTrackType.INSTITUTIONAL,
            standard_version=self.std_ver,
            academic_year="2026/2027",
            status=ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
        )
        self.client = Client()

    def test_phase2_unified_save_all_and_comprehensive_ssr_report(self):
        """المرحلة 1: حفظ استمارة التقييم الذاتي كاملة دفعة واحدة + عرض وتصدير ملف التقييم الذاتي الشامل."""
        self.client.force_login(self.qo)
        sample_pdf = SimpleUploadedFile("evidence1.pdf", b"%PDF-1.4 sample", content_type="application/pdf")
        sample_pdf2 = SimpleUploadedFile("req_ev1.pdf", b"%PDF-1.4 req sample", content_type="application/pdf")

        post_data = {
            'executive_summary': 'ملخص تنفيذي شامل تم حفظه دفعة واحدة.',
            'historical_background': 'نبذة تاريخية موثّقة عن الجامعة.',
            'internal_committee_names': 'لجنة التقييم الذاتي الموحّدة.',
            'methodology': 'منهجية التحقق والجمع الميداني.',
            'strengths_overview': 'كادر أكاديمي متميز.',
            'weaknesses_and_challenges': 'توسيع البحث العلمي.',
            # Preliminary Tables (Institutional)
            'owner_name': 'الجمهورية اليمنية',
            'owner_nationality': 'يمني',
            'establishment_year': '1970',
            'colleges_count': '6',
            'departments_count': '28',
            'president_full_name': 'أ.د. رئيس الجامعة الاختباري',
            'president_rank': 'أستاذ دكتور',
            'strategic_vision': 'الريادة الأكاديمية الوطنية',
            'strategic_mission': 'إعداد كوادر عالية الكفاءة',
            'team_rows_present': '1',
            'team_full_name': ['أ.د. عضو فريق أول', 'د. عضو فريق ثانٍ'],
            'team_qualification': ['دكتوراه', 'دكتوراه'],
            'team_specialization': ['جودة', 'حاسوب'],
            'team_role': ['رئيس الفريق', 'عضو'],
            'team_assigned_standards': ['1-4', '5-9'],
            # Indicators (Likert 1-5 + justification + inline file)
            f'ind_likert_{self.ind1.id}': '5',
            f'ind_justification_{self.ind1.id}': 'تمتلك المؤسسة رؤية معتمدة منشورة.',
            f'ind_strengths_{self.ind1.id}': 'تشاركية صياغة الرؤية.',
            f'ind_gaps_{self.ind1.id}': 'مراجعة دورية سنوية.',
            f'ind_corrective_{self.ind1.id}': 'تحديث الخطة 2027.',
            f'ind_ev_title_{self.ind1.id}': 'شاهد وثيقة الرؤية المباشر',
            f'ind_ev_file_{self.ind1.id}': sample_pdf,
            f'ind_likert_{self.ind2.id}': '4',
            f'ind_justification_{self.ind2.id}': 'رسالة المؤسسة معتمدة ومعلنة.',
            # Required Evidences Checklist
            f'req_avail_{self.rev1.id}': 'AVAILABLE',
            f'req_ref_{self.rev1.id}': 'مرفق رقم (1)',
            f'req_notes_{self.rev1.id}': 'متوفر في غرفة الأدلة',
            f'req_file_{self.rev1.id}': sample_pdf2,
            f'req_avail_{self.rev2.id}': 'AVAILABLE',
            f'req_ref_{self.rev2.id}': 'مرفق رقم (2)',
        }
        resp = self.client.post(reverse('accreditation:phase2_save_all', args=[self.app.pk]), post_data)
        self.assertEqual(resp.status_code, 302)

        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SELF_EVALUATION_IN_PROGRESS)
        ssr = SelfStudyReport.objects.get(application=self.app)
        self.assertIn('دفعة واحدة', ssr.executive_summary)
        self.assertEqual(len(ssr.preliminary_data['ssr_team_members']), 2)
        self.assertEqual(SelfStudyIndicatorResponse.objects.filter(report=ssr).count(), 2)
        self.assertEqual(EvidenceDocument.objects.filter(application=self.app).count(), 1)
        self.assertEqual(SelfStudyEvidenceChecklistItem.objects.filter(application=self.app, availability='AVAILABLE').count(), 2)

        # Verify Comprehensive SSR Report (A4 HTML + Word export)
        r_html = self.client.get(reverse('accreditation:self_study_report_view', args=[self.app.pk]))
        self.assertEqual(r_html.status_code, 200)
        html = r_html.content.decode('utf-8')
        self.assertIn('الريادة الأكاديمية الوطنية', html)
        self.assertIn('أ.د. عضو فريق أول', html)
        self.assertIn('وثيقة الرؤية المعتمدة', html)
        self.assertNotIn('إجراء الفحص المكتبي (سكرتارية الأمانة)', html)

        r_doc = self.client.get(reverse('accreditation:self_study_report_view', args=[self.app.pk]) + '?download=doc')
        self.assertEqual(r_doc.status_code, 200)
        self.assertIn('application/msword', r_doc['Content-Type'])

    def test_phase3_comprehensive_readiness_draft_finalize_and_report(self):
        """المرحلتان 2 و3: استمارة الفحص الأولي 2024م معياراً بمعيار (مسودة + اعتماد) + تقرير A4/Word."""
        SelfStudyReport.objects.create(application=self.app, executive_summary="SSR", is_locked=True)
        # الجامعة أقرت بتوفر الشاهدين
        SelfStudyEvidenceChecklistItem.objects.create(
            application=self.app, required_evidence=self.rev1, availability='AVAILABLE', attachment_ref='مرفق 1'
        )
        SelfStudyEvidenceChecklistItem.objects.create(
            application=self.app, required_evidence=self.rev2, availability='AVAILABLE', attachment_ref='مرفق 2'
        )
        self.app.status = ApplicationStatus.INITIAL_READINESS_CHECK
        self.app.save(update_fields=['status'])

        # رئيس المجلس يشكّل لجنة التحقق من الجاهزية (المرحلة ب — مفصولة عن مدير عام الاعتماد)
        ready_chair = User.objects.create_user(
            username='u_ready_chair', password='p', role=User.Roles.EXTERNAL_REVIEWER,
            first_name='أ.د. نعمان فيروز', is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.client.force_login(self.chairman)
        r_form_comm = self.client.post(
            reverse('accreditation:phase3_chairman_form_readiness_committee', args=[self.app.pk]),
            {'readiness_chair_user_id': str(ready_chair.pk)},
        )
        self.assertEqual(r_form_comm.status_code, 302)

        url = reverse('accreditation:phase3_readiness_workspace', args=[self.app.pk])

        # مدير عام الاعتماد: الاطلاع مسموح (200) ولكن الحفظ/الرفع محظور تماماً بـ 403 (فصل الصلاحيات)
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.get(url).status_code, 200)
        self.assertEqual(self.client.post(url, {'save_mode': 'DRAFT', 'report_summary': 'غير مصرح'}).status_code, 403)

        # رئيس لجنة التحقق المعيّن يفتح الاستمارة ويحفظ الكل دفعة واحدة
        self.client.force_login(ready_chair)
        self.assertEqual(self.client.get(url).status_code, 200)

        # 1) Save Draft All (with 1 claim-vs-verified gap on rev2!)
        draft_post = {
            'save_mode': 'DRAFT',
            'basic_university_name': self.inst.name,
            'basic_institution_type': 'جامعة حكومية',
            'basic_college_name': self.college.name,
            'basic_departments_count': '4',
            'basic_programs_count': '8',
            'basic_president_name': 'أ.د. رئيس الجامعة',
            'basic_president_cv_attached': '1',
            'readiness_visit_date': '2026-12-27',
            'ssr_progress_stage': '4',
            'committee_chair_name': 'أ.د. نعمان فيروز',
            'committee_member_1_name': 'د. عبدالعزيز المقدشي',
            'committee_member_2_name': 'د. حسين الحنش',
            'legal_legal_financial_governance': 'AVAILABLE',
            'legal_building_ownership': 'AVAILABLE',
            'legal_official_edu_ye_website': 'AVAILABLE',
            'found_FOUND-A': 'AVAILABLE',
            'found_FOUND-B': 'AVAILABLE',
            'found_FOUND-C': 'AVAILABLE',
            'found_FOUND-D': 'AVAILABLE',
            'found_FOUND-E': 'AVAILABLE',
            'found_FOUND-F': 'AVAILABLE',
            'ssr18_ssr_01_intro': 'AVAILABLE',
            f'chk_ind_status_{self.ind1.id}': 'AVAILABLE',
            f'chk_ind_note_{self.ind1.id}': 'مستوفٍ',
            f'chk_ind_status_{self.ind2.id}': 'PARTIALLY_AVAILABLE',
            f'chk_ev_status_{self.rev1.id}': 'AVAILABLE',
            f'chk_ev_status_{self.rev2.id}': 'NOT_AVAILABLE',
            f'chk_ev_note_{self.rev2.id}': 'المحضر غير موقّع',
            'result': 'READY',
            'report_summary': 'مسودة فحص أولي شاملة.',
        }
        r_draft = self.client.post(url, draft_post)
        self.assertEqual(r_draft.status_code, 302)
        chk = InitialReadinessCheck.objects.get(application=self.app, is_draft=True)
        self.assertEqual(chk.computed_readiness_summary['claim_gap_count'], 1)
        self.assertEqual(chk.computed_readiness_summary['checked_ind'], 2)
        self.assertEqual(chk.computed_readiness_summary['checked_ev'], 2)

        # 2) Finalize Official Report (fix rev2 -> AVAILABLE)
        final_post = dict(draft_post)
        final_post['save_mode'] = 'FINALIZE'
        final_post[f'chk_ev_status_{self.rev2.id}'] = 'AVAILABLE'
        final_post['report_summary'] = 'تقرير فحص أولي نهائي معتمد ومطابق لنموذج 2024م.'
        r_final = self.client.post(url, final_post)
        self.assertEqual(r_final.status_code, 302)
        chk.refresh_from_db()
        self.assertFalse(chk.is_draft)
        self.assertEqual(chk.computed_readiness_summary['claim_gap_count'], 0)
        self.assertTrue(AccreditationVisitRecord.objects.filter(application=self.app).exists())

        # 3) Verify Official Printable A4 & Word Report
        rep_url = reverse('accreditation:phase3_readiness_report_document', args=[self.app.pk, chk.pk])
        r_rep = self.client.get(rep_url)
        self.assertEqual(r_rep.status_code, 200)
        rep_html = r_rep.content.decode('utf-8')
        self.assertIn('أ.د. نعمان فيروز', rep_html)
        self.assertIn('وثيقة الرؤية المعتمدة', rep_html)
        r_word = self.client.get(rep_url + '?download=doc')
        self.assertEqual(r_word.status_code, 200)
        self.assertIn('application/msword', r_word['Content-Type'])

    def test_phase4_rebuilt_dg_hub_send_to_chairman_and_legacy_redirects(self):
        """المرحلة 4: بوابة مدير عام الاعتماد الجديدة (6 أقسام) + إرسال الملفات لرئيس المجلس + حماية الصلاحيات."""
        # RBAC check: QO gets 403
        self.client.force_login(self.qo)
        self.assertEqual(self.client.get(reverse('accreditation:dg_accreditation_hub')).status_code, 403)

        # Prepare ready-to-send dossier & opening request
        self.app.status = ApplicationStatus.FINAL_REPORT_READY
        self.app.save(update_fields=['status'])
        opening = OpeningRequest.objects.create(
            request_number="EST-TEST-2026-009",
            institution=self.inst,
            target_college=self.college,
            proposed_name="بكالوريوس هندسة البيانات الاختباري",
            stage=OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW,
            field_readiness_report="التقييم الميداني 88% بدون فيتو.",
        )

        self.client.force_login(self.dg_acc)
        for sec in range(1, 7):
            r = self.client.get(reverse('accreditation:dg_accreditation_hub') + f'?section={sec}')
            self.assertEqual(r.status_code, 200, f"DG Hub section {sec} failed!")

        sec1_html = self.client.get(reverse('accreditation:dg_accreditation_hub') + '?section=1').content.decode('utf-8')
        self.assertIn(self.app.application_number, sec1_html)
        self.assertIn(opening.request_number, sec1_html)

        # Quick-send Dossier to Chairman
        r_dos = self.client.post(reverse('accreditation:dg_hub_send_to_chairman', args=['dossier', self.app.pk]))
        self.assertEqual(r_dos.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.COMPREHENSIVE_DOSSIER_READY)
        self.assertTrue(
            CouncilEvaluationDossier.objects.filter(
                application=self.app, status=CouncilEvaluationDossier.DossierStatus.SENT_TO_CHAIRMAN
            ).exists()
        )

        # Quick-send Opening to Chairman
        r_op = self.client.post(reverse('accreditation:dg_hub_send_to_chairman', args=['opening', opening.pk]))
        self.assertEqual(r_op.status_code, 302)
        opening.refresh_from_db()
        self.assertEqual(opening.stage, OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION)

        # Legacy route redirects cleanly
        r_leg = self.client.get(reverse('accreditation:dg_refer_to_evaluation', args=[self.app.pk]))
        self.assertEqual(r_leg.status_code, 302)
        self.assertIn(f'/accreditation/{self.app.pk}/phase3/', r_leg['Location'])

    def test_phase4_and_phase5_unified_save_all_for_external_panel(self):
        """المرحلتان 4 و5: الحفظ الجامع للكل (المعايير والمؤشرات والشواهد والخلاصات + أعمال الزيارة الميدانية) وحماية الصلاحيات و COI."""
        from decimal import Decimal
        from datetime import date, timedelta
        from apps.accreditation.models import (
            ConflictOfInterestDeclaration,
            IndicatorEvaluationScore,
            ReviewTeam,
            ReviewTeamMember,
            StandardCategoryEvaluationSummary,
        )
        from apps.site_visits.models import (
            FacilityInspection,
            SiteVisitSchedule,
            StakeholderInterview,
        )

        chair = User.objects.create_user(
            username="test_panel_chair_u45",
            password="TestPassword123!",
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        member = User.objects.create_user(
            username="test_panel_member_u45",
            password="TestPassword123!",
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
        )

        self.app.status = ApplicationStatus.TECHNICAL_DESK_REVIEW
        self.app.save(update_fields=['status'])

        team = ReviewTeam.objects.create(
            application=self.app,
            chairperson=chair,
            formation_date=date.today(),
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(team=team, user=chair, conflict_of_interest_signed=True)
        ReviewTeamMember.objects.create(team=team, user=member, conflict_of_interest_signed=True)
        ConflictOfInterestDeclaration.objects.create(
            application=self.app, reviewer=chair, is_conflict_acknowledged=False
        )
        ConflictOfInterestDeclaration.objects.create(
            application=self.app, reviewer=member, is_conflict_acknowledged=False
        )

        save_all_p4_url = reverse('accreditation:phase4_save_all_evaluations', args=[self.app.pk])
        save_all_p5_url = reverse('accreditation:phase5_save_all_site_visit', args=[self.app.pk])
        console_url = reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk])

        # 1) Security: Non-panel users (QO & DG) MUST get 403 on Save-All endpoints
        self.client.force_login(self.qo)
        self.assertEqual(self.client.post(save_all_p4_url, {}).status_code, 403)
        self.assertEqual(self.client.post(save_all_p5_url, {}).status_code, 403)
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(save_all_p4_url, {}).status_code, 403)

        # 2) Phase 4 Console renders unified master form & Save-All button for clean panel member
        self.client.force_login(member)
        r_get = self.client.get(console_url)
        self.assertEqual(r_get.status_code, 200)
        html = r_get.content.decode('utf-8')
        self.assertIn('id="phase4UnifiedPanelForm"', html)
        self.assertIn('حفظ الكل دفعة واحدة', html)

        # 3) Phase 4 Unified Save-All atomically saves indicators + 4 tools + reference evidences + category summary
        r_p4 = self.client.post(save_all_p4_url, {
            f'ind_score_{self.ind1.id}': '4.5',
            f'ind_attach_{self.ind1.id}': 'EV-01',
            f'ind_src_doc_{self.ind1.id}': '1',
            f'ind_src_obs_{self.ind1.id}': '1',
            f'ind_notes_{self.ind1.id}': 'تطابق تام مع وثيقة الرؤية',
            f'ind_score_{self.ind2.id}': '4.0',
            f'ind_attach_{self.ind2.id}': 'EV-02',
            f'ind_src_doc_{self.ind2.id}': '1',
            f'ind_src_indv_{self.ind2.id}': '1',
            f'ind_src_grp_{self.ind2.id}': '1',
            f'ind_notes_{self.ind2.id}': 'تمت مطابقة محضر مجلس الجامعة',
            f'ev_match_{self.rev1.id}': SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED,
            f'ev_notes_{self.rev1.id}': 'مطابق رسمياً',
            f'ev_match_{self.rev2.id}': SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED,
            f'ev_notes_{self.rev2.id}': 'مطابق وموقّع',
            f'cat_judgment_{self.cat1.id}': StandardCategoryEvaluationSummary.VerbalJudgment.MET,
            f'cat_strengths_{self.cat1.id}': 'رؤية ورسالة واضحة ومعتمدة.',
            f'cat_weaknesses_{self.cat1.id}': 'مراجعة دورية سنوية.',
            f'cat_improve_{self.cat1.id}': 'ربط الأهداف بمؤشرات أداء كمية.',
        })
        self.assertEqual(r_p4.status_code, 302)
        s1 = IndicatorEvaluationScore.objects.get(application=self.app, indicator=self.ind1, evaluator=member)
        s2 = IndicatorEvaluationScore.objects.get(application=self.app, indicator=self.ind2, evaluator=member)
        self.assertEqual(s1.awarded_score, Decimal('4.50'))
        self.assertTrue(s1.source_document_review and s1.source_observation)
        self.assertEqual(s2.awarded_score, Decimal('4.00'))
        self.assertTrue(s2.source_individual_interview and s2.source_group_interview)
        self.assertEqual(
            SelfStudyEvidenceChecklistItem.objects.filter(
                application=self.app,
                reviewer_match=SelfStudyEvidenceChecklistItem.ReviewerMatchStatus.MATCHED,
            ).count(),
            2,
        )
        cat_sum = StandardCategoryEvaluationSummary.objects.get(application=self.app, category=self.cat1)
        self.assertEqual(cat_sum.verbal_judgment, StandardCategoryEvaluationSummary.VerbalJudgment.MET)
        self.assertIn('رؤية ورسالة', cat_sum.strengths)

        # 4) Phase 5 Site Visit Unified Save-All (multiple facilities + interviews + chair complete)
        self.app.status = ApplicationStatus.SITE_VISIT_SCHEDULED
        self.app.installment_2_cleared = True
        self.app.save(update_fields=['status', 'installment_2_cleared'])
        visit = SiteVisitSchedule.objects.create(
            application=self.app,
            plan_title='خطة الزيارة الميدانية الاختبارية',
            start_date=date.today(),
            end_date=date.today() + timedelta(days=2),
            visit_location='جامعة الاختبار الوطنية',
            agenda_details='معاينة المعامل والمقابلات واللقاء الختامي.',
            status=SiteVisitSchedule.VisitStatus.SCHEDULED,
        )

        # Non-chair member cannot trigger save_and_complete (403)
        r_forbid = self.client.post(save_all_p5_url, {
            'action_type': 'save_and_complete',
            'final_exit_meeting_notes': 'محاولة غير مصرح بها',
        })
        self.assertEqual(r_forbid.status_code, 403)

        # Panel member saves 2 facilities + 2 interviews in ONE Save-All POST
        r_sv_mem = self.client.post(save_all_p5_url, {
            'action_type': 'save_all',
            'facility_category[]': [FacilityInspection.FacilityCategory.LABS, FacilityInspection.FacilityCategory.LIBRARY],
            'facility_name[]': ['معمل الذكاء الاصطناعي', 'المكتبة المركزية'],
            'capacity_students[]': ['40', '120'],
            'adequacy_rating[]': [FacilityInspection.AdequacyLevel.EXCELLENT, FacilityInspection.AdequacyLevel.ADEQUATE],
            'detailed_observations[]': ['تجهيزات حديثة وممتازة', 'مصادر رقمية وورقية حديثة'],
            'target_group[]': [StakeholderInterview.StakeholderGroup.CURRENT_STUDENTS, StakeholderInterview.StakeholderGroup.ALUMNI],
            'attendees_count[]': ['25', '15'],
            'key_findings[]': ['رضا طلابي مرتفع عن التدريب العملي', 'توافق الخريجين مع سوق العمل'],
        })
        self.assertEqual(r_sv_mem.status_code, 302)
        self.assertEqual(FacilityInspection.objects.filter(visit=visit).count(), 2)
        self.assertEqual(StakeholderInterview.objects.filter(visit=visit).count(), 2)

        # Panel Chair saves exit meeting notes & completes visit in ONE click!
        self.client.force_login(chair)
        r_get_ch = self.client.get(console_url)
        self.assertIn('id="phase5UnifiedSiteVisitForm"', r_get_ch.content.decode('utf-8'))
        r_sv_done = self.client.post(save_all_p5_url, {
            'action_type': 'save_and_complete',
            'facility_category[]': [FacilityInspection.FacilityCategory.CLASSROOMS],
            'facility_name[]': ['القاعات الدراسية الذكية'],
            'capacity_students[]': ['60'],
            'adequacy_rating[]': [FacilityInspection.AdequacyLevel.EXCELLENT],
            'detailed_observations[]': ['قاعات مجهزة بأحدث وسائل العرض'],
            'final_exit_meeting_notes': 'محضر اللقاء الختامي الشفوي المعتمد مع قيادة الجامعة.',
        })
        self.assertEqual(r_sv_done.status_code, 302)
        visit.refresh_from_db()
        self.app.refresh_from_db()
        self.assertEqual(FacilityInspection.objects.filter(visit=visit).count(), 3)
        self.assertEqual(visit.status, SiteVisitSchedule.VisitStatus.COMPLETED)
        self.assertEqual(self.app.status, ApplicationStatus.SITE_VISIT_COMPLETED)
        self.assertIn('محضر اللقاء الختامي', visit.final_exit_meeting_notes)
