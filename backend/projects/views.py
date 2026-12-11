from __future__ import annotations
import copy
import json
import uuid
from django.http import JsonResponse, HttpRequest
from django.shortcuts import get_object_or_404
from django.views.decorators.http import require_http_methods, require_GET, require_POST
from django.contrib.auth.decorators import login_required
from django.conf import settings
from django.db import transaction

from .models import Project, Asset
from .storage import presign_put, presign_get, download_to_path, upload_fileobj


def _json(request: HttpRequest):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return {}


def _project_payload(p: Project):
    return {
        'id': str(p.id),
        'name': p.name,
        'aspect_ratio': p.aspect_ratio,
        'width': p.width,
        'height': p.height,
        'fps': p.fps,
        'duration_seconds': p.duration_seconds,
        'thumbnail_key': p.thumbnail_key,
        'edl_version': p.edl_version,
        'created_at': p.created_at.isoformat(),
        'updated_at': p.updated_at.isoformat(),
    }


def _asset_payload(a: Asset):
    url = presign_get(a.storage_key) if a.storage_key else ''
    return {
        'id': str(a.id),
        'project_id': str(a.project_id) if a.project_id else None,
        'type': a.type,
        'source': a.source,
        'name': a.name,
        'storage_key': a.storage_key,
        'url': url,
        'content_type': a.content_type,
        'size_bytes': a.size_bytes,
        'duration_seconds': a.duration_seconds,
        'width': a.width,
        'height': a.height,
        'fps': a.fps,
        'youtube_video_id': a.youtube_video_id,
        'source_url': a.source_url,
        'metadata': a.metadata,
        'created_at': a.created_at.isoformat(),
    }


@login_required
@require_http_methods(['GET', 'POST'])
def projects_list_create(request):
    if request.method == 'GET':
        qs = Project.objects.filter(owner=request.user).order_by('-updated_at')
        return JsonResponse({'projects': [_project_payload(p) for p in qs]})
    data = _json(request)
    name = (data.get('name') or 'Untitled project').strip()[:200]
    aspect = data.get('aspect_ratio') or Project.ASPECT_16_9
    if aspect not in {Project.ASPECT_16_9, Project.ASPECT_9_16, Project.ASPECT_1_1}:
        aspect = Project.ASPECT_16_9
    dims = {Project.ASPECT_16_9: (1920,1080), Project.ASPECT_9_16: (1080,1920), Project.ASPECT_1_1: (1080,1080)}[aspect]
    p = Project.objects.create(owner=request.user, name=name or 'Untitled project', aspect_ratio=aspect, width=dims[0], height=dims[1], edl=default_edl(aspect))
    return JsonResponse({'project': _project_payload(p)}, status=201)


@login_required
@require_http_methods(['GET', 'PATCH', 'DELETE'])
def project_detail(request, project_id):
    p = get_object_or_404(Project, id=project_id, owner=request.user)
    if request.method == 'GET':
        data = _project_payload(p)
        data['edl'] = p.edl
        return JsonResponse({'project': data})
    if request.method == 'DELETE':
        p.delete()
        return JsonResponse({'ok': True})
    data = _json(request)
    if 'name' in data:
        p.name = (data.get('name') or p.name).strip()[:200] or p.name
    if 'aspect_ratio' in data and data['aspect_ratio'] in {Project.ASPECT_16_9, Project.ASPECT_9_16, Project.ASPECT_1_1}:
        p.aspect_ratio = data['aspect_ratio']
        dims = {Project.ASPECT_16_9: (1920,1080), Project.ASPECT_9_16: (1080,1920), Project.ASPECT_1_1: (1080,1080)}[p.aspect_ratio]
        p.width, p.height = dims
    if 'duration_seconds' in data:
        try: p.duration_seconds = max(0.0, float(data['duration_seconds']))
        except Exception: pass
    p.save()
    return JsonResponse({'project': _project_payload(p)})


@login_required
@require_POST
def project_duplicate(request, project_id):
    """Clone a project and every media asset its EDL references.

    The clone gets its own Asset rows (same owner and storage keys) and the
    EDL asset/clips references are remapped to those rows, so deleting or
    editing either project never disturbs the other.
    """
    source = get_object_or_404(Project, id=project_id, owner=request.user)
    with transaction.atomic():
        clone = Project.objects.create(
            owner=request.user,
            name=(source.name[:185] + ' copy')[:200] if source.name else 'Untitled project copy',
            aspect_ratio=source.aspect_ratio,
            width=source.width,
            height=source.height,
            fps=source.fps,
            duration_seconds=source.duration_seconds,
            thumbnail_key=source.thumbnail_key,
            edl={},
            edl_version=1,
        )

        edl = copy.deepcopy(source.edl or {})
        referenced_ids: list[str] = []
        seen: set[str] = set()

        def remember(asset_id) -> None:
            value = str(asset_id or '').strip()
            if value and value not in seen:
                seen.add(value)
                referenced_ids.append(value)

        for asset in edl.get('assets') or []:
            if isinstance(asset, dict):
                remember(asset.get('id') or asset.get('asset_id') or asset.get('assetId'))
        for track in edl.get('tracks') or []:
            if not isinstance(track, dict):
                continue
            for clip in track.get('clips') or []:
                if isinstance(clip, dict):
                    remember(clip.get('assetId') or clip.get('asset_id'))

        id_map: dict[str, str] = {}
        for asset_id in referenced_ids:
            original = Asset.objects.filter(id=asset_id, owner=request.user).first()
            if original is None:
                continue
            cloned_asset = Asset.objects.create(
                owner=request.user,
                project=clone,
                type=original.type,
                source=original.source,
                name=original.name,
                storage_key=original.storage_key,
                content_type=original.content_type,
                size_bytes=original.size_bytes,
                duration_seconds=original.duration_seconds,
                width=original.width,
                height=original.height,
                fps=original.fps,
                sha256=original.sha256,
                youtube_video_id=original.youtube_video_id,
                youtube_channel_id=original.youtube_channel_id,
                source_url=original.source_url,
                metadata=copy.deepcopy(original.metadata or {}),
            )
            id_map[asset_id] = str(cloned_asset.id)

        def remap_asset_refs(obj):
            if isinstance(obj, dict):
                for key in ('assetId', 'asset_id'):
                    if obj.get(key) is not None and str(obj.get(key)) in id_map:
                        obj[key] = id_map[str(obj.get(key))]
                for value in obj.values():
                    remap_asset_refs(value)
            elif isinstance(obj, list):
                for value in obj:
                    remap_asset_refs(value)

        remap_asset_refs(edl)
        if isinstance(edl, dict) and 'name' in edl:
            edl['name'] = clone.name
        clone.edl = edl
        clone.save(update_fields=['edl', 'updated_at'])

    data = _project_payload(clone)
    data['edl'] = clone.edl
    return JsonResponse({'project': data}, status=201)


@login_required
@require_GET
def project_edl(request, project_id):
    p = get_object_or_404(Project, id=project_id, owner=request.user)
    return JsonResponse({'project_id': str(p.id), 'edl': p.edl, 'edl_version': p.edl_version, 'updated_at': p.updated_at.isoformat()})


@login_required
@require_POST
def project_autosave(request, project_id):
    """Autosave the full EDL on every change. Restores exact timeline on reload."""
    p = get_object_or_404(Project, id=project_id, owner=request.user)
    data = _json(request)
    edl = data.get('edl')
    if not isinstance(edl, dict):
        return JsonResponse({'error': 'edl must be an object.'}, status=400)
    # optimistic concurrency: if client sends a version, require match
    client_version = data.get('edl_version')
    try:
        client_version = int(client_version) if client_version is not None else None
    except (TypeError, ValueError):
        return JsonResponse({'error': 'edl_version must be an integer.'}, status=400)
    if client_version is not None and client_version != p.edl_version:
        return JsonResponse({'error': 'Version conflict. Reload the project.', 'current_version': p.edl_version}, status=409)
    p.edl = edl
    p.edl_version = p.edl_version + 1
    if 'name' in edl and isinstance(edl['name'], str) and edl['name'].strip():
        p.name = edl['name'].strip()[:200]
    if 'duration_seconds' in edl:
        try: p.duration_seconds = max(0.0, float(edl['duration_seconds']))
        except Exception: pass
    # Keep project columns in sync so reloads restore the exact canvas size
    # (loadProject prefers the column over the EDL aspect).
    if edl.get('aspect_ratio') in {Project.ASPECT_16_9, Project.ASPECT_9_16, Project.ASPECT_1_1}:
        p.aspect_ratio = edl['aspect_ratio']
        dims = {Project.ASPECT_16_9: (1920, 1080), Project.ASPECT_9_16: (1080, 1920), Project.ASPECT_1_1: (1080, 1080)}[p.aspect_ratio]
        p.width, p.height = dims
        try:
            if int(edl.get('width') or 0) > 0 and int(edl.get('height') or 0) > 0:
                p.width, p.height = int(edl['width']), int(edl['height'])
        except Exception:
            pass
    p.save()
    return JsonResponse({'ok': True, 'edl_version': p.edl_version, 'updated_at': p.updated_at.isoformat()})


def default_edl(aspect_ratio: str) -> dict:
    return {
        'version': 1,
        'aspect_ratio': aspect_ratio,
        'tracks': [
            {'id': 'V2', 'kind': 'video', 'label': 'Video 2 (overlays, stickers, text)', 'clips': []},
            {'id': 'V1', 'kind': 'video', 'label': 'Video 1 (main clips)', 'clips': []},
            {'id': 'A1', 'kind': 'audio', 'label': 'Audio 1 (music, voiceover)', 'clips': []},
            {'id': 'A2', 'kind': 'audio', 'label': 'Audio 2 (SFX)', 'clips': []},
        ],
        'assets': [],
        'duration_seconds': 0,
    }


@login_required
@require_POST
def upload_url(request):
    """Return a presigned PUT URL for direct-to-R2 upload (or a local upload fallback marker)."""
    data = _json(request)
    filename = (data.get('filename') or 'upload.bin').strip()
    content_type = (data.get('content_type') or 'application/octet-stream').strip()
    try:
        size_bytes = int(data.get('size_bytes') or 0)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'size_bytes must be an integer.'}, status=400)
    kind = (data.get('kind') or 'asset').strip()  # asset|image|audio|video
    if size_bytes > settings.MAX_UPLOAD_BYTES:
        return JsonResponse({'error': f'File is too large. Limit is {settings.MAX_UPLOAD_BYTES} bytes.', 'limit_bytes': settings.MAX_UPLOAD_BYTES}, status=400)
    ext = ('.' + filename.rsplit('.', 1)[-1].lower()) if '.' in filename else ''
    key = f"uploads/{request.user.id}/{uuid.uuid4().hex}{ext}"
    url = presign_put(key, content_type=content_type)
    return JsonResponse({
        'upload_url': url,
        'storage_key': key,
        'method': 'PUT',
        'headers': {'Content-Type': content_type},
        'limit_bytes': settings.MAX_UPLOAD_BYTES,
    })


@login_required
@require_http_methods(['GET', 'POST'])
def assets_list_create(request):
    if request.method == 'GET':
        project_id = request.GET.get('project_id')
        qs = Asset.objects.filter(owner=request.user)
        if project_id:
            qs = qs.filter(project_id=project_id)
        qs = qs.order_by('-created_at')
        return JsonResponse({'assets': [_asset_payload(a) for a in qs]})

    data = _json(request)
    name = (data.get('name') or 'asset').strip()[:255]
    type_ = (data.get('type') or 'video').strip()
    if type_ not in {Asset.TYPE_VIDEO, Asset.TYPE_IMAGE, Asset.TYPE_AUDIO}:
        return JsonResponse({'error': 'Invalid asset type.'}, status=400)
    source = (data.get('source') or Asset.SOURCE_UPLOAD).strip()
    project = None
    project_id = data.get('project_id')
    if project_id:
        project = get_object_or_404(Project, id=project_id, owner=request.user)
    storage_key = (data.get('storage_key') or '').strip()
    # Clients may only register objects under their own upload prefix;
    # anything else would let one user claim another user's storage object.
    if storage_key and not storage_key.startswith(f'uploads/{request.user.id}/'):
        return JsonResponse({'error': 'Invalid storage_key.'}, status=400)
    try:
        size_bytes = int(data.get('size_bytes') or 0)
        duration_seconds = float(data.get('duration_seconds') or 0)
        width = int(data.get('width') or 0)
        height = int(data.get('height') or 0)
        fps = float(data.get('fps') or 0)
    except (TypeError, ValueError):
        return JsonResponse({'error': 'Numeric asset fields must be numbers.'}, status=400)
    a = Asset.objects.create(
        owner=request.user,
        project=project,
        type=type_,
        source=source,
        name=name,
        storage_key=storage_key,
        content_type=(data.get('content_type') or '').strip(),
        size_bytes=size_bytes,
        duration_seconds=duration_seconds,
        width=width,
        height=height,
        fps=fps,
        source_url=(data.get('source_url') or '').strip(),
        youtube_video_id=(data.get('youtube_video_id') or '').strip(),
        youtube_channel_id=(data.get('youtube_channel_id') or '').strip(),
        metadata=data.get('metadata') or {},
    )
    return JsonResponse({'asset': _asset_payload(a)}, status=201)


@login_required
@require_http_methods(['GET', 'DELETE'])
def asset_detail(request, asset_id):
    a = get_object_or_404(Asset, id=asset_id, owner=request.user)
    if request.method == 'GET':
        return JsonResponse({'asset': _asset_payload(a)})
    a.delete()
    return JsonResponse({'ok': True})


@login_required
@require_POST
def asset_remove_bg(request, asset_id):
    """Remove the background of an image asset via remove.bg (user's BYOK key).

    Creates a new transparent PNG asset; the original is untouched.
    """
    import io
    import os
    import tempfile
    from pathlib import Path as _Path

    asset = get_object_or_404(Asset, id=asset_id, owner=request.user)
    if asset.type != Asset.TYPE_IMAGE:
        return JsonResponse({'error': 'Background removal works on image assets.'}, status=400)
    if not asset.storage_key:
        return JsonResponse({'error': 'This image asset has no stored file.'}, status=400)

    from accounts.services import get_user_api_key
    from accounts.models import AIProviderKey
    key_record = get_user_api_key(request.user, AIProviderKey.PROVIDER_REMOVEBG)
    if not key_record or not key_record.get_key():
        return JsonResponse({
            'error': 'Add your remove.bg API key in Settings → AI Keys to remove backgrounds.',
            'code': 'byok_required',
        }, status=402)

    from .bgremove import remove_background
    tmp_path = None
    try:
        suffix = _Path(asset.name).suffix.lower() or '.png'
        if not suffix.startswith('.') or len(suffix) > 10:
            suffix = '.png'
        fd, tmp_path = tempfile.mkstemp(prefix='bgremove_', suffix=suffix)
        os.close(fd)
        download_to_path(asset.storage_key, tmp_path)
        with open(tmp_path, 'rb') as fh:
            image_bytes = fh.read()
        png_bytes = remove_background(image_bytes, key_record.get_key())
    except RuntimeError as exc:
        return JsonResponse({'error': str(exc)[:500], 'code': 'bg_remove_failed'}, status=400)
    except Exception as exc:
        return JsonResponse({'error': f'Background removal failed: {exc.__class__.__name__}.'}, status=400)
    finally:
        if tmp_path:
            try:
                os.remove(tmp_path)
            except Exception:
                pass

    storage_key = f"uploads/{request.user.id}/nobg/{uuid.uuid4().hex}.png"
    upload_fileobj(io.BytesIO(png_bytes), storage_key, content_type='image/png')
    stem = _Path(asset.name).stem or 'image'
    new_asset = Asset.objects.create(
        owner=request.user,
        project=asset.project,
        type=Asset.TYPE_IMAGE,
        source=Asset.SOURCE_GENERATED,
        name=f'{stem} (bg removed).png',
        storage_key=storage_key,
        content_type='image/png',
        size_bytes=len(png_bytes),
        width=asset.width,
        height=asset.height,
        metadata={'kind': 'bg_removed', 'source_asset_id': str(asset.id)},
    )
    return JsonResponse({'asset': _asset_payload(new_asset)}, status=201)


@login_required
@require_POST
def import_youtube_link(request):
    """Method B: import a YouTube video by link via yt-dlp.

    No connected YouTube account is required and the video's channel is not
    checked. Invalid, private, deleted, or unavailable videos return a plain
    400 error. (YouTube OAuth above is only for publishing to a channel.)
    """
    from publishing.youtube import import_youtube_video_to_r2, youtube_link_info
    data = _json(request)
    url = (data.get('url') or '').strip()
    project_id = data.get('project_id')
    if not url:
        return JsonResponse({'error': 'A YouTube link is required.', 'code': 'invalid_url'}, status=400)

    info = youtube_link_info(url)
    if info is None:
        return JsonResponse({'error': 'That does not look like a valid YouTube video link.', 'code': 'invalid_url'}, status=400)

    project = None
    if project_id:
        project = get_object_or_404(Project, id=project_id, owner=request.user)

    try:
        asset = import_youtube_video_to_r2(request.user, project, info)
    except Exception as exc:
        message = str(exc).strip()
        if not message:
            message = 'Could not import this YouTube video. Make sure the link is correct and the video is available.'
        return JsonResponse({'error': message[:300], 'code': 'import_failed'}, status=400)

    return JsonResponse({'asset': _asset_payload(asset)}, status=201)

def _confined_media_path(key: str):
    """Resolve key under backend/media, or None if it escapes (../ traversal)."""
    from django.conf import settings as s
    root = (s.BASE_DIR / 'media').resolve()
    dest = (root / key).resolve()
    return dest if dest.is_relative_to(root) else None


@login_required
@require_http_methods(['PUT'])
def local_upload(request, key):
    """Local-dev fallback when R2 is not configured. Accepts raw bytes."""
    from django.conf import settings as s
    import os
    # key comes from URL; ensure it's under uploads/{user.id}/
    prefix = f"uploads/{request.user.id}/"
    if not key.startswith(prefix):
        return JsonResponse({'error': 'Invalid key.'}, status=403)
    dest = _confined_media_path(key)
    if dest is None:
        return JsonResponse({'error': 'Invalid key.'}, status=403)
    os.makedirs(dest.parent, exist_ok=True)
    body = getattr(request, 'body', b'')
    if not body:
        stream = getattr(request, 'stream', None)
        if stream is not None and stream is not request:
            try:
                body = stream.read()
            except Exception:
                body = b''
        if not body:
            try:
                body = request.read()
            except Exception:
                body = b''
    size = len(body)
    if size > s.MAX_UPLOAD_BYTES:
        try: os.remove(dest)
        except Exception: pass
        return JsonResponse({'error': f'File is too large. Limit is {s.MAX_UPLOAD_BYTES} bytes.', 'limit_bytes': s.MAX_UPLOAD_BYTES}, status=400)
    with open(dest, 'wb') as f:
        f.write(body)
    return JsonResponse({'ok': True, 'storage_key': key, 'size_bytes': size})


@login_required
@require_GET
def local_media(request, key):
    """Local-dev fallback media serving (auth-protected)."""
    from django.conf import settings as s
    from django.http import FileResponse, Http404
    import os, mimetypes
    # Only allow serving user's own uploads/renders or public assets
    allowed = key.startswith(f"uploads/{request.user.id}/") or key.startswith(f"renders/{request.user.id}/")
    # also allow reading own assets by storage key lookup
    if not allowed:
        allowed = Asset.objects.filter(owner=request.user, storage_key=key).exists()
    if not allowed:
        return JsonResponse({'error': 'Not found.'}, status=404)
    path = _confined_media_path(key)
    if path is None or not os.path.exists(path):
        raise Http404('Not found')
    ct = mimetypes.guess_type(path)[0] or 'application/octet-stream'
    return FileResponse(open(path, 'rb'), content_type=ct)
