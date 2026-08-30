#!/usr/bin/env bash
# ─────────────────────────────────────────────────────────────────────────────
# cleanup.sh
# Removes unused Docker resources to reclaim disk space.
# Stops the stack first, then prunes images, volumes, and networks.
#
# Usage:
#   bash scripts/cleanup.sh
#   FULL=true bash scripts/cleanup.sh   # also remove named volumes
# ─────────────────────────────────────────────────────────────────────────────
set -euo pipefail

FULL="${FULL:-false}"
YELLOW='\033[1;33m'; GREEN='\033[0;32m'; BOLD='\033[1m'; NC='\033[0m'

echo -e "\n${BOLD}═══ AI ServiceOps Cleanup ═══════════════════════════${NC}"

# ── Stop the stack ────────────────────────────────────────────────────────────
echo -e "\n${YELLOW}Stopping docker compose stack...${NC}"
docker compose down --remove-orphans

# ── Prune images ──────────────────────────────────────────────────────────────
echo -e "${YELLOW}Removing dangling images...${NC}"
docker image prune -f
RECLAIMED=$(docker image prune -f --format "{{.ReclaimedSpace}}" 2>/dev/null || echo "unknown")
echo -e "${GREEN}Image prune complete${NC}"

# ── Prune volumes (optional) ──────────────────────────────────────────────────
if [ "${FULL}" = "true" ]; then
  echo -e "${YELLOW}FULL mode: removing named volumes (prometheus_data, grafana_data)...${NC}"
  docker volume rm ai-serviceops_prometheus_data ai-serviceops_grafana_data 2>/dev/null || true
  docker volume prune -f
  echo -e "${GREEN}Volume prune complete${NC}"
else
  echo -e "${YELLOW}Skipping named volumes (use FULL=true to remove them)${NC}"
fi

# ── Prune networks ────────────────────────────────────────────────────────────
echo -e "${YELLOW}Removing unused networks...${NC}"
docker network prune -f
echo -e "${GREEN}Network prune complete${NC}"

# ── Show disk usage ───────────────────────────────────────────────────────────
echo -e "\n${BOLD}Current Docker disk usage:${NC}"
docker system df

echo -e "\n${GREEN}${BOLD}Cleanup complete!${NC}"
