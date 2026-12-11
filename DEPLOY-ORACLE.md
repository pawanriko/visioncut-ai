# Deploy VisionCut AI free on Oracle Cloud (Always Free VM)

Full-stack free deployment of VisionCut AI (frontend + Django + Celery worker +
Redis + Caddy HTTPS) on a single Oracle Cloud Always Free VM, with Neon
(Postgres) and Cloudflare R2 (storage) free tiers for the managed parts.

## What you get / limits

- VM: Ampere A1 ARM, currently **2 OCPU / 12 GB RAM** free (changed from
  4 OCPU / 24 GB in 2026; older accounts may still see the larger shape).
  Enough for Django + 1 Celery worker + ffmpeg renders (concurrency 1).
- Neon Postgres free tier and Cloudflare R2 free tier (10 GB) cover data/files.
- Everything runs in Docker (`deploy/docker-compose.yml`): `web` (Django/
  gunicorn), `worker` (Celery: AutoCut, server renders, YouTube publishing),
  `redis`, `caddy` (HTTPS + serves the built frontend, proxies `/api`).

## 1. Create the free Oracle account + VM

1. Sign up at <https://cloud.oracle.com/free> (card is used for identity
   verification only; Always Free resources are not charged).
2. Create a VM instance:
   - Shape: **Ampere (ARM64)**, VM.Standard.A1.Flex — 2 OCPU, 12 GB RAM
     (or the maximum Always Free allowance shown).
   - Image: **Ubuntu 24.04**.
   - Add your **SSH public key**.
3. Networking: in the VCN security list (or network security group) allow
   ingress **TCP 22, 80, 443** from `0.0.0.0/0`.
   (If you get “Out of host capacity”, try another availability domain or
   retry later — this is common on the free tier.)
4. Note the VM's public IP.

## 2. DNS + free managed services

1. Point your domain (or a subdomain) at the VM:
   `A  your-domain  ->  <VM public IP>`
2. **Neon**: create a free project at <https://neon.tech>, copy the pooled
   connection string (`postgresql://...?sslmode=require`) for `DATABASE_URL`.
3. **Cloudflare R2**: create a bucket at <https://dash.cloudflare.com>
   (R2 → create bucket), then create an API token with Object Read & Write.
   Copy account id, access key, secret; set `R2_BUCKET` to the bucket name.

## 3. Deploy on the VM

```bash
ssh ubuntu@<VM public IP>
sudo apt-get update && sudo apt-get install -y git
git clone <this-repo-url> visioncut && cd visioncut
bash deploy/deploy.sh        # first run: creates deploy/.env.production, then stops
nano deploy/.env.production  # fill domain, secrets, DATABASE_URL, R2 keys
bash deploy/deploy.sh        # builds frontend + containers and starts everything
```

The script installs Docker + Node if needed, opens ports 80/443 (ufw),
builds `frontend/dist`, and starts `web`, `worker`, `redis`, and `caddy`
with automatic HTTPS for your domain.

## 4. Verify

```bash
curl -I https://<your-domain>            # 200 from Caddy
docker compose -f deploy/docker-compose.yml ps
docker compose -f deploy/docker-compose.yml logs -f web worker
```

Then open `https://<your-domain>`, create an account, upload a short clip in
the editor, and export it in the browser. Server renders/AutoCut run through
the Celery worker (`worker` logs).

## 5. Updates

```bash
cd visioncut && git pull && bash deploy/deploy.sh
```

## Useful commands

```bash
docker compose -f deploy/docker-compose.yml logs -f worker   # job logs
docker compose -f deploy/docker-compose.yml restart web       # restart web
docker compose -f deploy/docker-compose.yml down              # stop all (data volumes kept)
```

## Troubleshooting

- **Site not loading**: check DNS propagation, VCN ingress rules (80/443),
  and `docker compose ... logs caddy` for certificate errors (domain must
  resolve to the VM before first start so Caddy can issue the certificate).
- **502 from Caddy**: Django is still booting/migrating — check `web` logs.
- **Worker jobs stuck queued**: check `worker` logs; ffmpeg must be present
  (it is installed in `backend/Dockerfile`).
- **Login/CSRF errors after changing domain**: `CSRF_TRUSTED_ORIGINS` and
  `ALLOWED_HOSTS` in `.env.production` must match the public domain exactly.
- **BYOK keys stop working**: never change `BYOK_ENCRYPTION_SECRET` /
  `DJANGO_SECRET_KEY` after users have saved keys — they decrypt those keys.

## Security notes

- `deploy/.env.production` contains every secret — it is git-ignored; never
  commit it.
- Keep the VM's SSH key-only (password auth disabled by default on Oracle
  Ubuntu images) and apply OS updates with `sudo apt-get update && sudo apt-get upgrade`.
