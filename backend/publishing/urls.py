from django.urls import path
from . import views

urlpatterns = [
    path('jobs/', views.publish_jobs, name='publish_jobs'),
    path('jobs/<uuid:job_id>/', views.publish_job_detail, name='publish_job_detail'),
    path('youtube/status/', views.youtube_status, name='youtube_status'),
    path('youtube/connect/', views.youtube_connect, name='youtube_connect'),
    path('youtube/callback/', views.youtube_callback, name='youtube_callback'),
    path('youtube/upload/', views.youtube_upload, name='youtube_upload'),
]
