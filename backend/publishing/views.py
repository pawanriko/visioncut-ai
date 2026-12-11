from __future__ import annotations
import json
from datetime import datetime
from pathlib import Path

from django.conf import settings
from django.contrib.auth.decorators import login_required
from django.http import JsonResponse, HttpRequest, HttpResponseRedirect
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_GET, require_http_methods, require_POST

from projects.models import Project, Asset
from projects.storage import download_to_path
from .models import PublishJob
from .youtube import (
    youtube_oauth_configured, build_oauth_flow, save_user_youtube_credentials,
    get_connected_channel_for_user, get_youtube_service_for_user,
    build_request_body, upload_video_resumable, parse_publish_at, uploads_today_count,
)


def _json(request: HttpRequest):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return {}


def _job_payload(j: PublishJob):
    return {
        'id': str(j.id),
        'project_id': str(j.project_id) if j.project_id else None,
        'asset_id': str(j.asset_id) if j.asset_id else None,
        'platform': j.platform,
        'state': j.state,
        'title': j.title,
        'description': j.description,
        'tags': j.tags,
        'privacy': j.privacy,
        'publish_at': j.publish_at.isoformat() if j.publish_at else None,
        'contains_synthetic_media': j.contains_synthetic_media,
        'remote_id': j.remote_id,
        'remote_url': j.remote_url,
        'error': j.error,
        'created_at': j.created_at.isoformat(),
        'updated_at': j.updated_at.isoformat(),
    }


@login_required
@require_GET
def publish_jobs(request):
    qs = PublishJob.objects.filter(owner=request.user).order_by('-created_at')[:100]
    return JsonResponse({'jobs': [_job_payload(j) for j in qs]})


@login_required
@require_GET
def publish_job_detail(request, job_id):
    job = get_object_or_404(PublishJob, id=job_id, owner=request.user)
    return JsonResponse({'job': _job_payload(job)})


@login_required
@require_GET
def youtube_status(request):
    rec = get_connected_channel_for_user(request.user)
    configured = youtube_oauth_configured()
    channel = None
    if rec and configured:
        try:
            service = get_youtube_service_for_user(request.user)
            if service:
                mine = service.channels().list(part='id,snippet', mine=True, maxResults=1).execute()
                items = mine.get('items') or []
                if items:
                    channel = {
                        'id': items[0]['id'],
                        'title': (items[0].get('snippet') or {}).get('title') or '',
                    }
        except Exception:
            channel = None
    return JsonResponse({
        'configured': configured,
        'connected': bool(rec) and configured,
        'channel': channel,
    })


@login_required
@require_GET
def youtube_connect(request):
    if not youtube_oauth_configured():
        return JsonResponse({'error': 'YouTube OAuth is not configured on the server. Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET.'}, status=400)
    flow = build_oauth_flow()
    auth_url, state = flow.authorization_url(
        access_type='offline',
        include_granted_scopes='true',
        prompt='consent',
    )
    request.session['yt_oauth_state'] = state
    return JsonResponse({'auth_url': auth_url})


@require_GET
def youtube_callback(request):
    # OAuth callback (browser redirect). User must be logged in.
    if not request.user.is_authenticated:
        return JsonResponse({'error': 'Login required.'}, status=401)
    state = request.session.get('yt_oauth_state')
    if not state:
        return JsonResponse({'error': 'Missing OAuth state. Start the YouTube connection again.'}, status=400)
    try:
        flow = build_oauth_flow(state=state)
        flow.fetch_token(authorization_response=request.build_absolute_uri())
        creds = flow.credentials
        save_user_youtube_credentials(request.user, creds)
    except Exception as exc:
        return JsonResponse({'error': f'YouTube connection failed: {exc.__class__.__name__}'}, status=400)
    # Redirect back to frontend settings
    frontend = (settings.CORS_ALLOWED_ORIGINS[0] if settings.CORS_ALLOWED_ORIGINS else 'http://localhost:5173')
    return HttpResponseRedirect(frontend + '/settings?youtube=connected')


@login_required
@require_POST
def youtube_upload(request):
    """Upload a rendered/exported asset to YouTube (resumable). Ported logic from uploader.py."""
    data = _json(request)
    asset_id = data.get('asset_id')
    project_id = data.get('project_id')
    if not asset_id:
        return JsonResponse({'error': 'asset_id is required.'}, status=400)
    asset = get_object_or_404(Asset, id=asset_id, owner=request.user)
    project = None
    if project_id:
        project = get_object_or_404(Project, id=project_id, owner=request.user)

    if not youtube_oauth_configured():
        return JsonResponse({'error': 'YouTube OAuth is not configured on the server.'}, status=400)
    if not get_connected_channel_for_user(request.user):
        return JsonResponse({'error': 'Connect your YouTube channel first.', 'code': 'youtube_not_connected'}, status=403)

    # daily cap (ported): default 3, max 5
    max_per_day = min(5, max(1, int(data.get('max_per_day') or 3)))
    done_today = uploads_today_count(request.user)
    if done_today >= max_per_day:
        return JsonResponse({'error': f'Daily upload cap reached ({done_today}/{max_per_day}). Remaining clips stay queued for tomorrow.', 'code': 'daily_cap'}, status=429)

    title = (data.get('title') or asset.name or 'Untitled').strip()
    description = (data.get('description') or '').strip()
    tags = data.get('tags') or []
    if isinstance(tags, str):
        tags = [t.strip() for t in tags.split(',') if t.strip()]
    privacy = (data.get('privacy') or 'private').strip().lower()
    publish_at = (data.get('publish_at') or '').strip()
    contains_synthetic = bool(data.get('contains_synthetic_media', True))  # AI-edited uploads must disclose

    job = PublishJob.objects.create(
        owner=request.user,
        project=project,
        asset=asset,
        platform=PublishJob.PLATFORM_YOUTUBE,
        state=PublishJob.STATE_QUEUED,
        title=title[:200],
        description=description,
        tags=tags,
        privacy=privacy,
        contains_synthetic_media=contains_synthetic,
        metadata={'publish_at_raw': publish_at},
    )

    # Run upload synchronously for now (small/simple). A Celery task can be added.
    job.state = PublishJob.STATE_UPLOADING
    job.save(update_fields=['state', 'updated_at'])
    tmp = None
    try:
        service = get_youtube_service_for_user(request.user)
        if service is None:
            raise RuntimeError('YouTube connection not available.')

        import tempfile, os
        fd, tmp = tempfile.mkstemp(suffix=Path(asset.name).suffix or '.mp4')
        os.close(fd)
        download_to_path(asset.storage_key, tmp)

        meta = {
            'title': title,
            'description': description,
            'tags': ';'.join(tags) if isinstance(tags, list) else str(tags),
            'privacy': privacy,
            'publish_at': publish_at,
            'containsSyntheticMedia': contains_synthetic,
            'categoryId': data.get('category_id') or '22',
        }
        body = build_request_body(asset.name, meta)
        video_id = upload_video_resumable(service, Path(tmp), body)
        job.state = PublishJob.STATE_DONE
        job.remote_id = video_id
        job.remote_url = f'https://youtu.be/{video_id}'
        job.error = ''
        # store normalized publishAt if present
        if body.get('status', {}).get('publishAt'):
            try:
                job.publish_at = datetime.fromisoformat(body['status']['publishAt'])
            except Exception:
                pass
        job.save()
    except Exception as exc:
        job.state = PublishJob.STATE_FAILED
        job.error = str(exc)[:1000]
        job.save(update_fields=['state', 'error', 'updated_at'])
        return JsonResponse({'job': _job_payload(job), 'error': job.error}, status=400)
    finally:
        if tmp:
            try: os.remove(tmp)
            except Exception: pass

    return JsonResponse({'job': _job_payload(job)}, status=201)
