from django.db import models
from django.conf import settings
from django.utils import timezone
from .crypto import encrypt_text, decrypt_text


class UserProfile(models.Model):
    """Per-user settings (defaults for BYOK)."""
    user = models.OneToOneField(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='profile')
    default_transcription_provider = models.CharField(max_length=50, blank=True, default='')
    default_transcription_model = models.CharField(max_length=120, blank=True, default='')
    default_scoring_provider = models.CharField(max_length=50, blank=True, default='')
    default_scoring_model = models.CharField(max_length=120, blank=True, default='')
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    def __str__(self):
        return f'Profile({self.user_id})'


class AIProviderKey(models.Model):
    """Encrypted BYOK key per user per provider. Keys are never stored or returned in plaintext."""

    PROVIDER_OPENROUTER = 'openrouter'
    PROVIDER_GEMINI = 'gemini'
    PROVIDER_OPENAI = 'openai'
    PROVIDER_CUSTOM = 'custom'
    PROVIDER_ELEVENLABS = 'elevenlabs'
    PROVIDER_REMOVEBG = 'removebg'
    PROVIDER_CHOICES = [
        (PROVIDER_OPENROUTER, 'OpenRouter'),
        (PROVIDER_GEMINI, 'Gemini'),
        (PROVIDER_OPENAI, 'OpenAI'),
        (PROVIDER_CUSTOM, 'Custom provider'),
        (PROVIDER_ELEVENLABS, 'ElevenLabs'),
        (PROVIDER_REMOVEBG, 'remove.bg'),
    ]

    user = models.ForeignKey(settings.AUTH_USER_MODEL, on_delete=models.CASCADE, related_name='ai_keys')
    provider = models.CharField(max_length=50, choices=PROVIDER_CHOICES)
    label = models.CharField(max_length=100, blank=True, default='')  # for custom providers
    encrypted_key = models.TextField(blank=True, default='')
    key_last4 = models.CharField(max_length=8, blank=True, default='')
    base_url = models.URLField(blank=True, default='')  # for custom provider
    model_name = models.CharField(max_length=200, blank=True, default='')  # default/custom model name
    is_active = models.BooleanField(default=True)
    created_at = models.DateTimeField(auto_now_add=True)
    updated_at = models.DateTimeField(auto_now=True)

    class Meta:
        indexes = [models.Index(fields=['user', 'provider'])]
        constraints = [
            models.UniqueConstraint(fields=['user', 'provider', 'label'], name='uniq_user_provider_label')
        ]

    def set_key(self, raw_key: str) -> None:
        raw_key = (raw_key or '').strip()
        if not raw_key:
            self.encrypted_key = ''
            self.key_last4 = ''
            return
        self.encrypted_key = encrypt_text(raw_key)
        self.key_last4 = raw_key[-4:]

    def get_key(self) -> str:
        if not self.encrypted_key:
            return ''
        return decrypt_text(self.encrypted_key)

    @property
    def masked_key(self) -> str:
        if not self.key_last4:
            return ''
        return '••••••••' + self.key_last4

    def __str__(self):
        return f'AIProviderKey({self.user_id},{self.provider})'
