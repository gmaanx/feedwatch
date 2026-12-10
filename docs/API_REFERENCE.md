# FeedWatch API Reference

Interactive OpenAPI documentation is available at `/docs` (Swagger UI) and `/openapi.json` when the backend is running.

## Authentication
All `/api/*` operational endpoints (except `/api/auth/login`) require `Authorization: Bearer <jwt_token>`.

| Method | Path | Auth | Description |
|---|---|---|---|
| `POST` | `/api/auth/login` | Public (rate-limited) | Exchange admin username/password for signed JWT |
| `GET` | `/api/auth/me` | Admin JWT | Current authenticated administrator |
| `POST` | `/api/auth/change-password` | Admin JWT | Change administrator password |
| `POST` | `/api/auth/logout` | Admin JWT | Log sign-out audit event |

## Health & Readiness
| Method | Path | Auth | Description |
|---|---|---|---|
| `GET` | `/healthz` | Public | Lightweight liveness probe |
| `GET` | `/readyz` | Public | Readiness probe verifying PostgreSQL connectivity and scheduler worker heartbeats |

## Sources & Capability Assessment
| Method | Path | Description |
|---|---|---|
| `GET` | `/api/sources` | List all configured sources with active config and record count |
| `POST` | `/api/sources` | Create a monitored source (enforces SSRF and identity validation) |
| `GET` / `PUT` / `DELETE` | `/api/sources/{source_id}` | Inspect, update (creates new `source_configs` version), or delete source |
| `POST` | `/api/sources/assess` | Assess target URL reachability, `robots.txt`, recommended method, and block reasons |
| `POST` | `/api/sources/validate` | Validate source configuration without persisting |
| `POST` | `/api/sources/test-extract` | Run bounded dry-run extraction and preview normalized records before activation |
| `POST` | `/api/sources/{source_id}/run` | Execute an immediate lock-protected manual collection run |
| `POST` | `/api/sources/{source_id}/pause` | Pause scheduled collection |
| `POST` | `/api/sources/{source_id}/resume` | Resume scheduled collection |

## Records, Versions & Export
| Method | Path | Description |
|---|---|---|
| `GET` | `/api/records` | Server-side paginated search, filter (`source_id`, `category_id`, `is_missing`, `date_from`, `date_to`), and sorting |
| `GET` | `/api/records/export` | Export filtered records as `format=csv` or `format=json` |
| `GET` | `/api/records/{record_id}` | Full record detail including `normalized_data`, `raw_data`, and version history |
| `GET` | `/api/records/{record_id}/diff` | Field-level diff between `?from_version=X&to_version=Y` |
| `GET` | `/api/categories` | List categories with record counts |

## RSS Feeds
| Method | Path | Description |
|---|---|---|
| `GET` / `POST` | `/api/rss-feeds` | List or create custom RSS 2.0 feeds |
| `PUT` / `DELETE` | `/api/rss-feeds/{feed_id}` | Update or delete an RSS feed |
| `GET` | `/api/rss-feeds/{feed_id}/preview` | Preview parsed items, raw RSS 2.0 XML, ETag, and XML validation status |
| `POST` | `/api/rss-feeds/{feed_id}/rotate-token` | Generate a new revocable private feed token (returned once) |
| `POST` | `/api/rss-feeds/{feed_id}/revoke-token` | Revoke active private feed token |
| `GET` | `/rss/{slug}.xml` | Public or token-protected RSS 2.0 XML with `ETag`, `Last-Modified`, and `304 Not Modified` |

## Scheduler, Runs, Errors & Settings
| Method | Path | Description |
|---|---|---|
| `GET` | `/api/overview` | Live operational KPIs, 14-day activity series, recent runs, upcoming jobs |
| `GET` | `/api/scheduler/status` | Active worker heartbeats, running jobs, scheduled sources |
| `POST` | `/api/scheduler/recover-stale` | Reclaim orphaned `running` runs from crashed workers |
| `GET` | `/api/runs` | Filterable collection run history |
| `GET` | `/api/errors` | Structured error logs filterable by category, severity, source, unresolved |
| `POST` | `/api/errors/{error_id}/resolve` | Mark an error log entry resolved |
| `GET` | `/api/quarantine` | Inspect quarantined invalid records and validation errors |
| `GET` / `PUT` | `/api/settings`, `/api/settings/retention`, `/api/settings/alerting` | View and update retention policy and alert webhooks |
| `POST` | `/api/settings/retention/run` | Execute retention pruning immediately |
