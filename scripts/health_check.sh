#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# health_check.sh
# Verifies that the AI ServiceOps stack is healthy:
#   1. Docker container running
#   2. HTTP 200 on /health
#   3. Response time < MAX_LATENCY_MS
#   4. Prometheus target status
#
# Usage:
#   bash scripts/health_check.sh
#   SERVICE_URL=http://my-server:8000 bash scripts/health_check.sh
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

# ── Config ────────────────────────────────────────────────────────────────────
SERVICE_URL="${SERVICE_URL:-http://localhost:8000}"
PROMETHEUS_URL="${PROMETHEUS_URL:-http://localhost:9090}"
MAX_LATENCY_MS="${MAX_LATENCY_MS:-2000}"
CONTAINER_NAME="${CONTAINER_NAME:-ai-service}"

# ── Colors ────────────────────────────────────────────────────────────────────
GREEN='\033[0;32m'
RED='\033[0;31m'
YELLOW='\033[1;33m'
BLUE='\033[0;34m'
BOLD='\033[1m'
NC='\033[0m'

PASS_COUNT=0
FAIL_COUNT=0
WARN_COUNT=0

pass() { echo -e "${GREEN}[PASS]${NC} $1"; ((PASS_COUNT++)); }
fail() { echo -e "${RED}[FAIL]${NC} $1"; ((FAIL_COUNT++)); }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; ((WARN_COUNT++)); }
info() { echo -e "${BLUE}[INFO]${NC} $1"; }

echo -e "\n${BOLD}═══ AI ServiceOps Health Check ══════════════════════${NC}"
echo -e "  Target:  ${SERVICE_URL}"
echo -e "  Time:    $(date '+%Y-%m-%d %H:%M:%S')\n"

# ── Check 1: Docker container ─────────────────────────────────────────────────
info "Checking Docker container..."
if command -v docker &>/dev/null; then
  if docker ps --format '{{.Names}}' 2>/dev/null | grep -q "^${CONTAINER_NAME}$"; then
    CONTAINER_STATUS=$(docker inspect --format='{{.State.Health.Status}}' "${CONTAINER_NAME}" 2>/dev/null || echo "unknown")
    pass "Container '${CONTAINER_NAME}' is running (health: ${CONTAINER_STATUS})"
  else
    warn "Container '${CONTAINER_NAME}' not found in docker ps (may be in Kubernetes)"
  fi
else
  warn "Docker not available — skipping container check"
fi

# ── Check 2: HTTP status ──────────────────────────────────────────────────────
info "Checking HTTP /health endpoint..."
HTTP_RESPONSE=$(curl -s -o /tmp/health_response.json -w "%{http_code}" \
  --connect-timeout 5 --max-time 10 "${SERVICE_URL}/health" 2>/dev/null || echo "000")

if [ "${HTTP_RESPONSE}" = "200" ]; then
  SERVICE_STATUS=$(python3 -c "import json,sys; d=json.load(sys.stdin); print(d.get('status','?'))" \
    < /tmp/health_response.json 2>/dev/null || echo "unknown")
  pass "HTTP 200 on /health (status: ${SERVICE_STATUS})"
elif [ "${HTTP_RESPONSE}" = "000" ]; then
  fail "Cannot connect to ${SERVICE_URL}/health — service unreachable"
else
  fail "Expected HTTP 200, got ${HTTP_RESPONSE} on /health"
fi

# ── Check 3: Response latency ─────────────────────────────────────────────────
info "Checking response latency..."
LATENCY_S=$(curl -s -o /dev/null -w "%{time_total}" \
  --connect-timeout 5 --max-time 10 "${SERVICE_URL}/health" 2>/dev/null || echo "99")
LATENCY_MS=$(echo "${LATENCY_S} * 1000" | bc 2>/dev/null || echo "99000")
LATENCY_INT=${LATENCY_MS%.*}

if [ "${LATENCY_INT}" -lt "${MAX_LATENCY_MS}" ]; then
  pass "Response time: ${LATENCY_MS}ms (< ${MAX_LATENCY_MS}ms)"
else
  fail "Response too slow: ${LATENCY_MS}ms (> ${MAX_LATENCY_MS}ms)"
fi

# ── Check 4: Metrics endpoint ─────────────────────────────────────────────────
info "Checking /metrics endpoint..."
METRICS_CODE=$(curl -s -o /dev/null -w "%{http_code}" \
  --connect-timeout 5 --max-time 10 "${SERVICE_URL}/metrics" 2>/dev/null || echo "000")
if [ "${METRICS_CODE}" = "200" ]; then
  pass "/metrics endpoint accessible (HTTP 200)"
else
  fail "/metrics returned HTTP ${METRICS_CODE}"
fi

# ── Check 5: Prometheus target ────────────────────────────────────────────────
info "Checking Prometheus target status..."
PROM_DATA=$(curl -s --connect-timeout 5 --max-time 10 \
  "${PROMETHEUS_URL}/api/v1/targets" 2>/dev/null || echo '{}')
PROM_UP=$(echo "${PROM_DATA}" | python3 -c "
import json, sys
try:
  data = json.load(sys.stdin)
  targets = data.get('data', {}).get('activeTargets', [])
  up = any(t.get('labels', {}).get('job') == 'ai-service' and t.get('health') == 'up' for t in targets)
  print('true' if up else 'false')
except:
  print('unknown')
" 2>/dev/null || echo "unknown")

case "${PROM_UP}" in
  true)    pass "Prometheus target 'ai-service' is UP" ;;
  false)   fail "Prometheus target 'ai-service' is DOWN" ;;
  *)       warn "Could not determine Prometheus target status" ;;
esac

# ── Summary ───────────────────────────────────────────────────────────────────
echo -e "\n${BOLD}═══ Summary ═════════════════════════════════════════${NC}"
echo -e "  ${GREEN}Passed:${NC}  ${PASS_COUNT}"
echo -e "  ${YELLOW}Warned:${NC}  ${WARN_COUNT}"
echo -e "  ${RED}Failed:${NC}  ${FAIL_COUNT}\n"

if [ "${FAIL_COUNT}" -gt 0 ]; then
  echo -e "${RED}${BOLD}Health check FAILED${NC}"
  exit 1
else
  echo -e "${GREEN}${BOLD}All checks passed!${NC}"
  exit 0
fi
