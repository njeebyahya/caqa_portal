"""
اختبارات المرحلة الثالثة من المواءمة مع دليل نظام الجودة والاعتماد الأكاديمي (أبريل 2022م — ص63–68):
1. الزيارات السبع الرسمية + الزيارة المفاجئة غير المجدولة (قمع الإشعار وإخفاؤها عن الجامعة قبل الاكتمال) + خيار تمديد الزيارة.
2. دورة تجديد الاعتماد الأكاديمي (التقدم في السنة الأخيرة/السابعة، حظر التجديد المبكر، وتحديث الشهادة السابقة إلى SUPERSEDED).
3. ضوابط رفع الاعتماد المشروط (شرط تجاوز نصف المدة، الاحتساب التراكمي عند الترقية، وحظر التمديد لمرة ثانية).
4. مواءمة التظلمات (مُهل 30/30/30 يوماً: تشكيل اللجنة -> 30 يوماً للتقرير -> 30 يوماً لبت المجلس).
"""
from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, Notification
from apps.institutions.models import Institution
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import AccreditationApplication, ApplicationStatus
from apps.decisions.models import (
    AccreditationDecision,
    AccreditationCertificate,
    AccreditationTier,
    CouncilMeeting,
    CouncilBallot,
)
from apps.operations.models import Invoice
from apps.site_visits.models import AccreditationVisitRecord
from apps.surveillance.models import ImprovementSurveillanceCycle
from apps.grievances.models import GrievanceAppeal, GrievanceCommittee
from apps.grievances.services import form_grievance_committee, declare_committee_member_coi, dispatch_evaluation_dossier_to_committee, submit_committee_report


class Guide2022Stage3Tests(TestCase):
    def setUp(self):
        self.uni = Institution.objects.create(
            name='جامعة اختبار المرحلة 3',
            code='UNI-S3-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='صنعاء',
        )
        self.chairman = User.objects.create_user(
            username='s3_chair', password='pw',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='s3_dg_acc', password='pw',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board1 = User.objects.create_user(
            username='s3_board1', password='pw',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.board2 = User.objects.create_user(
            username='s3_board2', password='pw',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.rev = User.objects.create_user(
            username='s3_rev', password='pw',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_pres = User.objects.create_user(
            username='s3_pres', password='pw',
            role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_qa = User.objects.create_user(
            username='s3_qa', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.base_meeting = CouncilMeeting.objects.create(
            meeting_number='CM-S3-BASE',
            meeting_date=timezone.localdate(),
            status=CouncilMeeting.MeetingStatus.COMPLETED,
            chairperson_name='رئيس المجلس',
        )

    def test_01_seven_official_visits_surprise_hiding_and_extension(self):
        self.assertEqual(len(AccreditationVisitRecord.OfficialVisitType.choices), 7)

        c_chair = Client()
        c_chair.force_login(self.chairman)
        today = timezone.localdate()

        # إنشاء زيارة مفاجئة غير مجدولة (ص68) — يجب ألا يصل إشعار للجامعة وتُخفى عن الجامعة قبل اكتمالها
        Notification.objects.filter(recipient=self.uni_pres).delete()
        r = c_chair.post(reverse('site_visits:official_visit_create'), {
            'visit_type': AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED,
            'institution_id': self.uni.pk,
            'timing_context': AccreditationVisitRecord.TimingContext.POST_DECISION,
            'planned_duration_days': 2,
            'start_date': str(today + timedelta(days=1)),
            'end_date': str(today + timedelta(days=3)),
            'objectives_and_scope': 'التحقق المفاجئ من التزام المعامل والمرافق بعد الاعتماد.',
            'visitor_ids': [self.rev.pk],
        })
        self.assertEqual(r.status_code, 302)
        visit = AccreditationVisitRecord.objects.get(visit_type=AccreditationVisitRecord.OfficialVisitType.SURPRISE_UNSCHEDULED)
        self.assertTrue(visit.is_unannounced)
        # لا يوجد أي إشعار للجامعة!
        self.assertEqual(Notification.objects.filter(recipient=self.uni_pres).count(), 0)
        # يوجد إشعار للزائر المكلّف
        self.assertGreaterEqual(Notification.objects.filter(recipient=self.rev).count(), 1)

        # الجامعة لا ترى الزيارة المفاجئة قبل اكتمالها
        c_uni = Client()
        c_uni.force_login(self.uni_pres)
        r_uni_before = c_uni.get(reverse('site_visits:official_visits_registry'))
        self.assertEqual(r_uni_before.status_code, 200)
        self.assertNotContains(r_uni_before, visit.visit_code)

        # تمديد مدة الزيارة (ص67)
        orig_end = visit.end_date
        c_chair.post(reverse('site_visits:official_visit_extend', args=[visit.pk]), {
            'extension_days': 3,
            'extension_reason': 'توسيع نطاق فحص المختبرات السريرية',
        })
        visit.refresh_from_db()
        self.assertEqual(visit.extension_days, 3)
        self.assertEqual(visit.end_date, orig_end + timedelta(days=3))

        # إغلاق وتوثيق الزيارة -> تصبح مرئية بعد الاكتمال
        c_chair.post(reverse('site_visits:official_visit_complete', args=[visit.pk]), {
            'findings_report': 'تمت المعاينة المفاجئة ورصد التزام كامل.',
            'recommendations': 'استمرار السريان.',
        })
        visit.refresh_from_db()
        self.assertEqual(visit.status, AccreditationVisitRecord.RecordStatus.COMPLETED)
        r_uni_after = c_uni.get(reverse('site_visits:official_visits_registry'))
        self.assertContains(r_uni_after, visit.visit_code)

    def test_02_renewal_cycle_window_and_supersede_old_certificate(self):
        today = timezone.localdate()
        # شهادة قديمة صادرة قبل عامين فقط (لم تدخل السنة السابعة بعد)
        app_old = AccreditationApplication.objects.create(
            application_number='CAQA-S3-OLD1',
            institution=self.uni,
            applicant_user=self.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2020-2021',
            status=ApplicationStatus.FULL_ACCREDITATION,
        )
        dec_old = AccreditationDecision.objects.create(
            application=app_old,
            meeting=self.base_meeting,
            decree_number='DEC-OLD-1',
            decision_type=AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            accreditation_tier=AccreditationTier.GOLD,
            decision_date=today - timedelta(days=365 * 2),
            validity_years=7,
            legal_justifications='اعتماد كامل 7 سنوات',
        )
        cert_old = AccreditationCertificate.objects.create(
            decision=dec_old,
            national_registry_code='CAQA-YE-OLD-001',
            issue_date=today - timedelta(days=365 * 2),
            status=AccreditationCertificate.CertificateStatus.ACTIVE,
        )
        self.assertFalse(cert_old.is_in_renewal_window)

        # محاولة تجديد مبكر تُرفض
        c_qa = Client()
        c_qa.force_login(self.uni_qa)
        c_qa.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'academic_year': '2026/2027',
            'is_renewal': '1',
            'renewed_from_certificate_id': cert_old.pk,
            'save_draft': '1',
        })
        self.assertFalse(AccreditationApplication.objects.filter(is_renewal=True).exists())

        # تحريك تاريخ إصدار الشهادة لتدخل السنة السابعة (مرور 6 سنوات + 15 يوماً)
        cert_old.issue_date = today - timedelta(days=365 * 6 + 15)
        cert_old.save(update_fields=['issue_date'])
        self.assertTrue(cert_old.is_in_renewal_window)

        c_qa.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'academic_year': '2026/2027',
            'is_renewal': '1',
            'renewed_from_certificate_id': cert_old.pk,
            'save_draft': '1',
        })
        renew_app = AccreditationApplication.objects.get(is_renewal=True)
        self.assertEqual(renew_app.renewed_from_certificate, cert_old)

        # عند إصدار الشهادة الجديدة في المرحلة 6 -> الشهادة القديمة تتحول تلقائياً إلى SUPERSEDED
        from apps.operations.fee_service import issue_installment_invoice, confirm_invoice_payment
        renew_app.status = ApplicationStatus.PENDING_INSTALLMENT_3_PAYMENT
        renew_app.save()
        inv3 = issue_installment_invoice(renew_app, Invoice.InstallmentStage.INSTALLMENT_3_CERTIFICATE)
        inv3.payment_reference = 'BNK-REN-3'
        inv3.save(update_fields=['payment_reference'])
        confirm_invoice_payment(inv3, self.chairman, notes='براءة ذمة نهائية للتجديد')
        AccreditationDecision.objects.create(
            application=renew_app,
            meeting=self.base_meeting,
            decree_number='DEC-REN-NEW',
            decision_type=AccreditationDecision.DecisionType.FULL_ACCREDITATION,
            accreditation_tier=AccreditationTier.DIAMOND,
            decision_date=today,
            validity_years=7,
            legal_justifications='تجديد اعتماد ماسي',
        )
        c_chair = Client()
        c_chair.force_login(self.chairman)
        c_chair.post(reverse('accreditation:phase6_issue_certificate', args=[renew_app.pk]))
        cert_old.refresh_from_db()
        self.assertEqual(cert_old.status, AccreditationCertificate.CertificateStatus.SUPERSEDED)

    def test_03_conditional_lift_half_duration_cumulative_and_no_second_extension(self):
        today = timezone.localdate()
        app = AccreditationApplication.objects.create(
            application_number='CAQA-S3-COND',
            institution=self.uni,
            applicant_user=self.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2025-2026',
            status=ApplicationStatus.CONDITIONAL_ACCREDITATION,
        )
        # قرار فضي مشروط (4 سنوات) صدر منذ 6 أشهر فقط (أقل من نصف المدة = سنتين)
        dec = AccreditationDecision.objects.create(
            application=app,
            meeting=self.base_meeting,
            decree_number='DEC-COND-4Y',
            decision_type=AccreditationDecision.DecisionType.CONDITIONAL_ACCREDITATION,
            accreditation_tier=AccreditationTier.SILVER,
            decision_date=today - timedelta(days=180),
            validity_years=4,
            legal_justifications='اعتماد فضي مشروط 4 سنوات',
        )
        self.assertFalse(dec.is_eligible_for_conditional_lift)

        # الجامعة تُمنع من طلب رفع المشروط قبل نصف المدة
        c_pres = Client()
        c_pres.force_login(self.uni_pres)
        c_pres.post(reverse('surveillance:cycle_request_conditional_lift', args=[dec.pk]), {
            'lift_justification': 'طلب مبكر',
        })
        self.assertFalse(AccreditationVisitRecord.objects.filter(
            application=app, visit_type=AccreditationVisitRecord.OfficialVisitType.CONDITIONAL_LIFT
        ).exists())

        # بعد مرور سنتين و10 أيام (تجاوز نصف مدة الـ 4 سنوات) -> يُقبل الطلب وتُسجل زيارة CONDITIONAL_LIFT
        dec.decision_date = today - timedelta(days=365 * 2 + 10)
        dec.save(update_fields=['decision_date'])
        self.assertTrue(dec.is_eligible_for_conditional_lift)
        self.assertEqual(dec.compute_cumulative_remaining_years_for_upgrade(today), 5)  # 7 - 2 = 5 سنوات متبقية

        c_pres.post(reverse('surveillance:cycle_request_conditional_lift', args=[dec.pk]), {
            'lift_justification': 'تم استيفاء كافة الشروط بعد مرور سنتين',
        })
        self.assertTrue(AccreditationVisitRecord.objects.filter(
            application=app, visit_type=AccreditationVisitRecord.OfficialVisitType.CONDITIONAL_LIFT
        ).exists())

        # اختبار حظر التمديد لمرة ثانية على الاعتماد المشروط (ص64)
        meeting = CouncilMeeting.objects.create(
            meeting_number='CM-S3-EXT',
            meeting_date=today,
            status=CouncilMeeting.MeetingStatus.COMPLETED,
            chairperson_name='رئيس المجلس',
        )
        ballot = CouncilBallot.objects.create(
            meeting=meeting,
            application=app,
            status=CouncilBallot.BallotStatus.CLOSED,
            votes_approve_count=3,
        )
        cycle = ImprovementSurveillanceCycle.objects.create(
            decision=dec,
            cycle_number='IMP-S3-001',
            plan_due_date=today + timedelta(days=30),
            current_stage=ImprovementSurveillanceCycle.Stage.STAGE_5_COMPARATIVE_ANALYSIS,
            extension_count=1,  # مُدّد مرة سابقة بالفعل!
            docketed_meeting=meeting,
            docketed_ballot=ballot,
        )
        c_chair = Client()
        c_chair.force_login(self.chairman)
        c_chair.post(reverse('surveillance:cycle_final_decision', args=[cycle.pk]), {
            'final_outcome': ImprovementSurveillanceCycle.FinalOutcome.EXTEND_WITH_FINAL_WARNING,
            'extension_days': '90',
        })
        cycle.refresh_from_db()
        # تم رفض التمديد الثاني وبقي العداد 1!
        self.assertEqual(cycle.extension_count, 1)

    def test_04_grievance_official_30_30_30_deadlines(self):
        today = timezone.localdate()
        app = AccreditationApplication.objects.create(
            application_number='CAQA-S3-GRV',
            institution=self.uni,
            applicant_user=self.uni_qa,
            track=AccreditationTrackType.INSTITUTIONAL,
            academic_year='2026-2027',
            status=ApplicationStatus.DENIED,
        )
        dec = AccreditationDecision.objects.create(
            application=app,
            meeting=self.base_meeting,
            decree_number='DEC-GRV-S3',
            decision_type=AccreditationDecision.DecisionType.DENIED,
            decision_date=today,
            validity_years=0,
            legal_justifications='رفض',
        )
        grv = GrievanceAppeal.objects.create(
            grievance_number='GRV-S3-001',
            institution=self.uni,
            decision=dec,
            submitted_by=self.uni_pres,
            ground_category=GrievanceAppeal.GroundCategory.STANDARD_MISAPPLICATION,
            petition_summary='اعتراض موضوعي',
            status=GrievanceAppeal.AppealStatus.SENT_TO_CHAIRMAN,
        )
        committee = form_grievance_committee(
            chairman_user=self.chairman,
            grievance=grv,
            chairperson_user=self.board1,
            member_pks=[self.board2.pk],
        )
        self.assertEqual(committee.committee_report_deadline, today + timedelta(days=30))

        for m in committee.members.all():
            declare_committee_member_coi(committee_member_record=m, coi_statement='إقرار نزاهة')
        grv.refresh_from_db()
        dispatch_evaluation_dossier_to_committee(grievance=grv, dispatcher=self.chairman)
        submit_committee_report(
            committee=committee,
            submitter=self.board1,
            recommendation=GrievanceCommittee.CommitteeRecommendation.REJECT_APPEAL_ON_MERITS,
            reasoned_opinion='سلامة الإجراءات',
        )
        committee.refresh_from_db()
        self.assertEqual(committee.council_ruling_deadline, today + timedelta(days=30))
