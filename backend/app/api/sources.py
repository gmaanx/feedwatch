import time
import uuid
from datetime import UTC, datetime
from typing import Any
from uuid import UUID

from croniter import croniter
from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy import func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import enforce_rate_limit, get_current_admin, sensitive_api_rate_limiter
from app.db.models import Record, Source, SourceConfig, User
from app.db.session import get_db
from app.extraction.adapters import AdapterContext, get_adapter
from app.extraction.assessment import assess_source_capability
from app.extraction.types import ExtractionError
from app.pipeline.filter_categorize import slugify
from app.pipeline.identity import IdentityConfigError, validate_identity_config
from app.pipeline.ingest import (
    compute_next_run_at,
    compute_schema_health,
    get_active_source_config,
    process_raw_items,
)
from app.scheduler.engine import PersistentScheduler
from app.schemas.ops import CollectionRunResponse
from app.schemas.source import (
    AssessRequest,
    AssessResponse,
    SourceConfigResponse,
    SourceCreate,
    SourceResponse,
    SourceUpdate,
    TestExtractionRequest,
    TestExtractionResponse,
    ValidateConfigResponse,
)
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf

router = APIRouter(prefix="/api/sources", tags=["sources"])


async def _serialize_sources(db: AsyncSession, sources: list[Source]) -> list[SourceResponse]:
    if not sources:
        return []
    source_ids = [s.id for s in sources]

    # Batch fetch active configs (avoid N+1)
    configs = (
        await db.execute(
            select(SourceConfig)
            .where(SourceConfig.source_id.in_(source_ids), SourceConfig.is_active.is_(True))
            .order_by(SourceConfig.version.desc())
        )
    ).scalars().all()
    cfg_by_source: dict[UUID, SourceConfig] = {}
    for c in configs:
        cfg_by_source.setdefault(c.source_id, c)

    # Batch fetch record counts (avoid N+1)
    count_rows = (
        await db.execute(
            select(Record.source_id, func.count(Record.id))
            .where(Record.source_id.in_(source_ids))
            .group_by(Record.source_id)
        )
    ).all()
    counts = {row[0]: int(row[1]) for row in count_rows}

    out: list[SourceResponse] = []
    for src in sources:
        item = SourceResponse.model_validate(src)
        active_cfg = cfg_by_source.get(src.id)
        item.active_config = (
            SourceConfigResponse.model_validate(active_cfg) if active_cfg else None
        )
        item.record_count = counts.get(src.id, 0)
        out.append(item)
    return out


@router.get("", response_model=list[SourceResponse])
async def list_sources(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[SourceResponse]:
    sources = list(
        (await db.execute(select(Source).order_by(Source.created_at.desc()))).scalars().all()
    )
    return await _serialize_sources(db, sources)


@router.post("/assess", response_model=AssessResponse)
async def assess_source(
    payload: AssessRequest,
    request: Request,
    _: User = Depends(get_current_admin),
) -> AssessResponse:
    enforce_rate_limit(sensitive_api_rate_limiter, request, "source_assess")
    res = await assess_source_capability(
        payload.url,
        respect_robots_txt=payload.respect_robots_txt,
        headers=payload.headers or None,
    )
    return AssessResponse(
        url=res.url,
        reachable=res.reachable,
        http_status=res.http_status,
        content_type=res.content_type,
        robots_allowed=res.robots_allowed,
        recommended_method=res.recommended_method,
        detected_capabilities=res.detected_capabilities,
        block_reason=res.block_reason,
        suggested_alternatives=res.suggested_alternatives,
        discovered_feeds=res.discovered_feeds,
        details=res.details,
    )


@router.post("/validate", response_model=ValidateConfigResponse)
async def validate_source_configuration(
    payload: SourceCreate,
    _: User = Depends(get_current_admin),
) -> ValidateConfigResponse:
    errors: list[str] = []
    warnings: list[str] = []

    try:
        await async_validate_url_for_ssrf(payload.base_url)
    except SSRFBlockedError as exc:
        errors.append(f"URL failed SSRF safety validation: {exc}")

    try:
        validate_identity_config(payload.config.identity_config)
    except IdentityConfigError as exc:
        errors.append(str(exc))

    if payload.schedule_type == "cron":
        if not payload.cron_expression or not croniter.is_valid(payload.cron_expression):
            errors.append("Invalid cron expression")

    if payload.extraction_method == "html_static":
        ac = payload.config.adapter_config
        if ac.get("mode", "list") == "list" and not ac.get("item_selector") and not ac.get("table_selector"):
            warnings.append("Static HTML source specifies neither table_selector nor item_selector")

    if not payload.config.field_mappings:
        warnings.append("No field_mappings provided; raw extracted keys will be used directly")
    elif "title" not in payload.config.field_mappings:
        warnings.append("Field mapping for 'title' is recommended for valid records and RSS items")

    return ValidateConfigResponse(valid=len(errors) == 0, errors=errors, warnings=warnings)


@router.post("/test-extract", response_model=TestExtractionResponse)
async def test_extraction(
    payload: TestExtractionRequest,
    request: Request,
    _: User = Depends(get_current_admin),
) -> TestExtractionResponse:
    enforce_rate_limit(sensitive_api_rate_limiter, request, "source_test_extract")
    started = time.perf_counter()

    try:
        await async_validate_url_for_ssrf(payload.base_url)
    except SSRFBlockedError as exc:
        return TestExtractionResponse(
            success=False,
            pages_fetched=0,
            extracted_count=0,
            valid_count=0,
            invalid_count=0,
            duplicate_count=0,
            filtered_count=0,
            schema_health_score=0.0,
            duration_ms=int((time.perf_counter() - started) * 1000),
            warnings=[],
            error=f"SSRF protection blocked URL: {exc}",
            error_category="access_denied",
            preview_records=[],
            quarantine_samples=[],
        )

    adapter = get_adapter(payload.extraction_method)
    ctx = AdapterContext(
        base_url=payload.base_url,
        adapter_config=payload.config.adapter_config,
        field_mappings=payload.config.field_mappings,
        pagination_config=payload.config.pagination_config,
        detail_config=payload.config.detail_config,
        timeout_seconds=float(payload.timeout_seconds),
        max_retries=1,
        rate_limit_rps=float(payload.rate_limit_rps),
        respect_robots_txt=payload.respect_robots_txt,
        max_items=max(payload.preview_limit * 2, 25),
    )

    try:
        extraction = await adapter.extract(ctx)
    except ExtractionError as exc:
        return TestExtractionResponse(
            success=False,
            pages_fetched=0,
            extracted_count=0,
            valid_count=0,
            invalid_count=0,
            duplicate_count=0,
            filtered_count=0,
            schema_health_score=0.0,
            duration_ms=int((time.perf_counter() - started) * 1000),
            warnings=[],
            error=exc.message,
            error_category=exc.category.value,
            preview_records=[],
            quarantine_samples=[],
        )

    temp_cfg = SourceConfig(
        source_id=uuid.uuid4(),
        version=1,
        is_active=True,
        adapter_config=payload.config.adapter_config,
        field_mappings=payload.config.field_mappings,
        identity_config=payload.config.identity_config,
        pagination_config=payload.config.pagination_config,
        detail_config=payload.config.detail_config,
        filter_config=payload.config.filter_config,
        category_rules=payload.config.category_rules,
        volatile_fields=payload.config.volatile_fields,
    )

    prepared, quarantine, dup_count, filtered_count = process_raw_items(
        extraction.items,
        source_base_url=payload.base_url,
        default_categories=payload.default_categories,
        config=temp_cfg,
    )
    schema_health = compute_schema_health(extraction.items, payload.config.field_mappings)

    previews: list[dict[str, Any]] = [
        {
            "external_id": p.external_id,
            "title": p.title,
            "summary": p.summary,
            "canonical_url": p.canonical_url,
            "published_at": p.published_at.isoformat() if p.published_at else None,
            "content_hash": p.content_hash[:16],
            "categories": p.categories,
            "normalized_data": p.normalized_data,
        }
        for p in prepared[: payload.preview_limit]
    ]

    return TestExtractionResponse(
        success=True,
        pages_fetched=extraction.pages_fetched,
        extracted_count=len(extraction.items),
        valid_count=len(prepared),
        invalid_count=len(quarantine),
        duplicate_count=dup_count,
        filtered_count=filtered_count,
        schema_health_score=schema_health,
        duration_ms=int((time.perf_counter() - started) * 1000),
        warnings=extraction.warnings,
        preview_records=previews,
        quarantine_samples=quarantine[:10],
    )


@router.post("", response_model=SourceResponse, status_code=status.HTTP_201_CREATED)
async def create_source(
    payload: SourceCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SourceResponse:
    try:
        await async_validate_url_for_ssrf(payload.base_url)
    except SSRFBlockedError as exc:
        raise HTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=f"SSRF protection rejected source URL: {exc}",
        ) from exc

    slug = slugify(payload.slug or payload.name)
    existing = await db.scalar(
        select(Source).where((Source.name == payload.name) | (Source.slug == slug))
    )
    if existing:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A source with this name or slug already exists",
        )

    now = datetime.now(UTC)
    source = Source(
        id=uuid.uuid4(),
        name=payload.name.strip(),
        slug=slug,
        base_url=payload.base_url.strip(),
        description=payload.description,
        extraction_method=payload.extraction_method,
        is_enabled=payload.is_enabled,
        is_paused=payload.is_paused,
        schedule_type=payload.schedule_type,
        interval_seconds=payload.interval_seconds,
        cron_expression=payload.cron_expression,
        timeout_seconds=payload.timeout_seconds,
        max_retries=payload.max_retries,
        rate_limit_rps=payload.rate_limit_rps,
        missing_threshold_runs=payload.missing_threshold_runs,
        respect_robots_txt=payload.respect_robots_txt,
        default_categories=payload.default_categories,
        created_at=now,
        updated_at=now,
    )
    source.next_run_at = compute_next_run_at(source, now) if source.is_enabled and not source.is_paused else None

    cfg = SourceConfig(
        id=uuid.uuid4(),
        source_id=source.id,
        version=1,
        is_active=True,
        adapter_config=payload.config.adapter_config,
        field_mappings=payload.config.field_mappings,
        identity_config=payload.config.identity_config,
        pagination_config=payload.config.pagination_config,
        detail_config=payload.config.detail_config,
        filter_config=payload.config.filter_config,
        category_rules=payload.config.category_rules,
        volatile_fields=payload.config.volatile_fields,
        notes=payload.config.notes,
        created_at=now,
    )
    db.add(source)
    db.add(cfg)
    await db.commit()
    await db.refresh(source)
    return (await _serialize_sources(db, [source]))[0]


@router.get("/{source_id}", response_model=SourceResponse)
async def get_source(
    source_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SourceResponse:
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    return (await _serialize_sources(db, [source]))[0]


@router.put("/{source_id}", response_model=SourceResponse)
async def update_source(
    source_id: UUID,
    payload: SourceUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SourceResponse:
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    if payload.base_url is not None:
        try:
            await async_validate_url_for_ssrf(payload.base_url)
        except SSRFBlockedError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=f"SSRF protection rejected source URL: {exc}",
            ) from exc

    updates = payload.model_dump(exclude_unset=True, exclude={"config"})
    for field_name, val in updates.items():
        setattr(source, field_name, val)

    now = datetime.now(UTC)
    source.updated_at = now
    if source.is_enabled and not source.is_paused:
        source.next_run_at = compute_next_run_at(source, now)
    else:
        source.next_run_at = None

    if payload.config is not None:
        latest_cfg = await get_active_source_config(db, source.id)
        next_version = (latest_cfg.version + 1) if latest_cfg else 1
        await db.execute(
            update(SourceConfig)
            .where(SourceConfig.source_id == source.id, SourceConfig.is_active.is_(True))
            .values(is_active=False)
        )
        new_cfg = SourceConfig(
            id=uuid.uuid4(),
            source_id=source.id,
            version=next_version,
            is_active=True,
            adapter_config=payload.config.adapter_config,
            field_mappings=payload.config.field_mappings,
            identity_config=payload.config.identity_config,
            pagination_config=payload.config.pagination_config,
            detail_config=payload.config.detail_config,
            filter_config=payload.config.filter_config,
            category_rules=payload.config.category_rules,
            volatile_fields=payload.config.volatile_fields,
            notes=payload.config.notes,
            created_at=now,
        )
        db.add(new_cfg)

    await db.commit()
    await db.refresh(source)
    return (await _serialize_sources(db, [source]))[0]


@router.delete("/{source_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_source(
    source_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> None:
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    await db.delete(source)
    await db.commit()


@router.post("/{source_id}/pause", response_model=SourceResponse)
async def pause_source(
    source_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SourceResponse:
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    source.is_paused = True
    source.next_run_at = None
    source.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(source)
    return (await _serialize_sources(db, [source]))[0]


@router.post("/{source_id}/resume", response_model=SourceResponse)
async def resume_source(
    source_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> SourceResponse:
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")
    now = datetime.now(UTC)
    source.is_paused = False
    source.backoff_until = None
    source.next_run_at = compute_next_run_at(source, now) if source.is_enabled else None
    source.updated_at = now
    await db.commit()
    await db.refresh(source)
    return (await _serialize_sources(db, [source]))[0]


@router.post("/{source_id}/run", response_model=CollectionRunResponse)
async def trigger_manual_run(
    source_id: UUID,
    request: Request,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> CollectionRunResponse:
    enforce_rate_limit(sensitive_api_rate_limiter, request, "source_manual_run")
    source = await db.get(Source, source_id)
    if source is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Source not found")

    scheduler = PersistentScheduler(worker_id="api-manual-trigger")
    acquired, run = await scheduler.execute_source_with_lock(source_id, trigger_type="manual")
    if not acquired:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="A collection run for this source is already in progress",
        )
    if run is None:
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Collection job terminated unexpectedly; inspect error logs",
        )
    resp = CollectionRunResponse.model_validate(run)
    resp.source_name = source.name
    return resp
