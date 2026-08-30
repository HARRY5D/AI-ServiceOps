#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# deploy.sh
# Automates the full local deployment cycle:
#   1. Pull latest code from Git
#   2. Build the Docker image (no cache)
#   3. Restart the ai-service container
#   4. Wait for startup
#   5. Run health check
#
# Usage:
#   bash scripts/deploy.sh
#   BRANCH=feature/my-branch bash scripts/deploy.sh
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

BRANCH="${BRANCH:-main}"
GREEN='\033[0;32m'; RED='\033[0;31m'; BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'

step() { echo -e "\n${BLUE}[STEP]${NC} ${BOLD}$1${NC}"; }
ok()   { echo -e "${GREEN}[OK]${NC} $1"; }
die()  { echo -e "${RED}[ERR]${NC} $1" >&2; exit 1; }

echo -e "\n${BOLD}═══ AI ServiceOps Deployment ════════════════════════${NC}"
echo -e "  Branch: ${BRANCH}"
echo -e "  Time:   $(date '+%Y-%m-%d %H:%M:%S')\n"

# ── 1. Git pull ───────────────────────────────────────────────────────────────
step "Pulling latest code (branch: ${BRANCH})"
git fetch origin
git checkout "${BRANCH}"
git pull origin "${BRANCH}"
ok "Code updated to $(git rev-parse --short HEAD)"

# ── 2. Build image ────────────────────────────────────────────────────────────
step "Building Docker image (no cache)"
docker compose build --no-cache ai-service
ok "Image built successfully"

# ── 3. Restart service ────────────────────────────────────────────────────────
step "Restarting ai-service"
docker compose up -d --force-recreate ai-service
ok "Container restarted"

# ── 4. Wait for startup ───────────────────────────────────────────────────────
step "Waiting for service to become healthy (max 60s)"
MAX_WAIT=60
ELAPSED=0
until curl -sf http://localhost:8000/health &>/dev/null; do
  if [ "${ELAPSED}" -ge "${MAX_WAIT}" ]; then
    die "Service did not become healthy within ${MAX_WAIT}s"
  fi
  sleep 3
  ELAPSED=$((ELAPSED + 3))
  echo -n "."
done
echo ""
ok "Service is healthy after ${ELAPSED}s"

# ── 5. Health check ───────────────────────────────────────────────────────────
step "Running full health check"
bash "$(dirname "$0")/health_check.sh"

echo -e "\n${GREEN}${BOLD}Deployment complete!${NC}"
echo -e "  API:        http://localhost:8000"
echo -e "  Docs:       http://localhost:8000/docs"
echo -e "  Prometheus: http://localhost:9090"
echo -e "  Grafana:    http://localhost:3000"
