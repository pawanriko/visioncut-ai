from __future__ import annotations
import io
import json
import os
import tempfile
import uuid
from django.http import JsonResponse, HttpRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_POST
from django.contrib.auth.decorators import login_required

from projects.models import Project, Asset
from projects.storage import download_to_path, presign_get, upload_fileobj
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

    Requires a source asset (uploaded file or YouTube link import).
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
def auto_captions(request):
    """Transcribe a project video with the user's BYOK key and return caption lines.

    Synchronous by design (meant for short clips; AutoCut handles long-form
    pipelines in the background). Returns [{'start','end','text'}, ...] that
    the editor places as editable caption clips. No tool-side key is used.
    """
    data = _json(request)
    project_id = data.get('project_id')
    asset_id = data.get('asset_id')
    if not project_id:
        return JsonResponse({'error': 'project_id is required.'}, status=400)
    project = get_object_or_404(Project, id=project_id, owner=request.user)
    if asset_id:
        asset = get_object_or_404(Asset, id=asset_id, owner=request.user)
    else:
        asset = Asset.objects.filter(owner=request.user, project=project, type=Asset.TYPE_VIDEO).order_by('-created_at').first()
        if asset is None:
            return JsonResponse({'error': 'No video asset found in this project. Upload a video first.'}, status=400)
    if asset.type != Asset.TYPE_VIDEO:
        return JsonResponse({'error': 'Auto captions need a video asset.'}, status=400)
    if not asset.storage_key:
        return JsonResponse({'error': 'This video asset has no stored file.'}, status=400)

    from accounts.services import get_user_api_key
    from accounts.models import AIProviderKey, UserProfile
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    provider = str(data.get('provider') or profile.default_transcription_provider or AIProviderKey.PROVIDER_OPENAI).strip().lower()
    key_record = get_user_api_key(request.user, provider)
    if not key_record or not key_record.get_key():
        # Fall back to any saved transcription-capable key so users do not
        # have to set profile defaults before the button works.
        for candidate in (AIProviderKey.PROVIDER_GEMINI, AIProviderKey.PROVIDER_OPENAI, AIProviderKey.PROVIDER_CUSTOM, AIProviderKey.PROVIDER_OPENROUTER):
            fallback = get_user_api_key(request.user, candidate)
            if fallback and fallback.get_key():
                provider, key_record = candidate, fallback
                break
    if not key_record or not key_record.get_key():
        return JsonResponse({
            'error': f'Add your {provider} API key in Settings → AI Keys to generate auto captions.',
            'code': 'byok_required',
        }, status=402)

    from .services import transcribe_media, build_caption_lines
    options = {
        'transcription_model': str(data.get('model') or '').strip(),
        'language': str(data.get('language') or '').strip(),
    }
    tmp_path = None
    try:
        from pathlib import Path as _Path
        suffix = _Path(asset.name).suffix.lower() or '.mp4'
        if not suffix.startswith('.') or len(suffix) > 10:
            suffix = '.mp4'
        fd, tmp_path = tempfile.mkstemp(prefix='autocap_', suffix=suffix)
        os.close(fd)
        download_to_path(asset.storage_key, tmp_path)
        transcript = transcribe_media(tmp_path, provider=provider, key_record=key_record, options=options)
    except RuntimeError as exc:
        return JsonResponse({'error': str(exc)[:1000], 'code': 'transcription_failed'}, status=400)
    except Exception as exc:
        return JsonResponse({'error': f'Auto captions failed: {exc.__class__.__name__}. Make sure the video has a clear audio track.'}, status=400)
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    captions = build_caption_lines(transcript.get('words') or [])
    return JsonResponse({
        'captions': captions,
        'asset_id': str(asset.id),
        'language': transcript.get('language') or '',
        'text': transcript.get('text') or '',
    })


@login_required
@require_POST
def voiceover_generate(request):
    """Generate a voiceover clip with the user's own BYOK speech key.

    Returns a normal audio asset linked to the project so the editor can
    place it on the timeline immediately. No tool-side key is ever used.
    """
    data = _json(request)
    project_id = data.get('project_id')
    text = str(data.get('text') or '').strip()
    provider = str(data.get('provider') or 'openai').strip().lower()
    voice = str(data.get('voice') or '').strip()
    model = str(data.get('model') or '').strip()
    if not project_id:
        return JsonResponse({'error': 'project_id is required.'}, status=400)
    if not text:
        return JsonResponse({'error': 'Voiceover text is required.'}, status=400)
    project = get_object_or_404(Project, id=project_id, owner=request.user)

    from accounts.services import get_user_api_key
    from accounts.models import AIProviderKey
    supported = {AIProviderKey.PROVIDER_ELEVENLABS, AIProviderKey.PROVIDER_OPENAI, AIProviderKey.PROVIDER_CUSTOM}
    if provider not in supported:
        return JsonResponse({
            'error': 'Voiceover supports ElevenLabs or OpenAI-compatible speech. Save that provider key in Settings first.',
            'code': 'unsupported_voiceover_provider',
        }, status=400)
    key_record = get_user_api_key(request.user, provider)
    if not key_record or not key_record.get_key():
        return JsonResponse({
            'error': f'Add your {provider} API key in Settings → AI Keys to generate voiceover.',
            'code': 'byok_required',
        }, status=402)

    from .services import synthesize_speech, _probe_duration
    try:
        audio = synthesize_speech(text, provider=provider, key_record=key_record, voice=voice, model=model)
    except RuntimeError as exc:
        return JsonResponse({'error': str(exc)[:1000]}, status=400)

    storage_key = f"voiceovers/{request.user.id}/{uuid.uuid4().hex}.mp3"
    upload_fileobj(io.BytesIO(audio), storage_key, content_type='audio/mpeg')

    duration = 0.0
    tmp_path = None
    try:
        with tempfile.NamedTemporaryFile(prefix='voiceover_', suffix='.mp3', delete=False) as tmp:
            tmp.write(audio)
            tmp_path = tmp.name
        duration = _probe_duration(tmp_path)
    except Exception:
        duration = 0.0
    finally:
        if tmp_path:
            try:
                import os
                os.remove(tmp_path)
            except Exception:
                pass

    label = ' '.join(text.split())[:60] or 'Voiceover'
    asset = Asset.objects.create(
        owner=request.user,
        project=project,
        type=Asset.TYPE_AUDIO,
        source=Asset.SOURCE_GENERATED,
        name=f'Voiceover - {label}.mp3',
        storage_key=storage_key,
        content_type='audio/mpeg',
        size_bytes=len(audio),
        duration_seconds=duration,
        metadata={
            'kind': 'voiceover',
            'provider': provider,
            'voice': voice,
            'model': model,
            'text': text[:5000],
        },
    )
    return JsonResponse({
        'asset': {
            'id': str(asset.id),
            'project_id': str(project.id),
            'type': asset.type,
            'source': asset.source,
            'name': asset.name,
            'storage_key': asset.storage_key,
            'url': presign_get(asset.storage_key),
            'content_type': asset.content_type,
            'size_bytes': asset.size_bytes,
            'duration_seconds': asset.duration_seconds,
            'width': asset.width,
            'height': asset.height,
            'metadata': asset.metadata,
        }
    }, status=201)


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
