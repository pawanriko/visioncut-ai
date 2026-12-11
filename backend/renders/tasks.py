from __future__ import annotations

import os
import shutil
import tempfile
import time

from celery import shared_task
from django.db import transaction
from django.utils import timezone

from .models import RenderEntitlement, RenderJob
from projects.models import Asset
from projects.storage import upload_fileobj


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def run_render_job(self, job_id: str):
    """Render a long-form EDL on the server with native FFmpeg.

    - Reads EDL JSON (not the video upload from the browser)
    - Composites every track with renders.edl_render.render_edl
    - Uploads the finished MP4 to R2 (or the local media fallback)
    - Registers the output as a project video asset so it can be published
    - Reports real encode progress and stops promptly when cancelled
    - Refunds the consumed render credit if no output was produced
    """
    started = time.monotonic()

    # Claim the job exactly once. A duplicate delivery (or a late cancellation
    # racing the worker) must not start a second encode or overwrite state.
    with transaction.atomic():
        locked = (
            RenderJob.objects.select_for_update()
            .filter(id=job_id)
            .first()
        )
        if locked is None:
            return {'error': 'not found'}
        if locked.state == RenderJob.STATE_CANCELED:
            _refund_locked(locked)
            return {'ok': False, 'canceled': True}
        if locked.state in (RenderJob.STATE_DONE, RenderJob.STATE_FAILED):
            return {'ok': False, 'state': locked.state}
        if locked.state == RenderJob.STATE_RUNNING:
            return {'ok': False, 'already_running': True}
        locked.state = RenderJob.STATE_RUNNING
        locked.started_at = timezone.now()
        locked.progress_pct = 1
        locked.eta_seconds = None
        locked.error = ''
        locked.save(update_fields=['state', 'started_at', 'progress_pct', 'eta_seconds', 'error', 'updated_at'])
        job = locked

    tmpdir = tempfile.mkdtemp(prefix='render_')
    try:
        from .edl_render import RenderCancelled, render_edl

        def is_cancelled() -> bool:
            return RenderJob.objects.filter(id=job.id, state=RenderJob.STATE_CANCELED).exists()

        def set_progress(pct: int) -> None:
            pct = max(1, min(99, int(pct)))
            elapsed = max(0.1, time.monotonic() - started)
            eta = int(elapsed * (100 - pct) / pct) if pct > 0 else None
            RenderJob.objects.filter(id=job.id).exclude(state=RenderJob.STATE_CANCELED).update(
                progress_pct=pct,
                eta_seconds=eta,
                updated_at=timezone.now(),
            )

        out_path, width, height, duration = render_edl(
            job,
            job.input_edl or {},
            tmpdir,
            on_progress=set_progress,
            is_cancelled=is_cancelled,
        )
        if is_cancelled():
            raise RenderCancelled('Render canceled by user.')

        set_progress(94)
        out_key = f"renders/{job.owner_id}/{job.project_id}/{job.id}.mp4"
        with open(out_path, 'rb') as fh:
            upload_fileobj(fh, out_key, content_type='video/mp4')
        size_bytes = os.path.getsize(out_path)

        with transaction.atomic():
            locked = RenderJob.objects.select_for_update().get(id=job.id)
            if locked.state == RenderJob.STATE_CANCELED:
                return {'ok': False, 'canceled': True}
            asset, _created = Asset.objects.get_or_create(
                owner=locked.owner,
                storage_key=out_key,
                defaults={
                    'project': locked.project,
                    'type': Asset.TYPE_VIDEO,
                    'source': Asset.SOURCE_GENERATED,
                    'name': f'Rendered video {str(locked.id)[:8]}.mp4',
                    'content_type': 'video/mp4',
                    'size_bytes': size_bytes,
                    'duration_seconds': duration,
                    'width': width,
                    'height': height,
                    'metadata': {
                        'kind': 'server_render',
                        'render_job_id': str(locked.id),
                        'project_id': str(locked.project_id),
                    },
                },
            )
            locked.output_storage_key = out_key
            locked.output_size_bytes = size_bytes
            locked.state = RenderJob.STATE_DONE
            locked.progress_pct = 100
            locked.eta_seconds = 0
            locked.error = ''
            locked.finished_at = timezone.now()
            locked.save()
        return {'ok': True, 'job_id': str(job.id), 'asset_id': str(asset.id)}
    except Exception as exc:
        from .edl_render import RenderCancelled

        with transaction.atomic():
            locked = RenderJob.objects.select_for_update().filter(id=job.id).first()
            if locked is None:
                return {'ok': False, 'error': str(exc)}
            was_cancelled = locked.state == RenderJob.STATE_CANCELED or isinstance(exc, RenderCancelled)
            if was_cancelled:
                locked.state = RenderJob.STATE_CANCELED
                locked.error = locked.error or 'Canceled by user.'
                locked.save(update_fields=['state', 'error', 'updated_at'])
            elif locked.state not in (RenderJob.STATE_DONE,):
                locked.state = RenderJob.STATE_FAILED
                locked.error = str(exc)[:4000]
                locked.finished_at = timezone.now()
                locked.save(update_fields=['state', 'error', 'finished_at', 'updated_at'])
            if not locked.output_storage_key:
                _refund_locked(locked)
            return {'ok': False, 'canceled': was_cancelled, 'error': locked.error}
    finally:
        shutil.rmtree(tmpdir, ignore_errors=True)


def _refund_locked(job: RenderJob) -> None:
    """Refund a consumed render credit. Caller must hold a DB transaction."""
    if not job.entitlement_consumed or job.output_storage_key:
        return
    entitlement, _ = RenderEntitlement.objects.select_for_update().get_or_create(
        owner=job.owner,
        defaults={'credits_remaining': 0},
    )
    entitlement.credits_remaining += 1
    entitlement.save(update_fields=['credits_remaining', 'updated_at'])
    job.entitlement_consumed = False
    job.save(update_fields=['entitlement_consumed', 'updated_at'])
