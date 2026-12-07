from django.contrib.auth import views as auth_views
from django.urls import include, path

urlpatterns = [
    path('', include('core.urls')),
    path(
        'accounts/login/',
        auth_views.LoginView.as_view(template_name='registration/login.html', next_page='build_list'),
        name='login',
    ),
    path('accounts/logout/', auth_views.LogoutView.as_view(next_page='catalog'), name='logout'),
]
