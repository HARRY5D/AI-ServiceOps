# AI ServiceOps Platform — Implementation Plan

> **Goal**: Build a production-grade, AI-powered application monitoring and incident analysis system that demonstrates the full DevOps lifecycle: containerization, CI/CD, cloud infrastructure as code, container orchestration, observability, and LLM-powered incident response.

---

## Overview

This project deploys a **FastAPI AI service** as a real production workload, instruments it with Prometheus + Grafana monitoring, deliberately generates incidents (high latency, 5xx errors, container crashes), and uses an **LLM (Gemini/OpenAI)** to analyze those incidents and recommend remediation — giving you a genuine, defensible story at the intersection of AI and DevOps.

---

## 7-Day Execution Schedule

| Day | Deliverable | Status |
|-----|------------|--------|
| 1 | FastAPI app + Prometheus metrics + Docker + Docker Compose + Bash scripts | ⬜ |
| 2 | GitHub Actions CI/CD pipeline | ⬜ |
| 3 | Terraform + AWS infrastructure | ⬜ |
| 4 | Kubernetes manifests + local cluster | ⬜ |
| 5 | Prometheus + Grafana dashboards + alerts | ⬜ |
| 6 | AI incident agent + full integration | ⬜ |
| 7 | Testing + README + architecture diagram + polish | ⬜ |

---

## Phase 1 — Application (Day 1)

### Goal
Build a FastAPI service with real Prometheus metrics and a lightweight AI inference endpoint.

### Files to Create
```
app/
├── main.py            # FastAPI app entrypoint
├── metrics.py         # Prometheus instrumentation
├── incident_agent.py  # LLM incident analysis
└── schemas.py         # Pydantic request/response models
tests/
└── test_main.py       # Basic pytest tests
requirements.txt
```

### Endpoints

| Method | Path | Description |
|--------|------|-------------|
| GET | /health | Liveness probe |
| GET | /metrics | Prometheus scrape endpoint |
| POST | /predict | AI inference (e.g., sentiment, text gen) |
| GET | /incidents | List recent detected incidents |
| POST | /incident/analyze | Trigger LLM analysis |

### Prometheus Metrics to Expose
```
http_requests_total{method, endpoint, status}
http_request_duration_seconds{method, endpoint}
active_requests
model_inference_duration_seconds
incident_count_total
```

### Libraries
```
fastapi
uvicorn
prometheus-client
prometheus-fastapi-instrumentator
google-generativeai
python-dotenv
httpx
pytest
pytest-asyncio
```

### Key Implementation Notes
- Use `prometheus-fastapi-instrumentator` for automatic request metrics.
- The /predict endpoint wraps an existing model API call (Gemini) — do NOT build a new ML model.
- Keep `incident_agent.py` as a clean, testable module that accepts a dict and returns structured JSON.

---

## Phase 2 — Docker (Day 1, continued)

### Files to Create
```
Dockerfile
.dockerignore
```

### Dockerfile Strategy
- Base: `python:3.11-slim`
- WORKDIR `/app`
- Copy `requirements.txt` first (layer caching)
- `pip install --no-cache-dir`
- Add `HEALTHCHECK` using `curl /health`
- CMD: `uvicorn app.main:app --host 0.0.0.0 --port 8000`

### Validation
```bash
docker build -t ai-service:local .
docker run -p 8000:8000 --env-file .env ai-service:local
curl localhost:8000/health
curl localhost:8000/metrics
```

---

## Phase 3 — Docker Compose (Day 1, continued)

### Goal
Stand up the full local environment in one command.

### Files to Create
```
docker-compose.yml
monitoring/
├── prometheus.yml
└── alert_rules.yml
grafana/
└── provisioning/
    ├── datasources/prometheus.yml
    └── dashboards/ai-service.json
```

### Services
```
ai-service   -> localhost:8000
prometheus   -> localhost:9090
grafana      -> localhost:3000
```

### Validation
```bash
docker compose up -d
curl localhost:8000/health
# Visit localhost:9090 (Prometheus) and localhost:3000 (Grafana admin/admin)
```

---

## Phase 4 — Bash Scripts (Day 1–2)

### Files to Create
```
scripts/
├── health_check.sh    # API + container health
├── deploy.sh          # Pull + build + restart + verify
├── cleanup.sh         # Prune images, containers, volumes
└── incident_test.sh   # Simulate failures
```

### health_check.sh Checks
- `docker ps` — container running?
- `curl -f localhost:8000/health` — HTTP 200?
- Response time < 2 seconds?
- Prometheus target up?

### incident_test.sh Simulations
```bash
simulate_high_load()    # 500 concurrent requests
simulate_500_errors()   # POST /predict with bad payload
simulate_oom()          # stress container memory
simulate_crash()        # docker stop ai-service
```

### Script Standards
- `set -euo pipefail` at top of every script
- Colored output (GREEN/RED/YELLOW)
- Proper exit codes (0 = success, 1 = failure)

---

## Phase 5 — GitHub Actions CI/CD (Day 2)

### File to Create
```
.github/workflows/ci-cd.yml
```

### Pipeline Stages
```
push to main/feature
  1. Checkout code
  2. Setup Python 3.11
  3. Install dependencies
  4. Run pytest
  5. Build Docker image
  6. Push to GitHub Container Registry (ghcr.io)
  7. [main only] Deploy + health check
```

### Registry
Use GitHub Container Registry (ghcr.io) — no extra service required.

### Secrets Required
```
GEMINI_API_KEY
GHCR_TOKEN (GitHub PAT with packages:write)
AWS_ACCESS_KEY_ID     (Phase 6)
AWS_SECRET_ACCESS_KEY (Phase 6)
```

### Branch Strategy
- `feature/*` — tests + build only
- `main` — full pipeline including deploy

---

## Phase 6 — Terraform + AWS (Day 3)

### Goal
Provision a minimal, reproducible AWS environment as code.

### Files to Create
```
terraform/
├── main.tf
├── variables.tf
├── outputs.tf
└── terraform.tfvars.example
```

### Resources to Provision

| Resource | Purpose |
|----------|---------|
| aws_vpc | Isolated network |
| aws_subnet (public) | Where EC2 lives |
| aws_internet_gateway | Internet access |
| aws_route_table | Routing |
| aws_security_group | Ports 22, 8000, 9090, 3000 |
| aws_key_pair | SSH access |
| aws_instance (t3.micro) | Host for Docker Compose |

### Why Not EKS?
EKS costs ~$70/month even with no nodes. A single `t3.micro` (free tier eligible) running Docker Compose or k3s demonstrates Terraform equally well.

### Important
- Add `terraform.tfstate` to `.gitignore`
- Use `terraform.tfvars.example` — never commit real values
- Optional: S3 backend for remote state demonstration

---

## Phase 7 — Kubernetes (Day 4)

### Goal
Deploy the containerized service on Kubernetes.

### Local Setup
Use **Minikube** or **Kind** — no AWS cost, equal learning value.

```bash
minikube start --cpus=2 --memory=4096
# or
kind create cluster --name ai-serviceops
```

### Files to Create
```
k8s/
├── namespace.yaml
├── configmap.yaml
├── secret.yaml
├── deployment.yaml
├── service.yaml
└── hpa.yaml
```

### Deployment Spec
```
replicas: 2
resources:
  requests: cpu=100m, memory=128Mi
  limits:   cpu=500m, memory=512Mi
livenessProbe:  GET /health
readinessProbe: GET /health
```

### Key kubectl Commands
```bash
kubectl apply -f k8s/
kubectl get pods -n ai-serviceops
kubectl logs -f deployment/ai-service -n ai-serviceops
kubectl rollout undo deployment/ai-service -n ai-serviceops
```

---

## Phase 8 — Prometheus + Alerts (Day 5)

### Alert Rules to Create

| Alert | Condition |
|-------|-----------|
| HighErrorRate | error rate > 5% for 1m |
| HighLatency | p95 latency > 1s for 2m |
| ServiceDown | up == 0 for 30s |

### Node Exporter
Add `node-exporter` to Docker Compose/k8s for host CPU, memory, disk metrics.

---

## Phase 9 — Grafana Dashboard (Day 5)

### Dashboard Panels

| Panel | Metric |
|-------|--------|
| Request Rate | rate(http_requests_total[5m]) |
| Error Rate % | 5xx/total * 100 |
| P95 Latency | histogram_quantile(0.95, ...) |
| CPU Usage | node_cpu_seconds_total |
| Memory Usage | node_memory_MemAvailable_bytes |
| Active Requests | active_requests |

### Export
- Export as JSON -> `grafana/dashboards/ai-service.json`
- Provision via `grafana/provisioning/` for automatic loading

---

## Phase 10 — AI Incident Agent (Day 6)

### analyze_incident() interface

```python
async def analyze_incident(context: IncidentContext) -> IncidentAnalysis:
    # context: metrics, logs, deployment_info, service_status
    # returns: severity, summary, probable_cause, evidence, recommendations
```

### LLM Prompt Structure
```
You are an expert SRE.
Analyze this production incident:

## Metrics
{metrics_json}

## Logs
{logs_text}

## Deployment
{deployment_json}

Respond ONLY in valid JSON:
{severity, summary, probable_cause, evidence[], recommendations[]}
```

### Safety Constraints
- Agent RECOMMENDS actions only — does NOT auto-execute rollbacks
- Rate-limit /incident/analyze to prevent API cost abuse
- Store results in memory/SQLite for /incidents endpoint

---

## Phase 11 — Testing, Polish & README (Day 7)

### Tests to Write
```
tests/
├── test_main.py             # health, predict, incidents
├── test_metrics.py          # Prometheus counter increments
└── test_incident_agent.py   # mocked LLM response parsing
```

### README Sections
1. Project overview + architecture diagram
2. Quick start (Docker Compose)
3. Kubernetes deployment
4. Terraform AWS setup
5. Simulating incidents
6. CI/CD pipeline explanation
7. AI incident analysis demo (with screenshots)

### Final Checklist
- [ ] `docker compose up -d` -> all 3 services healthy
- [ ] CI/CD passes on push to main
- [ ] `terraform apply` provisions infra without errors
- [ ] `kubectl apply -f k8s/` deploys app
- [ ] Grafana dashboard loads with live data
- [ ] `scripts/incident_test.sh` triggers alerts
- [ ] `/incident/analyze` returns structured LLM response
- [ ] `pytest` passes
- [ ] README complete with screenshots

---

## Open Questions / Decisions

> **AI API**: Will you use Gemini (free tier, recommended) or OpenAI? This affects incident_agent.py and required secrets.

> **Kubernetes Target**: Minikube/Kind locally for Day 4. Optional: deploy to AWS EC2 + k3s once Terraform is done.

> **AWS Account**: Required for Terraform phase. t3.micro is free-tier eligible. If unavailable, Docker Compose can serve as the "production" target.

> **Terraform State**: Local state (simpler) vs S3 backend (more realistic). Local is fine for this scope.

---

## What NOT to Add

To stay on schedule — do NOT add:
- Redis, Kafka, RabbitMQ, PostgreSQL
- ArgoCD, Jenkins, Ansible, Helm
- Istio, service mesh
- AWS EKS, Lambda, SQS
- ElasticSearch / Kibana

These add zero interview value at this stage and will blow your schedule.
