from __future__ import annotations
import json
from django.http import JsonResponse, HttpRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_GET, require_POST
from django.contrib.auth.decorators import login_required

from projects.models import Project
from .models import RenderJob, RenderEntitlement
from .services import create_long_render_job, get_entitlement, refund_long_render_entitlement


def _json(request: HttpRequest):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return {}


def _job_payload(j: RenderJob):
    from projects.storage import presign_get
    download_url = presign_get(j.output_storage_key) if j.output_storage_key else ''
    return {
        'id': str(j.id),
        'project_id': str(j.project_id),
        'state': j.state,
        'progress_pct': j.progress_pct,
        'eta_seconds': j.eta_seconds,
        'output_storage_key': j.output_storage_key,
        'download_url': download_url,
        'output_size_bytes': j.output_size_bytes,
        'duration_seconds': j.duration_seconds,
        'resolution': j.resolution,
        'aspect_ratio': j.aspect_ratio,
        'error': j.error,
        'requires_entitlement': j.requires_entitlement,
        'entitlement_consumed': j.entitlement_consumed,
        'created_at': j.created_at.isoformat(),
        'updated_at': j.updated_at.isoformat(),
        'started_at': j.started_at.isoformat() if j.started_at else None,
        'finished_at': j.finished_at.isoformat() if j.finished_at else None,
    }


@login_required
@require_http_methods(['GET', 'POST'])
def render_jobs(request):
    if request.method == 'GET':
        qs = RenderJob.objects.filter(owner=request.user).order_by('-created_at')[:100]
        return JsonResponse({'jobs': [_job_payload(j) for j in qs]})

    data = _json(request)
    project_id = data.get('project_id')
    if not project_id:
        return JsonResponse({'error': 'project_id is required.'}, status=400)
    project = get_object_or_404(Project, id=project_id, owner=request.user)
    edl = data.get('edl') if isinstance(data.get('edl'), dict) else project.edl
    try:
        duration = float(data.get('duration_seconds') or edl.get('duration_seconds') or project.duration_seconds or 0)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'duration_seconds must be a number.'}, status=400)
    resolution = (data.get('resolution') or '1080p').strip()
    aspect_ratio = (data.get('aspect_ratio') or project.aspect_ratio).strip()

    # Long-render paid gate (ships first). Short exports are browser-side; server endpoint is for long renders.
    # Any server render is treated as a paid/compute feature and requires entitlement.
    result = create_long_render_job(
        user=request.user,
        project=project,
        edl=edl,
        duration_seconds=duration,
        resolution=resolution,
        aspect_ratio=aspect_ratio,
    )
    if not result['ok']:
        return JsonResponse({'error': result['error'], 'code': result.get('code', 'paid_gate')}, status=402)
    return JsonResponse({'job': _job_payload(result['job'])}, status=201)


@login_required
@require_GET
def render_job_detail(request, job_id):
    job = get_object_or_404(RenderJob, id=job_id, owner=request.user)
    return JsonResponse({'job': _job_payload(job)})


@login_required
@require_POST
def render_job_cancel(request, job_id):
    job = get_object_or_404(RenderJob, id=job_id, owner=request.user)
    if job.state in (RenderJob.STATE_DONE, RenderJob.STATE_FAILED, RenderJob.STATE_CANCELED):
        return JsonResponse({'job': _job_payload(job)})
    job.state = RenderJob.STATE_CANCELED
    job.error = job.error or 'Canceled by user.'
    job.save(update_fields=['state', 'error', 'updated_at'])
    # A queued job may never reach a worker, so refund here too. If a worker is
    # already encoding it sees the canceled state, stops, and this call is a
    # no-op the second time (idempotent via entitlement_consumed).
    refund_long_render_entitlement(job)
    job.refresh_from_db()
    return JsonResponse({'job': _job_payload(job)})


@login_required
@require_GET
def entitlement_view(request):
    ent = get_entitlement(request.user)
    return JsonResponse({'entitlement': {'credits_remaining': ent.credits_remaining, 'updated_at': ent.updated_at.isoformat()}})
