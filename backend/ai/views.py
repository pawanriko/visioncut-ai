from __future__ import annotations
import json
from django.http import JsonResponse, HttpRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.contrib.auth.decorators import login_required

from projects.models import Project, Asset
from .models import AutoCutJob
from .tasks import run_autocut_job


def _json(request: HttpRequest):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return {}


def _job_payload(j: AutoCutJob):
    # expand candidate asset URLs lightly
    return {
        'id': str(j.id),
        'project_id': str(j.project_id),
        'source_asset_id': str(j.source_asset_id) if j.source_asset_id else None,
        'state': j.state,
        'step': j.step,
        'progress_pct': j.progress_pct,
        'eta_seconds': j.eta_seconds,
        'error': j.error,
        'options': j.options,
        'result': j.result,
        'created_at': j.created_at.isoformat(),
        'updated_at': j.updated_at.isoformat(),
    }


@require_GET
def health(request):
    return JsonResponse({'ok': True})


@login_required
@require_POST
def autocut_start(request):
    """Start the Shorts machine (hero flow).

    Requires a source asset (uploaded file or verified own-YouTube import).
    Uses the user's own API keys for transcription + scoring. No hidden tool-side AI spend.
    """
    data = _json(request)
    project_id = data.get('project_id')
    asset_id = data.get('asset_id')
    options = data.get('options') or {}

    if not project_id or not asset_id:
        return JsonResponse({'error': 'project_id and asset_id are required.'}, status=400)
    project = get_object_or_404(Project, id=project_id, owner=request.user)
    asset = get_object_or_404(Asset, id=asset_id, owner=request.user)
    if asset.type != Asset.TYPE_VIDEO:
        return JsonResponse({'error': 'Source asset must be a video.'}, status=400)

    # Validate BYOK presence up front (clear prompt, no hidden spend)
    from accounts.services import get_user_api_key
    from accounts.models import AIProviderKey, UserProfile
    profile, _ = UserProfile.objects.get_or_create(user=request.user)

    trans_provider = (options.get('transcription_provider') or profile.default_transcription_provider or AIProviderKey.PROVIDER_OPENAI).strip().lower()
    score_provider = (options.get('scoring_provider') or profile.default_scoring_provider or AIProviderKey.PROVIDER_GEMINI).strip().lower()

    trans_key = get_user_api_key(request.user, trans_provider)
    score_key = get_user_api_key(request.user, score_provider)
    missing = []
    if not trans_key:
        missing.append(f'transcription ({trans_provider})')
    if not score_key:
        missing.append(f'moment scoring ({score_provider})')
    if missing:
        return JsonResponse({
            'error': 'Add your API key in Settings → AI Keys to use AI features. Missing: ' + ', '.join(missing) + '. Manual editing, templates, and export still work without a key.',
            'code': 'byok_required',
            'missing': missing,
        }, status=402)

    job = AutoCutJob.objects.create(
        owner=request.user,
        project=project,
        source_asset=asset,
        state=AutoCutJob.STATE_QUEUED,
        step=AutoCutJob.STEP_IMPORT,
        progress_pct=0,
        options=options,
    )

    try:
        run_autocut_job.delay(str(job.id))
    except Exception:
        # Run inline fallback for local dev without Celery worker (still real processing).
        try:
            run_autocut_job(str(job.id))
            job.refresh_from_db()
        except Exception:
            pass

    return JsonResponse({'job': _job_payload(job)}, status=201)


@login_required
@require_GET
def autocut_job_detail(request, job_id):
    job = get_object_or_404(AutoCutJob, id=job_id, owner=request.user)
    return JsonResponse({'job': _job_payload(job)})


@login_required
@require_POST
def autocut_job_cancel(request, job_id):
    job = get_object_or_404(AutoCutJob, id=job_id, owner=request.user)
    if job.state in (AutoCutJob.STATE_DONE, AutoCutJob.STATE_FAILED, AutoCutJob.STATE_CANCELED):
        return JsonResponse({'job': _job_payload(job)})
    job.state = AutoCutJob.STATE_CANCELED
    job.error = job.error or 'Canceled by user.'
    job.save(update_fields=['state', 'error', 'updated_at'])
    return JsonResponse({'job': _job_payload(job)})
