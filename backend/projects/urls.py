from django.urls import path
from . import views

urlpatterns = [
    path('', views.projects_list_create, name='projects'),
    path('upload-url/', views.upload_url, name='upload_url'),
    path('local-upload/<path:key>', views.local_upload, name='local_upload'),
    path('local-media/<path:key>', views.local_media, name='local_media'),
    path('assets/', views.assets_list_create, name='assets'),
    path('assets/<uuid:asset_id>/', views.asset_detail, name='asset_detail'),
    path('assets/<uuid:asset_id>/remove-bg/', views.asset_remove_bg, name='asset_remove_bg'),
    path('import/youtube/', views.import_youtube_link, name='import_youtube_link'),
    path('<uuid:project_id>/', views.project_detail, name='project_detail'),
    path('<uuid:project_id>/duplicate/', views.project_duplicate, name='project_duplicate'),
    path('<uuid:project_id>/edl/', views.project_edl, name='project_edl'),
    path('<uuid:project_id>/autosave/', views.project_autosave, name='project_autosave'),
]
