from django.urls import path
from . import views

app_name = 'downloader'

urlpatterns = [
    path('', views.index, name='index'),
    path('api/analyze/', views.api_analyze, name='api_analyze'),
    path('api/download/', views.api_download, name='api_download'),
    path('api/status/<uuid:job_id>/', views.api_status, name='api_status'),
    path('api/file/<uuid:job_id>/', views.api_file, name='api_file'),
    path('api/delete/<uuid:job_id>/', views.api_delete, name='api_delete'),
    path('api/cookies/upload/', views.api_upload_cookies, name='api_upload_cookies'),
    path('api/cookies/clear/', views.api_clear_cookies, name='api_clear_cookies'),
]
