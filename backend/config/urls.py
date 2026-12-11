from django.contrib import admin
from django.http import JsonResponse
from django.urls import path, include


def health(_request):
    """Liveness probe for load balancers / deploy platforms."""
    return JsonResponse({'ok': True, 'service': 'visioncut-ai'})


urlpatterns = [
    path('health/', health, name='health'),
    path('admin/', admin.site.urls),
    path('api/accounts/', include('accounts.urls')),
    path('api/projects/', include('projects.urls')),
    path('api/ai/', include('ai.urls')),
    path('api/renders/', include('renders.urls')),
    path('api/publishing/', include('publishing.urls')),
]
