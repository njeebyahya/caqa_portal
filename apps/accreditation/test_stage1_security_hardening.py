"""
Stage 1 Security & Legacy-Path Hardening Tests (2022 Guide أ–خ)
===============================================================
Verifies all Stage 1 fixes:
  1. Legacy Secretariat Hub write routes return 403 on rebuilt 2022 Guide apps.
  2. Legacy Final Report & DG Evaluation Hub write routes return 403 on rebuilt apps.
  3. dg_hub_send_to_chairman & phase6_dg_compile_dossier cannot bypass Stage (ح)
     TECH_REVIEW_AND_UNI_REPLY_PENDING or incomplete TechnicalReportReviewCommittee.
  4. phase4_save_* and phase5_save_all_site_visit return 403 on locked statuses.
  5. Stage (ت) PreliminaryDeskReviewTeam member can view SSR/evidences in application_detail
     (while COI-conflicted Technical Support members remain blocked).
"""
from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.institutions.models import Institution, College, AcademicProgram
from apps.standards.models import (
    StandardVersion,
    StandardCategory,
    StandardIndicator,
    AccreditationTrackType,
)
from apps.site_visits.models import SiteVisitSchedule
from apps.decisions.models import CouncilEvaluationDossier
from .models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    PreliminaryDeskReviewTeam,
    ReviewTeam,
    ReviewTeamMember,
    ConflictOfInterestDeclaration,
    FinalExternalEvaluationReport,
    TechnicalReportReviewCommittee,
    TechnicalSupportEngagement,
)


class Stage1SecurityHardeningTests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name="جامعة اختبار الأمن 2026",
            code="SEC-UNI-2026",
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(institution=self.inst, name="كلية الحاسوب الأمنية")
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name="بكالوريوس الأمن السيبراني",
            degree_level="BACHELOR",
        )
        self.std_ver = StandardVersion.objects.create(
            title="معايير برامجي اختبار أمني",
            version_number="2021.SEC",
            track=AccreditationTrackType.PROGRAMMATIC,
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.cat = StandardCategory.objects.create(
            version=self.std_ver, code="S1", title="المعيار 1", weight_percentage=100, order=1
        )
        self.ind = StandardIndicator.objects.create(
            category=self.cat, code="S1.1", title="مؤشر 1", max_score=10, order=1
        )

        self.chairman = User.objects.create_user(
            username="sec_chairman", password="p", role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.dg_acc = User.objects.create_user(
            username="sec_dg_acc", password="p", role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.secretary = User.objects.create_user(
            username="sec_secretary", password="p", role=User.Roles.COUNCIL_SECRETARY,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.board_member = User.objects.create_user(
            username="sec_bm1", password="p", role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        self.rev_chair = User.objects.create_user(
            username="sec_rev_chair", password="p", role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_certified_evaluator=True,
        )
        self.rev_prelim = User.objects.create_user(
            username="sec_rev_prelim", password="p", role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_certified_evaluator=True,
        )
        self.rev_ts_conflict = User.objects.create_user(
            username="sec_rev_conflict", password="p", role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_certified_evaluator=True,
        )
        self.qo = User.objects.create_user(
            username="sec_qo", password="p", role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst, approval_status=User.ApprovalStatus.APPROVED,
        )

        self.app = AccreditationApplication.objects.create(
            application_number="CAQA-SEC-2026-0001",
            institution=self.inst,
            college=self.college,
            program=self.program,
            applicant_user=self.qo,
            standard_version=self.std_ver,
            track=AccreditationTrackType.PROGRAMMATIC,
            status=ApplicationStatus.TECHNICAL_DESK_REVIEW,
            current_stage=StageChoices.STAGE_3,
        )
        self.ssr = SelfStudyReport.objects.create(
            application=self.app,
            executive_summary="ملخص سري للتقييم الذاتي",
            internal_committee_names="لجنة الجودة",
        )
        self.prelim_team = PreliminaryDeskReviewTeam.objects.create(
            application=self.app,
            formed_by=self.chairman,
            chair_user=self.rev_prelim,
            council_coordinator=self.chairman,
            preliminary_due_date=timezone.localdate() + timedelta(days=30),
        )
        self.prelim_team.members.add(self.rev_ts_conflict)

        # COI conflict for rev_ts_conflict via TechnicalSupportEngagement
        TechnicalSupportEngagement.objects.create(
            application=self.app,
            engagement_number="TS-SEC-001",
            requested_by=self.qo,
            team_chair=self.rev_ts_conflict,
            status=TechnicalSupportEngagement.EngagementStatus.COMPLETED,
        )

    def test_01_stage_t_prelim_member_can_view_detail_and_ts_conflict_is_blocked(self):
        # Clean Stage (ت) chair sees SSR inside application_detail
        self.client.force_login(self.rev_prelim)
        resp = self.client.get(reverse('accreditation:application_detail', args=[self.app.pk]))
        self.assertEqual(resp.status_code, 200)
        self.assertTrue(resp.context['reviewer_can_view_dossier'])
        self.assertIsNotNone(resp.context['ssr'])

        # Technical Support conflicted reviewer is blocked from SSR even if listed on prelim team
        self.client.force_login(self.rev_ts_conflict)
        resp_c = self.client.get(reverse('accreditation:application_detail', args=[self.app.pk]))
        self.assertEqual(resp_c.status_code, 200)
        self.assertFalse(resp_c.context['reviewer_can_view_dossier'])
        self.assertIsNone(resp_c.context['ssr'])

    def test_02_legacy_secretariat_and_final_report_and_dg_eval_routes_blocked_with_403(self):
        # 1. Secretariat legacy write routes return 403 for rebuilt apps
        self.client.force_login(self.secretary)
        sec_urls = [
            reverse('accreditation:sec1_reject_app', args=[self.app.pk]),
            reverse('accreditation:sec1_send_dg_acc', args=[self.app.pk]),
            reverse('accreditation:sec2_refer_desk', args=[self.app.pk]),
            reverse('accreditation:sec4_send_ssr_dg_acc', args=[self.app.pk]),
            reverse('accreditation:sec4_dispatch_team', args=[self.app.pk]),
            reverse('accreditation:sec9_dispatch_secgen', args=[self.app.pk]),
        ]
        for url in sec_urls:
            r = self.client.post(url, {'rejection_reason': 'test'})
            self.assertEqual(r.status_code, 403, f"Expected 403 on legacy secretariat route {url}, got {r.status_code}")

        # 2. Legacy DG Evaluation Hub endorse route returns 403
        self.client.force_login(self.dg_acc)
        r_eval = self.client.post(
            reverse('accreditation:dg_eval_endorse_final', args=[self.app.pk]),
            {'endorse_decision': 'APPROVE'},
        )
        self.assertEqual(r_eval.status_code, 403)

        # 3. Legacy Final Report edit/register/docket/discuss return 403 on POST
        FinalExternalEvaluationReport.objects.create(
            application=self.app,
            cover_title="تقرير نهائي",
            chapter_1_intro="الفصل 1",
            chapter_2_standards_compliance="الفصل 2",
            chapter_3_strengths_and_proposals="الفصل 3",
            chapter_4_accreditation_recommendations="الفصل 4",
        )
        self.client.force_login(self.rev_chair)
        r_edit = self.client.post(
            reverse('accreditation:final_external_report_edit', args=[self.app.pk]),
            {'action': 'sign_and_submit_to_dg'},
        )
        self.assertEqual(r_edit.status_code, 403)

        self.client.force_login(self.secretary)
        for name in ('accreditation:final_report_dg_register', 'accreditation:final_report_docket_for_council'):
            r_leg = self.client.post(reverse(name, args=[self.app.pk]))
            self.assertEqual(r_leg.status_code, 403, f"Expected 403 on {name}")

        self.client.force_login(self.chairman)
        r_disc = self.client.post(reverse('accreditation:final_report_record_council_discussion', args=[self.app.pk]))
        self.assertEqual(r_disc.status_code, 403)

    def test_03_stage_h_technical_review_cannot_be_bypassed_by_dg_hub_or_phase6(self):
        FinalExternalEvaluationReport.objects.create(
            application=self.app,
            cover_title="تقرير الفصول الأربعة",
            chapter_1_intro="الفصل 1",
            chapter_2_standards_compliance="الفصل 2",
            chapter_3_strengths_and_proposals="الفصل 3",
            chapter_4_accreditation_recommendations="الفصل 4",
        )
        # Case A: TECH_REVIEW_AND_UNI_REPLY_PENDING with existing draft dossier
        self.app.status = ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING
        self.app.save(update_fields=['status'])
        CouncilEvaluationDossier.objects.create(
            application=self.app,
            dossier_number="DOS-TEST-BYPASS-1",
            title="مسودة",
            status=CouncilEvaluationDossier.DossierStatus.COLLECTING_REPORTS,
        )
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:dg_hub_send_to_chairman', args=['dossier', self.app.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING)

        # Case B: Even if status is FINAL_REPORT_READY, incomplete TechnicalReportReviewCommittee blocks compilation!
        self.app.status = ApplicationStatus.FINAL_REPORT_READY
        self.app.save(update_fields=['status'])
        tc = TechnicalReportReviewCommittee.objects.create(
            application=self.app,
            formed_by=self.chairman,
            chair_member=self.board_member,
            status=TechnicalReportReviewCommittee.ReviewStatus.FORMED,
        )
        self.client.post(reverse('accreditation:phase6_dg_compile_dossier', args=[self.app.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.FINAL_REPORT_READY)

        self.client.post(reverse('accreditation:dg_hub_send_to_chairman', args=['dossier', self.app.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.FINAL_REPORT_READY)

        # Once JOINT_MINUTES_READY is achieved, compilation succeeds cleanly
        tc.status = TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY
        tc.save(update_fields=['status'])
        self.client.post(reverse('accreditation:phase6_dg_compile_dossier', args=[self.app.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.COMPREHENSIVE_DOSSIER_READY)

    def test_04_evaluation_scores_and_visit_activities_locked_after_submission(self):
        team = ReviewTeam.objects.create(
            application=self.app,
            chairperson=self.rev_chair,
            formation_date=timezone.localdate(),
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(
            team=team, user=self.rev_chair, conflict_of_interest_signed=True
        )
        ConflictOfInterestDeclaration.objects.create(
            application=self.app, reviewer=self.rev_chair, is_conflict_acknowledged=False
        )
        SiteVisitSchedule.objects.create(
            application=self.app,
            start_date=timezone.localdate(),
            end_date=timezone.localdate() + timedelta(days=3),
            agenda_details="خطة الزيارة",
        )

        # Move to locked status (TECH_REVIEW_AND_UNI_REPLY_PENDING)
        self.app.status = ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING
        self.app.save(update_fields=['status'])

        self.client.force_login(self.rev_chair)
        locked_posts = [
            (reverse('accreditation:phase4_save_indicator_eval', args=[self.app.pk]), {'indicator_id': str(self.ind.id), 'awarded_score': '9'}),
            (reverse('accreditation:phase4_verify_checklist', args=[self.app.pk]), {'required_evidence_id': '1'}),
            (reverse('accreditation:phase4_save_category_summary', args=[self.app.pk]), {'category_id': str(self.cat.id)}),
            (reverse('accreditation:phase4_save_all_evaluations', args=[self.app.pk]), {}),
            (reverse('accreditation:phase5_save_all_site_visit', args=[self.app.pk]), {'action_type': 'save_all'}),
        ]
        for url, payload in locked_posts:
            r = self.client.post(url, payload)
            self.assertEqual(r.status_code, 403, f"Expected 403 on locked evaluation write {url}, got {r.status_code}")
