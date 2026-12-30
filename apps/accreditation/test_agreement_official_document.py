"""
اختبارات الوثيقة الرسمية المطوّرة لـ «اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي»:
1. الصياغة الافتراضية المحدثة ذات البنود الثمانية (أولاً حتى ثامناً).
2. صفحة العرض والطباعة الرسمية (A4 / PDF) وعزل الصلاحيات (403 لغير المخولين).
3. تحميل ملف Word (.doc) وتحميل نسخة HTML.
4. حفظ نسخة رسمية مباشرة في «مكتبتي الخاصة» (UserDocument) مع سجل تدقيق.
"""
from datetime import timedelta
from django.test import TestCase, Client
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User, UserDocument, AuditLog
from apps.institutions.models import Institution, College, AcademicProgram
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    StageChoices,
    AccreditationAgreement,
)
from apps.accreditation.caqa_phase1_views import build_default_agreement_text


class OfficialAgreementDocumentTests(TestCase):
    def setUp(self):
        self.uni = Institution.objects.create(
            name='جامعة صنعاء للاختبار',
            code='SU-AGR-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='أمانة العاصمة',
            city='صنعاء',
            address='شارع الدائري الغربي',
            president_name='أ.د. القاسم محمد عباس',
        )
        self.other_uni = Institution.objects.create(
            name='جامعة أخرى معزولة',
            code='OTH-AGR-02',
            institution_type=Institution.InstitutionType.PRIVATE_UNIVERSITY,
            governorate='تعز',
        )
        self.college = College.objects.create(institution=self.uni, name='كلية الحاسوب وتقنية المعلومات')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            name='هندسة البرمجيات',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
        )

        self.chairman = User.objects.create_user(
            username='agr_chair', password='pw',
            first_name='أحمد', last_name='الهبوب',
            academic_title='أ.د.',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_pres = User.objects.create_user(
            username='agr_pres', password='pw',
            first_name='القاسم', last_name='عباس',
            academic_title='أ.د.',
            role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.uni_qo = User.objects.create_user(
            username='agr_qo', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.other_qo = User.objects.create_user(
            username='agr_other_qo', password='pw',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.other_uni,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.judge = User.objects.create_user(
            username='agr_judge', password='pw',
            role=User.Roles.GRIEVANCE_COMMITTEE_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

        self.app = AccreditationApplication.objects.create(
            application_number='CAQA-AGR-TEST-001',
            institution=self.uni,
            college=self.college,
            program=self.program,
            applicant_user=self.uni_qo,
            track=AccreditationTrackType.PROGRAMMATIC,
            academic_year='2026/2027',
            current_stage=StageChoices.STAGE_1,
            status=ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION,
            president_endorsed=True,
            president_endorsed_by=self.uni_pres,
            chairman_initial_decision_by=self.chairman,
        )
        now = timezone.now()
        self.agr = AccreditationAgreement.objects.create(
            application=self.app,
            agreement_number='CAQA-AGR-2026-0099',
            agreement_text=build_default_agreement_text(self.app, duration_months=9),
            duration_months=9,
            status=AccreditationAgreement.AgreementStatus.FULLY_EXECUTED,
            prepared_by=self.chairman,
            prepared_at=now,
            president_signed_by=self.uni_pres,
            president_signed_at=now,
            chairman_signed_by=self.chairman,
            chairman_signed_at=now,
            expires_at=timezone.localdate() + timedelta(days=270),
        )

    def test_01_default_text_and_phase1_console_contain_all_8_official_clauses(self):
        txt = self.agr.agreement_text
        for clause in [
            'اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي',
            'أولاً: أطراف الاتفاقية',
            'ثانياً: التمهيد',
            'ثالثاً: موضوع الاتفاقية',
            'رابعاً: مدة الاتفاقية',
            'خامساً: التزامات المجلس',
            'سادساً: التزامات المؤسسة',
            'سابعاً: انتهاء الاتفاقية',
            'ثامناً: التوقيعات',
        ]:
            self.assertIn(clause, txt)

        c = Client()
        c.force_login(self.uni_qo)
        r = c.get(reverse('accreditation:caqa_phase1_console', args=[self.app.pk]))
        self.assertEqual(r.status_code, 200)
        self.assertContains(r, 'اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي')
        self.assertContains(r, 'CAQA-AGR-2026-0099')
        self.assertContains(r, 'تحميل Word')
        self.assertContains(r, 'حفظ بمكتبتي')

    def test_02_official_document_print_word_html_save_library_and_access_control(self):
        doc_url = reverse('accreditation:phase1_agreement_document', args=[self.app.pk])
        save_url = reverse('accreditation:phase1_agreement_save_library', args=[self.app.pk])

        # عزل الصلاحيات: جامعة أخرى والقاضي يُمنعان (403)
        for blocked_user in (self.other_qo, self.judge):
            cb = Client()
            cb.force_login(blocked_user)
            self.assertEqual(cb.get(doc_url).status_code, 403)
            self.assertEqual(cb.post(save_url).status_code, 403)

        # العرض الرسمي A4 للجامعة المخوّلة
        c = Client()
        c.force_login(self.uni_pres)
        r_view = c.get(doc_url)
        self.assertEqual(r_view.status_code, 200)
        for expected in [
            'الجمهورية اليمنية',
            'اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي',
            'CAQA-AGR-2026-0099',
            'أولاً: أطراف الاتفاقية',
            'ثانياً: التمهيد',
            'ويعد هذا التمهيد جزءاً لا يتجزأ من الاتفاقية.',
            'ثالثاً: موضوع الاتفاقية',
            'كلية الحاسوب وتقنية المعلومات',
            'رابعاً: مدة الاتفاقية',
            'خامساً: التزامات المجلس',
            'سادساً: التزامات المؤسسة',
            'سابعاً: انتهاء الاتفاقية',
            'ثامناً: التوقيعات',
            'أمانة العاصمة — صنعاء — شارع الدائري الغربي',
            'موقّعة ومختومة إلكترونياً',
        ]:
            self.assertContains(r_view, expected)

        # تحميل Word (.doc)
        r_doc = c.get(f'{doc_url}?download=doc')
        self.assertEqual(r_doc.status_code, 200)
        self.assertIn('application/msword', r_doc['Content-Type'])
        self.assertIn('CAQA-AGR-2026-0099.doc', r_doc['Content-Disposition'])
        self.assertIn('اتفاقية تقديم الدعم الفني للتأهل للاعتماد الأكاديمي', r_doc.content.decode('utf-8-sig'))

        # تحميل HTML
        r_html = c.get(f'{doc_url}?download=html')
        self.assertEqual(r_html.status_code, 200)
        self.assertIn('CAQA-AGR-2026-0099.html', r_html['Content-Disposition'])

        # حفظ في مكتبتي الخاصة (UserDocument)
        r_save = c.post(save_url)
        self.assertEqual(r_save.status_code, 302)
        saved_doc = UserDocument.objects.filter(owner=self.uni_pres).first()
        self.assertIsNotNone(saved_doc)
        self.assertIn('CAQA-AGR-2026-0099', saved_doc.title)
        self.assertTrue(bool(saved_doc.file))
        self.assertTrue(AuditLog.objects.filter(action='AGREEMENT_SAVED_TO_LIBRARY', target_id=saved_doc.pk).exists())
