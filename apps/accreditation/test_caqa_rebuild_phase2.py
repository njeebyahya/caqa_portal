from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User, Notification
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    AccreditationAgreement,
    SelfStudyReport,
)
from apps.institutions.models import Institution, College, AcademicProgram
from apps.operations.models import Invoice
from apps.operations.fee_service import ensure_default_caqa_fee_schedules
from apps.standards.models import AccreditationTrackType


class CAQARebuildPhase2Tests(TestCase):
    """اختبارات المرحلة 2: المسار الكامل للمرحلة الأولى (الأهلية، الدفعة 1 الآلية 30%، قرار رئيس المجلس، الاتفاقية)."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.institution = Institution.objects.create(
            name='جامعة عدن الاختبارية',
            code='AU-P2-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.college = College.objects.create(
            institution=self.institution,
            name='كلية الهندسة وتقنية المعلومات',
        )
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='بكالوريوس هندسة البرمجيات',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )
        self.uni_qo = User.objects.create_user(
            username='p2_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_pres = User.objects.create_user(
            username='p2_pres', password='password123',
            role=User.Roles.UNIVERSITY_PRESIDENT, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='p2_chairman', password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='p2_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='p2_dg_fin', password='password123',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.grievance_judge = User.objects.create_user(
            username='p2_judge', password='password123',
            role=User.Roles.GRIEVANCE_COMMITTEE_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.client = Client()

    def _create_pending_president_app(self, app_num='CAQA-P2-2026-0001'):
        return AccreditationApplication.objects.create(
            application_number=app_num,
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_1,
            status=ApplicationStatus.PENDING_PRESIDENT_APPROVAL,
            has_valid_final_license_confirmed=True,
        )

    def test_01_eligibility_gate_blocks_programmatic_without_first_cohort(self):
        self.client.force_login(self.uni_qo)
        resp = self.client.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.PROGRAMMATIC,
            'program': self.program.pk,
            'academic_year': '2025/2026',
            'eligibility_gate_present': '1',
            'has_valid_final_license_confirmed': '1',
            # بدون إقرار تخريج دفعة أولى
            'submit_official': '1',
        })
        self.assertEqual(resp.status_code, 302)
        self.assertEqual(AccreditationApplication.objects.filter(program=self.program).count(), 0)

        # مع استيفاء الشرطين ينجح إنشاء الطلب
        resp_ok = self.client.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.PROGRAMMATIC,
            'program': self.program.pk,
            'academic_year': '2025/2026',
            'eligibility_gate_present': '1',
            'has_valid_final_license_confirmed': '1',
            'graduated_first_cohort_confirmed': '1',
            'first_cohort_graduation_year': '2024/2025',
            'save_draft': '1',
        })
        self.assertEqual(resp_ok.status_code, 302)
        created_app = AccreditationApplication.objects.filter(program=self.program).first()
        self.assertIsNotNone(created_app)
        self.assertTrue(created_app.has_valid_final_license_confirmed)
        self.assertTrue(created_app.graduated_first_cohort_confirmed)
        self.assertEqual(created_app.first_cohort_graduation_year, '2024/2025')

    def test_02_full_phase1_e2e_president_to_executed_agreement(self):
        app = self._create_pending_president_app('CAQA-P2-2026-E2E')

        # 1. رئيس الجامعة يوقع ويرسل الطلب لرئيس المجلس فقط -> تصدر الدفعة 1 (30%) آلياً
        self.client.force_login(self.uni_pres)
        resp = self.client.post(reverse('accreditation:president_endorse', args=[app.pk]), {
            'confirm_president_signature': '1',
            'president_decree_ref': 'قرار رئاسي 44/2026',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT)
        self.assertTrue(app.president_endorsed)

        inv1 = Invoice.objects.filter(
            application=app,
            installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
        ).first()
        self.assertIsNotNone(inv1)
        self.assertTrue(inv1.is_auto_calculated)
        self.assertEqual(inv1.installment_percentage, 30)
        self.assertTrue(Notification.objects.filter(recipient=self.chairman).exists())

        # منع القاضي من الوصول للوحة المرحلة 1
        self.client.force_login(self.grievance_judge)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase1_console', args=[app.pk])).status_code, 403)

        # 2. الجامعة ترفع إشعار سداد الدفعة الأولى (30%)
        self.client.force_login(self.uni_qo)
        resp = self.client.post(reverse('accreditation:phase1_upload_installment_1', args=[app.pk]), {
            'payment_reference': 'BNK-CAC-2026-7788',
        })
        self.assertEqual(resp.status_code, 302)
        inv1.refresh_from_db()
        self.assertEqual(inv1.payment_reference, 'BNK-CAC-2026-7788')

        # غير المالية ممنوع من اعتماد السداد
        self.client.force_login(self.dg_acc)
        self.assertEqual(
            self.client.post(reverse('accreditation:phase1_finance_verify_installment_1', args=[app.pk]), {'finance_decision': 'CONFIRM'}).status_code,
            403,
        )

        # 3. مدير عام الشؤون المالية يتحقق ويصدر سند الاستلام الإلكتروني (دون تعديل السعر)
        self.client.force_login(self.dg_fin)
        resp = self.client.post(reverse('accreditation:phase1_finance_verify_installment_1', args=[app.pk]), {
            'finance_decision': 'CONFIRM',
            'finance_notes': 'مطابق لكشف البنك المركزي',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        inv1.refresh_from_db()
        self.assertTrue(app.installment_1_cleared)
        self.assertEqual(inv1.status, Invoice.PaymentStatus.PAID)
        self.assertTrue(inv1.receipt_voucher_number.startswith('RV-'))
        self.assertEqual(app.status, ApplicationStatus.PENDING_CHAIRMAN_INITIAL_DECISION)

        # 4. قرار رئيس المجلس المبدئي بالقبول والإحالة لمدير عام الاعتماد والترخيص
        self.client.force_login(self.chairman)
        resp = self.client.post(reverse('accreditation:phase1_chairman_initial_decision', args=[app.pk]), {
            'chairman_decision': 'APPROVE',
            'chairman_notes': 'موافق مبدئياً، يُحال لإعداد الاتفاقية الرسمية.',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_PREPARATION)
        self.assertEqual(app.chairman_initial_decision_by, self.chairman)

        # 5. مدير عام الاعتماد والترخيص يُعدّ الاتفاقية ويعيدها لرئيس المجلس
        self.client.force_login(self.dg_acc)
        resp = self.client.post(reverse('accreditation:phase1_dg_prepare_agreement', args=[app.pk]), {
            'agreement_text': 'نص اتفاقية التقييم والاعتماد الرسمية المعتمدة.',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH)
        agr = AccreditationAgreement.objects.get(application=app)
        self.assertEqual(agr.status, AccreditationAgreement.AgreementStatus.SENT_TO_CHAIRMAN)

        # 6. رئيس المجلس يرسل الاتفاقية للجامعة للمراجعة والتوقيع
        self.client.force_login(self.chairman)
        resp = self.client.post(reverse('accreditation:phase1_chairman_dispatch_agreement', args=[app.pk]))
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        agr.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_UNIVERSITY_SIGN)
        self.assertEqual(agr.status, AccreditationAgreement.AgreementStatus.SENT_TO_UNIVERSITY)

        # 7. مسؤول الجودة يدقق + رئيس الجامعة يوقّع الاتفاقية ويعيدها لرئيس المجلس
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase1_uni_agreement_action', args=[app.pk]), {
            'uni_action': 'REVIEW_NOTE',
            'uni_review_notes': 'تم التدقيق الفني والبنود سليمة.',
        })
        agr.refresh_from_db()
        self.assertEqual(agr.uni_reviewed_by, self.uni_qo)

        # مسؤول الجودة لا يمكنه التوقيع بدلاً من رئيس الجامعة
        self.assertEqual(
            self.client.post(reverse('accreditation:phase1_uni_agreement_action', args=[app.pk]), {
                'uni_action': 'SIGN',
                'confirm_agreement_signature': '1',
            }).status_code,
            403,
        )

        self.client.force_login(self.uni_pres)
        resp = self.client.post(reverse('accreditation:phase1_uni_agreement_action', args=[app.pk]), {
            'uni_action': 'SIGN',
            'confirm_agreement_signature': '1',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        agr.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN)
        self.assertEqual(agr.status, AccreditationAgreement.AgreementStatus.SIGNED_BY_UNIVERSITY)
        self.assertEqual(agr.president_signed_by, self.uni_pres)

        # 8. التوقيع النهائي لرئيس المجلس -> نفاذ الاتفاقية وفتح المرحلة الثانية (التقييم الذاتي)
        self.client.force_login(self.chairman)
        resp = self.client.post(reverse('accreditation:phase1_chairman_final_sign_agreement', args=[app.pk]), {
            'confirm_chairman_final_signature': '1',
        })
        self.assertEqual(resp.status_code, 302)
        app.refresh_from_db()
        agr.refresh_from_db()
        self.assertEqual(agr.status, AccreditationAgreement.AgreementStatus.FULLY_EXECUTED)
        self.assertEqual(app.current_stage, StageChoices.STAGE_2)
        self.assertEqual(app.status, ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION)
        self.assertTrue(SelfStudyReport.objects.filter(application=app).exists())

    def test_03_chairman_rejection_and_finance_receipt_rejection(self):
        app = self._create_pending_president_app('CAQA-P2-2026-REJ')
        self.client.force_login(self.uni_pres)
        self.client.post(reverse('accreditation:president_endorse', args=[app.pk]), {'confirm_president_signature': '1'})

        # رفع سند ثم رفضه من المالية لإعادته للجامعة
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase1_upload_installment_1', args=[app.pk]), {'payment_reference': 'BAD-REF'})
        inv1 = Invoice.objects.get(application=app, installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION)
        orig_amount = inv1.total_amount

        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:phase1_finance_verify_installment_1', args=[app.pk]), {
            'finance_decision': 'REJECT',
            'finance_notes': 'رقم السند غير ظاهر في كشف البنك',
        })
        inv1.refresh_from_db()
        app.refresh_from_db()
        self.assertEqual(inv1.payment_reference, '')
        self.assertEqual(inv1.total_amount, orig_amount)
        self.assertEqual(app.status, ApplicationStatus.PENDING_INSTALLMENT_1_PAYMENT)

        # إعادة الرفع ثم تأكيد المالية ثم رفض رئيس المجلس مع السبب
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase1_upload_installment_1', args=[app.pk]), {'payment_reference': 'GOOD-REF-99'})
        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:phase1_finance_verify_installment_1', args=[app.pk]), {'finance_decision': 'CONFIRM'})

        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase1_chairman_initial_decision', args=[app.pk]), {
            'chairman_decision': 'REJECT',
            'chairman_notes': 'عدم اكتمال قرارات مجلس الجامعة المرفقة.',
        })
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.REJECTED)
        self.assertIn('عدم اكتمال قرارات مجلس الجامعة', app.rejection_reason)
