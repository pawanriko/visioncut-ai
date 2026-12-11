from unittest.mock import patch

from django.test import TestCase, Client
from django.contrib.auth.models import User
from projects.models import Project, Asset
from renders.models import RenderJob, RenderEntitlement
from renders.services import create_long_render_job
from publishing.youtube import build_request_body, parse_publish_at, default_publish_at


class RenderPaidGateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u2', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P1')

    def test_long_render_blocked_without_entitlement(self):
        res = create_long_render_job(user=self.user, project=self.project, edl={'tracks':[]}, duration_seconds=120, resolution='1080p', aspect_ratio='16:9')
        self.assertFalse(res['ok'])
        self.assertEqual(res['code'], 'paid_render_required')
        self.assertEqual(RenderJob.objects.count(), 0)

    def test_long_render_consumes_entitlement(self):
        RenderEntitlement.objects.create(owner=self.user, credits_remaining=2)
        res = create_long_render_job(user=self.user, project=self.project, edl={'tracks':[]}, duration_seconds=120, resolution='1080p', aspect_ratio='16:9')
        self.assertTrue(res['ok'])
        job = res['job']
        self.assertEqual(job.state, RenderJob.STATE_QUEUED)
        self.assertTrue(job.requires_entitlement)
        self.assertTrue(job.entitlement_consumed)
        ent = RenderEntitlement.objects.get(owner=self.user)
        self.assertEqual(ent.credits_remaining, 1)


class ProjectAutosaveTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u3', password='pass12345')
        self.client = Client()
        self.client.login(username='u3', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P2', edl={'tracks': []})

    def test_autosave_updates_edl_and_version(self):
        res = self.client.post(f'/api/projects/{self.project.id}/autosave/', data={
            'edl': {'version':1,'tracks':[], 'duration_seconds': 12, 'name': 'Renamed'},
            'edl_version': 1
        }, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.project.refresh_from_db()
        self.assertEqual(self.project.edl_version, 2)
        self.assertEqual(self.project.name, 'Renamed')
        self.assertEqual(self.project.duration_seconds, 12)

    def test_autosave_syncs_aspect_ratio_to_project(self):
        res = self.client.post(f'/api/projects/{self.project.id}/autosave/', data={
            'edl': {'version': 1, 'tracks': [], 'duration_seconds': 5, 'aspect_ratio': '9:16', 'width': 1080, 'height': 1920},
            'edl_version': self.project.edl_version,
        }, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        self.project.refresh_from_db()
        self.assertEqual(self.project.aspect_ratio, '9:16')
        self.assertEqual((self.project.width, self.project.height), (1080, 1920))

    def test_autosave_conflict(self):
        res = self.client.post(f'/api/projects/{self.project.id}/autosave/', data={
            'edl': {'version':1,'tracks':[]}, 'edl_version': 999
        }, content_type='application/json')
        self.assertEqual(res.status_code, 409)


class YouTubeBodyTests(TestCase):
    def test_contains_synthetic_media_and_private_default(self):
        body = build_request_body('clip.mp4', {'title':'T','description':'D','tags':'a;b','privacy':'private','publish_at':'2026-12-20T09:00:00+05:30','containsSyntheticMedia':True})
        self.assertEqual(body['status']['privacyStatus'], 'private')
        self.assertTrue(body['status']['containsSyntheticMedia'])
        self.assertEqual(body['status']['publishAt'], '2026-12-20T09:00:00+05:30')
        self.assertEqual(body['snippet']['tags'], ['a','b'])

    def test_public_omits_publish_at(self):
        body = build_request_body('clip.mp4', {'title':'T','privacy':'public','containsSyntheticMedia':True})
        self.assertNotIn('publishAt', body['status'])
        self.assertTrue(body['status']['containsSyntheticMedia'])

    def test_invalid_privacy_falls_back_to_private(self):
        body = build_request_body('clip.mp4', {'privacy': 'weird', 'containsSyntheticMedia': True})
        self.assertEqual(body['status']['privacyStatus'], 'private')
        self.assertTrue(body['status']['containsSyntheticMedia'])


class YouTubeLinkImportTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u4', password='pass12345')
        self.client = Client()
        self.client.login(username='u4', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P3')

    def test_import_succeeds_without_connected_youtube_account(self):
        def fake_import(user, project, info):
            return Asset.objects.create(
                owner=user,
                project=project,
                type=Asset.TYPE_VIDEO,
                source=Asset.SOURCE_YOUTUBE_OWN,
                name=info.get('title') or 'YouTube video',
                storage_key=f"uploads/{user.id}/youtube/{info['video_id']}.mp4",
                content_type='video/mp4',
                youtube_video_id=info['video_id'],
                source_url=info['source_url'],
                metadata={'title': info.get('title')},
            )

        # No YouTube OAuth/channel record exists for this user, and the import
        # path must not consult one.
        with patch('publishing.youtube.import_youtube_video_to_r2', side_effect=fake_import) as mock_import, \
             patch('publishing.youtube.get_connected_channel_for_user', side_effect=AssertionError('channel lookup must not be called')) as mock_channel:
            res = self.client.post('/api/projects/import/youtube/', data={
                'url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
                'project_id': str(self.project.id),
            }, content_type='application/json')

        self.assertEqual(res.status_code, 201)
        mock_import.assert_called_once()
        mock_channel.assert_not_called()
        data = res.json()
        asset_id = data['asset']['id']
        asset = Asset.objects.get(id=asset_id)
        self.assertEqual(asset.owner, self.user)
        self.assertEqual(asset.project, self.project)
        self.assertEqual(asset.youtube_video_id, 'dQw4w9WgXcQ')
        self.assertEqual(asset.source_url, 'https://www.youtube.com/watch?v=dQw4w9WgXcQ')
        self.assertNotIn('verified_own_channel', asset.metadata or {})

    def test_import_rejects_invalid_link_with_plain_error(self):
        res = self.client.post('/api/projects/import/youtube/', data={
            'url': 'not a youtube link',
            'project_id': str(self.project.id),
        }, content_type='application/json')
        self.assertEqual(res.status_code, 400)
        data = res.json()
        self.assertEqual(data.get('code'), 'invalid_url')
        self.assertIn('valid YouTube video link', data.get('error', ''))


class BgRemoveTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u8', password='pass12345')
        self.client = Client()
        self.client.login(username='u8', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P7')
        self.asset = Asset.objects.create(owner=self.user, project=self.project, type=Asset.TYPE_IMAGE, name='photo.jpg', storage_key='uploads/8/photo.jpg')

    def test_remove_bg_requires_removebg_key(self):
        res = self.client.post(f'/api/projects/assets/{self.asset.id}/remove-bg/')
        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.json().get('code'), 'byok_required')

    def test_remove_bg_creates_transparent_asset(self):
        from accounts.models import AIProviderKey
        key = AIProviderKey.objects.create(user=self.user, provider='removebg')
        key.set_key('test-remove-bg-key')
        key.save()

        def fake_download(storage_key, dest):
            with open(dest, 'wb') as f:
                f.write(b'fake-jpeg-bytes')
            return dest

        class FakeResp:
            status_code = 200
            content = b'\\x89PNG-fake-transparent'

        with patch('projects.views.download_to_path', side_effect=fake_download), \
             patch('projects.bgremove.requests.post', return_value=FakeResp()) as mock_post:
            res = self.client.post(f'/api/projects/assets/{self.asset.id}/remove-bg/')
        self.assertEqual(res.status_code, 201)
        mock_post.assert_called_once()
        self.assertEqual(mock_post.call_args.kwargs['headers']['X-Api-Key'], 'test-remove-bg-key')
        new_asset = Asset.objects.get(id=res.json()['asset']['id'])
        self.assertEqual(new_asset.type, Asset.TYPE_IMAGE)
        self.assertEqual(new_asset.metadata.get('kind'), 'bg_removed')
        self.assertEqual(new_asset.metadata.get('source_asset_id'), str(self.asset.id))


class TranscriptParsingTests(TestCase):
    def test_parse_bare_words_array_response(self):
        from ai.services import _parse_transcript_json
        out = _parse_transcript_json('[{"start":0.5,"end":1.0,"word":"All"},{"start":1.0,"end":1.5,"word":"right,"}]', '')
        self.assertEqual([w['word'] for w in out['words']], ['All', 'right,'])
        self.assertEqual(out['text'], 'All right,')

    def test_parse_object_response(self):
        from ai.services import _parse_transcript_json
        out = _parse_transcript_json('{"text":"Hello world","words":[{"start":0,"end":0.5,"word":"Hello"},{"start":0.5,"end":1,"word":"world"}],"language":"en"}', '')
        self.assertEqual(out['text'], 'Hello world')
        self.assertEqual(out['language'], 'en')
        self.assertEqual(len(out['words']), 2)


class AutoCutBYOKGateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u5', password='pass12345')
        self.client = Client()
        self.client.login(username='u5', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P4')
        self.asset = Asset.objects.create(owner=self.user, project=self.project, type=Asset.TYPE_VIDEO, name='v.mp4', storage_key='uploads/x/v.mp4')

    def test_autocut_requires_byok(self):
        res = self.client.post('/api/ai/autocut/start/', data={
            'project_id': str(self.project.id),
            'asset_id': str(self.asset.id),
            'options': {},
        }, content_type='application/json')
        self.assertEqual(res.status_code, 402)
        data = res.json()
        self.assertEqual(data.get('code'), 'byok_required')
        self.assertIn('Add your API key', data.get('error', ''))


class RenderEndpointGateTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u6', password='pass12345')
        self.client = Client()
        self.client.login(username='u6', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P5')

    def test_render_endpoint_blocks_without_entitlement(self):
        res = self.client.post('/api/renders/', data={
            'project_id': str(self.project.id),
            'edl': {'tracks': []},
            'duration_seconds': 300,
            'resolution': '1080p',
            'aspect_ratio': '16:9',
        }, content_type='application/json')
        self.assertEqual(res.status_code, 402)
        data = res.json()
        self.assertEqual(data.get('code'), 'paid_render_required')
        self.assertIn('paid feature', data.get('error', '').lower())


class HealthEndpointTests(TestCase):
    def test_health_ok(self):
        res = self.client.get('/health/')
        self.assertEqual(res.status_code, 200)
        self.assertTrue(res.json().get('ok'))


class AutoCaptionsTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u7', password='pass12345')
        self.client = Client()
        self.client.login(username='u7', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P6')
        self.asset = Asset.objects.create(owner=self.user, project=self.project, type=Asset.TYPE_VIDEO, name='v.mp4', storage_key='uploads/7/v.mp4')

    def test_auto_captions_requires_byok_key(self):
        res = self.client.post('/api/ai/captions/', data={
            'project_id': str(self.project.id), 'asset_id': str(self.asset.id),
        }, content_type='application/json')
        self.assertEqual(res.status_code, 402)
        self.assertEqual(res.json().get('code'), 'byok_required')

    def test_auto_captions_returns_caption_lines(self):
        from accounts.models import AIProviderKey
        key = AIProviderKey.objects.create(user=self.user, provider='openai')
        key.set_key('sk-test-key-1234')
        key.save()

        def fake_download(storage_key, dest):
            with open(dest, 'wb') as f:
                f.write(b'fake-video-bytes')
            return dest

        transcript = {
            'text': 'Hello world again',
            'language': 'en',
            'words': [
                {'start': 0.0, 'end': 0.5, 'word': 'Hello'},
                {'start': 0.5, 'end': 1.0, 'word': 'world'},
                {'start': 1.1, 'end': 1.6, 'word': 'again'},
            ],
        }
        with patch('ai.views.download_to_path', side_effect=fake_download), \
             patch('ai.services.transcribe_media', return_value=transcript):
            res = self.client.post('/api/ai/captions/', data={
                'project_id': str(self.project.id), 'asset_id': str(self.asset.id),
            }, content_type='application/json')
        self.assertEqual(res.status_code, 200)
        data = res.json()
        self.assertEqual(data.get('asset_id'), str(self.asset.id))
        texts = ' '.join(c['text'] for c in data.get('captions', []))
        self.assertIn('Hello world again', texts)



class LocalMediaTraversalTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u8', password='pass12345')
        self.client = Client()
        self.client.login(username='u8', password='pass12345')

    def test_local_media_traversal_blocked(self):
        key = f'uploads/{self.user.id}/../../../config/settings.py'
        res = self.client.get(f'/api/projects/local-media/{key}')
        self.assertIn(res.status_code, (403, 404))

    def test_local_upload_traversal_blocked(self):
        key = f'uploads/{self.user.id}/../../../evil.txt'
        res = self.client.put(f'/api/projects/local-upload/{key}', data=b'x', content_type='application/octet-stream')
        self.assertEqual(res.status_code, 403)


class AssetStorageKeyTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u9', password='pass12345')
        self.client = Client()
        self.client.login(username='u9', password='pass12345')

    def test_cannot_register_another_users_storage_key(self):
        res = self.client.post('/api/projects/assets/', data={
            'name': 'x.mp4', 'type': 'video', 'storage_key': 'uploads/999999/stolen.mp4',
        }, content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_own_storage_key_accepted(self):
        res = self.client.post('/api/projects/assets/', data={
            'name': 'x.mp4', 'type': 'video', 'storage_key': f'uploads/{self.user.id}/abc.mp4',
        }, content_type='application/json')
        self.assertEqual(res.status_code, 201)


class InputValidationTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u10', password='pass12345')
        self.client = Client()
        self.client.login(username='u10', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='PV', edl={'tracks': []})

    def test_autosave_non_integer_version_is_400_not_500(self):
        res = self.client.post(f'/api/projects/{self.project.id}/autosave/', data={
            'edl': {'tracks': []}, 'edl_version': 'not-a-number',
        }, content_type='application/json')
        self.assertEqual(res.status_code, 400)

    def test_unlisted_omits_publish_at(self):
        body = build_request_body('clip.mp4', {'title': 'T', 'privacy': 'unlisted', 'containsSyntheticMedia': True})
        self.assertNotIn('publishAt', body['status'])
