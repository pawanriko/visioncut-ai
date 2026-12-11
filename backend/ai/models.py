from __future__ import annotations
import uuid
from django.conf import settings
from django.db import models
from projects.models import Project, Asset


class AutoCutJob(models.Model):
    STATE_QUEUED = 'queued'
    STATE_RUNNING = 'running'
    STATE_DONE = 'done'
    STATE_FAILED = 'failed'
    STATE_CANCELED = 'canceled'
    STATE_CHOICES = [
        (STATE_QUEUED,'Queued'),(STATE_RUNNING,'Running'),(STATE_DONE,'Done'),(STATE_FAILED,'Failed'),(STATE_CANCELED,'Canceled')
    ]

    STEP_IMPORT = 'import'
    STEP_TRANSCRIBING = 'transcribing'
    STEP_SCORING = 'scoring'
    STEP_CUTTING = 'cutting'
    STEP_DONE = 'done'

    id = models.UUIDField(primary_key=True, default=uuid.uuid4, editable=False)
    owner = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='autocut_jobs')
    project = models.ForeignKey(Project, on_delete=models.CASCADE, related_name='autocut_jobs')
    source_asset = models.ForeignKey(Asset, on_delete=models.SET_NULL, null=True, blank=True, related_name='autocut_jobs')
    state = models.CharField(max_length=20, choices=STATE_CHOICES, default=STATE_QUEUED)
    step = models.CharField(max_length=30, default=STEP_IMPORT)
    progress_pct = models.PositiveIntegerField(default=0)
    eta_seconds = models.IntegerField(null=True, blank=True)
    error = models.TextField(blank=True, default='')
    # Options: template_id, caption style, language hints, etc.
    options = models.JSONField(default=dict, blank=True)
    # Result: list of candidates [{asset_id, project_id, start, end, score, title, hashtags, duration_seconds}]
    result = models.JSONField(default=dict, blank=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        ordering = ['-created_at']

    def __str__(self):
        return f'AutoCutJob({self.id},{self.state},{self.step})'
