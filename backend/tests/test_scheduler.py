import asyncio
import uuid
from datetime import UTC, datetime, timedelta
from uuid import UUID

import pytest
from sqlalchemy import select, update

from app.db.models import CollectionRun, Source
from app.db.session import (
    get_session_factory,
    release_source_session_lock,
    try_acquire_source_session_lock,
)
from app.pipeline.ingest import compute_next_run_at
from app.scheduler.engine import PersistentScheduler
from tests.conftest import make_api_source_payload, make_static_html_source_payload


def test_cron_and_interval_next_run_calculation():
    ref = datetime(2026, 12, 10, 10, 15, 0, tzinfo=UTC)
    src_interval = Source(
        name="a",
        slug="a",
        base_url="https://example.com",
        schedule_type="interval",
        interval_seconds=600,
    )
    assert compute_next_run_at(src_interval, ref) == datetime(2026, 12, 10, 10, 25, 0, tzinfo=UTC)

    src_cron = Source(
        name="b",
        slug="b",
        base_url="https://example.com",
        schedule_type="cron",
        cron_expression="0 */2 * * *",
    )
    assert compute_next_run_at(src_cron, ref) == datetime(2026, 12, 10, 12, 0, 0, tzinfo=UTC)


@pytest.mark.asyncio
async def test_overlapping_job_prevention_across_scheduler_instances(
    api_client, auth_headers, fixture_server
):
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    source_id = UUID(src_resp.json()["id"])

    factory = get_session_factory()
    # Hold the PostgreSQL advisory lock on connection A (simulating Worker 1 mid-job)
    async with factory() as holder_session:
        locked = await try_acquire_source_session_lock(holder_session, source_id)
        assert locked is True
        try:
            worker2 = PersistentScheduler(worker_id="worker-2")
            acquired, run = await worker2.execute_source_with_lock(source_id)
            assert acquired is False
            assert run is None
        finally:
            await release_source_session_lock(holder_session, source_id)

    # Once released, Worker 2 acquires lock and executes cleanly
    worker2 = PersistentScheduler(worker_id="worker-2")
    acquired, run = await worker2.execute_source_with_lock(source_id)
    assert acquired is True
    assert run is not None
    assert run.status == "succeeded"


@pytest.mark.asyncio
async def test_scheduler_restart_recovery_of_orphaned_running_jobs(
    api_client, auth_headers, fixture_server
):
    src_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_api_source_payload(fixture_server.base_url),
    )
    source_id = UUID(src_resp.json()["id"])

    factory = get_session_factory()
    orphan_id = uuid.uuid4()
    async with factory() as session:
        session.add(
            CollectionRun(
                id=orphan_id,
                source_id=source_id,
                correlation_id="crashed-worker-corr",
                trigger_type="scheduled",
                status="running",
                started_at=datetime.now(UTC) - timedelta(minutes=30),
            )
        )
        await session.commit()

    scheduler = PersistentScheduler(worker_id="restarted-worker")
    recovered = await scheduler.recover_stale_runs(stale_after_seconds=60)
    assert recovered == 1

    async with factory() as session:
        run = await session.get(CollectionRun, orphan_id)
        assert run is not None
        assert run.status == "failed"
        assert "Recovered orphaned" in (run.error_summary or "")


@pytest.mark.asyncio
async def test_per_source_isolation_failing_source_does_not_block_healthy_source(
    api_client, auth_headers, fixture_server
):
    bad_payload = make_api_source_payload(fixture_server.base_url, name="Broken Source")
    bad_payload["base_url"] = f"{fixture_server.base_url}/blocked/403"
    bad_resp = await api_client.post("/api/sources", headers=auth_headers, json=bad_payload)
    assert bad_resp.status_code == 201
    bad_id = UUID(bad_resp.json()["id"])

    good_resp = await api_client.post(
        "/api/sources",
        headers=auth_headers,
        json=make_static_html_source_payload(fixture_server.base_url, name="Healthy Static Source"),
    )
    assert good_resp.status_code == 201
    good_id = UUID(good_resp.json()["id"])

    # Make both sources immediately due
    factory = get_session_factory()
    past = datetime.now(UTC) - timedelta(seconds=10)
    async with factory() as session:
        await session.execute(update(Source).values(next_run_at=past))
        await session.commit()

    scheduler = PersistentScheduler(worker_id="isolation-worker")
    await scheduler.write_heartbeat("running")
    launched = await scheduler.poll_once()
    assert len(launched) == 2

    if scheduler._active_tasks:
        await asyncio.gather(*scheduler._active_tasks)

    async with factory() as session:
        bad_runs = (
            await session.execute(select(CollectionRun).where(CollectionRun.source_id == bad_id))
        ).scalars().all()
        good_runs = (
            await session.execute(select(CollectionRun).where(CollectionRun.source_id == good_id))
        ).scalars().all()
        assert len(bad_runs) == 1 and bad_runs[0].status == "failed"
        assert bad_runs[0].error_category == "access_denied"
        assert len(good_runs) == 1 and good_runs[0].status == "succeeded"
        assert good_runs[0].new_count == 5
