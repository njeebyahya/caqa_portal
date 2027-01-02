from django.urls import path
from . import views, reviewer_views, final_report_views, phase1_views, caqa_phase1_views, caqa_phase2_views, caqa_phase3_views, caqa_phase4_5_views, caqa_phase6_views, phase2_views, secretariat_hub_views, dg_accreditation_hub_views, dg_evaluation_hub_views, dg_finance_hub_views, legal_director_hub_views, secgen_hub_views, reviewer_hub_views, dg_quality_hub_views

app_name = 'accreditation'

urlpatterns = [
    # DG Quality & Qualification Dedicated 5-Section Hub (مدير عام ضمان الجودة والتأهيل)
    path('dg-quality-hub/', dg_quality_hub_views.dg_quality_hub_dashboard, name='dg_quality_hub'),
    path('dg-quality-hub/cip/<int:plan_pk>/review/', dg_quality_hub_views.dg_quality_review_cip, name='dg_quality_review_cip'),
    path('dg-quality-hub/amr/<int:report_pk>/review/', dg_quality_hub_views.dg_quality_review_amr, name='dg_quality_review_amr'),
    path('dg-quality-hub/training/create/', dg_quality_hub_views.dg_quality_create_training, name='dg_quality_create_training'),
    path('dg-quality-hub/training/cert/<int:participant_pk>/', dg_quality_hub_views.dg_quality_issue_training_cert, name='dg_quality_issue_training_cert'),
    path('dg-quality-hub/ticket/<int:ticket_pk>/reply/', dg_quality_hub_views.dg_quality_reply_ticket, name='dg_quality_reply_ticket'),

    # External Reviewer Dual-Role Hub (رئيس الفريق 4 أقسام | عضو الفريق 3 أقسام)
    path('reviewer-hub/', reviewer_hub_views.reviewer_hub_dashboard, name='reviewer_hub'),

    # Secretary General Dedicated 4-Section Executive Hub (أمين عام الأمانة العامة)
    path('secgen-hub/', secgen_hub_views.secgen_hub_dashboard, name='secgen_hub'),
    path('secgen-hub/policy/<int:policy_pk>/elevate/', secgen_hub_views.secgen_elevate_policy_to_chairman, name='secgen_elevate_policy'),
    path('secgen-hub/nomination/<int:nomination_pk>/elevate/', secgen_hub_views.secgen_elevate_nomination_to_chairman, name='secgen_elevate_nomination'),
    path('secgen-hub/grievance/<int:grievance_pk>/elevate/', secgen_hub_views.secgen_elevate_grievance_to_chairman, name='secgen_elevate_grievance'),

    # Legal Director & Appeals Dedicated 3-Section Hub (مدير الشؤون القانونية والطعون)
    path('legal-hub/', legal_director_hub_views.legal_director_hub_dashboard, name='legal_director_hub'),
    path('legal-hub/grievance/<int:grievance_pk>/review/', legal_director_hub_views.legal_hub_review_grievance, name='legal_hub_review_grievance'),
    path('legal-hub/policy/<int:policy_pk>/opinion/', legal_director_hub_views.legal_hub_policy_opinion, name='legal_hub_policy_opinion'),
    path('legal-hub/nomination/<int:nomination_pk>/opinion/', legal_director_hub_views.legal_hub_nomination_opinion, name='legal_hub_nomination_opinion'),

    # DG Finance & Administration Dedicated 4-Section Hub (مدير عام الشؤون المالية والإدارية)
    path('dg-finance-hub/', dg_finance_hub_views.dg_finance_hub_dashboard, name='dg_finance_hub'),
    path('dg-finance-hub/fee-schedule/create/', dg_finance_hub_views.dg_finance_create_fee_schedule, name='dg_finance_create_fee_schedule'),
    path('dg-finance-hub/grievance/<int:grievance_pk>/clear-fee/', dg_finance_hub_views.dg_finance_clear_grievance_fee, name='dg_finance_clear_grievance_fee'),

    # DG Evaluation & External Review Dedicated 5-Section Hub (مدير عام التقييم والمراجعة الخارجية)
    path('dg-evaluation-hub/', dg_evaluation_hub_views.dg_evaluation_hub_dashboard, name='dg_evaluation_hub'),
    path('dg-evaluation-hub/<int:pk>/endorse-final/', dg_evaluation_hub_views.dg_eval_endorse_final_report, name='dg_eval_endorse_final'),

    # DG Accreditation & Licensing Dedicated 6-Section Hub (مدير عام الاعتماد والترخيص)
    path('dg-accreditation-hub/', dg_accreditation_hub_views.dg_accreditation_hub_dashboard, name='dg_accreditation_hub'),
    path('dg-accreditation-hub/send-to-chairman/<str:item_kind>/<int:pk>/', dg_accreditation_hub_views.dg_hub_send_to_chairman, name='dg_hub_send_to_chairman'),

    # Unified Secretariat Central Hub (سكرتارية الأمانة العامة الموحدة — 9 أقسام)
    path('secretariat-hub/', secretariat_hub_views.secretariat_hub_dashboard, name='secretariat_hub'),
    path('secretariat-hub/<int:pk>/sec1-reject/', secretariat_hub_views.sec1_reject_application, name='sec1_reject_app'),
    path('secretariat-hub/<int:pk>/sec1-send-dg-acc/', secretariat_hub_views.sec1_send_app_to_dg_accreditation, name='sec1_send_dg_acc'),
    path('secretariat-hub/<int:pk>/dg-acc-sign-app/', secretariat_hub_views.dg_acc_sign_application_return_to_sec, name='dg_acc_sign_app'),
    path('secretariat-hub/<int:pk>/sec1-send-rejection-uni/', secretariat_hub_views.sec1_forward_dg_rejection_to_uni, name='sec1_send_rejection_uni'),
    path('secretariat-hub/<int:pk>/sec2-refer-desk/', secretariat_hub_views.sec2_refer_ssr_to_desk_review, name='sec2_refer_desk'),
    path('secretariat-hub/<int:pk>/sec3-external-action/', secretariat_hub_views.sec3_handle_external_report, name='sec3_external_action'),
    path('secretariat-hub/<int:pk>/sec4-send-ssr-dg-acc/', secretariat_hub_views.sec4_send_ssr_to_dg_accreditation, name='sec4_send_ssr_dg_acc'),
    path('secretariat-hub/<int:pk>/dg-acc-sign-ssr/', secretariat_hub_views.dg_acc_sign_ssr_return_to_sec, name='dg_acc_sign_ssr'),
    path('secretariat-hub/<int:pk>/sec4-send-dg-eval/', secretariat_hub_views.sec4_send_signed_ssr_to_dg_eval, name='sec4_send_dg_eval'),
    path('secretariat-hub/<int:pk>/sec4-dispatch-team/', secretariat_hub_views.sec4_dispatch_team_assignment, name='sec4_dispatch_team'),
    path('secretariat-hub/<int:pk>/sec4-dispatch-ssr-team/', secretariat_hub_views.sec4_dispatch_ssr_to_team, name='sec4_dispatch_ssr_team'),
    path('secretariat-hub/<int:pk>/send-visit-plan-chair/', secretariat_hub_views.sec_send_visit_plan_to_chair, name='sec_send_visit_plan_chair'),
    path('secretariat-hub/<int:pk>/sec5-promote-secgen/', secretariat_hub_views.sec5_promote_to_secgen_queue, name='sec5_promote_secgen'),
    path('secretariat-hub/sec6-grievance/<int:grievance_pk>/forward-chair/', secretariat_hub_views.sec6_forward_grievance_to_chair, name='sec6_forward_grievance_chair'),
    path('secretariat-hub/sec6-grievance/<int:grievance_pk>/forward-secgen/', secretariat_hub_views.sec6_forward_grievance_to_secgen, name='sec6_forward_grievance_secgen'),
    path('secretariat-hub/sec6-grievance/<int:grievance_pk>/send-ruling-uni/', secretariat_hub_views.sec6_send_grievance_ruling_to_institution, name='sec6_send_grievance_ruling_uni'),
    path('secretariat-hub/sec7-policy/<int:policy_pk>/dispatch/', secretariat_hub_views.sec7_dispatch_policy, name='sec7_dispatch_policy'),
    path('secretariat-hub/sec7-nomination/<int:nomination_pk>/dispatch/', secretariat_hub_views.sec7_dispatch_nomination, name='sec7_dispatch_nomination'),
    path('secretariat-hub/<int:pk>/sec8-send-dg-finance/', secretariat_hub_views.sec8_send_to_dg_finance, name='sec8_send_dg_finance'),
    path('secretariat-hub/<int:pk>/sec8-send-cost-uni/', secretariat_hub_views.sec8_send_cost_to_institution, name='sec8_send_cost_uni'),
    path('secretariat-hub/<int:pk>/dg-finance-clearance/', secretariat_hub_views.dg_finance_confirm_clearance, name='dg_finance_clearance'),
    path('secretariat-hub/<int:pk>/sec9-dispatch-secgen/', secretariat_hub_views.sec9_dispatch_to_secgen, name='sec9_dispatch_secgen'),
    # Applications List by Track
    path('institutional/', views.institutional_list, name='institutional_list'),
    path('programmatic/', views.programmatic_list, name='programmatic_list'),
    
    # Central Board Applications Review
    path('board-management/', views.board_applications_list, name='board_applications_list'),
    path('board-review/<int:pk>/', views.board_application_review, name='board_application_review'),
    
    # Application Intake & Phase 1 Strict Workflow Endpoints
    path('create/', views.application_create, name='application_create'),
    path('<int:pk>/', views.application_detail, name='application_detail'),
    path('applications/<int:pk>/', views.application_detail, name='application_detail_alias'),
    path('<int:pk>/report/', views.application_report, name='application_report'),
    path('<int:pk>/submit-draft/', views.application_submit_draft, name='application_submit_draft'),
    path('<int:pk>/resubmit/', views.application_resubmit, name='application_resubmit'),
    path('<int:pk>/dean-endorse/', phase1_views.college_dean_endorse, name='college_dean_endorse'),
    path('<int:pk>/president-endorse/', phase1_views.university_president_endorse_phase1, name='president_endorse'),
    path('<int:pk>/endorse/', phase1_views.university_president_endorse_phase1, name='university_president_endorse'),
    path('<int:pk>/refer-to-finance/', phase1_views.dg_accreditation_refer_to_finance, name='dg_refer_to_finance'),
    path('<int:pk>/finance-determine-cost/', phase1_views.dg_finance_determine_cost, name='dg_finance_determine_cost'),
    path('<int:pk>/dg-initial-decision/', phase1_views.dg_accreditation_initial_decision, name='dg_initial_decision'),

    # CAQA Yemen Official 6-Phase Cycle — Phase 1 Endpoints (المسار المنظّم: رئيس المجلس أولاً -> مدير الاعتماد -> رئيس المجلس -> الاتفاقية والدفعة 1 30%)
    path('<int:pk>/phase1/', caqa_phase1_views.caqa_phase1_console, name='caqa_phase1_console'),
    path('<int:pk>/phase1/chairman-refer-dg/', caqa_phase1_views.chairman_refer_application_to_dg, name='phase1_chairman_refer_dg'),
    path('<int:pk>/phase1/dg-review-sign/', caqa_phase1_views.dg_accreditation_review_and_sign_app, name='phase1_dg_review_sign'),
    path('<int:pk>/phase1/chairman-final-app-sign/', caqa_phase1_views.chairman_final_sign_application, name='phase1_chairman_final_app_sign'),
    path('<int:pk>/phase1/upload-attachment/', caqa_phase1_views.application_upload_eligibility_attachment, name='phase1_upload_eligibility_attachment'),
    path('<int:pk>/phase1/upload-installment-1/', caqa_phase1_views.upload_installment_1_receipt, name='phase1_upload_installment_1'),
    path('<int:pk>/phase1/finance-verify-installment-1/', caqa_phase1_views.finance_verify_installment_1, name='phase1_finance_verify_installment_1'),
    path('<int:pk>/phase1/chairman-decision/', caqa_phase1_views.chairman_initial_decision, name='phase1_chairman_initial_decision'),
    path('<int:pk>/phase1/prepare-agreement/', caqa_phase1_views.dg_accreditation_prepare_agreement, name='phase1_dg_prepare_agreement'),
    path('<int:pk>/phase1/dispatch-agreement/', caqa_phase1_views.chairman_dispatch_agreement_to_university, name='phase1_chairman_dispatch_agreement'),
    path('<int:pk>/phase1/university-agreement/', caqa_phase1_views.university_review_or_sign_agreement, name='phase1_uni_agreement_action'),
    path('<int:pk>/phase1/chairman-final-sign/', caqa_phase1_views.chairman_final_sign_agreement, name='phase1_chairman_final_sign_agreement'),
    path('<int:pk>/phase1/agreement/extend/', caqa_phase1_views.chairman_extend_agreement, name='phase1_extend_agreement'),
    path('<int:pk>/phase1/agreement/document/', caqa_phase1_views.phase1_agreement_document, name='phase1_agreement_document'),
    path('<int:pk>/phase1/agreement/save-library/', caqa_phase1_views.phase1_agreement_save_library, name='phase1_agreement_save_library'),

    # CAQA Yemen Official 6-Phase Cycle — Phase 2 Endpoints (التقييم الذاتي المدمج + الشواهد + الدعم الفني + التسليم لرئيس المجلس)
    path('<int:pk>/phase2/', caqa_phase2_views.caqa_phase2_workspace, name='caqa_phase2_workspace'),
    path('<int:pk>/phase2/save-all/', caqa_phase2_views.phase2_save_all, name='phase2_save_all'),
    path('<int:pk>/phase2/save-indicator-evidence/', caqa_phase2_views.phase2_save_indicator_and_evidence, name='phase2_save_indicator_evidence'),
    path('<int:pk>/phase2/save-preliminary-tables/', caqa_phase2_views.phase2_save_preliminary_tables, name='phase2_save_preliminary_tables'),
    path('<int:pk>/phase2/save-evidence-checklist/', caqa_phase2_views.phase2_save_evidence_checklist, name='phase2_save_evidence_checklist'),
    path('<int:pk>/phase2/sync-internal-qa/', caqa_phase2_views.phase2_sync_internal_qa_evidences, name='phase2_sync_internal_qa'),
    path('<int:pk>/phase2/submit-ssr-chairman/', caqa_phase2_views.phase2_submit_ssr_to_chairman, name='phase2_submit_ssr_chairman'),
    path('<int:pk>/phase2/chairman-refer-ssr/', caqa_phase2_views.phase2_chairman_refer_ssr_to_dg_accreditation, name='phase2_chairman_refer_ssr'),
    path('<int:pk>/technical-support/', caqa_phase2_views.technical_support_console, name='technical_support_console'),
    path('<int:pk>/technical-support/request/', caqa_phase2_views.tech_support_request, name='tech_support_request'),
    path('technical-support/<int:engagement_pk>/upload-receipt/', caqa_phase2_views.tech_support_upload_receipt, name='tech_support_upload_receipt'),
    path('technical-support/<int:engagement_pk>/finance-verify/', caqa_phase2_views.tech_support_finance_verify, name='tech_support_finance_verify'),
    path('technical-support/<int:engagement_pk>/form-team/', caqa_phase2_views.tech_support_sign_agreement_and_form_team, name='tech_support_form_team'),
    path('technical-support/<int:engagement_pk>/add-activity/', caqa_phase2_views.tech_support_add_activity, name='tech_support_add_activity'),
    path('technical-support/<int:engagement_pk>/complete/', caqa_phase2_views.tech_support_complete, name='tech_support_complete'),

    # CAQA Yemen Official 6-Phase Cycle — Phase 3 Endpoints (فحص الجاهزية + مقترح الفريق + جلسة المجلس والتصويت + إقرار النزاهة + إطلاق الملفات)
    path('<int:pk>/phase3/', caqa_phase3_views.caqa_phase3_console, name='caqa_phase3_console'),
    path('<int:pk>/phase3/form-readiness-committee/', caqa_phase3_views.phase3_chairman_form_readiness_committee, name='phase3_chairman_form_readiness_committee'),
    path('<int:pk>/phase3/readiness-form/', caqa_phase3_views.phase3_readiness_workspace, name='phase3_readiness_workspace'),
    path('<int:pk>/phase3/readiness-report/', caqa_phase3_views.phase3_readiness_report_document, name='phase3_readiness_report_latest'),
    path('<int:pk>/phase3/readiness-report/<int:check_pk>/', caqa_phase3_views.phase3_readiness_report_document, name='phase3_readiness_report_document'),
    path('<int:pk>/phase3/readiness-check/', caqa_phase3_views.phase3_initial_readiness_check, name='phase3_initial_readiness_check'),
    path('<int:pk>/phase3/readiness/<int:check_pk>/chairman-decide/', caqa_phase3_views.phase3_chairman_approve_readiness, name='phase3_chairman_approve_readiness'),
    path('<int:pk>/phase3/preliminary-team/form/', caqa_phase3_views.phase3_chairman_form_preliminary_team, name='phase3_chairman_form_prelim_team'),
    path('<int:pk>/phase3/preliminary-report/chairman-receive/', caqa_phase3_views.phase3_chairman_receive_preliminary_report, name='phase3_chairman_receive_prelim_report'),
    path('<int:pk>/phase3/propose-panel/', caqa_phase3_views.phase3_propose_panel, name='phase3_propose_panel'),
    path('phase3/proposal/<int:proposal_pk>/open-voting/', caqa_phase3_views.phase3_chairman_open_panel_voting, name='phase3_chairman_open_voting'),
    path('phase3/proposal/<int:proposal_pk>/session-action/', caqa_phase3_views.phase3_board_session_action, name='phase3_board_session_action'),
    path('phase3/proposal/<int:proposal_pk>/vote/', caqa_phase3_views.phase3_board_vote_members, name='phase3_board_vote_members'),
    path('phase3/proposal/<int:proposal_pk>/finalize-voting/', caqa_phase3_views.phase3_chairman_finalize_panel_vote, name='phase3_chairman_finalize_voting'),
    path('phase3/proposal/<int:proposal_pk>/replace-member/', caqa_phase3_views.phase3_dg_replace_rejected_member, name='phase3_dg_replace_member'),
    path('phase3/proposal/<int:proposal_pk>/notify-university/', caqa_phase3_views.phase3_notify_university_panel, name='phase3_notify_university_panel'),
    path('phase3/proposal/<int:proposal_pk>/university-response/', caqa_phase3_views.phase3_university_panel_response, name='phase3_university_panel_response'),
    path('phase3/proposal/<int:proposal_pk>/decide-objection/', caqa_phase3_views.phase3_council_decide_uni_objection, name='phase3_council_decide_uni_objection'),
    path('phase3/proposal/<int:proposal_pk>/send-appointments/', caqa_phase3_views.phase3_dg_send_appointments, name='phase3_dg_send_appointments'),
    path('phase3/member/<int:member_pk>/sign-coi/', caqa_phase3_views.phase3_reviewer_accept_and_sign_coi, name='phase3_reviewer_sign_coi'),
    path('phase3/proposal/<int:proposal_pk>/release-ssr/', caqa_phase3_views.phase3_dg_release_ssr_to_panel, name='phase3_dg_release_ssr'),

    # CAQA Yemen Official 6-Phase Cycle — Phases 4 & 5 Endpoints (المراجعة المكتبية + الدفعة 2 (40%) + الزيارة + حق الرد + التقرير النهائي)
    path('<int:pk>/phase4-5/', caqa_phase4_5_views.caqa_phase4_5_console, name='caqa_phase4_5_console'),
    path('<int:pk>/phase4/save-all/', caqa_phase4_5_views.phase4_save_all_evaluations, name='phase4_save_all_evaluations'),
    path('<int:pk>/phase4/save-indicator-eval/', caqa_phase4_5_views.phase4_save_indicator_evaluation, name='phase4_save_indicator_eval'),
    path('<int:pk>/phase4/verify-checklist/', caqa_phase4_5_views.phase4_verify_evidence_checklist, name='phase4_verify_checklist'),
    path('<int:pk>/phase4/save-category-summary/', caqa_phase4_5_views.phase4_save_category_summary, name='phase4_save_category_summary'),
    path('<int:pk>/phase4/preliminary-report/', caqa_phase4_5_views.phase4_issue_preliminary_report, name='phase4_issue_preliminary'),
    path('<int:pk>/phase4/request-evidences/', caqa_phase4_5_views.phase4_request_additional_evidences, name='phase4_request_additional_evidences'),
    path('<int:pk>/phase4/coordinator-clarification/<int:req_pk>/', caqa_phase4_5_views.phase4_coordinator_clarification_action, name='phase4_coordinator_clarification_action'),
    path('<int:pk>/phase4/uni-clarification-reply/<int:req_pk>/', caqa_phase4_5_views.phase4_uni_reply_clarification, name='phase4_uni_reply_clarification'),
    path('<int:pk>/phase4/lock-and-bill-inst2/', caqa_phase4_5_views.phase4_lock_revision_and_issue_installment_2, name='phase4_lock_and_issue_inst2'),
    path('<int:pk>/phase5/upload-inst2/', caqa_phase4_5_views.phase5_upload_installment_2_receipt, name='phase5_upload_inst2'),
    path('<int:pk>/phase5/finance-verify-inst2/', caqa_phase4_5_views.phase5_finance_verify_installment_2, name='phase5_finance_verify_inst2'),
    path('<int:pk>/phase5/finance-disbursement/', caqa_phase4_5_views.phase5_finance_create_disbursement, name='phase5_finance_disbursement'),
    path('<int:pk>/phase5/send-visit-plan/', caqa_phase4_5_views.phase5_dg_send_visit_plan, name='phase5_dg_send_visit_plan'),
    path('<int:pk>/phase5/site-visit/extension/', caqa_phase4_5_views.phase5_visit_extension, name='phase5_visit_extension'),
    path('<int:pk>/phase5/site-visit/coordinator/', caqa_phase4_5_views.phase5_uni_visit_coordinator, name='phase5_uni_visit_coordinator'),
    path('<int:pk>/phase5/site-visit/unscheduled/', caqa_phase4_5_views.phase5_chairman_unscheduled_visit, name='phase5_chairman_unscheduled_visit'),
    path('<int:pk>/phase5/site-visit/save-all/', caqa_phase4_5_views.phase5_save_all_site_visit, name='phase5_save_all_site_visit'),
    path('<int:pk>/phase5/site-visit-activity/', caqa_phase4_5_views.phase5_site_visit_record_activity, name='phase5_site_visit_activity'),
    path('<int:pk>/phase5/issue-draft-report/', caqa_phase4_5_views.phase5_issue_draft_report, name='phase5_issue_draft_report'),
    path('<int:pk>/phase5/right-of-reply/', caqa_phase4_5_views.phase5_university_right_of_reply, name='phase5_uni_right_of_reply'),
    path('<int:pk>/phase5/final-visit-report/', caqa_phase4_5_views.phase5_submit_final_visit_report, name='phase5_submit_final_report'),
    path('<int:pk>/phase5/recommendations/send-to-uni/', caqa_phase4_5_views.phase5_council_send_recommendations, name='phase5_council_send_recommendations'),
    path('<int:pk>/phase5/recommendations/uni-reply/', caqa_phase4_5_views.phase5_uni_reply_recommendations, name='phase5_uni_reply_recommendations'),
    path('<int:pk>/phase5/technical-review/form/', caqa_phase4_5_views.phase5_form_technical_review_committee, name='phase5_form_tech_committee'),
    path('<int:pk>/phase5/technical-review/submit/', caqa_phase4_5_views.phase5_submit_technical_review, name='phase5_submit_tech_review'),

    # CAQA Yemen Official 6-Phase Cycle — Phase 6 Endpoints (الملف الجامع + جلسة القرار النهائي + الدفعة 3 (30%) وبراءة الذمة + الشهادة)
    path('<int:pk>/phase6/', caqa_phase6_views.caqa_phase6_console, name='caqa_phase6_console'),
    path('<int:pk>/phase6/compile-dossier/', caqa_phase6_views.phase6_dg_compile_comprehensive_dossier, name='phase6_dg_compile_dossier'),
    path('<int:pk>/phase6/open-session/', caqa_phase6_views.phase6_chairman_open_final_session, name='phase6_chairman_open_session'),
    path('<int:pk>/phase6/session-action/', caqa_phase6_views.phase6_final_session_action, name='phase6_final_session_action'),
    path('<int:pk>/phase6/cast-vote/', caqa_phase6_views.phase6_board_cast_tier_vote, name='phase6_board_cast_vote'),
    path('<int:pk>/phase6/finalize-decision/', caqa_phase6_views.phase6_chairman_finalize_decision, name='phase6_chairman_finalize_decision'),
    path('<int:pk>/phase6/upload-inst3/', caqa_phase6_views.phase6_upload_installment_3_receipt, name='phase6_upload_inst3'),
    path('<int:pk>/phase6/finance-verify-inst3/', caqa_phase6_views.phase6_finance_verify_installment_3_clearance, name='phase6_finance_verify_inst3'),
    path('<int:pk>/phase6/issue-certificate/', caqa_phase6_views.phase6_issue_official_certificate, name='phase6_issue_certificate'),

    # Phase 2 Strict Evaluation Cycle Endpoints
    path('<int:pk>/refer-to-evaluation/', phase2_views.dg_accreditation_refer_to_evaluation, name='dg_refer_to_evaluation'),
    path('<int:pk>/dispatch-visit-plan/', phase2_views.dg_evaluation_dispatch_visit_plan, name='dg_dispatch_visit_plan'),
    path('<int:pk>/preliminary-comparison/', phase2_views.chairperson_preliminary_comparison_report, name='preliminary_comparison_report'),
    path('<int:pk>/team-tasks/', phase2_views.team_tasks_manage, name='team_tasks_manage'),
    path('team-tasks/<int:task_pk>/submit/', phase2_views.team_task_submit, name='team_task_submit'),

    # Self-Study (SSR) & Indicators Evaluation
    path('<int:pk>/self-study/', views.self_study_edit, name='self_study_edit'),
    path('<int:pk>/self-study/alias/', views.self_study_edit, name='self_study'),
    path('<int:pk>/self-study/indicators/', views.self_study_indicators_edit, name='self_study_indicators_edit'),
    path('<int:pk>/self-study/report/', views.self_study_report_view, name='self_study_report_view'),

    # Evidence, Desk Review & External Review
    path('<int:pk>/evidences/', views.evidence_manage, name='evidence_manage'),
    path('<int:pk>/desk-review/', views.desk_review_process, name='desk_review_process'),
    path('<int:pk>/review-team/', views.assign_review_team, name='assign_review_team'),
    path('<int:pk>/assign-team/', views.assign_review_team, name='assign_review_team_alias'),
    path('<int:pk>/evaluation-rubrics/', views.external_rubrics_evaluation, name='external_rubrics_evaluation'),
    path('<int:pk>/coi/', views.coi_declare, name='coi_declare'),
    path('<int:pk>/coi-declare/', views.coi_declare, name='coi_declare_alias'),
    path('<int:pk>/external-report/', views.external_report_manage, name='external_report_manage'),
    
    # مخرجات وتقارير التقييم الخارجي السبعة وسجل الوثائق
    path('<int:pk>/desk-report/', reviewer_views.reviewer_desk_report_manage, name='reviewer_desk_report_manage'),
    path('<int:pk>/desk-report/view/', reviewer_views.reviewer_desk_report_manage, name='reviewer_desk_report'),
    path('<int:pk>/clarifications/', reviewer_views.reviewer_clarifications_manage, name='reviewer_clarifications_manage'),
    path('<int:pk>/clarifications/view/', reviewer_views.reviewer_clarifications_manage, name='reviewer_clarifications'),
    path('<int:pk>/clarifications/create/', reviewer_views.reviewer_clarification_create, name='reviewer_clarification_create'),
    path('clarifications/<int:pk>/forward/', reviewer_views.reviewer_clarification_forward_to_uni, name='reviewer_clarification_forward'),
    path('clarifications/<int:pk>/respond/', reviewer_views.reviewer_clarification_respond, name='reviewer_clarification_respond'),
    path('clarifications/<int:pk>/close/', reviewer_views.reviewer_clarification_close, name='reviewer_clarification_close'),
    path('<int:pk>/visit-minutes/', reviewer_views.reviewer_visit_minutes_manage, name='reviewer_visit_minutes_manage'),
    path('<int:pk>/visit-minutes/view/', reviewer_views.reviewer_visit_minutes_manage, name='reviewer_visit_minutes'),
    path('<int:pk>/preliminary-findings/', reviewer_views.reviewer_preliminary_findings_manage, name='reviewer_preliminary_findings_manage'),
    path('<int:pk>/preliminary-findings/view/', reviewer_views.reviewer_preliminary_findings_manage, name='reviewer_preliminary_findings'),
    path('<int:pk>/dossier-registry/', reviewer_views.reviewer_dossier_registry_view, name='reviewer_dossier_registry'),
    path('deliverable/<str:doc_kind>/<int:pk>/download/', reviewer_views.reviewer_deliverable_download, name='reviewer_deliverable_download'),
    
    # المخرج رقم 7: التقرير النهائي للتقييم الخارجي والمسار التنظيمي الخماسي
    path('<int:pk>/final-report/', final_report_views.final_external_report_detail, name='final_external_report_detail'),
    path('<int:pk>/final-report/edit/', final_report_views.final_external_report_edit, name='final_external_report_edit'),
    path('<int:pk>/final-report/dg-register/', final_report_views.final_report_dg_register, name='final_report_dg_register'),
    path('<int:pk>/final-report/docket-for-council/', final_report_views.final_report_docket_for_council, name='final_report_docket_for_council'),
    path('<int:pk>/final-report/discuss-council/', final_report_views.final_report_record_council_discussion, name='final_report_record_council_discussion'),
    
    path('<int:pk>/comparison-dashboard/', views.secretariat_comparison_dashboard, name='secretariat_comparison_dashboard'),
    path('<int:pk>/comparison-export/', views.secretariat_comparison_export, name='secretariat_comparison_export'),
    path('<int:pk>/dossier-17/', views.application_dossier_17_view, name='application_dossier_17_view'),
    path('<int:pk>/ai-analyzer/', views.ai_quality_analyzer_view, name='ai_quality_analyzer'),
    path('<int:pk>/grievance/create/', views.grievance_create, name='grievance_create'),
    path('grievances/', views.grievances_list, name='grievances_list'),
    path('grievances/<int:pk>/review/', views.grievance_review, name='grievance_review'),
    path('<int:pk>/timeline/', views.application_timeline, name='application_timeline'),
    path('evidence/download/<int:pk>/', views.evidence_download, name='evidence_download'),
    path('evidence/<int:pk>/edit/', views.evidence_edit, name='evidence_edit'),
    path('evidence/<int:pk>/delete/', views.evidence_delete, name='evidence_delete'),
]
