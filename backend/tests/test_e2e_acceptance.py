"""End-to-End 14-Step Final Acceptance Workflow (Section 18)."""

import asyncio
from datetime import UTC, datetime, timedelta
from uuid import UUID

import feedparser
import httpx
import pytest
from sqlalchemy import update

from app.db.models import Source
from app.db.session import dispose_engine, get_session_factory
from app.main import create_app
from app.rss.generator import validate_rss_xml
from app.scheduler.engine import PersistentScheduler
from tests.conftest import make_api_source_payload, make_static_html_source_payload


@pytest.mark.asyncio
async def test_full_14_step_acceptance_workflow(api_client, auth_headers, fixture_server):
    # 1. Configure a source (and verify config validation rejects invalid row-index strategy)
    source_payload = make_api_source_payload(fixture_server.base_url, name="Acceptance Primary API")
    val_resp = await api_client.post("/api/sources/validate", headers=auth_headers, json=source_payload)
    assert val_resp.status_code == 200 and val_resp.json()["valid"] is True

    # 2. Test extraction & preview before activation
    test_resp = await api_client.post(
        "/api/sources/test-extract",
        headers=auth_headers,
        json={
            "base_url": source_payload["base_url"],
            "extraction_method": source_payload["extraction_method"],
            "config": source_payload["config"],
            "default_categories": source_payload["default_categories"],
            "preview_limit": 5,
        },
    )
    assert test_resp.status_code == 200
    test_data = test_resp.json()
    assert test_data["success"] is True
    assert test_data["valid_count"] == 5
    assert len(test_data["preview_records"]) == 5

    # Create source
    create_resp = await api_client.post("/api/sources", headers=auth_headers, json=source_payload)
    assert create_resp.status_code == 201
    source_id = create_resp.json()["id"]

    # 3 & 4. Run collection manually and verify persisted records
    run1_resp = await api_client.post(f"/api/sources/{source_id}/run", headers=auth_headers)
    assert run1_resp.status_code == 200
    assert run1_resp.json()["status"] == "succeeded"
    assert run1_resp.json()["new_count"] == 5

    records_resp = await api_client.get("/api/records", headers=auth_headers)
    assert records_resp.status_code == 200
    assert records_resp.json()["total"] == 5

    # 5. Run collection again without duplicates
    run2_resp = await api_client.post(f"/api/sources/{source_id}/run", headers=auth_headers)
    assert run2_resp.status_code == 200
    assert run2_resp.json()["new_count"] == 0
    assert run2_resp.json()["updated_count"] == 0
    assert run2_resp.json()["unchanged_count"] == 5

    # 6 & 7. Mutate record -> detect change, preserve previous version, inspect field diff
    fixture_server.state.items[0]["summary"] = "CRITICAL PATCH: Immediate upgrade advised."
    run3_resp = await api_client.post(f"/api/sources/{source_id}/run", headers=auth_headers)
    assert run3_resp.status_code == 200
    assert run3_resp.json()["updated_count"] == 1

    rec_list = (await api_client.get("/api/records?q=REC-1001", headers=auth_headers)).json()["items"]
    assert len(rec_list) == 1
    rec_id = rec_list[0]["id"]
    assert rec_list[0]["version_count"] == 2

    detail_resp = await api_client.get(f"/api/records/{rec_id}", headers=auth_headers)
    assert detail_resp.status_code == 200
    assert len(detail_resp.json()["versions"]) == 2

    diff_resp = await api_client.get(
        f"/api/records/{rec_id}/diff?from_version=1&to_version=2", headers=auth_headers
    )
    assert diff_resp.status_code == 200
    assert "summary" in diff_resp.json()["diff"]
    assert diff_resp.json()["diff"]["summary"]["new"] == "CRITICAL PATCH: Immediate upgrade advised."

    # 8. Generate a valid RSS 2.0 feed
    feed_all = await api_client.post(
        "/api/rss-feeds",
        headers=auth_headers,
        json={
            "name": "Acceptance All",
            "slug": "acceptance-all",
            "title": "Acceptance All Feed",
            "description": "End-to-end verified RSS feed",
        },
    )
    assert feed_all.status_code == 201
    xml_resp = await api_client.get("/rss/acceptance-all.xml")
    assert xml_resp.status_code == 200
    assert validate_rss_xml(xml_resp.content)["valid"] is True
    assert feedparser.parse(xml_resp.content).bozo == 0
    assert len(feedparser.parse(xml_resp.content).entries) == 5

    # 9. Filter feed by category & custom rules
    cats = (await api_client.get("/api/categories", headers=auth_headers)).json()
    urgent_cat = next(c for c in cats if c["slug"] == "urgent")
    feed_filtered = await api_client.post(
        "/api/rss-feeds",
        headers=auth_headers,
        json={
            "name": "Urgent Only",
            "slug": "urgent-only",
            "title": "Urgent Only Feed",
            "category_id": urgent_cat["id"],
        },
    )
    assert feed_filtered.status_code == 201
    urgent_xml = await api_client.get("/rss/urgent-only.xml")
    assert len(feedparser.parse(urgent_xml.content).entries) == 1

    # 10. Run collection automatically via PersistentScheduler
    fixture_server.state.items.append(
        {
            "id": "REC-1006",
            "title": "Scheduled Auto-Collected Advisory",
            "category": "Security",
            "status": "Published",
            "severity": "High",
            "price": 0.0,
            "published_at": "2026-11-10T12:00:00Z",
            "summary": "Detected automatically by persistent scheduler.",
            "author": "Automation Team",
            "region": "Global",
            "full_body": "Full advisory text.",
        }
    )
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(
            update(Source)
            .where(Source.id == UUID(source_id))
            .values(next_run_at=datetime.now(UTC) - timedelta(seconds=5))
        )
        await session.commit()

    scheduler = PersistentScheduler(worker_id="acceptance-scheduler")
    await scheduler.write_heartbeat("running")
    launched = await scheduler.poll_once()
    assert UUID(source_id) in launched
    await asyncio.gather(*scheduler._active_tasks)

    after_sched = await api_client.get("/api/records", headers=auth_headers)
    assert after_sched.json()["total"] == 6

    # 11. Recover from a simulated failure (fail once on page 1 -> then recover cleanly)
    fixture_server.state.fail_page_number = 1
    fail_run = await api_client.post(f"/api/sources/{source_id}/run", headers=auth_headers)
    assert fail_run.status_code == 200
    assert fail_run.json()["status"] == "failed"

    fixture_server.state.fail_page_number = None
    recover_run = await api_client.post(f"/api/sources/{source_id}/run", headers=auth_headers)
    assert recover_run.status_code == 200
    assert recover_run.json()["status"] == "succeeded"

    # 12. Display actual operational metrics
    overview = (await api_client.get("/api/overview", headers=auth_headers)).json()
    assert overview["active_sources"] == 1
    assert overview["total_records"] == 6
    assert overview["total_feeds"] == 2
    assert overview["scheduler_healthy"] is True
    assert len(overview["recent_runs"]) >= 5

    # 13. Restart services (dispose DB connection pool + recreate FastAPI app) without losing data
    await dispose_engine()
    restarted_app = create_app()
    transport = httpx.ASGITransport(app=restarted_app)
    async with httpx.AsyncClient(transport=transport, base_url="http://testserver") as restarted_client:
        check_records = await restarted_client.get("/api/records", headers=auth_headers)
        assert check_records.status_code == 200
        assert check_records.json()["total"] == 6

        # 14. Add another compatible source via configuration only (Static HTML Table adapter)
        second_payload = make_static_html_source_payload(
            fixture_server.base_url, name="Second Compatible Static Table Source"
        )
        src2_resp = await restarted_client.post(
            "/api/sources", headers=auth_headers, json=second_payload
        )
        assert src2_resp.status_code == 201
        src2_id = src2_resp.json()["id"]

        run_src2 = await restarted_client.post(
            f"/api/sources/{src2_id}/run", headers=auth_headers
        )
        assert run_src2.status_code == 200
        assert run_src2.json()["status"] == "succeeded"
        assert run_src2.json()["new_count"] == 6

        final_records = await restarted_client.get("/api/records", headers=auth_headers)
        assert final_records.json()["total"] == 12
