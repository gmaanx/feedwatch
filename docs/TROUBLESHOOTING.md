# FeedWatch Troubleshooting Guide

## Error Categories & Diagnostics

FeedWatch classifies every logged failure into one of 8 structured categories viewable under **Error logs** (`GET /api/errors`) and JSON stdout logs (correlated via `correlation_id`):

| Category | Meaning | First Diagnostic Steps |
|---|---|---|
| `network_failure` | DNS error, connection reset, or exhausted 5xx retries | Check target site uptime, outbound egress rules, and `collection_errors.details`. |
| `timeout` | HTTP request, Playwright wait, or hard job timeout exceeded | Increase `timeout_seconds`, verify pagination `max_pages`, or switch from Playwright to an API/HTML adapter. |
| `access_denied` | HTTP 401/402/403/429, CAPTCHA/WAF challenge, `robots.txt` disallow, or SSRF guard block | Run **Assess capability** (`POST /api/sources/assess`). Never bypass access controls; use official APIs, partner credentials, or lower `rate_limit_rps` on 429. |
| `invalid_configuration` | Forbidden positional identity, invalid cron, or missing selector | Run **Validate config** (`POST /api/sources/validate`). Ensure `identity_config` uses `field`, `url`, or `composite`. |
| `structure_changed` | Missing `items_path`, empty-result anomaly, or `< 50%` schema fill rate | Inspect target HTML/JSON response via **Test extraction**, update `field_mappings` / selectors, and save a new `source_configs` version. |
| `invalid_data` | Extracted rows failed required-field or type validation | Open **Error logs -> Quarantined records** (`GET /api/quarantine`) to inspect raw payloads and exact validation errors. |
| `database_failure` | PostgreSQL connectivity, lock, or transaction failure | Check `GET /readyz`, PostgreSQL logs, connection pool limits (`DB_POOL_SIZE`), and disk space. |
| `rss_generation_failure` | Error serializing or building RSS 2.0 XML | Inspect `collection_errors` for the failing feed slug and test via `GET /api/rss-feeds/{id}/preview`. |

## Common Operational Issues

### 1. Scheduler Heartbeat Shows Warning on Overview / `/readyz`
- Confirm the dedicated worker (`python -m app.scheduler.worker` or `docker compose ps scheduler`) is running, or set `ENABLE_EMBEDDED_SCHEDULER=true` in single-process local development.
- If a worker crashed mid-job, click **Recover stale jobs** on the **Scheduler** page (`POST /api/scheduler/recover-stale`); workers also execute stale-run recovery automatically on startup.

### 2. Source Stuck in Backoff After Outage
- Consecutive failures apply exponential backoff (`2^n` minutes, capped at 60m) to avoid hammering failing sites.
- Once the upstream recovers, click **Resume** (`POST /api/sources/{id}/resume`) to clear `backoff_until` immediately, or trigger a manual **Run**.

### 3. RSS Reader Not Seeing New Items
- Verify the collection run committed `new_count > 0` or `updated_count > 0` on **Collection runs**.
- Check the feed's `update_policy`: `keep_original` intentionally keeps `<guid>` and `<pubDate>` unchanged on record edits so readers are not spammed. Switch to `new_entry_on_update` if edits should appear as new reader entries.
- Check `ETag` and `Last-Modified` via `curl -I http://localhost:8000/rss/<slug>.xml`.

### 4. SSRF Guard Rejects Local URL During Testing
- By design, `ALLOW_LOCAL_FIXTURE_HOSTS=false` blocks `127.0.0.1`, `localhost`, RFC1918, link-local, and cloud metadata IPs.
- For local controlled integration testing only, set `ALLOW_LOCAL_FIXTURE_HOSTS=true` and `ALLOWED_FIXTURE_HOSTS=127.0.0.1,localhost`. Never enable this in production.
