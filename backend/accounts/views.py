from __future__ import annotations
import json
from django.contrib.auth import authenticate, login, logout
from django.contrib.auth.models import User
from django.db import IntegrityError, transaction
from django.http import JsonResponse, HttpRequest
from django.middleware.csrf import get_token
from django.views.decorators.http import require_GET, require_POST, require_http_methods
from django.contrib.auth.decorators import login_required

from .models import UserProfile, AIProviderKey
from .services import test_provider_connection, normalize_provider
from .ratelimit import rate_limit
from .urlguard import validate_provider_base_url
from django.contrib.auth.password_validation import validate_password
from django.core.exceptions import ValidationError as DjangoValidationError


def _json(request: HttpRequest):
    try:
        return json.loads(request.body.decode('utf-8') or '{}')
    except Exception:
        return {}


def _user_payload(user):
    profile, _ = UserProfile.objects.get_or_create(user=user)
    return {
        'id': user.id,
        'username': user.username,
        'email': user.email,
        'defaults': {
            'transcription_provider': profile.default_transcription_provider,
            'transcription_model': profile.default_transcription_model,
            'scoring_provider': profile.default_scoring_provider,
            'scoring_model': profile.default_scoring_model,
        }
    }


@require_GET
def csrf(request):
    return JsonResponse({'csrfToken': get_token(request)})


@require_GET
def session_view(request):
    if request.user.is_authenticated:
        return JsonResponse({'authenticated': True, 'user': _user_payload(request.user)})
    return JsonResponse({'authenticated': False, 'user': None})


@require_POST
@rate_limit("signup", 5, 60)
def signup(request):
    data = _json(request)
    username = (data.get('username') or '').strip()
    email = (data.get('email') or '').strip()
    password = data.get('password') or ''
    if not username or not password:
        return JsonResponse({'error': 'Username and password are required.'}, status=400)
    try:
        validate_password(password, user=User(username=username, email=email))
    except DjangoValidationError as exc:
        return JsonResponse({'error': ' '.join(exc.messages)}, status=400)
    try:
        with transaction.atomic():
            user = User.objects.create_user(username=username, email=email, password=password)
            UserProfile.objects.create(user=user)
    except IntegrityError:
        return JsonResponse({'error': 'That username is already taken.'}, status=400)
    login(request, user)
    return JsonResponse({'authenticated': True, 'user': _user_payload(user)})


@require_POST
@rate_limit("login", 10, 60)
def login_view(request):
    data = _json(request)
    username = (data.get('username') or '').strip()
    password = data.get('password') or ''
    user = authenticate(request, username=username, password=password)
    if user is None:
        return JsonResponse({'error': 'Invalid username or password.'}, status=401)
    login(request, user)
    return JsonResponse({'authenticated': True, 'user': _user_payload(user)})


@require_POST
def logout_view(request):
    logout(request)
    return JsonResponse({'ok': True})


@login_required
@require_http_methods(['GET', 'POST'])
def profile(request):
    profile, _ = UserProfile.objects.get_or_create(user=request.user)
    if request.method == 'POST':
        data = _json(request)
        defaults = data.get('defaults') or {}
        for field, key in [
            ('default_transcription_provider', 'transcription_provider'),
            ('default_transcription_model', 'transcription_model'),
            ('default_scoring_provider', 'scoring_provider'),
            ('default_scoring_model', 'scoring_model'),
        ]:
            if key in defaults:
                setattr(profile, field, (defaults.get(key) or '').strip())
        # allow basic account fields
        if 'email' in data:
            request.user.email = (data.get('email') or '').strip()
            request.user.save(update_fields=['email'])
        profile.save()
    return JsonResponse({'user': _user_payload(request.user)})


def _serialize_key(k: AIProviderKey):
    return {
        'id': k.id,
        'provider': k.provider,
        'label': k.label,
        'masked_key': k.masked_key,
        'has_key': bool(k.encrypted_key),
        'base_url': k.base_url,
        'model_name': k.model_name,
        'is_active': k.is_active,
        'updated_at': k.updated_at.isoformat(),
    }


@login_required
@require_http_methods(['GET', 'POST'])
def keys_list_create(request):
    if request.method == 'GET':
        # BYOK providers only: the YouTube OAuth credential record shares this
        # table (provider='youtube_oauth') and must never surface here.
        keys = AIProviderKey.objects.filter(
            user=request.user, provider__in=dict(AIProviderKey.PROVIDER_CHOICES)
        ).order_by('provider', 'label', 'id')
        return JsonResponse({'keys': [_serialize_key(k) for k in keys]})

    data = _json(request)
    provider = normalize_provider(data.get('provider'))
    if provider not in dict(AIProviderKey.PROVIDER_CHOICES):
        return JsonResponse({'error': 'Invalid provider.'}, status=400)
    label = (data.get('label') or '').strip()
    base_url = (data.get('base_url') or '').strip()
    model_name = (data.get('model_name') or '').strip()
    api_key = data.get('api_key') or ''
    if provider == AIProviderKey.PROVIDER_CUSTOM and not base_url:
        return JsonResponse({'error': 'Custom provider requires a base URL.'}, status=400)
    ok, message = validate_provider_base_url(base_url)
    if not ok:
        return JsonResponse({'error': message}, status=400)
    if not api_key.strip():
        return JsonResponse({'error': 'API key is required.'}, status=400)

    obj, created = AIProviderKey.objects.get_or_create(
        user=request.user, provider=provider, label=label,
        defaults={'base_url': base_url, 'model_name': model_name}
    )
    if not created:
        # update metadata; only replace key if provided
        obj.base_url = base_url
        obj.model_name = model_name
    obj.set_key(api_key)
    obj.is_active = True
    obj.save()
    return JsonResponse({'key': _serialize_key(obj), 'created': created}, status=201 if created else 200)


@login_required
@require_http_methods(['GET', 'PATCH', 'DELETE'])
def key_detail(request, key_id: int):
    try:
        obj = AIProviderKey.objects.get(
            id=key_id, user=request.user, provider__in=dict(AIProviderKey.PROVIDER_CHOICES))
    except AIProviderKey.DoesNotExist:
        return JsonResponse({'error': 'Key not found.'}, status=404)

    if request.method == 'GET':
        return JsonResponse({'key': _serialize_key(obj)})

    if request.method == 'DELETE':
        obj.delete()
        return JsonResponse({'ok': True})

    data = _json(request)
    if 'base_url' in data:
        obj.base_url = (data.get('base_url') or '').strip()
    if 'model_name' in data:
        obj.model_name = (data.get('model_name') or '').strip()
    if 'label' in data:
        obj.label = (data.get('label') or '').strip()
    if 'is_active' in data:
        obj.is_active = bool(data.get('is_active'))
    if data.get('api_key'):
        obj.set_key(data.get('api_key'))
    obj.save()
    return JsonResponse({'key': _serialize_key(obj)})


@login_required
@require_POST
@rate_limit("key_test", 10, 60)
def key_test(request, key_id: int):
    try:
        obj = AIProviderKey.objects.get(
            id=key_id, user=request.user, provider__in=dict(AIProviderKey.PROVIDER_CHOICES))
    except AIProviderKey.DoesNotExist:
        return JsonResponse({'error': 'Key not found.'}, status=404)
    ok, message = test_provider_connection(obj)
    return JsonResponse({'ok': ok, 'message': message}, status=200 if ok else 400)
