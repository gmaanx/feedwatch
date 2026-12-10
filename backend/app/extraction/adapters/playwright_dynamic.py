import asyncio
import json
import time
from typing import Any
from urllib.parse import urljoin

from bs4 import BeautifulSoup
from playwright.async_api import Response as PWResponse
from playwright.async_api import TimeoutError as PWTimeoutError

from app.extraction.adapters.base import (
    AdapterContext,
    BaseAdapter,
    extract_css_value,
    extract_json_path,
    get_field_source_expr,
    set_query_param,
)
from app.extraction.adapters.html_static import HtmlStaticAdapter
from app.extraction.browser_pool import get_browser_pool
from app.extraction.http_client import detect_access_block, get_http_client
from app.extraction.types import ErrorCategory, ExtractionError, ExtractionResult, RawExtractedItem
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf


class PlaywrightDynamicAdapter(BaseAdapter):
    """Priority 4 adapter using isolated Playwright contexts for JS/AJAX dynamic pages."""

    method_name = "playwright_dynamic"

    async def extract(self, ctx: AdapterContext) -> ExtractionResult:
        started = time.perf_counter()
        cfg = ctx.adapter_config or {}
        pag = ctx.pagination_config or {}
        http_client = ctx.http_client or get_http_client()

        target_url = str(cfg.get("endpoint_url") or ctx.base_url)
        try:
            validated_url = await async_validate_url_for_ssrf(target_url)
        except SSRFBlockedError as exc:
            raise ExtractionError(
                f"SSRF protection blocked URL: {exc}",
                category=ErrorCategory.ACCESS_DENIED,
                retryable=False,
            ) from exc

        if ctx.respect_robots_txt:
            allowed = await http_client.check_robots(validated_url)
            if not allowed:
                raise ExtractionError(
                    f"Collection disallowed by target robots.txt for {validated_url}",
                    category=ErrorCategory.ACCESS_DENIED,
                    retryable=False,
                )

        mode = str(cfg.get("mode") or ("table" if cfg.get("table_selector") else "list"))
        wait_until = str(cfg.get("wait_until", "networkidle"))
        wait_selector = cfg.get("wait_selector")
        wait_timeout_ms = int(cfg.get("wait_timeout_ms", int(ctx.timeout_seconds * 1000)))
        extra_wait_ms = int(cfg.get("extra_wait_ms", 0))
        intercept_substring = cfg.get("intercept_json_url_contains")
        items_path = str(cfg.get("items_path", ""))
        headers = dict(cfg.get("headers") or {})

        pag_mode = str(pag.get("mode", "none"))
        max_pages = max(1, min(int(pag.get("max_pages", 10)), 100))

        result = ExtractionResult()
        captured_json_payloads: list[tuple[str, Any]] = []

        pool = get_browser_pool()
        async with pool.acquire_page(
            timeout_ms=wait_timeout_ms,
            extra_headers=headers,
        ) as page:
            if intercept_substring:

                async def _on_response(response: PWResponse) -> None:
                    if str(intercept_substring) in response.url and response.status < 400:
                        try:
                            text = await response.text()
                            captured_json_payloads.append((response.url, json.loads(text)))
                        except Exception:
                            pass

                page.on("response", _on_response)

            try:
                nav_resp = await page.goto(
                    validated_url,
                    wait_until=wait_until,  # type: ignore[arg-type]
                    timeout=wait_timeout_ms,
                )
            except PWTimeoutError as exc:
                raise ExtractionError(
                    f"Browser navigation timed out after {wait_timeout_ms}ms for {validated_url}",
                    category=ErrorCategory.TIMEOUT,
                    retryable=True,
                ) from exc
            except Exception as exc:
                raise ExtractionError(
                    f"Browser navigation failed for {validated_url}: {exc}",
                    category=ErrorCategory.NETWORK_FAILURE,
                    retryable=True,
                ) from exc

            if nav_resp is not None:
                import httpx

                body_html = await page.content()
                block_reason = detect_access_block(
                    nav_resp.status, httpx.Headers(nav_resp.headers), body_html
                )
                if block_reason:
                    raise ExtractionError(
                        block_reason,
                        category=ErrorCategory.ACCESS_DENIED,
                        status_code=nav_resp.status,
                        retryable=False,
                    )

            if wait_selector:
                try:
                    await page.wait_for_selector(str(wait_selector), timeout=wait_timeout_ms)
                except PWTimeoutError as exc:
                    raise ExtractionError(
                        f"Timed out waiting for selector '{wait_selector}' on {validated_url}",
                        category=ErrorCategory.STRUCTURE_CHANGED,
                        retryable=False,
                    ) from exc

            if extra_wait_ms > 0:
                await page.wait_for_timeout(extra_wait_ms)

            # Infinite scroll or load_more expands the single DOM prior to extraction
            if pag_mode == "infinite_scroll":
                max_scrolls = max(1, min(int(pag.get("max_scrolls", 10)), 50))
                scroll_pause_ms = int(pag.get("scroll_pause_ms", 600))
                count_selector = str(
                    pag.get("item_count_selector")
                    or cfg.get("row_selector")
                    or cfg.get("item_selector")
                    or "tbody tr"
                )
                prev_count = await page.locator(count_selector).count()
                for _ in range(max_scrolls):
                    await page.evaluate("window.scrollTo(0, document.body.scrollHeight)")
                    await page.wait_for_timeout(scroll_pause_ms)
                    new_count = await page.locator(count_selector).count()
                    if new_count <= prev_count:
                        break
                    prev_count = new_count
                    if ctx.max_items and new_count >= ctx.max_items:
                        break

            elif pag_mode == "load_more":
                btn_selector = str(pag.get("load_more_selector", "button.load-more"))
                max_clicks = max(1, min(int(pag.get("max_clicks", 10)), 50))
                pause_ms = int(pag.get("wait_after_click_ms", 500))
                for _ in range(max_clicks):
                    btn = page.locator(btn_selector).first
                    if await btn.count() == 0 or not await btn.is_visible() or not await btn.is_enabled():
                        break
                    await btn.click()
                    await page.wait_for_timeout(pause_ms)

            # Multi-page loop (handles single page, next_button, or page_param)
            start_page = int(pag.get("start_page", 1))
            for page_index in range(1, max_pages + 1):
                if page_index > 1 and pag_mode == "page_param":
                    next_url = set_query_param(
                        validated_url,
                        str(pag.get("page_param", "page")),
                        start_page + page_index - 1,
                    )
                    try:
                        await page.goto(next_url, wait_until=wait_until, timeout=wait_timeout_ms)  # type: ignore[arg-type]
                        if wait_selector:
                            await page.wait_for_selector(str(wait_selector), timeout=wait_timeout_ms)
                    except Exception as exc:
                        result.is_partial = True
                        result.warnings.append(
                            f"Browser page {page_index} navigation failed: {exc}"
                        )
                        break

                result.pages_fetched += 1
                page_url = page.url

                if mode == "intercept_json":
                    page_items = self._drain_intercepted_json(
                        captured_json_payloads, items_path, ctx.field_mappings, page_url
                    )
                else:
                    html = await page.content()
                    soup = BeautifulSoup(html, "lxml")
                    page_items = HtmlStaticAdapter._extract_from_soup(
                        soup, page_url, cfg, ctx.field_mappings, mode
                    )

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

                if pag_mode == "next_button":
                    next_btn_sel = str(pag.get("next_button_selector", "button.next-page"))
                    pause_ms = int(pag.get("wait_after_click_ms", 400))
                    btn = page.locator(next_btn_sel).first
                    if (
                        await btn.count() == 0
                        or not await btn.is_visible()
                        or not await btn.is_enabled()
                    ):
                        break
                    prev_marker = await page.content()
                    await btn.click()
                    await page.wait_for_timeout(pause_ms)
                    if wait_selector:
                        try:
                            await page.wait_for_selector(
                                str(wait_selector), timeout=wait_timeout_ms
                            )
                        except PWTimeoutError:
                            result.is_partial = True
                            result.warnings.append(
                                f"Wait selector timed out after clicking next on page {page_index}"
                            )
                            break
                    if await page.content() == prev_marker and not captured_json_payloads:
                        break
                elif pag_mode == "page_param":
                    if not page_items:
                        break
                else:
                    break

        # Detail enrichment: HTTP-first unless detail_config.use_browser is explicitly true
        detail_cfg = ctx.detail_config or {}
        if detail_cfg.get("enabled") and result.items:
            if detail_cfg.get("use_browser"):
                await self._enrich_details_browser(result, ctx)
            else:
                d_retries, d_warnings, d_partial = await self.enrich_details_http(
                    result.items, ctx
                )
                result.retry_count += d_retries
                result.warnings.extend(d_warnings)
                if d_partial:
                    result.is_partial = True

        result.duration_ms = int((time.perf_counter() - started) * 1000)
        return result

    @staticmethod
    def _drain_intercepted_json(
        payloads: list[tuple[str, Any]],
        items_path: str,
        field_mappings: dict[str, Any],
        page_url: str,
    ) -> list[dict[str, Any]]:
        out: list[dict[str, Any]] = []
        while payloads:
            resp_url, payload = payloads.pop(0)
            raw_items = extract_json_path(payload, items_path) if items_path else payload
            if not isinstance(raw_items, list):
                continue
            for raw_obj in raw_items:
                if not isinstance(raw_obj, dict):
                    raw_obj = {"value": raw_obj}
                if not field_mappings:
                    out.append(dict(raw_obj))
                else:
                    mapped: dict[str, Any] = {}
                    for target_field, spec in field_mappings.items():
                        expr = get_field_source_expr(spec)
                        if expr:
                            val = extract_json_path(raw_obj, expr)
                            if (
                                val is not None
                                and isinstance(spec, dict)
                                and spec.get("type") == "url"
                            ):
                                val = urljoin(resp_url or page_url, str(val))
                            mapped[target_field] = val
                    out.append(mapped)
        return out

    @staticmethod
    async def _enrich_details_browser(result: ExtractionResult, ctx: AdapterContext) -> None:
        detail_cfg = ctx.detail_config or {}
        detail_mappings: dict[str, Any] = detail_cfg.get("field_mappings") or {}
        wait_selector = detail_cfg.get("wait_selector")
        timeout_ms = int(ctx.timeout_seconds * 1000)
        pool = get_browser_pool()
        concurrency = max(1, min(int(detail_cfg.get("max_concurrency", 2)), 4))
        sem = asyncio.Semaphore(concurrency)

        async def _visit(item: RawExtractedItem) -> None:
            if not item.detail_url:
                return
            async with sem:
                try:
                    async with pool.acquire_page(timeout_ms=timeout_ms) as page:
                        await page.goto(
                            item.detail_url, wait_until="domcontentloaded", timeout=timeout_ms
                        )
                        if wait_selector:
                            await page.wait_for_selector(str(wait_selector), timeout=timeout_ms)
                        soup = BeautifulSoup(await page.content(), "lxml")
                        for field_name, spec in detail_mappings.items():
                            expr = get_field_source_expr(spec)
                            if expr:
                                val = extract_css_value(soup, expr, item.detail_url)
                                if val is not None:
                                    item.data[field_name] = val
                except Exception as exc:
                    result.is_partial = True
                    result.warnings.append(
                        f"Browser detail fetch failed for {item.detail_url}: {exc}"
                    )

        await asyncio.gather(*(_visit(item) for item in result.items))
