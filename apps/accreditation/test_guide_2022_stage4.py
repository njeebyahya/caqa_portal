"""
اختبارات آلية شاملة للمرحلة 4 (دليل 2022م ص60–62 — المراحل ج، ح، خ):
1. المرحلة (ج): جدولة الزيارة ضمن 3 أشهر + تكليف منسّق الزيارة بالجامعة + طلب واعتماد تمديد الزيارة
   + أمر رئيس المجلس بزيارة مفاجئة غير مجدولة (وحظر غير رئيس المجلس بـ 403)
   + الحفظ الجامع لأعمال الزيارة (مقابلات معدّي SSR + تقييم المصادر التعليمية والاختبارات ومشاريع التخرج + إعلان اكتمال الزيارة).
2. المرحلة (ح): تسليم التقرير النهائي ذي الفصول الأربعة الرسمية لرئيس المجلس (≤ 14 يوماً) -> TECH_REVIEW_AND_UNI_REPLY_PENDING
   + مخاطبة رئيس المجلس للجامعة بالتوصيات + رد الجامعة الرسمي
   + تشكيل لجنة المراجعة الفنية الإلزامية واعتماد المحضر المشترك -> انتقال تلقائي إلى FINAL_REPORT_READY.
3. المرحلة (خ): تكامل الملف الجامع بـ 7 مكونات (تشمل التقرير الأولي ت + الفصول الأربعة ح + اللجنة الفنية والمحضر المشترك ورد الجامعة).
"""
from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.institutions.models import Institution, College, Department, AcademicProgram
from apps.standards.models import AccreditationTrackType, StandardVersion, StandardCategory, StandardIndicator
from apps.site_visits.models import SiteVisitSchedule, StakeholderInterview, AccreditationVisitRecord
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    PreliminaryDeskReviewTeam,
    ReviewerDeskReport,
    ReviewTeam,
    ReviewTeamMember,
    ConflictOfInterestDeclaration,
    FinalExternalEvaluationReport,
    TechnicalReportReviewCommittee,
)
from apps.accreditation.caqa_phase6_views import _get_six_dossier_components


class Guide2022Stage4Tests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name="جامعة اختبار المرحلة 4",
            code="UNI-S4-2026",
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            structure_type=Institution.StructureType.MULTI_COLLEGE,
            governorate="صنعاء",
        )
        self.college = College.objects.create(institution=self.inst, name="كلية الهندسة")
        self.dept = Department.objects.create(college=self.college, name="قسم هندسة البرمجيات")
        self.program = AcademicProgram.objects.create(
            department=self.dept,
            college=self.college,
            name="بكالوريوس هندسة البرمجيات اختبار",
            degree_level="BACHELOR",
        )

        self.qo = User.objects.create_user(
            username="s4_qo", password="Password123!", role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.pres = User.objects.create_user(
            username="s4_pres", password="Password123!", role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.inst, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username="s4_chair", password="Password123!", role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_member = User.objects.create_user(
            username="s4_board", password="Password123!", role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username="s4_dg", password="Password123!", role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev_chair = User.objects.create_user(
            username="s4_rev_chair", password="Password123!", role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
            is_certified_evaluator=True, years_of_experience=10,
        )

        self.ver = StandardVersion.objects.create(
            title="معايير البرامجي 2021 اختبار م4",
            version_number="2021.S4",
            track=AccreditationTrackType.PROGRAMMATIC,
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.cat = StandardCategory.objects.create(
            version=self.ver, code="S4-STD-1", title="المعيار الأول", weight_percentage=10, order=1,
        )
        self.ind = StandardIndicator.objects.create(
            category=self.cat, code="S4-1.1", title="مؤشر 1", max_score=4, order=1,
        )

        self.app = AccreditationApplication.objects.create(
            application_number="CAQA-PROG-2026-9940",
            track=AccreditationTrackType.PROGRAMMATIC,
            institution=self.inst,
            college=self.college,
            program=self.program,
            standard_version=self.ver,
            applicant_user=self.qo,
            academic_year="2026/2027",
            current_stage=StageChoices.STAGE_5,
            status=ApplicationStatus.PENDING_VISIT_PLAN,
            installment_1_cleared=True,
            installment_2_cleared=True,
        )
        SelfStudyReport.objects.create(application=self.app, executive_summary="SSR", is_locked=True)
        PreliminaryDeskReviewTeam.objects.create(
            application=self.app,
            formed_by=self.chairman,
            chair_user=self.rev_chair,
            preliminary_due_date=timezone.localdate() + timedelta(days=30),
        )
        ReviewerDeskReport.objects.create(
            application=self.app,
            author=self.rev_chair,
            desk_findings="تقرير أولي (المرحلة ت) مستلم ومعتمد.",
            submitted_at=timezone.now(),
            submitted_to_chairman_at=timezone.now(),
            chairman_reviewed_by=self.chairman,
            chairman_reviewed_at=timezone.now(),
        )
        team = ReviewTeam.objects.create(
            application=self.app,
            decree_number="CAQA-PNL-2026-9940",
            formation_date=timezone.localdate(),
            chairperson=self.rev_chair,
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(
            team=team, user=self.rev_chair,
            role_in_team=ReviewTeamMember.PanelRole.CHAIRPERSON,
            conflict_of_interest_signed=True,
        )
        ConflictOfInterestDeclaration.objects.create(
            application=self.app, reviewer=self.rev_chair, is_conflict_acknowledged=False,
        )

    def test_01_stage_j_h_kh_full_lifecycle_from_visit_plan_to_7component_dossier(self):
        """المراحل (ج -> ح -> خ): خطة الزيارة، منسّق الجامعة، التمديد، الزيارة المفاجئة، المصادر التعليمية، 4 فصول، اللجنة الفنية، والملف الجامع."""
        today = timezone.localdate()

        # 1) خطة الزيارة الميدانية (3 أيام ضمن 3 أشهر)
        self.client.force_login(self.dg_acc)
        r_plan = self.client.post(reverse('accreditation:phase5_dg_send_visit_plan', args=[self.app.pk]), {
            'plan_title': 'خطة الزيارة الميدانية للبرامج',
            'start_date': str(today + timedelta(days=5)),
            'end_date': str(today + timedelta(days=7)),
            'visit_location': 'جامعة اختبار المرحلة 4 — كلية الهندسة',
            'agenda_details': 'اليوم 1: اللقاء التحضيري | اليوم 2: المرافق والمقابلات | اليوم 3: اللقاء الختامي.',
        })
        self.assertEqual(r_plan.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SITE_VISIT_SCHEDULED)
        visit = SiteVisitSchedule.objects.get(application=self.app)
        self.assertEqual(visit.planned_duration_days, 3)
        self.assertTrue(visit.scheduling_within_3_months)

        # 2) الجامعة تعيّن منسّق الزيارة الميدانية
        self.client.force_login(self.qo)
        r_coord = self.client.post(reverse('accreditation:phase5_uni_visit_coordinator', args=[self.app.pk]), {
            'university_appointed_coordinator_id': self.qo.pk,
            'university_coordinator_phone': '777554433',
        })
        self.assertEqual(r_coord.status_code, 302)
        visit.refresh_from_db()
        self.assertEqual(visit.university_appointed_coordinator_id, self.qo.pk)

        # 3) رئيس الفريق يطلب تمديد الزيارة (+2 يوم) -> رئيس المجلس يعتمد التمديد
        ext_url = reverse('accreditation:phase5_visit_extension', args=[self.app.pk])
        self.client.force_login(self.rev_chair)
        self.client.post(ext_url, {
            'ext_action': 'REQUEST',
            'extension_requested_days': '2',
            'extension_request_reason': 'استكمال معاينة المختبرات ومشاريع التخرج.',
        })
        visit.refresh_from_db()
        self.assertEqual(visit.extension_requested_days, 2)
        self.assertFalse(visit.extension_approved)

        self.client.force_login(self.chairman)
        self.client.post(ext_url, {'ext_action': 'APPROVE'})
        visit.refresh_from_db()
        self.assertTrue(visit.extension_approved)
        self.assertEqual(visit.planned_duration_days, 5)

        # 4) أمر الزيارة المفاجئة غير المجدولة (رئيس المجلس حصراً — 403 لمدير عام الاعتماد)
        surp_url = reverse('accreditation:phase5_chairman_unscheduled_visit', args=[self.app.pk])
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(surp_url, {'unscheduled_scope_notes': 'تجاوز'}).status_code, 403)
        self.client.force_login(self.chairman)
        self.client.post(surp_url, {
            'unscheduled_visit_date': str(today + timedelta(days=4)),
            'unscheduled_scope_notes': 'تحقق مفاجئ من انتظام المختبرات قبل الزيارة المجدولة.',
        })
        self.assertTrue(
            AccreditationVisitRecord.objects.filter(
                application=self.app,
                visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
            ).exists()
        )

        # 5) الحفظ الجامع للزيارة (مقابلة معدّي SSR + تقييم المصادر التعليمية والاختبارات + اكتمال الزيارة)
        self.client.force_login(self.rev_chair)
        r_sv = self.client.post(reverse('accreditation:phase5_save_all_site_visit', args=[self.app.pk]), {
            'action_type': 'save_and_complete',
            'facility_category[]': ['LABS'],
            'facility_name[]': ['معمل هندسة البرمجيات المركزي'],
            'adequacy_rating[]': ['EXCELLENT'],
            'capacity_students[]': ['40'],
            'detailed_observations[]': ['معمل حديث ومجهز بالكامل.'],
            'target_group[]': [StakeholderInterview.StakeholderGroup.SSR_PREPARATION_TEAM],
            'attendees_count[]': ['8'],
            'key_findings[]': ['مقابلة فريق إعداد التقييم الذاتي أثبتت دقة الشواهد والشفافية.'],
            'educational_resources_evaluation': 'تم فحص المكتبة والاختبارات ومشاريع التخرج وتبيّن استيفاؤها للمعايير.',
            'final_exit_meeting_notes': 'اللقاء الختامي تم بحضور قيادة الجامعة.',
        })
        self.assertEqual(r_sv.status_code, 302)
        self.app.refresh_from_db()
        visit.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SITE_VISIT_COMPLETED)
        self.assertIn('مشاريع التخرج', visit.educational_resources_evaluation)
        self.assertTrue(
            StakeholderInterview.objects.filter(
                visit=visit, target_group=StakeholderInterview.StakeholderGroup.SSR_PREPARATION_TEAM
            ).exists()
        )

        # 6) المرحلة (ح): تسليم التقرير النهائي ذي الفصول الأربعة لرئيس المجلس -> TECH_REVIEW_AND_UNI_REPLY_PENDING
        r_fin = self.client.post(reverse('accreditation:phase5_submit_final_report', args=[self.app.pk]), {
            'chapter_1_intro': 'الفصل 1: المقدمة والتعريف بالبرنامج والمنهجية.',
            'chapter_2_standards_compliance': 'الفصل 2: استيفاء المعايير بنسبة متميزة.',
            'chapter_3_strengths_and_proposals': 'الفصل 3: نقاط القوة ومقترحات التطوير.',
            'chapter_4_accreditation_recommendations': 'الفصل 4: التوصية بالاعتماد الكامل الذهبي.',
            'final_report_text': 'خلاصة التقرير النهائي الشاملة.',
            'final_recommendation': 'FULL_ACCREDITATION',
        })
        self.assertEqual(r_fin.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.TECH_REVIEW_AND_UNI_REPLY_PENDING)
        final_doc = FinalExternalEvaluationReport.objects.get(application=self.app)
        self.assertIsNotNone(final_doc.submitted_to_chairman_at)
        self.assertIsNotNone(final_doc.delivery_deadline_date)
        self.assertIn('الفصل 4', final_doc.chapter_4_accreditation_recommendations)

        # 7) مخاطبة رئيس المجلس للجامعة بالتوصيات + رد الجامعة الرسمي
        send_rec_url = reverse('accreditation:phase5_council_send_recommendations', args=[self.app.pk])
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(send_rec_url, {'council_recommendations_memo': 'x'}).status_code, 403)
        self.client.force_login(self.chairman)
        self.client.post(send_rec_url, {
            'council_recommendations_memo': 'مخاطبة رسمية للجامعة بتوصيات التقرير النهائي للرد عليها.',
        })
        final_doc.refresh_from_db()
        self.assertIsNotNone(final_doc.council_sent_recommendations_at)

        self.client.force_login(self.pres)
        self.client.post(reverse('accreditation:phase5_uni_reply_recommendations', args=[self.app.pk]), {
            'uni_recommendations_reply_text': 'تلتزم الجامعة بتنفيذ كافة التوصيات ضمن خطة التحسين المعتمدة.',
        })
        final_doc.refresh_from_db()
        self.assertIsNotNone(final_doc.uni_recommendations_reply_at)

        # 8) تشكيل لجنة المراجعة الفنية الإلزامية واعتماد المحضر المشترك -> انتقال تلقائي إلى FINAL_REPORT_READY
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase5_form_tech_committee', args=[self.app.pk]), {
            'chair_member_id': self.board_member.pk,
        })
        self.client.force_login(self.board_member)
        self.client.post(reverse('accreditation:phase5_submit_tech_review', args=[self.app.pk]), {
            'ch1_intro_verified': '1',
            'ch2_compliance_verified': '1',
            'ch3_strengths_recs_verified': '1',
            'ch4_accreditation_rec_verified': '1',
            'report_delivery_within_2weeks': '1',
            'technical_review_findings': 'الفصول الأربعة مستوفاة ودقيقة.',
            'joint_discussion_minutes': 'تمت مناقشة رد الجامعة مع فريق المراجعة وإقرار المحضر المشترك.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.FINAL_REPORT_READY)
        tr = TechnicalReportReviewCommittee.objects.get(application=self.app)
        self.assertEqual(tr.status, TechnicalReportReviewCommittee.ReviewStatus.JOINT_MINUTES_READY)

        # 9) المرحلة (خ): التحقق من اكتمال المكونات السبع في الملف الجامع (تشمل ت + ج + ح)
        components = _get_six_dossier_components(self.app)
        self.assertEqual(len(components), 7)
        self.assertTrue(components[4]['ready'])  # التقرير الأولي (ت)
        self.assertTrue(components[5]['ready'])  # التقرير النهائي 4 فصول (ج-ح)
        self.assertTrue(components[6]['ready'])  # اللجنة الفنية والمحضر المشترك ورد الجامعة (ح)
        self.assertIn('الفصول الأربعة مكتملة', components[5]['detail'])
        self.assertIn('رد الجامعة الرسمي', components[6]['detail'])

        self.client.force_login(self.dg_acc)
        r_doss = self.client.post(reverse('accreditation:phase6_dg_compile_dossier', args=[self.app.pk]), {
            'comprehensive_dossier_notes': 'الملف الجامع مكتمل بـ 7 مكونات جاهز لجلسة المجلس.',
        })
        self.assertEqual(r_doss.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.COMPREHENSIVE_DOSSIER_READY)
