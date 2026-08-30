"""
mcp_server.py
─────────────
AI ServiceOps MCP Server — uses MCP Python SDK v2.x (MCPServer API).

Exposes 6 operational tools so the AI incident agent can gather real
infrastructure data before calling the LLM, instead of relying on manually
constructed context dicts.

Tools:
  query_prometheus      — run any PromQL query
  get_active_alerts     — list firing Prometheus alerts
  get_container_logs    — fetch Docker container stdout/stderr
  check_service_health  — HTTP GET /health + latency
  get_deployment_info   — Docker Compose / kubectl state
  list_recent_incidents — last N incident analyses from the API

Transport:
  stdio (default) — run as subprocess; no hosting needed
  SSE / HTTP      — run as a container/service in Docker or Kubernetes

Usage:
  # stdio (launched by incident_agent.py automatically)
  python -m app.mcp_server

  # HTTP/SSE (standalone service, e.g. in docker-compose)
  python -m app.mcp_server --transport sse --port 8001
"""

from __future__ import annotations

import argparse
import asyncio
import json
import logging
import os
import subprocess
import sys
import time

import httpx
from dotenv import load_dotenv
from mcp.server.mcpserver import MCPServer

load_dotenv()
logger = logging.getLogger(__name__)

# ── Runtime config ─────────────────────────────────────────────────────────────
PROMETHEUS_URL = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
SERVICE_URL    = os.getenv("SERVICE_URL", "http://localhost:8000")

# ── MCPServer instance (MCP SDK v2) ────────────────────────────────────────────
mcp = MCPServer(
    name="ai-serviceops-mcp",
    version="1.0.0",
    description=(
        "Infrastructure and observability tools for the AI ServiceOps incident agent. "
        "Provides real metrics, logs, alerts, and deployment state."
    ),
)


# ─────────────────────────────────────────────────────────────────────────────
# Tool 1: query_prometheus
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def query_prometheus(query: str, label: str = "") -> str:
    """
    Run a PromQL query against the Prometheus HTTP API and return current values.

    Use this to check:
    - Error rates: rate(http_requests_total{status=~"5.."}[5m])
    - P95 latency: histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m]))
    - CPU usage:   100 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100
    - Memory:      (1 - node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes) * 100
    - Active reqs: active_requests

    Args:
        query: A valid PromQL expression.
        label: Human-readable name for this metric (optional).

    Returns:
        Formatted string with metric labels and current value(s).
    """
    tag = label or query
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(
                f"{PROMETHEUS_URL}/api/v1/query",
                params={"query": query},
            )
            data = resp.json()

        result_list = data.get("data", {}).get("result", [])
        if not result_list:
            return f"[{tag}] No data returned. Query may be invalid or no time-series match."

        lines = [f"[{tag}] PromQL: {query}"]
        for r in result_list:
            metric_labels = r.get("metric", {})
            value = r.get("value", [None, "N/A"])[1]
            lines.append(f"  {metric_labels}  →  {value}")
        return "\n".join(lines)

    except Exception as exc:
        return f"[{tag}] Prometheus query failed: {exc}\nPrometheus URL: {PROMETHEUS_URL}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool 2: get_active_alerts
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def get_active_alerts() -> str:
    """
    List all currently FIRING Prometheus alerts.

    Returns alert name, severity label, state, and the description annotation.
    Returns a message if no alerts are currently firing.
    """
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{PROMETHEUS_URL}/api/v1/alerts")
            data = resp.json()

        alerts = data.get("data", {}).get("alerts", [])
        firing = [a for a in alerts if a.get("state") == "firing"]

        if not firing:
            return "✅ No alerts currently firing. All Prometheus thresholds within bounds."

        lines = [f"🔥 FIRING ALERTS: {len(firing)} active\n"]
        for a in firing:
            name     = a["labels"].get("alertname", "Unknown")
            severity = a["labels"].get("severity", "unknown")
            desc     = a.get("annotations", {}).get("description", "no description")
            active   = a.get("activeAt", "unknown time")
            lines.append(f"  • {name} [{severity}]\n    Description: {desc}\n    Active since: {active}")
        return "\n".join(lines)

    except Exception as exc:
        return f"Could not fetch alerts from Prometheus: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool 3: get_container_logs
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def get_container_logs(container: str = "ai-service", tail: int = 50, since: str = "") -> str:
    """
    Fetch the last N lines of stdout/stderr from a Docker container.

    Use this to find:
    - Python exceptions and stack traces
    - Connection errors and timeouts
    - Memory errors (MemoryError, OOMKilled)
    - Application startup/shutdown messages

    Args:
        container: Docker container name or ID (default: 'ai-service').
        tail:      Number of lines to return (default: 50).
        since:     Only logs since this duration, e.g. '5m', '1h' (optional).

    Returns:
        Raw log output from the container.
    """
    cmd = ["docker", "logs", "--tail", str(tail)]
    if since:
        cmd += ["--since", since]
    cmd.append(container)

    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=15)
        # Docker writes application logs to stderr
        output = (result.stderr or result.stdout or "").strip()
        if not output:
            return f"Container '{container}' produced no output in last {tail} lines."
        return f"Container logs [{container}] — last {tail} lines:\n\n{output}"
    except FileNotFoundError:
        return "Docker command not found. Cannot fetch container logs."
    except subprocess.TimeoutExpired:
        return f"Timed out fetching logs for container '{container}'."
    except Exception as exc:
        return f"Error fetching container logs: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool 4: check_service_health
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def check_service_health(url: str = "") -> str:
    """
    Perform an HTTP GET to the /health endpoint and return the response + latency.

    Use this to verify:
    - Whether the service is alive and responding
    - Current health status JSON payload
    - Response time

    Args:
        url: Base service URL (default: SERVICE_URL env var, typically http://localhost:8000).

    Returns:
        HTTP status, response body, and measured latency in ms.
    """
    base = (url or SERVICE_URL).rstrip("/")
    health_url = f"{base}/health"

    try:
        t0 = time.perf_counter()
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(health_url)
        latency_ms = round((time.perf_counter() - t0) * 1000, 1)

        status_icon = "✅" if resp.status_code == 200 else "❌"
        return (
            f"{status_icon} Health check: {health_url}\n"
            f"  HTTP Status : {resp.status_code}\n"
            f"  Latency     : {latency_ms}ms\n"
            f"  Response    : {resp.text[:800]}"
        )
    except httpx.ConnectError:
        return f"❌ UNREACHABLE: Cannot connect to {health_url}"
    except httpx.TimeoutException:
        return f"❌ TIMEOUT: {health_url} did not respond within 10s"
    except Exception as exc:
        return f"❌ Health check failed: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Tool 5: get_deployment_info
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def get_deployment_info(namespace: str = "ai-serviceops") -> str:
    """
    Get current deployment state: containers, image tags, restart counts, uptime.

    Tries kubectl first (Kubernetes), then Docker Compose.

    Args:
        namespace: Kubernetes namespace to inspect (default: 'ai-serviceops').

    Returns:
        Formatted table of service / pod state.
    """
    lines: list[str] = []

    # ── Try kubectl (Kubernetes) ──────────────────────────────────────────────
    try:
        result = subprocess.run(
            ["kubectl", "get", "pods", "-n", namespace, "-o", "wide", "--no-headers"],
            capture_output=True, text=True, timeout=10,
        )
        if result.returncode == 0 and result.stdout.strip():
            lines.append(f"Kubernetes pods (namespace: {namespace}):")
            lines.append(result.stdout.strip())

            dep = subprocess.run(
                ["kubectl", "get", "deployment", "ai-service", "-n", namespace,
                 "-o", "jsonpath={.status.replicas}/{.status.readyReplicas} replicas ready, "
                        "image={.spec.template.spec.containers[0].image}"],
                capture_output=True, text=True, timeout=10,
            )
            if dep.returncode == 0:
                lines.append(f"\nDeployment: {dep.stdout}")
    except (FileNotFoundError, subprocess.TimeoutExpired):
        pass

    # ── Fall back to Docker Compose ───────────────────────────────────────────
    if not lines:
        try:
            result = subprocess.run(
                ["docker", "compose", "ps", "--format", "json"],
                capture_output=True, text=True, timeout=10,
            )
            if result.returncode == 0 and result.stdout.strip():
                lines.append("Docker Compose service state:")
                lines.append(f"{'Name':<28} {'State':<12} {'Health':<12} Image")
                lines.append("─" * 80)
                for raw_line in result.stdout.strip().split("\n"):
                    try:
                        svc = json.loads(raw_line)
                        lines.append(
                            f"  {svc.get('Name','?'):<26} "
                            f"{svc.get('State','?'):<12} "
                            f"{svc.get('Health','N/A'):<12} "
                            f"{svc.get('Image','N/A')}"
                        )
                    except json.JSONDecodeError:
                        lines.append(f"  {raw_line}")
        except (FileNotFoundError, subprocess.TimeoutExpired, Exception) as exc:
            lines.append(f"Could not retrieve deployment info: {exc}")

    return "\n".join(lines) if lines else "No deployment information available."


# ─────────────────────────────────────────────────────────────────────────────
# Tool 6: list_recent_incidents
# ─────────────────────────────────────────────────────────────────────────────

@mcp.tool()
async def list_recent_incidents(limit: int = 5) -> str:
    """
    Retrieve the last N incident analyses stored by the FastAPI service.

    Use this to identify recurring patterns, compare with current symptoms,
    or check if this type of incident has been seen before.

    Args:
        limit: How many recent incidents to return (default: 5).

    Returns:
        Formatted list of past incidents with severity, summary, and cause.
    """
    try:
        async with httpx.AsyncClient(timeout=10.0) as client:
            resp = await client.get(f"{SERVICE_URL}/incidents")
            data = resp.json()

        incidents = data.get("incidents", [])[:limit]
        if not incidents:
            return "No previous incidents recorded."

        lines = [f"Recent incidents (last {len(incidents)}):\n"]
        for i, inc in enumerate(incidents, 1):
            lines.append(
                f"[{i}] {inc.get('timestamp', '?')}  severity={inc.get('severity', '?')}\n"
                f"     Summary: {inc.get('summary', 'N/A')}\n"
                f"     Cause:   {inc.get('probable_cause', 'N/A')}"
            )
        return "\n".join(lines)

    except Exception as exc:
        return f"Could not fetch incident history: {exc}"


# ─────────────────────────────────────────────────────────────────────────────
# Entry point
# ─────────────────────────────────────────────────────────────────────────────

if __name__ == "__main__":
    logging.basicConfig(
        level=logging.INFO,
        format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
        stream=sys.stderr,  # stdout must stay clean for MCP stdio protocol
    )

    parser = argparse.ArgumentParser(description="AI ServiceOps MCP Server")
    parser.add_argument(
        "--transport", choices=["stdio", "sse"],
        default="stdio",
        help="stdio = subprocess mode (no hosting needed), sse = HTTP server mode",
    )
    parser.add_argument("--port", type=int, default=8001, help="Port for SSE mode")
    args = parser.parse_args()

    if args.transport == "sse":
        logger.info("Starting MCP server (SSE) on port %d", args.port)
        asyncio.run(mcp.run_sse_async())
    else:
        logger.info("Starting MCP server (stdio)")
        asyncio.run(mcp.run_stdio_async())
