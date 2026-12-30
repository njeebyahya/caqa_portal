"""
اختبارات آلية شاملة للمرحلة 3 (مواءمة دليل 2022م ص58–60 — المرحلتان ت و ث):
1. المرحلة (ت): تشكيل فريق المراجعة المكتبية الأولية (PreliminaryDeskReviewTeam) ومنسّق المجلس من رئيس المجلس حصراً
   (وحظر مدير عام الاعتماد بـ 403).
2. المرحلة (ت): قيام الفريق المشكّل من رئيس المجلس حصراً بطلب شواهد إضافية عبر منسّق المجلس وبإصدار التقرير الأولي
   وتسليمه مباشرةً لرئيس المجلس (وحظر مدير عام الاعتماد بـ 403 من الفحص أو طلب الشواهد أو إصدار التقرير الأولي).
3. استلام رئيس المجلس للتقرير الأولي وفتح المرحلة (ث) + التحقق من ضابط (≥ 3 مقيمين معتمدين للبرامجي)
   وضابط اعتماد المقيم (is_certified_evaluator=True).
4. المرحلة (ث): إلزام إخطار المؤسسة بأسماء الفريق (7 أيام) قبل إرسال خطابات التكليف + اعتراض مسبب من الجامعة
   + بتّ رئيس المجلس في الاعتراض (قبول/استبدال/إعادة إخطار أو رفض/تثبيت) + تعهد العضو بالالتزامات الـ 8
   + إطلاق الملفات والانتقال التلقائي للمرحلة (ج: الدفعة 2 — 40%) دون تكرار المراجعة المكتبية!
"""
from datetime import timedelta
from decimal import Decimal
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.institutions.models import Institution, College, Department, AcademicProgram
from apps.standards.models import AccreditationTrackType, StandardVersion, StandardCategory, StandardIndicator
from apps.operations.models import FeeSchedule, Invoice
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    InitialReadinessCheck,
    PreliminaryDeskReviewTeam,
    ReviewerDeskReport,
    ReviewerClarificationRequest,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
)


class Guide2022Stage3Tests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name="جامعة اختبار المرحلة 3",
            code="UNI-S3-2026",
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            structure_type=Institution.StructureType.MULTI_COLLEGE,
            governorate="صنعاء",
        )
        self.college = College.objects.create(institution=self.inst, name="كلية الحاسوب")
        self.dept = Department.objects.create(college=self.college, name="قسم الذكاء الاصطناعي")
        self.program = AcademicProgram.objects.create(
            department=self.dept,
            college=self.college,
            name="بكالوريوس الذكاء الاصطناعي اختبار",
            degree_level="BACHELOR",
        )

        self.qo = User.objects.create_user(
            username="s3_qo", password="Password123!", role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.pres = User.objects.create_user(
            username="s3_pres", password="Password123!", role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.inst, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username="s3_chair", password="Password123!", role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username="s3_dg", password="Password123!", role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.coord = User.objects.create_user(
            username="s3_coord", password="Password123!", role=User.Roles.COUNCIL_SECRETARY,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

        # 4 مقيمين خارجيين معتمدين + 1 غير معتمد لاختبار ضابط الاعتماد
        self.revs = []
        for i in range(1, 5):
            self.revs.append(
                User.objects.create_user(
                    username=f"s3_rev_{i}", password="Password123!", role=User.Roles.EXTERNAL_REVIEWER,
                    approval_status=User.ApprovalStatus.APPROVED, is_active=True,
                    is_certified_evaluator=True, years_of_experience=8,
                )
            )
        self.uncertified_rev = User.objects.create_user(
            username="s3_rev_uncert", password="Password123!", role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
            is_certified_evaluator=False, years_of_experience=8,
        )

        self.ver = StandardVersion.objects.create(
            title="معايير البرامجي 2021 اختبار م3",
            version_number="2021.S3",
            track=AccreditationTrackType.PROGRAMMATIC,
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.cat = StandardCategory.objects.create(
            version=self.ver, code="P-STD-1", title="رسالة البرنامج", weight_percentage=10, order=1,
        )
        self.ind = StandardIndicator.objects.create(
            category=self.cat, code="P-1.1", title="مؤشر برامجي 1", max_score=4, order=1,
        )

        if not FeeSchedule.objects.filter(track=AccreditationTrackType.PROGRAMMATIC).exists():
            FeeSchedule.objects.create(
                track=AccreditationTrackType.PROGRAMMATIC,
                service_name='رسوم الاعتماد البرامجي',
                regulatory_reference='قرار 8/2023',
                amount_yer=Decimal('1000000.00'),
                is_active=True,
            )

        self.app = AccreditationApplication.objects.create(
            application_number="CAQA-PROG-2026-9901",
            track=AccreditationTrackType.PROGRAMMATIC,
            institution=self.inst,
            college=self.college,
            program=self.program,
            standard_version=self.ver,
            applicant_user=self.qo,
            academic_year="2026/2027",
            current_stage=StageChoices.STAGE_3,
            status=ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION,
        )
        SelfStudyReport.objects.create(application=self.app, executive_summary="SSR", is_locked=True)
        InitialReadinessCheck.objects.create(
            application=self.app,
            checked_by=self.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.READY,
            chairman_approval_status='APPROVED',
            chairman_approved_by=self.chairman,
            chairman_approved_at=timezone.now(),
            report_summary="جاهز ومستوفٍ.",
            is_draft=False,
        )

    def test_01_stage_t_strict_chairman_team_blocks_dg_and_submits_to_chairman(self):
        """المرحلة (ت): رئيس المجلس يشكّل الفريق -> حظر DG بـ 403 -> طلب شواهد عبر المنسّق -> تسليم التقرير لرئيس المجلس."""
        form_url = reverse('accreditation:phase3_chairman_form_prelim_team', args=[self.app.pk])

        # 1) مدير عام الاعتماد محظور بـ 403 من تشكيل فريق المراجعة الأولية
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(form_url, {'prelim_chair_user_id': self.revs[0].pk}).status_code, 403)

        # 2) رئيس المجلس يشكّل الفريق ويعيّن منسّق المجلس
        self.client.force_login(self.chairman)
        r_form = self.client.post(form_url, {
            'prelim_chair_user_id': self.revs[0].pk,
            'prelim_member_user_ids': [self.revs[1].pk],
            'council_coordinator_id': self.coord.pk,
            'formation_notes': 'تشكيل فريق المراجعة الأولية بمهلة 30 يوماً.',
        })
        self.assertEqual(r_form.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.TECHNICAL_DESK_REVIEW)
        self.assertEqual(self.app.council_coordinator_id, self.coord.pk)
        prelim_team = PreliminaryDeskReviewTeam.objects.get(application=self.app)
        self.assertEqual(prelim_team.chair_user_id, self.revs[0].pk)

        # 3) حظر مدير عام الاعتماد بـ 403 من طلب شواهد إضافية أو إصدار التقرير الأولي في المرحلة (ت)!
        req_ev_url = reverse('accreditation:phase4_request_additional_evidences', args=[self.app.pk])
        iss_url = reverse('accreditation:phase4_issue_preliminary', args=[self.app.pk])
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(req_ev_url, {'request_body': 'تجاوز'}).status_code, 403)
        self.assertEqual(self.client.post(iss_url, {'desk_findings': 'تجاوز'}).status_code, 403)

        # 4) رئيس فريق المراجعة الأولية يطلب شواهد إضافية عبر منسّق المجلس ثم يسلّم التقرير الأولي مباشرةً لرئيس المجلس
        self.client.force_login(self.revs[0])
        r_ev = self.client.post(req_ev_url, {
            'request_subject': 'محاضر مجلس القسم',
            'request_body': 'يرجى إرفاق محاضر مراجعة مخرجات التعلم للعام 2025/2026.',
        })
        self.assertEqual(r_ev.status_code, 302)
        self.assertTrue(ReviewerClarificationRequest.objects.filter(application=self.app).exists())

        r_iss = self.client.post(iss_url, {
            'desk_findings': 'تم فحص جميع المعايير والشواهد والتقرير الأولي جاهز للعرض على رئيس المجلس.',
            'received_documents_analysis': 'وثائق مكتملة ومتسقة.',
        })
        self.assertEqual(r_iss.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN)
        desk_rep = ReviewerDeskReport.objects.get(application=self.app)
        self.assertIsNotNone(desk_rep.submitted_to_chairman_at)

        # 5) رئيس المجلس يستلم التقرير الأولي ويفتح المرحلة (ث)
        recv_url = reverse('accreditation:phase3_chairman_receive_prelim_report', args=[self.app.pk])
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(recv_url, {'prelim_chairman_action': 'ACCEPT_AND_OPEN_STAGE_TH'}).status_code, 403)

        self.client.force_login(self.chairman)
        r_recv = self.client.post(recv_url, {
            'prelim_chairman_action': 'ACCEPT_AND_OPEN_STAGE_TH',
            'chairman_review_notes': 'يُعتمد للضم في الملف الجامع (خ) وتُفتح المرحلة (ث).',
        })
        self.assertEqual(r_recv.status_code, 302)
        desk_rep.refresh_from_db()
        self.assertIsNotNone(desk_rep.chairman_reviewed_at)

    def test_02_stage_th_min_3_certified_mandatory_7d_notice_objection_and_obligations8(self):
        """المرحلة (ث): ≥3 معتمدين + إلزام إخطار 7 أيام + بتّ المجلس في الاعتراض + الالتزامات الـ8 -> الدفعة 2 (المرحلة ج)."""
        # تهيئة اكتمال المرحلة (ت)
        PreliminaryDeskReviewTeam.objects.create(
            application=self.app,
            formed_by=self.chairman,
            chair_user=self.revs[0],
            council_coordinator=self.coord,
            preliminary_due_date=timezone.localdate() + timedelta(days=30),
        )
        ReviewerDeskReport.objects.create(
            application=self.app,
            author=self.revs[0],
            desk_findings="تقرير أولي معتمد.",
            submitted_to_chairman_at=timezone.now(),
            chairman_reviewed_by=self.chairman,
            chairman_reviewed_at=timezone.now(),
        )
        self.app.status = ApplicationStatus.PRELIMINARY_REPORT_SUBMITTED_TO_CHAIRMAN
        self.app.save(update_fields=['status'])

        prop_url = reverse('accreditation:phase3_propose_panel', args=[self.app.pk])
        self.client.force_login(self.dg_acc)

        # 1) رفض مقترح برامجي بعدد أقل من 3 مقيمين (2 فقط)
        self.client.post(prop_url, {
            'chair_user_id': self.revs[0].pk,
            'member_user_ids': [self.revs[1].pk],
            'chair_experience_years': '7',
            'members_min_experience_years': '5',
            'chair_public_leadership': '1',
        })
        self.assertEqual(ExternalPanelProposal.objects.filter(application=self.app).count(), 0)

        # 2) رفض مرشح غير معتمد (is_certified_evaluator=False)
        self.client.post(prop_url, {
            'chair_user_id': self.revs[0].pk,
            'member_user_ids': [self.revs[1].pk, self.uncertified_rev.pk],
            'chair_experience_years': '7',
            'members_min_experience_years': '5',
            'chair_public_leadership': '1',
        })
        self.assertEqual(ExternalPanelProposal.objects.filter(application=self.app).count(), 0)

        # 3) قبول مقترح برامجي بـ 3 مقيمين معتمدين
        self.client.post(prop_url, {
            'chair_user_id': self.revs[0].pk,
            'member_user_ids': [self.revs[1].pk, self.revs[2].pk],
            'chair_experience_years': '8',
            'members_min_experience_years': '6',
            'chair_public_leadership': '1',
            'proposal_rationale': 'فريق خبراء معتمدين ومطابق للضوابط.',
        })
        prop = ExternalPanelProposal.objects.get(application=self.app)
        self.assertEqual(prop.proposed_members.count(), 3)

        # اعتماد الفريق من المجلس (يوازي phase3_chairman_finalize_panel_vote)
        prop.status = ExternalPanelProposal.ProposalStatus.APPROVED
        prop.save(update_fields=['status'])
        prop.proposed_members.update(status=ExternalPanelProposalMember.MemberStatus.APPROVED)
        self.app.status = ApplicationStatus.PANEL_PENDING_COI
        self.app.save(update_fields=['status'])

        # 4) حظر إرسال خطابات التكليف قبل إخطار الجامعة (إلزامية مهلة الـ 7 أيام!)
        appt_url = reverse('accreditation:phase3_dg_send_appointments', args=[prop.pk])
        self.client.post(appt_url)
        prop.refresh_from_db()
        self.assertEqual(prop.status, ExternalPanelProposal.ProposalStatus.APPROVED)

        # 5) إخطار الجامعة -> اعتراض مسبب -> بتّ رئيس المجلس (رفض الاعتراض وتثبيت الفريق)
        self.client.post(reverse('accreditation:phase3_notify_university_panel', args=[prop.pk]))
        prop.refresh_from_db()
        self.assertEqual(prop.university_response_status, ExternalPanelProposal.UniversityResponseStatus.PENDING)

        self.client.force_login(self.pres)
        self.client.post(reverse('accreditation:phase3_university_panel_response', args=[prop.pk]), {
            'uni_panel_decision': 'OBJECT',
            'university_objection_reason': 'تخوف من تشدد التقييم.',
        })
        prop.refresh_from_db()
        self.assertEqual(prop.university_response_status, ExternalPanelProposal.UniversityResponseStatus.OBJECTED)
        self.assertEqual(prop.objection_council_decision, 'PENDING')

        # حظر DG من البتّ في الاعتراض بـ 403
        decide_obj_url = reverse('accreditation:phase3_council_decide_uni_objection', args=[prop.pk])
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(decide_obj_url, {'objection_ruling': 'REJECT_OBJECTION'}).status_code, 403)

        # رئيس المجلس يبت في الاعتراض برفضه لعدم كفاية المبررات وتثبيت الفريق
        self.client.force_login(self.chairman)
        self.client.post(decide_obj_url, {
            'objection_ruling': 'REJECT_OBJECTION',
            'objection_ruling_notes': 'المبرر غير موضوعي ولا يوجد تضارب مصالح — يُثبّت الفريق.',
        })
        prop.refresh_from_db()
        self.assertEqual(prop.objection_council_decision, 'REJECTED')
        self.assertEqual(prop.university_response_status, ExternalPanelProposal.UniversityResponseStatus.APPROVED)

        # 6) الآن يُسمح بإرسال خطابات التكليف -> توقيع COI + تعهد الالتزامات الـ 8 (إلزامي عند وجود البوابة)
        self.client.force_login(self.dg_acc)
        self.client.post(appt_url)
        prop.refresh_from_db()
        self.assertEqual(prop.status, ExternalPanelProposal.ProposalStatus.APPOINTMENT_SENT)

        members = list(prop.proposed_members.all())
        # رفض القبول بدون تعهد الالتزامات الثمانية
        self.client.force_login(members[0].user)
        self.client.post(reverse('accreditation:phase3_reviewer_sign_coi', args=[members[0].pk]), {
            'coi_decision': 'ACCEPT_CLEAN',
            'confirm_coi_clean': '1',
            'obligations_8_gate_present': '1',
        })
        members[0].refresh_from_db()
        self.assertIsNone(members[0].coi_signed_at)

        # قبول جميع الأعضاء بتوقيع COI + الالتزامات الثمانية + الحقوق السبعة
        for m in members:
            self.client.force_login(m.user)
            self.client.post(reverse('accreditation:phase3_reviewer_sign_coi', args=[m.pk]), {
                'coi_decision': 'ACCEPT_CLEAN',
                'confirm_coi_clean': '1',
                'obligations_8_gate_present': '1',
                'obligations_8_acknowledged': '1',
                'refresher_training_completed': '1',
                'logistics_support_confirmed': '1',
            })
            m.refresh_from_db()
            self.assertTrue(m.obligations_8_acknowledged)
            self.assertTrue(m.refresher_training_completed)

        # 7) إطلاق الملفات للفريق الخارجي -> وبما أن المرحلة (ت) مكتملة، ينتقل مباشرةً للدفعة 2 (المرحلة ج: الزيارة الميدانية)!
        self.client.force_login(self.dg_acc)
        self.client.post(reverse('accreditation:phase3_dg_release_ssr', args=[prop.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.PENDING_INSTALLMENT_2_PAYMENT)
        self.assertTrue(
            Invoice.objects.filter(
                application=self.app,
                installment_stage=Invoice.InstallmentStage.INSTALLMENT_2_SITE_VISIT,
            ).exists()
        )

    def test_03_stage_t_member_access_gates_and_active_coordinator_channel(self):
        """
        المرحلة (ت):
        1) فتح جميع البوابات الثماني (SSR، الشواهد، مساحة م2، الجودة الداخلية، الاستيضاحات، المساعد الذكي، الروباركس)
           لأعضاء فريق المراجعة المكتبية الأولية (محكّم معتمد + عضو مجلس) مع استمرار حظر المحكم غير المكلّف بـ 403.
        2) قناة «منسّق المجلس» الفعلية: الفريق يرفع الطلب -> المنسّق يحيله للجامعة ويفك قفل الرفع ->
           المنسّق يرسل تذكير -> الجامعة ترد -> المنسّق يوثق التسليم ويغلق الطلب ويعيد القفل (مع حظر DG بـ 403).
        """
        bm_member = User.objects.create_user(
            username="s3_bm_prelim", password="Password123!", role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        secgen_coord = User.objects.create_user(
            username="s3_secgen_coord", password="Password123!", role=User.Roles.COUNCIL_SECRETARY_GENERAL,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

        # رئيس المجلس يشكّل فريق (ت) بمقيم معتمد + عضو مجلس + أمين عام كمنسّق للمجلس
        self.client.force_login(self.chairman)
        r_form = self.client.post(
            reverse('accreditation:phase3_chairman_form_prelim_team', args=[self.app.pk]),
            {
                'prelim_chair_user_id': self.revs[0].pk,
                'prelim_member_user_ids': [bm_member.pk],
                'council_coordinator_id': secgen_coord.pk,
                'formation_notes': 'فريق مراجعة أولية مختلط مع منسّق المجلس.',
            },
        )
        self.assertEqual(r_form.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.TECHNICAL_DESK_REVIEW)

        # 1) فحص جميع البوابات لعضو فريق (ت) (EXTERNAL_REVIEWER) بدون أي 403
        self.client.force_login(self.revs[0])
        self.assertEqual(self.client.get(reverse('accreditation:self_study_report_view', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:evidence_manage', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:reviewer_clarifications_manage', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:ai_quality_analyzer', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('institutions:internal_qa_hub', args=[self.inst.pk])).status_code, 200)
        r_rubric = self.client.get(reverse('accreditation:external_rubrics_evaluation', args=[self.app.pk]))
        self.assertEqual(r_rubric.status_code, 302)

        # فحص نفس البوابات لعضو المجلس المعيّن في فريق (ت) + ظهور المهمة في بوابته
        self.client.force_login(bm_member)
        self.assertEqual(self.client.get(reverse('accreditation:self_study_report_view', args=[self.app.pk])).status_code, 200)
        self.assertEqual(self.client.get(reverse('accreditation:evidence_manage', args=[self.app.pk])).status_code, 200)
        r_bm_hub = self.client.get(reverse('decisions:board_member_hub') + '?section=2')
        self.assertEqual(r_bm_hub.status_code, 200)
        self.assertContains(r_bm_hub, self.app.application_number)

        # المحكم الخارجي غير المكلّف يبقى محظوراً بـ 403 على كافة البوابات!
        self.client.force_login(self.revs[3])
        self.assertEqual(self.client.get(reverse('accreditation:self_study_report_view', args=[self.app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('accreditation:evidence_manage', args=[self.app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('accreditation:external_rubrics_evaluation', args=[self.app.pk])).status_code, 403)
        self.assertEqual(self.client.get(reverse('institutions:internal_qa_hub', args=[self.inst.pk])).status_code, 403)

        # 2) دورة منسّق المجلس الفعلية لطلبات الشواهد الإضافية
        self.client.force_login(self.revs[0])
        self.client.post(
            reverse('accreditation:phase4_request_additional_evidences', args=[self.app.pk]),
            {
                'request_subject': 'شواهد معامل الذكاء الاصطناعي',
                'request_body': 'يرجى توفير جرد المعامل المحدّث وتوقيع رئيس القسم.',
            },
        )
        req_obj = ReviewerClarificationRequest.objects.filter(application=self.app).latest('id')
        # يجب أن يقف الطلب عند منسّق المجلس أولاً (SUBMITTED_TO_COUNCIL) ولا يتجاوزه للجامعة!
        self.assertEqual(req_obj.status, ReviewerClarificationRequest.RequestStatus.SUBMITTED_TO_COUNCIL)

        coord_url = reverse('accreditation:phase4_coordinator_clarification_action', args=[self.app.pk, req_obj.pk])
        # حظر مدير عام الاعتماد من إحالة طلب الشواهد بـ 403
        self.client.force_login(self.dg_acc)
        self.assertEqual(self.client.post(coord_url, {'coord_action': 'FORWARD_TO_UNI'}).status_code, 403)

        # منسّق المجلس (الأمين العام) يرى المهمة في بوابته ويحيل الطلب للجامعة ويفك قفل الرفع
        self.client.force_login(secgen_coord)
        r_sg = self.client.get(reverse('accreditation:secgen_hub'))
        self.assertEqual(r_sg.status_code, 200)
        self.assertContains(r_sg, self.app.application_number)
        r_fwd = self.client.post(coord_url, {
            'coord_action': 'FORWARD_TO_UNI',
            'deadline_days': '10',
            'unlock_ssr': '1',
            'coordinator_note': 'يرجى الاستيفاء خلال 10 أيام.',
        })
        self.assertEqual(r_fwd.status_code, 302)
        req_obj.refresh_from_db()
        self.assertEqual(req_obj.status, ReviewerClarificationRequest.RequestStatus.FORWARDED_TO_INSTITUTION)
        self.app.self_study_report.refresh_from_db()
        self.assertFalse(self.app.self_study_report.is_locked)

        # منسّق المجلس يرسل تذكير متابعة
        self.assertEqual(self.client.post(coord_url, {'coord_action': 'REMIND_UNI', 'coordinator_note': 'تذكير'}).status_code, 302)

        # الجامعة ترد على طلب الشواهد مباشرةً داخل شاشة المرحلة (ت)
        self.client.force_login(self.qo)
        r_reply = self.client.post(
            reverse('accreditation:phase4_uni_reply_clarification', args=[self.app.pk, req_obj.pk]),
            {'institution_response_text': 'تم رفع جرد المعامل الموقّع وإرفاقه في الشواهد.'},
        )
        self.assertEqual(r_reply.status_code, 302)
        req_obj.refresh_from_db()
        self.assertEqual(req_obj.status, ReviewerClarificationRequest.RequestStatus.REPLIED)

        # منسّق المجلس يوثّق تسليم رد الجامعة للفريق ويغلق الطلب ويعيد قفل التقييم الذاتي
        self.client.force_login(secgen_coord)
        r_close = self.client.post(coord_url, {
            'coord_action': 'CLOSE_SATISFIED',
            'relock_ssr': '1',
            'coordinator_note': 'تم تسليم الرد لفريق المراجعة الأولية بنجاح.',
        })
        self.assertEqual(r_close.status_code, 302)
        req_obj.refresh_from_db()
        self.assertEqual(req_obj.status, ReviewerClarificationRequest.RequestStatus.SATISFIED)
        self.app.self_study_report.refresh_from_db()
        self.assertTrue(self.app.self_study_report.is_locked)
