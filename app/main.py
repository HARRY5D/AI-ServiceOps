"""
main.py
───────
AI ServiceOps Platform — FastAPI application entry point.

Endpoints:
  GET  /health            → liveness probe
  GET  /metrics           → Prometheus scrape endpoint (auto-exposed by instrumentator)
  POST /predict           → Gemini-powered text inference
  GET  /incidents         → list of stored incident analyses
  POST /incident/analyze  → trigger AI incident analysis
"""

from __future__ import annotations

import logging
import os
import time
from contextlib import asynccontextmanager
from datetime import datetime, timezone
from typing import List

import google.genai as genai
from google.genai import types as genai_types
from dotenv import load_dotenv
from fastapi import FastAPI, HTTPException, Request
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST, REGISTRY
from prometheus_fastapi_instrumentator import Instrumentator

from app import incident_agent
from app.metrics import ACTIVE_REQUESTS, INCIDENT_COUNT, INFERENCE_DURATION, INFERENCE_ERRORS
from app.schemas import IncidentAnalysis, IncidentContext, PredictRequest, PredictResponse

# ── Bootstrap ──────────────────────────────────────────────────────────────────
load_dotenv()

logging.basicConfig(
    level=os.getenv("LOG_LEVEL", "INFO").upper(),
    format="%(asctime)s | %(levelname)-8s | %(name)s | %(message)s",
)
logger = logging.getLogger(__name__)

# ── Gemini client ──────────────────────────────────────────────────────────────
_API_KEY = os.getenv("GEMINI_API_KEY", "")
if _API_KEY:
    _gemini_client = genai.Client(api_key=_API_KEY)
else:
    logger.warning("GEMINI_API_KEY not set — /predict will return a stub response")
    _gemini_client = None

# ── In-memory incident store (last 50 analyses) ────────────────────────────────
incident_history: List[dict] = []
MAX_INCIDENTS = 50


# ── App lifecycle ──────────────────────────────────────────────────────────────
@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("🚀 AI ServiceOps Platform starting up (env=%s)", os.getenv("APP_ENV", "dev"))
    yield
    logger.info("🛑 AI ServiceOps Platform shutting down")


# ── FastAPI app ────────────────────────────────────────────────────────────────
app = FastAPI(
    title="AI ServiceOps Platform",
    description=(
        "AI-powered production service with Prometheus monitoring "
        "and LLM-based incident analysis."
    ),
    version="1.0.0",
    lifespan=lifespan,
)

app.add_middleware(
    CORSMiddleware,
    allow_origins=["*"],
    allow_methods=["*"],
    allow_headers=["*"],
)

# Auto-instrument all endpoints with Prometheus metrics
# Note: should_respect_env_var is intentionally NOT set (default False) so
# metrics are always collected regardless of environment variables.
Instrumentator(
    should_group_status_codes=False,
    should_ignore_untemplated=True,
    should_instrument_requests_inprogress=True,
    inprogress_name="active_requests",
    inprogress_labels=True,
).instrument(app)


# ── Routes ─────────────────────────────────────────────────────────────────────

@app.get("/metrics", include_in_schema=False)
async def metrics():
    """
    Prometheus scrape endpoint.
    Returns all registered metrics in Prometheus text format.
    Using prometheus_client directly is more reliable than the instrumentator's
    built-in expose() — especially in multi-worker or container environments.
    """
    return Response(
        content=generate_latest(REGISTRY),
        media_type=CONTENT_TYPE_LATEST,
    )


@app.get("/health", tags=["ops"], summary="Liveness probe")
async def health():
    """Returns service health status. Used by k8s liveness/readiness probes."""
    return {
        "status": "healthy",
        "timestamp": datetime.now(tz=timezone.utc).isoformat(),
        "version": "1.0.0",
        "env": os.getenv("APP_ENV", "development"),
    }


@app.post("/predict", response_model=PredictResponse, tags=["ai"], summary="AI inference")
async def predict(request: PredictRequest):
    """
    Send a text prompt to Gemini and return the generated response.
    Tracks inference latency and error counts in Prometheus.
    """
    ACTIVE_REQUESTS.inc()
    start = time.perf_counter()

    try:
        if _gemini_client is None:
            # Stub mode when API key is missing (for testing)
            return PredictResponse(
                prediction="[STUB] GEMINI_API_KEY not configured.",
                latency_ms=0.0,
                model="stub",
            )

        with INFERENCE_DURATION.time():
            response = _gemini_client.models.generate_content(
                model="gemini-3.6-flash",
                contents=request.text,
                config=genai_types.GenerateContentConfig(
                    max_output_tokens=request.max_tokens,
                ),
            )

        latency_ms = (time.perf_counter() - start) * 1000
        logger.info("Prediction complete — latency=%.1fms", latency_ms)

        return PredictResponse(
            prediction=response.text,
            latency_ms=round(latency_ms, 2),
            model="gemini-3.6-flash",
        )

    except Exception as exc:
        INFERENCE_ERRORS.labels(error_type=type(exc).__name__).inc()
        logger.error("Prediction failed: %s", exc)
        raise HTTPException(status_code=500, detail=f"Inference error: {exc}") from exc

    finally:
        ACTIVE_REQUESTS.dec()


@app.get("/incidents", tags=["incidents"], summary="List incident analyses")
async def list_incidents():
    """Returns all stored incident analyses (most recent first, max 50)."""
    return {
        "total": len(incident_history),
        "incidents": list(reversed(incident_history)),
    }


@app.post("/incident/analyze", tags=["incidents"], summary="Trigger AI incident analysis")
async def analyze_incident(context: IncidentContext):
    """
    Accepts a dict of metrics, logs, deployment info, and service status.
    Calls the LLM-powered incident agent and returns a structured analysis.

    The agent RECOMMENDS actions only — it does NOT auto-execute any changes.
    """
    logger.info("Incident analysis requested")
    result = await incident_agent.analyze_incident(context.model_dump())

    # Store in history
    incident_history.append(result)
    if len(incident_history) > MAX_INCIDENTS:
        incident_history.pop(0)

    # Track severity distribution in Prometheus
    INCIDENT_COUNT.labels(severity=result.get("severity", "unknown")).inc()

    logger.info(
        "Incident stored — id=%s severity=%s",
        result.get("id"),
        result.get("severity"),
    )
    return result


# ── Global error handler ───────────────────────────────────────────────────────
@app.exception_handler(Exception)
async def global_exception_handler(request: Request, exc: Exception):
    logger.error("Unhandled exception on %s: %s", request.url, exc)
    return JSONResponse(
        status_code=500,
        content={"detail": "Internal server error", "type": type(exc).__name__},
    )
