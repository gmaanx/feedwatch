import asyncio
from uuid import UUID

import pytest
from sqlalchemy import func, select

from app.db.models import CollectionError, QuarantinedRecord, Record, RecordVersion
from app.db.session import get_session_factory
from app.pipeline.identity import (
    IdentityConfigError,
    compute_content_hash,
    validate_identity_config,
)
from app.pipeline.ingest import run_source_collection
from app.pipeline.normalize import canonicalize_url, normalize_datetime, normalize_text
from tests.conftest import make_api_source_payload


def test_normalization_and_url_canonicalization():
    assert normalize_text("  Hello\u00a0  \t World\n\nFoo  ") == "Hello World Foo"
    dt = normalize_datetime("2026-11-05T16:15:00-05:00")
    assert dt is not None
    assert dt.isoformat() == "2026-11-05T21:15:00+00:00"

    canon = canonicalize_url(
        "HTTPS://Example.COM:443/Items/123/?b=2&utm_source=x&a=1#section",
    )
    assert canon == "https://example.com/Items/123?a=1&b=2"


def test_identity_forbids_row_position_and_hash_ignores_volatile_fields():
    for bad in ("row_index", "position", "index", "row_number"):
        with pytest.raises(IdentityConfigError):
            validate_identity_config({"strategy": bad})

    h1 = compute_content_hash(
        {"id": "1", "title": "Notice", "scraped_epoch_volatile": "2026-01-01T00:00:00Z"},
        title="Notice",
        summary="Sum",
        canonical_url="https://example.com/1",
        volatile_fields=["scraped_epoch_volatile"],
    )
    h2 = compute_content_hash(
        {"id": "1", "title": "Notice", "scraped_epoch_volatile": "2026-12-31T23:59:59Z"},
        title="Notice",
        summary="Sum",
        canonical_url="https://example.com/1",
        volatile_fields=["scraped_epoch_volatile"],
    )
    assert h1 == h2


@pytest.mark.asyncio
async def test_idempotent_collection_reordering_updates_versions_and_quarantine(
    api_client, auth_headers, fixture_server
):
    # Inject intra-run duplicate & invalid row
    fixture_server.state.inject_duplicate_id = "REC-1001"
    fixture_server.state.inject_invalid_row = True

    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    assert src_resp.status_code == 201, src_resp.text
    source_id = UUID(src_resp.json()["id"])

    factory = get_session_factory()

    # Run 1: 5 valid records, 1 duplicate skipped, 1 invalid quarantined
    async with factory() as session:
        run1 = await run_source_collection(session, source_id, trigger_type="manual")
    assert run1.status == "succeeded"
    assert run1.new_count == 5
    assert run1.duplicate_count == 1
    assert run1.invalid_count == 1
    assert run1.updated_count == 0

    async with factory() as session:
        quar_count = await session.scalar(select(func.count(QuarantinedRecord.id)))
        assert quar_count == 1

    # Run 2: Reorder rows completely and remove invalid/dup -> 0 new, 0 updated, 5 unchanged, no new versions!
    fixture_server.state.inject_duplicate_id = None
    fixture_server.state.inject_invalid_row = False
    fixture_server.state.items.reverse()

    async with factory() as session:
        run2 = await run_source_collection(session, source_id, trigger_type="manual")
    assert run2.new_count == 0
    assert run2.updated_count == 0
    assert run2.unchanged_count == 5

    # Run 3: Mutate one item -> exactly 1 updated record, version v2 with field diff!
    for item in fixture_server.state.items:
        if item["id"] == "REC-1002":
            item["status"] = "Superseded"
            item["summary"] = "Updated checklist with new Q4 compliance timelines."

    async with factory() as session:
        run3 = await run_source_collection(session, source_id, trigger_type="manual")
    assert run3.new_count == 0
    assert run3.updated_count == 1
    assert run3.unchanged_count == 4

    async with factory() as session:
        rec = await session.scalar(
            select(Record).where(Record.source_id == source_id, Record.external_id == "REC-1002")
        )
        assert rec is not None
        assert rec.version_count == 2
        assert rec.last_changed_at > rec.first_seen_at
        versions = (
            await session.execute(
                select(RecordVersion)
                .where(RecordVersion.record_id == rec.id)
                .order_by(RecordVersion.version_number.asc())
            )
        ).scalars().all()
        assert len(versions) == 2
        assert versions[1].diff_from_previous is not None
        assert versions[1].diff_from_previous["status"] == {
            "change": "modified",
            "old": "Published",
            "new": "Superseded",
        }


@pytest.mark.asyncio
async def test_partial_scrape_never_marks_missing_and_temporary_missing_recovers(
    api_client, auth_headers, fixture_server
):
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    source_id = UUID(src_resp.json()["id"])
    factory = get_session_factory()

    # Initial full scrape (5 items)
    async with factory() as session:
        r1 = await run_source_collection(session, source_id)
    assert r1.new_count == 5

    # Partial scrape: page 2 fails (only 3 items extracted) -> MUST NOT mark items 4-5 as missing!
    fixture_server.state.fail_page_number = 2
    async with factory() as session:
        r_partial = await run_source_collection(session, source_id)
    assert r_partial.status == "partial"
    assert r_partial.is_partial is True
    assert r_partial.missing_marked_count == 0

    async with factory() as session:
        missing_rows = await session.scalar(
            select(func.count(Record.id)).where(
                Record.source_id == source_id, Record.is_missing.is_(True)
            )
        )
        assert missing_rows == 0

    # Complete scrape with 1 item temporarily removed (missing_threshold_runs=2)
    fixture_server.state.fail_page_number = None
    removed_item = fixture_server.state.items.pop()

    # Miss #1 -> below threshold, still active
    async with factory() as session:
        r_miss1 = await run_source_collection(session, source_id)
    assert r_miss1.missing_marked_count == 0

    # Miss #2 -> reaches threshold, marked is_missing=True (not deleted!)
    async with factory() as session:
        r_miss2 = await run_source_collection(session, source_id)
    assert r_miss2.missing_marked_count == 1

    async with factory() as session:
        rec = await session.scalar(
            select(Record).where(
                Record.source_id == source_id, Record.external_id == removed_item["id"]
            )
        )
        assert rec is not None and rec.is_missing is True and rec.missing_since is not None

    # Item returns -> cleared without duplicating
    fixture_server.state.items.append(removed_item)
    async with factory() as session:
        await run_source_collection(session, source_id)

    async with factory() as session:
        rec = await session.scalar(
            select(Record).where(
                Record.source_id == source_id, Record.external_id == removed_item["id"]
            )
        )
        assert rec is not None and rec.is_missing is False and rec.missing_since is None
        total = await session.scalar(select(func.count(Record.id)).where(Record.source_id == source_id))
        assert total == 5


@pytest.mark.asyncio
async def test_concurrent_writes_prevent_duplicates_via_advisory_lock(
    api_client, auth_headers, fixture_server
):
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    source_id = UUID(src_resp.json()["id"])
    factory = get_session_factory()

    async def _run_one():
        async with factory() as session:
            return await run_source_collection(session, source_id, trigger_type="manual")

    run_a, run_b = await asyncio.gather(_run_one(), _run_one())
    assert run_a.status == "succeeded"
    assert run_b.status == "succeeded"

    async with factory() as session:
        total_records = await session.scalar(
            select(func.count(Record.id)).where(Record.source_id == source_id)
        )
        total_versions = await session.scalar(select(func.count(RecordVersion.id)))
        assert total_records == 5
        assert total_versions == 5


@pytest.mark.asyncio
async def test_empty_result_anomaly_logs_structure_changed_warning(
    api_client, auth_headers, fixture_server
):
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    source_id = UUID(src_resp.json()["id"])
    factory = get_session_factory()

    async with factory() as session:
        await run_source_collection(session, source_id)

    fixture_server.state.items.clear()
    async with factory() as session:
        await run_source_collection(session, source_id)

    async with factory() as session:
        anomaly = await session.scalar(
            select(CollectionError).where(
                CollectionError.source_id == source_id,
                CollectionError.category == "structure_changed",
            )
        )
        assert anomaly is not None
        assert "Empty-result anomaly" in anomaly.message
