# FeedWatch — Automated Web Monitoring & RSS 2.0 Engine

FeedWatch is a production-oriented web monitoring, change-detection, historical versioning, and RSS 2.0 syndication platform built with **Python 3.12+, FastAPI, SQLAlchemy 2, Alembic, PostgreSQL 16, HTTPX, Playwright, React, TypeScript, and Tailwind CSS**.

> **Client Target Transparency**: Because no client target URL, access grant, or domain field specification was provided, FeedWatch ships with an adapter-driven configuration engine plus two explicitly separated demonstration modes:
> - **Mode A (Controlled Integration Fixture)**: Deterministic local fixture (`backend/app/fixtures/demo_site.py`) used for automated unit, integration, and 14-step acceptance tests.
> - **Mode B (Verified Real Public Data Demo)**: Live collection against the open, documented U.S. Federal Register public REST API (`backend/app/scripts/real_source_demo.py`).

## Core Capabilities

- **HTTP-First Extraction Engine**: Priority order (1) Official APIs (`api_json`), (2) Permitted JSON/AJAX endpoints (`api_json` / Playwright XHR interception), (3) Server-rendered HTML tables & listings (`html_static`), (4) Isolated Playwright contexts for dynamic JS/AJAX and infinite scroll (`playwright_dynamic`).
- **Source Capability Assessment**: Probes `robots.txt` (RFC 9309 longest-prefix matching), HTTP status, content type, and anti-bot/CAPTCHA/auth indicators without attempting any bypass; reports concrete block reasons and legitimate alternatives.
- **Deterministic Data Pipeline**: `Extract -> Normalize -> Validate -> Identify -> Compare -> Persist -> Categorize -> Publish` with NFKC Unicode & whitespace cleanup, UTC date/timezone normalization, URL canonicalization, invalid-record quarantine, forbidden row-index identity enforcement, canonical SHA-256 content hashing (excluding volatile metadata), and partial-scrape safety.
- **Normalized PostgreSQL History**: Transactional batch upserts under PostgreSQL advisory locks, version creation strictly on meaningful content changes, preserved `first_seen_at` / `last_seen_at` / `last_changed_at`, field-level diff inspection, and configurable retention pruning.
- **Standards-Compliant RSS 2.0 Engine**: All-records, per-source, per-category, and custom-filtered UTF-8 RSS 2.0 feeds with persistent stable GUIDs, configurable updated-record policies (`keep_original`, `bump_pubdate`, `new_entry_on_update`), `ETag` & `Last-Modified` conditional `304 Not Modified` caching invalidated after DB commits, and revocable private feed tokens.
- **Persistent Multi-Instance Scheduler**: Interval and cron schedules coordinated via PostgreSQL session advisory locks (`pg_try_advisory_lock`), worker heartbeats, hard job timeouts, crash recovery of orphaned runs, and per-source execution isolation.
- **Security Hardening**: Argon2 password hashing, signed HS256 JWT authentication, strict SSRF & HTTP redirect destination validation blocking loopback/private/link-local/cloud metadata IPs, sliding-window rate limiting, restricted CORS, and automatic credential redaction in structured JSON logs.
- **Enterprise Admin Dashboard**: 9-page React + TypeScript + Tailwind operational console (Overview, Sources, Records, Record Details & Field-Level Version Diff, RSS Feeds, Scheduler, Collection Runs, Error Logs & Quarantine, Settings).

## Repository Layout

```
FeedWatch/
├── backend/                  # FastAPI API, extraction engine, pipeline, RSS, scheduler, tests
│   ├── alembic/              # Database migrations
│   ├── app/
│   │   ├── api/              # REST + RSS routers
│   │   ├── db/               # Normalized PostgreSQL SQLAlchemy models & advisory locks
│   │   ├── extraction/       # Safe HTTPX client, Playwright pool, capability assessor, adapters
│   │   ├── fixtures/         # Mode A controlled integration fixture server
│   │   ├── monitoring/       # Health/readiness checks & signed webhook alerts
│   │   ├── pipeline/         # Normalize, validate, identity, filter/categorize, diff, batch ingest
│   │   ├── rss/              # RSS 2.0 XML generator, validator, ETag response cache
│   │   ├── scheduler/        # Persistent PostgreSQL-locked scheduler engine & worker
│   │   ├── scripts/          # Admin bootstrap, 1k/10k/100k benchmark, real public source demo
│   │   └── security/         # Argon2, JWT, SSRF guard, sliding-window rate limiter
│   └── tests/                # Unit, integration, security, 14-step E2E, and Playwright UI tests
├── frontend/                 # React 19 + TypeScript + Tailwind CSS v4 admin dashboard
├── docs/                     # Architecture, RTM, guides, benchmarks, real-data demo, final audit
├── docker-compose.yml        # PostgreSQL 16, backend API, dedicated scheduler worker, Nginx frontend
├── .env.example              # Environment configuration template
└── .github/workflows/ci.yml  # Automated lint, migration, pytest, typecheck, and build CI
```

## Quickstart Commands

### Run with Docker Compose
```bash
cp .env.example .env
docker compose up -d --build
# Admin Dashboard: http://localhost:3000
# API & OpenAPI Docs: http://localhost:8000/docs
# Readiness Check: http://localhost:8000/readyz
```

### Run Locally (Python 3.12 + Node 22 + PostgreSQL 16)
```bash
# Backend
cd backend
uv sync --python 3.12
uv run playwright install chromium
uv run alembic upgrade head
uv run python -m app.scripts.seed_admin
uv run uvicorn app.main:app --host 127.0.0.1 --port 8000

# Dedicated Scheduler Worker (separate terminal)
cd backend
uv run python -m app.scheduler.worker

# Frontend
cd frontend
npm install
npm run dev
```

### Run Automated Tests
```bash
# Backend lint + unit, integration, security, 14-step acceptance, and Playwright dashboard tests
cd backend
uv run ruff check app tests
uv run pytest -v --tb=short

# Frontend typecheck & production bundle
cd frontend
npm run typecheck
npm run build
```

### Reproduce Real Public Data Demo (Mode B) & Benchmarks
```bash
cd backend
# Real U.S. Federal Register public API collection + RSS 2.0 verification
uv run python -m app.scripts.real_source_demo

# Controlled 1k, 10k, and 100k PostgreSQL pipeline benchmarks
BENCHMARK_TIERS=1000,10000,100000 uv run python -m app.scripts.benchmark
```

## Documentation Index

- [Architecture & Diagrams](docs/ARCHITECTURE.md)
- [Requirement Traceability Matrix & Engineering Analysis](docs/REQUIREMENT_TRACEABILITY.md)
- [Source Adapter Development Guide](docs/ADAPTER_GUIDE.md)
- [Configuration Reference](docs/CONFIGURATION.md)
- [API Reference](docs/API_REFERENCE.md)
- [RSS 2.0 Usage Guide](docs/RSS_GUIDE.md)
- [Deployment, Backup & Restore](docs/DEPLOYMENT.md)
- [Troubleshooting Guide](docs/TROUBLESHOOTING.md)
- [Performance Benchmarks (1k / 10k / 100k)](docs/PERFORMANCE_BENCHMARKS.md)
- [Real Public Data Demonstration](docs/REAL_DATA_DEMO.md)
- [Final Audit Report](docs/FINAL_AUDIT.md)
