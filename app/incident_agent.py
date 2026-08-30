"""
incident_agent.py
─────────────────
AI-powered incident analysis module — MCP-enhanced.

Architecture:
    FastAPI /incident/analyze
          │
          ▼
    gather_context_via_mcp()     ← starts MCP server as subprocess (stdio)
          │                        calls tools: query_prometheus, get_container_logs,
          │                        get_active_alerts, check_service_health,
          │                        get_deployment_info, list_recent_incidents
          ▼
    build_prompt(context)        ← formats MCP tool results into LLM prompt
          │
          ▼
    _call_llm(prompt)            ← Gemini API call
          │
          ▼
    IncidentAnalysis JSON        ← { severity, summary, probable_cause,
                                       evidence[], recommendations[] }

Transport modes:
  - stdio (default): MCP server launched as subprocess, same machine / container
  - sse:             MCP server runs as separate HTTP service (k8s sidecar)

Safety: the agent ONLY recommends actions — it never auto-executes anything.
"""

from __future__ import annotations

import json
import logging
import os
import sys
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any

from dotenv import load_dotenv

load_dotenv()
logger = logging.getLogger(__name__)

# ── Gemini setup (google-genai SDK v2) ─────────────────────────────────────────
try:
    from google import genai
    from google.genai import types as genai_types

    _api_key = os.getenv("GEMINI_API_KEY", "")
    _client = genai.Client(api_key=_api_key) if _api_key else None
    _LLM_AVAILABLE = bool(_api_key)
except Exception as exc:
    logger.warning("Gemini SDK not available (%s). Analysis will return stub.", exc)
    _client = None
    _LLM_AVAILABLE = False

# ── MCP transport config ───────────────────────────────────────────────────────
MCP_TRANSPORT   = os.getenv("MCP_TRANSPORT", "stdio")   # "stdio" or "sse"
MCP_SERVER_URL  = os.getenv("MCP_SERVER_URL", "http://localhost:8001/sse")  # SSE mode
PROMETHEUS_URL  = os.getenv("PROMETHEUS_URL", "http://localhost:9090")
SERVICE_URL     = os.getenv("SERVICE_URL", "http://localhost:8000")

# ── LLM system prompt ──────────────────────────────────────────────────────────
SYSTEM_PROMPT = """\
You are an expert Site Reliability Engineer (SRE).

Analyze the production incident data provided below — collected live from
Prometheus metrics, container logs, and deployment state — and respond ONLY
with a single valid JSON object. No markdown, no explanation, no code fences.

Required JSON schema:
{
  "severity": "low | medium | high | critical",
  "summary": "<one concise sentence describing the incident>",
  "probable_cause": "<most likely root cause in one or two sentences>",
  "evidence": ["<specific metric or log entry 1>", "<item 2>", "..."],
  "recommendations": ["<concrete action 1>", "<action 2>", "<action 3>"]
}
"""


# ─────────────────────────────────────────────────────────────────────────────
# MCP client helpers
# ─────────────────────────────────────────────────────────────────────────────

async def _call_mcp_tool_stdio(tool_name: str, arguments: dict) -> str:
    """
    Call a single tool on the MCP server via stdio transport.
    Launches the MCP server as a subprocess, calls one tool, returns result text.
    Uses the MCP Python SDK ClientSession.
    """
    try:
        from mcp import ClientSession, StdioServerParameters
        from mcp.client.stdio import stdio_client

        server_params = StdioServerParameters(
            command=sys.executable,
            args=["-m", "app.mcp_server", "--transport", "stdio"],
            env={
                **os.environ,
                "PROMETHEUS_URL": PROMETHEUS_URL,
                "SERVICE_URL": SERVICE_URL,
            },
        )

        async with stdio_client(server_params) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                # result.content is a list of TextContent
                return "\n".join(c.text for c in result.content if hasattr(c, "text"))

    except Exception as exc:
        logger.warning("MCP tool '%s' failed (stdio): %s", tool_name, exc)
        return f"[{tool_name}] unavailable: {exc}"


async def _call_mcp_tool_sse(tool_name: str, arguments: dict) -> str:
    """
    Call a single tool on the MCP server via SSE (HTTP) transport.
    Used when MCP_TRANSPORT=sse, e.g. in Docker Compose / Kubernetes.
    """
    try:
        from mcp import ClientSession
        from mcp.client.sse import sse_client

        async with sse_client(MCP_SERVER_URL) as (read, write):
            async with ClientSession(read, write) as session:
                await session.initialize()
                result = await session.call_tool(tool_name, arguments)
                return "\n".join(c.text for c in result.content if hasattr(c, "text"))

    except Exception as exc:
        logger.warning("MCP tool '%s' failed (sse): %s", tool_name, exc)
        return f"[{tool_name}] unavailable: {exc}"


async def call_mcp_tool(tool_name: str, arguments: dict | None = None) -> str:
    """Route MCP tool call to the configured transport."""
    args = arguments or {}
    if MCP_TRANSPORT == "sse":
        return await _call_mcp_tool_sse(tool_name, args)
    else:
        return await _call_mcp_tool_stdio(tool_name, args)


# ─────────────────────────────────────────────────────────────────────────────
# Context gathering via MCP tools
# ─────────────────────────────────────────────────────────────────────────────

async def gather_context_via_mcp(base_context: dict) -> dict:
    """
    Use MCP tools to gather live operational data.

    Calls all 6 MCP tools concurrently and assembles a rich context dict
    that gets passed to the LLM. Falls back to base_context values if
    any tool is unavailable.
    """
    import asyncio

    logger.info("Gathering incident context via MCP (transport=%s)", MCP_TRANSPORT)

    # Key Prometheus queries
    prom_queries = [
        ("error_rate_pct",
         '(rate(http_requests_total{status=~"5.."}[5m]) / rate(http_requests_total[5m])) * 100'),
        ("latency_p95_seconds",
         "histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m]))"),
        ("requests_per_minute",
         "rate(http_requests_total[5m]) * 60"),
        ("active_requests",
         "active_requests"),
        ("cpu_usage_pct",
         '100 - (avg by(instance)(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100)'),
        ("memory_usage_pct",
         "(1 - node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes) * 100"),
    ]

    # Launch all tool calls concurrently
    tasks = {
        "alerts":     call_mcp_tool("get_active_alerts"),
        "logs":       call_mcp_tool("get_container_logs", {"container": "ai-service", "tail": 60, "since": "10m"}),
        "health":     call_mcp_tool("check_service_health"),
        "deployment": call_mcp_tool("get_deployment_info"),
        "history":    call_mcp_tool("list_recent_incidents", {"limit": 3}),
    }
    # Add one Prometheus task per query
    for label, query in prom_queries:
        tasks[f"prom_{label}"] = call_mcp_tool("query_prometheus", {"query": query, "label": label})

    results = await asyncio.gather(*tasks.values(), return_exceptions=True)
    tool_results = dict(zip(tasks.keys(), results))

    # Assemble rich context
    prometheus_section = "\n\n".join(
        str(tool_results.get(f"prom_{label}", "N/A"))
        for label, _ in prom_queries
    )

    context = {
        # Pass through any caller-supplied values first
        **base_context,
        # Enrich with live MCP data
        "mcp_prometheus_metrics": prometheus_section,
        "mcp_active_alerts":      str(tool_results.get("alerts", "N/A")),
        "mcp_container_logs":     str(tool_results.get("logs", "N/A")),
        "mcp_service_health":     str(tool_results.get("health", "N/A")),
        "mcp_deployment_info":    str(tool_results.get("deployment", "N/A")),
        "mcp_incident_history":   str(tool_results.get("history", "N/A")),
    }

    logger.info("MCP context gathered: %d sections", len(tasks))
    return context


# ─────────────────────────────────────────────────────────────────────────────
# Prompt builder
# ─────────────────────────────────────────────────────────────────────────────

def build_prompt(context: dict) -> str:
    """
    Format the gathered context into a structured LLM prompt.
    Prioritizes MCP-gathered data; falls back to manually provided values.
    """
    # Use MCP data if available, fall back to base context fields
    metrics_text = context.get("mcp_prometheus_metrics") or json.dumps(
        context.get("metrics", {}), indent=2
    )
    logs_text = context.get("mcp_container_logs") or "\n".join(
        context.get("logs", ["(no logs available)"])
    )
    deployment_text = context.get("mcp_deployment_info") or json.dumps(
        context.get("deployment_info", {}), indent=2
    )
    health_text  = context.get("mcp_service_health", "N/A")
    alerts_text  = context.get("mcp_active_alerts", "N/A")
    history_text = context.get("mcp_incident_history", "N/A")
    status_text  = json.dumps(context.get("service_status", {}), indent=2)

    return f"""\
Analyze this production incident and return ONLY the JSON response.

## Live Prometheus Metrics
{metrics_text}

## Active Prometheus Alerts
{alerts_text}

## Container Logs (last 60 lines, last 10 minutes)
{logs_text}

## Service Health Check
{health_text}

## Deployment State
{deployment_text}

## Service Status
{status_text}

## Previous Incident History (for pattern detection)
{history_text}
"""


# ─────────────────────────────────────────────────────────────────────────────
# LLM call
# ─────────────────────────────────────────────────────────────────────────────

def _call_llm(prompt: str) -> dict:
    """Synchronous Gemini call using google-genai SDK v2."""
    if not _LLM_AVAILABLE or _client is None:
        return _stub_response("Gemini SDK unavailable — check GEMINI_API_KEY")

    try:
        response = _client.models.generate_content(
            model="gemini-3.6-flash",
            contents=f"{SYSTEM_PROMPT}\n\n{prompt}",
            config=genai_types.GenerateContentConfig(
                temperature=0.2,
                max_output_tokens=1024,
            ),
        )
        raw = response.text.strip()

        # Strip markdown fences if the model wraps output
        if raw.startswith("```"):
            parts = raw.split("```")
            raw = parts[1].lstrip("json").strip()

        return json.loads(raw)

    except json.JSONDecodeError as exc:
        logger.error("LLM returned non-JSON output: %s", exc)
        return _stub_response(f"LLM returned malformed JSON: {exc}")
    except Exception as exc:
        logger.error("LLM call failed: %s", exc)
        return _stub_response(str(exc))


def _stub_response(reason: str) -> dict:
    return {
        "severity": "unknown",
        "summary": "Incident analysis could not be completed.",
        "probable_cause": reason,
        "evidence": [],
        "recommendations": [
            "Verify GEMINI_API_KEY is set correctly.",
            "Inspect Prometheus metrics manually at localhost:9090.",
            "Check application logs: docker compose logs ai-service",
        ],
    }


# ─────────────────────────────────────────────────────────────────────────────
# Public interface
# ─────────────────────────────────────────────────────────────────────────────

async def analyze_incident(context: dict) -> dict:
    """
    Main entry point called from FastAPI's POST /incident/analyze endpoint.

    Flow:
      1. Use MCP tools to gather live metrics, logs, alerts, deployment info
      2. Build structured LLM prompt from gathered data
      3. Call Gemini for incident analysis
      4. Attach unique ID and timestamp
      5. Return structured IncidentAnalysis dict
    """
    # Step 1: Gather live data via MCP
    rich_context = await gather_context_via_mcp(context)

    # Step 2: Build prompt
    prompt = build_prompt(rich_context)
    logger.info("Calling LLM for incident analysis")

    # Step 3: Call LLM
    analysis = _call_llm(prompt)

    # Step 4: Attach metadata
    analysis["id"] = str(uuid.uuid4())
    analysis["timestamp"] = datetime.now(tz=timezone.utc).isoformat()

    logger.info(
        "Incident analysis complete — id=%s severity=%s",
        analysis["id"],
        analysis.get("severity", "unknown"),
    )
    return analysis


# ─────────────────────────────────────────────────────────────────────────────
# Legacy: direct Prometheus fetch (kept for backwards compat / tests)
# ─────────────────────────────────────────────────────────────────────────────

async def fetch_prometheus_metrics() -> dict:
    """Fetch key metrics directly (no MCP). Used in tests and as fallback."""
    import httpx

    queries: dict[str, str] = {
        "error_rate_pct": '(rate(http_requests_total{status=~"5.."}[5m])/rate(http_requests_total[5m]))*100',
        "latency_p95_seconds": "histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m]))",
        "requests_per_minute": "rate(http_requests_total[5m]) * 60",
        "active_requests": "active_requests",
    }

    results: dict[str, float] = {}
    try:
        async with httpx.AsyncClient(timeout=5.0) as client:
            for key, query in queries.items():
                resp = await client.get(
                    f"{PROMETHEUS_URL}/api/v1/query",
                    params={"query": query},
                )
                data = resp.json()
                result_list = data.get("data", {}).get("result", [])
                if result_list:
                    results[key] = round(float(result_list[0]["value"][1]), 4)
    except Exception as exc:
        logger.warning("Direct Prometheus fetch failed: %s", exc)

    return results
