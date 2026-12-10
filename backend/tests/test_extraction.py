import pytest

from app.extraction.adapters import AdapterContext, get_adapter
from app.extraction.assessment import assess_source_capability
from app.extraction.types import ErrorCategory, ExtractionError


@pytest.mark.asyncio
async def test_api_json_pagination_and_detail_enrichment(fixture_server):
    adapter = get_adapter("api_json")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/api/listings",
        adapter_config={"items_path": "items"},
        field_mappings={
            "id": {"source": "id", "type": "string"},
            "title": {"source": "title", "type": "string"},
            "url": {"source": "url", "type": "url"},
            "detail_api_url": {"source": "detail_api_url", "type": "url"},
            "category": {"source": "category", "type": "string"},
        },
        pagination_config={
            "mode": "page_param",
            "page_param": "page",
            "page_size_param": "page_size",
            "page_size": 3,
            "has_more_path": "has_more",
            "max_pages": 5,
        },
        detail_config={
            "enabled": True,
            "format": "json",
            "url_field": "detail_api_url",
            "field_mappings": {
                "author": {"source": "author"},
                "full_body": {"source": "full_body"},
            },
        },
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert res.pages_fetched == 2
    assert len(res.items) == 5
    assert not res.is_partial
    assert res.items[0].data["author"] == "Release Engineering"
    assert "PostgreSQL 16.8 resolves" in res.items[0].data["full_body"]


@pytest.mark.asyncio
async def test_static_html_dynamic_table_pagination_and_details(fixture_server):
    adapter = get_adapter("html_static")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/static/table",
        adapter_config={
            "mode": "table",
            "table_selector": "#notices-table",
            "header_selector": "thead tr th",
            "row_selector": "tbody tr",
        },
        field_mappings={
            "id": {"source": "@col:record_id"},
            "title": {"source": "@col:title"},
            "url": {"source": "@col:title_url"},
            "category": {"source": "@col:category"},
            "summary": {"source": "@col:summary"},
        },
        pagination_config={"mode": "next_selector", "next_selector": "a.next-page", "max_pages": 5},
        detail_config={
            "enabled": True,
            "format": "html",
            "url_field": "url",
            "field_mappings": {
                "author": {"source": ".author::text"},
                "region": {"source": ".region::text"},
            },
        },
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert res.pages_fetched == 2
    assert len(res.items) == 5
    assert not res.is_partial
    assert res.items[0].data["id"] == "REC-1001"
    assert res.items[0].data["author"] == "Release Engineering"
    assert res.items[1].data["region"] == "EU"


@pytest.mark.asyncio
async def test_playwright_dynamic_ajax_table_and_next_button_pagination(fixture_server):
    adapter = get_adapter("playwright_dynamic")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/dynamic/table",
        adapter_config={
            "mode": "table",
            "table_selector": "#dynamic-notices",
            "wait_until": "networkidle",
            "wait_selector": "#table-body tr",
        },
        field_mappings={
            "id": {"source": "@col:record_id"},
            "title": {"source": "@col:title"},
            "url": {"source": "@col:title_url"},
            "category": {"source": "@col:category"},
        },
        pagination_config={
            "mode": "next_button",
            "next_button_selector": "#next-btn",
            "max_pages": 5,
            "wait_after_click_ms": 300,
        },
        detail_config={
            "enabled": True,
            "format": "html",
            "url_field": "url",
            "field_mappings": {"author": {"source": ".author::text"}},
        },
        timeout_seconds=20,
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert res.pages_fetched == 2
    assert len(res.items) == 5
    assert res.items[4].data["id"] == "REC-1005"
    assert res.items[0].data["author"] == "Release Engineering"


@pytest.mark.asyncio
async def test_playwright_infinite_scroll_extraction(fixture_server):
    adapter = get_adapter("playwright_dynamic")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/dynamic/scroll",
        adapter_config={
            "mode": "list",
            "item_selector": "li.listing-card",
            "wait_until": "networkidle",
            "wait_selector": "li.listing-card",
        },
        field_mappings={
            "id": {"source": ".rec-id::text"},
            "title": {"source": ".rec-title::text"},
            "url": {"source": ".rec-title::attr(href)"},
        },
        pagination_config={
            "mode": "infinite_scroll",
            "max_scrolls": 6,
            "scroll_pause_ms": 350,
            "item_count_selector": "li.listing-card",
        },
        timeout_seconds=20,
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert len(res.items) == 5
    assert {i.data["id"] for i in res.items} == {
        "REC-1001",
        "REC-1002",
        "REC-1003",
        "REC-1004",
        "REC-1005",
    }


@pytest.mark.asyncio
async def test_transient_503_retry_with_backoff_recovers(fixture_server):
    fixture_server.state.flaky_failures_remaining = 2
    adapter = get_adapter("api_json")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/flaky",
        adapter_config={"items_path": "items"},
        max_retries=3,
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert len(res.items) == 2
    assert res.retry_count == 2
    assert fixture_server.state.flaky_calls == 3


@pytest.mark.asyncio
async def test_partial_pagination_failure_marks_is_partial_and_keeps_page_1(fixture_server):
    fixture_server.state.fail_page_number = 2
    adapter = get_adapter("api_json")
    ctx = AdapterContext(
        base_url=f"{fixture_server.base_url}/api/listings",
        adapter_config={"items_path": "items"},
        pagination_config={
            "mode": "page_param",
            "page_param": "page",
            "page_size_param": "page_size",
            "page_size": 3,
            "has_more_path": "has_more",
        },
        max_retries=0,
        rate_limit_rps=30.0,
    )
    res = await adapter.extract(ctx)
    assert res.is_partial is True
    assert res.pages_fetched == 1
    assert len(res.items) == 3
    assert any("Pagination halted" in w for w in res.warnings)


@pytest.mark.asyncio
async def test_capability_assessment_and_honest_block_reporting(fixture_server):
    # JSON endpoint -> api_json
    api_assess = await assess_source_capability(f"{fixture_server.base_url}/api/listings")
    assert api_assess.reachable is True
    assert api_assess.recommended_method == "api_json"

    # Static HTML table -> html_static
    html_assess = await assess_source_capability(f"{fixture_server.base_url}/static/table")
    assert html_assess.reachable is True
    assert html_assess.recommended_method == "html_static"

    # Dynamic JS page -> api_json hint or playwright_dynamic
    dyn_assess = await assess_source_capability(f"{fixture_server.base_url}/dynamic/table")
    assert dyn_assess.reachable is True
    assert dyn_assess.recommended_method in {"api_json", "playwright_dynamic"}

    # robots.txt disallow -> blocked honestly
    robots_assess = await assess_source_capability(
        f"{fixture_server.base_url}/private-disallowed", respect_robots_txt=True
    )
    assert robots_assess.reachable is False
    assert robots_assess.robots_allowed is False
    assert "robots.txt" in (robots_assess.block_reason or "")
    assert len(robots_assess.suggested_alternatives) > 0

    # HTTP 403 -> blocked honestly
    b403 = await assess_source_capability(f"{fixture_server.base_url}/blocked/403")
    assert b403.reachable is False
    assert b403.http_status == 403
    assert "403" in (b403.block_reason or "")

    # CAPTCHA page -> never bypasses, reports reason
    captcha = await assess_source_capability(f"{fixture_server.base_url}/blocked/captcha")
    assert captcha.reachable is False
    assert "CAPTCHA" in (captcha.block_reason or "")

    # Direct extraction against CAPTCHA raises ACCESS_DENIED
    with pytest.raises(ExtractionError) as exc_info:
        await get_adapter("html_static").extract(
            AdapterContext(
                base_url=f"{fixture_server.base_url}/blocked/captcha",
                adapter_config={"mode": "list", "item_selector": "div"},
                max_retries=0,
            )
        )
    assert exc_info.value.category == ErrorCategory.ACCESS_DENIED
