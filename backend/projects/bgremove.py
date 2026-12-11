"""Background removal via remove.bg (user's own BYOK key, never logged)."""
from __future__ import annotations

import requests


def remove_background(image_bytes: bytes, api_key: str) -> bytes:
    """Return PNG bytes with the background removed."""
    if not image_bytes:
        raise RuntimeError('The image file is empty.')
    r = requests.post(
        'https://api.remove.bg/v1.0/removebg',
        headers={'X-Api-Key': api_key},
        files={'image_file': ('image', image_bytes)},
        data={'size': 'auto'},
        timeout=180,
    )
    if r.status_code == 401:
        raise RuntimeError('remove.bg rejected this API key (unauthorized).')
    if r.status_code == 402:
        raise RuntimeError('remove.bg quota/credits exhausted for this key.')
    if r.status_code == 429:
        raise RuntimeError('remove.bg rate limit reached. Try again in a moment.')
    if r.status_code >= 400:
        detail = ''
        try:
            err = r.json().get('errors') or []
            if err:
                detail = str(err[0].get('title') or err[0].get('detail') or '')[:200]
        except Exception:
            detail = (r.text or '')[:200]
        raise RuntimeError(f'Background removal failed (HTTP {r.status_code})' + (f': {detail}' if detail else '.'))
    if not r.content:
        raise RuntimeError('remove.bg returned no image.')
    return r.content
