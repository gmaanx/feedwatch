# FeedWatch Requirement Traceability Matrix & Engineering Analysis

## 1. Assumptions & Unresolved Client Dependencies

| ID | Category | Item | Impact | Handling in FeedWatch |
|---|---|---|---|---|
| DEP-01 | Target Website | Actual client target URL(s) not provided | Cannot configure client-specific selectors, API endpoints, or authentication grants | Implemented adapter-driven configuration engine + controlled integration fixture (`demo_site.py`) + verified real public API demonstration (`real_source_demo.py`). Never fabricates client URLs or client results. |
| DEP-02 | Access Rights | Target site Terms of Service, `robots.txt`, and API licensing unknown | Unauthorized scraping or access-control bypass is prohibited | Capability assessment checks `robots.txt`, HTTP status, CAPTCHA/WAF indicators, and reports exact block reasons with legitimate alternatives. |
| DEP-03 | Field Schema | Target domain field names and business categories unknown | Hardcoding domain columns would break reusability | Normalized JSONB `normalized_data` + typed configurable field mapping, category mapping rules, and identity key configuration per source. |
| DEP-04 | Alert Destination | Client Slack/PagerDuty/email endpoint not provided | Cannot deliver alerts to client production channels | Generic signed HTTP webhook alert engine with configurable URL, secret HMAC header, and severity threshold. |
| DEP-05 | Deployment TLS | Production domain name and TLS certificates unknown | Reverse proxy TLS termination depends on host environment | Docker Compose ships with HTTP on local ports; `docs/DEPLOYMENT.md` documents Nginx/Caddy TLS termination and secure cookie/CORS settings. |

---

## 2. Hidden Operational Pain Points & Architectural Mitigations

1. **Row-Index Identity Corruption**: Websites frequently reorder tables, insert pinned rows, or shift pagination offsets. Relying on row position causes mass false updates and RSS flooding.
   - *Mitigation*: Identity module explicitly requires a stable source-specific key (`field`, `url`, or `composite`) and rejects positional identity configurations during validation.
2. **Partial Scrape False-Deletion Storms**: If page 3 of 10 times out, naive diffing treats items from pages 4–10 as "deleted", then re-creates them on the next run as brand-new RSS items.
   - *Mitigation*: `is_partial` flag on every `ExtractionResult`. Missing-record reconciliation ONLY executes when a full, non-partial, zero-fatal-error extraction completes, and uses a configurable `missing_threshold_runs` counter before setting `is_missing = true` (never hard-deleting historical records).
3. **Volatile Metadata Causing Noisy Version Explosion**: Timestamps like "scraped 2 seconds ago", view counters, or CSRF tokens inside raw records change on every run.
   - *Mitigation*: Canonical content hashing (`SHA-256` over sorted normalized JSON) explicitly excludes configurable `volatile_fields` and extraction metadata. A new `record_versions` row is created ONLY when `content_hash` changes.
4. **Duplicate Scheduler Execution Across Restarts / Replicas**: Multiple worker containers or a slow run overlapping the next interval can race on inserts and produce duplicate versions or deadlocks.
   - *Mitigation*: PostgreSQL session-level advisory locks (`pg_try_advisory_lock`) per source ID at job acquisition + transactional advisory lock (`pg_advisory_xact_lock`) during persistence + `UNIQUE (source_id, external_id)` constraint with `ON CONFLICT DO UPDATE`.
5. **Playwright Memory Leaks & Browser Launch Thrashing**: Launching a new Chromium binary per source leaks processes and burns CPU/RAM.
   - *Mitigation*: HTTP-first adapter priority (API -> AJAX -> Static HTML -> Playwright). When Playwright is genuinely required, a single shared browser instance spawns isolated `BrowserContext` objects gated by a bounded `asyncio.Semaphore` and closed in `finally` blocks.
6. **RSS Reader Re-Notification Floods**: Regenerating GUIDs or changing `<pubDate>` on unchanged records breaks every RSS aggregator (Feedly, Inoreader, FreshRSS, Thunderbird).
   - *Mitigation*: `rss_guid` is persisted once on first record creation (`urn:feedwatch:{source_id}:{external_id_hash}`) and never regenerated per request. `update_policy` explicitly lets operators choose between `keep_original`, `bump_pubdate`, or `new_entry_on_update`.
7. **SSRF & Redirect Pivoting**: User-configurable source URLs can target internal services (`127.0.0.1`, `169.254.169.254`, RFC1918 subnets) directly or via HTTP 302 redirects / DNS resolution.
   - *Mitigation*: SSRF guard validates scheme, resolves DNS addresses, blocks all loopback/private/link-local/reserved/multicast CIDRs, and enforces the same validation inside HTTPX redirect event hooks on every hop.
8. **Silent Structural Drift**: Sites redesign HTML classes without returning HTTP 500, leading to 0 extracted items or mostly null fields while jobs appear "green".
   - *Mitigation*: Empty-result anomaly detection (compares against previous successful run count) and field fill-rate schema health checks emit `structure_changed` errors and trigger alert webhooks.

---

## 3. Failure Scenarios & Edge Cases Matrix

| Failure Scenario | Expected Behavior | Recovery Mechanism |
|---|---|---|
| Transient HTTP 502/503/429 | Exponential backoff + jitter, respecting `Retry-After`; retry history logged | Automatic retry up to `max_retries`; source backoff on exhaustion |
| HTTP 401/403 or CAPTCHA / WAF page | Immediate fail without bypass; categorized as `access_denied` | Operator alerted with concrete reason and suggested alternatives |
| Pagination breaks mid-run (page 4 fails) | Mark `run.is_partial = true`, persist valid records from pages 1–3 safely, skip missing-record marking | Next complete run reconciles full state without false deletions |
| Worker crash (`SIGKILL`) mid-collection | PostgreSQL releases advisory lock automatically on connection drop | Startup recovery sweeps stale `running` jobs older than threshold to `failed` and resumes schedule |
| Duplicate records within same scrape page | Intra-run deduplication keeps first/latest deterministic copy and increments `duplicate_count` | Prevented before DB batch upsert (`ON CONFLICT` would also protect DB integrity) |
| Invalid / malformed rows (missing required field, bad date) | Routed to `quarantined_records` with structured `validation_errors`; valid siblings continue | Operator inspects quarantined records in UI and adjusts mappings |
| Invalid XML control chars (`\x00`–`\x08`) in scraped text | Stripped before XML serialization; special chars XML-escaped | Guaranteed well-formed UTF-8 RSS 2.0 XML |
| Database temporarily unreachable | `/readyz` returns 503; scheduler catches `SQLAlchemyError` and logs `database_failure` | Automatic reconnect via SQLAlchemy `pool_pre_ping=True` |

---

## 4. Requirement Traceability Matrix (RTM)

| Req ID | Section | Requirement Summary | Planned Implementation Module(s) | Verification Strategy |
|---|---|---|---|---|
| REQ-01 | 4 | HTTP-first extraction priority (API -> AJAX -> HTML -> Playwright) | `backend/app/extraction/adapters/` (`api_json.py`, `html_static.py`, `playwright_dynamic.py`) | Unit + Integration tests against live fixture |
| REQ-02 | 4 | Dynamic tables, detail pages, pagination, infinite scroll, wait conditions | `backend/app/extraction/adapters/`, `browser_pool.py` | Integration tests with fixture pagination/details/JS |
| REQ-03 | 4 | Pooling, context reuse, bounded concurrency, rate limits, retry+jitter | `http_client.py`, `browser_pool.py` | Retry & 503/429 integration tests |
| REQ-04 | 4 | Source capability assessment & honest block reporting (no CAPTCHA/auth bypass) | `backend/app/extraction/assessment.py`, `api/sources.py` | Unit + Integration tests (403, CAPTCHA, robots.txt, JS) |
| REQ-05 | 5 | Source CRUD, config validation, test extraction preview, manual run, pause/resume | `api/sources.py`, `schemas/source.py`, `SourcesPage.tsx` | API integration + E2E acceptance test |
| REQ-06 | 6 | Normalize (whitespace, Unicode, UTC dates, canonical URL, types) & validate + quarantine | `pipeline/normalize.py`, `pipeline/validate.py`, `pipeline/ingest.py` | Unit + Integration tests |
| REQ-07 | 6 | Stable source identity (no row-index) & canonical content hash excluding volatile fields | `pipeline/identity.py` | Unit + Integration tests (reordering, volatile fields) |
| REQ-08 | 6 | Handle new, unchanged, updated, duplicate, reordered, missing, partial scrape | `pipeline/ingest.py` | Integration & E2E tests |
| REQ-09 | 7 | Normalized PostgreSQL schema, Alembic migrations, indexes, constraints, transactional upserts | `db/models.py`, `alembic/versions/0001_initial_schema.py`, `pipeline/ingest.py` | Migration test + concurrency test + benchmark |
| REQ-10 | 7 | Version retention only on meaningful change, `first_seen`/`last_seen`/`last_changed`, field diffs | `pipeline/diff.py`, `pipeline/ingest.py`, `api/records.py` | Integration tests + RecordDetail UI |
| REQ-11 | 8 | Valid RSS 2.0 (all/source/category/custom), stable GUIDs, configurable update policy, RFC-2822 dates | `rss/generator.py`, `api/rss_feeds.py` | XML schema + `feedparser` compatibility tests |
| REQ-12 | 8 | ETag, Last-Modified, 304 conditional GET, cache invalidation, revocable private feed tokens | `rss/cache.py`, `api/rss_feeds.py`, `security/auth.py` | Integration tests (304, invalidation, 401/200 tokens) |
| REQ-13 | 9 | Persistent scheduler (interval & cron), multi-instance overlap lock, restart recovery, isolation | `scheduler/engine.py`, `scheduler/worker.py` | Scheduler concurrency & recovery tests |
| REQ-14 | 10 | Structured JSON logs, correlation IDs, 8 error categories, schema drift, empty-result anomaly, webhooks, health/readiness | `logging_config.py`, `monitoring/health.py`, `monitoring/alerts.py`, `pipeline/ingest.py` | Unit + Integration tests |
| REQ-15 | 11 | Enterprise 9-page React + TS + Tailwind dashboard with real data & complete UX | `frontend/src/pages/*`, `frontend/src/components/*` | Typecheck, build, and Playwright UI verification |
| REQ-16 | 12 | Performance optimization & measured benchmarks at 1k, 10k, 100k records | `scripts/benchmark.py`, `docs/PERFORMANCE_BENCHMARKS.md` | Executed benchmark run with real numbers |
| REQ-17 | 13 | Admin auth, password hashing, SSRF & redirect/DNS guard, CORS, rate limiting, secret redaction | `security/auth.py`, `security/ssrf.py`, `security/rate_limit.py` | Security test suite (`test_security.py`) |
| REQ-18 | 14 | Controlled fixture + verified Real Public Data demo | `fixtures/demo_site.py`, `scripts/real_source_demo.py`, `docs/REAL_DATA_DEMO.md` | Automated tests + live execution proof |
| REQ-19 | 16–19 | Docker Compose, CI workflow, comprehensive docs, 14-step acceptance test, Final Audit | `docker-compose.yml`, `.github/workflows/ci.yml`, `docs/*`, `test_e2e_acceptance.py` | Full test pass + live Docker/service verification |

---

## 5. Phased Implementation Plan

1. **Phase 1**: Repository layout, engineering analysis, PostgreSQL schema, Alembic migration, config, structured logging, Docker Compose.
2. **Phase 2**: HTTP-first extraction engine (`api_json`, `html_static`, `playwright_dynamic`), HTTPX pooling, Playwright browser context pool, rate limiter, retry/backoff, capability assessment, controlled fixture site.
3. **Phase 3**: Processing pipeline (normalize, validate, quarantine, stable identity, canonical hash, filter/categorize, field-level diff, batch transactional upsert, partial-scrape safety).
4. **Phase 4**: RSS 2.0 engine, configurable update policies, ETag/Last-Modified caching & committed-write invalidation, private revocable tokens.
5. **Phase 5**: Persistent PostgreSQL-locked scheduler (interval + cron + crash recovery + isolation), health/readiness, schema drift & empty-result anomaly monitoring, webhooks, full FastAPI REST API + security layer.
6. **Phase 6**: Enterprise React + TypeScript + Tailwind CSS 9-page admin dashboard with full CRUD, diff viewer, XML preview/validator, and accessible UX.
7. **Phase 7**: Comprehensive unit, integration, security, and 14-step E2E tests + real 1k / 10k / 100k PostgreSQL benchmarks.
8. **Phase 8**: Live public source verification & ingestion demo, full operational documentation, Final Audit report, and push to GitHub.
