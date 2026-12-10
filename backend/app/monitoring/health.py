from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import SchedulerState


async def check_database_connectivity(session: AsyncSession) -> tuple[bool, str | None]:
    try:
        await session.execute(text("SELECT 1"))
        return True, None
    except Exception as exc:
        return False, str(exc)


async def get_scheduler_health(session: AsyncSession) -> dict[str, Any]:
    settings = get_settings()
    stale_threshold = datetime.now(UTC) - timedelta(
        seconds=max(30, settings.scheduler_heartbeat_interval_seconds * 4)
    )
    workers = (
        await session.execute(
            select(SchedulerState).order_by(SchedulerState.last_heartbeat_at.desc())
        )
    ).scalars().all()

    active_workers = [
        w for w in workers if w.status == "running" and w.last_heartbeat_at >= stale_threshold
    ]
    return {
        "healthy": len(active_workers) > 0,
        "active_worker_count": len(active_workers),
        "workers": [
            {
                "worker_id": w.worker_id,
                "hostname": w.hostname,
                "status": w.status,
                "started_at": w.started_at,
                "last_heartbeat_at": w.last_heartbeat_at,
                "is_fresh": w.status == "running" and w.last_heartbeat_at >= stale_threshold,
                "active_jobs": w.active_jobs,
                "jobs_executed_total": w.jobs_executed_total,
                "last_error": w.last_error,
            }
            for w in workers
        ],
    }
