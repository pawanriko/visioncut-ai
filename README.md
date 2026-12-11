# VisionCut AI

VisionCut AI is an AI-powered video editor web app (v1 = editor only). Upload a video file or import one from a YouTube link, auto-cut into short vertical clips (transcription + moment scoring + captions + silence removal + face-tracked 9:16 reframe), then edit on a multi-track timeline and export/publish.

## Stack
- Frontend: React + TypeScript + Vite (Zustand)
- Backend: Django + DRF, session auth + CSRF
- DB: Neon Postgres (`DATABASE_URL`) / sqlite fallback for local dev
- Queue: Celery + Redis
- Storage: Cloudflare R2 (S3-compatible, free egress)
- Rendering: browser WebCodecs + mp4-muxer for shorts (<=2 min) with a MediaRecorder fallback; native FFmpeg worker renders the full multi-track EDL for long renders (paid gate) and registers the output as a publishable project asset

## Setup

### Backend
```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
pip install -r requirements.txt
cp ../.env.example ../.env   # fill infra keys (never commit secrets)
python manage.py migrate
python manage.py runserver
```

### Frontend
```bash
cd frontend
npm install
npm run dev
```
Frontend dev server proxies `/api` to `http://localhost:8000`.

### Worker (for Auto Cut / server renders)
```bash
cd backend
celery -A config worker -l info --concurrency=1
```

## Environment variables
See `.env.example`. Infrastructure keys are env-only. End-user AI keys are entered in Settings -> AI Keys and stored encrypted in DB (never env vars).

## Tests
```bash
cd backend
python manage.py test
```

Frontend:
```bash
cd frontend
npm run build
```

## Notes / safety
- YouTube "import by link" downloads an accessible video via yt-dlp with no connected-account or channel check; invalid, private, deleted, or unavailable videos return a plain import error. YouTube OAuth is only required to publish to your own channel.
- AI-edited YouTube uploads set `containsSyntheticMedia`.
- No mass publishing of near-identical template videos.
- Long server renders are paid-gated (entitlement/credits). No payment gateway in v1. Failed or canceled renders refund their credit exactly once.
- Browser exports can be saved as project assets (Export page) so they can be published later; server renders are saved as assets automatically.
- Voiceover generation uses the user's own ElevenLabs/OpenAI-compatible BYOK key from Settings — there is no owner-level AI key.
- No watermark on exports.
