#!/usr/bin/env bash
# VisionCut AI — one-command deploy/update on a fresh Ubuntu VM
# (Oracle Cloud Always Free or any VPS). Safe to re-run for updates.
#
#   git clone <repo> && cd ai-video-editor && bash deploy/deploy.sh
#
set -euo pipefail

cd "$(dirname "$0")/.."
ROOT="$(pwd)"
echo "==> VisionCut AI deploy in $ROOT"

# --- Docker (install if missing) -------------------------------------------
if ! command -v docker >/dev/null 2>&1; then
  echo "==> Installing Docker..."
  curl -fsSL https://get.docker.com | sh
  systemctl enable --now docker || true
fi
# Use docker without sudo if possible (takes effect in new shells).
if docker info >/dev/null 2>&1; then
  DOCKER=""
else
  DOCKER="sudo"
fi
echo "==> Docker: $($DOCKER docker --version)"

# --- Firewall (Ubuntu default) ---------------------------------------------
if command -v ufw >/dev/null 2>&1; then
  echo "==> Opening firewall ports 22/80/443..."
  sudo ufw allow OpenSSH >/dev/null 2>&1 || true
  sudo ufw allow 80/tcp >/dev/null 2>&1 || true
  sudo ufw allow 443/tcp >/dev/null 2>&1 || true
  sudo ufw --force enable >/dev/null 2>&1 || true
fi

# --- Production env ---------------------------------------------------------
if [ ! -f deploy/.env.production ]; then
  cp deploy/env.example deploy/.env.production
  echo ""
  echo "!! Created deploy/.env.production from the example."
  echo "!! Edit it now (domain, secrets, Neon DATABASE_URL, R2 keys), then re-run this script."
  exit 1
fi

# --- Node (for the frontend build) ------------------------------------------
if ! command -v node >/dev/null 2>&1; then
  echo "==> Installing Node.js 20..."
  curl -fsSL https://deb.nodesource.com/setup_20.x | sudo -E bash - >/dev/null
  sudo apt-get install -y nodejs >/dev/null
fi
echo "==> Node: $(node --version)"

# --- Frontend build ----------------------------------------------------------
echo "==> Building frontend (frontend/dist)..."
cd "$ROOT/frontend"
npm ci --no-audit --no-fund
npm run build
cd "$ROOT"

# --- Containers ---------------------------------------------------------------
echo "==> Building and starting containers..."
$DOCKER docker compose -f deploy/docker-compose.yml up -d --build
$DOCKER docker compose -f deploy/docker-compose.yml ps

DOMAIN="$(grep -E '^VISIONCUT_DOMAIN=' deploy/.env.production | cut -d= -f2- || true)"
echo ""
echo "Done. VisionCut AI should be reachable at: https://${DOMAIN:-localhost}"
echo "Logs:   $DOCKER docker compose -f deploy/docker-compose.yml logs -f web worker caddy"
echo "Update: git pull && bash deploy/deploy.sh"
