# RSS 2.0 Usage Guide

FeedWatch publishes standards-compliant UTF-8 RSS 2.0 XML feeds backed strictly by persisted PostgreSQL records.

## Endpoint Format
- **Public feed**: `GET {APP_BASE_URL}/rss/{slug}.xml`
- **Private feed**: pass the revocable token either in the HTTP header `Authorization: Bearer fwf_...` (recommended so tokens do not appear in proxy URL logs) or via query parameter `?token=fwf_...` for RSS readers that do not support custom headers.

## Response Headers & Conditional Caching
Every RSS response returns:
- `Content-Type: application/rss+xml; charset=utf-8`
- `ETag: "<sha256-prefix>"`
- `Last-Modified: <RFC-2822 UTC timestamp>`

RSS readers sending `If-None-Match` or `If-Modified-Since` receive `304 Not Modified` with zero body transfer until a committed insert or update modifies records matching the feed. Cache entries are invalidated **only after PostgreSQL transactions commit**, preventing stale or dirty reads.

## Stable GUIDs & Update Publication Policies
Each record receives a deterministic persistent GUID (`urn:feedwatch:{source_id}:{sha256(external_id)[:32]}`) on initial insertion. Unchanged re-scrapes never alter GUIDs or `<pubDate>`.

Configure `update_policy` per feed:
1. **`keep_original`** *(default)*: Preserves original `<pubDate>` and `<guid>` even when a record updates. Best for quiet feeds where readers should not be re-alerted on minor edits.
2. **`bump_pubdate`**: Updates `<pubDate>` to `last_changed_at` when meaningful content changes while keeping the same `<guid>`.
3. **`new_entry_on_update`**: Appends `#v{version_count}` to `<guid>` and sets `<pubDate>` to `last_changed_at` when a new version is created, prompting RSS readers to display significant revisions as fresh items.

## Reader Compatibility & Safety
- All XML 1.0 illegal control characters (`0x00–0x08`, `0x0B–0x0C`, `0x0E–0x1F`, `0x7F`) are stripped prior to serialization.
- Special characters (`<`, `>`, `&`, `"`, `'`) are safely escaped by `lxml.etree`.
- Every `<link>` is validated as an absolute HTTP/HTTPS URL, and `<atom:link rel="self">` points to the canonical feed URL.
- Validated automatically in CI against both FeedWatch's strict XML validator and `feedparser` (standard Python RSS/Atom reader parser).
