from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User, Notification
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    SelfStudyReport,
    SelfStudyIndicatorResponse,
    EvidenceDocument,
    TechnicalSupportEngagement,
    TechnicalSupportActivity,
)
from apps.institutions.models import Institution
from apps.operations.models import FeeSchedule, Invoice
from apps.operations.fee_service import ensure_default_caqa_fee_schedules
from apps.standards.models import AccreditationTrackType, StandardCategory, StandardIndicator


class CAQARebuildPhase3Tests(TestCase):
    """اختبارات المرحلة 3: التقييم الذاتي المدمج مع الشواهد + مسار الدعم الفني الاختياري الكامل + التسليم لرئيس المجلس."""

    def setUp(self):
        ensure_default_caqa_fee_schedules()
        self.institution = Institution.objects.create(
            name='جامعة تعز الاختبارية',
            code='TU-P3-TEST',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
        )
        self.category = StandardCategory.objects.create(
            track=AccreditationTrackType.INSTITUTIONAL,
            code='P3-STD-01',
            title='معيار الرسالة والحوكمة الاختباري',
            order=1,
            is_active=True,
        )
        self.indicator = StandardIndicator.objects.create(
            category=self.category,
            code='P3-IND-1.1',
            title='توافر رسالة وأهداف استراتيجية معتمدة ومنشورة',
            order=1,
        )
        self.uni_qo = User.objects.create_user(
            username='p3_qo', password='password123',
            role=User.Roles.INSTITUTION_OFFICER, institution=self.institution,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='p3_chairman', password='password123',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board_member = User.objects.create_user(
            username='p3_board', password='password123',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='p3_dg_acc', password='password123',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='p3_dg_fin', password='password123',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.ts_expert = User.objects.create_user(
            username='p3_expert', password='password123',
            role=User.Roles.EXTERNAL_REVIEWER, is_certified_evaluator=True,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.judge = User.objects.create_user(
            username='p3_judge', password='password123',
            role=User.Roles.GRIEVANCE_COMMITTEE_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-P3-2026-0001',
            track=AccreditationTrackType.INSTITUTIONAL,
            institution=self.institution,
            applicant_user=self.uni_qo,
            current_stage=StageChoices.STAGE_2,
            status=ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            has_valid_final_license_confirmed=True,
            installment_1_cleared=True,
        )
        self.client = Client()

    def test_01_unified_ssr_inline_evidence_and_grievance_isolation(self):
        # عزل القاضي عن المرحلة الثانية
        self.client.force_login(self.judge)
        self.assertEqual(self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk])).status_code, 403)

        # مسؤول الجودة يفتح المساحة المدمجة ويحفظ المؤشر + الشاهد في خطوة واحدة
        self.client.force_login(self.uni_qo)
        resp_get = self.client.get(reverse('accreditation:caqa_phase2_workspace', args=[self.app.pk]))
        self.assertEqual(resp_get.status_code, 200)

        fake_pdf = SimpleUploadedFile('mission_charter.pdf', b'%PDF-1.4 mission evidence content', content_type='application/pdf')
        resp_post = self.client.post(reverse('accreditation:phase2_save_indicator_evidence', args=[self.app.pk]), {
            'action_type': 'SAVE_INDICATOR',
            'indicator_id': self.indicator.pk,
            'compliance_level': SelfStudyIndicatorResponse.ComplianceLevel.MET,
            'justification': 'الرسالة معتمدة بقرار مجلس الجامعة ومنشورة رسمياً.',
            'strengths': 'مشاركة مجتمعية في الصياغة',
            'evidence_title': 'قرار مجلس الجامعة باعتماد الرسالة',
            'evidence_file': fake_pdf,
        })
        self.assertEqual(resp_post.status_code, 302)

        self.app.refresh_from_db()
        self.assertEqual(self.app.status, ApplicationStatus.SELF_EVALUATION_IN_PROGRESS)
        ssr = SelfStudyReport.objects.get(application=self.app)
        self.assertTrue(SelfStudyIndicatorResponse.objects.filter(report=ssr, indicator=self.indicator).exists())
        ev = EvidenceDocument.objects.filter(application=self.app, indicator=self.indicator).first()
        self.assertIsNotNone(ev)
        self.assertTrue(len(ev.sha256_hash) == 64)

    def test_02_full_technical_support_track_coi_firewall_and_ssr_submission(self):
        # 1. إعداد مؤشر وشاهد أولاً
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase2_save_indicator_evidence', args=[self.app.pk]), {
            'action_type': 'SAVE_INDICATOR',
            'indicator_id': self.indicator.pk,
            'compliance_level': SelfStudyIndicatorResponse.ComplianceLevel.PARTIALLY_MET,
            'justification': 'تحتاج بعض الملاحق لاستكمال.',
            'evidence_title': 'مسودة الخطة الاستراتيجية',
            'evidence_url': 'https://example.edu.ye/plan',
        })

        # 2. الجامعة تطلب الدعم الفني الاختياري -> يصدر الرسم الثابت المنفصل آلياً
        resp_req = self.client.post(reverse('accreditation:tech_support_request', args=[self.app.pk]), {
            'request_letter_text': 'نطلب مساندة فريق الدعم الفني بالمجلس لتدريب فرق الجودة وتدقيق الشواهد.',
        })
        self.assertEqual(resp_req.status_code, 302)
        eng = TechnicalSupportEngagement.objects.get(application=self.app)
        self.assertEqual(eng.status, TechnicalSupportEngagement.EngagementStatus.FEE_PENDING)
        self.assertIsNotNone(eng.fee_invoice)
        self.assertEqual(eng.fee_invoice.fee_schedule.fee_category, FeeSchedule.FeeCategory.TECHNICAL_SUPPORT)

        # منع تسليم التقييم الذاتي أثناء وجود مسار دعم فني مفتوح لم يكتمل بعد
        self.client.post(reverse('accreditation:phase2_submit_ssr_chairman', args=[self.app.pk]))
        self.app.refresh_from_db()
        self.assertNotEqual(self.app.status, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN)

        # 3. رفع سند السداد + مطابقة المالية
        self.client.post(reverse('accreditation:tech_support_upload_receipt', args=[eng.pk]), {
            'payment_reference': 'TS-BNK-2026-5511',
        })
        self.client.force_login(self.dg_fin)
        self.client.post(reverse('accreditation:tech_support_finance_verify', args=[eng.pk]), {
            'finance_notes': 'تمت مطابقة رسم الدعم الفني الثابت.',
        })
        eng.refresh_from_db()
        self.assertTrue(eng.fee_cleared)
        self.assertEqual(eng.fee_invoice.status, Invoice.PaymentStatus.PAID)

        # 4. رئيس المجلس يبرم اتفاقية الدعم الفني ويشكّل الفريق (رفض رئيس من غير أعضاء المجلس أولاً)
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:tech_support_form_team', args=[eng.pk]), {
            'team_chair_id': self.ts_expert.pk,  # ليس رئيس/عضو مجلس -> يُرفض
            'member_ids': [self.dg_acc.pk],
        })
        eng.refresh_from_db()
        self.assertIsNone(eng.team_chair)

        # اختيار عضو مجلس رئيساً + خبير عضواً -> ينجح ويُفعّل جدار تضارب المصالح
        self.client.post(reverse('accreditation:tech_support_form_team', args=[eng.pk]), {
            'team_chair_id': self.board_member.pk,
            'member_ids': [self.ts_expert.pk],
        })
        eng.refresh_from_db()
        self.assertEqual(eng.status, TechnicalSupportEngagement.EngagementStatus.IN_PROGRESS)
        self.assertEqual(eng.team_chair, self.board_member)
        conflicted = TechnicalSupportEngagement.get_conflicted_user_ids(self.app)
        self.assertIn(self.board_member.id, conflicted)
        self.assertIn(self.ts_expert.id, conflicted)

        # 5. توثيق الأنشطة الثلاثة (نزول ميداني + ورشة + استشارة) ثم إغلاق الدعم الفني
        self.client.force_login(self.board_member)
        for act_type, title in [
            (TechnicalSupportActivity.ActivityType.FIELD_VISIT, 'نزول ميداني تشخيصي للكلية'),
            (TechnicalSupportActivity.ActivityType.TRAINING_WORKSHOP, 'ورشة تدريبية حول الشواهد'),
            (TechnicalSupportActivity.ActivityType.CONSULTATION, 'استشارة فنية لقيادة الجامعة'),
        ]:
            self.client.post(reverse('accreditation:tech_support_add_activity', args=[eng.pk]), {
                'activity_type': act_type,
                'title': title,
                'summary': 'تنفيذ النشاط بنجاح وتحديد نقاط التطوير.',
                'recommendations': 'استكمال محاضر الجودة قبل التسليم.',
            })
        self.assertEqual(eng.activities.count(), 3)

        self.client.post(reverse('accreditation:tech_support_complete', args=[eng.pk]), {
            'completion_report': 'اكتمل التأهيل والدعم الفني بنجاح.',
        })
        eng.refresh_from_db()
        self.assertEqual(eng.status, TechnicalSupportEngagement.EngagementStatus.COMPLETED)

        # 6. الآن يسلم مسؤول الجودة ملف التقييم الذاتي والشواهد رسمياً إلى رئيس المجلس
        self.client.force_login(self.uni_qo)
        self.client.post(reverse('accreditation:phase2_submit_ssr_chairman', args=[self.app.pk]))
        self.app.refresh_from_db()
        ssr = SelfStudyReport.objects.get(application=self.app)
        self.assertTrue(ssr.is_locked)
        self.assertEqual(self.app.status, ApplicationStatus.SSR_SUBMITTED_TO_CHAIRMAN)
        self.assertTrue(Notification.objects.filter(recipient=self.chairman).exists())

        # غير رئيس المجلس ممنوع من إحالة التقييم الذاتي
        self.client.force_login(self.dg_acc)
        self.assertEqual(
            self.client.post(reverse('accreditation:phase2_chairman_refer_ssr', args=[self.app.pk])).status_code,
            403,
        )

        # 7. رئيس المجلس يحيل الملف لمدير عام الاعتماد والترخيص -> بدء المرحلة الثالثة
        self.client.force_login(self.chairman)
        self.client.post(reverse('accreditation:phase2_chairman_refer_ssr', args=[self.app.pk]), {
            'referral_notes': 'يُحال لمدير عام الاعتماد والترخيص للفحص الأولي للجاهزية.',
        })
        self.app.refresh_from_db()
        self.assertEqual(self.app.current_stage, StageChoices.STAGE_3)
        self.assertEqual(self.app.status, ApplicationStatus.INITIAL_READINESS_CHECK)
        self.assertTrue(Notification.objects.filter(recipient=self.dg_acc).exists())
