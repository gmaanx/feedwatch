# Source Adapter Development Guide

FeedWatch enforces an **HTTP-first extraction hierarchy** so websites can be monitored cleanly without unnecessary headless browser overhead:

1. **Priority 1 — Official / Documented APIs** (`api_json`)
2. **Priority 2 — Permitted JSON / AJAX Endpoints** (`api_json` or `playwright_dynamic` with `mode: "intercept_json"`)
3. **Priority 3 — Server-Rendered HTML Tables & Listings** (`html_static`)
4. **Priority 4 — Playwright Dynamic Browser Rendering** (`playwright_dynamic`)

## Adding a Structurally Similar Website (Zero Core Engine Changes)

Adding a new site that exposes JSON, HTML tables, HTML lists, or JS-rendered listings requires **configuration only** through `POST /api/sources` or the Admin Dashboard (`Sources -> Add source`):

1. Run **Assess capability** (`POST /api/sources/assess`) on the target URL to check `robots.txt`, HTTP reachability, content type, and recommended extraction strategy.
2. Define `field_mappings`, a stable `identity_config` (`field`, `url`, or `composite` — never row position), `pagination_config`, and optional `detail_config` / `filter_config` / `category_rules`.
3. Run **Validate config** (`POST /api/sources/validate`) and **Test extraction** (`POST /api/sources/test-extract`) to preview normalized records before activating scheduled collection.

## Writing a Custom Python Site Adapter

If a target requires specialized parsing (for example, XML/SOAP responses or custom pagination signing), implement a subclass of `BaseAdapter` in `backend/app/extraction/adapters/`:

```python
from app.extraction.adapters.base import AdapterContext, BaseAdapter
from app.extraction.types import ExtractionResult, RawExtractedItem

class CustomXmlAdapter(BaseAdapter):
    method_name = "custom_xml"

    async def extract(self, ctx: AdapterContext) -> ExtractionResult:
        # Always use ctx.http_client or get_http_client() so SSRF,
        # redirect validation, robots.txt, rate limiting, and retries apply automatically.
        ...
```

Register the new adapter in `ADAPTER_REGISTRY` inside `backend/app/extraction/adapters/__init__.py` and add its identifier to `SourceCreate.extraction_method` in `backend/app/schemas/source.py`.

## Guardrails for Custom Adapters

- Always route network calls through `SafeHttpClient` or `PlaywrightBrowserPool` so SSRF checks, redirect validation, per-host rate limiting, and `robots.txt` policies are never bypassed.
- Never attempt to solve or bypass CAPTCHAs, WAF challenges, authentication gates, or paywalls. Raise `ExtractionError(..., category=ErrorCategory.ACCESS_DENIED)` with an honest reason.
- On partial multi-page failures (page 2+ fails after page 1 succeeds), set `result.is_partial = True` and append a warning rather than returning an incomplete list as complete; the pipeline will safely preserve existing records and skip missing-record marking.
