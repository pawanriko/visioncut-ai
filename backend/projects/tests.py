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


class YouTubeImportOwnershipTests(TestCase):
    def setUp(self):
        self.user = User.objects.create_user(username='u4', password='pass12345')
        self.client = Client()
        self.client.login(username='u4', password='pass12345')
        self.project = Project.objects.create(owner=self.user, name='P3')

    def test_import_requires_connected_channel(self):
        res = self.client.post('/api/projects/import/youtube/', data={
            'url': 'https://www.youtube.com/watch?v=dQw4w9WgXcQ',
            'project_id': str(self.project.id),
        }, content_type='application/json')
        self.assertEqual(res.status_code, 403)
        data = res.json()
        self.assertEqual(data.get('code'), 'youtube_not_connected')
        self.assertIn('Connect your YouTube channel', data.get('error', ''))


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

