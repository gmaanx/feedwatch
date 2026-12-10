# FeedWatch Deployment, Local Development, Backup & Restore Guide

## 1. Local Development Setup

### Prerequisites
- Python 3.12+ and `uv` (or `venv` + `pip`)
- Node.js 22+ and `npm`
- PostgreSQL 16+ (or Docker + Docker Compose)

### Start Locally (Backend + Scheduler + Frontend)
```bash
# 1. Copy and review environment variables
cp .env.example .env

# 2. Backend dependencies and Playwright Chromium
cd backend
uv sync --python 3.12
uv run playwright install chromium

# 3. Apply PostgreSQL migrations and seed initial administrator
uv run alembic upgrade head
uv run python -m app.scripts.seed_admin

# 4. Run API server (set ENABLE_EMBEDDED_SCHEDULER=true for single-process dev,
#    or run the dedicated scheduler worker in a second terminal)
uv run uvicorn app.main:app --reload --host 127.0.0.1 --port 8000

# Optional dedicated scheduler worker (second terminal):
uv run python -m app.scheduler.worker

# 5. Start React Admin Dashboard (third terminal)
cd ../frontend
npm install
npm run dev
```
Open `http://localhost:5173` and sign in with `ADMIN_USERNAME` and `ADMIN_INITIAL_PASSWORD` from `.env`.

## 2. Docker Compose Deployment

```bash
cp .env.example .env
# Edit .env: set strong POSTGRES_PASSWORD, SECRET_KEY (>=32 random bytes),
# ADMIN_INITIAL_PASSWORD, APP_BASE_URL, and CORS_ORIGINS.
# Keep ALLOW_LOCAL_FIXTURE_HOSTS=false in production!

docker compose up -d --build
docker compose ps
docker compose logs -f backend scheduler
```

Services started by `docker-compose.yml`:
- `postgres`: PostgreSQL 16 Alpine with persistent named volume `feedwatch_pgdata`.
- `backend`: Runs `alembic upgrade head`, seeds initial admin idempotently, and serves FastAPI on port `8000` with `/healthz` and `/readyz` healthchecks.
- `scheduler`: Dedicated persistent worker executing `python -m app.scheduler.worker` with PostgreSQL advisory-lock coordination.
- `frontend`: Production Nginx container serving the compiled React SPA on port `3000`.

## 3. Production Hardening Checklist

1. **TLS Termination**: Place Nginx, Caddy, or a cloud load balancer in front of `frontend` and `backend` with valid HTTPS certificates, forwarding `X-Forwarded-For` and `X-Forwarded-Proto`.
2. **Secrets**: Generate `SECRET_KEY` with `python -c "import secrets; print(secrets.token_urlsafe(48))"`. Rotate `ADMIN_INITIAL_PASSWORD` immediately via `Settings -> Administrator password`.
3. **SSRF Protection**: Ensure `ALLOW_LOCAL_FIXTURE_HOSTS=false` in all non-test environments.
4. **CORS**: Restrict `CORS_ORIGINS` strictly to your deployed admin UI origin(s).
5. **Scaling Schedulers**: You may safely run multiple `scheduler` replicas for high availability; PostgreSQL session advisory locks prevent overlapping collection jobs per source.

## 4. Database Backup & Restore

### Logical Backup (`pg_dump`)
```bash
# With Docker Compose:
docker compose exec -T postgres pg_dump -U feedwatch -Fc feedwatch > feedwatch_$(date +%Y%m%d_%H%M%S).dump

# Direct PostgreSQL host:
pg_dump -h 127.0.0.1 -p 5432 -U feedwatch -Fc -f feedwatch_backup.dump feedwatch
```

### Restore (`pg_restore`)
```bash
# Stop scheduler first to prevent concurrent writes during restore
docker compose stop scheduler backend

docker compose exec -T postgres pg_restore -U feedwatch -d feedwatch --clean --if-exists < feedwatch_backup.dump

# Run migrations in case target version is newer, then restart services
docker compose start backend scheduler
```

### Verify Persistence Across Restarts
```bash
docker compose restart postgres backend scheduler
curl -fsS http://localhost:8000/readyz
```
