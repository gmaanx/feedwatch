# FeedWatch Configuration Reference

## 1. Environment Variables

See [`.env.example`](../.env.example) for every supported runtime setting. Key security and operational defaults:

| Variable | Default | Purpose |
|---|---|---|
| `DATABASE_URL` | `postgresql+asyncpg://...` | Async SQLAlchemy connection pool URL |
| `DATABASE_SYNC_URL` | `postgresql+psycopg://...` | Sync URL used by Alembic migrations |
| `SECRET_KEY` | *(required, >= 32 chars)* | HS256 JWT signing secret |
| `ALLOW_LOCAL_FIXTURE_HOSTS` | `false` | Must remain `false` in production; only `true` for local integration fixture tests |
| `ENABLE_EMBEDDED_SCHEDULER` | `false` | Set `false` when running dedicated `scheduler` worker service |
| `PLAYWRIGHT_MAX_CONCURRENT_CONTEXTS` | `3` | Bounds concurrent isolated Playwright contexts |
| `SCHEDULER_MAX_CONCURRENT_JOBS` | `4` | Bounds parallel source runs per worker |
| `ALERT_WEBHOOK_URL` | `""` | Optional HTTPS webhook destination for error/critical alerts |

## 2. Source Configuration JSON Schema

Each source stores versioned configurations in `source_configs`:

### `adapter_config`
- **`api_json`**: `items_path` (dot/bracket path, e.g. `"results"` or `"data.items"`), `method` (`GET`/`POST`), `query_params`, `headers`, `default_timezone`.
- **`html_static`**: `mode` (`"table"` or `"list"`), `table_selector`, `header_selector`, `row_selector`, `item_selector`, `headers`.
- **`playwright_dynamic`**: `mode` (`"table"`, `"list"`, `"intercept_json"`), `wait_until` (`networkidle` / `domcontentloaded` / `load`), `wait_selector`, `wait_timeout_ms`, `extra_wait_ms`, `intercept_json_url_contains`.

### `field_mappings`
Each key is the target normalized field name; value defines extraction path/selector, type, and validation rules:
```json
{
  "id": { "source": "document_number", "type": "string", "required": true },
  "title": { "source": "title", "type": "string", "required": true },
  "url": { "source": "html_url", "type": "url", "required": true },
  "published_at": { "source": "publication_date", "type": "datetime", "timezone": "UTC" },
  "price": { "source": ".price::text", "type": "float" },
  "tags": { "source": "agencies[*].name", "type": "list" }
}
```
Supported types: `string`, `int`, `float`, `bool`, `datetime`, `date`, `url`, `list`.
HTML selector suffixes: `selector::text`, `selector::attr(href)`, `selector::html`, `selector::all_text`, or `@col:normalized_header_name` in table mode.

### `identity_config`
Row-position strategies (`row_index`, `position`, `index`, `row_number`) are **rejected at validation and runtime**.
- Single field: `{"strategy": "field", "field": "id"}`
- Canonical URL: `{"strategy": "url", "field": "url"}`
- Composite key: `{"strategy": "composite", "fields": ["jurisdiction", "notice_id"]}`

### `pagination_config`
- `{"mode": "none"}`
- `{"mode": "page_param", "page_param": "page", "page_size_param": "page_size", "page_size": 25, "has_more_path": "has_more", "max_pages": 10}`
- `{"mode": "offset_limit", "offset_param": "offset", "limit_param": "limit", "limit": 50, "max_pages": 10}`
- `{"mode": "cursor", "cursor_param": "cursor", "next_cursor_path": "next_cursor", "max_pages": 10}`
- `{"mode": "next_url", "next_url_path": "next", "max_pages": 10}`
- `{"mode": "next_selector", "next_selector": "a.next-page", "max_pages": 10}` (HTML)
- `{"mode": "next_button", "next_button_selector": "#next-btn", "wait_after_click_ms": 400, "max_pages": 10}` (Playwright)
- `{"mode": "infinite_scroll", "max_scrolls": 10, "scroll_pause_ms": 500, "item_count_selector": ".card"}` (Playwright)

### `filter_config` & `category_rules`
Supported operators: `equals`, `not_equals`, `contains`, `not_contains`, `regex`, `in`, `gt`, `gte`, `lt`, `lte`, `exists`. Use `"field": "*"` to match across all string fields.
```json
{
  "include_mode": "any",
  "include": [{ "field": "severity", "operator": "in", "value": ["High", "Critical"] }],
  "exclude": [{ "field": "status", "operator": "equals", "value": "Draft" }]
}
```
