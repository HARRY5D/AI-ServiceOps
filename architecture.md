# AI ServiceOps Platform — Architecture

## System Overview

The AI ServiceOps Platform is a full-lifecycle DevOps demonstration project. It deploys a FastAPI-based AI inference service as a production workload, monitors it with Prometheus and Grafana, simulates real incidents, and uses an LLM to analyze failures and recommend remediation.

---

## High-Level Architecture

```
                        Developer Workstation
                               │
                         git push
                               │
                               ▼
                    ┌─────────────────────┐
                    │    GitHub / GitHub   │
                    │    Actions CI/CD     │
                    │                     │
                    │  1. Checkout         │
                    │  2. Python tests     │
                    │  3. Docker build     │
                    │  4. Push → ghcr.io  │
                    │  5. Deploy           │
                    │  6. Health check     │
                    └──────────┬──────────┘
                               │
                   ┌───────────┴───────────┐
                   │                       │
                   ▼                       ▼
          Terraform (IaC)         GitHub Container
          AWS Infrastructure        Registry
                   │              (ghcr.io image)
          ┌────────┴────────┐
          │  AWS VPC        │
          │  Subnet         │
          │  Security Group │
          │  EC2 Instance   │
          └────────┬────────┘
                   │
                   ▼
          ┌─────────────────────────────────────────┐
          │           Kubernetes Cluster             │
          │          (Minikube / k3s on EC2)         │
          │                                          │
          │   Namespace: ai-serviceops               │
          │                                          │
          │   ┌──────────────────────────────────┐   │
          │   │  Deployment: ai-service (2 pods) │   │
          │   │                                  │   │
          │   │  Pod 1        Pod 2              │   │
          │   │  ┌────────┐  ┌────────┐          │   │
          │   │  │FastAPI │  │FastAPI │          │   │
          │   │  │ :8000  │  │ :8000  │          │   │
          │   │  └────────┘  └────────┘          │   │
          │   └──────────────────────────────────┘   │
          │              │                            │
          │   ┌──────────▼──────────┐               │
          │   │   Service (NodePort) │               │
          │   └─────────────────────┘               │
          └─────────────────────────────────────────┘
                   │
       ┌───────────┴────────────┐
       │                        │
       ▼                        ▼
  FastAPI AI Service      Monitoring Stack
  localhost:8000          
       │                  ┌─────────────────┐
       │    /metrics ───► │   Prometheus    │
       │                  │   :9090         │
       │                  └────────┬────────┘
       │                           │
       │                           ▼ (scrape)
       │                  ┌─────────────────┐
       │                  │     Grafana     │
       │                  │     :3000       │
       │                  │   Dashboard     │
       │                  └─────────────────┘
       │
       ▼
  AI Incident Agent
       │
       ├── reads /metrics (Prometheus API)
       ├── reads container logs
       ├── reads deployment info
       └── calls LLM (Gemini API)
            │
            ▼
       Structured Incident Report:
       { severity, summary,
         probable_cause, evidence[],
         recommendations[] }
```

---

## Component Architecture

### 1. FastAPI Application (`app/`)

```
app/
├── main.py
│     ├── GET  /health
│     ├── GET  /metrics        (Prometheus endpoint)
│     ├── POST /predict        (AI inference)
│     ├── GET  /incidents      (incident history)
│     └── POST /incident/analyze (trigger LLM analysis)
│
├── metrics.py
│     ├── http_requests_total (Counter)
│     ├── http_request_duration_seconds (Histogram)
│     ├── active_requests (Gauge)
│     ├── model_inference_duration_seconds (Histogram)
│     └── incident_count_total (Counter)
│
├── incident_agent.py
│     ├── gather_context()    → collects metrics + logs
│     ├── build_prompt()      → formats LLM input
│     ├── call_llm()          → Gemini API call
│     └── analyze_incident()  → public interface
│
└── schemas.py
      ├── PredictRequest / PredictResponse
      ├── IncidentContext
      └── IncidentAnalysis
```

### 2. Docker Layer

```
Dockerfile
  └── FROM python:3.11-slim
      ├── COPY requirements.txt
      ├── RUN pip install
      ├── COPY app/
      ├── EXPOSE 8000
      ├── HEALTHCHECK curl /health
      └── CMD uvicorn app.main:app

.dockerignore
  ├── __pycache__/
  ├── .env
  ├── *.pyc
  └── .git/
```

### 3. Docker Compose (Local Stack)

```
docker-compose.yml
│
├── ai-service        (build from Dockerfile, :8000)
│     └── depends_on: [prometheus]
│
├── prometheus        (prom/prometheus:latest, :9090)
│     └── volumes: monitoring/prometheus.yml
│
├── grafana           (grafana/grafana:latest, :3000)
│     └── volumes: grafana/provisioning/
│
└── node-exporter     (prom/node-exporter, :9100)
      └── host metrics (CPU, memory, disk)
```

### 4. Monitoring Stack

```
monitoring/
├── prometheus.yml
│     ├── scrape_interval: 15s
│     ├── job: ai-service     → ai-service:8000/metrics
│     ├── job: node-exporter  → node-exporter:9100/metrics
│     └── rule_files: [alert_rules.yml]
│
└── alert_rules.yml
      ├── HighErrorRate   (5xx > 5% for 1m)   → critical
      ├── HighLatency     (p95 > 1s for 2m)   → warning
      └── ServiceDown     (up==0 for 30s)      → critical

grafana/
└── provisioning/
    ├── datasources/
    │     └── prometheus.yml   (auto-wire Prometheus)
    └── dashboards/
          └── ai-service.json  (exported dashboard)
```

### 5. Bash Scripts

```
scripts/
├── health_check.sh
│     ├── check container running
│     ├── check HTTP 200 on /health
│     ├── check response time < 2s
│     └── check Prometheus target up
│
├── deploy.sh
│     ├── git pull
│     ├── docker build
│     ├── docker compose up -d --build
│     └── call health_check.sh
│
├── cleanup.sh
│     ├── docker system prune -f
│     ├── docker volume prune -f
│     └── remove old images
│
└── incident_test.sh
      ├── simulate_high_load()      (ab / hey tool)
      ├── simulate_500_errors()     (bad payloads)
      ├── simulate_oom()            (memory stress)
      └── simulate_crash()          (docker stop)
```

### 6. GitHub Actions CI/CD

```
.github/workflows/ci-cd.yml
│
├── Trigger: push to main, PR to main
│
├── Jobs:
│     ├── test
│     │     ├── setup Python 3.11
│     │     ├── pip install -r requirements.txt
│     │     └── pytest tests/ -v
│     │
│     └── build-and-deploy (needs: test, branch: main)
│           ├── docker build -t ghcr.io/.../ai-service:$SHA
│           ├── docker push
│           └── SSH to EC2 / kubectl rollout
│
└── Secrets:
      ├── GEMINI_API_KEY
      ├── GHCR_TOKEN
      ├── AWS_ACCESS_KEY_ID
      └── AWS_SECRET_ACCESS_KEY
```

### 7. Terraform (AWS Infrastructure)

```
terraform/
├── main.tf
│     ├── provider "aws" (us-east-1)
│     ├── aws_vpc
│     ├── aws_subnet (public)
│     ├── aws_internet_gateway
│     ├── aws_route_table + association
│     ├── aws_security_group
│     │     └── ingress: 22, 8000, 9090, 3000
│     ├── aws_key_pair
│     └── aws_instance (t3.micro, Amazon Linux 2)
│           └── user_data: install Docker, clone repo
│
├── variables.tf
│     ├── aws_region (default: us-east-1)
│     ├── instance_type (default: t3.micro)
│     └── key_name
│
└── outputs.tf
      ├── instance_public_ip
      └── instance_public_dns
```

### 8. Kubernetes

```
k8s/
├── namespace.yaml
│     └── name: ai-serviceops
│
├── configmap.yaml
│     ├── APP_ENV=production
│     └── LOG_LEVEL=info
│
├── secret.yaml
│     └── GEMINI_API_KEY (base64)
│
├── deployment.yaml
│     ├── image: ghcr.io/.../ai-service:latest
│     ├── replicas: 2
│     ├── resources: req cpu=100m mem=128Mi, limit cpu=500m mem=512Mi
│     ├── livenessProbe:  GET /health
│     ├── readinessProbe: GET /health
│     └── envFrom: configmap + secret
│
├── service.yaml
│     ├── type: NodePort
│     └── port: 8000 → nodePort: 30800
│
└── hpa.yaml
      ├── minReplicas: 2
      ├── maxReplicas: 5
      └── targetCPUUtilizationPercentage: 70
```

### 9. AI Incident Agent

```
Incident Analysis Flow:

POST /incident/analyze
        │
        ▼
gather_context()
  ├── query Prometheus API for last 5m metrics
  ├── read container/pod logs (last 50 lines)
  ├── get deployment info (image, replicas, restart count)
  └── get service uptime
        │
        ▼
build_prompt()
  └── format metrics + logs + deployment → LLM prompt
        │
        ▼
call_llm() → Gemini API
  └── response: JSON with severity/summary/cause/evidence/recommendations
        │
        ▼
IncidentAnalysis (Pydantic model)
  └── stored in memory → accessible via GET /incidents
```

---

## Data Flow: Normal Operation

```
Client
  │
  │ POST /predict {"text": "Hello world"}
  ▼
FastAPI (ai-service:8000)
  │
  ├── increment active_requests gauge
  ├── start timer for http_request_duration_seconds
  │
  ├── call Gemini API (text generation)
  │
  ├── record inference duration
  ├── increment http_requests_total{status=200}
  └── return {"prediction": "...", "latency_ms": 42}
  
  Meanwhile:
  
Prometheus (every 15s)
  │
  │ GET ai-service:8000/metrics
  ▼
  store time-series data
  
Grafana (every 30s)
  │
  │ query Prometheus
  ▼
  render dashboard panels
```

## Data Flow: Incident Scenario

```
incident_test.sh
  │
  │ simulate_high_load() — 500 requests/s
  ▼
ai-service CPU spikes → Prometheus records
  │
  │ error_rate > 5% for 1m
  ▼
Prometheus alert fires → HighErrorRate FIRING
  │
  ▼
Developer triggers:
POST /incident/analyze
  │
  ▼
Agent queries Prometheus API:
  CPU=91%, Memory=87%, error_rate=24%, latency_p95=2.3s
  │
  ▼
Agent reads container logs:
  "MemoryError: cannot allocate ...", "Connection timeout ..."
  │
  ▼
LLM Prompt → Gemini API
  │
  ▼
LLM Response:
{
  "severity": "critical",
  "summary": "API error rate spiked after load increase",
  "probable_cause": "Memory exhaustion under concurrent request load",
  "evidence": [
    "Memory at 87% (threshold: 80%)",
    "HTTP 500 errors at 24%",
    "Container restart count: 4",
    "MemoryError in logs at 10:32 UTC"
  ],
  "recommendations": [
    "Scale deployment: kubectl scale deployment ai-service --replicas=4",
    "Increase memory limit in k8s/deployment.yaml",
    "Implement request queuing to prevent burst overload",
    "Consider rollback if error began after recent deployment"
  ]
}
```

---

## Repository Structure

```
ai-serviceops/
│
├── app/
│   ├── __init__.py
│   ├── main.py               # FastAPI entrypoint
│   ├── metrics.py            # Prometheus instrumentation
│   ├── incident_agent.py     # LLM incident analysis
│   └── schemas.py            # Pydantic models
│
├── tests/
│   ├── test_main.py
│   ├── test_metrics.py
│   └── test_incident_agent.py
│
├── scripts/
│   ├── health_check.sh
│   ├── deploy.sh
│   ├── cleanup.sh
│   └── incident_test.sh
│
├── k8s/
│   ├── namespace.yaml
│   ├── configmap.yaml
│   ├── secret.yaml
│   ├── deployment.yaml
│   ├── service.yaml
│   └── hpa.yaml
│
├── terraform/
│   ├── main.tf
│   ├── variables.tf
│   ├── outputs.tf
│   └── terraform.tfvars.example
│
├── monitoring/
│   ├── prometheus.yml
│   └── alert_rules.yml
│
├── grafana/
│   └── provisioning/
│       ├── datasources/
│       │   └── prometheus.yml
│       └── dashboards/
│           └── ai-service.json
│
├── .github/
│   └── workflows/
│       └── ci-cd.yml
│
├── Dockerfile
├── .dockerignore
├── docker-compose.yml
├── requirements.txt
├── .env.example
├── .gitignore
├── architecture.md           ← this file
├── implementation_plan.md
├── instructions.md
└── README.md
```

---

## Technology Stack Summary

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Application | Python 3.11 + FastAPI | AI service API |
| AI | Google Gemini API | Inference + incident analysis |
| Metrics | prometheus-fastapi-instrumentator | Auto HTTP metrics |
| Container | Docker | Package + run |
| Local stack | Docker Compose | Multi-service local dev |
| CI/CD | GitHub Actions | Automated test/build/deploy |
| Registry | GitHub Container Registry | Docker image storage |
| Cloud IaC | Terraform | AWS resource provisioning |
| Cloud | AWS EC2 (t3.micro) | Production host |
| Orchestration | Kubernetes (Minikube/k3s) | Container management |
| Monitoring | Prometheus | Metrics collection + alerting |
| Dashboards | Grafana | Visualization |
| Automation | Bash | Scripts + incident simulation |
| Version Control | Git / GitHub | Source + CI trigger |
