from django.core.files.uploadedfile import SimpleUploadedFile
from django.test import TestCase, Client
from django.urls import reverse

from apps.accounts.models import User
from apps.institutions.models import Institution, College, Department, AcademicProgram
from apps.standards.models import AccreditationTrackType
from apps.accreditation.models import (
    AccreditationApplication,
    ApplicationStatus,
    AccreditationAgreement,
    ApplicationEligibilityAttachment,
)
from apps.operations.models import Invoice


class Stage1OrganizedFlowAgreementAndLogoTests(TestCase):
    def setUp(self):
        self.inst = Institution.objects.create(
            name='جامعة ذمار',
            name_en='Thamar University',
            code='THU-TEST-01',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            structure_type=Institution.StructureType.SINGLE_COLLEGE,
            governorate='ذمار',
            city='ذمار',
            decree_number='قرار جمهوري رقم (12) لسنة 1996',
            official_email='info@tu.edu.ye',
            official_phone='06500000',
            president_name='أ.د. رئيس جامعة ذمار',
        )
        self.college = College.objects.create(institution=self.inst, name='كلية الطب والعلوم الصحية')
        self.dept = Department.objects.create(college=self.college, name='قسم الصيدلة')
        self.program = AcademicProgram.objects.create(
            college=self.college,
            department=self.dept,
            name='بكالوريوس الصيدلة العامة',
            degree_level=AcademicProgram.DegreeLevel.BACHELOR,
            study_duration_years=5,
            total_credit_hours=165,
            approved_seat_capacity=120,
        )

        self.qo = User.objects.create_user(
            username='s1_qo', password='TestPassword123!',
            first_name='د. مسؤول', last_name='الجودة',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.president = User.objects.create_user(
            username='s1_pres', password='TestPassword123!',
            first_name='أ.د. رئيس', last_name='جامعة ذمار',
            role=User.Roles.UNIVERSITY_PRESIDENT,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='s1_chair', password='TestPassword123!',
            first_name='أ.د. عادل محمد', last_name='المطري',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_acc = User.objects.create_user(
            username='s1_dg_acc', password='TestPassword123!',
            first_name='د. مدير عام', last_name='الاعتماد',
            role=User.Roles.DG_ACCREDITATION,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        self.dg_fin = User.objects.create_user(
            username='s1_dg_fin', password='TestPassword123!',
            first_name='أ. مدير عام', last_name='المالية',
            role=User.Roles.DG_FINANCE_ADMIN,
            approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

    def test_programmatic_profile_attachments_and_full_organized_stage1_flow(self):
        c = Client()

        # 0. Login page renders unified official CAQA logo
        r_login = c.get(reverse('accounts:login'))
        self.assertEqual(r_login.status_code, 200)
        self.assertIn('caqa_official_logo.png', r_login.content.decode('utf-8'))

        # 1. Quality Officer creates programmatic application with Program Profile (15 fields) + Multiple Attachments
        c.force_login(self.qo)
        att_license = SimpleUploadedFile('final_license.pdf', b'%PDF-1.4 final license', content_type='application/pdf')
        att_cohort = SimpleUploadedFile('first_cohort.pdf', b'%PDF-1.4 cohort proof', content_type='application/pdf')
        att_qa = SimpleUploadedFile('internal_qa_manual.pdf', b'%PDF-1.4 qa manual', content_type='application/pdf')

        r_create = c.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.PROGRAMMATIC,
            'academic_year': '2026/2027',
            'program': str(self.program.pk),
            'profile_program_name': 'بكالوريوس الصيدلة العامة',
            'profile_department_name': 'قسم الصيدلة',
            'profile_college_name': 'كلية الطب والعلوم الصحية',
            'profile_university_name': 'جامعة ذمار',
            'profile_initial_license_ref_date': 'قرار وزاري رقم 55 لسنة 2015',
            'profile_program_start_date': '2016/2017',
            'profile_study_duration': '5 سنوات',
            'profile_study_system': 'نظام الساعات المعتمدة',
            'profile_total_credit_hours': '165',
            'profile_study_language': 'الإنجليزية / العربية',
            'profile_certificate_title': 'بكالوريوس في الصيدلة العامة',
            'profile_graduated_cohorts_count': '6 دفع متخرجة',
            'profile_seat_capacity': '120',
            'profile_self_eval_date': 'أكتوبر 2026م',
            'profile_address': 'ذمار — الشارع العام',
            'eligibility_gate_present': '1',
            'has_valid_final_license_confirmed': '1',
            'graduated_first_cohort_confirmed': '1',
            'first_cohort_graduation_year': '2020/2021',
            'att_final_license': att_license,
            'att_final_license_ref': 'LIC-FINAL-99',
            'att_first_cohort_proof': att_cohort,
            'att_internal_qa_manual': att_qa,
            'submit_official': '1',
        })
        self.assertEqual(r_create.status_code, 302)
        app = AccreditationApplication.objects.order_by('-pk').first()
        self.assertIsNotNone(app)
        self.assertEqual(app.status, ApplicationStatus.PENDING_PRESIDENT_APPROVAL)
        self.assertEqual(app.program_profile_data.get('graduated_cohorts_count'), '6 دفع متخرجة')
        self.assertEqual(ApplicationEligibilityAttachment.objects.filter(application=app).count(), 3)

        # Report renders Program Profile + Attachments + Unified Logo
        r_rep = c.get(reverse('accreditation:application_report', kwargs={'pk': app.pk}))
        self.assertEqual(r_rep.status_code, 200)
        rep_html = r_rep.content.decode('utf-8')
        self.assertIn('بروفايل البرنامج الأكاديمي الرسمي', rep_html)
        self.assertIn('6 دفع متخرجة', rep_html)
        self.assertIn('LIC-FINAL-99', rep_html)
        self.assertIn('caqa_official_logo.png', rep_html)

        # 2. University President endorses -> goes to Council Chairman FIRST (NO invoice yet!)
        c.force_login(self.president)
        r_pres = c.post(reverse('accreditation:president_endorse', kwargs={'pk': app.pk}), {
            'president_decree_ref': 'تفويض رئيس الجامعة رقم 77/2026',
            'confirm_president_signature': '1',
        })
        self.assertEqual(r_pres.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_CHAIRMAN_REFERRAL_TO_DG)
        self.assertFalse(Invoice.objects.filter(application=app).exists())

        # RBAC check: DG Accreditation CANNOT refer on behalf of Chairman
        c.force_login(self.dg_acc)
        self.assertEqual(
            c.post(reverse('accreditation:phase1_chairman_refer_dg', kwargs={'pk': app.pk})).status_code,
            403,
        )

        # 3. Council Chairman FIRST refers application to DG Accreditation
        c.force_login(self.chairman)
        r_ref = c.post(reverse('accreditation:phase1_chairman_refer_dg', kwargs={'pk': app.pk}), {
            'chairman_referral_notes': 'يُحال لمدير عام الاعتماد للفحص والموافقة والتوقيع.',
        })
        self.assertEqual(r_ref.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_DG_APPLICATION_REVIEW)
        self.assertEqual(app.chairman_referred_to_dg_by_id, self.chairman.pk)

        # RBAC check: Chairman CANNOT approve/sign DG step
        self.assertEqual(
            c.post(reverse('accreditation:phase1_dg_review_sign', kwargs={'pk': app.pk}), {
                'dg_decision': 'APPROVE', 'confirm_dg_signature': '1',
            }).status_code,
            403,
        )

        # 4. DG Accreditation reviews report & approves + signs application
        c.force_login(self.dg_acc)
        r_hub_dg = c.get('/accreditation/dg-accreditation-hub/?section=3')
        self.assertEqual(r_hub_dg.status_code, 200)
        self.assertIn(app.application_number, r_hub_dg.content.decode('utf-8'))

        r_dg = c.post(reverse('accreditation:phase1_dg_review_sign', kwargs={'pk': app.pk}), {
            'dg_decision': 'APPROVE',
            'dg_review_notes': 'مستوفٍ لجميع الشروط والملاحق، أوافق وأوقّع.',
            'confirm_dg_signature': '1',
        })
        self.assertEqual(r_dg.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_CHAIRMAN_FINAL_APP_SIGN)
        self.assertTrue(app.dg_app_approved)
        self.assertEqual(app.dg_app_signed_by_id, self.dg_acc.pk)

        # 5. Council Chairman FINAL signs application -> triggers Agreement Preparation + Installment 1 (30%) invoice!
        c.force_login(self.chairman)
        r_ch_final = c.post(reverse('accreditation:phase1_chairman_final_app_sign', kwargs={'pk': app.pk}), {
            'chairman_decision': 'APPROVE',
            'chairman_notes': 'معتمد نهائياً — تُعدّ الاتفاقية.',
            'confirm_chairman_app_signature': '1',
        })
        self.assertEqual(r_ch_final.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_PREPARATION)
        inst1 = Invoice.objects.filter(
            application=app,
            installment_stage=Invoice.InstallmentStage.INSTALLMENT_1_APPLICATION,
        ).first()
        self.assertIsNotNone(inst1)

        # 6. DG Accreditation prepares Agreement via UPLOADED file option + PDF metadata
        c.force_login(self.dg_acc)
        agr_pdf = SimpleUploadedFile('custom_agreement.pdf', b'%PDF-1.4 official uploaded agreement', content_type='application/pdf')
        r_agr = c.post(reverse('accreditation:phase1_dg_prepare_agreement', kwargs={'pk': app.pk}), {
            'agreement_source': AccreditationAgreement.AgreementSource.UPLOADED,
            'duration_months': '9',
            'hijri_date_label': 'الأربعاء 12 ربيع ثاني 1448هـ',
            'covered_programs_label': 'بكالوريوس (الصيدلة العامة)',
            'total_fee_words_ar': 'ثلاثة ملايين ريال يمني للبرنامج الواحد',
            'uploaded_agreement_file': agr_pdf,
        })
        self.assertEqual(r_agr.status_code, 302)
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_CHAIRMAN_DISPATCH)
        agr = app.agreement
        self.assertTrue(agr.is_uploaded_mode)

        # Agreement official document renders both uploaded viewer AND PDF-matched letterhead/sidebars
        r_agr_doc = c.get(reverse('accreditation:phase1_agreement_document', kwargs={'pk': app.pk}))
        self.assertEqual(r_agr_doc.status_code, 200)
        agr_html = r_agr_doc.content.decode('utf-8')
        self.assertIn('رؤيتنا', agr_html)
        self.assertIn('رسالتنا', agr_html)
        self.assertIn('قيمنا', agr_html)
        self.assertIn('شارع الزبيري', agr_html)
        self.assertIn('caqa_official_logo.png', agr_html)
        self.assertIn(agr.uploaded_agreement_file.url, agr_html)

        # 7. Chairman dispatches agreement -> President signs -> Blocked from Chairman final sign until Installment 1 (30%) cleared!
        c.force_login(self.chairman)
        c.post(reverse('accreditation:phase1_chairman_dispatch_agreement', kwargs={'pk': app.pk}))
        c.force_login(self.president)
        c.post(reverse('accreditation:phase1_uni_agreement_action', kwargs={'pk': app.pk}), {
            'uni_action': 'SIGN',
            'confirm_agreement_signature': '1',
        })
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN)

        # Attempt Chairman final sign BEFORE Installment 1 cleared -> blocked (Clause 5)
        c.force_login(self.chairman)
        c.post(reverse('accreditation:phase1_chairman_final_sign_agreement', kwargs={'pk': app.pk}), {
            'confirm_chairman_final_signature': '1',
        })
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN)

        # University uploads Installment 1 receipt & Finance verifies it (during agreement stage)
        c.force_login(self.qo)
        c.post(reverse('accreditation:phase1_upload_installment_1', kwargs={'pk': app.pk}), {
            'payment_reference': 'BNK-2026-8811',
        })
        c.force_login(self.dg_fin)
        c.post(reverse('accreditation:phase1_finance_verify_installment_1', kwargs={'pk': app.pk}), {
            'finance_decision': 'CONFIRM',
            'finance_notes': 'تمت المطابقة البنكية للدفعة الأولى 30%',
        })
        app.refresh_from_db()
        self.assertTrue(app.installment_1_cleared)
        self.assertEqual(app.status, ApplicationStatus.PENDING_AGREEMENT_FINAL_SIGN)

        # Now Chairman final signs agreement -> Stage (ب) opens cleanly!
        c.force_login(self.chairman)
        c.post(reverse('accreditation:phase1_chairman_final_sign_agreement', kwargs={'pk': app.pk}), {
            'confirm_chairman_final_signature': '1',
        })
        app.refresh_from_db()
        self.assertEqual(app.status, ApplicationStatus.ACCEPTED_PENDING_SELF_EVALUATION)

        # Clean up uploaded test files
        if agr.uploaded_agreement_file:
            agr.uploaded_agreement_file.delete(save=False)
        for att in ApplicationEligibilityAttachment.objects.filter(application=app):
            att.file.delete(save=False)

    def test_institutional_preliminary_tables_saved_and_shown_in_stage1_report(self):
        c = Client()
        c.force_login(self.qo)
        r = c.post(reverse('accreditation:application_create'), {
            'track': AccreditationTrackType.INSTITUTIONAL,
            'academic_year': '2026/2027',
            'owner_name': 'الجمهورية اليمنية — جامعة حكومية',
            'owner_nationality': 'يمنية',
            'founding_decree_ref': 'قرار جمهوري رقم 12 لسنة 1996',
            'colleges_count': '11',
            'departments_count': '52',
            'president_full_name': 'أ.د. رئيس جامعة ذمار',
            'strategic_vision': 'الريادة الأكاديمية والبحثية وطنياً وإقليمياً.',
            'strategic_mission': 'تقديم تعليم عالي الجودة يخدم المجتمع.',
            'team_full_name': ['د. مسؤول الجودة'],
            'team_qualification': ['دكتوراه'],
            'team_specialization': ['إدارة جودة'],
            'team_role': ['رئيس الفريق'],
            'team_assigned_standards': ['1-9'],
            'eligibility_gate_present': '1',
            'has_valid_final_license_confirmed': '1',
            'save_draft': '1',
        })
        self.assertEqual(r.status_code, 302)
        app = AccreditationApplication.objects.order_by('-pk').first()
        self.assertEqual(app.self_study_report.preliminary_data['institution_info']['departments_count'], '52')
        r_rep = c.get(reverse('accreditation:application_report', kwargs={'pk': app.pk}))
        self.assertEqual(r_rep.status_code, 200)
        html = r_rep.content.decode('utf-8')
        self.assertIn('الجداول التمهيدية الرسمية للدراسة الذاتية المؤسسية', html)
        self.assertIn('الريادة الأكاديمية والبحثية وطنياً وإقليمياً.', html)
        self.assertIn('لا ينطبق (اعتماد مؤسسي)', html)
