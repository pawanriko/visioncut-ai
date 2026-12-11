from __future__ import annotations
import uuid
from django.conf import settings
from django.db import models
from projects.models import Project


class RenderJob(models.Model):
    STATE_QUEUED = 'queued'
    STATE_RUNNING = 'running'
    STATE_DONE = 'done'
    STATE_FAILED = 'failed'
    STATE_CANCELED = 'canceled'
    STATE_CHOICES = [
        (STATE_QUEUED, 'Queued'),
        (STATE_RUNNING, 'Rendering'),
        (STATE_DONE, 'Done'),
        (STATE_FAILED, 'Failed'),
        (STATE_CANCELED, 'Canceled'),
    ]

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='render_jobs')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='render_jobs')
    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=STATE_QUEUED)
    progress_pct = models.PositiveIntegerField(default=0)
    eta_seconds = models.IntegerField(null=True, blank=True)
    # The input is a JSON edit description (EDL) - NOT the video.
    input_edl = models.JSONField(default=dict, blank=True)
    output_storage_key = models.CharField(max_length=700, blank=True, default='')
    output_size_bytes = models.BigIntegerField(default=0)
    duration_seconds = models.FloatField(default=0)
    resolution = models.CharField(max_length=20, blank=True, default='1080p')
    aspect_ratio = models.CharField(max_length=10, blank=True, default='16:9')
    error = models.TextField(blank=True, default='')
    # paid gate / metering
    requires_entitlement = models.BooleanField(default=True)
    entitlement_consumed = models.BooleanField(default=False)
    metadata = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)
    started_at = models.DateTimeField(null=True, blank=True)
    finished_at = models.DateTimeField(null=True, blank=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'RenderJob({self.id},{self.state})'


class RenderEntitlement(models.Model):
    """Paid gate for long renders. No payment gateway in v1; credits granted manually/admin.
    Each long render consumes one entitlement (metering)."""
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='render_entitlements')
    credits_remaining = models.PositiveIntegerField(default=0)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'RenderEntitlement({self.owner_id}:{self.credits_remaining})'
