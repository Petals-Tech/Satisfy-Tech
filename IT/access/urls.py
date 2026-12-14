from django.urls import path
from . import views

urlpatterns = [
    path('', views.login_user, name = 'login'),
    path('logout/', views.logout_user, name = 'logout'),
    
    # Change password view (links to your change_password view)
    path('accounts/password-change/', views.change_password, name='change_password'),
]