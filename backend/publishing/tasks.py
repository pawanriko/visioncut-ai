from __future__ import annotations

import os
import tempfile
from datetime import datetime
from pathlib import Path

from celery import shared_task
from django.utils import timezone

from projects.storage import download_to_path
from .models import PublishJob
from .youtube import (
    build_request_body,
    get_connected_channel_for_user,
    get_youtube_service_for_user,
    upload_video_resumable,
    uploads_today_count,
    youtube_oauth_configured,
)


def _fail(job: PublishJob, message: str) -> dict:
    job.state = PublishJob.STATE_FAILED
    job.error = str(message)[:1000]
    job.save(update_fields=['state', 'error', 'updated_at'])
    return {'ok': False, 'job_id': str(job.id), 'error': job.error}


@shared_task(bind=True, max_retries=1)
def run_publish_job(self, job_id: str):
    """Upload one queued PublishJob to YouTube (resumable, worker-side)."""
    job = PublishJob.objects.select_related('asset', 'project').filter(id=job_id).first()
    if job is None:
        return {'error': 'not found'}
    if job.state in (PublishJob.STATE_DONE, PublishJob.STATE_FAILED, PublishJob.STATE_CANCELED):
        return {'ok': False, 'state': job.state}
    if job.state == PublishJob.STATE_UPLOADING:
        return {'ok': False, 'already_running': True}

    # Claim exactly once so a duplicate delivery cannot upload twice.
    claimed = PublishJob.objects.filter(id=job.id, state=PublishJob.STATE_QUEUED).update(
        state=PublishJob.STATE_UPLOADING,
        error='',
        updated_at=timezone.now(),
    )
    if not claimed:
        job.refresh_from_db(fields=['state'])
        return {'ok': False, 'state': job.state}
    job.refresh_from_db()

    tmp_path = None
    try:
        asset = job.asset
        if asset is None or not asset.storage_key:
            return _fail(job, 'Source video is missing. Re-export or re-upload the clip, then publish again.')
        if not youtube_oauth_configured():
            return _fail(job, 'YouTube OAuth is not configured on the server.')
        if not get_connected_channel_for_user(job.owner):
            return _fail(job, 'Connect your YouTube channel first.')

        metadata = job.metadata or {}
        try:
            max_per_day = int(metadata.get('max_per_day') or 3)
        except (TypeError, ValueError):
            max_per_day = 3
        max_per_day = min(5, max(1, max_per_day))
        done_today = uploads_today_count(job.owner)
        if done_today >= max_per_day:
            return _fail(job, f'Daily upload cap reached ({done_today}/{max_per_day}). Remaining clips stay queued for tomorrow.')

        service = get_youtube_service_for_user(job.owner)
        if service is None:
            return _fail(job, 'YouTube connection not available. Reconnect your channel in Settings.')

        suffix = Path(asset.name).suffix.lower() or '.mp4'
        if not suffix.startswith('.') or len(suffix) > 10:
            suffix = '.mp4'
        fd, tmp_path = tempfile.mkstemp(prefix=f'publish_{job.id}_', suffix=suffix)
        os.close(fd)
        download_to_path(asset.storage_key, tmp_path)

        tags = job.tags or []
        if isinstance(tags, str):
            tags = [t.strip() for t in tags.split(',') if t.strip()]
        meta = {
            'title': job.title or asset.name,
            'description': job.description or '',
            'tags': ';'.join(tags) if isinstance(tags, list) else str(tags),
            'privacy': job.privacy or 'private',
            'publish_at': metadata.get('publish_at_raw') or '',
            'containsSyntheticMedia': bool(job.contains_synthetic_media),
            'categoryId': str(metadata.get('category_id') or '22'),
        }
        body = build_request_body(asset.name, meta)
        video_id = upload_video_resumable(service, Path(tmp_path), body)

        job.state = PublishJob.STATE_DONE
        job.remote_id = video_id
        job.remote_url = f'https://youtu.be/{video_id}'
        job.error = ''
        publish_at = (body.get('status') or {}).get('publishAt')
        if publish_at:
            try:
                job.publish_at = datetime.fromisoformat(publish_at)
            except ValueError:
                pass
        job.save()
        return {'ok': True, 'job_id': str(job.id), 'remote_id': video_id}
    except Exception as exc:  # noqa: BLE001 - job error is reported to the user
        try:
            job.refresh_from_db(fields=['state'])
            if job.state != PublishJob.STATE_DONE:
                return _fail(job, f'{exc.__class__.__name__}: {exc}')
        except Exception:
            pass
        return {'ok': False, 'job_id': str(job.id), 'error': str(exc)}
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except Exception:
                pass
