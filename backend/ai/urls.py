from django.urls import path
from . import views

urlpatterns = [
    path('health/', views.health, name='ai_health'),
    path('autocut/start/', views.autocut_start, name='autocut_start'),
    path('autocut/jobs/<uuid:job_id>/', views.autocut_job_detail, name='autocut_job_detail'),
    path('autocut/jobs/<uuid:job_id>/cancel/', views.autocut_job_cancel, name='autocut_job_cancel'),
    path('voiceover/', views.voiceover_generate, name='voiceover_generate'),
    path('captions/', views.auto_captions, name='auto_captions'),
]
