# AI ServiceOps Platform

> An AI-powered production service with full DevOps lifecycle: CI/CD, Docker, Kubernetes, Terraform, Prometheus, Grafana, and LLM-based incident analysis.

---

## Architecture

```
 GitHub Actions (CI/CD)
         │
         ▼
Docker Build → ghcr.io
         │
         ▼
     Kubernetes / EC2 (Terraform)
         │
  ┌──────┴────────────────┐
  ▼                       ▼
FastAPI AI          Prometheus + Grafana
  │                     │
  AI Incident Agent (Gemini)
              │
              ▼
     Structured Incident Analysis
     { severity, cause, recommendations }
```
 
## Tech Stack

| Layer | Technology |
|-------|-----------|
| Application | Python 3.11 + FastAPI |
| AI | Google Gemini API |
| Container | Docker (multi-stage) |
| Compose | Docker Compose |
| CI/CD | GitHub Actions → GHCR |
| Cloud IaC | Terraform (AWS EC2) |
| Orchestration | Kubernetes (Minikube/k3s) |
| Monitoring | Prometheus + Node Exporter |
| Dashboards | Grafana |
| Automation | Bash |

---

## Quick Start (Local — Docker Compose)

### Prerequisites
- Docker Desktop
- Python 3.11+
- A Gemini API key ([get one free](https://makersuite.google.com/app/apikey))

### 1. Clone and configure
```bash
git clone https://github.com/YOUR_USERNAME/ai-serviceops.git
cd ai-serviceops
cp .env.example .env
# Edit .env and set GEMINI_API_KEY=your-key-here
```

### 2. Start the full stack
```bash
docker compose up -d
```

### 3. Verify everything is running
```bash
curl localhost:8000/health
# → {"status": "healthy", ...}

docker compose ps
# All services should show "healthy"
```

### 4. Access services
| Service | URL |
|---------|-----|
| FastAPI docs | http://localhost:8000/docs |
| Prometheus | http://localhost:9090 |
| Grafana | http://localhost:3000 (admin/admin) |

---

## API Endpoints

| Method | Endpoint | Description |
|--------|----------|-------------|
| GET | `/health` | Liveness probe |
| GET | `/metrics` | Prometheus metrics |
| POST | `/predict` | AI text inference |
| GET | `/incidents` | Incident history |
| POST | `/incident/analyze` | Trigger AI analysis |

### Example: Predict
```bash
curl -X POST localhost:8000/predict \
  -H "Content-Type: application/json" \
  -d '{"text": "Explain Kubernetes in one paragraph"}'
```

### Example: Incident Analysis

Instead of raw curl commands, use the included CLI tool for a beautifully formatted incident report.

```bash
# Against local stack
python scripts/incident_cli.py

# Against EC2 server
python scripts/incident_cli.py --host http://<your-ec2-ip>:8000

# Watch mode (auto-refresh every 30s)
python scripts/incident_cli.py --watch
```

**Output:**
```text
════════════════════════════════════════════════════════════════
  AI SERVICEOPS — INCIDENT REPORT
════════════════════════════════════════════════════════════════
  ID         a1b2-c3d4-...
  Analyzed   2026-08-30 12:45:00 UTC
────────────────────────────────────────────────────────────────

  Severity     HIGH

  SUMMARY
  Container memory exceeded limit — OOMKilled

  ROOT CAUSE
  Process exhausted heap; JVM not bounded by -Xmx

  EVIDENCE
  • active_requests: 47
  • OOMKilled in last 5 minutes

  RECOMMENDED ACTIONS
  • [1] Set explicit memory limits in docker-compose.yml
  • [2] Restart container: docker compose restart ai-service
════════════════════════════════════════════════════════════════
```

---

## Simulating Incidents

```bash
# High load
bash scripts/incident_test.sh high_load

# Inject 500 errors
bash scripts/incident_test.sh errors

# Stop + restart container
bash scripts/incident_test.sh crash

# Full scenario + AI analysis
bash scripts/incident_test.sh all
```

After running, check:
- Prometheus alerts: http://localhost:9090/alerts
- Grafana dashboard: http://localhost:3000
- Incident history: `curl localhost:8000/incidents`

---

## Kubernetes Deployment (Minikube)

```bash
# Start cluster
minikube start --cpus=2 --memory=4096

# Update image in k8s/deployment.yaml with your GHCR image
# Update GEMINI_API_KEY in k8s/secret.yaml (base64 encoded)

# Deploy
kubectl apply -f k8s/

# Verify
kubectl get all -n ai-serviceops

# Access
minikube service ai-service -n ai-serviceops --url
```

### Useful kubectl commands
```bash
kubectl logs -f deployment/ai-service -n ai-serviceops
kubectl describe pod -n ai-serviceops
kubectl rollout undo deployment/ai-service -n ai-serviceops
kubectl get hpa -n ai-serviceops
```

---

## Terraform (AWS Infrastructure)

```bash
# Prerequisites: AWS CLI configured, SSH key generated
ssh-keygen -t rsa -b 4096 -f ~/.ssh/ai-serviceops

cd terraform
cp terraform.tfvars.example terraform.tfvars
# Edit terraform.tfvars with your values

terraform init
terraform plan
terraform apply

# Get outputs
terraform output ssh_command
terraform output api_url

# When done, destroy to avoid charges
terraform destroy
```

---

## Running Tests

```bash
pip install -r requirements.txt
pytest tests/ -v
```

Tests mock all LLM calls — no API key required.

---

## GitHub Actions CI/CD

### Required Secrets (Settings → Secrets → Actions)
```
GEMINI_API_KEY      → your Gemini API key
EC2_HOST            → EC2 public IP (from terraform output)
EC2_SSH_KEY         → contents of ~/.ssh/ai-serviceops.pem
```

### Pipeline
- `push to feature/*` → tests + Docker build
- `push to main` → tests → build → push to GHCR → deploy to EC2

---

## Project Structure

```
ai-serviceops/
├── app/
│   ├── main.py               # FastAPI entrypoint
│   ├── metrics.py            # Prometheus metrics
│   ├── incident_agent.py     # LLM incident analysis
│   └── schemas.py            # Pydantic models
├── tests/
│   ├── test_main.py
│   └── test_incident_agent.py
├── scripts/
│   ├── health_check.sh
│   ├── deploy.sh
│   ├── cleanup.sh
│   └── incident_test.sh
├── k8s/
│   ├── namespace.yaml
│   ├── configmap.yaml
│   ├── secret.yaml
│   ├── deployment.yaml
│   ├── service.yaml
│   └── hpa.yaml
├── terraform/
│   ├── main.tf
│   ├── variables.tf
│   └── outputs.tf
├── monitoring/
│   ├── prometheus.yml
│   └── alert_rules.yml
├── grafana/provisioning/
│   ├── datasources/prometheus.yml
│   └── dashboards/dashboard.yml
├── .github/workflows/ci-cd.yml
├── Dockerfile
├── docker-compose.yml
└── requirements.txt
```

---

## Health Check Script

```bash
bash scripts/health_check.sh
```

Checks: container running, HTTP 200, response latency < 2s, Prometheus target up.

---
