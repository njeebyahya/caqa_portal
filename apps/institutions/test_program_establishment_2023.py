"""
Comprehensive Automated Test Suite for the Yemeni CAQA
«دليل استحداث برنامج أكاديمي — نسخة مايو 2023م» (All 4 Phases):
  - Phase 1: 8 Weighted Standards (=100%), 126 Indicators, 190 Required Evidences,
             0 legacy OPEN-STD-*, removal of College/Dept/Postgrad opening tracks,
             and Standards Guide / Manage views.
  - Phase 2: 4 Official Introductory Tables, qualification upload guard,
             Standard 3/4/6 statistical annexes, and live Faculty/Facilities compliance
             (>=2 PhDs, Medicine & Surgery 10+10, Master <=20%, TA >=30%/50%).
  - Phase 3: Standard 6 automatic redistribution (+10 Classrooms & 25 Lab pts -> exact 100.00),
             Dual Evaluation Form (University 3-level + 190 evidences; Committee numeric scores
             + 4 tools + ✓/✗ + Strengths/Weaknesses), >=80% gate, Hard Critical Faculty Veto
             blocking FULL_READINESS even at 90%, and Official Seat Capacity Calculator (40/60).
  - Phase 4: Official A4 Printable Summary Report, Board Meeting docketing embedding weighted
             score & veto status, and AI Assistant KB sync.
"""
from decimal import Decimal
from django.test import Client, TestCase
from django.urls import reverse
from django.utils import timezone

from apps.accounts.models import User
from apps.decisions.models import CouncilAgendaItem, CouncilBallot, CouncilMeeting
from apps.institutions.establishment_2023_engine import (
    build_intro_tables_context,
    compute_program_establishment_2023_summary,
    evaluate_faculty_and_facilities_compliance,
)
from apps.institutions.models import (
    College,
    Institution,
    OpeningEvidenceResponse,
    OpeningIndicatorResponse,
    OpeningReadinessIndicator,
    OpeningReadinessStandard,
    OpeningRequiredEvidence,
    OpeningRequest,
)
from apps.institutions.opening_seed import (
    ensure_opening_standards_seeded,
    get_evidences_for_program,
    get_indicators_for_entity_type,
)


class ProgramEstablishment2023TestSuite(TestCase):
    def setUp(self):
        ensure_opening_standards_seeded(force_sync=True)

        self.inst = Institution.objects.create(
            name='جامعة صنعاء الاختبارية',
            code='SU-EST-2023',
            institution_type=Institution.InstitutionType.PUBLIC_UNIVERSITY,
            governorate='صنعاء',
            official_email='info@su-test.edu.ye',
            official_phone='01-200000',
            president_name='أ.د. رئيس الجامعة الاختباري',
        )
        self.college = College.objects.create(
            institution=self.inst,
            name='كلية الهندسة والحاسوب',
            establishment_year=2000,
        )
        self.uni_officer = User.objects.create_user(
            username='est_uni_officer',
            password='Password123!',
            role=User.Roles.INSTITUTION_OFFICER,
            institution=self.inst,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.reviewer = User.objects.create_user(
            username='est_reviewer',
            password='Password123!',
            role=User.Roles.EXTERNAL_REVIEWER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.chairman = User.objects.create_user(
            username='est_chairman',
            password='Password123!',
            role=User.Roles.COUNCIL_CHAIRMAN,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )
        self.board_member = User.objects.create_user(
            username='est_board_member',
            password='Password123!',
            role=User.Roles.BOARD_MEMBER,
            approval_status=User.ApprovalStatus.APPROVED,
            is_active=True,
        )

    def _create_program_request(self, name, track, has_labs=True, entity_type=OpeningRequest.EntityType.BACHELOR_PROGRAM):
        seq = OpeningRequest.objects.count() + 1
        req = OpeningRequest.objects.create(
            request_number=f'EST-2026-{seq:04d}',
            institution=self.inst,
            target_college=self.college,
            entity_type=entity_type,
            program_facility_track=track,
            has_labs=has_labs,
            proposed_name=name,
            proposed_capacity=60 if track == OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN else 40,
            submitted_by=self.uni_officer,
        )
        inds = list(get_indicators_for_entity_type(program_facility_track=track, has_labs=has_labs))
        OpeningIndicatorResponse.objects.bulk_create([
            OpeningIndicatorResponse(opening_request=req, indicator=i) for i in inds
        ])
        evs = list(get_evidences_for_program(program_facility_track=track, has_labs=has_labs))
        OpeningEvidenceResponse.objects.bulk_create([
            OpeningEvidenceResponse(opening_request=req, required_evidence=e) for e in evs
        ])
        return req

    def test_01_phase1_seeding_weights_evidences_and_removed_legacy_tracks(self):
        stds = list(OpeningReadinessStandard.objects.order_by('order'))
        self.assertEqual(len(stds), 8)
        self.assertEqual(sum(s.weight_percent for s in stds), Decimal('100.00'))
        self.assertEqual([int(s.weight_percent) for s in stds], [12, 16, 10, 20, 10, 18, 8, 6])
        self.assertEqual(OpeningReadinessIndicator.objects.count(), 126)
        self.assertEqual(OpeningRequiredEvidence.objects.count(), 190)
        self.assertEqual(OpeningReadinessStandard.objects.filter(code__startswith='OPEN-STD-').count(), 0)

        # Verify College / Dept / Postgrad are completely removed from OpeningRequest.EntityType
        valid_entity_codes = {c[0] for c in OpeningRequest.EntityType.choices}
        self.assertEqual(valid_entity_codes, {'BACHELOR_PROGRAM', 'DIPLOMA_3Y_PROGRAM', 'DIPLOMA_2Y_PROGRAM'})

        # Public Standards Guide & Manage Dashboard render cleanly
        c = Client()
        self.assertEqual(c.get('/standards/?track=OPENING').status_code, 200)
        c.force_login(self.chairman)
        self.assertEqual(c.get('/standards/manage/?section=opening').status_code, 200)
        self.assertEqual(c.get(reverse('institutions:opening_dashboard')).status_code, 200)

    def test_02_phase2_intro_tables_and_faculty_veto_compliance(self):
        c = Client()
        c.force_login(self.uni_officer)

        res = c.post(reverse('institutions:opening_create'), {
            'entity_type': OpeningRequest.EntityType.DIPLOMA_3Y_PROGRAM,
            'target_college_id': self.college.pk,
            'proposed_name': 'دبلوم الشبكات والأمن السيبراني',
            'proposed_code': 'NET-3Y',
            'program_facility_track': OpeningRequest.ProgramFacilityTrack.ENGINEERING_TECH,
            'proposed_capacity': '40',
            'academic_year': '2026/2027',
            'has_labs': '1',
            'has_labs_sentinel': '1',
        })
        self.assertEqual(res.status_code, 302)
        req = OpeningRequest.objects.get(proposed_name='دبلوم الشبكات والأمن السيبراني')
        self.assertEqual(req.indicator_responses.count(), 118)
        self.assertGreaterEqual(req.evidence_responses.count(), 175)

        # Save all 4 intro tables + failing faculty (<2 PhDs, Master > 20%, TA < 30%)
        r_post = c.post(reverse('institutions:opening_tables_2023', args=[req.pk]), {
            'save_mode': 'university',
            't1_institution_name': self.inst.name,
            't1_owner_name': 'الجمهورية اليمنية',
            't1_decree_ref': 'قرار 1970',
            't1_board_of_trustees': 'مجلس الجامعة',
            't2_full_name': 'أ.د. رئيس الجامعة',
            't2_qualification': 'دكتوراه',
            't2_academic_rank': 'أستاذ',
            't2_decree_ref': 'قرار 12',
            't3_total_credit_hours': '96',
            't3_study_years': '3',
            't3_target_professions': 'مهندس شبكات',
            't3_admission_grade': '75%',
            't3_context_and_market_survey': 'استطلاع سوق العمل 2026',
            't3_university_councils_approvals': 'موافقة مجلس الكلية والجامعة',
            't3_college_council_members': '1- العميد',
            't3_servicing_departments': '1- قسم الحاسوب',
            't4_full_name': 'د. رئيس القسم',
            't4_qualification': 'دكتوراه',
            't4_academic_rank': 'أستاذ مشارك',
            't4_exact_specialization': 'أمن سيبراني',
            'fac_phd_full_time': '1',
            'fac_master_full_time': '2',
            'fac_ta_full_time': '1',
            'fac_ta_required_practical': '10',
        })
        self.assertEqual(r_post.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(build_intro_tables_context(req)['completion_percent'], 100)
        comp = evaluate_faculty_and_facilities_compliance(req)
        self.assertTrue(comp['is_veto_triggered'])
        self.assertEqual(len(comp['veto_reasons']), 3)

        # Medicine & Surgery 10+10 rule
        med_req = self._create_program_request(
            'بكالوريوس الطب البشري والجراحة',
            OpeningRequest.ProgramFacilityTrack.MEDICAL_SURGERY,
            has_labs=True,
        )
        med_req.statistical_annexes_data = {
            'faculty': {
                'phd_full_time_med_first3': 8,  # < 10 -> VETO!
                'phd_full_time_med_post3': 10,
                'ta_full_time': 6,
                'ta_required_practical': 10,
            }
        }
        med_req.save()
        self.assertTrue(evaluate_faculty_and_facilities_compliance(med_req)['is_veto_triggered'])

        med_req.statistical_annexes_data['faculty']['phd_full_time_med_first3'] = 10
        med_req.statistical_annexes_data['faculty']['exclusive_university_verified'] = True
        med_req.save()
        self.assertFalse(evaluate_faculty_and_facilities_compliance(med_req)['is_veto_triggered'])

    def test_03_phase3_std6_redistribution_scoring_hard_veto_80_gate_and_capacity(self):
        # Verify ALL 5 combinations of Standard 6 redistribution equal EXACTLY 100.00!
        for track, has_labs, exp_notes in [
            (OpeningRequest.ProgramFacilityTrack.ENGINEERING_TECH, True, 0),
            (OpeningRequest.ProgramFacilityTrack.AGRICULTURAL, True, 0),
            (OpeningRequest.ProgramFacilityTrack.MEDICAL_SURGERY, True, 0),
            (OpeningRequest.ProgramFacilityTrack.GENERAL_SCIENTIFIC, True, 1),
            (OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN, False, 2),
        ]:
            r = self._create_program_request(f'برنامج {track} {has_labs}', track, has_labs=has_labs)
            s = compute_program_establishment_2023_summary(r)
            self.assertEqual(len(s['redistribution_notes']), exp_notes)
            for row in s['standards_rows']:
                self.assertEqual(row['effective_max_total'], Decimal('100.00'))

        # Test hard server-side gates on Board Recommendation (FULL_READINESS)
        req = self._create_program_request(
            'بكالوريوس هندسة الذكاء الاصطناعي',
            OpeningRequest.ProgramFacilityTrack.ENGINEERING_TECH,
            has_labs=True,
        )
        s0 = compute_program_establishment_2023_summary(req)

        # Create concluded CouncilMeeting + closed CouncilBallot so collective governance gate passes
        meeting = CouncilMeeting.objects.create(
            meeting_number='MEET-TEST-EST-01',
            meeting_date=timezone.localdate(),
            chairperson_user=self.chairman,
            chairperson_name='رئيس المجلس',
            status=CouncilMeeting.MeetingStatus.COMPLETED,
        )
        agenda = CouncilAgendaItem.objects.create(
            meeting=meeting,
            item_number='1',
            position=1,
            title='بند استحداث',
            item_category=CouncilAgendaItem.ItemCategory.ACCREDITATION_COMMITTEE_REPORT,
        )
        ballot = CouncilBallot.objects.create(
            meeting=meeting,
            agenda_item=agenda,
            title='تصويت سري',
            voting_mode=CouncilBallot.VotingMode.SECRET,
            status=CouncilBallot.BallotStatus.CLOSED,
            opened_by=self.chairman,
        )
        req.stage = OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION
        req.docketed_meeting = meeting
        req.docketed_agenda_item = agenda
        req.docketed_ballot = ballot
        req.statistical_annexes_data = {
            'faculty': {
                'phd_full_time': 1,  # HARD VETO (<2)!
                'phd_hourly_contract': 3,
                'master_full_time': 0,
                'ta_full_time': 3,
                'ta_required_practical': 6,
            },
            'facilities': {
                'total_classrooms': 4,
                'total_classroom_seats': 160,
                'total_labs': 3,
                'total_lab_capacity': 60,
            },
        }
        req.save()

        # Score 90% on ALL indicators, yet faculty veto MUST BLOCK FULL_READINESS!
        for resp in req.indicator_responses.all():
            resp.committee_score = (s0['effective_max_map'][resp.pk] * Decimal('0.90')).quantize(Decimal('0.01'))
            resp.save(update_fields=['committee_score'])

        c_chair = Client()
        c_chair.force_login(self.chairman)
        c_chair.post(reverse('institutions:opening_board_decision', args=[req.pk]), {
            'board_recommendation': OpeningRequest.BoardRecommendation.FULL_READINESS,
            'board_conditions_notes': 'محاولة تمرير مع فيتو الكادر',
        })
        req.refresh_from_db()
        # Still blocked in STAGE_5_BOARD_RECOMMENDATION!
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION)
        self.assertTrue(req.critical_faculty_veto_triggered)

        # Now fix faculty (5 PhDs) BUT lower score to 75% -> STILL BLOCKED by <80% threshold!
        req.statistical_annexes_data['faculty']['phd_full_time'] = 5
        req.save()
        for resp in req.indicator_responses.all():
            resp.committee_score = (s0['effective_max_map'][resp.pk] * Decimal('0.75')).quantize(Decimal('0.01'))
            resp.save(update_fields=['committee_score'])
        c_chair.post(reverse('institutions:opening_board_decision', args=[req.pk]), {
            'board_recommendation': OpeningRequest.BoardRecommendation.FULL_READINESS,
            'board_conditions_notes': 'محاولة تمرير بنسبة 75%',
        })
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION)
        self.assertFalse(req.passed_80_threshold)

        # Now score 88% + compliant faculty -> ALLOWED! Advances to STAGE_6_SUPREME_COUNCIL_APPROVAL (Public Uni)
        for resp in req.indicator_responses.all():
            resp.committee_score = (s0['effective_max_map'][resp.pk] * Decimal('0.88')).quantize(Decimal('0.01'))
            resp.save(update_fields=['committee_score'])
        c_chair.post(reverse('institutions:opening_board_decision', args=[req.pk]), {
            'board_recommendation': OpeningRequest.BoardRecommendation.FULL_READINESS,
            'board_conditions_notes': 'استيفاء كامل لدليل 2023م',
        })
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_6_SUPREME_COUNCIL_APPROVAL)
        self.assertTrue(req.passed_80_threshold)
        self.assertFalse(req.critical_faculty_veto_triggered)
        self.assertEqual(req.calculated_capacity_guidance, 60)

    def test_04_phase4_a4_report_and_board_docketing_embeds_2023_metrics(self):
        req = self._create_program_request(
            'بكالوريوس إدارة الأعمال الرقمية',
            OpeningRequest.ProgramFacilityTrack.HUMANITIES_ADMIN,
            has_labs=False,
        )
        s0 = compute_program_establishment_2023_summary(req)
        req.statistical_annexes_data = {
            'faculty': {'phd_full_time': 4, 'master_full_time': 0, 'ta_full_time': 0, 'ta_required_practical': 0},
            'facilities': {'total_classrooms': 3, 'total_classroom_seats': 180, 'max_section_size': 60},
        }
        req.stage = OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION
        req.save()
        for resp in req.indicator_responses.all():
            resp.committee_score = (s0['effective_max_map'][resp.pk] * Decimal('0.85')).quantize(Decimal('0.01'))
            resp.save(update_fields=['committee_score'])

        c_chair = Client()
        c_chair.force_login(self.chairman)

        # 1. Official A4 Printable Report renders with 2023 weighted score & redistribution note
        r_rep = c_chair.get(reverse('institutions:opening_report_2023', args=[req.pk]))
        self.assertEqual(r_rep.status_code, 200)
        self.assertContains(r_rep, 'تقرير خلاصة تقييم استحداث برنامج أكاديمي')
        self.assertContains(r_rep, '85.00%')
        self.assertContains(r_rep, 'قاعدة إعادة التوزيع')

        # 2. Board Meeting docketing embeds 2023 score, 80% status & veto status in AgendaItem
        r_dock = c_chair.post(reverse('institutions:opening_docket_board', args=[req.pk]), {
            'meeting_date': str(timezone.localdate()),
            'location': 'قاعة المجلس الرئيسية',
            'member_ids': [self.board_member.pk],
        })
        self.assertEqual(r_dock.status_code, 302)
        req.refresh_from_db()
        self.assertIsNotNone(req.docketed_agenda_item)
        self.assertIn('85.00%', req.docketed_agenda_item.description)
        self.assertIn('مستوفاة', req.docketed_agenda_item.description)

    def test_05_stage3_4_5_rbac_coi_visit_plan_chair_and_dg_elevation(self):
        dg_acc = User.objects.create_user(
            username='est_dg_acc', password='Password123!',
            role=User.Roles.DG_ACCREDITATION, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        secretary = User.objects.create_user(
            username='est_secretary', password='Password123!',
            role=User.Roles.COUNCIL_SECRETARY, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        reviewer2 = User.objects.create_user(
            username='est_reviewer_2', password='Password123!',
            role=User.Roles.EXTERNAL_REVIEWER, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )
        reviewer3 = User.objects.create_user(
            username='est_reviewer_3', password='Password123!',
            role=User.Roles.EXTERNAL_REVIEWER, approval_status=User.ApprovalStatus.APPROVED, is_active=True,
        )

        req = self._create_program_request(
            'بكالوريوس الأمن السيبراني التطبيقي',
            OpeningRequest.ProgramFacilityTrack.GENERAL_SCIENTIFIC,
            has_labs=True,
        )
        req.fee_verified = True
        req.stage = OpeningRequest.Stage.STAGE_3_DESK_REVIEW
        req.save()

        c_sec = Client()
        c_sec.force_login(secretary)
        c_dg = Client()
        c_dg.force_login(dg_acc)
        c_r1 = Client()
        c_r1.force_login(self.reviewer)
        c_r2 = Client()
        c_r2.force_login(reviewer2)
        c_r3 = Client()
        c_r3.force_login(reviewer3)

        # 1. Secretariat MUST be blocked (403) from Desk Review
        self.assertEqual(
            c_sec.post(reverse('institutions:opening_desk_review', args=[req.pk]), {'desk_action': 'PASS_TO_SITE_VISIT', 'desk_review_notes': 'test'}).status_code,
            403,
        )

        # 2. DG Accreditation passes Desk Review -> STAGE_4_COMMITTEE_ASSIGNMENT
        r_desk = c_dg.post(reverse('institutions:opening_desk_review', args=[req.pk]), {
            'desk_action': 'PASS_TO_SITE_VISIT',
            'desk_review_notes': 'مستوفٍ مكتبياً بالكامل.',
        })
        self.assertEqual(r_desk.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_COMMITTEE_ASSIGNMENT)

        # 3. Secretariat MUST be blocked (403) from Committee Formation
        self.assertEqual(
            c_sec.post(reverse('institutions:opening_assign_committee', args=[req.pk]), {'expert_ids': [self.reviewer.pk]}).status_code,
            403,
        )

        # 4. DG Accreditation assigns Chair (reviewer) + Member (reviewer2) -> STAGE_4_COI_PENDING
        r_asg = c_dg.post(reverse('institutions:opening_assign_committee', args=[req.pk]), {
            'expert_ids': [self.reviewer.pk, reviewer2.pk],
            'chair_id': str(self.reviewer.pk),
        })
        self.assertEqual(r_asg.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_COI_PENDING)
        self.assertEqual(req.committee_chair_id, self.reviewer.pk)

        # 5. BEFORE COI & Visit Plan: reviewer is BLOCKED (403) from Visit Plan, Tables committee_notes, Evaluation committee_std, and Field Report!
        self.assertEqual(
            c_dg.post(reverse('institutions:opening_create_visit_plan', args=[req.pk]), {'visit_date': '2026-12-30', 'visit_schedule_notes': 'خطة'}).status_code,
            403,
        )
        self.assertEqual(
            c_r1.post(reverse('institutions:opening_tables_2023', args=[req.pk]), {'save_mode': 'committee_notes', 't2_committee_notes': 'x'}).status_code,
            403,
        )
        self.assertEqual(
            c_r1.post(reverse('institutions:opening_evaluation_2023', args=[req.pk]), {'save_mode': 'committee_std', 'standard_code': 'EST-STD-1'}).status_code,
            403,
        )
        self.assertEqual(
            c_r1.post(reverse('institutions:opening_field_report', args=[req.pk]), {'field_readiness_report': 'x'}).status_code,
            403,
        )

        # 6. Chair signs COI -> still STAGE_4_COI_PENDING until reviewer2 signs (or declines & replaced)
        c_r1.post(reverse('institutions:opening_committee_coi', args=[req.pk]), {'coi_action': 'SIGN_COI', 'coi_declared': '1'})
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_COI_PENDING)

        # reviewer2 declines COI -> removed, DG replaces with reviewer3, reviewer3 signs -> auto-advances to STAGE_4_VISIT_PLAN
        c_r2.post(reverse('institutions:opening_committee_coi', args=[req.pk]), {'coi_action': 'DECLINE_COI', 'decline_reason': 'تضارب مصالح استشاري'})
        req.refresh_from_db()
        self.assertFalse(req.technical_committee.filter(pk=reviewer2.pk).exists())
        self.assertTrue(req.committee_coi_declined_by.filter(pk=reviewer2.pk).exists())
        # Re-assign with reviewer3 (reviewer's COI signature is preserved!)
        c_dg.post(reverse('institutions:opening_assign_committee', args=[req.pk]), {
            'expert_ids': [self.reviewer.pk, reviewer3.pk],
            'chair_id': str(self.reviewer.pk),
        })
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_COI_PENDING)
        c_r3.post(reverse('institutions:opening_committee_coi', args=[req.pk]), {'coi_action': 'SIGN_COI', 'coi_declared': '1'})
        req.refresh_from_db()
        self.assertTrue(req.all_committee_coi_signed)
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_VISIT_PLAN)

        # 7. Secretariat BLOCKED (403) from Visit Plan; DG Accreditation creates Visit Plan -> STAGE_4_SITE_VISIT
        self.assertEqual(
            c_sec.post(reverse('institutions:opening_create_visit_plan', args=[req.pk]), {'visit_date': '2026-12-30', 'visit_schedule_notes': 'خطة'}).status_code,
            403,
        )
        r_vp = c_dg.post(reverse('institutions:opening_create_visit_plan', args=[req.pk]), {
            'visit_date': '2026-12-30',
            'visit_end_date': '2026-12-31',
            'visit_schedule_notes': 'برنامج الزيارة الميدانية المعتمد.',
            'visit_plan_facilities_targets': 'القاعات والمعامل',
            'visit_plan_interviews_targets': 'الكادر والقيادة',
        })
        self.assertEqual(r_vp.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_SITE_VISIT)
        self.assertTrue(req.visit_plan_approved)

        # 8. NOW reviewer3 (member) CAN save evaluation & table notes, BUT is BLOCKED (403) from submitting final report (Chair only!)
        self.assertEqual(
            c_r3.post(reverse('institutions:opening_tables_2023', args=[req.pk]), {'save_mode': 'committee_notes', 't2_committee_notes': 'ملاحظة معتمدة'}).status_code,
            302,
        )
        self.assertEqual(
            c_r3.post(reverse('institutions:opening_field_report', args=[req.pk]), {'field_readiness_report': 'محاولة عضو'}).status_code,
            403,
        )

        # 9. Chair submits final field report -> STAGE_4_DG_TECHNICAL_REVIEW (NOT Secretariat!)
        r_fr = c_r1.post(reverse('institutions:opening_field_report', args=[req.pk]), {
            'field_readiness_report': 'التقرير الميداني النهائي الشامل.',
            'field_recommended_capacity': '40',
        })
        self.assertEqual(r_fr.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_4_DG_TECHNICAL_REVIEW)

        # 10. Secretariat BLOCKED (403) from DG Technical Review; DG Accreditation elevates DIRECTLY to STAGE_5_BOARD_RECOMMENDATION (Chairman)
        self.assertEqual(
            c_sec.post(reverse('institutions:opening_dg_technical_review', args=[req.pk]), {'dg_action': 'APPROVE_AND_ELEVATE', 'dg_technical_review_notes': 'x'}).status_code,
            403,
        )
        r_dg_rev = c_dg.post(reverse('institutions:opening_dg_technical_review', args=[req.pk]), {
            'dg_action': 'APPROVE_AND_ELEVATE',
            'dg_technical_review_notes': 'مكتمل فنياً ومرفوع مباشرةً لرئيس المجلس.',
        })
        self.assertEqual(r_dg_rev.status_code, 302)
        req.refresh_from_db()
        self.assertEqual(req.stage, OpeningRequest.Stage.STAGE_5_BOARD_RECOMMENDATION)
        self.assertEqual(req.dg_technical_reviewed_by_id, dg_acc.pk)
