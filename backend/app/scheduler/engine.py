import asyncio
import socket
import uuid
from datetime import UTC, datetime, timedelta

from sqlalchemy import select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert

from app.config import get_settings
from app.db.models import CollectionError, CollectionRun, SchedulerState, Source
from app.db.session import (
    get_session_factory,
    release_source_session_lock,
    try_acquire_source_session_lock,
)
from app.extraction.types import ErrorCategory
from app.logging_config import get_logger
from app.pipeline.ingest import compute_next_run_at, run_source_collection

logger = get_logger(__name__)


class PersistentScheduler:
    """PostgreSQL-coordinated scheduler supporting intervals, cron, crash recovery, and multi-instance lock isolation."""

    def __init__(self, worker_id: str | None = None) -> None:
        settings = get_settings()
        self.worker_id = worker_id or f"worker-{socket.gethostname()}-{uuid.uuid4().hex[:8]}"
        self.hostname = socket.gethostname()
        self.poll_interval = max(1, settings.scheduler_poll_interval_seconds)
        self.heartbeat_interval = max(2, settings.scheduler_heartbeat_interval_seconds)
        self.max_concurrent_jobs = max(1, settings.scheduler_max_concurrent_jobs)
        self.default_job_timeout = max(15, settings.scheduler_default_job_timeout_seconds)
        self.stale_run_timeout = max(30, settings.scheduler_stale_run_timeout_seconds)

        self._stop_event = asyncio.Event()
        self._sem = asyncio.Semaphore(self.max_concurrent_jobs)
        self._active_tasks: set[asyncio.Task[None]] = set()
        self._jobs_executed_total = 0
        self._started_at = datetime.now(UTC)

    async def recover_stale_runs(self, stale_after_seconds: int | None = None) -> int:
        """Mark abandoned 'running' jobs whose advisory lock is not held as failed after a crash/restart."""
        cutoff_secs = stale_after_seconds if stale_after_seconds is not None else self.stale_run_timeout
        cutoff = datetime.now(UTC) - timedelta(seconds=cutoff_secs)
        factory = get_session_factory()
        recovered = 0

        async with factory() as session:
            stale_runs = (
                await session.execute(
                    select(CollectionRun).where(
                        CollectionRun.status == "running",
                        CollectionRun.started_at <= cutoff,
                    )
                )
            ).scalars().all()

            for run in stale_runs:
                # Only recover if NO live worker currently holds the advisory lock for this source
                locked = await try_acquire_source_session_lock(session, run.source_id)
                if not locked:
                    continue
                try:
                    now = datetime.now(UTC)
                    run.status = "failed"
                    run.finished_at = now
                    run.duration_ms = int((now - run.started_at).total_seconds() * 1000)
                    run.error_category = ErrorCategory.TIMEOUT.value
                    run.error_summary = (
                        "Recovered orphaned running job after scheduler restart/crash"
                    )
                    session.add(
                        CollectionError(
                            id=uuid.uuid4(),
                            source_id=run.source_id,
                            run_id=run.id,
                            correlation_id=run.correlation_id,
                            severity="warning",
                            category=ErrorCategory.TIMEOUT.value,
                            message="Orphaned collection run recovered after worker restart",
                            details={"worker_id": self.worker_id},
                        )
                    )
                    await session.commit()
                    recovered += 1
                finally:
                    await release_source_session_lock(session, run.source_id)

        if recovered:
            logger.warning("scheduler_recovered_stale_runs", count=recovered, worker_id=self.worker_id)
        return recovered

    async def write_heartbeat(self, status: str = "running", last_error: str | None = None) -> None:
        now = datetime.now(UTC)
        factory = get_session_factory()
        async with factory() as session:
            stmt = pg_insert(SchedulerState).values(
                worker_id=self.worker_id,
                hostname=self.hostname,
                status=status,
                started_at=self._started_at,
                last_heartbeat_at=now,
                active_jobs=len(self._active_tasks),
                jobs_executed_total=self._jobs_executed_total,
                last_error=last_error,
                metadata_json={"max_concurrent_jobs": self.max_concurrent_jobs},
            )
            stmt = stmt.on_conflict_do_update(
                index_elements=["worker_id"],
                set_={
                    "status": status,
                    "last_heartbeat_at": now,
                    "active_jobs": len(self._active_tasks),
                    "jobs_executed_total": self._jobs_executed_total,
                    "last_error": last_error,
                },
            )
            await session.execute(stmt)
            await session.commit()

    async def execute_source_with_lock(
        self,
        source_id: uuid.UUID,
        *,
        trigger_type: str = "scheduled",
        job_timeout_seconds: int | None = None,
    ) -> tuple[bool, CollectionRun | None]:
        """Acquire a PostgreSQL session advisory lock for source_id so no two instances overlap.

        Returns (acquired_lock, collection_run_or_none).
        """
        factory = get_session_factory()
        timeout_s = job_timeout_seconds or self.default_job_timeout

        async with factory() as lock_session:
            acquired = await try_acquire_source_session_lock(lock_session, source_id)
            if not acquired:
                logger.info(
                    "scheduler_skip_overlapping_job",
                    source_id=str(source_id),
                    worker_id=self.worker_id,
                )
                return False, None

            try:
                async with factory() as work_session:
                    run = await asyncio.wait_for(
                        run_source_collection(
                            work_session,
                            source_id,
                            trigger_type=trigger_type,
                        ),
                        timeout=timeout_s,
                    )
                    self._jobs_executed_total += 1
                    return True, run
            except TimeoutError:
                logger.error(
                    "scheduler_job_timeout",
                    source_id=str(source_id),
                    timeout_seconds=timeout_s,
                )
                async with factory() as err_session:
                    now = datetime.now(UTC)
                    src = await err_session.get(Source, source_id)
                    if src:
                        src.consecutive_failures = int(src.consecutive_failures or 0) + 1
                        src.last_run_at = now
                        src.next_run_at = compute_next_run_at(src, now)
                    err_session.add(
                        CollectionError(
                            id=uuid.uuid4(),
                            source_id=source_id,
                            correlation_id=uuid.uuid4().hex[:16],
                            severity="error",
                            category=ErrorCategory.TIMEOUT.value,
                            message=f"Scheduled job exceeded hard timeout of {timeout_s}s",
                            details={"worker_id": self.worker_id, "timeout_seconds": timeout_s},
                        )
                    )
                    await err_session.execute(
                        update(CollectionRun)
                        .where(
                            CollectionRun.source_id == source_id,
                            CollectionRun.status == "running",
                        )
                        .values(
                            status="failed",
                            finished_at=now,
                            error_category=ErrorCategory.TIMEOUT.value,
                            error_summary=f"Job exceeded hard timeout of {timeout_s}s",
                        )
                    )
                    await err_session.commit()
                return True, None
            except Exception as exc:
                logger.error(
                    "scheduler_isolated_source_error",
                    source_id=str(source_id),
                    error=str(exc),
                )
                return True, None
            finally:
                await release_source_session_lock(lock_session, source_id)

    async def poll_once(self) -> list[uuid.UUID]:
        """Find enabled, unpaused due sources and launch isolated concurrent jobs."""
        now = datetime.now(UTC)
        factory = get_session_factory()
        due_source_ids: list[uuid.UUID] = []

        async with factory() as session:
            stmt = (
                select(Source)
                .where(
                    Source.is_enabled.is_(True),
                    Source.is_paused.is_(False),
                    (Source.next_run_at.is_(None) | (Source.next_run_at <= now)),
                    (Source.backoff_until.is_(None) | (Source.backoff_until <= now)),
                )
                .order_by(Source.next_run_at.asc().nullsfirst())
                .limit(self.max_concurrent_jobs * 2)
            )
            sources = (await session.execute(stmt)).scalars().all()
            for src in sources:
                due_source_ids.append(src.id)

        launched: list[uuid.UUID] = []
        for sid in due_source_ids:
            if len(self._active_tasks) >= self.max_concurrent_jobs:
                break

            async def _runner(source_uuid: uuid.UUID = sid) -> None:
                async with self._sem:
                    await self.execute_source_with_lock(source_uuid, trigger_type="scheduled")

            task = asyncio.create_task(_runner(), name=f"collect-{sid}")
            self._active_tasks.add(task)
            task.add_done_callback(self._active_tasks.discard)
            launched.append(sid)

        return launched

    async def run_forever(self) -> None:
        logger.info("scheduler_starting", worker_id=self.worker_id)
        await self.recover_stale_runs()
        await self.write_heartbeat("running")

        last_hb = asyncio.get_running_loop().time()
        while not self._stop_event.is_set():
            try:
                await self.poll_once()
                now_mono = asyncio.get_running_loop().time()
                if (now_mono - last_hb) >= self.heartbeat_interval:
                    await self.write_heartbeat("running")
                    last_hb = now_mono
            except Exception as exc:
                logger.error("scheduler_loop_error", error=str(exc))
                try:
                    await self.write_heartbeat("running", last_error=str(exc))
                except Exception:
                    pass

            try:
                await asyncio.wait_for(self._stop_event.wait(), timeout=self.poll_interval)
            except TimeoutError:
                pass

        await self.shutdown()

    def request_stop(self) -> None:
        self._stop_event.set()

    async def shutdown(self) -> None:
        logger.info(
            "scheduler_draining",
            worker_id=self.worker_id,
            active_jobs=len(self._active_tasks),
        )
        try:
            await self.write_heartbeat("draining")
        except Exception:
            pass

        if self._active_tasks:
            done, pending = await asyncio.wait(self._active_tasks, timeout=30.0)
            for p in pending:
                p.cancel()
            if pending:
                await asyncio.gather(*pending, return_exceptions=True)

        try:
            await self.write_heartbeat("stopped")
        except Exception:
            pass
        logger.info("scheduler_stopped", worker_id=self.worker_id)
