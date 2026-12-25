"""SSRF guard for user-supplied provider base URLs (BYOK).

A signed-in user can set a custom provider base URL, and the server
then makes authenticated requests to it. Without a guard that is an
SSRF primitive against loopback/private/link-local services (cloud
metadata, internal admin panels). In production the base URL must be
https and resolve only to public addresses. Local development
(DEBUG) may use http/private endpoints (e.g. a local Ollama).

Note: DNS is checked at validation time; a hostname that later
rebinds to a private address is a residual risk accepted for BYOK
custom endpoints.
"""
from __future__ import annotations

import ipaddress
import socket
from urllib.parse import urlparse

from django.conf import settings


def validate_provider_base_url(url: str) -> tuple[bool, str]:
    """Return (ok, error_message) for a user-supplied base URL."""
    url = (url or '').strip()
    if not url:
        return True, ''
    parsed = urlparse(url)
    if parsed.scheme not in ('https', 'http') or not parsed.hostname:
        return False, 'Base URL must be a valid http(s) URL.'
    if settings.DEBUG:
        return True, ''
    if parsed.scheme != 'https':
        return False, 'Base URL must use https in production.'
    host = parsed.hostname
    try:
        infos = socket.getaddrinfo(host, 443, proto=socket.IPPROTO_TCP)
    except socket.gaierror:
        return False, 'Base URL host could not be resolved.'
    for info in infos:
        ip = ipaddress.ip_address(info[4][0])
        if not ip.is_global:
            return False, 'Base URL must resolve to a public address.'
    return True, ''


def guarded_base_url(url: str, default: str) -> str:
    """Return the base URL to call, raising ValueError if unsafe."""
    base = (url or '').strip() or default
    if url:
        ok, message = validate_provider_base_url(base)
        if not ok:
            raise ValueError(message)
    return base.rstrip('/')
