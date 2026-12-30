from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    ReviewTeam,
    ReviewTeamMember,
    StageChoices,
)
from apps.institutions.models import Institution, College
from apps.operations.models import Invoice
from apps.operations.fee_service import ensure_default_caqa_fee_schedules, issue_installment_invoice
from apps.standards.models import AccreditationTrackType


class CAQAStakeholderHubsAlignmentTests(TestCase):
    """التحقق من تطابق جميع لوحات تحكم المستهدفين (10 أدوار) مع دورة الاعتماد الستية المحدّثة وخلوها من دور DG_EVALUATION."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.institution = Institution.objects.create(
            name='جامعة ذمار للتحقق من اللوحات',
            code='HUB-TEST-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(
            institution=self.institution,
            name='كلية الحاسوب وتقنية المعلومات',
        )

        def mk(username, role, inst=None, col=None, certified=False):
            return User.objects.create_user(
                username=username, password='password123', role=role,
                institution=inst, college=col, is_certified_evaluator=certified,
                approval_status=User.ApprovalStatus.APPROVED, is_active=True,
            )

        self.chairman = mk('h_chair', User.Roles.COUNCIL_CHAIRMAN)
        self.board = mk('h_board', User.Roles.BOARD_MEMBER)
        self.dg_acc = mk('h_dg_acc', User.Roles.DG_ACCREDITATION)
        self.dg_fin = mk('h_dg_fin', User.Roles.DG_FINANCE_ADMIN)
        self.secgen = mk('h_secgen', User.Roles.COUNCIL_SECRETARY_GENERAL)
        self.secretariat = mk('h_sec', User.Roles.COUNCIL_SECRETARY)
        self.reviewer = mk('h_rev', User.Roles.EXTERNAL_REVIEWER, certified=True)
        self.reviewer_chair = mk('h_rev_chair', User.Roles.EXTERNAL_REVIEWER, certified=True)
        self.uni_pres = mk('h_pres', User.Roles.UNIVERSITY_PRESIDENT, inst=self.institution)
        self.uni_qo = mk('h_qo', User.Roles.INSTITUTION_OFFICER, inst=self.institution)
        self.col_qo = mk('h_col_qo', User.Roles.COLLEGE_QUALITY_OFFICER, inst=self.institution, col=self.college)

        # طلب حي في المرحلة الأولى بانتظار الدفعة الأولى (30%) + طلب جاهز للفحص الأولي للجاهزية
        self.app_inst1 = AccreditationApplication.objects.create(
            application_number='CAQA-HUB-2026-01',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_1,
            status=ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
        )
        issue_installment_invoice(self.app_inst1, Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)

        self.app_ready = AccreditationApplication.objects.create(
            application_number='CAQA-HUB-2026-02',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_3,
            status=ApplicationStatus.INITIAL_READINESS_CHECK,
            installment_1_cleared=True,
        )
        self.team = ReviewTeam.objects.create(
            application=self.app_ready,
            decree_number='CAQA-HUB-TEAM-01',
            formation_date=timezone.localdate(),
            chairperson=self.reviewer_chair,
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(
            team=self.team, user=self.reviewer_chair,
            role_in_team=ReviewTeamMember.PanelRole.CHAIRPERSON,
            conflict_of_interest_signed=True,
        )
        ReviewTeamMember.objects.create(
            team=self.team, user=self.reviewer,
            role_in_team=ReviewTeamMember.PanelRole.QUALITY_EXPERT,
            conflict_of_interest_signed=True,
        )
        self.client = Client()

    def test_all_10_stakeholder_hubs_render_200_with_6phase_panel_and_no_stale_dg_eval(self):
        hub_checks = [
            (self.chairman, reverse('decisions:chairman_hub')),
            (self.board, reverse('decisions:board_member_hub')),
            (self.dg_acc, reverse('accreditation:dg_accreditation_hub')),
            (self.dg_acc, reverse('accreditation:dg_accreditation_hub') + '?section=5'),
            (self.dg_fin, reverse('accreditation:dg_finance_hub')),
            (self.dg_fin, reverse('accreditation:dg_finance_hub') + '?section=4'),
            (self.secgen, reverse('accreditation:secgen_hub')),
            (self.secretariat, reverse('accreditation:secretariat_hub')),
            (self.reviewer, reverse('accreditation:reviewer_hub')),
            (self.uni_pres, reverse('portal:president_dashboard')),
            (self.uni_qo, reverse('portal:institution_dashboard')),
            (self.col_qo, reverse('portal:college_dashboard')),
        ]
        for user, url in hub_checks:
            self.client.force_login(user)
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Expected 200 for {user.role} at {url}, got {resp.status_code}")
            html = resp.content.decode('utf-8')
            self.assertIn('المراحل الست الرسمية والدفعات الآلية 30% / 40% / 30%', html, f"6-phase panel missing for {user.role} at {url}")
            self.assertNotIn('مدير عام التقييم والمراجعة الخارجية', html, f"Stale DG_EVALUATION label found for {user.role} at {url}")

        # تحقق أن مدير عام الاعتماد يرى مهمة الفحص الأولي للجاهزية للطلب 02 + سجل المحكمين بالقسم 5
        self.client.force_login(self.dg_acc)
        html_dg = self.client.get(reverse('accreditation:dg_accreditation_hub')).content.decode('utf-8')
        self.assertIn('CAQA-HUB-2026-02', html_dg)
        html_dg_s5 = self.client.get(reverse('accreditation:dg_accreditation_hub') + '?section=5').content.decode('utf-8')
        self.assertIn('السجل الوطني للخبراء والمحكمين الخارجيين المعتمدين', html_dg_s5)

        # تحقق أن مدير عام الشؤون المالية يرى مطالبة الدفعة 1 (30%) الآلية ولا يرى عبارة "تحديد تكلفة طلبات الاعتماد"
        self.client.force_login(self.dg_fin)
        html_fin = self.client.get(reverse('accreditation:dg_finance_hub')).content.decode('utf-8')
        self.assertIn('الدفعة 1 (30%)', html_fin)
        self.assertNotIn('تحديد تكلفة طلبات الاعتماد', html_fin)
        self.assertNotIn('dg_finance_determine_cost', html_fin)

    def test_all_36_sections_across_7_upgraded_hubs_and_non_evaluation_cycles_intact(self):
        """التحقق من استجابة جميع الأقسام الـ 36 عبر اللوحات الـ 7 بـ 200 OK وخلوها من النماذج القديمة وحماية التظلمات والتحسين والافتتاح."""
        all_section_checks = [
            # رئيس المجلس (6 أقسام)
            *[(self.chairman, f"{reverse('decisions:chairman_hub')}?section={i}") for i in range(1, 7)],
            # عضو مجلس الإدارة (4 أقسام)
            *[(self.board, f"{reverse('decisions:board_member_hub')}?section={i}") for i in range(1, 5)],
            # مدير عام الاعتماد والترخيص (5 أقسام)
            *[(self.dg_acc, f"{reverse('accreditation:dg_accreditation_hub')}?section={i}") for i in range(1, 6)],
            # مدير عام الشؤون المالية (4 أقسام)
            *[(self.dg_fin, f"{reverse('accreditation:dg_finance_hub')}?section={i}") for i in range(1, 5)],
            # الأمين العام (4 أقسام)
            *[(self.secgen, f"{reverse('accreditation:secgen_hub')}?section={i}") for i in range(1, 5)],
            # السكرتارية الإدارية (10 أقسام)
            *[(self.secretariat, f"{reverse('accreditation:secretariat_hub')}?section={i}") for i in range(1, 11)],
            # رئيس فريق التقييم الخارجي (4 أقسام)
            *[(self.reviewer_chair, f"{reverse('accreditation:reviewer_hub')}?mode=chair&section={i}") for i in range(1, 5)],
            # عضو فريق التقييم الخارجي (3 أقسام)
            *[(self.reviewer, f"{reverse('accreditation:reviewer_hub')}?mode=member&section={i}") for i in range(1, 4)],
        ]
        for user, url in all_section_checks:
            self.client.force_login(user)
            resp = self.client.get(url)
            self.assertEqual(resp.status_code, 200, f"Section failed ({resp.status_code}) for {user.role} at {url}")

        # تحقق من فصل صلاحيات رئيس الفريق عن عضو الفريق في واجهة المحكم الخارجي
        self.client.force_login(self.reviewer_chair)
        chair_s4 = self.client.get(f"{reverse('accreditation:reviewer_hub')}?mode=chair&section=4").content.decode('utf-8')
        self.assertIn('التقرير النهائي للزيارة الميدانية', chair_s4)
        self.client.force_login(self.reviewer)
        member_s3 = self.client.get(f"{reverse('accreditation:reviewer_hub')}?mode=member&section=3").content.decode('utf-8')
        self.assertIn('توثيق معاينات المرافق والمقابلات الميدانية', member_s3)
        self.assertNotIn('إدارة وإنهاء الزيارة الميدانية', member_s3)

        # تحقق أن القسم 4 للسكرتارية أصبح لتنظيم جلسات المجلس والمحاضر وخلا تماماً من زر إجراء الفحص المكتبي القديم
        self.client.force_login(self.secretariat)
        sec4_html = self.client.get(f"{reverse('accreditation:secretariat_hub')}?section=4").content.decode('utf-8')
        self.assertIn('تنظيم جلسات مجلس الإدارة', sec4_html)
        self.assertNotIn('إجراء الفحص المكتبي', sec4_html)

        # تحقق أن القسم 6 (التظلمات) والقسم 10 (الافتتاح والتحسين) بالسكرتارية محميان 100%
        sec6_html = self.client.get(f"{reverse('accreditation:secretariat_hub')}?section=6").content.decode('utf-8')
        self.assertIn('التظلم', sec6_html)
        sec10_html = self.client.get(f"{reverse('accreditation:secretariat_hub')}?section=10").content.decode('utf-8')
        self.assertIn('الافتتاح', sec10_html)
