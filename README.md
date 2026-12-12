<h1 align="center">🎬 VisionCut AI</h1>

<p align="center"><b>AI video editor in your browser</b> — import, auto-cut, edit on a multi-track timeline, then export & publish.</p>

<p align="center">
  <img src="https://img.shields.io/badge/React-61DAFB?style=for-the-badge&logo=react&logoColor=black" alt="React">
  <img src="https://img.shields.io/badge/TypeScript-3178C6?style=for-the-badge&logo=typescript&logoColor=white" alt="TypeScript">
  <img src="https://img.shields.io/badge/Vite-646CFF?style=for-the-badge&logo=vite&logoColor=white" alt="Vite">
  <img src="https://img.shields.io/badge/Python-3776AB?style=for-the-badge&logo=python&logoColor=white" alt="Python">
  <img src="https://img.shields.io/badge/Django-092E20?style=for-the-badge&logo=django&logoColor=white" alt="Django">
  <img src="https://img.shields.io/badge/PostgreSQL-4169E1?style=for-the-badge&logo=postgresql&logoColor=white" alt="PostgreSQL">
  <img src="https://img.shields.io/badge/Redis-DC382D?style=for-the-badge&logo=redis&logoColor=white" alt="Redis">
  <img src="https://img.shields.io/badge/Docker-2496ED?style=for-the-badge&logo=docker&logoColor=white" alt="Docker">
  <a href="LICENSE"><img src="https://img.shields.io/badge/License-MIT-yellow?style=for-the-badge" alt="MIT License"></a>
</p>

<p align="center">
  <a href="#setup">Quick start</a> · <a href="#features">Features</a> · <a href="DEPLOY-ORACLE.md">Deploy guide</a> · <a href="#tests">Tests</a> · MIT
</p>

<p align="center">
  <img src=".github/images/animated-header.svg" alt="VisionCut AI animated banner — scrolling film strip, pulsing play button and a timeline playhead sweeping across tracks" width="100%" />
</p>

<p align="center">
  <img src=".github/images/typing.svg" alt="Rotating taglines: import auto-cut publish — multi-track timeline in your browser — shorts with no watermark" width="620" />
</p>

<img src="screenshots/editor.jpg" alt="VisionCut AI editor — media panel, preview player and multi-track timeline" width="100%" />

<table>
  <tr>
    <td width="33%" valign="top"><b>📥 Import</b><br/><sub>Upload a file or paste a YouTube link — downloaded with yt-dlp, no connected account needed.</sub></td>
    <td width="33%" valign="top"><b>✂️ AI Auto Cut</b><br/><sub>Transcription + moment scoring + burned captions + 9:16 reframe into ranked short-clip candidates. Runs on your own BYOK key.</sub></td>
    <td width="33%" valign="top"><b>🎞️ Timeline editor</b><br/><sub>Multi-track EDL with autosave, trim/split/speed, text, transitions, filters, stickers and markers.</sub></td>
  </tr>
  <tr>
    <td valign="top"><b>🎙️ Voiceover</b><br/><sub>Generate voiceover clips with your own ElevenLabs / OpenAI-compatible key.</sub></td>
    <td valign="top"><b>⬇️ Export</b><br/><sub>Browser export (WebCodecs) for shorts with no watermark; FFmpeg server render for long videos.</sub></td>
    <td valign="top"><b>🚀 Publish</b><br/><sub>Background YouTube upload — resumable, private by default, scheduled publish supported.</sub></td>
  </tr>
</table>

## Quick start

```bash
# terminal 1 — backend (Django API on :8000)
cd backend && python -m venv .venv && .venv\Scripts\activate   # Windows; macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt && python manage.py migrate && python manage.py runserver

# terminal 2 — frontend (Vite)
cd frontend && npm install && npm run dev

# terminal 3 — worker (Auto Cut / server renders / publishing)
cd backend && celery -A config worker -l info --concurrency=1
```

Full setup, desktop/Android builds and deploy notes are in [Setup](#setup) below.

VisionCut AI is an AI-powered video editor web app — v1 is an editor only (no video generation). Upload a video file or import one from a YouTube link, auto-cut it into short vertical clips, refine the result on a multi-track timeline, then export or publish. AI features run on your own API key (BYOK), so the tool itself carries no AI cost.

## Features

- **Import** — direct file upload, or paste a YouTube link and the video is downloaded with yt-dlp. No connected YouTube account is needed for import; invalid, private, deleted, or unavailable videos return a plain error. YouTube OAuth is only required to publish to your own channel.
- **Auto Cut** — transcription, moment scoring, burned captions, silence removal, and 9:16 reframe produce ranked short-clip candidates with titles/hashtags. Candidates open on the same timeline, fully editable. Auto Cut is BYOK-gated: without your API key it returns a clear "add your key" error instead of running. Scoring picks the strongest moments it can find — it cannot guarantee a clip goes viral.
- **Timeline editor** — multi-track EDL (video, overlays/text, audio) with autosave and version-conflict protection, trim/split/speed, text, transitions, filters, stickers, and image upload.
- **Templates** — 10 built-in template definitions (talking head, podcast, tutorial, vlog, promo, motivational, news, gaming, fitness, minimal) covering caption style, filter, transition, and motion.
- **Voiceover** — generate a voiceover clip with your own ElevenLabs or OpenAI-compatible BYOK key.
- **Export (shorts)** — in-browser export for clips up to ~2 minutes using WebCodecs + mp4-muxer, with a MediaRecorder fallback. No watermark. Browser exports can be saved as project assets for later publishing.
- **Server render (long videos)** — an FFmpeg worker renders the full multi-track EDL and registers the output as a publishable asset. Long renders are paid-gated by entitlement/credits (no payment gateway in v1): without entitlement no job is created, and failed or canceled renders refund their credit exactly once.
- **Publish** — upload to your YouTube channel as a background job: resumable upload with backoff, private by default with scheduled `publishAt`, `containsSyntheticMedia` set for AI-edited content, capped at 3 uploads/day. No mass publishing of near-identical template videos.
- **BYOK keys** — OpenRouter, Gemini, OpenAI, a custom provider (any compatible API), and ElevenLabs. Keys are entered in Settings → AI Keys, stored encrypted, and only ever shown masked. There is no owner-level AI key.

## How it fits together

<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset=".github/images/architecture-dark.svg" />
    <img src=".github/images/architecture-light.svg" alt="VisionCut AI architecture: browser, desktop and Android clients connect to one editor core (timeline, Auto Cut, captions, voiceover), which renders and publishes through the Django API, Postgres, Redis/Celery queue and Cloudflare R2" width="880" />
  </picture>
</p>

<p align="center">
  <img src=".github/images/workflow.svg" alt="Animated VisionCut workflow: import, AI auto-cut, timeline edit, voiceover and captions, export, publish — packets travel along the flow" width="100%" />
</p>

<p align="center">
  <img src=".github/images/demo.svg" alt="Animated editor demo: preview player with pulsing play button, ranked auto-cut candidates highlighting in turn, timeline playhead sweeping across tracks, status text cycling import to publish" width="100%" />
</p>

## Stack

- Frontend: React + TypeScript + Vite (Zustand)
- Backend: Django + DRF, session auth + CSRF
- DB: Neon Postgres via `DATABASE_URL`, sqlite fallback for local dev
- Queue: Celery + Redis
- Storage: Cloudflare R2 (S3-compatible, free egress); local-disk fallback for dev
- Rendering: browser WebCodecs + mp4-muxer for shorts; native FFmpeg worker for long renders

## Setup

### Backend

```bash
cd backend
python -m venv .venv
# Windows: .venv\Scripts\activate
# macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
cp ../.env.example ../.env   # fill in infra keys (never commit secrets)
python manage.py migrate
python manage.py runserver
```

### Frontend

```bash
cd frontend
npm install
npm run dev
```

The frontend dev server proxies `/api` to `http://localhost:8000`.

### Worker (Auto Cut / server renders / publishing jobs)

```bash
cd backend
celery -A config worker -l info --concurrency=1
```

Auto Cut and server rendering also need `ffmpeg` (and `ffprobe`) on the worker machine; YouTube link import uses yt-dlp (installed from `requirements.txt`).

<details>
<summary><strong>Desktop app, Android app & single-VM deploy details</strong></summary>

### Desktop app (Windows .exe, Electron)
The Electron shell (`frontend/electron/main.cjs`) loads the bundled frontend
build and calls the backend at the origin baked in via `.env.desktop`.
```bash
cd frontend
cp .env.desktop.example .env.desktop   # set VITE_API_BASE_URL to your deployed backend
npm install
npm run desktop:dev                    # run against an already-built dist/
npm run desktop:build                  # NSIS installer + portable .exe in frontend/release/
npm run desktop:pack                   # unpacked build in frontend/release/win-unpacked/
```
To load the hosted web app instead of the bundled UI, run with
`VISIONCUT_SERVER_URL=https://your-visioncut-origin npm run desktop:dev`.

### Android app (Capacitor)
The native project lives in `frontend/android` (app id `ai.visioncut.app`).
```bash
cd frontend
cp .env.mobile.example .env.mobile     # set VITE_API_BASE_URL to your deployed backend
npm install
npm run android:build                  # build:mobile + cap sync + gradlew assembleDebug
```
Prerequisites for the APK step: JDK 17+ (`JAVA_HOME` set) and the Android SDK
(`ANDROID_HOME`, platform + build-tools installed, licenses accepted).
Add the shell origin `https://localhost` to the backend's
`CORS_ALLOWED_ORIGINS` and `CSRF_TRUSTED_ORIGINS` for the deployed API.

### Deploy (free, single VM)

A complete Docker deployment (web + Celery worker + Redis + Caddy HTTPS +
built frontend) for Oracle Cloud Always Free or any VPS lives in `deploy/`
(`docker-compose.yml`, `Caddyfile`, `deploy.sh`). Step-by-step guide:
[`DEPLOY-ORACLE.md`](DEPLOY-ORACLE.md). In short: clone on the VM, run
`bash deploy/deploy.sh`, fill `deploy/.env.production` (Neon `DATABASE_URL`,
R2 keys, secrets), run it again.

</details>

## Environment variables

See `.env.example` — every key is listed with an empty value. Infrastructure keys (Django secret, database, Redis, R2, YouTube OAuth client) are env-only. End-user AI keys are never env vars: they are entered in Settings → AI Keys and stored encrypted in the database.

With `DEBUG=0` the backend refuses to start on the default `DJANGO_SECRET_KEY`, because BYOK keys are encrypted with a secret derived from it. Set a real secret in production.

## Deploy (Render)

`render.yaml` defines two services: a web service (gunicorn; build runs `collectstatic` + `migrate`, static files served by WhiteNoise) and a Celery worker. Create the Blueprint from this repo and fill in the `sync: false` env vars (database, Redis, R2, YouTube OAuth, secrets) in the Render dashboard.

## Tests

```bash
cd backend
python manage.py test
```

```bash
cd frontend
npm run build
```

## Status

Implemented and unit-tested: auth, BYOK key storage/masking and gates, paid-render gate with refund, EDL autosave/conflict handling, YouTube link import (including import without a connected account), YouTube upload request building, voiceover endpoint gating, browser export path, and the 10 template definitions.

End-to-end verification still pending (needs real keys, footage, and channel):

- Auto Cut on a real 10+ minute video with a live BYOK key
- Browser short export verified as a playable 1080p MP4 on a real clip
- YouTube upload to a real channel (OAuth consent + publish)
- Server FFmpeg render end to end (job → worker → storage → download)

Known gaps / Phase 2 roadmap:

- Instagram Reels publishing (UI placeholder only today)
- B-roll search (Pexels/Pixabay)
- Templates 10 → 20, plus built-in sticker/music assets
- Fonts: the picker and templates name Google Fonts families, but font files are not self-hosted yet, so text currently falls back to system fonts

## Notes / safety

- YouTube "import by link" downloads an accessible video via yt-dlp with no connected-account or channel check; only import videos you have the right to use. YouTube OAuth is only required to publish to your own channel.
- AI-edited YouTube uploads set `containsSyntheticMedia`.
- No watermark on exports.

---

[MIT License](LICENSE) · [Deploy guide](DEPLOY-ORACLE.md) · [Environment variables](#environment-variables)

Built by Pawan Kumar.
