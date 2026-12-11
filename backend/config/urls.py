from django.contrib import admin
from django.urls import path, include

urlpatterns = [
    path('admin/', admin.site.urls),
    path('api/accounts/', include('accounts.urls')),
    path('api/projects/', include('projects.urls')),
    path('api/ai/', include('ai.urls')),
    path('api/renders/', include('renders.urls')),
    path('api/publishing/', include('publishing.urls')),
]
