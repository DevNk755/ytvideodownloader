from django.contrib import admin
from .models import DownloadJob


@admin.register(DownloadJob)
class DownloadJobAdmin(admin.ModelAdmin):
    list_display = ('title', 'platform', 'quality_label', 'status', 'progress', 'created_at')
