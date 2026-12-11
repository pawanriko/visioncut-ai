from __future__ import annotations
import uuid
from django.conf import settings
from django.db import models


class Project(models.Model):
    ASPECT_16_9 = '16:9'
    ASPECT_9_16 = '9:16'
    ASPECT_1_1 = '1:1'
    ASPECT_CHOICES = [(ASPECT_16_9,'16:9'),(ASPECT_9_16,'9:16'),(ASPECT_1_1,'1:1')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='projects')
    name = models.CharField(max_length=200, default='Untitled project')
    aspect_ratio = models.CharField(max_length=10, choices=ASPECT_CHOICES, default=ASPECT_16_9)
    width = models.PositiveIntegerField(default=1920)
    height = models.PositiveIntegerField(default=1080)
    fps = models.PositiveIntegerField(default=30)
    duration_seconds = models.FloatField(default=0)
    thumbnail_key = models.CharField(max_length=500, blank=True, default='')
    # The edit decision list / full timeline state (JSON). Autosaved on every change.
    edl = models.JSONField(default=dict, blank=True)
    edl_version = models.PositiveIntegerField(default=1)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-updated_at']

    def __str__(self):
        return f'{self.name} ({self.id})'


class Asset(models.Model):
    TYPE_VIDEO = 'video'
    TYPE_IMAGE = 'image'
    TYPE_AUDIO = 'audio'
    TYPE_CHOICES = [(TYPE_VIDEO,'video'),(TYPE_IMAGE,'image'),(TYPE_AUDIO,'audio')]

    SOURCE_UPLOAD = 'upload'
    SOURCE_YOUTUBE_OWN = 'youtube_own'
    SOURCE_GENERATED = 'generated'
    SOURCE_STOCK = 'stock'
    SOURCE_CHOICES = [(SOURCE_UPLOAD,'upload'),(SOURCE_YOUTUBE_OWN,'youtube_own'),(SOURCE_GENERATED,'generated'),(SOURCE_STOCK,'stock')]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='assets')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='assets', null=True, blank=True)
    type = models.CharField(max_length=20, choices=TYPE_CHOICES)
    source = models.CharField(max_length=30, choices=SOURCE_CHOICES, default=SOURCE_UPLOAD)
    name = models.CharField(max_length=255)
    # Storage location (R2 key) and/or original URL (for YouTube link imports)
    storage_key = models.CharField(max_length=700, blank=True, default='')
    content_type = models.CharField(max_length=120, blank=True, default='')
    size_bytes = models.BigIntegerField(default=0)
    duration_seconds = models.FloatField(default=0)
    width = models.PositiveIntegerField(default=0)
    height = models.PositiveIntegerField(default=0)
    fps = models.FloatField(default=0)
    sha256 = models.CharField(max_length=64, blank=True, default='')
    # For YouTube link imports
    youtube_video_id = models.CharField(max_length=40, blank=True, default='')
    youtube_channel_id = models.CharField(max_length=80, blank=True, default='')
    source_url = models.URLField(blank=True, default='')
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'{self.type}:{self.name}'
