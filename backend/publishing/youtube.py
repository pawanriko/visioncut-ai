from __future__ import annotations
import hashlib
import json
import os
import re
import tempfile
from dataclasses import dataclass
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, Optional
from urllib.parse import parse_qs, urlparse

from django.conf import settings
from django.utils import timezone as djtz

from accounts.models import AIProviderKey
from projects.models import Asset, Project
from projects.storage import upload_fileobj

# Reuse/port logic from provided youtube-automation/uploader.py + common.py.
# Original behavior kept: SHA-256 dedup concept, size-stability check idea,
# resumable upload with backoff, metadata, private by default with publishAt
# scheduling, 3/day cap (max 5), containsSyntheticMedia flag for AI-edited clips.

YOUTUBE_SCOPES = [
    'https://www.googleapis.com/auth/youtube.upload',
    'https://www.googleapis.com/auth/youtube.readonly',
]
TOKEN_PROVIDER = 'youtube_oauth'
IST = timezone(timedelta(hours=5, minutes=30))
RETRIABLE_STATUS = {500, 502, 503, 504}
MAX_RETRIES = 5
VALID_PRIVACY = {'private', 'unlisted', 'public'}


def _get_google_client_config() -> dict:
    # Built from env vars only (never hardcoded).
    if not settings.YOUTUBE_CLIENT_ID or not settings.YOUTUBE_CLIENT_SECRET:
        return {}
    return {
        'web': {
            'client_id': settings.YOUTUBE_CLIENT_ID,
            'client_secret': settings.YOUTUBE_CLIENT_SECRET,
            'auth_uri': 'https://accounts.google.com/o/oauth2/auth',
            'token_uri': 'https://oauth2.googleapis.com/token',
            'redirect_uris': [settings.YOUTUBE_REDIRECT_URI],
        }
    }


def youtube_oauth_configured() -> bool:
    return bool(settings.YOUTUBE_CLIENT_ID and settings.YOUTUBE_CLIENT_SECRET)


def get_connected_channel_for_user(user):
    """Return stored YouTube OAuth credential record for user, or None."""
    rec = AIProviderKey.objects.filter(user=user, provider=TOKEN_PROVIDER, is_active=True).order_by('-updated_at').first()
    if not rec or not rec.encrypted_key:
        return None
    try:
        data = json.loads(rec.get_key())
    except Exception:
        return None
    if not data.get('refresh_token') and not data.get('token'):
        return None
    return rec


def _credentials_from_record(rec: AIProviderKey):
    from google.oauth2.credentials import Credentials
    from google.auth.transport.requests import Request
    data = json.loads(rec.get_key())
    creds = Credentials(
        token=data.get('token'),
        refresh_token=data.get('refresh_token'),
        token_uri=data.get('token_uri', 'https://oauth2.googleapis.com/token'),
        client_id=settings.YOUTUBE_CLIENT_ID,
        client_secret=settings.YOUTUBE_CLIENT_SECRET,
        scopes=data.get('scopes') or YOUTUBE_SCOPES,
    )
    if (not creds.valid) and creds.refresh_token:
        creds.refresh(Request())
        data['token'] = creds.token
        data['refresh_token'] = creds.refresh_token or data.get('refresh_token')
        data['scopes'] = list(creds.scopes or YOUTUBE_SCOPES)
        rec.set_key(json.dumps(data))
        rec.save(update_fields=['encrypted_key', 'key_last4', 'updated_at'])
    return creds


def get_youtube_service_for_user(user):
    rec = get_connected_channel_for_user(user)
    if not rec:
        return None
    if not youtube_oauth_configured():
        return None
    from googleapiclient.discovery import build
    creds = _credentials_from_record(rec)
    return build('youtube', 'v3', credentials=creds)


def build_oauth_flow(state: str = ''):
    from google_auth_oauthlib.flow import Flow
    config = _get_google_client_config()
    if not config:
        raise RuntimeError('YouTube OAuth is not configured. Set YOUTUBE_CLIENT_ID and YOUTUBE_CLIENT_SECRET.')
    flow = Flow.from_client_config(config, scopes=YOUTUBE_SCOPES, state=state or None)
    flow.redirect_uri = settings.YOUTUBE_REDIRECT_URI
    return flow


def save_user_youtube_credentials(user, credentials) -> AIProviderKey:
    payload = {
        'token': credentials.token,
        'refresh_token': credentials.refresh_token,
        'token_uri': credentials.token_uri,
        'scopes': list(credentials.scopes or YOUTUBE_SCOPES),
    }
    rec, _ = AIProviderKey.objects.get_or_create(user=user, provider=TOKEN_PROVIDER, label='default')
    rec.set_key(json.dumps(payload))
    rec.is_active = True
    rec.model_name = 'youtube'
    rec.save()
    return rec


def extract_video_id(url: str) -> str:
    """Extract a YouTube video ID from common URL forms."""
    url = (url or '').strip()
    if not url:
        return ''
    # raw ID
    if re.fullmatch(r'[A-Za-z0-9_-]{11}', url):
        return url
    try:
        p = urlparse(url)
    except Exception:
        return ''
    host = (p.netloc or '').lower()
    if host.endswith('youtu.be'):
        vid = p.path.lstrip('/').split('/')[0]
        return vid if re.fullmatch(r'[A-Za-z0-9_-]{11}', vid or '') else ''
    if 'youtube.com' in host:
        if p.path == '/watch':
            vid = parse_qs(p.query).get('v', [''])[0]
            return vid if re.fullmatch(r'[A-Za-z0-9_-]{11}', vid or '') else ''
        m = re.match(r'^/(shorts|embed|v)/([A-Za-z0-9_-]{11})', p.path or '')
        if m:
            return m.group(2)
    return ''


def youtube_link_info(url: str) -> Optional[dict]:
    """Return canonical link info for a syntactically valid YouTube URL.

    Link import intentionally has no OAuth or channel-ownership requirement:
    any accessible video can be imported. Richer metadata (title, duration,
    channel) is filled in by ``import_youtube_video_to_r2`` from yt-dlp when
    available; sensible defaults are returned here so import can proceed
    without a connected account.
    """
    video_id = extract_video_id(url)
    if not video_id:
        return None
    return {
        'video_id': video_id,
        'channel_id': '',
        'channel_title': '',
        'title': f'YouTube video {video_id}',
        'description': '',
        'duration_iso': '',
        'source_url': f'https://www.youtube.com/watch?v={video_id}',
        'thumbnail_url': f'https://i.ytimg.com/vi/{video_id}/hqdefault.jpg',
    }


def _friendly_youtube_import_error(output: str) -> str:
    """Map yt-dlp failures to one plain, user-facing import message."""
    text = (output or '').lower()
    if 'private video' in text:
        return 'This YouTube video is private and cannot be imported.'
    if any(p in text for p in ('video unavailable', 'has been removed', 'has been deleted', 'no longer available', 'video deleted')):
        return 'This YouTube video is unavailable or has been deleted.'
    if 'unsupported url' in text or 'invalid url' in text or 'malformed' in text:
        return 'That does not look like a valid YouTube video link.'
    if 'sign in to confirm' in text or 'not a bot' in text:
        return 'YouTube blocked this download request. Try again later, or upload the video file directly.'
    return 'Could not import this YouTube video. Make sure the link is correct and the video is available.'


def _fetch_youtube_metadata(source_url: str) -> dict:
    """Best-effort yt-dlp metadata probe (title/duration/channel/thumbnail)."""
    import subprocess
    import sys

    commands = [
        [sys.executable, '-m', 'yt_dlp', '--dump-single-json', '--skip-download', '--no-playlist', '--quiet', '--no-warnings', source_url],
        ['yt-dlp', '--dump-single-json', '--skip-download', '--no-playlist', '--quiet', '--no-warnings', source_url],
    ]
    for cmd in commands:
        try:
            proc = subprocess.run(cmd, capture_output=True, text=True, timeout=90)
        except Exception:
            continue
        if proc.returncode != 0:
            continue
        stdout = proc.stdout or ''
        start = stdout.find('{')
        if start < 0:
            continue
        try:
            data = json.loads(stdout[start:])
        except Exception:
            continue
        if isinstance(data, dict):
            return data
    return {}


def _probe_downloaded_duration(path: str) -> float:
    import subprocess

    try:
        proc = subprocess.run(
            ['ffprobe', '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=noprint_wrappers=1:nokey=1', path],
            capture_output=True, text=True, timeout=60,
        )
        if proc.returncode == 0:
            return float((proc.stdout or '0').strip() or 0)
    except Exception:
        pass
    return 0.0


def _parse_iso8601_duration_seconds(value: str) -> float:
    # Minimal ISO8601 duration parser for PT#H#M#S
    if not value or not value.startswith('PT'):
        return 0.0
    h = m = s = 0
    mh = re.search(r'(\d+)H', value)
    mm = re.search(r'(\d+)M', value)
    ms = re.search(r'(\d+)S', value)
    if mh: h = int(mh.group(1))
    if mm: m = int(mm.group(1))
    if ms: s = int(ms.group(1))
    return float(h * 3600 + m * 60 + s)


def import_youtube_video_to_r2(user, project: Optional[Project], info: dict) -> Asset:
    """Download a YouTube video by link and store it in R2 as an Asset.

    No connected YouTube account and no channel-ownership check are required.
    Invalid, private, deleted, or otherwise unavailable videos raise a
    RuntimeError carrying one plain user-facing message (the view turns it
    into a 400 response rather than crashing).
    """
    import subprocess
    import sys

    video_id = info['video_id']
    source_url = info['source_url']

    # Best-effort metadata for naming the asset; import proceeds with the
    # defaults from youtube_link_info() if the probe is unavailable.
    probed = _fetch_youtube_metadata(source_url)
    title = str(probed.get('title') or info.get('title') or f'YouTube video {video_id}')[:255]
    description = str(probed.get('description') or info.get('description') or '')
    thumbnail_url = str(probed.get('thumbnail') or info.get('thumbnail_url') or '')
    channel_id = str(probed.get('channel_id') or info.get('channel_id') or '')
    channel_title = str(probed.get('channel') or probed.get('uploader') or info.get('channel_title') or '')
    try:
        probed_duration = float(probed.get('duration') or 0)
    except (TypeError, ValueError):
        probed_duration = 0.0
    duration = probed_duration or _parse_iso8601_duration_seconds(info.get('duration_iso') or '')

    # Download via yt-dlp (must be available on the worker/server). We keep this
    # server-side so the browser never handles the raw YouTube media.
    tmpdir = tempfile.mkdtemp(prefix='ytimport_')
    try:
        outtmpl = os.path.join(tmpdir, f'{video_id}.%(ext)s')
        cmd = [
            sys.executable, '-m', 'yt_dlp',
            '--no-playlist',
            '-f', 'bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b',
            '--merge-output-format', 'mp4',
            '-o', outtmpl,
            source_url,
        ]
        proc = subprocess.run(cmd, capture_output=True, text=True)
        if proc.returncode != 0:
            # fallback: try yt_dlp binary name
            cmd2 = ['yt-dlp', '--no-playlist', '-f', 'bv*[ext=mp4]+ba[ext=m4a]/b[ext=mp4]/bv*+ba/b', '--merge-output-format', 'mp4', '-o', outtmpl, source_url]
            proc2 = subprocess.run(cmd2, capture_output=True, text=True)
            if proc2.returncode != 0:
                combined = '\n'.join(x for x in (proc.stderr, proc.stdout, proc2.stderr, proc2.stdout) if x)
                raise RuntimeError(_friendly_youtube_import_error(combined))

        # find downloaded file
        files = [os.path.join(tmpdir, f) for f in os.listdir(tmpdir) if os.path.isfile(os.path.join(tmpdir, f))]
        if not files:
            raise RuntimeError(_friendly_youtube_import_error('Download produced no file'))
        src = max(files, key=lambda p: os.path.getsize(p))
        ext = os.path.splitext(src)[1].lower() or '.mp4'
        key = f"uploads/{user.id}/youtube/{video_id}{ext}"
        size_bytes = os.path.getsize(src)

        # sha256 dedup fingerprint (same as before)
        h = hashlib.sha256()
        with open(src, 'rb') as f:
            for chunk in iter(lambda: f.read(1024 * 1024), b''):
                h.update(chunk)
        sha = h.hexdigest()

        with open(src, 'rb') as f:
            upload_fileobj(f, key, content_type='video/mp4')

        if not duration:
            duration = _probe_downloaded_duration(src)

        return Asset.objects.create(
            owner=user,
            project=project,
            type=Asset.TYPE_VIDEO,
            source=Asset.SOURCE_YOUTUBE_OWN,
            name=title,
            storage_key=key,
            content_type='video/mp4',
            size_bytes=size_bytes,
            duration_seconds=duration,
            sha256=sha,
            youtube_video_id=video_id,
            youtube_channel_id=channel_id,
            source_url=source_url,
            metadata={
                'title': title,
                'description': description,
                'thumbnail_url': thumbnail_url,
                'channel_title': channel_title,
            },
        )
    finally:
        try:
            for name in os.listdir(tmpdir):
                try:
                    os.remove(os.path.join(tmpdir, name))
                except Exception:
                    pass
            os.rmdir(tmpdir)
        except Exception:
            pass


# ---------------------- Upload (ported from uploader.py) ----------------------

def default_publish_at(now: datetime | None = None) -> str:
    """Next 09:00 IST, as RFC 3339 (ported from uploader.py)."""
    now_ist = (now or datetime.now(timezone.utc)).astimezone(IST)
    target = now_ist.replace(hour=settings.__dict__.get('PUBLISH_HOUR_IST', 9), minute=0, second=0, microsecond=0)
    # use env default 9
    hour = int(os.environ.get('YT_PUBLISH_HOUR_IST', '9'))
    target = now_ist.replace(hour=hour, minute=0, second=0, microsecond=0)
    if target <= now_ist:
        target += timedelta(days=1)
    return target.isoformat(timespec='seconds')


def parse_publish_at(raw: str) -> str:
    raw = (raw or '').strip()
    if not raw:
        return default_publish_at()
    try:
        dt = datetime.fromisoformat(raw)
        if dt.tzinfo is None:
            dt = dt.replace(tzinfo=IST)
        return dt.isoformat(timespec='seconds')
    except ValueError:
        return default_publish_at()


def build_request_body(file_name: str, meta: dict[str, str]) -> dict:
    """Ported from uploader.py. Builds videos.insert body."""
    title = meta.get('title') or Path(file_name).stem.replace('_', ' ').replace('-', ' ').strip()
    description = meta.get('description', '')
    tags = [t.strip() for t in meta.get('tags', '').split(';') if t.strip()] if isinstance(meta.get('tags',''), str) else list(meta.get('tags') or [])
    privacy = (meta.get('privacy') or 'private').lower()
    if privacy not in VALID_PRIVACY:
        privacy = 'private'
    publish_at = parse_publish_at(meta.get('publish_at', ''))

    status: dict = {
        'privacyStatus': privacy,
        # AI-edited clips must always disclose synthetic media.
        'containsSyntheticMedia': bool(meta.get('containsSyntheticMedia', True)),
        'selfDeclaredMadeForKids': False,
    }
    # YouTube only accepts publishAt on private videos (scheduled publish).
    if privacy == 'private':
        status['publishAt'] = publish_at

    body = {
        'snippet': {
            'title': title[:100],
            'description': description[:5000],
            'tags': tags,
            'categoryId': meta.get('categoryId') or '22',
        },
        'status': status,
    }
    return body


def _is_retriable(error: Exception) -> bool:
    try:
        from googleapiclient.errors import HttpError
        if isinstance(error, HttpError):
            return error.resp.status in RETRIABLE_STATUS
    except Exception:
        pass
    return isinstance(error, (ConnectionError, TimeoutError, OSError))


def upload_video_resumable(youtube, file_path: Path, body: dict) -> str:
    """Resumable upload with exponential backoff. Returns video ID. Ported from uploader.py."""
    from googleapiclient.http import MediaFileUpload
    import random, time

    media = MediaFileUpload(str(file_path), chunksize=256 * 1024 * 4, resumable=True, mimetype='video/mp4')
    request = youtube.videos().insert(part='snippet,status', body=body, media_body=media)
    response = None
    attempt = 0
    while response is None:
        try:
            _status, response = request.next_chunk()
        except Exception as error:  # noqa: BLE001
            attempt += 1
            if attempt > MAX_RETRIES or not _is_retriable(error):
                raise
            wait = (2 ** attempt) + random.uniform(0, 1)
            time.sleep(wait)
    return response['id']


def set_thumbnail(youtube, video_id: str, thumb_path: Path) -> None:
    from googleapiclient.http import MediaFileUpload
    youtube.thumbnails().set(videoId=video_id, media_body=MediaFileUpload(str(thumb_path))).execute()


def uploads_today_count(user) -> int:
    # DB-backed cap (per local tool user). 3/day default, max 5.
    from publishing.models import PublishJob
    now_ist = datetime.now(IST)
    start = now_ist.replace(hour=0, minute=0, second=0, microsecond=0)
    start_utc = start.astimezone(timezone.utc)
    return PublishJob.objects.filter(
        owner=user,
        platform=PublishJob.PLATFORM_YOUTUBE,
        state=PublishJob.STATE_DONE,
        created_at__gte=start_utc,
    ).count()
