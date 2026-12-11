from __future__ import annotations
import uuid
from django.conf import settings
from django.db import models
from projects.models import Project, Asset


class PublishJob(models.Model):
    PLATFORM_YOUTUBE = 'youtube'
    PLATFORM_INSTAGRAM = 'instagram'
    PLATFORM_TIKTOK = 'tiktok'
    PLATFORM_CHOICES = [(PLATFORM_YOUTUBE,'YouTube'),(PLATFORM_INSTAGRAM,'Instagram'),(PLATFORM_TIKTOK,'TikTok')]

    STATE_QUEUED = 'queued'
    STATE_UPLOADING = 'uploading'
    STATE_DONE = 'done'
    STATE_FAILED = 'failed'
    STATE_CANCELED = 'canceled'
    STATE_CHOICES = [
        (STATE_QUEUED,'Queued'),(STATE_UPLOADING,'Uploading'),(STATE_DONE,'Done'),(STATE_FAILED,'Failed'),(STATE_CANCELED,'Canceled')
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='publish_jobs')
    project = models.ForeignKey(Project, on_delete=models.SET_NULL, null=True, blank=True, related_name='publish_jobs')
    asset = models.ForeignKey(Asset, on_delete=models.SET_NULL, null=True, blank=True, related_name='publish_jobs')
    platform = models.CharField(max_length=30, choices=PLATFORM_CHOICES)
    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=STATE_QUEUED)
    title = models.CharField(max_length=200, blank=True, default='')
    description = models.TextField(blank=True, default='')
    tags = models.JSONField(default=list, blank=True)
    privacy = models.CharField(max_length=30, blank=True, default='private')
    publish_at = models.DateTimeField(null=True, blank=True)
    # AI disclosure
    contains_synthetic_media = models.BooleanField(default=False)
    # Platform results
    remote_id = models.CharField(max_length=120, blank=True, default='')
    remote_url = models.URLField(blank=True, default='')
    error = models.TextField(blank=True, default='')
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.platform}:{self.state}:{self.id}'
