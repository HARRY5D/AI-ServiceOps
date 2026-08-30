"""
tests/test_incident_agent.py
─────────────────────────────
Tests for the MCP-enhanced incident agent.
All LLM calls and MCP calls are mocked — no API key or running services needed.
"""

import pytest
from unittest.mock import patch, AsyncMock, MagicMock

from app.incident_agent import build_prompt, analyze_incident


SAMPLE_CONTEXT = {
    "metrics": {"cpu_percent": 91.2, "memory_percent": 87.4},
    "logs": ["ERROR: MemoryError: cannot allocate", "WARNING: restart #4"],
    "deployment_info": {"image": "v1.4", "replicas": 2},
    "service_status": {"uptime_seconds": 3600},
}

# A sample rich context as would be returned by gather_context_via_mcp
SAMPLE_MCP_CONTEXT = {
    **SAMPLE_CONTEXT,
    "mcp_prometheus_metrics": "[error_rate_pct] PromQL: ...\n  {} → 24.1\n[cpu_usage_pct] PromQL: ...\n  {} → 91.2",
    "mcp_active_alerts": "🔥 FIRING ALERTS: 1 active\n  • HighErrorRate [critical]",
    "mcp_container_logs": "Container logs [ai-service]:\nERROR: MemoryError: cannot allocate 512MB\nWARNING: restart #4",
    "mcp_service_health": "✅ Health check: http://localhost:8000/health\n  HTTP Status: 200\n  Latency: 45ms",
    "mcp_deployment_info": "Docker Compose service state:\n  ai-service  running  healthy  ai-service:v1.4",
    "mcp_incident_history": "No previous incidents recorded.",
}

MOCK_LLM_RESULT = {
    "severity": "critical",
    "summary": "Memory exhaustion causing 500 errors.",
    "probable_cause": "High memory utilization under concurrent load.",
    "evidence": ["Memory: 87%", "Restart count: 4"],
    "recommendations": ["Scale replicas", "Increase memory limit"],
}


# ── build_prompt ───────────────────────────────────────────────────────────────

def test_build_prompt_contains_metrics():
    """build_prompt should embed numeric values from base_context metrics."""
    prompt = build_prompt(SAMPLE_CONTEXT)
    assert "91.2" in prompt   # cpu_percent
    assert "MemoryError" in prompt
    assert "v1.4" in prompt


def test_build_prompt_contains_all_sections():
    """build_prompt should include all expected section headers."""
    prompt = build_prompt(SAMPLE_CONTEXT)
    assert "Live Prometheus Metrics" in prompt
    assert "Active Prometheus Alerts" in prompt
    assert "Container Logs" in prompt
    assert "Service Health Check" in prompt
    assert "Deployment State" in prompt
    assert "Service Status" in prompt


def test_build_prompt_uses_mcp_data_when_available():
    """When mcp_* keys are present, build_prompt should use them preferentially."""
    prompt = build_prompt(SAMPLE_MCP_CONTEXT)
    assert "FIRING ALERTS" in prompt
    assert "error_rate_pct" in prompt
    assert "HighErrorRate" in prompt


# ── analyze_incident ───────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_analyze_incident_returns_required_fields():
    """Full analyze_incident flow with MCP and LLM both mocked."""
    with patch("app.incident_agent.gather_context_via_mcp", new_callable=AsyncMock) as mock_gather:
        mock_gather.return_value = SAMPLE_MCP_CONTEXT
        with patch("app.incident_agent._call_llm", return_value=MOCK_LLM_RESULT):
            result = await analyze_incident(SAMPLE_CONTEXT)

    assert "id" in result
    assert "timestamp" in result
    assert result["severity"] == "critical"
    assert isinstance(result["evidence"], list)
    assert isinstance(result["recommendations"], list)
    # Verify MCP gather was called
    mock_gather.assert_called_once()


@pytest.mark.asyncio
async def test_analyze_incident_has_unique_ids():
    """Each call to analyze_incident should produce a unique ID."""
    def make_stub():
        return {
            "severity": "low", "summary": "test", "probable_cause": "test",
            "evidence": [], "recommendations": [],
        }

    with patch("app.incident_agent.gather_context_via_mcp", new_callable=AsyncMock) as mock_gather:
        mock_gather.return_value = SAMPLE_MCP_CONTEXT
        with patch("app.incident_agent._call_llm", side_effect=lambda _: make_stub()):
            r1 = await analyze_incident(SAMPLE_CONTEXT)
            r2 = await analyze_incident(SAMPLE_CONTEXT)

    assert r1["id"] != r2["id"]


@pytest.mark.asyncio
async def test_analyze_incident_graceful_on_mcp_failure():
    """If MCP fails, the agent should still produce a valid (stub) response."""
    async def failing_gather(ctx):
        # Return base context unchanged — simulates MCP being unavailable
        return ctx

    with patch("app.incident_agent.gather_context_via_mcp", side_effect=failing_gather):
        with patch("app.incident_agent._call_llm", return_value=MOCK_LLM_RESULT):
            result = await analyze_incident(SAMPLE_CONTEXT)

    assert "id" in result
    assert "severity" in result
