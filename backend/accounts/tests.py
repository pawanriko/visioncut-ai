from django.test import TestCase, Client
from django.contrib.auth.models import User
from accounts.models import AIProviderKey, UserProfile
from accounts.crypto import encrypt_text, decrypt_text


class BYOKTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u1', password='pass12345')
        self.client = Client()
        self.client.login(username='u1', password='pass12345')

    def test_encrypt_decrypt_roundtrip(self):
        secret = 'sk-test-1234567890'
        token = encrypt_text(secret)
        self.assertNotEqual(token, secret)
        self.assertEqual(decrypt_text(token), secret)

    def test_key_stored_encrypted_and_masked(self):
        res = self.client.post('/api/accounts/keys/', data={
            'provider': 'openai', 'api_key': 'sk-abcdef1234', 'model_name': 'gpt-4o-mini-transcribe'
        }, content_type='application/json')
        self.assertEqual(res.status_code, 201)
        data = res.json()['key']
        self.assertTrue(data['has_key'])
        self.assertEqual(data['masked_key'], '••••••••1234')
        self.assertNotIn('api_key', data)
        self.assertNotIn('encrypted_key', data)
        obj = AIProviderKey.objects.get(id=data['id'])
        self.assertNotEqual(obj.encrypted_key, 'sk-abcdef1234')
        self.assertEqual(obj.get_key(), 'sk-abcdef1234')
        # list endpoint also masked
        res2 = self.client.get('/api/accounts/keys/')
        k = res2.json()['keys'][0]
        self.assertEqual(k['masked_key'], '••••••••1234')
        self.assertNotIn('sk-abcdef1234', str(res2.content))

    def test_key_delete(self):
        k = AIProviderKey.objects.create(user=self.user, provider='gemini')
        k.set_key('gem-key-9999')
        k.save()
        res = self.client.delete(f'/api/accounts/keys/{k.id}/')
        self.assertEqual(res.status_code, 200)
        self.assertFalse(AIProviderKey.objects.filter(id=k.id).exists())

    def test_profile_defaults(self):
        res = self.client.post('/api/accounts/profile/', data={
            'defaults': {'transcription_provider': 'openai', 'scoring_provider': 'gemini'}
        }, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        p = UserProfile.objects.get(user=self.user)
        self.assertEqual(p.default_transcription_provider, 'openai')
        self.assertEqual(p.default_scoring_provider, 'gemini')


class YouTubeOAuthRecordIsolationTests(TestCase):
    """The YouTube OAuth credential shares the AIProviderKey table but must
    never surface through the BYOK keys API."""

    def setUp(self):
        self.user = User.objects.create_user(username='u7', password='pass12345')
        self.client = Client()
        self.client.login(username='u7', password='pass12345')
        self.oauth = AIProviderKey.objects.create(user=self.user, provider='youtube_oauth', label='default')
        self.oauth.set_key('{"refresh_token": "secret-token-value"}')
        self.oauth.save()

    def test_oauth_record_not_listed(self):
        res = self.client.get('/api/accounts/keys/')
        providers = [k['provider'] for k in res.json()['keys']]
        self.assertNotIn('youtube_oauth', providers)

    def test_oauth_record_not_reachable_by_id(self):
        self.assertEqual(self.client.get(f'/api/accounts/keys/{self.oauth.id}/').status_code, 404)
        self.assertEqual(self.client.delete(f'/api/accounts/keys/{self.oauth.id}/').status_code, 404)
        self.assertTrue(AIProviderKey.objects.filter(id=self.oauth.id).exists())


class SecurityTests(TestCase):
    """Rate limiting, password validators, SSRF guard (2026-12-25)."""

    def setUp(self):
        from django.core.cache import cache

        cache.clear()
        self.client = Client()

    def test_login_throttled_after_10_attempts_per_minute(self):
        import json

        for _ in range(10):
            res = self.client.post(
                '/api/accounts/login/',
                data=json.dumps({'username': 'nobody', 'password': 'wrong-1'}),
                content_type='application/json',
            )
            self.assertEqual(res.status_code, 401)
        res = self.client.post(
            '/api/accounts/login/',
            data=json.dumps({'username': 'nobody', 'password': 'wrong-1'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 429)

    def test_signup_rejects_common_password(self):
        import json

        res = self.client.post(
            '/api/accounts/signup/',
            data=json.dumps({'username': 'weak', 'password': 'password123'}),
            content_type='application/json',
        )
        self.assertEqual(res.status_code, 400)

    def test_urlguard_blocks_private_and_http_in_production(self):
        from django.test import override_settings

        from accounts.urlguard import validate_provider_base_url

        with override_settings(DEBUG=False):
            ok, _ = validate_provider_base_url('https://127.0.0.1/v1')
            self.assertFalse(ok)
            ok, _ = validate_provider_base_url('https://169.254.169.254/latest')
            self.assertFalse(ok)
            ok, _ = validate_provider_base_url('http://api.openai.com/v1')
            self.assertFalse(ok)
            ok, _ = validate_provider_base_url('https://8.8.8.8/v1')
            self.assertTrue(ok)
