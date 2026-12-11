"""R2/S3-compatible storage helpers.

Uses Cloudflare R2 (S3 API) via boto3. R2 egress is free.
If R2 is not configured, functions return safe local-dev fallbacks so the app
can still be run in a limited local mode.
"""
from __future__ import annotations

from functools import lru_cache
from typing import Optional
import mimetypes

from django.conf import settings

try:
    import boto3
    from botocore.config import Config
except Exception:  # pragma: no cover
    boto3 = None
    Config = None


def r2_configured() -> bool:
    return bool(settings.R2_ACCOUNT_ID and settings.R2_ACCESS_KEY_ID and settings.R2_SECRET_ACCESS_KEY and settings.R2_BUCKET)


@lru_cache(maxsize=1)
def get_s3_client():
    if not r2_configured() or boto3 is None:
        return None
    return boto3.client(
        's3',
        endpoint_url=settings.R2_ENDPOINT,
        aws_access_key_id=settings.R2_ACCESS_KEY_ID,
        aws_secret_access_key=settings.R2_SECRET_ACCESS_KEY,
        region_name='auto',
        config=Config(signature_version='s3v4'),
    )


def presign_put(key: str, content_type: str = 'application/octet-stream', expires: int = 3600) -> str:
    client = get_s3_client()
    if not client:
        # local dev fallback: frontend will use direct server upload endpoint instead
        return f"/api/projects/local-upload/{key}"
    return client.generate_presigned_url(
        'put_object',
        Params={'Bucket': settings.R2_BUCKET, 'Key': key, 'ContentType': content_type},
        ExpiresIn=expires,
    )


def presign_get(key: str, expires: int = 3600) -> str:
    if not key:
        return ''
    client = get_s3_client()
    if not client:
        return f"/api/projects/local-media/{key}"
    return client.generate_presigned_url(
        'get_object',
        Params={'Bucket': settings.R2_BUCKET, 'Key': key},
        ExpiresIn=expires,
    )


def upload_fileobj(fileobj, key: str, content_type: Optional[str] = None) -> str:
    client = get_s3_client()
    if not content_type:
        content_type = mimetypes.guess_type(key)[0] or 'application/octet-stream'
    if not client:
        # local dev fallback: write to disk under backend/media
        import os
        from django.conf import settings as s
        dest = s.BASE_DIR / 'media' / key
        os.makedirs(dest.parent, exist_ok=True)
        with open(dest, 'wb') as f:
            for chunk in iter(lambda: fileobj.read(1024 * 1024), b''):
                f.write(chunk)
        return key
    client.upload_fileobj(fileobj, settings.R2_BUCKET, key, ExtraArgs={'ContentType': content_type})
    return key


def upload_bytes(data: bytes, key: str, content_type: str = 'application/octet-stream') -> str:
    import io
    return upload_fileobj(io.BytesIO(data), key, content_type=content_type)


def download_to_path(key: str, dest_path: str) -> str:
    client = get_s3_client()
    if not client:
        # local dev fallback
        import shutil
        from django.conf import settings as s
        src = s.BASE_DIR / 'media' / key
        shutil.copyfile(src, dest_path)
        return dest_path
    client.download_file(settings.R2_BUCKET, key, dest_path)
    return dest_path


def delete_key(key: str) -> None:
    client = get_s3_client()
    if not client:
        import os
        from django.conf import settings as s
        p = s.BASE_DIR / 'media' / key
        if os.path.exists(p):
            os.remove(p)
        return
    client.delete_object(Bucket=settings.R2_BUCKET, Key=key)
