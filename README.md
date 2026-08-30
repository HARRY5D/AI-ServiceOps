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
  ┌────┴────────────────┐
  ▼                     ▼
FastAPI AI          Prometheus + Grafana
  │                     │
  └──── AI Incident Agent (Gemini)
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
```bash
curl -X POST localhost:8000/incident/analyze \
  -H "Content-Type: application/json" \
  -d '{
    "metrics": {"cpu_percent": 91, "memory_percent": 87, "error_rate_pct": 24},
    "logs": ["ERROR: MemoryError", "WARNING: container restart #4"],
    "deployment_info": {"image": "v1.4", "replicas": 2, "restart_count": 4},
    "service_status": {"uptime_seconds": 1800, "healthy_pods": 1, "total_pods": 2}
  }'
```

Response:
```json
{
  "severity": "critical",
  "summary": "Memory exhaustion after deployment v1.4 causing 24% HTTP 500 error rate.",
  "probable_cause": "Application container exceeding memory limits under concurrent load.",
  "evidence": ["Memory at 87%", "Container restart count: 4", "HTTP 500 at 24%"],
  "recommendations": [
    "Scale deployment: kubectl scale deployment ai-service --replicas=4",
    "Increase memory limit in k8s/deployment.yaml from 512Mi to 1Gi",
    "Consider rollback: kubectl rollout undo deployment/ai-service"
  ]
}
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

## Resume Bullets

> **AI ServiceOps Platform** | Python, FastAPI, Docker, AWS, Kubernetes, Terraform, GitHub Actions, Prometheus, Grafana

- Built and containerized a FastAPI-based AI service and implemented CI/CD with GitHub Actions for automated testing, Docker image builds, and deployment to AWS EC2.
- Provisioned AWS infrastructure using Terraform (VPC, EC2, security groups) and deployed the service on Kubernetes with health checks, resource limits, HPA, and rolling update strategy.
- Implemented Prometheus and Grafana monitoring for application latency, request volume, error rates, resource utilization, and container health with automated alerting.
- Developed a Gemini-powered incident analysis agent that aggregates service metrics and logs to identify root causes and recommend remediation — demonstrated via a live incident simulation pipeline.
