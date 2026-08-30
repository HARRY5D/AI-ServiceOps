# How to Run the AI ServiceOps Platform

> Practical step-by-step guide. Follow in order. Copy-paste every command.

---

## What You Need Before Starting

| Tool | Status | Install if missing |
|------|--------|--------------------|
| Docker Desktop | ✅ v29.7.2 | [docker.com/get-docker](https://www.docker.com/get-docker) |
| Docker Compose | ✅ v5.3.1 | Included with Docker Desktop |
| Python 3.11+ | ✅ 3.13.5 | [python.org](https://www.python.org/) |
| Gemini API Key | ❓ needed | See Step 1 |
| Git | needed for CI/CD | `winget install Git.Git` |

---

## Step 1 — Get a Gemini API Key (free)

1. Go to: **https://aistudio.google.com/apikey**
2. Click **"Create API Key"**
3. Copy the key (starts with `AIza...`)
4. Keep this tab open — you'll need it in Step 2

> This is completely free. No credit card needed. The Gemini 1.5 Flash model has a generous free tier.

---

## Step 2 — Create Your .env File

Open a terminal in `D:\JAVA\CODE\Projects\DEVOPS` and run:

```powershell
# Go to the project folder
cd D:\JAVA\CODE\Projects\DEVOPS

# Copy the example env file
Copy-Item .env.example .env
```

Then open `.env` in any editor and fill in your key:

```
GEMINI_API_KEY=AIzaSy...your-actual-key-here...

APP_ENV=development
LOG_LEVEL=info

MCP_TRANSPORT=stdio
PROMETHEUS_URL=http://prometheus:9090
SERVICE_URL=http://localhost:8000
```

**Save the file.** Do not commit it to git (it's already in `.gitignore`).

---

## Step 3 — Run the Tests (no Docker needed)

Verify the code works before building anything:

```powershell
cd D:\JAVA\CODE\Projects\DEVOPS

# Install Python dependencies
python -m pip install -r requirements.txt

# Run all tests (no API key, no Docker needed — everything is mocked)
python -m pytest tests/ -v
```

Expected output:
```
13 passed in 2.27s
```

If this passes, the code is correct. Move to Step 4.

---

## Step 4 — Start the Full Stack with Docker Compose

This starts 4 services: **FastAPI AI service + Prometheus + Grafana + Node Exporter**

```powershell
cd D:\JAVA\CODE\Projects\DEVOPS

# Build image and start all services
docker compose up -d --build
```

First run takes ~2-3 minutes (downloads base images, builds your app).

Check everything started:
```powershell
docker compose ps
```

Expected output — all `running` and `healthy`:
```
NAME            STATUS              PORTS
ai-service      running (healthy)   0.0.0.0:8000->8000/tcp
prometheus      running             0.0.0.0:9090->9090/tcp
grafana         running             0.0.0.0:3000->3000/tcp
node-exporter   running             0.0.0.0:9100->9100/tcp
```

If `ai-service` shows `starting` — wait 15 more seconds, then re-run `docker compose ps`.

---

## Step 5 — Verify Each Service

Open a new terminal and run these:

```powershell
# 1. FastAPI health check
curl http://localhost:8000/health
# Expected: {"status":"healthy","timestamp":"...","version":"1.0.0","env":"development"}

# 2. View all API endpoints
# Open in browser: http://localhost:8000/docs

# 3. Prometheus — check it's scraping your service
# Open in browser: http://localhost:9090/targets
# You should see: ai-service — UP (green)

# 4. Grafana
# Open in browser: http://localhost:3000
# Login: admin / admin
# Go to: Dashboards → Browse → AI ServiceOps
```

---

## Step 6 — Make a Test Prediction

```powershell
curl -X POST http://localhost:8000/predict `
  -H "Content-Type: application/json" `
  -d '{"text": "Explain what Kubernetes is in two sentences"}'
```

Expected response:
```json
{
  "prediction": "Kubernetes is an open-source container orchestration platform...",
  "latency_ms": 1240.5,
  "model": "gemini-1.5-flash"
}
```

---

## Step 7 — Run the Incident Simulation

This is the interesting part. Run the simulation script to generate fake failures:

```powershell
# Run all scenarios: high load + errors + AI analysis
bash scripts/incident_test.sh all

# Or run individually:
bash scripts/incident_test.sh high_load    # floods with 50 concurrent requests
bash scripts/incident_test.sh errors       # sends bad payloads → 422 errors
bash scripts/incident_test.sh analyze      # triggers AI incident analysis
```

> **On Windows (PowerShell):** If `bash` is not found, use Git Bash or WSL:
> - Git Bash: Right-click the folder → "Git Bash Here" → run the script
> - Or: `wsl bash scripts/incident_test.sh all`

After running, check:
- **Grafana**: http://localhost:3000 — you'll see the error rate spike
- **Prometheus alerts**: http://localhost:9090/alerts
- **Incident history**: `curl http://localhost:8000/incidents`

---

## Step 8 — Trigger AI Incident Analysis Manually

```powershell
curl -X POST http://localhost:8000/incident/analyze `
  -H "Content-Type: application/json" `
  -d '{
    "metrics": {"cpu_percent": 91.2, "memory_percent": 87.4, "error_rate": 0.24},
    "logs": ["ERROR: MemoryError: cannot allocate", "WARNING: container restart #4", "ERROR: HTTP 500 on POST /predict"],
    "deployment_info": {"image": "ai-service:v1.4", "replicas": 2, "restart_count": 4},
    "service_status": {"uptime_seconds": 1800, "healthy_pods": 1, "total_pods": 2}
  }'
```

The AI agent will:
1. Call MCP tools to gather live Prometheus metrics, container logs, alerts, deployment state
2. Build a structured prompt
3. Call Gemini
4. Return this JSON:

```json
{
  "id": "uuid-...",
  "timestamp": "2026-08-30T...",
  "severity": "critical",
  "summary": "Memory exhaustion after deployment v1.4 causing 24% HTTP 500 error rate.",
  "probable_cause": "Application exceeding memory limits under concurrent load.",
  "evidence": ["Memory at 87%", "HTTP 500 at 24%", "Container restart count: 4"],
  "recommendations": [
    "Scale replicas: kubectl scale deployment ai-service --replicas=4",
    "Increase memory limit in k8s/deployment.yaml from 512Mi to 1Gi",
    "Consider rollback if errors began after v1.4 deployment"
  ]
}
```

---

## Step 9 — View Grafana Dashboard

1. Open: **http://localhost:3000**
2. Login: `admin` / `admin`
3. Click **Dashboards** → **Browse**
4. Look for "AI ServiceOps" folder

To build the dashboard:
- Go to **Dashboards → New → New Dashboard**
- Click **Add visualization**
- Select `Prometheus` as data source
- Add panels with these queries:

| Panel name | Query |
|-----------|-------|
| Request Rate | `rate(http_requests_total[5m])` |
| Error Rate % | `rate(http_requests_total{status=~"5.."}[5m]) / rate(http_requests_total[5m]) * 100` |
| P95 Latency | `histogram_quantile(0.95, rate(http_request_duration_seconds_bucket[5m]))` |
| Active Requests | `active_requests` |
| CPU % | `100 - avg(rate(node_cpu_seconds_total{mode="idle"}[5m])) * 100` |
| Memory % | `(1 - node_memory_MemAvailable_bytes/node_memory_MemTotal_bytes) * 100` |

- Save dashboard → Export as JSON → Save to `grafana/provisioning/dashboards/ai-service.json`

---

## Common Issues and Fixes

### `ai-service` container stays unhealthy
```powershell
# Check logs
docker compose logs ai-service --tail=50

# Common cause: bad GEMINI_API_KEY in .env
# Fix: re-check your .env file and restart:
docker compose down && docker compose up -d --build
```

### `curl` returns connection refused
```powershell
# Check if service is actually running
docker compose ps

# Check ports
netstat -ano | findstr :8000
```

### Prometheus shows ai-service as DOWN
```powershell
# Service may still be starting. Wait 30s and refresh.
# Or check if the /metrics endpoint works:
curl http://localhost:8000/metrics
```

### `bash` command not found in PowerShell
```powershell
# Option 1: Use Git Bash (right-click folder → Git Bash Here)
# Option 2: Use WSL
wsl bash scripts/incident_test.sh analyze

# Option 3: Run the equivalent PowerShell command:
Invoke-WebRequest -Method POST http://localhost:8000/incident/analyze `
  -ContentType "application/json" `
  -Body '{"metrics":{"cpu":91},"logs":["ERROR: OOM"],"deployment_info":{},"service_status":{}}'
```

### AI analysis returns "stub" response
```powershell
# GEMINI_API_KEY is missing or invalid
# Verify it's in your .env:
Get-Content .env | Select-String "GEMINI"

# Restart after fixing:
docker compose restart ai-service
```

---

## Stop Everything

```powershell
# Stop (keeps data volumes)
docker compose down

# Stop AND wipe all data (Prometheus metrics, Grafana dashboards)
FULL=true bash scripts/cleanup.sh
# Or in PowerShell:
docker compose down -v
docker system prune -f
```

---

## Quick Reference: All URLs

| Service | URL | Credentials |
|---------|-----|-------------|
| FastAPI (API docs) | http://localhost:8000/docs | none |
| FastAPI (health) | http://localhost:8000/health | none |
| Prometheus | http://localhost:9090 | none |
| Prometheus targets | http://localhost:9090/targets | none |
| Prometheus alerts | http://localhost:9090/alerts | none |
| Grafana | http://localhost:3000 | admin / admin |

---

## What Each `docker compose` Command Does

```powershell
docker compose up -d --build   # build image + start all services in background
docker compose ps              # show service status + health
docker compose logs -f ai-service   # stream live logs from the AI service
docker compose restart ai-service   # restart just the AI service
docker compose down            # stop and remove containers (keeps volumes)
docker compose down -v         # stop, remove containers AND volumes
```

---

## Day-by-Day Progress Checklist

- [x] Step 1-3 done → Tests pass locally
- [ ] Step 4-6 done → Docker stack running, API responding
- [ ] Step 7-8 done → Incident simulation + AI analysis working
- [ ] Step 9 done → Grafana dashboard built and saved
- [ ] GitHub repo created → CI/CD pipeline running on push
- [ ] Terraform → AWS EC2 provisioned
- [ ] Kubernetes → `kubectl apply -f k8s/` deploying app

Once all boxes are checked, you have a complete AI + DevOps portfolio project.
