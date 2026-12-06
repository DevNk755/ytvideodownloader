import uuid
from django.db import models


class DownloadJob(models.Model):
    """Model kept for schema compatibility; active downloads are ephemeral in-memory."""

    STATUS_PENDING = 'pending'
    STATUS_EXTRACTING = 'extracting'
    STATUS_DOWNLOADING = 'downloading'
    STATUS_MERGING = 'merging'
    STATUS_COMPLETED = 'completed'
    STATUS_FAILED = 'failed'

    STATUS_CHOICES = [
        (STATUS_PENDING, 'Pending'),
        (STATUS_EXTRACTING, 'Extracting'),
        (STATUS_DOWNLOADING, 'Downloading'),
        (STATUS_MERGING, 'Merging'),
        (STATUS_COMPLETED, 'Completed'),
        (STATUS_FAILED, 'Failed'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    url = models.URLField(max_length=2000)
    title = models.CharField(max_length=500, default='Preparing download...')
    thumbnail = models.URLField(max_length=2000, blank=True, default='')
    platform = models.CharField(max_length=100, blank=True, default='Web')
    format_choice = models.CharField(max_length=120, default='best_mp4')
    quality_label = models.CharField(max_length=120, default='Best Quality (MP4)')
    algorithm_used = models.CharField(max_length=160, blank=True, default='')
    status = models.CharField(max_length=30, choices=STATUS_CHOICES, default=STATUS_PENDING)
    progress = models.FloatField(default=0.0)
    speed = models.CharField(max_length=64, blank=True, default='')
    eta = models.CharField(max_length=64, blank=True, default='')
    downloaded_bytes = models.BigIntegerField(default=0)
    total_bytes = models.BigIntegerField(default=0)
    stage_message = models.CharField(max_length=300, blank=True, default='Queued...')
    file_path = models.CharField(max_length=1000, blank=True, default='')
    file_name = models.CharField(max_length=500, blank=True, default='')
    file_size = models.BigIntegerField(default=0)
    error_message = models.TextField(blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self) -> str:
        return f"{self.title} ({self.status})"
