"""
اختبارات آلية شاملة للمرحلة 2 (مواءمة دليل نظام جودة التعليم العالي أبريل 2022م — ص56–58):
1. ظهور شريط المراحل السبع الرسمية بالرموز (أ، ب، ت، ث، ج، ح، خ) في ملف الدورة وشاشات المراحل.
2. المرحلة (أ): القرار الوزاري الخاص، الإلغاء التلقائي للاتفاقية المنتهية (AGREEMENT_EXPIRED_CANCELLED)،
   وحظر إعادة التقدم لمدة عام كامل (INELIGIBLE_1Y_COOLDOWN).
3. المرحلة (ب): حفظ حقول دليل 2022م (اللجنتان الإشرافية والتنفيذية، الجدول الزمني، مناقشة النتائج،
   الـ 5 نسخ الورقية، النسخة الإلكترونية، وخطاب رئيس الجامعة بصحة البيانات) دفعة واحدة.
4. رفع توصية لجنة التحقق من الجاهزية إلى رئيس المجلس + قرار رئيس المجلس السيادي (اعتماد السير للمرحلة ت،
   إرجاع للتدقيق، أو اعتماد عدم الأهلية عام كامل) + حظر غير رئيس المجلس (403) + ظهور المهمة في بوابة رئيس المجلس.
"""
from datetime import timedelta
from django.test import TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.institutions.models import Institution, College
from apps.standards.models import AccreditationTrackType, StandardVersion, StandardCategory, StandardIndicator
from apps.accreditation.models import (
    AccreditationApplication,
    AccreditationAgreement,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    InitialReadinessCheck,
)


class Guide2022Stage2Tests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name="جامعة اختبار الدليل 2022",
            code="UNI-S2-2026",
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            structure_type=Institution.StructureType.SINGLE_COLLEGE,
            governorate="صنعاء",
        )
        self.college = College.objects.create(institution=self.inst, name="كلية الحاسوب الاختبارية")

        self.qo = User.objects.create_user(
            username="stage2_qo",
            password="Password123!",
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.pres = User.objects.create_user(
            username="stage2_pres",
            password="Password123!",
            role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.chairman = User.objects.create_user(
            username="stage2_chair",
            password="Password123!",
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username="stage2_dg",
            password="Password123!",
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

        self.ver = StandardVersion.objects.create(
            title="معايير المؤسسي 2022 اختبار",
            version_number="2022.S2",
            track=AccreditationTrackType.INSTITUTIONAL,
            status=StandardVersion.VersionStatus.ACTIVE,
        )
        self.cat = StandardCategory.objects.create(
            version=self.ver,
            code="STD-1",
            title="الرسالة والأهداف",
            weight_percentage=10,
            order=1,
        )
        self.ind = StandardIndicator.objects.create(
            category=self.cat,
            code="IND-1.1",
            title="مؤشر اختباري للمرحلة ب",
            max_score=5,
            order=1,
        )

        self.app = AccreditationApplication.objects.create(
            application_number="CAQA-INST-2026-8801",
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.inst,
            college=self.college,
            standard_version=self.ver,
            applicant_user=self.qo,
            academic_year="2026/2027",
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            ministerial_eligibility_decree_ref="قرار وزاري خاص رقم (44) لسنة 2026م",
        )
        self.agreement = AccreditationAgreement.objects.create(
            application=self.app,
            agreement_number="CAQA-AGR-2026-8801",
            agreement_text="نص اتفاقية التأهل للاعتماد",
            duration_months=6,
            status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
            expires_at=timezone.localdate() + timedelta(days=120),
        )

    def test_01_seven_letter_stepper_rendered_in_detail_and_consoles(self):
        """التحقق من ظهور شريط المراحل السبع (أ، ب، ت، ث، ج، ح، خ) في ملف الدورة والشاشات."""
        self.client.force_login(self.chairman)
        for url_name in [
            'accreditation:application_detail',
            'accreditation:caqa_phase1_console',
            'accreditation:caqa_phase2_workspace',
            'accreditation:caqa_phase3_console',
        ]:
            resp = self.client.get(reverse(url_name, args=[self.app.pk]))
            self.assertEqual(resp.status_code, 200, f"Failed GET {url_name}")
            html = resp.content.decode('utf-8')
            for letter in ['(أ)', '(ب)', '(ت)', '(ث)', '(ج)', '(ح)', '(خ)']:
                self.assertIn(letter, html, f"Missing letter {letter} in {url_name}")

    def test_02_stage_a_agreement_auto_expiry_cancels_application(self):
        """المرحلة (أ): انقضاء مدة الاتفاقية دون تسليم SSR يلغي الاتفاقية والطلب تلقائياً."""
        self.agreement.expires_at = timezone.localdate() - timedelta(days=2)
        self.agreement.save(update_fields=['expires_at'])

        self.client.force_login(self.qo)
        resp = self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk]))
        self.assertEqual(resp.status_code, 200)

        self.agreement.refresh_from_db()
        self.app.refresh_from_db()
        self.assertEqual(self.agreement.status, AccreditationAgreement.AgreementStatus.EXPIRED_CANCELLED)
        self.assertEqual(self.app.status, ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED)

        # حظر التسليم الرسمي بعد إلغاء الاتفاقية
        r_sub = self.client.post(reverse('accreditation:phase2_submit_ssr_chairman', args=[self.app.pk]))
        self.assertEqual(r_sub.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.AGREEMENT_EXPIRED_CANCELLED)

    def test_03_stage_b_ssr_guide_2022_fields_and_chairman_readiness_approval_to_stage_t(self):
        """المرحلة (ب): حفظ حقول دليل 2022م -> رفع الجاهزية لرئيس المجلس -> اعتماد السير للمرحلة (ت)."""
        self.client.force_login(self.qo)
        save_resp = self.client.post(reverse('accreditation:phase2_save_all', args=[self.app.pk]), {
            'executive_summary': 'ملخص تنفيذي شامل.',
            'guide_2022_delivery_fields_present': '1',
            'supervisory_committee_names': 'أ.د. رئيس الجامعة، عميد الجودة',
            'executive_committee_names': 'د. منسق المعيار 1، د. منسق المعيار 2',
            'evidence_collection_schedule': 'خطة 6 أشهر لجمع الأدلة.',
            'initial_results_discussion_summary': 'ورشة نقاش مع التدريس والطلبة.',
            'hard_copies_5_delivered_confirmed': '1',
            'electronic_copy_delivered_confirmed': '1',
            'president_data_accuracy_letter': 'خطاب رئيس الجامعة رقم (99/2026) بصحة البيانات',
            f'ind_likert_{self.ind.id}': '5',
            f'ind_justification_{self.ind.id}': 'مستوفٍ بالكامل.',
        })
        self.assertEqual(save_resp.status_code, 302)

        ssr = SelfStudyReport.objects.get(application=self.app)
        self.assertTrue(ssr.hard_copies_5_delivered_confirmed)
        self.assertTrue(ssr.electronic_copy_delivered_confirmed)
        self.assertIn('رئيس الجامعة', ssr.supervisory_committee_names)
        self.assertIn('99/2026', ssr.president_data_accuracy_letter)

        # تسليم التقييم الذاتي لرئيس المجلس ثم إحالته مع تشكيل لجنة التحقق من الجاهزية (رئيس المجلس حصراً)
        self.client.post(reverse('accreditation:phase2_submit_ssr_chairman', args=[self.app.pk]))
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN)

        readiness_chair = User.objects.create_user(
            username='g2_ready_chair', password='p', role=User.Roles.EXTERNAL_REVIEWER,
            first_name='رئيس لجنة الجاهزية', is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED,
        )
        readiness_bm = User.objects.create_user(
            username='g2_ready_bm', password='p', role=User.Roles.BOARD_MEMBER,
            first_name='عضو مجلس بلجنة الجاهزية',
            approval_status=User.ApprovalStatus.APPROVED,
        )

        # حظر مدير عام الاعتماد من تشكيل لجنة التحقق بـ 403
        self.client.force_login(self.dg_acc)
        self.assertEqual(
            self.client.post(reverse('accreditation:phase3_chairman_form_readiness_committee', args=[self.app.pk]), {
                'readiness_chair_user_id': str(readiness_chair.pk),
            }).status_code,
            403,
        )

        # رئيس المجلس يحيل الملف ويشكّل لجنة التحقق من الجاهزية (≤ 30 يوماً)
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase2_chairman_refer_ssr', args=[self.app.pk]), {
            'referral_notes': 'يُحال للجنة التحقق من الجاهزية خلال 30 يوماً.',
            'readiness_chair_user_id': str(readiness_chair.pk),
            'readiness_member_user_ids': [str(readiness_bm.pk)],
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.INITIAL_READINESS_CHECK)
        self.assertTrue(hasattr(self.app, 'readiness_verification_committee'))

        # حظر مدير عام الاعتماد والترخيص بـ 403 من تعبئة أو رفع توصية لجنة التحقق (فصل صلاحيات صارم للمرحلة ب)
        self.client.force_login(self.dg_acc)
        r_dg_blocked = self.client.post(reverse('accreditation:phase3_initial_readiness_check', args=[self.app.pk]), {
            'result': InitialReadinessCheck.ReadinessResult.READY,
            'report_summary': 'محاولة غير مصرح بها من مدير عام الاعتماد.',
        })
        self.assertEqual(r_dg_blocked.status_code, 403)

        # ظهور المهمة تلقائياً في بوابة عضو المجلس (القسم 2) وبوابة المقيم الخارجي
        self.client.force_login(readiness_bm)
        bm_hub = self.client.get(reverse('decisions:board_member_hub') + '?section=2')
        self.assertEqual(bm_hub.status_code, 200)
        self.assertIn(self.app.application_number, bm_hub.content.decode('utf-8'))

        self.client.force_login(readiness_chair)
        rev_hub = self.client.get(reverse('accreditation:reviewer_hub'))
        self.assertEqual(rev_hub.status_code, 200)
        self.assertIn(self.app.application_number, rev_hub.content.decode('utf-8'))

        # رئيس لجنة التحقق المعيّن يرفع توصيته إلى رئيس المجلس
        r_chk = self.client.post(reverse('accreditation:phase3_initial_readiness_check', args=[self.app.pk]), {
            'result': InitialReadinessCheck.ReadinessResult.READY,
            'report_summary': 'استيفاء كامل لمتطلبات الجاهزية.',
            'docs_complete': '1',
            'standards_formally_linked': '1',
            'attachments_verified': '1',
        })
        self.assertEqual(r_chk.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL)
        chk = InitialReadinessCheck.objects.filter(application=self.app, is_draft=False).latest('checked_at')
        self.assertEqual(chk.chairman_approval_status, 'PENDING')

        # حظر غير رئيس المجلس (DG_ACCREDITATION) من اعتماد القرار بـ 403
        self.client.force_login(self.dg_acc)
        decide_url = reverse('accreditation:phase3_chairman_approve_readiness', args=[self.app.pk, chk.pk])
        self.assertEqual(self.client.post(decide_url, {'chairman_action': 'APPROVE'}).status_code, 403)

        # اختبار إرجاع التقرير للجنة للتدقيق ثم التحقق من إمكانية إعادة التعديل في الاستمارة (إصلاح ثغرة السطر 2415)
        self.client.force_login(self.chairman)
        r_ret = self.client.post(decide_url, {
            'chairman_action': 'RETURN_TO_COMMITTEE',
            'chairman_notes': 'يرجى استيفاء توثيق أحد الشواهد الميدانية وإعادة الرفع.',
        })
        self.assertEqual(r_ret.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.INITIAL_READINESS_CHECK)

        self.client.force_login(readiness_chair)
        r_reedit = self.client.post(reverse('accreditation:phase3_readiness_workspace', args=[self.app.pk]), {
            'save_mode': 'FINALIZE',
            'result': InitialReadinessCheck.ReadinessResult.READY,
            'report_summary': 'تم استيفاء ملاحظة رئيس المجلس وإعادة رفع التوصية النهائية.',
        })
        self.assertEqual(r_reedit.status_code, 302)
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL)
        chk = InitialReadinessCheck.objects.filter(application=self.app, is_draft=False).latest('checked_at')
        decide_url = reverse('accreditation:phase3_chairman_approve_readiness', args=[self.app.pk, chk.pk])

        # التحقق من ظهور الطلب في بوابة رئيس المجلس (القسم 2)
        self.client.force_login(self.chairman)
        hub_resp = self.client.get(reverse('decisions:chairman_hub') + '?section=2')
        self.assertEqual(hub_resp.status_code, 200)
        self.assertIn(self.app.application_number, hub_resp.content.decode('utf-8'))

        # رئيس المجلس يعتمد التوصية -> انتقال للمرحلة (ت) لتشكيل فريق المراجعة المكتبية
        r_dec = self.client.post(decide_url, {
            'chairman_action': 'APPROVE',
            'override_result': InitialReadinessCheck.ReadinessResult.READY,
            'chairman_notes': 'يُعتمد السير في استكمال إجراءات الاعتماد والانتقال للمرحلة (ت).',
        })
        self.assertEqual(r_dec.status_code, 302)
        self.app.refresh_from_db()
        chk.refresh_from_db()
        self.assertEqual(chk.chairman_approval_status, 'APPROVED')
        self.assertEqual(self.app.status, ApplicationStatus.PENDING_DESK_REVIEW_TEAM_FORMATION)

    def test_04_stage_b_ineligible_1y_blocks_reapplication(self):
        """قرار رئيس المجلس بعدم الأهلية (INELIGIBLE_1Y) يفعّل حظر إعادة التقدم لعام كامل (ص58)."""
        self.app.status = ApplicationStatus.READINESS_PENDING_CHAIRMAN_APPROVAL
        self.app.save(update_fields=['status'])
        chk = InitialReadinessCheck.objects.create(
            application=self.app,
            checked_by=self.dg_acc,
            result=InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y,
            chairman_approval_status='PENDING',
            report_summary='عدم استيفاء الجاهزية الأساسية.',
            deficiency_notes='نقص حاد في الشواهد والخطط.',
            is_draft=False,
        )

        self.client.force_login(self.chairman)
        decide_url = reverse('accreditation:phase3_chairman_approve_readiness', args=[self.app.pk, chk.pk])
        self.client.post(decide_url, {
            'chairman_action': 'APPROVE',
            'override_result': InitialReadinessCheck.ReadinessResult.INELIGIBLE_1Y,
            'chairman_notes': 'عدم أهلية حالياً — منح فرصة عام كامل.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.INELIGIBLE_1Y_COOLDOWN)

        # محاولة إنشاء طلب اعتماد جديد لنفس المؤسسة والمسار يجب أن تُمنع (لا يُنشأ طلب جديد)
        self.client.force_login(self.qo)
        before_count = AccreditationApplication.objects.count()
        r_new = self.client.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'academic_year': '2026/2027',
            'eligibility_gate_present': '1',
            'has_valid_final_license_confirmed': '1',
            'save_draft': '1',
        })
        self.assertEqual(r_new.status_code, 302)
        self.assertEqual(AccreditationApplication.objects.count(), before_count)
