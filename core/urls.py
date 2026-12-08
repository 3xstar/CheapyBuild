from django.urls import path

from . import views

urlpatterns = [
    path('', views.catalog, name='catalog'),
    path('components/<int:pk>/', views.component_detail, name='component_detail'),
    path('components/<int:pk>/refresh/', views.refresh_avito, name='component_refresh'),
    path('builds/', views.build_list, name='build_list'),
    path('builds/new/', views.build_create, name='build_create'),
    path('builds/<int:pk>/', views.build_detail, name='build_detail'),
    path('builds/<int:pk>/save/', views.build_save, name='build_save'),
    path('builds/<int:pk>/edit/', views.build_edit, name='build_edit'),
    path('builds/<int:pk>/delete/', views.build_delete, name='build_delete'),
    path('accounts/register/', views.register, name='register'),
]
