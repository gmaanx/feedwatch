import os
import socket
import threading
import time
from collections.abc import AsyncIterator, Iterator
from typing import Any

# Configure test environment BEFORE importing app modules
os.environ["APP_ENV"] = "test"
os.environ["DATABASE_URL"] = (
    os.getenv("TEST_DATABASE_URL")
    or "postgresql+asyncpg://feedwatch:feedwatch_dev_password@127.0.0.1:5432/feedwatch_test"
)
os.environ["DATABASE_SYNC_URL"] = (
    os.getenv("TEST_DATABASE_SYNC_URL")
    or "postgresql+psycopg://feedwatch:feedwatch_dev_password@127.0.0.1:5432/feedwatch_test"
)
os.environ["ALLOW_LOCAL_FIXTURE_HOSTS"] = "true"
os.environ["ALLOWED_FIXTURE_HOSTS"] = "127.0.0.1,localhost"
os.environ["SECRET_KEY"] = "test_secret_key_for_feedwatch_automated_suite_64bytes_1234567890"
os.environ["AUTH_RATE_LIMIT_PER_MINUTE"] = "200"
os.environ["SENSITIVE_API_RATE_LIMIT_PER_MINUTE"] = "200"

import httpx
import pytest
import pytest_asyncio
import uvicorn
from sqlalchemy import text

from app.config import get_settings
from app.db.session import dispose_engine, get_session_factory
from app.extraction.browser_pool import close_browser_pool
from app.extraction.http_client import close_http_client
from app.fixtures.demo_site import FixtureState, create_demo_fixture_app
from app.main import create_app
from app.rss.cache import get_rss_cache
from app.scripts.seed_admin import seed_admin_user

get_settings.cache_clear()


def _find_free_port() -> int:
    with socket.socket(socket.AF_INET, socket.SOCK_STREAM) as s:
        s.bind(("127.0.0.1", 0))
        return int(s.getsockname()[1])


class _FixtureServerHandle:
    def __init__(self, base_url: str, state: FixtureState, server: uvicorn.Server, thread: threading.Thread) -> None:
        self.base_url = base_url
        self.state = state
        self._server = server
        self._thread = thread

    def stop(self) -> None:
        self._server.should_exit = True
        self._thread.join(timeout=5)


@pytest.fixture(scope="session")
def fixture_server() -> Iterator[_FixtureServerHandle]:
    port = _find_free_port()
    state = FixtureState()
    fixture_app, state = create_demo_fixture_app(state)
    config = uvicorn.Config(fixture_app, host="127.0.0.1", port=port, log_level="error")
    server = uvicorn.Server(config)
    thread = threading.Thread(target=server.run, daemon=True)
    thread.start()

    base_url = f"http://127.0.0.1:{port}"
    deadline = time.monotonic() + 10.0
    while time.monotonic() < deadline:
        try:
            r = httpx.get(f"{base_url}/robots.txt", timeout=1.0)
            if r.status_code == 200:
                break
        except Exception:
            time.sleep(0.05)
    handle = _FixtureServerHandle(base_url, state, server, thread)
    yield handle
    handle.stop()


@pytest_asyncio.fixture(scope="session", autouse=True)
async def _cleanup_async_pools() -> AsyncIterator[None]:
    yield
    await close_browser_pool()
    await close_http_client()
    await dispose_engine()


@pytest_asyncio.fixture(autouse=True)
async def clean_db(fixture_server: _FixtureServerHandle) -> AsyncIterator[None]:
    fixture_server.state.reset()
    get_rss_cache().invalidate_all()
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(
            text(
                """
                TRUNCATE TABLE
                    record_versions,
                    record_categories,
                    records,
                    quarantined_records,
                    collection_errors,
                    collection_runs,
                    rss_feeds,
                    source_configs,
                    sources,
                    categories,
                    scheduler_state,
                    system_settings,
                    users
                RESTART IDENTITY CASCADE
                """
            )
        )
        await session.commit()
    await seed_admin_user()
    yield


@pytest_asyncio.fixture
async def api_client() -> AsyncIterator[httpx.AsyncClient]:
    app = create_app()
    transport = httpx.ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as client:
        yield client


@pytest_asyncio.fixture
async def auth_headers(api_client: httpx.AsyncClient) -> dict[str, str]:
    settings = get_settings()
    resp = await api_client.post(
        "/api/auth/login",
        json={
            "username": settings.admin_username,
            "password": settings.admin_initial_password,
        },
    )
    assert resp.status_code == 200, resp.text
    token = resp.json()["access_token"]
    return {"Authorization": f"Bearer {token}"}


def make_api_source_payload(base_url: str, name: str = "Fixture API Source") -> dict[str, Any]:
    return {
        "name": name,
        "base_url": f"{base_url}/api/listings",
        "extraction_method": "api_json",
        "schedule_type": "interval",
        "interval_seconds": 300,
        "timeout_seconds": 15,
        "max_retries": 2,
        "rate_limit_rps": 20.0,
        "missing_threshold_runs": 2,
        "respect_robots_txt": True,
        "default_categories": ["Monitored"],
        "config": {
            "adapter_config": {"items_path": "items"},
            "field_mappings": {
                "id": {"source": "id", "type": "string", "required": True},
                "title": {"source": "title", "type": "string", "required": True},
                "url": {"source": "url", "type": "url"},
                "detail_api_url": {"source": "detail_api_url", "type": "url"},
                "category": {"source": "category", "type": "string"},
                "status": {"source": "status", "type": "string"},
                "severity": {"source": "severity", "type": "string"},
                "price": {"source": "price", "type": "float"},
                "published_at": {"source": "published_at", "type": "datetime"},
                "summary": {"source": "summary", "type": "string"},
                "scraped_epoch_volatile": {"source": "scraped_epoch_volatile", "type": "string"},
            },
            "identity_config": {"strategy": "field", "field": "id"},
            "pagination_config": {
                "mode": "page_param",
                "page_param": "page",
                "page_size_param": "page_size",
                "page_size": 3,
                "has_more_path": "has_more",
                "max_pages": 10,
            },
            "detail_config": {
                "enabled": True,
                "format": "json",
                "url_field": "detail_api_url",
                "max_concurrency": 3,
                "field_mappings": {
                    "author": {"source": "author", "type": "string"},
                    "region": {"source": "region", "type": "string"},
                    "full_body": {"source": "full_body", "type": "string"},
                },
            },
            "filter_config": {},
            "category_rules": [
                {"field": "severity", "operator": "equals", "value": "Critical", "category": "Urgent"}
            ],
            "volatile_fields": ["scraped_epoch_volatile"],
            "notes": "Controlled API fixture source",
        },
    }


def make_static_html_source_payload(
    base_url: str, name: str = "Fixture Static Table"
) -> dict[str, Any]:
    return {
        "name": name,
        "base_url": f"{base_url}/static/table",
        "extraction_method": "html_static",
        "schedule_type": "interval",
        "interval_seconds": 600,
        "timeout_seconds": 15,
        "max_retries": 2,
        "rate_limit_rps": 20.0,
        "missing_threshold_runs": 2,
        "respect_robots_txt": True,
        "default_categories": ["StaticTable"],
        "config": {
            "adapter_config": {
                "mode": "table",
                "table_selector": "#notices-table",
                "header_selector": "thead tr th",
                "row_selector": "tbody tr",
            },
            "field_mappings": {
                "id": {"source": "@col:record_id", "type": "string", "required": True},
                "title": {"source": "@col:title", "type": "string", "required": True},
                "url": {"source": "@col:title_url", "type": "url"},
                "category": {"source": "@col:category", "type": "string"},
                "status": {"source": "@col:status", "type": "string"},
                "published_at": {"source": "@col:published_at", "type": "datetime"},
                "summary": {"source": "@col:summary", "type": "string"},
            },
            "identity_config": {"strategy": "field", "field": "id"},
            "pagination_config": {
                "mode": "next_selector",
                "next_selector": "a.next-page",
                "max_pages": 10,
            },
            "detail_config": {
                "enabled": True,
                "format": "html",
                "url_field": "url",
                "max_concurrency": 3,
                "field_mappings": {
                    "author": {"source": ".author::text", "type": "string"},
                    "region": {"source": ".region::text", "type": "string"},
                    "full_body": {"source": ".full-body::text", "type": "string"},
                },
            },
            "filter_config": {},
            "category_rules": [],
            "volatile_fields": [],
            "notes": "Controlled static HTML table fixture",
        },
    }
