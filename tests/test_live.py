"""
tests/test_live.py
──────────────────
Live integration tests against the running Docker stack.

Run AFTER: docker compose up -d --build

Usage:
    python tests/test_live.py              # all tests
    python tests/test_live.py --quick      # skip load test
    python tests/test_live.py --load-only  # only run load test

What it does:
  1. Health check
  2. Metrics endpoint validation
  3. Predict (stub + real if API key set)
  4. Bad payload → 422 error
  5. Incident analysis
  6. Load burst (50 concurrent requests)
  7. Prometheus query validation
  8. Summary report with pass/fail
"""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
import time
from dataclasses import dataclass, field
from typing import Any

import httpx

BASE_URL = "http://localhost:8000"
PROMETHEUS_URL = "http://localhost:9090"
TIMEOUT = 15.0

GREEN  = "\033[92m"
RED    = "\033[91m"
YELLOW = "\033[93m"
BLUE   = "\033[94m"
BOLD   = "\033[1m"
RESET  = "\033[0m"

# ─────────────────────────────────────────────────────────────────────────────

@dataclass
class Result:
    name: str
    passed: bool
    detail: str = ""
    latency_ms: float = 0.0

results: list[Result] = []


def check(name: str, condition: bool, detail: str = "", latency_ms: float = 0.0):
    r = Result(name, condition, detail, latency_ms)
    results.append(r)
    icon = f"{GREEN}✅{RESET}" if condition else f"{RED}❌{RESET}"
    lat  = f"  {YELLOW}({latency_ms:.0f}ms){RESET}" if latency_ms else ""
    print(f"  {icon}  {name}{lat}")
    if detail:
        print(f"      {BLUE}↳ {detail}{RESET}")
    return condition


def section(title: str):
    print(f"\n{BOLD}{'-'*60}{RESET}")
    print(f"{BOLD}  {title}{RESET}")
    print(f"{BOLD}{'-'*60}{RESET}")


# -----------------------------------------------------------------------------
# Individual test functions
# -----------------------------------------------------------------------------

def test_health(client: httpx.Client):
    section("1. Health Check")
    t0 = time.perf_counter()
    resp = client.get(f"{BASE_URL}/health")
    ms = (time.perf_counter() - t0) * 1000

    check("GET /health → 200", resp.status_code == 200, latency_ms=ms)

    body = resp.json()
    check("status = healthy",  body.get("status") == "healthy", str(body))
    check("version present",   "version" in body)
    check("timestamp present", "timestamp" in body)
    check("latency < 200ms",   ms < 200, f"{ms:.1f}ms")


def test_metrics(client: httpx.Client):
    section("2. Prometheus Metrics Endpoint")
    t0 = time.perf_counter()
    resp = client.get(f"{BASE_URL}/metrics")
    ms = (time.perf_counter() - t0) * 1000

    check("GET /metrics → 200", resp.status_code == 200, latency_ms=ms)
    check("Content-Type is text/plain",
          "text/plain" in resp.headers.get("content-type", ""))

    body = resp.text
    for metric in [
        "http_requests_total",
        "http_request_duration_seconds",
        "active_requests",
        "model_inference_duration_seconds",
        "incident_count_total",
    ]:
        check(f"metric '{metric}' present", metric in body)


def test_predict_stub(client: httpx.Client):
    section("3. Predict Endpoint (stub/real)")
    payload = {"text": "What is Kubernetes? Answer in one sentence."}
    t0 = time.perf_counter()
    resp = client.post(f"{BASE_URL}/predict", json=payload, timeout=30.0)
    ms = (time.perf_counter() - t0) * 1000

    check("POST /predict → 200", resp.status_code == 200, latency_ms=ms)
    body = resp.json()
    check("prediction field present",  "prediction" in body, str(body)[:120])
    check("latency_ms field present",  "latency_ms" in body)
    check("model field present",       "model" in body)
    check("prediction non-empty",      bool(body.get("prediction", "")))

    model = body.get("model", "")
    if model == "stub":
        print(f"      {YELLOW}i  Running in stub mode (no GEMINI_API_KEY){RESET}")
    else:
        check("model is gemini-3.6-flash", model == "gemini-3.6-flash", model)


def test_bad_payload(client: httpx.Client):
    section("4. Validation — Bad Payload → 422")
    cases = [
        ("empty body",          {}),
        ("text too short",      {"text": ""}),
        ("wrong field name",    {"prompt": "hello"}),
        ("max_tokens negative", {"text": "hello", "max_tokens": -1}),
    ]
    for name, payload in cases:
        resp = client.post(f"{BASE_URL}/predict", json=payload)
        check(f"422 on {name}", resp.status_code == 422,
              f"got {resp.status_code}")


def test_incidents_empty(client: httpx.Client):
    section("5. Incidents Store — Initial State")
    resp = client.get(f"{BASE_URL}/incidents")
    check("GET /incidents → 200", resp.status_code == 200)
    body = resp.json()
    check("response has 'total' field",     "total" in body)
    check("response has 'incidents' field", "incidents" in body)
    check("incidents is a list",            isinstance(body.get("incidents"), list))


def test_incident_analyze(client: httpx.Client):
    section("6. AI Incident Analysis")
    payload = {
        "metrics": {
            "cpu_percent": 91.2,
            "memory_percent": 87.4,
            "error_rate": 0.24,
            "active_requests": 45,
        },
        "logs": [
            "ERROR: MemoryError: cannot allocate 512MB buffer",
            "WARNING: container restart #4 detected",
            "ERROR: HTTPException status=500 on POST /predict",
            "ERROR: LLM timeout after 30s",
        ],
        "deployment_info": {
            "image": "ai-service:v1.4",
            "replicas": 2,
            "restart_count": 4,
            "last_deploy": "2026-08-30T10:00:00Z",
        },
        "service_status": {
            "uptime_seconds": 1800,
            "healthy_pods": 1,
            "total_pods": 2,
        },
    }

    print(f"      {BLUE}Sending incident context to AI agent...{RESET}")
    t0 = time.perf_counter()
    resp = client.post(
        f"{BASE_URL}/incident/analyze",
        json=payload,
        timeout=60.0,  # MCP + LLM can take up to 30s
    )
    ms = (time.perf_counter() - t0) * 1000

    check("POST /incident/analyze → 200", resp.status_code == 200, latency_ms=ms)

    if resp.status_code != 200:
        print(f"      {RED}Response: {resp.text[:200]}{RESET}")
        return

    body = resp.json()
    check("id present",               "id" in body)
    check("timestamp present",        "timestamp" in body)
    check("severity present",         "severity" in body)
    check("severity is valid value",
          body.get("severity") in {"low", "medium", "high", "critical", "unknown"},
          body.get("severity"))
    check("summary present",          bool(body.get("summary")))
    check("probable_cause present",   bool(body.get("probable_cause")))
    check("evidence is a list",       isinstance(body.get("evidence"), list))
    check("recommendations is list",  isinstance(body.get("recommendations"), list))
    check("at least 1 recommendation",
          len(body.get("recommendations", [])) >= 1)

    print(f"\n      {BOLD}AI Analysis Result:{RESET}")
    print(f"      Severity:  {YELLOW}{body.get('severity', '?').upper()}{RESET}")
    print(f"      Summary:   {body.get('summary', 'N/A')}")
    print(f"      Cause:     {body.get('probable_cause', 'N/A')}")
    recs = body.get("recommendations", [])
    if recs:
        print(f"      Actions:")
        for r in recs[:3]:
            print(f"        → {r}")


def test_incident_stored(client: httpx.Client):
    section("7. Verify Incident Was Stored")
    resp = client.get(f"{BASE_URL}/incidents")
    body = resp.json()
    check("incident count ≥ 1", body.get("total", 0) >= 1,
          f"found {body.get('total', 0)} incidents")
    incidents = body.get("incidents", [])
    if incidents:
        check("first incident has id",       "id" in incidents[0])
        check("first incident has severity", "severity" in incidents[0])


async def test_load_burst(concurrent: int = 30):
    section(f"8. Load Burst — {concurrent} Concurrent /health Requests")

    async def single_request(client: httpx.AsyncClient, idx: int):
        t0 = time.perf_counter()
        try:
            r = await client.get(f"{BASE_URL}/health", timeout=10.0)
            return r.status_code == 200, (time.perf_counter() - t0) * 1000
        except Exception:
            return False, 0.0

    async with httpx.AsyncClient() as client:
        tasks = [single_request(client, i) for i in range(concurrent)]
        t0 = time.perf_counter()
        all_results = await asyncio.gather(*tasks)
        total_ms = (time.perf_counter() - t0) * 1000

    successes = [r for r, _ in all_results if r]
    latencies  = [ms for _, ms in all_results if ms > 0]
    avg_lat    = sum(latencies) / len(latencies) if latencies else 0
    p95_lat    = sorted(latencies)[int(len(latencies) * 0.95)] if latencies else 0

    check(f"all {concurrent} requests succeeded",
          len(successes) == concurrent,
          f"{len(successes)}/{concurrent} succeeded")
    check("avg latency < 500ms", avg_lat < 500, f"avg={avg_lat:.0f}ms")
    check("p95 latency < 1000ms", p95_lat < 1000, f"p95={p95_lat:.0f}ms")
    print(f"      {BLUE}Throughput: {concurrent / (total_ms/1000):.1f} req/s "
          f"| avg={avg_lat:.0f}ms | p95={p95_lat:.0f}ms{RESET}")


async def test_error_spike(count: int = 10):
    section(f"9. Error Spike — {count} Bad Requests (generates 422s in Prometheus)")
    print(f"      {BLUE}Sending malformed payloads to generate error metrics...{RESET}")

    async def bad_request(client: httpx.AsyncClient):
        try:
            r = await client.post(
                f"{BASE_URL}/predict",
                json={"bad": "payload"},
                timeout=5.0,
            )
            return r.status_code == 422
        except Exception:
            return False

    async with httpx.AsyncClient() as client:
        tasks = [bad_request(client) for _ in range(count)]
        res = await asyncio.gather(*tasks)

    check(f"all {count} return 422", all(res), f"{sum(res)}/{count} got 422")
    print(f"      {BLUE}✓ 422 errors now visible in Prometheus at "
          f"http_requests_total{{status='422'}}{RESET}")


def test_prometheus_scraping(client: httpx.Client):
    section("10. Prometheus Is Scraping ai-service")
    try:
        resp = client.get(
            f"{PROMETHEUS_URL}/api/v1/query",
            params={"query": 'up{job="ai-service"}'},
            timeout=10.0,
        )
        data = resp.json()
        results_list = data.get("data", {}).get("result", [])
        up_value = results_list[0]["value"][1] if results_list else "0"
        check("ai-service target is UP in Prometheus", up_value == "1",
              f"up={up_value} (check http://localhost:9090/targets)")
    except Exception as exc:
        check("Prometheus reachable", False, str(exc))

    # Verify our key metrics exist in Prometheus
    for metric, query in [
        ("http_requests_total",            'http_requests_total{handler="/health"}'),
        ("http_request_duration_seconds",  "http_request_duration_highr_seconds_count"),
        ("model_inference_duration",       "model_inference_duration_seconds_count"),
    ]:
        try:
            r = client.get(
                f"{PROMETHEUS_URL}/api/v1/query",
                params={"query": query},
                timeout=5.0,
            )
            has_data = bool(r.json().get("data", {}).get("result"))
            check(f"metric '{metric}' in Prometheus", has_data, query)
        except Exception as exc:
            check(f"metric '{metric}' in Prometheus", False, str(exc))


# ─────────────────────────────────────────────────────────────────────────────
# Summary
# ─────────────────────────────────────────────────────────────────────────────

def print_summary():
    section("SUMMARY")
    passed = [r for r in results if r.passed]
    failed = [r for r in results if not r.passed]

    print(f"  {GREEN}Passed: {len(passed)}{RESET}  |  {RED}Failed: {len(failed)}{RESET}  |  Total: {len(results)}")

    if failed:
        print(f"\n  {RED}{BOLD}Failed checks:{RESET}")
        for r in failed:
            print(f"    {RED}✗{RESET} {r.name}")
            if r.detail:
                print(f"        {r.detail}")

    print()
    if not failed:
        print(f"  {GREEN}{BOLD}🎉 All checks passed! Stack is fully operational.{RESET}")
        print(f"\n  Next steps:")
        print(f"    • Prometheus:  http://localhost:9090/targets")
        print(f"    • Grafana:     http://localhost:3000  (admin/admin)")
        print(f"    • API Docs:    http://localhost:8000/docs")
    else:
        print(f"  {YELLOW}Some checks failed. Check the details above.{RESET}")

    return len(failed) == 0


# ─────────────────────────────────────────────────────────────────────────────
# Main
# ─────────────────────────────────────────────────────────────────────────────

async def run_all(quick: bool = False, load_only: bool = False):
    print(f"\n{BOLD}{'='*60}")
    print("  AI ServiceOps Platform -- Live Integration Tests")
    print(f"{'='*60}{RESET}")
    print(f"  Target: {BLUE}{BASE_URL}{RESET}")
    print(f"  Prom:   {BLUE}{PROMETHEUS_URL}{RESET}")

    # Check stack is reachable first
    try:
        httpx.get(f"{BASE_URL}/health", timeout=5.0)
    except Exception:
        print(f"\n{RED}❌ Cannot reach {BASE_URL}/health{RESET}")
        print(f"   Make sure the stack is running: {BOLD}docker compose up -d{RESET}")
        sys.exit(1)

    with httpx.Client(timeout=TIMEOUT) as client:
        if load_only:
            await test_load_burst(50)
            await test_error_spike(20)
        else:
            test_health(client)
            test_metrics(client)
            test_predict_stub(client)
            test_bad_payload(client)
            test_incidents_empty(client)
            test_incident_analyze(client)
            test_incident_stored(client)
            if not quick:
                await test_load_burst(30)
                await test_error_spike(15)
            test_prometheus_scraping(client)

    ok = print_summary()
    sys.exit(0 if ok else 1)


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Live integration tests for AI ServiceOps")
    parser.add_argument("--quick",     action="store_true", help="Skip load/error spike tests")
    parser.add_argument("--load-only", action="store_true", help="Only run load + error tests")
    args = parser.parse_args()

    asyncio.run(run_all(quick=args.quick, load_only=args.load_only))
