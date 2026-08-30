"""
tests/test_main.py
──────────────────
Unit + integration tests for the FastAPI application.
Run with: pytest tests/ -v
"""

import pytest
from unittest.mock import AsyncMock, patch, MagicMock
from httpx import AsyncClient, ASGITransport

from app.main import app


# ── /health ────────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_health_returns_200():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200


@pytest.mark.asyncio
async def test_health_body():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    body = response.json()
    assert body["status"] == "healthy"
    assert "timestamp" in body
    assert "version" in body


# ── /incidents ─────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_incidents_empty_on_startup():
    from app.main import incident_history
    incident_history.clear()
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/incidents")
    assert response.status_code == 200
    body = response.json()
    assert "incidents" in body
    assert "total" in body


# ── /predict ───────────────────────────────────────────────────────────────────

@pytest.mark.asyncio
async def test_predict_stub_when_no_api_key(monkeypatch):
    """When _gemini is None (no API key), endpoint returns stub response."""
    monkeypatch.setattr("app.main._gemini_client", None)
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/predict", json={"text": "Hello"})
    assert response.status_code == 200
    body = response.json()
    assert "prediction" in body
    assert body["model"] == "stub"


@pytest.mark.asyncio
async def test_predict_bad_payload():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.post("/predict", content="NOT JSON", headers={"Content-Type": "application/json"})
    assert response.status_code == 422  # Unprocessable Entity


# ── /incident/analyze ──────────────────────────────────────────────────────────

SAMPLE_CONTEXT = {
    "metrics": {"cpu_percent": 91.2, "memory_percent": 87.4, "error_rate": 0.24},
    "logs": ["ERROR: MemoryError", "WARNING: High latency detected"],
    "deployment_info": {"image": "ai-service:v1.4", "replicas": 2, "restart_count": 4},
    "service_status": {"uptime_seconds": 3600, "healthy_pods": 1, "total_pods": 2},
}

MOCK_ANALYSIS = {
    "id": "test-uuid-1234",
    "timestamp": "2024-01-15T10:00:00+00:00",
    "severity": "high",
    "summary": "High memory usage causing 500 errors after deployment v1.4.",
    "probable_cause": "Memory exhaustion under concurrent load.",
    "evidence": ["Memory at 87%", "HTTP 500 errors at 24%", "Container restart #4"],
    "recommendations": ["Scale replicas to 4", "Increase memory limit", "Rollback v1.4"],
}


@pytest.mark.asyncio
async def test_incident_analyze_returns_structured_response():
    with patch("app.main.incident_agent.analyze_incident", new_callable=AsyncMock) as mock_analyze:
        mock_analyze.return_value = MOCK_ANALYSIS
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            response = await client.post("/incident/analyze", json=SAMPLE_CONTEXT)

    assert response.status_code == 200
    body = response.json()
    assert body["severity"] == "high"
    assert "summary" in body
    assert "recommendations" in body
    assert isinstance(body["recommendations"], list)


@pytest.mark.asyncio
async def test_incident_analyze_stores_in_history():
    from app.main import incident_history
    incident_history.clear()

    with patch("app.main.incident_agent.analyze_incident", new_callable=AsyncMock) as mock_analyze:
        mock_analyze.return_value = MOCK_ANALYSIS
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            await client.post("/incident/analyze", json=SAMPLE_CONTEXT)
            response = await client.get("/incidents")

    body = response.json()
    assert body["total"] == 1
    assert body["incidents"][0]["severity"] == "high"
