# AI ServiceOps Platform — Step-by-Step Instructions

> These are concrete, copy-paste-ready instructions for building the project from scratch. Follow them in order. Each phase builds on the previous one.

---

## Prerequisites (Do These First)

### Required Installations
```powershell
# 1. Python 3.11+
python --version    # must be 3.11+

# 2. Docker Desktop
docker --version
docker compose version

# 3. Git
git --version

# 4. Terraform
winget install HashiCorp.Terraform
terraform --version

# 5. kubectl
winget install Kubernetes.kubectl
kubectl version --client

# 6. Minikube (for local k8s)
winget install Kubernetes.minikube
minikube version

# 7. AWS CLI (for Terraform)
winget install Amazon.AWSCLI
aws --version
aws configure    # enter Access Key, Secret, region=us-east-1, format=json
```

### Repository Setup
```bash
# 1. Create the repo on GitHub (name: ai-serviceops)
# 2. Clone locally
git clone https://github.com/YOUR_USERNAME/ai-serviceops.git
cd ai-serviceops

# 3. Create project structure
mkdir -p app tests scripts k8s terraform monitoring grafana/provisioning/datasources grafana/provisioning/dashboards .github/workflows
```

### Environment File
Create `.env` (DO NOT commit this):
```bash
GEMINI_API_KEY=your-gemini-api-key-here
APP_ENV=development
LOG_LEVEL=info
```

Create `.env.example` (commit this):
```bash
GEMINI_API_KEY=your-gemini-api-key-here
APP_ENV=development
LOG_LEVEL=info
```

---

## Day 1: Application + Docker + Compose + Bash

### Step 1.1 — Create requirements.txt
```
fastapi==0.111.0
uvicorn[standard]==0.30.1
prometheus-client==0.20.0
prometheus-fastapi-instrumentator==7.0.0
google-generativeai==0.7.2
python-dotenv==1.0.1
httpx==0.27.0
pydantic==2.7.1
pytest==8.2.2
pytest-asyncio==0.23.7
httpx==0.27.0
```

### Step 1.2 — Create app/schemas.py
```python
from pydantic import BaseModel
from typing import List, Optional
from datetime import datetime

class PredictRequest(BaseModel):
    text: str
    max_tokens: Optional[int] = 256

class PredictResponse(BaseModel):
    prediction: str
    latency_ms: float
    model: str

class IncidentContext(BaseModel):
    metrics: dict
    logs: List[str]
    deployment_info: dict
    service_status: dict

class IncidentAnalysis(BaseModel):
    id: str
    timestamp: datetime
    severity: str           # low | medium | high | critical
    summary: str
    probable_cause: str
    evidence: List[str]
    recommendations: List[str]
```

### Step 1.3 — Create app/metrics.py
```python
from prometheus_client import Counter, Histogram, Gauge

# HTTP metrics (also auto-created by instrumentator, but define these for custom use)
REQUESTS_TOTAL = Counter(
    'http_requests_total',
    'Total HTTP requests',
    ['method', 'endpoint', 'status']
)

REQUEST_DURATION = Histogram(
    'http_request_duration_seconds',
    'HTTP request duration in seconds',
    ['method', 'endpoint'],
    buckets=[0.01, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0]
)

ACTIVE_REQUESTS = Gauge(
    'active_requests',
    'Number of active requests being processed'
)

INFERENCE_DURATION = Histogram(
    'model_inference_duration_seconds',
    'LLM inference duration in seconds',
    buckets=[0.1, 0.5, 1.0, 2.0, 5.0, 10.0]
)

INCIDENT_COUNT = Counter(
    'incident_count_total',
    'Total incidents analyzed',
    ['severity']
)
```

### Step 1.4 — Create app/incident_agent.py
```python
import os
import json
import uuid
import logging
from datetime import datetime
from dotenv import load_dotenv
import google.generativeai as genai

load_dotenv()
logger = logging.getLogger(__name__)

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
model = genai.GenerativeModel("gemini-1.5-flash")

SYSTEM_PROMPT = """You are an expert Site Reliability Engineer (SRE).
Analyze production incidents and respond ONLY with valid JSON in this exact schema:
{
  "severity": "low|medium|high|critical",
  "summary": "one sentence incident summary",
  "probable_cause": "most likely root cause",
  "evidence": ["evidence item 1", "evidence item 2"],
  "recommendations": ["action 1", "action 2", "action 3"]
}
Do not include any text outside the JSON object."""

def build_prompt(context: dict) -> str:
    return f"""Analyze this production incident:

## Current Metrics
{json.dumps(context.get('metrics', {}), indent=2)}

## Recent Logs (last 50 lines)
{chr(10).join(context.get('logs', []))}

## Deployment Info
{json.dumps(context.get('deployment_info', {}), indent=2)}

## Service Status
{json.dumps(context.get('service_status', {}), indent=2)}

Provide your analysis as JSON only."""

async def analyze_incident(context: dict) -> dict:
    prompt = build_prompt(context)
    try:
        response = model.generate_content(
            f"{SYSTEM_PROMPT}\n\n{prompt}",
            generation_config=genai.types.GenerationConfig(
                temperature=0.2,
                max_output_tokens=1024,
            )
        )
        text = response.text.strip()
        # strip markdown code fences if present
        if text.startswith("```"):
            text = text.split("```")[1]
            if text.startswith("json"):
                text = text[4:]
        analysis = json.loads(text)
        analysis["id"] = str(uuid.uuid4())
        analysis["timestamp"] = datetime.utcnow().isoformat()
        return analysis
    except Exception as e:
        logger.error(f"Incident analysis failed: {e}")
        return {
            "id": str(uuid.uuid4()),
            "timestamp": datetime.utcnow().isoformat(),
            "severity": "unknown",
            "summary": "Analysis failed",
            "probable_cause": str(e),
            "evidence": [],
            "recommendations": ["Check GEMINI_API_KEY", "Review logs"]
        }
```

### Step 1.5 — Create app/main.py
```python
import os
import time
import logging
from datetime import datetime
from typing import List
from contextlib import asynccontextmanager

from fastapi import FastAPI, HTTPException
from fastapi.responses import JSONResponse
from prometheus_fastapi_instrumentator import Instrumentator
from prometheus_client import generate_latest, CONTENT_TYPE_LATEST
from starlette.responses import Response
import google.generativeai as genai
from dotenv import load_dotenv

from app.schemas import PredictRequest, PredictResponse, IncidentContext, IncidentAnalysis
from app.metrics import ACTIVE_REQUESTS, INFERENCE_DURATION, INCIDENT_COUNT
from app import incident_agent

load_dotenv()
logging.basicConfig(level=os.getenv("LOG_LEVEL", "info").upper())
logger = logging.getLogger(__name__)

# In-memory incident store
incident_history: List[dict] = []

genai.configure(api_key=os.getenv("GEMINI_API_KEY"))
gemini = genai.GenerativeModel("gemini-1.5-flash")

@asynccontextmanager
async def lifespan(app: FastAPI):
    logger.info("AI ServiceOps Platform starting up")
    yield
    logger.info("Shutting down")

app = FastAPI(
    title="AI ServiceOps Platform",
    description="AI-powered service with production monitoring and incident analysis",
    version="1.0.0",
    lifespan=lifespan
)

# Auto-instrument all endpoints
Instrumentator().instrument(app).expose(app, endpoint="/metrics")

@app.get("/health")
async def health():
    return {"status": "healthy", "timestamp": datetime.utcnow().isoformat()}

@app.post("/predict", response_model=PredictResponse)
async def predict(request: PredictRequest):
    ACTIVE_REQUESTS.inc()
    start = time.time()
    try:
        with INFERENCE_DURATION.time():
            response = gemini.generate_content(
                request.text,
                generation_config=genai.types.GenerationConfig(
                    max_output_tokens=request.max_tokens
                )
            )
        latency = (time.time() - start) * 1000
        return PredictResponse(
            prediction=response.text,
            latency_ms=round(latency, 2),
            model="gemini-1.5-flash"
        )
    except Exception as e:
        logger.error(f"Prediction failed: {e}")
        raise HTTPException(status_code=500, detail=str(e))
    finally:
        ACTIVE_REQUESTS.dec()

@app.get("/incidents")
async def get_incidents():
    return {"incidents": incident_history, "total": len(incident_history)}

@app.post("/incident/analyze")
async def analyze(context: IncidentContext):
    logger.info("Starting incident analysis")
    result = await incident_agent.analyze_incident(context.model_dump())
    incident_history.append(result)
    # Keep last 50
    if len(incident_history) > 50:
        incident_history.pop(0)
    INCIDENT_COUNT.labels(severity=result.get("severity", "unknown")).inc()
    return result
```

### Step 1.6 — Create Dockerfile
```dockerfile
FROM python:3.11-slim

WORKDIR /app

# Install curl for HEALTHCHECK
RUN apt-get update && apt-get install -y curl && rm -rf /var/lib/apt/lists/*

COPY requirements.txt .
RUN pip install --no-cache-dir -r requirements.txt

COPY app/ ./app/

EXPOSE 8000

HEALTHCHECK --interval=30s --timeout=10s --start-period=10s --retries=3 \
    CMD curl -f http://localhost:8000/health || exit 1

CMD ["uvicorn", "app.main:app", "--host", "0.0.0.0", "--port", "8000", "--workers", "2"]
```

### Step 1.7 — Create .dockerignore
```
__pycache__/
*.pyc
*.pyo
.env
.git/
.gitignore
*.md
tests/
.pytest_cache/
terraform/
k8s/
scripts/
```

### Step 1.8 — Create docker-compose.yml
```yaml
version: "3.9"

services:
  ai-service:
    build: .
    ports:
      - "8000:8000"
    env_file:
      - .env
    environment:
      - APP_ENV=development
    depends_on:
      - prometheus
    restart: unless-stopped
    networks:
      - monitoring

  prometheus:
    image: prom/prometheus:v2.52.0
    ports:
      - "9090:9090"
    volumes:
      - ./monitoring/prometheus.yml:/etc/prometheus/prometheus.yml
      - ./monitoring/alert_rules.yml:/etc/prometheus/alert_rules.yml
      - prometheus_data:/prometheus
    command:
      - '--config.file=/etc/prometheus/prometheus.yml'
      - '--storage.tsdb.path=/prometheus'
      - '--web.enable-lifecycle'
    restart: unless-stopped
    networks:
      - monitoring

  grafana:
    image: grafana/grafana:10.4.3
    ports:
      - "3000:3000"
    environment:
      - GF_SECURITY_ADMIN_PASSWORD=admin
      - GF_USERS_ALLOW_SIGN_UP=false
    volumes:
      - ./grafana/provisioning:/etc/grafana/provisioning
      - grafana_data:/var/lib/grafana
    depends_on:
      - prometheus
    restart: unless-stopped
    networks:
      - monitoring

  node-exporter:
    image: prom/node-exporter:v1.8.1
    ports:
      - "9100:9100"
    volumes:
      - /proc:/host/proc:ro
      - /sys:/host/sys:ro
      - /:/rootfs:ro
    command:
      - '--path.procfs=/host/proc'
      - '--path.sysfs=/host/sys'
      - '--collector.filesystem.mount-points-exclude=^/(sys|proc|dev|host|etc)($|/)'
    restart: unless-stopped
    networks:
      - monitoring

volumes:
  prometheus_data:
  grafana_data:

networks:
  monitoring:
    driver: bridge
```

### Step 1.9 — Create monitoring/prometheus.yml
```yaml
global:
  scrape_interval: 15s
  evaluation_interval: 15s

rule_files:
  - "alert_rules.yml"

scrape_configs:
  - job_name: 'ai-service'
    static_configs:
      - targets: ['ai-service:8000']
    metrics_path: '/metrics'

  - job_name: 'node-exporter'
    static_configs:
      - targets: ['node-exporter:9100']

  - job_name: 'prometheus'
    static_configs:
      - targets: ['localhost:9090']
```

### Step 1.10 — Create monitoring/alert_rules.yml
```yaml
groups:
  - name: ai-service-alerts
    rules:
      - alert: HighErrorRate
        expr: |
          (
            rate(http_requests_total{status=~"5.."}[5m])
            /
            rate(http_requests_total[5m])
          ) > 0.05
        for: 1m
        labels:
          severity: critical
        annotations:
          summary: "High error rate detected"
          description: "Error rate is {{ $value | humanizePercentage }}"

      - alert: HighLatency
        expr: |
          histogram_quantile(0.95,
            rate(http_request_duration_seconds_bucket[5m])
          ) > 1.0
        for: 2m
        labels:
          severity: warning
        annotations:
          summary: "High latency detected"
          description: "P95 latency is {{ $value }}s"

      - alert: ServiceDown
        expr: up{job="ai-service"} == 0
        for: 30s
        labels:
          severity: critical
        annotations:
          summary: "AI service is down"
```

### Step 1.11 — Create grafana/provisioning/datasources/prometheus.yml
```yaml
apiVersion: 1
datasources:
  - name: Prometheus
    type: prometheus
    access: proxy
    url: http://prometheus:9090
    isDefault: true
    editable: false
```

### Step 1.12 — Create Bash Scripts

**scripts/health_check.sh**:
```bash
#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; NC='\033[0m'
SERVICE_URL="${SERVICE_URL:-http://localhost:8000}"
MAX_LATENCY_MS=2000

pass() { echo -e "${GREEN}[PASS]${NC} $1"; }
fail() { echo -e "${RED}[FAIL]${NC} $1"; exit 1; }
warn() { echo -e "${YELLOW}[WARN]${NC} $1"; }

echo "=== Health Check: $SERVICE_URL ==="

# 1. Check container running
if docker ps --format '{{.Names}}' | grep -q "ai-service"; then
    pass "Container is running"
else
    warn "Docker container not detected (may be running in k8s)"
fi

# 2. Check HTTP response
HTTP_CODE=$(curl -s -o /dev/null -w "%{http_code}" "${SERVICE_URL}/health" || echo "000")
if [ "$HTTP_CODE" = "200" ]; then
    pass "HTTP 200 on /health"
else
    fail "Expected 200, got $HTTP_CODE on /health"
fi

# 3. Check latency
LATENCY_MS=$(curl -s -o /dev/null -w "%{time_total}" "${SERVICE_URL}/health" | awk '{print $1*1000}')
LATENCY_INT=${LATENCY_MS%.*}
if [ "$LATENCY_INT" -lt "$MAX_LATENCY_MS" ]; then
    pass "Response time: ${LATENCY_MS}ms (< ${MAX_LATENCY_MS}ms)"
else
    fail "Response too slow: ${LATENCY_MS}ms (> ${MAX_LATENCY_MS}ms)"
fi

# 4. Check Prometheus target
PROM_UP=$(curl -s "http://localhost:9090/api/v1/targets" | \
    python3 -c "import sys,json; t=json.load(sys.stdin)['data']['activeTargets']; \
    print(any(t['labels'].get('job')=='ai-service' and t['health']=='up' for t in t))" 2>/dev/null || echo "false")
if [ "$PROM_UP" = "True" ]; then
    pass "Prometheus target is UP"
else
    warn "Cannot verify Prometheus target"
fi

echo ""
echo -e "${GREEN}All health checks passed!${NC}"
```

**scripts/deploy.sh**:
```bash
#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'; RED='\033[0;31m'; NC='\033[0m'
echo -e "${GREEN}=== Deploying AI ServiceOps Platform ===${NC}"

# Pull latest code
git pull origin main

# Build and restart
docker compose down
docker compose build --no-cache ai-service
docker compose up -d

# Wait for startup
echo "Waiting for service to start..."
sleep 10

# Run health check
bash scripts/health_check.sh

echo -e "${GREEN}=== Deployment complete ===${NC}"
```

**scripts/cleanup.sh**:
```bash
#!/usr/bin/env bash
set -euo pipefail

echo "=== Cleanup: removing unused Docker resources ==="
docker compose down --remove-orphans
docker image prune -f
docker volume prune -f
docker network prune -f
echo "=== Cleanup complete ==="
```

**scripts/incident_test.sh**:
```bash
#!/usr/bin/env bash
set -euo pipefail

GREEN='\033[0;32m'; RED='\033[0;31m'; YELLOW='\033[1;33m'; NC='\033[0m'
SERVICE_URL="${SERVICE_URL:-http://localhost:8000}"

simulate_high_load() {
    echo -e "${YELLOW}[SIM] Simulating high request load...${NC}"
    for i in $(seq 1 100); do
        curl -s -X POST "${SERVICE_URL}/predict" \
            -H "Content-Type: application/json" \
            -d '{"text": "Hello, generate a story"}' &
    done
    wait
    echo -e "${GREEN}[SIM] High load simulation complete${NC}"
}

simulate_500_errors() {
    echo -e "${YELLOW}[SIM] Simulating 500 errors (bad payloads)...${NC}"
    for i in $(seq 1 20); do
        curl -s -X POST "${SERVICE_URL}/predict" \
            -H "Content-Type: application/json" \
            -d 'INVALID_JSON' &
    done
    wait
    echo -e "${GREEN}[SIM] 500 error simulation complete${NC}"
}

simulate_crash() {
    echo -e "${YELLOW}[SIM] Simulating container crash...${NC}"
    CONTAINER=$(docker ps --format '{{.Names}}' | grep ai-service | head -1)
    if [ -n "$CONTAINER" ]; then
        docker stop "$CONTAINER"
        echo -e "${RED}[SIM] Container stopped. Restarting in 10s...${NC}"
        sleep 10
        docker compose up -d ai-service
        echo -e "${GREEN}[SIM] Container restarted${NC}"
    else
        echo -e "${YELLOW}[SIM] No container found, skipping crash simulation${NC}"
    fi
}

trigger_incident_analysis() {
    echo -e "${YELLOW}[SIM] Triggering AI incident analysis...${NC}"
    CONTEXT='{
        "metrics": {"cpu_percent": 91.2, "memory_percent": 87.4,
                    "error_rate": 0.24, "latency_p95": 2.3,
                    "requests_per_minute": 1240},
        "logs": [
            "ERROR: MemoryError: cannot allocate 512MB",
            "ERROR: Connection timeout after 30s",
            "WARNING: Container restart #4",
            "ERROR: HTTP 500 on POST /predict"
        ],
        "deployment_info": {"image": "ai-service:v1.4", "replicas": 2,
                            "restart_count": 4, "last_deployed": "2024-01-15T10:30:00Z"},
        "service_status": {"uptime_seconds": 3600, "healthy_pods": 1, "total_pods": 2}
    }'
    curl -s -X POST "${SERVICE_URL}/incident/analyze" \
        -H "Content-Type: application/json" \
        -d "$CONTEXT" | python3 -m json.tool
}

echo "=== AI ServiceOps Incident Simulator ==="
echo "1. high_load   — simulate 100 concurrent requests"
echo "2. errors      — simulate 500 errors"
echo "3. crash       — stop + restart container"
echo "4. analyze     — trigger AI incident analysis"
echo "5. all         — run full incident scenario"

SCENARIO="${1:-all}"
case "$SCENARIO" in
    high_load) simulate_high_load ;;
    errors)    simulate_500_errors ;;
    crash)     simulate_crash ;;
    analyze)   trigger_incident_analysis ;;
    all)
        simulate_high_load
        simulate_500_errors
        sleep 5
        trigger_incident_analysis
        ;;
    *) echo "Unknown scenario: $SCENARIO" && exit 1 ;;
esac
```

### Step 1.13 — Write Tests (tests/test_main.py)
```python
import pytest
from httpx import AsyncClient, ASGITransport
from unittest.mock import patch, AsyncMock
from app.main import app

@pytest.mark.asyncio
async def test_health():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"

@pytest.mark.asyncio
async def test_incidents_empty():
    async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
        response = await client.get("/incidents")
    assert response.status_code == 200
    assert "incidents" in response.json()

@pytest.mark.asyncio
async def test_incident_analyze():
    mock_result = {
        "id": "test-123",
        "timestamp": "2024-01-01T00:00:00",
        "severity": "high",
        "summary": "Test incident",
        "probable_cause": "Test cause",
        "evidence": ["evidence 1"],
        "recommendations": ["action 1"]
    }
    with patch("app.main.incident_agent.analyze_incident", return_value=mock_result):
        async with AsyncClient(transport=ASGITransport(app=app), base_url="http://test") as client:
            payload = {
                "metrics": {"cpu": 90.0},
                "logs": ["error occurred"],
                "deployment_info": {"image": "v1.0"},
                "service_status": {"uptime": 3600}
            }
            response = await client.post("/incident/analyze", json=payload)
    assert response.status_code == 200
    assert response.json()["severity"] == "high"
```

### Step 1.14 — Test Locally
```bash
# Install deps
pip install -r requirements.txt

# Run tests
pytest tests/ -v

# Run the app
uvicorn app.main:app --reload --port 8000

# In another terminal:
curl localhost:8000/health
curl localhost:8000/metrics

# Start full stack
docker compose up -d

# Verify all services
docker compose ps
curl localhost:8000/health
curl localhost:9090/-/ready      # Prometheus
curl localhost:3000/api/health   # Grafana
```

---

## Day 2: GitHub Actions CI/CD

### Step 2.1 — Create .github/workflows/ci-cd.yml
```yaml
name: CI/CD Pipeline

on:
  push:
    branches: [main, 'feature/**']
  pull_request:
    branches: [main]

env:
  IMAGE_NAME: ghcr.io/${{ github.repository }}/ai-service

jobs:
  test:
    name: Test
    runs-on: ubuntu-latest
    steps:
      - uses: actions/checkout@v4

      - name: Set up Python
        uses: actions/setup-python@v5
        with:
          python-version: '3.11'
          cache: 'pip'

      - name: Install dependencies
        run: pip install -r requirements.txt

      - name: Run tests
        env:
          GEMINI_API_KEY: ${{ secrets.GEMINI_API_KEY }}
        run: pytest tests/ -v --tb=short

  build-and-push:
    name: Build & Push
    runs-on: ubuntu-latest
    needs: test
    permissions:
      contents: read
      packages: write
    steps:
      - uses: actions/checkout@v4

      - name: Log in to GitHub Container Registry
        uses: docker/login-action@v3
        with:
          registry: ghcr.io
          username: ${{ github.actor }}
          password: ${{ secrets.GITHUB_TOKEN }}

      - name: Build and push Docker image
        uses: docker/build-push-action@v5
        with:
          context: .
          push: ${{ github.ref == 'refs/heads/main' }}
          tags: |
            ${{ env.IMAGE_NAME }}:latest
            ${{ env.IMAGE_NAME }}:${{ github.sha }}

  deploy:
    name: Deploy
    runs-on: ubuntu-latest
    needs: build-and-push
    if: github.ref == 'refs/heads/main'
    steps:
      - uses: actions/checkout@v4

      - name: Deploy to EC2 via SSH
        uses: appleboy/ssh-action@v1.0.3
        with:
          host: ${{ secrets.EC2_HOST }}
          username: ec2-user
          key: ${{ secrets.EC2_SSH_KEY }}
          script: |
            cd ~/ai-serviceops
            git pull origin main
            echo ${{ secrets.GITHUB_TOKEN }} | docker login ghcr.io -u ${{ github.actor }} --password-stdin
            docker compose pull ai-service
            docker compose up -d
            sleep 10
            curl -f http://localhost:8000/health && echo "Deploy successful" || exit 1
```

### Step 2.2 — Add Secrets to GitHub
Go to: GitHub → your repo → Settings → Secrets and variables → Actions

Add these secrets:
```
GEMINI_API_KEY    → your Gemini API key
EC2_HOST          → your EC2 public IP (add after Terraform, Day 3)
EC2_SSH_KEY       → contents of your .pem private key file
```

### Step 2.3 — Create .gitignore
```
.env
__pycache__/
*.pyc
.pytest_cache/
.venv/
venv/
terraform/*.tfstate
terraform/*.tfstate.backup
terraform/.terraform/
terraform/terraform.tfvars
*.pem
*.key
.DS_Store
logs/
```

### Step 2.4 — Push and Verify
```bash
git add .
git commit -m "feat: initial FastAPI app with Docker and CI/CD"
git push origin main
# Go to GitHub → Actions → watch the pipeline run
```

---

## Day 3: Terraform + AWS

### Step 3.1 — Create terraform/variables.tf
```hcl
variable "aws_region" {
  description = "AWS region"
  type        = string
  default     = "us-east-1"
}

variable "instance_type" {
  description = "EC2 instance type"
  type        = string
  default     = "t3.micro"
}

variable "key_name" {
  description = "AWS EC2 key pair name"
  type        = string
}

variable "project_name" {
  description = "Project name used for resource naming"
  type        = string
  default     = "ai-serviceops"
}
```

### Step 3.2 — Create terraform/main.tf
```hcl
terraform {
  required_version = ">= 1.5.0"
  required_providers {
    aws = {
      source  = "hashicorp/aws"
      version = "~> 5.0"
    }
  }
}

provider "aws" {
  region = var.aws_region
}

# VPC
resource "aws_vpc" "main" {
  cidr_block           = "10.0.0.0/16"
  enable_dns_hostnames = true
  tags = { Name = "${var.project_name}-vpc" }
}

# Public Subnet
resource "aws_subnet" "public" {
  vpc_id                  = aws_vpc.main.id
  cidr_block              = "10.0.1.0/24"
  map_public_ip_on_launch = true
  availability_zone       = "${var.aws_region}a"
  tags = { Name = "${var.project_name}-public-subnet" }
}

# Internet Gateway
resource "aws_internet_gateway" "main" {
  vpc_id = aws_vpc.main.id
  tags = { Name = "${var.project_name}-igw" }
}

# Route Table
resource "aws_route_table" "public" {
  vpc_id = aws_vpc.main.id
  route {
    cidr_block = "0.0.0.0/0"
    gateway_id = aws_internet_gateway.main.id
  }
  tags = { Name = "${var.project_name}-rt" }
}

resource "aws_route_table_association" "public" {
  subnet_id      = aws_subnet.public.id
  route_table_id = aws_route_table.public.id
}

# Security Group
resource "aws_security_group" "app" {
  name        = "${var.project_name}-sg"
  description = "AI ServiceOps security group"
  vpc_id      = aws_vpc.main.id

  ingress {
    from_port   = 22
    to_port     = 22
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "SSH"
  }
  ingress {
    from_port   = 8000
    to_port     = 8000
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "FastAPI"
  }
  ingress {
    from_port   = 9090
    to_port     = 9090
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Prometheus"
  }
  ingress {
    from_port   = 3000
    to_port     = 3000
    protocol    = "tcp"
    cidr_blocks = ["0.0.0.0/0"]
    description = "Grafana"
  }
  egress {
    from_port   = 0
    to_port     = 0
    protocol    = "-1"
    cidr_blocks = ["0.0.0.0/0"]
  }
  tags = { Name = "${var.project_name}-sg" }
}

# Key Pair
resource "aws_key_pair" "main" {
  key_name   = var.key_name
  public_key = file("~/.ssh/${var.key_name}.pub")
}

# Data source for Amazon Linux 2023 AMI
data "aws_ami" "amazon_linux" {
  most_recent = true
  owners      = ["amazon"]
  filter {
    name   = "name"
    values = ["al2023-ami-*-x86_64"]
  }
}

# EC2 Instance
resource "aws_instance" "app" {
  ami                    = data.aws_ami.amazon_linux.id
  instance_type          = var.instance_type
  subnet_id              = aws_subnet.public.id
  vpc_security_group_ids = [aws_security_group.app.id]
  key_name               = aws_key_pair.main.key_name

  user_data = <<-EOF
    #!/bin/bash
    # Install Docker
    dnf update -y
    dnf install -y docker git
    systemctl start docker
    systemctl enable docker
    usermod -aG docker ec2-user

    # Install Docker Compose
    mkdir -p /usr/local/lib/docker/cli-plugins
    curl -SL https://github.com/docker/compose/releases/download/v2.27.0/docker-compose-linux-x86_64 \
      -o /usr/local/lib/docker/cli-plugins/docker-compose
    chmod +x /usr/local/lib/docker/cli-plugins/docker-compose

    # Clone repo
    git clone https://github.com/YOUR_USERNAME/ai-serviceops.git /home/ec2-user/ai-serviceops
    chown -R ec2-user:ec2-user /home/ec2-user/ai-serviceops
  EOF

  tags = { Name = "${var.project_name}-server" }
}
```

### Step 3.3 — Create terraform/outputs.tf
```hcl
output "instance_public_ip" {
  description = "EC2 public IP address"
  value       = aws_instance.app.public_ip
}

output "instance_public_dns" {
  description = "EC2 public DNS"
  value       = aws_instance.app.public_dns
}

output "ssh_command" {
  description = "SSH command to connect"
  value       = "ssh -i ~/.ssh/${var.key_name}.pem ec2-user@${aws_instance.app.public_ip}"
}
```

### Step 3.4 — Create terraform/terraform.tfvars.example
```hcl
aws_region    = "us-east-1"
instance_type = "t3.micro"
key_name      = "your-key-pair-name"
project_name  = "ai-serviceops"
```

### Step 3.5 — Generate SSH key and Apply
```bash
# Generate SSH key (if you don't have one)
ssh-keygen -t rsa -b 4096 -f ~/.ssh/ai-serviceops

# Create your tfvars
cp terraform/terraform.tfvars.example terraform/terraform.tfvars
# Edit terraform.tfvars with your key_name = "ai-serviceops"

cd terraform
terraform init
terraform plan
terraform apply    # type 'yes' when prompted

# Get the IP
terraform output instance_public_ip

# SSH in and deploy
SSH_IP=$(terraform output -raw instance_public_ip)
ssh -i ~/.ssh/ai-serviceops.pem ec2-user@$SSH_IP

# On the EC2 instance:
cd ~/ai-serviceops
echo "GEMINI_API_KEY=your-key-here" > .env
docker compose up -d
```

### Step 3.6 — Add EC2 IP to GitHub Secrets
```
EC2_HOST → (the IP from terraform output)
EC2_SSH_KEY → (paste contents of ~/.ssh/ai-serviceops.pem)
```

---

## Day 4: Kubernetes

### Step 4.1 — Start Minikube
```bash
minikube start --cpus=2 --memory=4096 --driver=docker
minikube status
```

### Step 4.2 — Create k8s/namespace.yaml
```yaml
apiVersion: v1
kind: Namespace
metadata:
  name: ai-serviceops
  labels:
    app: ai-serviceops
```

### Step 4.3 — Create k8s/configmap.yaml
```yaml
apiVersion: v1
kind: ConfigMap
metadata:
  name: ai-service-config
  namespace: ai-serviceops
data:
  APP_ENV: "production"
  LOG_LEVEL: "info"
```

### Step 4.4 — Create k8s/secret.yaml
```bash
# Encode your API key
echo -n "your-gemini-api-key" | base64
```
```yaml
apiVersion: v1
kind: Secret
metadata:
  name: ai-service-secrets
  namespace: ai-serviceops
type: Opaque
data:
  GEMINI_API_KEY: <base64-encoded-key>
```

### Step 4.5 — Create k8s/deployment.yaml
```yaml
apiVersion: apps/v1
kind: Deployment
metadata:
  name: ai-service
  namespace: ai-serviceops
  labels:
    app: ai-service
spec:
  replicas: 2
  selector:
    matchLabels:
      app: ai-service
  template:
    metadata:
      labels:
        app: ai-service
    spec:
      containers:
        - name: ai-service
          image: ghcr.io/YOUR_USERNAME/ai-serviceops/ai-service:latest
          ports:
            - containerPort: 8000
          resources:
            requests:
              cpu: "100m"
              memory: "128Mi"
            limits:
              cpu: "500m"
              memory: "512Mi"
          envFrom:
            - configMapRef:
                name: ai-service-config
            - secretRef:
                name: ai-service-secrets
          livenessProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 15
            periodSeconds: 30
          readinessProbe:
            httpGet:
              path: /health
              port: 8000
            initialDelaySeconds: 10
            periodSeconds: 15
```

### Step 4.6 — Create k8s/service.yaml
```yaml
apiVersion: v1
kind: Service
metadata:
  name: ai-service
  namespace: ai-serviceops
spec:
  selector:
    app: ai-service
  type: NodePort
  ports:
    - port: 8000
      targetPort: 8000
      nodePort: 30800
```

### Step 4.7 — Create k8s/hpa.yaml
```yaml
apiVersion: autoscaling/v2
kind: HorizontalPodAutoscaler
metadata:
  name: ai-service-hpa
  namespace: ai-serviceops
spec:
  scaleTargetRef:
    apiVersion: apps/v1
    kind: Deployment
    name: ai-service
  minReplicas: 2
  maxReplicas: 5
  metrics:
    - type: Resource
      resource:
        name: cpu
        target:
          type: Utilization
          averageUtilization: 70
```

### Step 4.8 — Deploy to Minikube
```bash
# Apply all manifests
kubectl apply -f k8s/

# Verify everything
kubectl get all -n ai-serviceops
kubectl get pods -n ai-serviceops
kubectl describe pod -n ai-serviceops

# Test the service
minikube service ai-service -n ai-serviceops --url
SERVICE_URL=$(minikube service ai-service -n ai-serviceops --url)
curl $SERVICE_URL/health

# View logs
kubectl logs -f deployment/ai-service -n ai-serviceops
```

---

## Day 5: Prometheus + Grafana (enhance from Day 1 setup)

At this point, Prometheus and Grafana are already running via Docker Compose. Day 5 is about:

1. **Import a proper Grafana dashboard**:
   - Log in at localhost:3000 (admin/admin)
   - Go to Dashboards → Import
   - Use dashboard ID `1860` (Node Exporter Full) for host metrics
   - Create a custom dashboard with the panels from `architecture.md`

2. **Export the dashboard as JSON**:
   - Grafana → Dashboard → Share → Export → Save to File
   - Save as `grafana/dashboards/ai-service.json`

3. **Create Grafana provisioning for auto-load**:
   - Create `grafana/provisioning/dashboards/dashboard.yml`:
   ```yaml
   apiVersion: 1
   providers:
     - name: 'AI Service'
       orgId: 1
       folder: 'AI ServiceOps'
       type: file
       options:
         path: /etc/grafana/provisioning/dashboards
   ```

4. **Test alerts**:
   ```bash
   # Trigger high error rate
   bash scripts/incident_test.sh errors
   # Check Prometheus alerts: localhost:9090/alerts
   ```

---

## Day 6: AI Incident Agent + Integration

1. **Verify the full end-to-end flow**:
   ```bash
   # Start the stack
   docker compose up -d
   
   # Simulate an incident
   bash scripts/incident_test.sh high_load
   
   # Wait 2 minutes for Prometheus to collect metrics
   sleep 120
   
   # Trigger AI analysis
   bash scripts/incident_test.sh analyze
   
   # Check incident history
   curl localhost:8000/incidents | python3 -m json.tool
   ```

2. **Wire real Prometheus data into the agent**:
   In `incident_agent.py`, add a function to query Prometheus:
   ```python
   import httpx
   
   async def get_prometheus_metrics() -> dict:
       async with httpx.AsyncClient() as client:
           prom_url = os.getenv("PROMETHEUS_URL", "http://prometheus:9090")
           queries = {
               "error_rate": 'rate(http_requests_total{status=~"5.."}[5m])',
               "latency_p95": 'histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m]))',
               "requests_per_minute": 'rate(http_requests_total[5m]) * 60',
               "active_requests": 'active_requests'
           }
           metrics = {}
           for key, query in queries.items():
               resp = await client.get(f"{prom_url}/api/v1/query", params={"query": query})
               data = resp.json()
               if data["data"]["result"]:
                   metrics[key] = float(data["data"]["result"][0]["value"][1])
           return metrics
   ```

---

## Day 7: Polish, README, and Final Validation

### Final Validation Checklist
```bash
# 1. Docker Compose
docker compose up -d
docker compose ps           # all healthy?
curl localhost:8000/health  # 200?

# 2. Tests
pytest tests/ -v            # all pass?

# 3. Git push triggers CI
git push origin main
# GitHub Actions → all green?

# 4. Kubernetes
minikube start
kubectl apply -f k8s/
kubectl get pods -n ai-serviceops   # running?

# 5. Terraform (if AWS configured)
cd terraform && terraform plan      # no errors?

# 6. Incident simulation
bash scripts/incident_test.sh all

# 7. AI analysis
curl -X POST localhost:8000/incident/analyze \
  -H "Content-Type: application/json" \
  -d @- <<'EOF'
{
  "metrics": {"cpu_percent": 91.2, "memory_percent": 87.4, "error_rate": 0.24},
  "logs": ["ERROR: MemoryError", "WARNING: High latency"],
  "deployment_info": {"image": "v1.4", "replicas": 2},
  "service_status": {"uptime": 3600, "restart_count": 4}
}
EOF
```

### Screenshot Requirements (for README)
Take screenshots of:
1. `docker compose ps` — all services running
2. Grafana dashboard with live metrics
3. Prometheus alerts page
4. GitHub Actions — green CI run
5. `kubectl get pods` — pods running
6. AI incident analysis JSON response
7. `terraform plan` output

---

## Quick Reference: All Ports

| Service | Port | URL |
|---------|------|-----|
| FastAPI | 8000 | localhost:8000/docs |
| Prometheus | 9090 | localhost:9090 |
| Grafana | 3000 | localhost:3000 |
| Node Exporter | 9100 | localhost:9100/metrics |
| k8s NodePort | 30800 | localhost:30800/health |

## Quick Reference: Key Commands

```bash
# Docker
docker compose up -d
docker compose down
docker compose logs -f ai-service
docker stats

# Kubernetes
kubectl apply -f k8s/
kubectl get all -n ai-serviceops
kubectl logs -f deployment/ai-service -n ai-serviceops
kubectl rollout undo deployment/ai-service -n ai-serviceops

# Terraform
terraform init && terraform plan && terraform apply
terraform destroy   # cleanup when done

# Testing
pytest tests/ -v
bash scripts/health_check.sh
bash scripts/incident_test.sh all
```
