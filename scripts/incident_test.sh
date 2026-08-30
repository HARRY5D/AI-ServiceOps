#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# incident_test.sh
# Deliberately generates failures to test Prometheus alerting and the
# AI incident analysis pipeline.
#
# Scenarios:
#   high_load   — floods the service with concurrent requests
#   errors      — sends invalid payloads to trigger 422/500 responses
#   crash       — stops and restarts the container
#   analyze     — triggers AI incident analysis with realistic context
#   all         — runs high_load + errors, waits, then triggers analysis
#
# Usage:
#   bash scripts/incident_test.sh              # runs 'all'
#   bash scripts/incident_test.sh high_load
#   bash scripts/incident_test.sh analyze
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

SERVICE_URL="${SERVICE_URL:-http://localhost:8000}"
CONTAINER_NAME="${CONTAINER_NAME:-ai-service}"
CONCURRENT="${CONCURRENT:-50}"    # parallel requests for high_load

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'
BLUE='\033[0;34m'; BOLD='\033[1m'; NC='\033[0m'

sim()  { echo -e "\n${YELLOW}[SIM]${NC} ${BOLD}$1${NC}"; }
ok()   { echo -e "${GREEN}[OK]${NC}  $1"; }
info() { echo -e "${BLUE}[INFO]${NC} $1"; }

# ── Simulation functions ───────────────────────────────────────────────────────

simulate_high_load() {
  sim "High Load — sending ${CONCURRENT} concurrent requests"
  info "This will spike CPU and active_requests in Prometheus"

  PIDS=()
  for i in $(seq 1 "${CONCURRENT}"); do
    curl -s -X POST "${SERVICE_URL}/predict" \
      -H "Content-Type: application/json" \
      -d "{\"text\": \"Write a detailed essay about cloud computing and DevOps best practices, iteration ${i}\", \"max_tokens\": 512}" \
      -o /dev/null &
    PIDS+=($!)
  done

  # Wait for all background curls
  for pid in "${PIDS[@]}"; do
    wait "${pid}" 2>/dev/null || true
  done
  ok "High load simulation complete — check active_requests in Grafana"
}

simulate_500_errors() {
  sim "Error Simulation — sending 30 invalid payloads"
  info "This will spike http_requests_total{status='422'} and '500' metrics"

  for i in $(seq 1 30); do
    # Bad JSON triggers 422
    curl -s -X POST "${SERVICE_URL}/predict" \
      -H "Content-Type: application/json" \
      -d 'THIS_IS_NOT_JSON' -o /dev/null &

    # Missing required field triggers 422
    curl -s -X POST "${SERVICE_URL}/predict" \
      -H "Content-Type: application/json" \
      -d '{"wrong_field": "value"}' -o /dev/null &
  done
  wait
  ok "Error simulation complete — check error_rate in Prometheus at localhost:9090"
}

simulate_crash() {
  sim "Container Crash — stopping '${CONTAINER_NAME}'"
  info "Service will be unavailable. Prometheus will fire ServiceDown alert."

  if ! docker ps --format '{{.Names}}' | grep -q "^${CONTAINER_NAME}$"; then
    echo -e "${YELLOW}[SKIP]${NC} Container '${CONTAINER_NAME}' not found (may be in k8s)"
    return
  fi

  docker stop "${CONTAINER_NAME}"
  echo -e "${RED}[DOWN]${NC} Container stopped. Waiting 15 seconds..."
  sleep 15

  docker compose up -d ai-service
  echo -e "${YELLOW}[WAIT]${NC} Waiting for restart..."
  sleep 10

  HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "${SERVICE_URL}/health" || echo "000")
  if [ "${HTTP_CODE}" = "200" ]; then
    ok "Service recovered successfully"
  else
    echo -e "${RED}[WARN]${NC} Service returned HTTP ${HTTP_CODE} after restart"
  fi
}

trigger_incident_analysis() {
  sim "AI Incident Analysis — calling POST /incident/analyze"
  info "This sends a realistic incident context to the LLM"

  CONTEXT='{
    "metrics": {
      "cpu_percent": 91.2,
      "memory_percent": 87.4,
      "error_rate_pct": 24.1,
      "latency_p95_seconds": 2.34,
      "requests_per_minute": 1240,
      "active_requests": 48
    },
    "logs": [
      "2024-01-15 10:30:01 ERROR app.main - Prediction failed: MemoryError: cannot allocate 512MB",
      "2024-01-15 10:30:02 ERROR app.main - Prediction failed: Connection timeout after 30s",
      "2024-01-15 10:30:05 WARNING uvicorn - Worker timeout",
      "2024-01-15 10:30:08 ERROR app.main - Unhandled exception on /predict: OSError",
      "2024-01-15 10:30:12 WARNING app.main - active_requests gauge at 48 (normal: <10)",
      "2024-01-15 10:30:15 ERROR app.main - HTTP 500 on POST /predict (restart #4)"
    ],
    "deployment_info": {
      "image": "ghcr.io/myorg/ai-service:v1.4",
      "replicas": 2,
      "restart_count": 4,
      "last_deployed": "2024-01-15T10:00:00Z",
      "previous_image": "ghcr.io/myorg/ai-service:v1.3"
    },
    "service_status": {
      "uptime_seconds": 1800,
      "healthy_pods": 1,
      "total_pods": 2,
      "last_restart": "2024-01-15T10:28:00Z"
    }
  }'

  echo -e "\n${BOLD}Incident Analysis Result:${NC}"
  echo "────────────────────────────────────────────"
  curl -s -X POST "${SERVICE_URL}/incident/analyze" \
    -H "Content-Type: application/json" \
    -d "${CONTEXT}" | python3 -m json.tool
  echo "────────────────────────────────────────────"
  ok "Analysis complete — see GET /incidents for history"
}

run_all() {
  sim "Full Incident Scenario"
  simulate_high_load
  sleep 3
  simulate_500_errors
  echo ""
  info "Waiting 30 seconds for Prometheus to collect metrics..."
  sleep 30
  trigger_incident_analysis
}

# ── Entry point ────────────────────────────────────────────────────────────────
echo -e "\n${BOLD}═══ AI ServiceOps Incident Simulator ════════════════${NC}"
echo -e "  Target:  ${SERVICE_URL}"
echo -e "  Scenario: ${1:-all}\n"

SCENARIO="${1:-all}"
case "${SCENARIO}" in
  high_load) simulate_high_load ;;
  errors)    simulate_500_errors ;;
  crash)     simulate_crash ;;
  analyze)   trigger_incident_analysis ;;
  all)       run_all ;;
  *)
    echo -e "${RED}Unknown scenario: ${SCENARIO}${NC}"
    echo "Usage: $0 [high_load|errors|crash|analyze|all]"
    exit 1
    ;;
esac
