from django.urls import path
from . import views, complaint_views

app_name = 'grievances'

urlpatterns = [
    # نظام الشكاوى الرسمي ضد المؤسسات والبرامج المعتمدة (دليل أبريل 2022 ص64–65)
    path('complaints/', complaint_views.complaints_list, name='complaints_list'),
    path('complaints/submit/', complaint_views.complaint_create, name='complaint_create'),
    path('complaints/<int:pk>/', complaint_views.complaint_detail, name='complaint_detail'),
    path('complaints/<int:pk>/send-to-institution/', complaint_views.complaint_send_to_institution, name='complaint_send_to_institution'),
    path('complaints/<int:pk>/institution-reply/', complaint_views.complaint_institution_reply, name='complaint_institution_reply'),
    path('complaints/<int:pk>/form-committee/', complaint_views.complaint_form_investigation_committee, name='complaint_form_committee'),
    path('complaints/<int:pk>/submit-report/', complaint_views.complaint_submit_investigation_report, name='complaint_submit_report'),
    path('complaints/<int:pk>/council-decision/', complaint_views.complaint_council_decision, name='complaint_council_decision'),

    path('', views.grievances_list, name='list'),
    path('submit/<int:decision_pk>/', views.petition_submit, name='submit'),
    path('draft/new/<int:decision_pk>/', views.draft_create, name='draft_create'),
    path('<int:pk>/draft/edit/', views.draft_edit, name='draft_edit'),
    path('<int:pk>/draft/submit/', views.draft_submit, name='draft_submit'),
    path('<int:pk>/draft/discard/', views.draft_discard, name='draft_discard'),
    path('<int:pk>/', views.grievance_detail, name='detail'),
    path('<int:pk>/legal-review/', views.legal_review, name='legal_review'),
    path('<int:pk>/form-committee/', views.form_committee, name='form_committee'),
    path('<int:pk>/coi-declaration/', views.coi_declaration, name='coi_declaration'),
    path('<int:pk>/dispatch-dossier/', views.dispatch_dossier, name='dispatch_dossier'),
    path('<int:pk>/workspace/', views.committee_workspace, name='workspace'),
    path('<int:pk>/legal-sign-report/', views.legal_sign_committee_report_view, name='legal_sign_committee_report'),
    path('<int:pk>/issue-ruling/', views.issue_grievance_ruling_view, name='issue_ruling'),
    path('<int:pk>/legal-sign-ruling/', views.legal_sign_final_ruling_view, name='legal_sign_final_ruling'),
    path('<int:pk>/finance-refund/', views.finance_refund_grievance_fee_view, name='finance_refund_fee'),
    path('<int:pk>/council-vote/', views.council_vote, name='council_vote'),
]
