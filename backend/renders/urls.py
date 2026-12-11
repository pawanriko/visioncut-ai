from django.urls import path
from . import views

urlpatterns = [
    path('', views.render_jobs, name='render_jobs'),
    path('<uuid:job_id>/', views.render_job_detail, name='render_job_detail'),
    path('<uuid:job_id>/cancel/', views.render_job_cancel, name='render_job_cancel'),
    path('entitlement/', views.entitlement_view, name='render_entitlement'),
]
