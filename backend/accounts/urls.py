from django.urls import path
from . import views

urlpatterns = [
    path('csrf/', views.csrf, name='csrf'),
    path('session/', views.session_view, name='session'),
    path('signup/', views.signup, name='signup'),
    path('login/', views.login_view, name='login'),
    path('logout/', views.logout_view, name='logout'),
    path('profile/', views.profile, name='profile'),
    path('keys/', views.keys_list_create, name='keys'),
    path('keys/<int:key_id>/', views.key_detail, name='key_detail'),
    path('keys/<int:key_id>/test/', views.key_test, name='key_test'),
]
