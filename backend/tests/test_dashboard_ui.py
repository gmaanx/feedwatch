"""Playwright End-to-End Dashboard Workflow Verification (Section 15)."""

import functools
import http.server
import socket
import threading
import time
from pathlib import Path

import httpx
import pytest
import uvicorn
from playwright.async_api import async_playwright

from app.config import get_settings
from app.db.session import dispose_engine
from app.main import create_app
from tests.conftest import make_api_source_payload

FRONTEND_DIST = Path(__file__).resolve().parents[2] / "frontend" / "dist"


def _free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _SpaRequestHandler(http.server.SimpleHTTPRequestHandler):
    def do_GET(self) -> None:
        rel = self.path.split("?", 1)[0].lstrip("/")
        candidate = Path(self.directory) / rel
        if not rel or not candidate.exists() or candidate.is_dir():
            self.path = "/index.html"
        super().do_GET()

    def log_message(self, format: str, *args: object) -> None:  # noqa: A002
        return


@pytest.mark.asyncio
async def test_dashboard_login_navigation_and_record_diff_workflow(fixture_server):
    if not (FRONTEND_DIST / "index.html").exists():
        pytest.skip("frontend/dist not built; run `npm run build` in frontend/")

    api_port = _free_port()
    ui_port = _free_port()

    # Configure CORS to allow the ephemeral UI origin
    import os

    os.environ["CORS_ORIGINS"] = f"http://127.0.0.1:{ui_port},http://localhost:{ui_port}"
    get_settings.cache_clear()
    await dispose_engine()

    api_app = create_app()
    api_server = uvicorn.Server(
        uvicorn.Config(api_app, host="127.0.0.1", port=api_port, log_level="error")
    )
    api_thread = threading.Thread(target=api_server.run, daemon=True)
    api_thread.start()

    handler = functools.partial(_SpaRequestHandler, directory=str(FRONTEND_DIST))
    httpd = http.server.ThreadingHTTPServer(("127.0.0.1", ui_port), handler)
    ui_thread = threading.Thread(target=httpd.serve_forever, daemon=True)
    ui_thread.start()

    api_base = f"http://127.0.0.1:{api_port}"
    ui_base = f"http://127.0.0.1:{ui_port}"

    try:
        # Wait for API ready
        for _ in range(100):
            try:
                if httpx.get(f"{api_base}/healthz", timeout=1.0).status_code == 200:
                    break
            except Exception:
                time.sleep(0.05)

        # Seed real data through API so dashboard renders genuine backend records, versions & feeds
        settings = get_settings()
        login = httpx.post(
            f"{api_base}/api/auth/login",
            json={"username": settings.admin_username, "password": settings.admin_initial_password},
        )
        assert login.status_code == 200
        headers = {"Authorization": f"Bearer {login.json()['access_token']}"}

        src = httpx.post(
            f"{api_base}/api/sources",
            headers=headers,
            json=make_api_source_payload(fixture_server.base_url, name="Dashboard UI Source"),
        )
        assert src.status_code == 201
        src_id = src.json()["id"]
        assert httpx.post(f"{api_base}/api/sources/{src_id}/run", headers=headers).status_code == 200

        # Trigger a version update so Record Detail diff viewer is verified live
        fixture_server.state.items[0]["summary"] = "Updated summary verified in Playwright UI."
        assert httpx.post(f"{api_base}/api/sources/{src_id}/run", headers=headers).status_code == 200

        assert (
            httpx.post(
                f"{api_base}/api/rss-feeds",
                headers=headers,
                json={
                    "name": "UI Verified Feed",
                    "slug": "ui-verified-feed",
                    "title": "UI Verified RSS Feed",
                },
            ).status_code
            == 201
        )

        # Launch Playwright browser pointing API requests at our live ephemeral API port
        async with async_playwright() as p:
            browser = await p.chromium.launch(headless=True)
            context = await browser.new_context()

            # Rewrite relative /api and /readyz calls from built frontend to live api_base
            async def _proxy_api(route):
                url = route.request.url
                if url.startswith(f"{ui_base}/api/") or url.startswith(f"{ui_base}/readyz"):
                    target = url.replace(ui_base, api_base, 1)
                    resp = await context.request.fetch(
                        target,
                        method=route.request.method,
                        headers=route.request.headers,
                        data=route.request.post_data,
                    )
                    await route.fulfill(response=resp)
                else:
                    await route.continue_()

            await context.route("**/*", _proxy_api)
            page = await context.new_page()

            console_errors: list[str] = []
            page_errors: list[str] = []
            page.on(
                "console",
                lambda msg: console_errors.append(msg.text) if msg.type == "error" else None,
            )
            page.on("pageerror", lambda err: page_errors.append(str(err)))

            # 1. Sign in via Login Page
            await page.goto(f"{ui_base}/login", wait_until="networkidle")
            await page.fill("#login-username", settings.admin_username)
            await page.fill("#login-password", settings.admin_initial_password)
            await page.click('button[type="submit"]')
            await page.wait_for_selector("h1:has-text('Operations overview')", timeout=10000)

            # 2. Verify Overview displays real persisted data
            await page.wait_for_selector("main >> text=Dashboard UI Source", timeout=10000)

            # 3. Navigate through all required operational pages
            await page.click("nav a:has-text('Sources')")
            await page.wait_for_selector("h1:has-text('Monitored sources')")
            await page.wait_for_selector("main >> text=Dashboard UI Source", timeout=10000)

            await page.click("nav a:has-text('Records')")
            await page.wait_for_selector("h1:has-text('Collected records')")
            await page.click("a:has-text('PostgreSQL 16.8')")
            await page.wait_for_selector("h2:has-text('Field-level version diff')")
            await page.wait_for_selector(
                "main >> text=Updated summary verified in Playwright UI.", timeout=10000
            )

            await page.click("nav a:has-text('RSS feeds')")
            await page.wait_for_selector("h1:has-text('RSS 2.0 feeds')")
            await page.wait_for_selector("main >> text=UI Verified Feed", timeout=10000)
            await page.click("button:has-text('Preview')")
            await page.wait_for_selector("text=RSS 2.0 XML valid", timeout=10000)

            await page.click("nav a:has-text('Scheduler')")
            await page.wait_for_selector("h1:has-text('Scheduler')")

            await page.click("nav a:has-text('Collection runs')")
            await page.wait_for_selector("h1:has-text('Collection run history')")
            await page.wait_for_selector("main table >> text=Dashboard UI Source", timeout=10000)

            await page.click("nav a:has-text('Error logs')")
            await page.wait_for_selector("h1:has-text('Error logs')")

            await page.click("nav a:has-text('Settings')")
            await page.wait_for_selector("h1:has-text('System settings')")
            await page.wait_for_selector("main >> text=Connected", timeout=10000)

            await context.unroute_all(behavior="ignoreErrors")
            await browser.close()

            assert page_errors == [], f"Uncaught page errors: {page_errors}"
            assert console_errors == [], f"Console errors: {console_errors}"
    finally:
        api_server.should_exit = True
        httpd.shutdown()
        api_thread.join(timeout=5)
        ui_thread.join(timeout=5)
        await dispose_engine()
