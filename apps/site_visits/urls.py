from django.urls import path
from . import views

app_name = 'site_visits'

urlpatterns = [
    path('official-visits/', views.official_visits_registry, name='official_visits_registry'),
    path('official-visits/create/', views.official_visit_create, name='official_visit_create'),
    path('official-visits/<int:visit_pk>/extend/', views.official_visit_extend, name='official_visit_extend'),
    path('official-visits/<int:visit_pk>/complete/', views.official_visit_complete, name='official_visit_complete'),
    path('app/<int:app_pk>/', views.site_visit_console, name='console'),
    path('<int:app_pk>/', views.site_visit_console, name='console_short'),
]
