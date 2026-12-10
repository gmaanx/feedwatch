from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, status
from sqlalchemy import desc, func, select
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin
from app.config import get_settings
from app.db.models import (
    CollectionError,
    CollectionRun,
    QuarantinedRecord,
    Record,
    RssFeed,
    Source,
    SystemSetting,
    User,
)
from app.db.session import get_db
from app.monitoring.alerts import get_alert_config
from app.monitoring.health import get_scheduler_health
from app.pipeline.ingest import enforce_retention_policy
from app.scheduler.engine import PersistentScheduler
from app.schemas.ops import (
    ActivityPoint,
    AlertingSettingsPayload,
    CollectionErrorResponse,
    CollectionRunResponse,
    OverviewResponse,
    QuarantinedRecordResponse,
    RetentionSettingsPayload,
    SystemSettingsResponse,
)

router = APIRouter(prefix="/api", tags=["operations"])


@router.get("/overview", response_model=OverviewResponse)
async def get_overview(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> OverviewResponse:
    now = datetime.now(UTC)
    since_24h = now - timedelta(hours=24)
    since_14d = (now - timedelta(days=13)).replace(hour=0, minute=0, second=0, microsecond=0)

    sources = list((await db.execute(select(Source))).scalars().all())
    source_name_map = {s.id: s.name for s in sources}

    total_sources = len(sources)
    active_sources = sum(1 for s in sources if s.is_enabled and not s.is_paused)
    paused_sources = sum(1 for s in sources if s.is_paused)
    healthy_sources = sum(
        1 for s in sources if s.is_enabled and s.consecutive_failures == 0 and s.schema_health_score >= 0.5
    )
    degraded_sources = sum(
        1 for s in sources if s.is_enabled and (s.consecutive_failures > 0 or s.schema_health_score < 0.5)
    )

    total_records = int((await db.scalar(select(func.count(Record.id)))) or 0)
    new_24h = int(
        (await db.scalar(select(func.count(Record.id)).where(Record.first_seen_at >= since_24h)))
        or 0
    )
    updated_24h = int(
        (
            await db.scalar(
                select(func.count(Record.id)).where(
                    Record.last_changed_at >= since_24h, Record.version_count > 1
                )
            )
        )
        or 0
    )
    quarantined_24h = int(
        (
            await db.scalar(
                select(func.count(QuarantinedRecord.id)).where(
                    QuarantinedRecord.created_at >= since_24h
                )
            )
        )
        or 0
    )
    total_feeds = int((await db.scalar(select(func.count(RssFeed.id)))) or 0)

    total_finished_runs = int(
        (
            await db.scalar(
                select(func.count(CollectionRun.id)).where(
                    CollectionRun.status.in_(["succeeded", "partial", "failed"])
                )
            )
        )
        or 0
    )
    succeeded_runs = int(
        (
            await db.scalar(
                select(func.count(CollectionRun.id)).where(
                    CollectionRun.status.in_(["succeeded", "partial"])
                )
            )
        )
        or 0
    )
    success_rate = round((succeeded_runs / total_finished_runs) * 100.0, 1) if total_finished_runs else 100.0

    recent_run_rows = (
        await db.execute(select(CollectionRun).order_by(desc(CollectionRun.started_at)).limit(10))
    ).scalars().all()
    recent_runs: list[CollectionRunResponse] = []
    for r in recent_run_rows:
        dto = CollectionRunResponse.model_validate(r)
        dto.source_name = source_name_map.get(r.source_id, "")
        recent_runs.append(dto)

    upcoming_sources = sorted(
        [s for s in sources if s.is_enabled and not s.is_paused and s.next_run_at is not None],
        key=lambda s: s.next_run_at or now,
    )[:8]
    upcoming_jobs = [
        {
            "source_id": str(s.id),
            "source_name": s.name,
            "extraction_method": s.extraction_method,
            "schedule_type": s.schedule_type,
            "interval_seconds": s.interval_seconds,
            "cron_expression": s.cron_expression,
            "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
            "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
            "consecutive_failures": s.consecutive_failures,
        }
        for s in upcoming_sources
    ]

    # 14-day collection activity series from real DB rows
    runs_14d = (
        await db.execute(
            select(CollectionRun).where(CollectionRun.started_at >= since_14d)
        )
    ).scalars().all()

    buckets: dict[str, dict[str, int]] = {}
    for offset in range(14):
        day_str = (since_14d + timedelta(days=offset)).date().isoformat()
        buckets[day_str] = {
            "runs": 0,
            "succeeded": 0,
            "failed": 0,
            "new_records": 0,
            "updated_records": 0,
        }
    for r in runs_14d:
        day_str = r.started_at.astimezone(UTC).date().isoformat()
        if day_str in buckets:
            buckets[day_str]["runs"] += 1
            if r.status in ("succeeded", "partial"):
                buckets[day_str]["succeeded"] += 1
            elif r.status == "failed":
                buckets[day_str]["failed"] += 1
            buckets[day_str]["new_records"] += int(r.new_count or 0)
            buckets[day_str]["updated_records"] += int(r.updated_count or 0)

    activity_series = [ActivityPoint(date=day, **vals) for day, vals in sorted(buckets.items())]
    sched = await get_scheduler_health(db)

    return OverviewResponse(
        active_sources=active_sources,
        total_sources=total_sources,
        paused_sources=paused_sources,
        healthy_sources=healthy_sources,
        degraded_sources=degraded_sources,
        total_records=total_records,
        new_records_24h=new_24h,
        updated_records_24h=updated_24h,
        quarantined_records_24h=quarantined_24h,
        total_feeds=total_feeds,
        collection_success_rate=success_rate,
        recent_runs=recent_runs,
        upcoming_jobs=upcoming_jobs,
        activity_series=activity_series,
        scheduler_healthy=bool(sched["healthy"]),
    )


@router.get("/runs", response_model=list[CollectionRunResponse])
async def list_runs(
    source_id: UUID | None = Query(default=None),
    status_filter: str | None = Query(default=None, alias="status"),
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[CollectionRunResponse]:
    stmt = select(CollectionRun)
    if source_id is not None:
        stmt = stmt.where(CollectionRun.source_id == source_id)
    if status_filter:
        stmt = stmt.where(CollectionRun.status == status_filter)
    stmt = stmt.order_by(desc(CollectionRun.started_at)).offset(offset).limit(limit)

    runs = list((await db.execute(stmt)).scalars().all())
    source_ids = list({r.source_id for r in runs})
    source_map: dict[UUID, str] = {}
    if source_ids:
        rows = (await db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids)))).all()
        source_map = {r[0]: r[1] for r in rows}

    out: list[CollectionRunResponse] = []
    for run in runs:
        dto = CollectionRunResponse.model_validate(run)
        dto.source_name = source_map.get(run.source_id, "")
        out.append(dto)
    return out


@router.get("/errors", response_model=list[CollectionErrorResponse])
async def list_errors(
    source_id: UUID | None = Query(default=None),
    category: str | None = Query(default=None),
    severity: str | None = Query(default=None),
    unresolved_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=300),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[CollectionErrorResponse]:
    stmt = select(CollectionError)
    if source_id is not None:
        stmt = stmt.where(CollectionError.source_id == source_id)
    if category:
        stmt = stmt.where(CollectionError.category == category)
    if severity:
        stmt = stmt.where(CollectionError.severity == severity)
    if unresolved_only:
        stmt = stmt.where(CollectionError.resolved_at.is_(None))
    stmt = stmt.order_by(desc(CollectionError.created_at)).limit(limit)

    errs = list((await db.execute(stmt)).scalars().all())
    source_ids = list({e.source_id for e in errs if e.source_id})
    source_map: dict[UUID, str] = {}
    if source_ids:
        rows = (await db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids)))).all()
        source_map = {r[0]: r[1] for r in rows}

    out: list[CollectionErrorResponse] = []
    for err in errs:
        dto = CollectionErrorResponse.model_validate(err)
        dto.source_name = source_map.get(err.source_id) if err.source_id else None
        out.append(dto)
    return out


@router.post("/errors/{error_id}/resolve", response_model=CollectionErrorResponse)
async def resolve_error(
    error_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> CollectionErrorResponse:
    err = await db.get(CollectionError, error_id)
    if err is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Error log not found")
    err.resolved_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(err)
    return CollectionErrorResponse.model_validate(err)


@router.get("/quarantine", response_model=list[QuarantinedRecordResponse])
async def list_quarantined_records(
    source_id: UUID | None = Query(default=None),
    limit: int = Query(default=100, ge=1, le=300),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[QuarantinedRecordResponse]:
    stmt = select(QuarantinedRecord)
    if source_id is not None:
        stmt = stmt.where(QuarantinedRecord.source_id == source_id)
    stmt = stmt.order_by(desc(QuarantinedRecord.created_at)).limit(limit)
    rows = list((await db.execute(stmt)).scalars().all())

    source_ids = list({r.source_id for r in rows})
    source_map: dict[UUID, str] = {}
    if source_ids:
        srows = (await db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids)))).all()
        source_map = {r[0]: r[1] for r in srows}

    out: list[QuarantinedRecordResponse] = []
    for item in rows:
        dto = QuarantinedRecordResponse.model_validate(item)
        dto.source_name = source_map.get(item.source_id, "")
        out.append(dto)
    return out


@router.get("/scheduler/status")
async def scheduler_status(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> dict[str, Any]:
    health = await get_scheduler_health(db)
    sources = list((await db.execute(select(Source).order_by(Source.next_run_at.asc().nullslast()))).scalars().all())
    running_runs = list(
        (
            await db.execute(
                select(CollectionRun)
                .where(CollectionRun.status == "running")
                .order_by(desc(CollectionRun.started_at))
            )
        ).scalars().all()
    )
    source_map = {s.id: s.name for s in sources}
    return {
        **health,
        "running_jobs": [
            {
                "run_id": str(r.id),
                "source_id": str(r.source_id),
                "source_name": source_map.get(r.source_id, ""),
                "started_at": r.started_at.isoformat(),
                "trigger_type": r.trigger_type,
                "correlation_id": r.correlation_id,
            }
            for r in running_runs
        ],
        "scheduled_sources": [
            {
                "id": str(s.id),
                "name": s.name,
                "extraction_method": s.extraction_method,
                "is_enabled": s.is_enabled,
                "is_paused": s.is_paused,
                "schedule_type": s.schedule_type,
                "interval_seconds": s.interval_seconds,
                "cron_expression": s.cron_expression,
                "last_run_at": s.last_run_at.isoformat() if s.last_run_at else None,
                "next_run_at": s.next_run_at.isoformat() if s.next_run_at else None,
                "backoff_until": s.backoff_until.isoformat() if s.backoff_until else None,
                "consecutive_failures": s.consecutive_failures,
            }
            for s in sources
        ],
    }


@router.post("/scheduler/recover-stale")
async def trigger_stale_recovery(
    _: User = Depends(get_current_admin),
) -> dict[str, int]:
    scheduler = PersistentScheduler(worker_id="api-recovery")
    recovered = await scheduler.recover_stale_runs()
    return {"recovered_runs": recovered}


@router.get("/settings", response_model=SystemSettingsResponse)
async def get_system_settings(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SystemSettingsResponse:
    settings = get_settings()
    ret_row = await db.scalar(select(SystemSetting).where(SystemSetting.key == "retention"))
    ret_data = (
        ret_row.value_json
        if ret_row and isinstance(ret_row.value_json, dict)
        else {
            "max_run_days": settings.retention_max_run_days,
            "max_error_days": settings.retention_max_error_days,
            "max_quarantine_days": settings.retention_max_quarantine_days,
            "max_versions_per_record": settings.retention_max_versions_per_record,
        }
    )
    alert_cfg = await get_alert_config(db)
    return SystemSettingsResponse(
        retention=RetentionSettingsPayload(**ret_data),
        alerting={
            "webhook_url": alert_cfg.get("webhook_url", ""),
            "has_webhook_secret": bool(alert_cfg.get("webhook_secret")),
            "min_severity": alert_cfg.get("min_severity", "error"),
        },
        app_env=settings.app_env,
        app_base_url=settings.app_base_url,
        allow_local_fixture_hosts=settings.allow_local_fixture_hosts,
    )


@router.put("/settings/retention", response_model=RetentionSettingsPayload)
async def update_retention_settings(
    payload: RetentionSettingsPayload,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RetentionSettingsPayload:
    now = datetime.now(UTC)
    stmt = pg_insert(SystemSetting).values(
        key="retention", value_json=payload.model_dump(), updated_at=now
    )
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"], set_={"value_json": payload.model_dump(), "updated_at": now}
    )
    await db.execute(stmt)
    await db.commit()
    return payload


@router.put("/settings/alerting")
async def update_alerting_settings(
    payload: AlertingSettingsPayload,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> dict[str, Any]:
    existing = await get_alert_config(db)
    new_val = {
        "webhook_url": payload.webhook_url.strip(),
        "webhook_secret": (
            payload.webhook_secret
            if payload.webhook_secret is not None
            else existing.get("webhook_secret", "")
        ),
        "min_severity": payload.min_severity,
    }
    now = datetime.now(UTC)
    stmt = pg_insert(SystemSetting).values(key="alerting", value_json=new_val, updated_at=now)
    stmt = stmt.on_conflict_do_update(
        index_elements=["key"], set_={"value_json": new_val, "updated_at": now}
    )
    await db.execute(stmt)
    await db.commit()
    return {
        "webhook_url": new_val["webhook_url"],
        "has_webhook_secret": bool(new_val["webhook_secret"]),
        "min_severity": new_val["min_severity"],
    }


@router.post("/settings/retention/run")
async def run_retention_now(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> dict[str, int]:
    settings = get_settings()
    ret_row = await db.scalar(select(SystemSetting).where(SystemSetting.key == "retention"))
    cfg = ret_row.value_json if ret_row and isinstance(ret_row.value_json, dict) else {}
    return await enforce_retention_policy(
        db,
        max_run_days=int(cfg.get("max_run_days", settings.retention_max_run_days)),
        max_error_days=int(cfg.get("max_error_days", settings.retention_max_error_days)),
        max_quarantine_days=int(
            cfg.get("max_quarantine_days", settings.retention_max_quarantine_days)
        ),
        max_versions_per_record=int(
            cfg.get("max_versions_per_record", settings.retention_max_versions_per_record)
        ),
    )
