import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from playwright.async_api import Browser, BrowserContext, Page, Playwright, Route, async_playwright

from app.config import get_settings
from app.logging_config import get_logger
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf

logger = get_logger(__name__)


class PlaywrightBrowserPool:
    """Shared Playwright Chromium browser instance with isolated bounded BrowserContexts."""

    def __init__(self) -> None:
        self._playwright: Playwright | None = None
        self._browser: Browser | None = None
        self._init_lock = asyncio.Lock()
        self._semaphore: asyncio.Semaphore | None = None

    async def _ensure_browser(self) -> Browser:
        if self._browser is not None and self._browser.is_connected():
            return self._browser
        async with self._init_lock:
            if self._browser is not None and self._browser.is_connected():
                return self._browser
            settings = get_settings()
            if self._semaphore is None:
                self._semaphore = asyncio.Semaphore(settings.playwright_max_concurrent_contexts)
            self._playwright = await async_playwright().start()
            self._browser = await self._playwright.chromium.launch(
                headless=settings.playwright_headless,
                args=[
                    "--disable-dev-shm-usage",
                    "--no-sandbox",
                    "--disable-gpu",
                ],
            )
            logger.info("playwright_browser_launched", headless=settings.playwright_headless)
            return self._browser

    @asynccontextmanager
    async def acquire_page(
        self,
        *,
        timeout_ms: int | None = None,
        user_agent: str | None = None,
        extra_headers: dict[str, str] | None = None,
    ) -> AsyncIterator[Page]:
        settings = get_settings()
        browser = await self._ensure_browser()
        assert self._semaphore is not None

        async with self._semaphore:
            context: BrowserContext = await browser.new_context(
                user_agent=user_agent or settings.default_user_agent,
                extra_http_headers=extra_headers or {},
                java_script_enabled=True,
                ignore_https_errors=False,
            )
            context.set_default_timeout(timeout_ms or settings.playwright_default_timeout_ms)

            async def _ssrf_route_guard(route: Route) -> None:
                req_url = route.request.url
                if req_url.startswith(("data:", "blob:", "about:")):
                    await route.continue_()
                    return
                try:
                    await async_validate_url_for_ssrf(req_url)
                except SSRFBlockedError:
                    logger.warning("playwright_ssrf_request_blocked", url=req_url)
                    await route.abort("blockedbyclient")
                    return
                await route.continue_()

            await context.route("**/*", _ssrf_route_guard)
            page = await context.new_page()
            try:
                yield page
            finally:
                await context.close()

    async def close(self) -> None:
        async with self._init_lock:
            if self._browser is not None:
                try:
                    await self._browser.close()
                except Exception:
                    pass
                self._browser = None
            if self._playwright is not None:
                try:
                    await self._playwright.stop()
                except Exception:
                    pass
                self._playwright = None


_browser_pool: PlaywrightBrowserPool | None = None


def get_browser_pool() -> PlaywrightBrowserPool:
    global _browser_pool
    if _browser_pool is None:
        _browser_pool = PlaywrightBrowserPool()
    return _browser_pool


async def close_browser_pool() -> None:
    global _browser_pool
    if _browser_pool is not None:
        await _browser_pool.close()
        _browser_pool = None
