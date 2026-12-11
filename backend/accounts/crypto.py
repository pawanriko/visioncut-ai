"""Encryption helpers for BYOK API keys.

Keys are encrypted at rest using Fernet (symmetric, authenticated).
The Fernet key is derived from BYOK_ENCRYPTION_SECRET (env) so secrets
never live in code or chat. Never log or return plaintext keys.
"""
from __future__ import annotations

import base64
import hashlib
from functools import lru_cache

from cryptography.fernet import Fernet, InvalidToken
from django.conf import settings


class KeyDecryptionError(ValueError):
    pass


@lru_cache(maxsize=1)
def _fernet() -> Fernet:
    secret = (settings.BYOK_ENCRYPTION_SECRET or settings.SECRET_KEY).encode('utf-8')
    # Derive a 32-byte urlsafe-base64 key for Fernet.
    digest = hashlib.sha256(secret).digest()
    key = base64.urlsafe_b64encode(digest)
    return Fernet(key)


def encrypt_text(plaintext: str) -> str:
    if plaintext is None:
        return ''
    if plaintext == '':
        return ''
    token = _fernet().encrypt(plaintext.encode('utf-8'))
    return token.decode('utf-8')


def decrypt_text(token: str) -> str:
    if not token:
        return ''
    try:
        value = _fernet().decrypt(token.encode('utf-8'))
    except (InvalidToken, Exception) as exc:
        raise KeyDecryptionError('Could not decrypt stored key') from exc
    return value.decode('utf-8')
