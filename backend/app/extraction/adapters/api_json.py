import re
import time
from typing import Any
from urllib.parse import urljoin

from app.extraction.adapters.base import (
    AdapterContext,
    BaseAdapter,
    extract_json_path,
    get_field_source_expr,
)
from app.extraction.http_client import get_http_client
from app.extraction.types import ErrorCategory, ExtractionError, ExtractionResult, RawExtractedItem

_LINK_NEXT_RE = re.compile(r'<([^>]+)>\s*;\s*rel="next"')


class ApiJsonAdapter(BaseAdapter):
    """Priority 1 & 2 adapter for official APIs and permitted JSON/AJAX endpoints."""

    method_name = "api_json"

    async def extract(self, ctx: AdapterContext) -> ExtractionResult:
        started = time.perf_counter()
        http_client = ctx.http_client or get_http_client()

        cfg = ctx.adapter_config or {}
        pag = ctx.pagination_config or {}
        endpoint_url = str(cfg.get("endpoint_url") or ctx.base_url)
        method = str(cfg.get("method", "GET")).upper()
        headers = dict(cfg.get("headers") or {})
        headers.setdefault("Accept", "application/json")
        base_params = dict(cfg.get("query_params") or {})
        items_path = str(cfg.get("items_path", ""))

        pag_mode = str(pag.get("mode", "none"))
        max_pages = max(1, min(int(pag.get("max_pages", 20)), 200))

        result = ExtractionResult()
        current_url = endpoint_url
        page_num = int(pag.get("start_page", 1))
        offset = int(pag.get("start_offset", 0))
        limit = int(pag.get("limit", 50))
        cursor: str | None = pag.get("initial_cursor")
        seen_urls: set[str] = set()

        for page_index in range(1, max_pages + 1):
            req_url = current_url
            req_params = dict(base_params)

            if pag_mode == "page_param":
                page_param = str(pag.get("page_param", "page"))
                req_params[page_param] = page_num
                if pag.get("page_size_param") and pag.get("page_size"):
                    req_params[str(pag["page_size_param"])] = int(pag["page_size"])
            elif pag_mode == "offset_limit":
                req_params[str(pag.get("offset_param", "offset"))] = offset
                req_params[str(pag.get("limit_param", "limit"))] = limit
            elif pag_mode == "cursor" and cursor is not None:
                req_params[str(pag.get("cursor_param", "cursor"))] = cursor

            try:
                resp, retries = await http_client.request(
                    method,
                    req_url,
                    params=req_params if pag_mode != "next_url" or page_index == 1 else None,
                    headers=headers,
                    timeout=ctx.timeout_seconds,
                    max_retries=ctx.max_retries,
                    rate_limit_rps=ctx.rate_limit_rps,
                    respect_robots=ctx.respect_robots_txt,
                )
                result.retry_count += retries
            except ExtractionError as exc:
                if result.pages_fetched > 0:
                    result.is_partial = True
                    result.warnings.append(
                        f"Pagination halted at page {page_index}: {exc.message}"
                    )
                    break
                raise

            try:
                payload = resp.json()
            except ValueError as exc:
                if result.pages_fetched > 0:
                    result.is_partial = True
                    result.warnings.append(f"Invalid JSON on page {page_index}: {exc}")
                    break
                raise ExtractionError(
                    f"Expected JSON response from {req_url}, failed to parse: {exc}",
                    category=ErrorCategory.STRUCTURE_CHANGED,
                    status_code=resp.status_code,
                    retryable=False,
                ) from exc

            raw_items = extract_json_path(payload, items_path) if items_path else payload
            if raw_items is None:
                if page_index == 1:
                    raise ExtractionError(
                        f"Configured items_path '{items_path}' did not match JSON structure",
                        category=ErrorCategory.STRUCTURE_CHANGED,
                        details={"items_path": items_path},
                    )
                break

            if not isinstance(raw_items, list):
                raise ExtractionError(
                    f"Expected list at items_path '{items_path}', got {type(raw_items).__name__}",
                    category=ErrorCategory.STRUCTURE_CHANGED,
                )

            result.pages_fetched += 1
            if not raw_items:
                break

            for raw_obj in raw_items:
                if not isinstance(raw_obj, dict):
                    raw_obj = {"value": raw_obj}
                mapped = self._map_item(raw_obj, ctx.field_mappings, str(resp.url))
                detail_url = None
                detail_field = (ctx.detail_config or {}).get("url_field")
                if detail_field and mapped.get(detail_field):
                    detail_url = urljoin(ctx.base_url, str(mapped[detail_field]))
                result.items.append(
                    RawExtractedItem(
                        data=mapped,
                        source_url=str(resp.url),
                        detail_url=detail_url,
                        page_number=page_index,
                    )
                )
                if ctx.max_items and len(result.items) >= ctx.max_items:
                    break

            if ctx.max_items and len(result.items) >= ctx.max_items:
                break

            # Determine next page
            if pag_mode == "none":
                break
            elif pag_mode == "page_param":
                total_pages_path = pag.get("total_pages_path")
                has_more_path = pag.get("has_more_path")
                if total_pages_path:
                    total_pages = extract_json_path(payload, str(total_pages_path))
                    if isinstance(total_pages, int) and page_num >= total_pages:
                        break
                if has_more_path:
                    has_more = extract_json_path(payload, str(has_more_path))
                    if not has_more:
                        break
                page_size = pag.get("page_size")
                if page_size and len(raw_items) < int(page_size):
                    break
                page_num += 1
            elif pag_mode == "offset_limit":
                if len(raw_items) < limit:
                    break
                offset += limit
            elif pag_mode == "cursor":
                next_cursor_path = str(pag.get("next_cursor_path", "next_cursor"))
                next_cursor = extract_json_path(payload, next_cursor_path)
                if not next_cursor or str(next_cursor) == str(cursor):
                    break
                cursor = str(next_cursor)
            elif pag_mode == "next_url":
                next_url_path = pag.get("next_url_path")
                next_url = (
                    extract_json_path(payload, str(next_url_path)) if next_url_path else None
                )
                if not next_url:
                    link_hdr = resp.headers.get("link") or ""
                    m = _LINK_NEXT_RE.search(link_hdr)
                    if m:
                        next_url = m.group(1)
                if not next_url:
                    break
                next_abs = urljoin(str(resp.url), str(next_url))
                if next_abs in seen_urls:
                    break
                seen_urls.add(next_abs)
                current_url = next_abs
            else:
                break

        detail_retries, detail_warnings, detail_partial = await self.enrich_details_http(
            result.items, ctx
        )
        result.retry_count += detail_retries
        result.warnings.extend(detail_warnings)
        if detail_partial:
            result.is_partial = True

        result.duration_ms = int((time.perf_counter() - started) * 1000)
        return result

    @staticmethod
    def _map_item(
        raw_obj: dict[str, Any],
        field_mappings: dict[str, Any],
        source_url: str,
    ) -> dict[str, Any]:
        if not field_mappings:
            return dict(raw_obj)
        mapped: dict[str, Any] = {}
        for target_field, spec in field_mappings.items():
            expr = get_field_source_expr(spec)
            if not expr:
                continue
            val = extract_json_path(raw_obj, expr)
            if val is not None and isinstance(spec, dict) and spec.get("type") == "url":
                val = urljoin(source_url, str(val))
            mapped[target_field] = val
        return mapped
