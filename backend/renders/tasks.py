from __future__ import annotations
import math
import os
import subprocess
import tempfile
from celery import shared_task
from django.utils import timezone

from .models import RenderJob
from projects.storage import download_to_path, upload_fileobj


@shared_task(bind=True, max_retries=2, default_retry_delay=30)
def run_render_job(self, job_id: str):
    """Server-side long render (Phase 1 skeleton, Phase 2 completes full EDL render).

    - Reads EDL JSON (not the video upload from browser)
    - Renders with native FFmpeg
    - Uploads output to R2
    - Updates progress/ETA/state honestly
    """
    try:
        job = RenderJob.objects.get(id=job_id)
    except RenderJob.DoesNotExist:
        return {'error': 'not found'}

    if job.state == RenderJob.STATE_CANCELED:
        return {'ok': False, 'canceled': True}

    job.state = RenderJob.STATE_RUNNING
    job.started_at = timezone.now()
    job.progress_pct = 1
    job.eta_seconds = None
    job.error = ''
    job.save(update_fields=['state', 'started_at', 'progress_pct', 'eta_seconds', 'error', 'updated_at'])

    tmpdir = tempfile.mkdtemp(prefix='render_')
    out_path = os.path.join(tmpdir, f'{job.id}.mp4')
    try:
        edl = job.input_edl or {}
        # Phase 1 skeleton: if EDL contains a single primary source asset key, transcode it to target.
        # Phase 2 will implement full multi-track/timeline composition.
        source_key = _find_primary_source_key(edl)
        if not source_key:
            raise RuntimeError('No source media found in the edit description. (Phase 1 server render skeleton requires a primary source asset; full long-render composition is completed in Phase 2.)')

        src_path = os.path.join(tmpdir, 'source')
        download_to_path(source_key, src_path)

        target_w, target_h = (1920, 1080)
        if job.aspect_ratio == '9:16':
            target_w, target_h = (1080, 1920)
        elif job.aspect_ratio == '1:1':
            target_w, target_h = (1080, 1080)

        # Basic FFmpeg render (real). Progress is coarse in Phase 1 skeleton.
        job.progress_pct = 5
        job.save(update_fields=['progress_pct', 'updated_at'])
        cmd = [
            'ffmpeg', '-y', '-i', src_path,
            '-vf', f"scale={target_w}:{target_h}:force_original_aspect_ratio=decrease,pad={target_w}:{target_h}:(ow-iw)/2:(oh-ih)/2,format=yuv420p",
            '-c:v', 'libx264', '-preset', 'veryfast', '-crf', '23',
            '-c:a', 'aac', '-b:a', '128k',
            '-movflags', '+faststart',
            out_path,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            raise RuntimeError((proc.stderr or proc.stdout or 'FFmpeg failed')[-2000:])

        job.progress_pct = 90
        job.save(update_fields=['progress_pct', 'updated_at'])

        out_key = f"renders/{job.owner_id}/{job.project_id}/{job.id}.mp4"
        with open(out_path, 'rb') as f:
            upload_fileobj(f, out_key, content_type='video/mp4')
        job.output_storage_key = out_key
        job.output_size_bytes = os.path.getsize(out_path)
        job.state = RenderJob.STATE_DONE
        job.progress_pct = 100
        job.eta_seconds = 0
        job.finished_at = timezone.now()
        job.save()
        return {'ok': True, 'job_id': str(job.id)}
    except Exception as exc:
        job.state = RenderJob.STATE_FAILED
        job.error = str(exc)[:4000]
        job.finished_at = timezone.now()
        job.save(update_fields=['state', 'error', 'finished_at', 'updated_at'])
        return {'ok': False, 'error': job.error}
    finally:
        try:
            for name in os.listdir(tmpdir):
                try: os.remove(os.path.join(tmpdir, name))
                except Exception: pass
            os.rmdir(tmpdir)
        except Exception:
            pass


def _find_primary_source_key(edl: dict) -> str:
    # Look for an asset with storage_key in EDL assets or track clips.
    for a in (edl.get('assets') or []):
        if isinstance(a, dict) and a.get('storage_key') and a.get('type') in ('video', None):
            return a['storage_key']
    for t in (edl.get('tracks') or []):
        for c in (t.get('clips') or []):
            if isinstance(c, dict) and c.get('storage_key') and c.get('type') == 'video':
                return c['storage_key']
    return ''
