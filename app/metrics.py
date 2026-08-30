from prometheus_client import Counter, Histogram, Gauge

# ── HTTP metrics ───────────────────────────────────────────────────────────────
# Note: prometheus-fastapi-instrumentator also creates http_* metrics automatically.
# These custom ones let us label and increment them from business logic if needed.

REQUESTS_TOTAL = Counter(
    "http_requests_total_custom",
    "Total number of HTTP requests (custom label set)",
    ["method", "endpoint", "status"],
)

REQUEST_DURATION = Histogram(
    "http_request_duration_seconds_custom",
    "HTTP request duration in seconds (custom)",
    ["method", "endpoint"],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0],
)

# NOTE: prometheus-fastapi-instrumentator registers 'active_requests' itself
# (via inprogress_name). We use a different name here to avoid DuplicateTimeseries.
ACTIVE_REQUESTS = Gauge(
    "active_requests_app",
    "Number of /predict requests currently being processed by the app",
)

# ── AI / inference metrics ─────────────────────────────────────────────────────
INFERENCE_DURATION = Histogram(
    "model_inference_duration_seconds",
    "Time spent waiting for the LLM to respond",
    buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0, 30.0],
)

INFERENCE_ERRORS = Counter(
    "model_inference_errors_total",
    "Total number of LLM inference errors",
    ["error_type"],
)

# ── Incident metrics ───────────────────────────────────────────────────────────
INCIDENT_COUNT = Counter(
    "incident_count_total",
    "Total number of incidents analyzed by the AI agent",
    ["severity"],
)
