# Assignment 2 - Data in Motion (BDA07)

Weather dataset (hourly, 2012, 8,784 rows) replayed as a stream into a small service-based system.
Root folder on your PC: `C:\runCode\assignment\a2`

## Architecture

```
                          PUBLIC ENTRY POINT
  replay.py  ------------>  Nginx :8080  (gateway, rate limit, prefix routing)
  (stream, time order,        |                         |
   late + duplicate rows)     | /api/*                  | /analytics/*
                              v                         v
                      api-service :8000          analyzer-service :8001
                      ingest + clean + CRUD      aggregations, anomalies,
                              |                  Pig vs Mongo comparison
                              |                         |
                              +-----------+-------------+
                                          v
                                  MongoDB (readings, pig_monthly, pig_categories)
                                          ^
                                          | export CSV -> Pig Latin (local) -> import
                                    pig batch job (container / K8s Job)

 Local:  Docker Compose (dev) and Kubernetes on Docker Desktop (deployment)
 Online: MongoDB Atlas (database) + Render (api-service public URL)
```

| Service | Responsibility | Port |
|---|---|---|
| nginx | public gateway: `/api/` -> api, `/analytics/` -> analyzer, rate limiting | 8080 (Compose), 8081 (K8s) |
| api | ingest stream, clean/transform, CRUD, queries | 8000 |
| analyzer | aggregations, anomaly detection, Pig results + comparison | 8001 |
| mongo | main data store | 27017 |
| pig | batch job, not always running | - |

## Run it (PowerShell, from `C:\runCode\assignment\a2`)

### 1. Configure secrets (never committed)
```powershell
copy .env.example .env
notepad .env        # change the passwords; keep the same password inside MONGO_URI
```

### 2. Start with Docker Compose
```powershell
docker compose up -d --build
docker compose ps
```
Check: http://localhost:8080/ , http://localhost:8080/api/docs , http://localhost:8080/analytics/docs

### 3. Stream the data in
```powershell
pip install requests
$env:API_KEY = "<the API_KEY from .env>"
python stream/replay.py --limit 300 --rate 50                     # small first run
python stream/replay.py --rate 200 --late-prob 0.02 --dup-prob 0.01   # full run with late + duplicate rows
```
Replay is idempotent: rows already stored come back as `duplicate`. Late rows are stored with `late: true`.
Progress: http://localhost:8080/analytics/status

### 4. Smoke test every endpoint
```powershell
python scripts/smoke_test.py
```

### 5. MongoDB queries (report section 2)
```powershell
Get-Content scripts/mongo_queries.js | docker compose exec -T mongo mongosh -u admin -p <MONGO_ROOT_PASSWORD> --authenticationDatabase admin
```
Or open Compass on `mongodb://admin:<password>@localhost:27017/?authSource=admin` and paste blocks into the shell.

### 6. Pig Latin batch (report section 3)
```powershell
docker compose --profile batch run --rm pig
```
First build downloads Pig (~200 MB). Result: `pig/work/readings.csv`, `pig/work/out/`, and the collections `pig_monthly` / `pig_categories`.
Compare with the Mongo aggregation: http://localhost:8080/analytics/pig/compare

### 7. Kubernetes (Docker Desktop, Settings -> Kubernetes enabled)
```powershell
docker compose down                       # free port 8080 (K8s uses 8081)
docker compose build                      # images a2-api:1.0, a2-analyzer:1.0, a2-pig:1.0
kubectl apply -f k8s/00-namespace.yaml
kubectl create secret generic app-secrets -n a2 --from-env-file=.env
kubectl apply -f k8s/01-nginx-config.yaml -f k8s/02-mongo.yaml -f k8s/03-api.yaml -f k8s/04-analyzer.yaml -f k8s/05-nginx.yaml
kubectl get pods,svc -n a2 -w
python stream/replay.py --url http://localhost:8081/api --limit 2000 --rate 100
kubectl apply -f k8s/06-pig-job.yaml
kubectl logs job/pig -n a2
python scripts/smoke_test.py http://localhost:8081
kubectl scale deployment api -n a2 --replicas=3     # optional screenshot
```
If pods show `ErrImagePull`: Docker Desktop is using the *kind* cluster type, which does not see local images.
Fix: Settings -> Kubernetes -> cluster type **kubeadm**, or push the images to Docker Hub and change `image:` in `k8s/03-04-06`.

### 8. Online platform (report section 8)
1. **MongoDB Atlas**: create a free M0 cluster, a database user, Network Access `0.0.0.0/0` (demo only), copy the `mongodb+srv://...` string.
2. Push the project to a **private GitHub repo** (`.env` is git-ignored; check with `git status` before pushing).
3. **Render** -> New Web Service -> your repo -> Root Directory `services/api` -> Runtime Docker.
   Environment variables: `MONGO_URI` (Atlas string), `MONGO_DB=weather`, `API_KEY` (a new secret). Leave `ROOT_PATH` unset.
4. Open `https://<name>.onrender.com/docs` and `/health` (free tier sleeps; first request can take about 50 s, so open it before recording).
5. Stream into the online database through the public URL:
```powershell
$env:API_KEY = "<the Render API_KEY>"
python stream/replay.py --url https://<name>.onrender.com --limit 2000 --rate 20
```
6. Show the data in Atlas (Browse Collections) and `https://<name>.onrender.com/readings/latest`.

## Screenshot checklist (one block per report area)

1. **Data and KDD** - `head` of the CSV, source citation, `/analytics/stats/monthly`, `/analytics/stats/categories`, pressure-drop result, `/analytics/status` showing `late_count`.
2. **MongoDB** - output of `scripts/mongo_queries.js`: insert/find/update/delete, `getIndexes()`, explain showing `IXSCAN`, aggregation.
3. **Pig and MongoDB** - `batch.pig`, the Pig run log, `pig_monthly` in Compass, `/analytics/pig/compare` (`match: true`).
4. **Services and APIs** - `/api/docs`, `/analytics/docs`, `smoke_test.py` output, a 401 on a write without the key.
5. **Containers and Compose** - `docker compose ps`, Dockerfiles, `docker compose config`, `docker images`.
6. **Nginx gateway** - `nginx/nginx.conf`, `http://localhost:8080/`, `docker compose logs nginx` showing routed requests, direct port 8000 not reachable from the host.
7. **Kubernetes** - `kubectl get pods,svc -n a2`, `kubectl describe` of one pod, the Pig Job logs, the scaled API replicas.
8. **Online platform** - Render dashboard, public `/docs` URL, Atlas collection, replay output against the public URL.

## Limitations to write in the report

- One year of hourly data from one station, so no multi-year trend claims; no station metadata in the file.
- The source is clean, so late and duplicate arrivals are simulated by the replay script, not observed.
- Weather labels were collapsed from 50 compound labels to 7 categories with a priority rule (e.g. `Rain,Snow` -> Snow), which loses detail.
- Pig runs in local mode on an exported snapshot, so its results are only as fresh as the last export.
- The pressure-drop anomaly check is a simple threshold, not a forecast model.
- Free-tier hosting sleeps and has limited storage; `0.0.0.0/0` on Atlas is for the demo only.

## 5-minute video outline

0:00 goal and dataset | 0:40 architecture diagram | 1:20 Compose up and live replay | 2:10 Mongo and Pig vs aggregation |
3:00 Nginx routes | 3:30 Kubernetes pods | 4:15 online URL and Atlas | 4:45 limitations.

## Secrets

All credentials come from `.env` (Compose), the Kubernetes Secret `app-secrets` (created from `.env`) or Render environment variables.
Nothing is in the code or the images (`.dockerignore` excludes `.env`). `k8s/secret.example.yaml` is a template with no real values.
