"""
اختبار مصفوفة فصل الصلاحيات والعزل الأمني الشاملة (RBAC & Separation of Duties Audit Suite)
=========================================================================================
يتحقق هذا الاختبار من فصل الصلاحيات الصارم عبر جميع المراحل الست لدورة الاعتماد الأكاديمي
ومنع أي تداخل أو تجاوز في المسارات الجديدة والقديمة لـ 14 دوراً وشخصية مستهدفة.
"""
from django.test import TestCase, Client, override_settings
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    TechnicalSupportEngagement,
    TechnicalSupportMember,
    ExternalPanelProposal,
    ExternalPanelProposalMember,
    ReviewTeam,
    ReviewTeamMember,
    ConflictOfInterestDeclaration,
)
from apps.decisions.models import (
    CouncilMeeting,
    CouncilAgendaItem,
    CouncilBallot,
    CouncilEvaluationDossier,
    AccreditationDecision,
    AccreditationCertificate,
)
from apps.institutions.models import Institution
from apps.operations.models import Invoice
from apps.operations.fee_service import ensure_default_caqa_fee_schedules, issue_installment_invoice
from apps.site_visits.models import SiteVisitSchedule
from apps.standards.models import AccreditationTrackType


@override_settings(PASSWORD_HASHERS=['django.contrib.auth.hashers.MD5PasswordHasher'])
class CAQARebuitRBACAndSoDTests(TestCase):
    """مصفوفة التحقق الأمني من فصل الصلاحيات لكل مستهدف في دورة التقييم المحدّثة."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.uni_a = Institution.objects.create(
            name='جامعة عدن (المتقدمة)',
            code='UNI-A-SOD',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.uni_b = Institution.objects.create(
            name='جامعة تعز (خارجية معزولة)',
            code='UNI-B-SOD',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )

        def mk(username, role, institution=None, **extra):
            return User.objects.create_user(
                username=username,
                password='password123',
                role=role,
                institution=institution,
                approval_status=User.ApprovalStatus.APPROVED,
                is_active=True,
                **extra,
            )

        self.chairman = mk('sod_chair', User.Roles.COUNCIL_CHAIRMAN)
        self.board_member = mk('sod_board', User.Roles.BOARD_MEMBER)
        self.dg_acc = mk('sod_dg_acc', User.Roles.DG_ACCREDITATION)
        self.dg_fin = mk('sod_dg_fin', User.Roles.DG_FINANCE_ADMIN)
        self.secgen = mk('sod_secgen', User.Roles.COUNCIL_SECRETARY_GENERAL)
        self.secretariat = mk('sod_sec', User.Roles.COUNCIL_SECRETARY)
        self.grievance_judge = mk('sod_judge', User.Roles.GRIEVANCE_COMMITTEE_MEMBER)
        self.surveillance = mk('sod_surv', User.Roles.SURVEILLANCE_AUDITOR)
        self.public_user = mk('sod_pub', User.Roles.PUBLIC_VERIFIER)

        # الجامعة أ (صاحبة الطلب) والجامعة ب (جامعة أخرى معزولة)
        self.uni_a_pres = mk('sod_ua_pres', User.Roles.UNIVERSITY_PRESIDENT, institution=self.uni_a)
        self.uni_a_qo = mk('sod_ua_qo', User.Roles.INSTITUTION_OFFICER, institution=self.uni_a)
        self.uni_b_pres = mk('sod_ub_pres', User.Roles.UNIVERSITY_PRESIDENT, institution=self.uni_b)
        self.uni_b_qo = mk('sod_ub_qo', User.Roles.INSTITUTION_OFFICER, institution=self.uni_b)

        # المحكمون الخارجيون (رئيس فريق نظيف، عضو نظيف، عضو بلا إقرار نزاهة، محكم غير معيّن، محكم دعم فني محظور)
        self.rev_chair = mk('sod_rev_chair', User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True)
        self.rev_member_clean = mk('sod_rev_clean', User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True)
        self.rev_member_unsigned = mk('sod_rev_unsigned', User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True)
        self.rev_unassigned = mk('sod_rev_unassigned', User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True)
        self.rev_ts_conflicted = mk('sod_rev_ts', User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True)

        # الطلب الرئيسي في الدورة المحدّثة
        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-SOD-2026-0001',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.uni_a,
            applicant_user=self.uni_a_qo,
            current_stage=StageChoices.STAGE_1,
            status=ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT,
        )
        self.inst1 = issue_installment_invoice(self.app, Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
        self.ssr = SelfStudyReport.objects.create(
            application=self.app,
            executive_summary='ملخص التقييم الذاتي',
            internal_committee_names='لجنة الجودة',
        )

        # ملف دعم فني سابق يضم rev_ts_conflicted لاختبار جدار تضارب المصالح الصارم
        self.ts_eng = TechnicalSupportEngagement.objects.create(
            application=self.app,
            engagement_number='CAQA-TS-SOD-001',
            request_letter_text='طلب دعم فني',
            requested_by=self.uni_a_qo,
            team_chair=self.board_member,
            fee_cleared=True,
            status=TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS,
        )
        TechnicalSupportMember.objects.create(engagement=self.ts_eng, user=self.rev_ts_conflicted)

        # مقترح فريق خارجي + فريق تقييم خارجي
        self.proposal = ExternalPanelProposal.objects.create(
            application=self.app,
            proposal_number='CAQA-PNL-SOD-001',
            proposed_by=self.dg_acc,
            status=ExternalPanelProposal.ProposalStatus.SUBMITTED_TO_CHAIRMAN,
        )
        self.prop_member_chair = ExternalPanelProposalMember.objects.create(
            proposal=self.proposal, user=self.rev_chair, is_chair=True,
            status=ExternalPanelProposalMember.MemberStatus.APPROVED,
        )
        self.prop_member_clean = ExternalPanelProposalMember.objects.create(
            proposal=self.proposal, user=self.rev_member_clean, is_chair=False,
            status=ExternalPanelProposalMember.MemberStatus.APPROVED,
        )

        self.team = ReviewTeam.objects.create(
            application=self.app,
            decree_number='CAQA-PNL-SOD-001',
            formation_date=timezone.localdate(),
            chairperson=self.rev_chair,
            dossier_dispatched_to_team=True,
        )
        ReviewTeamMember.objects.create(
            team=self.team, user=self.rev_chair,
            role_in_team=ReviewTeamMember.PanelRole.CHAIRPERSON,
            conflict_of_interest_signed=True,
        )
        ReviewTeamMember.objects.create(
            team=self.team, user=self.rev_member_clean,
            role_in_team=ReviewTeamMember.PanelRole.SUBJECT_SPECIALIST,
            conflict_of_interest_signed=True,
        )
        ReviewTeamMember.objects.create(
            team=self.team, user=self.rev_member_unsigned,
            role_in_team=ReviewTeamMember.PanelRole.QUALITY_EXPERT,
            conflict_of_interest_signed=False,
        )
        SiteVisitSchedule.objects.create(
            application=self.app,
            plan_title='خطة زيارة اختبارية',
            start_date=timezone.localdate(),
            end_date=timezone.localdate(),
            visit_location='جامعة عدن',
            agenda_details='جدول الزيارة',
            status=SiteVisitSchedule.VisitStatus.SCHEDULED,
        )

        self.client = Client()

    def _console_urls(self):
        return [
            reverse('accreditation:caqa_phase1_console', args=[self.app.pk]),
            reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk]),
            reverse('accreditation:technical_support_console', args=[self.app.pk]),
            reverse('accreditation:caqa_phase3_console', args=[self.app.pk]),
            reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk]),
            reverse('accreditation:caqa_phase6_console', args=[self.app.pk]),
            reverse('accreditation:application_report', args=[self.app.pk]),
        ]

    def _all_post_endpoints(self):
        return {
            # Phase 1
            'p1_upload_inst1': (reverse('accreditation:phase1_upload_installment_1', args=[self.app.pk]), {'payment_reference': 'X'}),
            'p1_fin_verify_inst1': (reverse('accreditation:phase1_finance_verify_installment_1', args=[self.app.pk]), {}),
            'p1_chair_decision': (reverse('accreditation:phase1_chairman_initial_decision', args=[self.app.pk]), {'chairman_decision': 'APPROVE'}),
            'p1_dg_prep_agr': (reverse('accreditation:phase1_dg_prepare_agreement', args=[self.app.pk]), {}),
            'p1_chair_dispatch_agr': (reverse('accreditation:phase1_chairman_dispatch_agreement', args=[self.app.pk]), {}),
            'p1_uni_sign_agr': (reverse('accreditation:phase1_uni_agreement_action', args=[self.app.pk]), {'uni_action': 'SIGN'}),
            'p1_uni_review_agr': (reverse('accreditation:phase1_uni_agreement_action', args=[self.app.pk]), {'uni_action': 'REVIEW_NOTE'}),
            'p1_chair_final_agr': (reverse('accreditation:phase1_chairman_final_sign_agreement', args=[self.app.pk]), {}),
            # Phase 2 & Tech Support
            'p2_save_ssr': (reverse('accreditation:phase2_save_indicator_evidence', args=[self.app.pk]), {'action_type': 'SAVE_SUMMARY'}),
            'p2_submit_ssr': (reverse('accreditation:phase2_submit_ssr_chairman', args=[self.app.pk]), {}),
            'p2_chair_refer_ssr': (reverse('accreditation:phase2_chairman_refer_ssr', args=[self.app.pk]), {}),
            'ts_request': (reverse('accreditation:tech_support_request', args=[self.app.pk]), {'request_letter_text': 'طلب'}),
            'ts_upload_receipt': (reverse('accreditation:tech_support_upload_receipt', args=[self.ts_eng.pk]), {'payment_reference': 'TS1'}),
            'ts_fin_verify': (reverse('accreditation:tech_support_finance_verify', args=[self.ts_eng.pk]), {}),
            'ts_form_team': (reverse('accreditation:tech_support_form_team', args=[self.ts_eng.pk]), {}),
            'ts_add_activity': (reverse('accreditation:tech_support_add_activity', args=[self.ts_eng.pk]), {'title': 'ورشة', 'summary': 'ملخص'}),
            'ts_complete': (reverse('accreditation:tech_support_complete', args=[self.ts_eng.pk]), {}),
            # Phase 3
            'p3_readiness': (reverse('accreditation:phase3_initial_readiness_check', args=[self.app.pk]), {'report_summary': 'جاهز'}),
            'p3_propose_panel': (reverse('accreditation:phase3_propose_panel', args=[self.app.pk]), {}),
            'p3_chair_open_vote': (reverse('accreditation:phase3_chairman_open_voting', args=[self.proposal.pk]), {}),
            'p3_confirm_att': (reverse('accreditation:phase3_board_session_action', args=[self.proposal.pk]), {'session_action': 'CONFIRM_ATTENDANCE'}),
            'p3_start_session': (reverse('accreditation:phase3_board_session_action', args=[self.proposal.pk]), {'session_action': 'START_SESSION'}),
            'p3_board_vote': (reverse('accreditation:phase3_board_vote_members', args=[self.proposal.pk]), {}),
            'p3_chair_finalize': (reverse('accreditation:phase3_chairman_finalize_voting', args=[self.proposal.pk]), {}),
            'p3_dg_replace': (reverse('accreditation:phase3_dg_replace_member', args=[self.proposal.pk]), {}),
            'p3_dg_send_appts': (reverse('accreditation:phase3_dg_send_appointments', args=[self.proposal.pk]), {}),
            'p3_rev_sign_coi': (reverse('accreditation:phase3_reviewer_sign_coi', args=[self.prop_member_chair.pk]), {}),
            'p3_dg_release_ssr': (reverse('accreditation:phase3_dg_release_ssr', args=[self.proposal.pk]), {}),
            # Phases 4 & 5
            'p4_prelim': (reverse('accreditation:phase4_issue_preliminary', args=[self.app.pk]), {'desk_findings': 'نتائج'}),
            'p4_lock_inst2': (reverse('accreditation:phase4_lock_and_issue_inst2', args=[self.app.pk]), {}),
            'p5_upload_inst2': (reverse('accreditation:phase5_upload_inst2', args=[self.app.pk]), {'payment_reference': 'X2'}),
            'p5_fin_verify_inst2': (reverse('accreditation:phase5_finance_verify_inst2', args=[self.app.pk]), {}),
            'p5_fin_disb': (reverse('accreditation:phase5_finance_disbursement', args=[self.app.pk]), {'amount_yer': '1000'}),
            'p5_dg_visit_plan': (reverse('accreditation:phase5_dg_send_visit_plan', args=[self.app.pk]), {'agenda_details': 'خطة'}),
            'p5_visit_facility': (reverse('accreditation:phase5_site_visit_activity', args=[self.app.pk]), {'record_kind': 'FACILITY'}),
            'p5_visit_complete': (reverse('accreditation:phase5_site_visit_activity', args=[self.app.pk]), {'record_kind': 'COMPLETE_VISIT'}),
            'p5_draft_report': (reverse('accreditation:phase5_issue_draft_report', args=[self.app.pk]), {}),
            'p5_uni_reply': (reverse('accreditation:phase5_uni_right_of_reply', args=[self.app.pk]), {'institution_reply_text': 'رد'}),
            'p5_final_report': (reverse('accreditation:phase5_submit_final_report', args=[self.app.pk]), {}),
            # Phase 6
            'p6_dg_dossier': (reverse('accreditation:phase6_dg_compile_dossier', args=[self.app.pk]), {}),
            'p6_chair_open': (reverse('accreditation:phase6_chairman_open_session', args=[self.app.pk]), {}),
            'p6_confirm_att': (reverse('accreditation:phase6_final_session_action', args=[self.app.pk]), {'session_action': 'CONFIRM_ATTENDANCE'}),
            'p6_start_session': (reverse('accreditation:phase6_final_session_action', args=[self.app.pk]), {'session_action': 'START_SESSION'}),
            'p6_board_vote': (reverse('accreditation:phase6_board_cast_vote', args=[self.app.pk]), {'vote_choice': 'GOLD'}),
            'p6_chair_finalize': (reverse('accreditation:phase6_chairman_finalize_decision', args=[self.app.pk]), {}),
            'p6_upload_inst3': (reverse('accreditation:phase6_upload_inst3', args=[self.app.pk]), {'payment_reference': 'X3'}),
            'p6_fin_verify_inst3': (reverse('accreditation:phase6_finance_verify_inst3', args=[self.app.pk]), {}),
            'p6_issue_cert': (reverse('accreditation:phase6_issue_certificate', args=[self.app.pk]), {}),
        }

    def _assert_forbidden_posts(self, user, keys):
        endpoints = self._all_post_endpoints()
        self.client.force_login(user)
        for key in keys:
            url, data = endpoints[key]
            resp = self.client.post(url, data)
            self.assertEqual(
                resp.status_code, 403,
                f"Expected 403 for user={user.username} ({user.role}) on endpoint={key} ({url}), got {resp.status_code}",
            )

    # 1. عزل قاضي لجنة التظلمات المستقلة + المراقب + الجمهور 100% عن دورة التقييم
    def test_01_grievance_judge_surveillance_and_public_100_percent_isolated(self):
        all_keys = list(self._all_post_endpoints().keys())
        for user in [self.grievance_judge, self.surveillance, self.public_user]:
            self.client.force_login(user)
            for url in self._console_urls():
                resp = self.client.get(url)
                self.assertEqual(
                    resp.status_code, 403,
                    f"User {user.username} ({user.role}) must be blocked (403) from {url}, got {resp.status_code}",
                )
            self._assert_forbidden_posts(user, all_keys)

    # 2. العزل التام بين الجامعات (الجامعة ب محظورة 100% عن طلبات الجامعة أ)
    def test_02_cross_institution_isolation_uni_b_blocked_from_uni_a(self):
        all_keys = list(self._all_post_endpoints().keys())
        for user in [self.uni_b_pres, self.uni_b_qo]:
            self.client.force_login(user)
            for url in self._console_urls():
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 403, f"Uni B user {user.username} accessed {url}")
            self._assert_forbidden_posts(user, all_keys)

    # 3. فصل صلاحيات الأمين العام والسكرتارية الإدارية (إشراف وقراءة فقط — صفر قرار/تصويت/تقييم/مالية)
    def test_03_secgen_and_secretariat_read_only_oversight_zero_write(self):
        all_keys = list(self._all_post_endpoints().keys())
        for user in [self.secgen, self.secretariat]:
            self.client.force_login(user)
            for url in self._console_urls():
                resp = self.client.get(url)
                self.assertEqual(resp.status_code, 200, f"Read oversight failed for {user.role} on {url}")
            # يجب حظر جميع إجراءات الكتابة/التصويت/المالية/التقييم الفني بـ 403
            self._assert_forbidden_posts(user, all_keys)

    # 4. فصل صلاحيات مدير عام الشؤون المالية + حظر التعديل اليدوي للرسوم
    def test_04_dg_finance_strict_financial_only_and_no_manual_fee_override(self):
        allowed_fin = {'p1_fin_verify_inst1', 'ts_fin_verify', 'p5_fin_verify_inst2', 'p5_fin_disb', 'p6_fin_verify_inst3'}
        forbidden_fin = [k for k in self._all_post_endpoints().keys() if k not in allowed_fin]
        self._assert_forbidden_posts(self.dg_fin, forbidden_fin)

        # حظر التحديد/التعديل اليدوي للرسوم عبر المسار القديم dg_finance_determine_cost
        self.client.force_login(self.dg_fin)
        resp = self.client.post(
            reverse('accreditation:dg_finance_determine_cost', args=[self.app.pk]),
            {'cost_amount': '9999999'},
        )
        self.assertEqual(resp.status_code, 403)

    # 5. فصل صلاحيات مدير عام الاعتماد والترخيص (لا مالية، لا قرار رئيس مجلس، لا تصويت، لا تقارير محكمين، لا دعم فني غير معيّن)
    def test_05_dg_accreditation_strict_licensing_and_coordination_only(self):
        allowed_dg = {
            'p1_dg_prep_agr', 'p3_readiness', 'p3_propose_panel',
            'p3_dg_replace', 'p3_dg_send_appts', 'p3_dg_release_ssr',
            'p4_lock_inst2', 'p5_dg_visit_plan', 'p6_dg_dossier',
        }
        forbidden_dg = [k for k in self._all_post_endpoints().keys() if k not in allowed_dg]
        self._assert_forbidden_posts(self.dg_acc, forbidden_dg)

    # 6. فصل صلاحيات رئيس المجلس (صلاحياته السيادية والتصويتية فقط — لا مالية، لا اتفاقية/فحص جاهزية/ملف جامع، لا توقيع جامعة، لا تقارير محكمين)
    def test_06_chairman_sovereign_only_no_finance_no_dg_no_university_no_reviewer(self):
        allowed_chair = {
            'p1_chair_decision', 'p1_chair_dispatch_agr', 'p1_chair_final_agr',
            'p2_chair_refer_ssr', 'ts_form_team', 'ts_add_activity', 'ts_complete',
            'p3_chair_open_vote', 'p3_confirm_att', 'p3_start_session', 'p3_board_vote', 'p3_chair_finalize',
            'p6_chair_open', 'p6_confirm_att', 'p6_start_session', 'p6_board_vote', 'p6_chair_finalize', 'p6_issue_cert',
        }
        forbidden_chair = [k for k in self._all_post_endpoints().keys() if k not in allowed_chair]
        self._assert_forbidden_posts(self.chairman, forbidden_chair)

    # 7. فصل صلاحيات عضو مجلس الإدارة (تصويت وحضور + فريق دعم فني معيّن فقط — لا صلاحيات رئيس مجلس أو مالية أو اعتماد)
    def test_07_board_member_voting_and_assigned_tech_support_only(self):
        allowed_board = {
            'ts_add_activity', 'ts_complete',  # لأنه معيّن رئيساً لفريق الدعم الفني في setUp
            'p3_confirm_att', 'p3_board_vote',
            'p6_confirm_att', 'p6_board_vote',
        }
        forbidden_board = [k for k in self._all_post_endpoints().keys() if k not in allowed_board]
        self._assert_forbidden_posts(self.board_member, forbidden_board)

    # 8. فصل الصلاحيات داخل الجامعة: مسؤول الجودة مقابل رئيس الجامعة
    def test_08_university_internal_sod_quality_officer_vs_president(self):
        # مسؤول الجودة لا يوقّع الاتفاقية نيابةً عن رئيس الجامعة (p1_uni_sign_agr -> 403)
        allowed_qo = {
            'p1_upload_inst1', 'p1_uni_review_agr', 'p2_save_ssr', 'p2_submit_ssr',
            'ts_request', 'ts_upload_receipt', 'p5_upload_inst2', 'p5_uni_reply', 'p6_upload_inst3',
        }
        forbidden_qo = [k for k in self._all_post_endpoints().keys() if k not in allowed_qo]
        self._assert_forbidden_posts(self.uni_a_qo, forbidden_qo)

        # رئيس الجامعة يوقّع الاتفاقية لكنه لا يعدّل أو يسلّم SSR (p2_save_ssr, p2_submit_ssr -> 403)
        allowed_pres = {
            'p1_upload_inst1', 'p1_uni_sign_agr', 'p1_uni_review_agr',
            'ts_request', 'ts_upload_receipt', 'p5_upload_inst2', 'p5_uni_reply', 'p6_upload_inst3',
        }
        forbidden_pres = [k for k in self._all_post_endpoints().keys() if k not in allowed_pres]
        self._assert_forbidden_posts(self.uni_a_pres, forbidden_pres)

    # 9. فصل صلاحيات فريق التقييم الخارجي (رئيس الفريق vs عضو نظيف vs عضو بلا إقرار نزاهة vs غير معيّن vs محكم دعم فني)
    def test_09_external_reviewers_coi_dispatch_and_chair_vs_member_isolation(self):
        # محكم غير معيّن ومحكم لم يوقّع COI كلاهما محظوران 403 من لوحة وإجراءات المراحل 4-5
        for bad_rev in [self.rev_unassigned, self.rev_member_unsigned]:
            self.client.force_login(bad_rev)
            self.assertEqual(
                self.client.get(reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk])).status_code,
                403,
            )
            self._assert_forbidden_posts(
                bad_rev,
                ['p4_prelim', 'p4_lock_inst2', 'p5_visit_facility', 'p5_visit_complete', 'p5_draft_report', 'p5_final_report'],
            )

        # عضو فريق نظيف: يُمنع من إجراءات رئيس الفريق الحصرية (إغلاق التعديل، إنهاء الزيارة، مسودة التقرير، التقرير النهائي)
        self._assert_forbidden_posts(
            self.rev_member_clean,
            ['p4_lock_inst2', 'p5_visit_complete', 'p5_draft_report', 'p5_final_report', 'p3_rev_sign_coi'],
        )

        # إذا لم يُطلق الملف للفريق بعد (dossier_dispatched_to_team=False)، حتى رئيس الفريق محظور 403!
        self.team.dossier_dispatched_to_team = False
        self.team.save(update_fields=['dossier_dispatched_to_team'])
        self.client.force_login(self.rev_chair)
        self.assertEqual(
            self.client.get(reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk])).status_code,
            403,
        )
        self.assertEqual(
            self.client.post(reverse('accreditation:phase4_issue_preliminary', args=[self.app.pk]), {'desk_findings': 'x'}).status_code,
            403,
        )

        # اختبار جدار تضارب المصالح (COI Firewall) حتى عبر المسار القديم assign_review_team
        self.app.status = ApplicationStatus.REFERRED_TO_EVALUATION
        self.app.save(update_fields=['status'])
        self.client.force_login(self.dg_acc)
        resp_legacy_coi = self.client.post(
            reverse('accreditation:assign_review_team', args=[self.app.pk]),
            {'chairperson': self.rev_chair.pk, 'member_ids': [self.rev_ts_conflicted.pk]},
        )
        self.assertEqual(resp_legacy_coi.status_code, 403)

    # 10. حظر تجاوز القفل المالي للدفعة الثالثة (30%) حتى عبر المسارات القديمة لإصدار القرار والشهادة
    def test_10_legacy_certificate_endpoints_enforce_installment_3_hard_gate(self):
        # إعداد جلسة منتهية + ملف جامع مدرج فيها + اقتراع مغلق بموافقة
        self.app.status = ApplicationStatus.IN_COUNCIL_REVIEW
        self.app.save(update_fields=['status'])
        meeting = CouncilMeeting.objects.create(
            meeting_number='CM-SOD-LEGACY-1',
            meeting_type=CouncilMeeting.MeetingType.ORDINARY,
            meeting_date=timezone.localdate(),
            status=CouncilMeeting.MeetingStatus.ADJOURNED,
            chairperson_name='رئيس المجلس',
            chairperson_user=self.chairman,
        )
        dossier = CouncilEvaluationDossier.objects.create(
            application=self.app,
            dossier_number='DOSS-SOD-001',
            title='ملف جامع',
            docketed_meeting=meeting,
            status=CouncilEvaluationDossier.DossierStatus.DOCKETED_IN_MEETING,
        )
        agenda = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number='1',
            position=1,
            title='بند اعتماد',
            application=self.app,
            evaluation_dossier=dossier,
        )
        CouncilBallot.objects.create(
            meeting=meeting,
            agenda_item=agenda,
            application=self.app,
            title='اقتراع',
            status=CouncilBallot.BallotStatus.CLOSED,
            majority_achieved=True,
            final_result='APPROVED',
            winning_tier='GOLD',
            votes_approve_count=3,
        )

        # محاولة إصدار قرار + شهادة عبر المسار القديم decisions:phase3_issue_decision دون سداد الدفعة الثالثة
        self.client.force_login(self.chairman)
        self.client.post(
            reverse('decisions:phase3_issue_decision', args=[self.app.pk]),
            {
                'decision_type': AccreditationDecision.DecisionType.FULL_ACCREDITATION,
                'accreditation_tier': 'GOLD',
                'decree_number': 'DEC-SOD-2026-999',
                'validity_years': '5',
            },
        )
        self.app.refresh_from_db()
        # يجب أن يُصدر القرار ويُنشئ فاتورة الدفعة 3 ويحظر إصدار الشهادة نهائياً!
        self.assertTrue(AccreditationDecision.objects.filter(application=self.app).exists())
        self.assertEqual(self.app.status, ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT)
        self.assertTrue(
            Invoice.objects.filter(
                application=self.app,
                installment_stage=Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE,
            ).exists()
        )
        self.assertEqual(AccreditationCertificate.objects.filter(decision__application=self.app).count(), 0)

    # 11. قفل مسار الفحص المكتبي القديم عن طلبات الدورة المحدّثة وتوجيه مدير عام الاعتماد وفريق التقييم تلقائياً
    def test_11_legacy_desk_review_locked_for_secretariat_and_redirects_dg_and_panel(self):
        legacy_url = reverse('accreditation:desk_review_process', args=[self.app.pk])

        # 1. مدير عام الاعتماد والترخيص -> توجيه تلقائي إلى شاشة المرحلة 3 (الفحص الأولي للجاهزية)
        self.client.force_login(self.dg_acc)
        resp_dg = self.client.get(legacy_url)
        self.assertEqual(resp_dg.status_code, 302)
        self.assertEqual(resp_dg['Location'], reverse('accreditation:caqa_phase3_console', args=[self.app.pk]))

        # 2. فريق التقييم الخارجي المعتمد والموقّع للنزاهة -> توجيه تلقائي إلى شاشة المرحلتين 4-5 (المراجعة المكتبية الفنية)
        self.client.force_login(self.rev_chair)
        resp_rev = self.client.get(legacy_url)
        self.assertEqual(resp_rev.status_code, 302)
        self.assertEqual(resp_rev['Location'], reverse('accreditation:caqa_phase4_5_console', args=[self.app.pk]))

        # 3. السكرتارية الإدارية، الأمين العام، قاضي التظلمات، والمحكم غير الموقّع للنزاهة -> حظر صارم 403 (GET و POST)
        for blocked_user in [self.secretariat, self.secgen, self.grievance_judge, self.rev_member_unsigned, self.rev_unassigned]:
            self.client.force_login(blocked_user)
            self.assertEqual(
                self.client.get(legacy_url).status_code, 403,
                f"Expected 403 GET on legacy desk-review for {blocked_user.username}",
            )
            self.assertEqual(
                self.client.post(legacy_url, {'decision': 'ACCEPTED'}).status_code, 403,
                f"Expected 403 POST on legacy desk-review for {blocked_user.username}",
            )

    # 12. التحقق من تحديث صفحة ملف الطلب الرئيسية (/accreditation/<pk>/) لتطابق الدورة المحدّثة ذات المراحل الست
    def test_12_application_detail_page_reflects_new_6phase_cycle(self):
        self.app.current_stage = StageChoices.STAGE_3
        self.app.status = ApplicationStatus.INITIAL_READINESS_CHECK
        self.app.save(update_fields=['current_stage', 'status'])

        detail_url = reverse('accreditation:application_detail', args=[self.app.pk])
        for actor in [self.dg_acc, self.chairman, self.dg_fin, self.uni_a_qo, self.rev_chair, self.secgen, self.secretariat]:
            self.client.force_login(actor)
            resp = self.client.get(detail_url)
            self.assertEqual(resp.status_code, 200, f"application_detail failed for {actor.role}")
            html = resp.content.decode('utf-8')
            self.assertIn('التقدّم بطلب الاعتماد، الأهلية، والاتفاقية (6–9 أشهر)', html)
            self.assertIn('التقييم الذاتي والشواهد، الدعم الفني، والتحقق من الجاهزية', html)
            self.assertIn('المراجعة المكتبية الأولية والتقرير الأولي (فريق رئيس المجلس ≤ 30ي)', html)
            self.assertIn('تشكيل واعتماد فريق المراجعين الخارجيين وإخطار الجامعة (7 أيام)', html)
            self.assertIn('الدفعة الثانية (40%) وتنفيذ الزيارة الميدانية (3–6 أيام)', html)
            self.assertIn('التقرير النهائي (4 فصول ≤ 14ي)، رد الجامعة، ولجنة المراجعة الفنية', html)
            self.assertIn('الملف الجامع (7 مكونات)، قرار المجلس، الدفعة 3 (30%)، والشهادة', html)
            self.assertNotIn('بانتظار الفحص الفني لأمانة المجلس', html)
            self.assertNotIn('(خاص بالأمانة)', html)

        # التأكد من التوجيه التلقائي لمدير عام الاعتماد عند حالة INITIAL_READINESS_CHECK
        self.client.force_login(self.dg_acc)
        html_dg = self.client.get(detail_url).content.decode('utf-8')
        self.assertIn(f"/accreditation/{self.app.pk}/phase3/", html_dg)
