# Real Public Data Demonstration (Mode B)

Because the client's actual target website URL, credentials, and field definitions have not been provided, FeedWatch separates demonstration into two explicit modes:
- **Mode A — Controlled Integration Fixture** (`backend/app/fixtures/demo_site.py`): Deterministic local server used exclusively for automated unit, integration, and acceptance testing. Never represented as client data.
- **Mode B — Verified Real Public Data Demonstration** (`backend/app/scripts/real_source_demo.py`): Live collection against an open, documented, public-domain government REST API.

## Selected Public Source

- **Publisher**: Office of the Federal Register (National Archives and Records Administration, U.S. Government)
- **Endpoint**: `https://www.federalregister.gov/api/v1/documents.json`
- **API Documentation**: `https://www.federalregister.gov/developers/documentation/api/v1`
- **Terms & Legal Status**: Official public-domain U.S. Government REST API designed explicitly for open programmatic access without authentication or scraping workarounds.
- **Automated Capability Verification**:
  - `reachable`: `true`
  - `http_status`: `200`
  - `content_type`: `application/json`
  - `robots_allowed`: `true` (checked live against `https://www.federalregister.gov/robots.txt`)
  - `recommended_method`: `api_json` (Priority 1 — Official API)

## Measured Live Execution Results (2026-12-10 UTC)

Executed via:
```bash
cd backend
python -m app.scripts.real_source_demo
```

| Verification Step | Observed Result |
|---|---|
| Run 1 (Initial live extraction & persistence) | `status: succeeded`, `extracted_count: 15`, `new_count: 15`, `invalid_count: 0`, `duration_ms: 447` |
| Run 2 (Idempotency check) | `status: succeeded`, `extracted_count: 15`, `new_count: 0`, `updated_count: 0`, `unchanged_count: 15` |
| Total persisted records in PostgreSQL | `15` |
| Generated RSS 2.0 feed (`us-federal-register-public-api.xml`) | `15` items, `xml_valid: true`, `xml_errors: []`, `feedparser_bozo: 0`, `feedparser_entries: 15`, ETag `"82b0a0416803d45f273f95180337585f"` |

### Sample Persisted Live Records
1. `2026-25041` — *National Pearl Harbor Remembrance Day, 2026* (`2026-12-09`)
2. `2026-25010` — *Regulatory Guide: Application and Testing of Onsite Emergency Alternating Current Power Sources in Production and Utilization Facilities* (`2026-12-09`)
3. `2026-25005` — *Information Collection: Licenses, Certifications, and Approvals for Nuclear Power Plants* (`2026-12-09`)
4. `2026-25000` — *Prediction Markets; Public Interest Determinations* (`2026-12-09`)
5. `2026-25042` — *Renaming Geographic Features in the State of California To Preserve the Legacy of American Icon John Wayne* (`2026-12-09`)

## Known Limitations of This Demo Source
- Federal Register documents are published on federal business days (not continuously every minute), so consecutive runs within the same hour naturally produce `0` new/updated records (useful for verifying idempotency, while mutation/version-diff tests are deterministically covered by Mode A).
- This demonstration proves live internet extraction, normalization, PostgreSQL persistence, and RSS 2.0 generation on a real public source; it does **not** substitute for testing against the client's actual target URL once supplied.
