"""Provider connection tests and BYOK resolution.

These functions use the user's own stored key. They never log secrets.
"""
from __future__ import annotations

from typing import Tuple
import requests

from .models import AIProviderKey
from .urlguard import guarded_base_url


def normalize_provider(value: str | None) -> str:
    return (value or '').strip().lower()


def test_provider_connection(key: AIProviderKey) -> Tuple[bool, str]:
    """Make a tiny authenticated request to confirm the key works."""
    provider = normalize_provider(key.provider)
    api_key = key.get_key()
    if not api_key:
        return False, 'No API key saved for this provider.'

    try:
        if provider == AIProviderKey.PROVIDER_OPENROUTER:
            return _test_openrouter(api_key, key)
        if provider == AIProviderKey.PROVIDER_GEMINI:
            return _test_gemini(api_key, key)
        if provider == AIProviderKey.PROVIDER_OPENAI:
            return _test_openai(api_key, key)
        if provider == AIProviderKey.PROVIDER_ELEVENLABS:
            return _test_elevenlabs(api_key)
        if provider == AIProviderKey.PROVIDER_CUSTOM:
            return _test_custom(api_key, key)
        return False, f'Unsupported provider: {key.provider}'
    except requests.RequestException as exc:
        return False, f'Connection failed: {exc.__class__.__name__}'
    except Exception as exc:
        return False, f'Connection failed: {exc.__class__.__name__}'


def _test_openrouter(api_key: str, key: AIProviderKey) -> Tuple[bool, str]:
    base = guarded_base_url(key.base_url, 'https://openrouter.ai/api/v1')
    # /auth/key requires a valid key (401 otherwise); /models is public and
    # would report any placeholder key as valid.
    r = requests.get(f'{base}/auth/key', headers={'Authorization': f'Bearer {api_key}'}, timeout=15)
    if r.status_code == 200:
        return True, 'OpenRouter key is valid.'
    if r.status_code in (401, 403):
        return False, 'OpenRouter rejected this key (unauthorized).'
    return False, f'OpenRouter check failed (HTTP {r.status_code}).'


def _test_gemini(api_key: str, key: AIProviderKey) -> Tuple[bool, str]:
    # Gemini API key can be passed as query param for a simple list models check.
    base = guarded_base_url(key.base_url, 'https://generativelanguage.googleapis.com/v1beta')
    r = requests.get(f'{base}/models', params={'key': api_key}, timeout=15)
    if r.status_code == 200:
        return True, 'Gemini key is valid.'
    if r.status_code in (400, 401, 403):
        return False, 'Gemini rejected this key (unauthorized/invalid).'
    return False, f'Gemini check failed (HTTP {r.status_code}).'


def _test_openai(api_key: str, key: AIProviderKey) -> Tuple[bool, str]:
    base = guarded_base_url(key.base_url, 'https://api.openai.com/v1')
    r = requests.get(f'{base}/models', headers={'Authorization': f'Bearer {api_key}'}, timeout=15)
    if r.status_code == 200:
        return True, 'OpenAI key is valid.'
    if r.status_code in (401, 403):
        return False, 'OpenAI rejected this key (unauthorized).'
    return False, f'OpenAI check failed (HTTP {r.status_code}).'


def _test_elevenlabs(api_key: str) -> Tuple[bool, str]:
    r = requests.get('https://api.elevenlabs.io/v1/user', headers={'xi-api-key': api_key}, timeout=15)
    if r.status_code == 200:
        return True, 'ElevenLabs key is valid.'
    if r.status_code in (401, 403):
        return False, 'ElevenLabs rejected this key (unauthorized).'
    return False, f'ElevenLabs check failed (HTTP {r.status_code}).'


def _test_custom(api_key: str, key: AIProviderKey) -> Tuple[bool, str]:
    base = guarded_base_url(key.base_url, '')
    if not base:
        return False, 'Custom provider base URL is required.'
    # Best-effort: try OpenAI-compatible /models endpoint.
    r = requests.get(f'{base}/models', headers={'Authorization': f'Bearer {api_key}'}, timeout=15)
    if r.status_code == 200:
        return True, 'Custom provider key is valid.'
    if r.status_code in (401, 403):
        return False, 'Custom provider rejected this key (unauthorized).'
    # Some providers don't expose /models; a 404 with auth passing is ambiguous.
    if r.status_code == 404:
        return True, 'Custom provider reachable (no /models endpoint to verify). Key saved.'
    return False, f'Custom provider check failed (HTTP {r.status_code}).'


def get_user_api_key(user, provider: str, label: str = '') -> AIProviderKey | None:
    provider = normalize_provider(provider)
    qs = AIProviderKey.objects.filter(user=user, provider=provider, is_active=True)
    if label:
        qs = qs.filter(label=label)
    return qs.order_by('-updated_at').first()
