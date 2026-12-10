import time
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup, Tag

from app.extraction.adapters.base import (
    AdapterContext,
    BaseAdapter,
    extract_css_value,
    extract_table_rows,
    get_field_source_expr,
    set_query_param,
)
from app.extraction.http_client import get_http_client
from app.extraction.types import ErrorCategory, ExtractionError, ExtractionResult, RawExtractedItem


class HtmlStaticAdapter(BaseAdapter):
    """Priority 3 adapter for server-rendered HTML tables and listing pages."""

    method_name = "html_static"

    async def extract(self, ctx: AdapterContext) -> ExtractionResult:
        started = time.perf_counter()
        http_client = ctx.http_client or get_http_client()

        cfg = ctx.adapter_config or {}
        pag = ctx.pagination_config or {}
        mode = str(cfg.get("mode") or ("table" if cfg.get("table_selector") else "list"))
        headers = dict(cfg.get("headers") or {})
        base_params = dict(cfg.get("query_params") or {})

        pag_mode = str(pag.get("mode", "none"))
        max_pages = max(1, min(int(pag.get("max_pages", 20)), 200))
        page_num = int(pag.get("start_page", 1))
        current_url = str(cfg.get("endpoint_url") or ctx.base_url)
        visited_urls: set[str] = set()

        result = ExtractionResult()

        for page_index in range(1, max_pages + 1):
            req_url = current_url
            req_params = dict(base_params) if page_index == 1 else {}
            if pag_mode == "page_param":
                req_url = set_query_param(current_url, str(pag.get("page_param", "page")), page_num)

            if req_url in visited_urls:
                break
            visited_urls.add(req_url)

            try:
                resp, retries = await http_client.request(
                    "GET",
                    req_url,
                    params=req_params or None,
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
                        f"HTML pagination halted at page {page_index}: {exc.message}"
                    )
                    break
                raise

            soup = BeautifulSoup(resp.text, "lxml")
            page_url = str(resp.url)
            page_items = self._extract_from_soup(soup, page_url, cfg, ctx.field_mappings, mode)
            result.pages_fetched += 1

            for mapped in page_items:
                detail_url = None
                detail_field = (ctx.detail_config or {}).get("url_field", "url")
                if detail_field and mapped.get(detail_field):
                    detail_url = urljoin(page_url, str(mapped[detail_field]))
                result.items.append(
                    RawExtractedItem(
                        data=mapped,
                        source_url=page_url,
                        detail_url=detail_url,
                        page_number=page_index,
                    )
                )
                if ctx.max_items and len(result.items) >= ctx.max_items:
                    break

            if ctx.max_items and len(result.items) >= ctx.max_items:
                break

            if pag_mode == "none":
                break
            elif pag_mode == "next_selector":
                next_sel = str(pag.get("next_selector", "a[rel='next'], a.next-page"))
                next_node = soup.select_one(next_sel)
                if not next_node or not next_node.get("href"):
                    break
                current_url = urljoin(page_url, str(next_node["href"]))
            elif pag_mode == "page_param":
                if not page_items:
                    break
                page_num += 1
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
    def _extract_from_soup(
        soup: BeautifulSoup,
        page_url: str,
        cfg: dict[str, Any],
        field_mappings: dict[str, Any],
        mode: str,
    ) -> list[dict[str, Any]]:
        extracted: list[dict[str, Any]] = []
        if mode == "table":
            table_rows = extract_table_rows(
                soup,
                table_selector=str(cfg.get("table_selector", "table")),
                header_selector=str(cfg.get("header_selector", "thead tr th")),
                row_selector=str(cfg.get("row_selector", "tbody tr")),
                base_url=page_url,
            )
            for row_dict, row_tag in table_rows:
                if not field_mappings:
                    extracted.append(row_dict)
                    continue
                item_data = _map_html_node(row_tag, row_dict, field_mappings, page_url)
                extracted.append(item_data)
            return extracted

        item_selector = cfg.get("item_selector")
        if not item_selector:
            raise ExtractionError(
                "html_static list mode requires 'item_selector' in adapter_config",
                category=ErrorCategory.INVALID_CONFIGURATION,
            )
        nodes = soup.select(str(item_selector))
        for node in nodes:
            item_data = _map_html_node(node, {}, field_mappings, page_url)
            extracted.append(item_data)
        return extracted


def _map_html_node(
    node: Tag,
    row_dict: dict[str, Any],
    field_mappings: dict[str, Any],
    page_url: str,
) -> dict[str, Any]:
    mapped: dict[str, Any] = {}
    for target_field, spec in field_mappings.items():
        expr = get_field_source_expr(spec)
        if not expr:
            continue
        if expr.startswith("@col:"):
            col_key = expr[5:].strip()
            mapped[target_field] = row_dict.get(col_key)
        else:
            mapped[target_field] = extract_css_value(node, expr, page_url)
    return mapped
