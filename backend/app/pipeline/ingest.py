import time
import uuid
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from typing import Any
from uuid import UUID

from croniter import croniter
from sqlalchemy import delete, func, select, update
from sqlalchemy.dialects.postgresql import insert as pg_insert
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import (
    Category,
    CollectionError,
    CollectionRun,
    QuarantinedRecord,
    Record,
    RecordCategory,
    RecordVersion,
    RssFeed,
    Source,
    SourceConfig,
)
from app.db.session import acquire_source_xact_lock
from app.extraction.adapters import AdapterContext, get_adapter
from app.extraction.http_client import SafeHttpClient
from app.extraction.types import ErrorCategory, ExtractionError, ExtractionResult, RawExtractedItem
from app.logging_config import correlation_id_ctx, get_logger
from app.monitoring.alerts import send_alert_webhook
from app.pipeline.diff import compute_field_diff
from app.pipeline.filter_categorize import assign_categories, matches_filters, slugify
from app.pipeline.identity import (
    DEFAULT_VOLATILE_FIELDS,
    IdentityConfigError,
    compute_content_hash,
    compute_external_id,
    compute_rss_guid,
    validate_identity_config,
)
from app.pipeline.normalize import normalize_record
from app.pipeline.validate import validate_normalized_record
from app.rss.cache import get_rss_cache

logger = get_logger(__name__)

BATCH_SIZE = 1000


@dataclass(slots=True)
class PreparedRecord:
    external_id: str
    title: str
    summary: str | None
    canonical_url: str | None
    published_at: datetime | None
    content_hash: str
    normalized_data: dict[str, Any]
    raw_data: dict[str, Any]
    categories: list[str] = field(default_factory=list)


def compute_next_run_at(source: Source, reference: datetime | None = None) -> datetime:
    now = reference or datetime.now(UTC)
    if source.schedule_type == "cron" and source.cron_expression:
        try:
            itr = croniter(source.cron_expression, now)
            next_dt: datetime = itr.get_next(datetime)
            return next_dt.astimezone(UTC) if next_dt.tzinfo else next_dt.replace(tzinfo=UTC)
        except Exception:
            pass
    interval = max(30, int(source.interval_seconds or 3600))
    return now + timedelta(seconds=interval)


async def get_active_source_config(session: AsyncSession, source_id: UUID) -> SourceConfig | None:
    return await session.scalar(
        select(SourceConfig)
        .where(SourceConfig.source_id == source_id, SourceConfig.is_active.is_(True))
        .order_by(SourceConfig.version.desc())
        .limit(1)
    )


def compute_schema_health(
    items: list[RawExtractedItem],
    field_mappings: dict[str, Any],
) -> float:
    if not items or not field_mappings:
        return 1.0
    mapped_keys = list(field_mappings.keys())
    total_slots = len(items) * len(mapped_keys)
    if total_slots == 0:
        return 1.0
    populated = 0
    for item in items:
        for k in mapped_keys:
            val = item.data.get(k)
            if val is not None and val != "" and val != []:
                populated += 1
    return round(populated / total_slots, 4)


def process_raw_items(
    raw_items: list[RawExtractedItem],
    *,
    source_base_url: str,
    default_categories: list[str],
    config: SourceConfig,
) -> tuple[list[PreparedRecord], list[dict[str, Any]], int, int]:
    """Run Normalize -> Validate -> Identify -> Intra-Run Dedup -> Filter -> Categorize in memory.

    Returns (prepared_records, quarantine_rows, duplicate_count, filtered_count).
    """
    field_mappings = config.field_mappings or {}
    identity_config = config.identity_config or {"strategy": "field", "field": "id"}
    filter_config = config.filter_config or {}
    category_rules = config.category_rules or []
    volatile_fields = list(config.volatile_fields or [])
    default_tz = str((config.adapter_config or {}).get("default_timezone", "UTC"))

    validate_identity_config(identity_config)

    prepared_by_id: dict[str, PreparedRecord] = {}
    quarantine_rows: list[dict[str, Any]] = []
    duplicate_count = 0
    filtered_count = 0

    for raw_item in raw_items:
        raw_payload = dict(raw_item.data)
        normalized, published_at, coercion_errors = normalize_record(
            raw_payload,
            field_mappings=field_mappings,
            base_url=raw_item.source_url or source_base_url,
            default_tz=default_tz,
        )
        validation_errors = validate_normalized_record(
            normalized,
            field_mappings=field_mappings,
            identity_config=identity_config,
            coercion_errors=coercion_errors,
        )
        if validation_errors:
            id_candidate = None
            id_field = str(identity_config.get("field", "id"))
            if raw_payload.get(id_field) is not None:
                id_candidate = str(raw_payload.get(id_field))[:512]
            quarantine_rows.append(
                {
                    "external_id_candidate": id_candidate,
                    "raw_payload": raw_payload,
                    "validation_errors": validation_errors,
                }
            )
            continue

        try:
            external_id = compute_external_id(normalized, identity_config)
        except (ValueError, IdentityConfigError) as exc:
            quarantine_rows.append(
                {
                    "external_id_candidate": None,
                    "raw_payload": raw_payload,
                    "validation_errors": [str(exc)],
                }
            )
            continue

        if external_id in prepared_by_id:
            duplicate_count += 1
            continue

        if not matches_filters(normalized, filter_config):
            filtered_count += 1
            continue

        title = str(normalized["title"])[:1024]
        summary_val = normalized.get("summary") or normalized.get("description")
        summary = str(summary_val) if summary_val is not None else None
        canonical_url = normalized.get("url")
        if canonical_url is not None:
            canonical_url = str(canonical_url)[:2048]

        content_hash = compute_content_hash(
            normalized,
            title=title,
            summary=summary,
            canonical_url=canonical_url,
            volatile_fields=volatile_fields,
        )
        cats = assign_categories(
            normalized,
            default_categories=default_categories,
            category_rules=category_rules,
        )

        prepared_by_id[external_id] = PreparedRecord(
            external_id=external_id,
            title=title,
            summary=summary,
            canonical_url=canonical_url,
            published_at=published_at,
            content_hash=content_hash,
            normalized_data=normalized,
            raw_data=raw_payload,
            categories=cats,
        )

    return list(prepared_by_id.values()), quarantine_rows, duplicate_count, filtered_count


async def persist_prepared_batch(
    session: AsyncSession,
    *,
    source: Source,
    config: SourceConfig,
    run: CollectionRun,
    prepared: list[PreparedRecord],
    quarantine_rows: list[dict[str, Any]],
    is_partial: bool,
    extracted_count: int,
    now: datetime,
) -> dict[str, int]:
    """Transactionally persist records, versions, categories, quarantines, and missing statuses.

    Acquires a per-source PostgreSQL transactional advisory lock so concurrent executions
    cannot produce duplicate writes or duplicate version numbers.
    """
    await acquire_source_xact_lock(session, source.id)

    volatile_set = DEFAULT_VOLATILE_FIELDS | {str(f) for f in (config.volatile_fields or [])}

    # 1. Persist quarantined rows in batches
    if quarantine_rows:
        for i in range(0, len(quarantine_rows), BATCH_SIZE):
            chunk = quarantine_rows[i : i + BATCH_SIZE]
            await session.execute(
                pg_insert(QuarantinedRecord).values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "source_id": source.id,
                            "run_id": run.id,
                            "external_id_candidate": q["external_id_candidate"],
                            "raw_payload": q["raw_payload"],
                            "validation_errors": q["validation_errors"],
                            "created_at": now,
                        }
                        for q in chunk
                    ]
                )
            )

    # 2. Ensure all referenced categories exist and build slug -> Category.id map
    all_cat_names: dict[str, str] = {}
    for rec in prepared:
        for cname in rec.categories:
            all_cat_names.setdefault(slugify(cname), cname)

    cat_id_by_slug: dict[str, UUID] = {}
    if all_cat_names:
        existing_cats = (
            await session.execute(
                select(Category).where(Category.slug.in_(list(all_cat_names.keys())))
            )
        ).scalars().all()
        for c in existing_cats:
            cat_id_by_slug[c.slug] = c.id

        missing_slugs = [s for s in all_cat_names if s not in cat_id_by_slug]
        if missing_slugs:
            await session.execute(
                pg_insert(Category)
                .values(
                    [
                        {
                            "id": uuid.uuid4(),
                            "name": all_cat_names[sl][:128],
                            "slug": sl[:128],
                            "description": "",
                            "created_at": now,
                        }
                        for sl in missing_slugs
                    ]
                )
                .on_conflict_do_nothing(index_elements=["slug"])
            )
            refetched = (
                await session.execute(
                    select(Category).where(Category.slug.in_(list(all_cat_names.keys())))
                )
            ).scalars().all()
            for c in refetched:
                cat_id_by_slug[c.slug] = c.id

    # 3. Process records in bounded chunks to avoid large IN clauses & unbounded memory
    new_count = 0
    updated_count = 0
    unchanged_count = 0

    for i in range(0, len(prepared), BATCH_SIZE):
        chunk = prepared[i : i + BATCH_SIZE]
        ext_ids = [r.external_id for r in chunk]

        existing_rows = (
            await session.execute(
                select(
                    Record.id,
                    Record.external_id,
                    Record.content_hash,
                    Record.version_count,
                    Record.normalized_data,
                    Record.title,
                    Record.summary,
                    Record.canonical_url,
                ).where(Record.source_id == source.id, Record.external_id.in_(ext_ids))
            )
        ).all()
        existing_by_ext = {row.external_id: row for row in existing_rows}

        records_to_insert: list[dict[str, Any]] = []
        versions_to_insert: list[dict[str, Any]] = []
        record_cat_links: list[dict[str, Any]] = []
        unchanged_ids: list[UUID] = []
        updated_record_ids: list[UUID] = []

        for item in chunk:
            existing = existing_by_ext.get(item.external_id)
            if existing is None:
                rec_id = uuid.uuid4()
                new_count += 1
                records_to_insert.append(
                    {
                        "id": rec_id,
                        "source_id": source.id,
                        "external_id": item.external_id,
                        "canonical_url": item.canonical_url,
                        "title": item.title,
                        "summary": item.summary,
                        "published_at": item.published_at,
                        "content_hash": item.content_hash,
                        "normalized_data": item.normalized_data,
                        "raw_data": item.raw_data,
                        "rss_guid": compute_rss_guid(source.id, item.external_id),
                        "version_count": 1,
                        "first_seen_at": now,
                        "last_seen_at": now,
                        "last_changed_at": now,
                        "is_missing": False,
                        "missing_since": None,
                        "consecutive_missing_runs": 0,
                    }
                )
                versions_to_insert.append(
                    {
                        "id": uuid.uuid4(),
                        "record_id": rec_id,
                        "run_id": run.id,
                        "version_number": 1,
                        "content_hash": item.content_hash,
                        "title": item.title,
                        "summary": item.summary,
                        "canonical_url": item.canonical_url,
                        "normalized_data": item.normalized_data,
                        "diff_from_previous": None,
                        "created_at": now,
                    }
                )
                for cname in item.categories:
                    cid = cat_id_by_slug.get(slugify(cname))
                    if cid:
                        record_cat_links.append(
                            {"record_id": rec_id, "category_id": cid, "assigned_at": now}
                        )
            elif existing.content_hash == item.content_hash:
                unchanged_count += 1
                unchanged_ids.append(existing.id)
            else:
                updated_count += 1
                next_ver = int(existing.version_count) + 1
                diff = compute_field_diff(
                    existing.normalized_data,
                    item.normalized_data,
                    volatile_fields=volatile_set,
                )
                if existing.title != item.title and "title" not in diff:
                    diff["title"] = {"change": "modified", "old": existing.title, "new": item.title}
                if existing.summary != item.summary and "summary" not in diff:
                    diff["summary"] = {
                        "change": "modified",
                        "old": existing.summary,
                        "new": item.summary,
                    }
                if existing.canonical_url != item.canonical_url and "url" not in diff:
                    diff["url"] = {
                        "change": "modified",
                        "old": existing.canonical_url,
                        "new": item.canonical_url,
                    }

                await session.execute(
                    update(Record)
                    .where(Record.id == existing.id)
                    .values(
                        canonical_url=item.canonical_url,
                        title=item.title,
                        summary=item.summary,
                        published_at=item.published_at,
                        content_hash=item.content_hash,
                        normalized_data=item.normalized_data,
                        raw_data=item.raw_data,
                        version_count=next_ver,
                        last_seen_at=now,
                        last_changed_at=now,
                        is_missing=False,
                        missing_since=None,
                        consecutive_missing_runs=0,
                    )
                )
                versions_to_insert.append(
                    {
                        "id": uuid.uuid4(),
                        "record_id": existing.id,
                        "run_id": run.id,
                        "version_number": next_ver,
                        "content_hash": item.content_hash,
                        "title": item.title,
                        "summary": item.summary,
                        "canonical_url": item.canonical_url,
                        "normalized_data": item.normalized_data,
                        "diff_from_previous": diff,
                        "created_at": now,
                    }
                )
                updated_record_ids.append(existing.id)
                for cname in item.categories:
                    cid = cat_id_by_slug.get(slugify(cname))
                    if cid:
                        record_cat_links.append(
                            {"record_id": existing.id, "category_id": cid, "assigned_at": now}
                        )

        if records_to_insert:
            await session.execute(
                pg_insert(Record).on_conflict_do_nothing(
                    index_elements=["source_id", "external_id"]
                ),
                records_to_insert,
            )

        if unchanged_ids:
            await session.execute(
                update(Record)
                .where(Record.id.in_(unchanged_ids))
                .values(
                    last_seen_at=now,
                    is_missing=False,
                    missing_since=None,
                    consecutive_missing_runs=0,
                )
            )

        if versions_to_insert:
            await session.execute(
                pg_insert(RecordVersion).on_conflict_do_nothing(
                    index_elements=["record_id", "version_number"]
                ),
                versions_to_insert,
            )

        if updated_record_ids:
            await session.execute(
                delete(RecordCategory).where(RecordCategory.record_id.in_(updated_record_ids))
            )

        if record_cat_links:
            await session.execute(
                pg_insert(RecordCategory).on_conflict_do_nothing(
                    index_elements=["record_id", "category_id"]
                ),
                record_cat_links,
            )

    # 4. Missing record reconciliation — ONLY after a complete, non-partial, non-empty run!
    # Uses set-based SQL over `last_seen_at < now` (O(1) parameters, scales to 100k+ records).
    missing_marked_count = 0
    if not is_partial and extracted_count > 0:
        threshold = max(1, int(source.missing_threshold_runs or 2))
        # First mark newly-missing records that cross the threshold in this run
        mark_res = await session.execute(
            update(Record)
            .where(
                Record.source_id == source.id,
                Record.last_seen_at < now,
                Record.is_missing.is_(False),
                Record.consecutive_missing_runs + 1 >= threshold,
            )
            .values(
                consecutive_missing_runs=Record.consecutive_missing_runs + 1,
                is_missing=True,
                missing_since=now,
            )
        )
        missing_marked_count = int(mark_res.rowcount or 0)

        # Increment miss counters for remaining unseen records not yet crossed or already missing
        await session.execute(
            update(Record)
            .where(
                Record.source_id == source.id,
                Record.last_seen_at < now,
                (
                    (Record.is_missing.is_(False) & (Record.consecutive_missing_runs + 1 < threshold))
                    | (Record.is_missing.is_(True) & ((Record.missing_since.is_(None)) | (Record.missing_since < now)))
                ),
            )
            .values(consecutive_missing_runs=Record.consecutive_missing_runs + 1)
        )

    # 5. Bump RSS cache_version for affected feeds inside the same transaction
    if new_count > 0 or updated_count > 0:
        await session.execute(
            update(RssFeed)
            .where((RssFeed.source_id == source.id) | (RssFeed.source_id.is_(None)))
            .values(cache_version=RssFeed.cache_version + 1, updated_at=now)
        )

    return {
        "new_count": new_count,
        "updated_count": updated_count,
        "unchanged_count": unchanged_count,
        "missing_marked_count": missing_marked_count,
    }


async def run_source_collection(
    session: AsyncSession,
    source_id: UUID,
    *,
    trigger_type: str = "manual",
    correlation_id: str | None = None,
    http_client: SafeHttpClient | None = None,
    pre_extracted: ExtractionResult | None = None,
) -> CollectionRun:
    """Execute the full Extract -> Normalize -> Validate -> Identify -> Compare -> Persist -> Publish cycle."""
    corr_id = correlation_id or uuid.uuid4().hex[:16]
    token = correlation_id_ctx.set(corr_id)
    started_perf = time.perf_counter()
    now = datetime.now(UTC)

    try:
        source = await session.get(Source, source_id)
        if source is None:
            raise ValueError(f"Source {source_id} not found")

        config = await get_active_source_config(session, source.id)
        if config is None:
            raise ExtractionError(
                f"Source '{source.name}' has no active configuration",
                category=ErrorCategory.INVALID_CONFIGURATION,
            )

        run = CollectionRun(
            id=uuid.uuid4(),
            source_id=source.id,
            correlation_id=corr_id,
            trigger_type=trigger_type,
            status="running",
            started_at=now,
        )
        session.add(run)
        await session.commit()

        logger.info(
            "collection_run_started",
            source_id=str(source.id),
            source_name=source.name,
            run_id=str(run.id),
            method=source.extraction_method,
            trigger=trigger_type,
        )

        # Stage 1: Extract
        try:
            if pre_extracted is not None:
                extraction = pre_extracted
            else:
                adapter = get_adapter(source.extraction_method)
                ctx = AdapterContext(
                    base_url=source.base_url,
                    adapter_config=config.adapter_config or {},
                    field_mappings=config.field_mappings or {},
                    pagination_config=config.pagination_config or {},
                    detail_config=config.detail_config or {},
                    timeout_seconds=float(source.timeout_seconds),
                    max_retries=int(source.max_retries),
                    rate_limit_rps=float(source.rate_limit_rps),
                    respect_robots_txt=bool(source.respect_robots_txt),
                    http_client=http_client,
                )
                extraction = await adapter.extract(ctx)
        except ExtractionError as exc:
            return await _finalize_failed_run(
                session,
                source=source,
                run=run,
                corr_id=corr_id,
                category=exc.category.value,
                message=exc.message,
                details=exc.details,
                started_perf=started_perf,
            )
        except Exception as exc:
            return await _finalize_failed_run(
                session,
                source=source,
                run=run,
                corr_id=corr_id,
                category=ErrorCategory.NETWORK_FAILURE.value,
                message=f"Unexpected extraction failure: {exc}",
                details={"exception_type": type(exc).__name__},
                started_perf=started_perf,
            )

        extracted_count = len(extraction.items)
        schema_health = compute_schema_health(extraction.items, config.field_mappings or {})

        # Empty-result anomaly detection
        if extracted_count == 0 and (source.last_extracted_count or 0) > 0:
            err_msg = (
                f"Empty-result anomaly: source '{source.name}' extracted 0 items "
                f"(previous successful run extracted {source.last_extracted_count}). "
                "Target site structure or selectors may have changed."
            )
            session.add(
                CollectionError(
                    id=uuid.uuid4(),
                    source_id=source.id,
                    run_id=run.id,
                    correlation_id=corr_id,
                    severity="warning",
                    category=ErrorCategory.STRUCTURE_CHANGED.value,
                    message=err_msg,
                    details={"previous_count": source.last_extracted_count, "current_count": 0},
                )
            )
            await send_alert_webhook(
                severity="warning",
                category=ErrorCategory.STRUCTURE_CHANGED.value,
                message=err_msg,
                source_name=source.name,
                correlation_id=corr_id,
                session=session,
            )

        # Schema drift / low selector fill-rate check
        if extracted_count > 0 and schema_health < 0.5:
            drift_msg = (
                f"Schema health degraded to {schema_health:.0%} on source '{source.name}'. "
                "Verify field mappings and selectors."
            )
            session.add(
                CollectionError(
                    id=uuid.uuid4(),
                    source_id=source.id,
                    run_id=run.id,
                    correlation_id=corr_id,
                    severity="warning",
                    category=ErrorCategory.STRUCTURE_CHANGED.value,
                    message=drift_msg,
                    details={"schema_health_score": schema_health},
                )
            )

        # Stage 2-5: Normalize -> Validate -> Identify -> Filter -> Categorize
        try:
            prepared, quarantine_rows, duplicate_count, filtered_count = process_raw_items(
                extraction.items,
                source_base_url=source.base_url,
                default_categories=list(source.default_categories or []),
                config=config,
            )
        except IdentityConfigError as exc:
            return await _finalize_failed_run(
                session,
                source=source,
                run=run,
                corr_id=corr_id,
                category=ErrorCategory.INVALID_CONFIGURATION.value,
                message=str(exc),
                details={},
                started_perf=started_perf,
            )

        if quarantine_rows:
            session.add(
                CollectionError(
                    id=uuid.uuid4(),
                    source_id=source.id,
                    run_id=run.id,
                    correlation_id=corr_id,
                    severity="warning",
                    category=ErrorCategory.INVALID_DATA.value,
                    message=f"{len(quarantine_rows)} record(s) quarantined due to validation failures",
                    details={"quarantined_count": len(quarantine_rows)},
                )
            )

        # Stage 6-7: Transactional DB persistence
        finish_now = datetime.now(UTC)
        try:
            counts = await persist_prepared_batch(
                session,
                source=source,
                config=config,
                run=run,
                prepared=prepared,
                quarantine_rows=quarantine_rows,
                is_partial=extraction.is_partial,
                extracted_count=extracted_count,
                now=finish_now,
            )
        except Exception as exc:
            await session.rollback()
            # Re-fetch run & source to log DB error cleanly
            source = await session.get(Source, source_id)  # type: ignore[assignment]
            run = await session.get(CollectionRun, run.id)  # type: ignore[assignment]
            return await _finalize_failed_run(
                session,
                source=source,
                run=run,
                corr_id=corr_id,
                category=ErrorCategory.DATABASE_FAILURE.value,
                message=f"Database persistence error: {exc}",
                details={"exception_type": type(exc).__name__},
                started_perf=started_perf,
            )

        duration_ms = int((time.perf_counter() - started_perf) * 1000)
        run.status = "partial" if extraction.is_partial else "succeeded"
        run.finished_at = finish_now
        run.duration_ms = duration_ms
        run.is_partial = extraction.is_partial
        run.pages_fetched = extraction.pages_fetched
        run.extracted_count = extracted_count
        run.new_count = counts["new_count"]
        run.updated_count = counts["updated_count"]
        run.unchanged_count = counts["unchanged_count"]
        run.duplicate_count = duplicate_count
        run.invalid_count = len(quarantine_rows)
        run.filtered_count = filtered_count
        run.missing_marked_count = counts["missing_marked_count"]
        run.retry_count = extraction.retry_count
        run.schema_health_score = schema_health
        run.metadata_json = {
            "warnings": extraction.warnings[:25],
            "extraction_duration_ms": extraction.duration_ms,
        }

        if extraction.warnings:
            session.add(
                CollectionError(
                    id=uuid.uuid4(),
                    source_id=source.id,
                    run_id=run.id,
                    correlation_id=corr_id,
                    severity="warning",
                    category=ErrorCategory.NETWORK_FAILURE.value,
                    message="; ".join(extraction.warnings[:5]),
                    details={"warnings": extraction.warnings[:25]},
                )
            )

        source.last_run_at = finish_now
        source.last_success_at = finish_now
        source.consecutive_failures = 0
        source.backoff_until = None
        source.last_extracted_count = extracted_count
        source.schema_health_score = schema_health
        source.next_run_at = compute_next_run_at(source, finish_now)

        await session.commit()

        # Invalidate in-memory RSS cache AFTER transaction commits
        if counts["new_count"] > 0 or counts["updated_count"] > 0:
            get_rss_cache().invalidate_all()

        logger.info(
            "collection_run_completed",
            source_id=str(source.id),
            run_id=str(run.id),
            status=run.status,
            extracted=extracted_count,
            new=counts["new_count"],
            updated=counts["updated_count"],
            unchanged=counts["unchanged_count"],
            duplicates=duplicate_count,
            invalid=len(quarantine_rows),
            duration_ms=duration_ms,
        )
        return run
    finally:
        correlation_id_ctx.reset(token)


async def _finalize_failed_run(
    session: AsyncSession,
    *,
    source: Source,
    run: CollectionRun,
    corr_id: str,
    category: str,
    message: str,
    details: dict[str, Any],
    started_perf: float,
) -> CollectionRun:
    now = datetime.now(UTC)
    duration_ms = int((time.perf_counter() - started_perf) * 1000)

    run.status = "failed"
    run.finished_at = now
    run.duration_ms = duration_ms
    run.error_category = category
    run.error_summary = message

    source.last_run_at = now
    source.consecutive_failures = int(source.consecutive_failures or 0) + 1
    backoff_minutes = min(60, 2 ** min(source.consecutive_failures, 6))
    source.backoff_until = now + timedelta(minutes=backoff_minutes)
    source.next_run_at = max(compute_next_run_at(source, now), source.backoff_until)

    severity = "critical" if source.consecutive_failures >= 5 else "error"
    session.add(
        CollectionError(
            id=uuid.uuid4(),
            source_id=source.id,
            run_id=run.id,
            correlation_id=corr_id,
            severity=severity,
            category=category,
            message=message,
            details=details,
            retry_attempt=source.consecutive_failures,
        )
    )
    await session.commit()

    logger.error(
        "collection_run_failed",
        source_id=str(source.id),
        run_id=str(run.id),
        category=category,
        consecutive_failures=source.consecutive_failures,
        message=message,
    )
    await send_alert_webhook(
        severity=severity,
        category=category,
        message=f"Collection failed for '{source.name}': {message}",
        source_name=source.name,
        correlation_id=corr_id,
        details={"consecutive_failures": source.consecutive_failures, **details},
        session=session,
    )
    return run


async def enforce_retention_policy(
    session: AsyncSession,
    *,
    max_run_days: int = 90,
    max_error_days: int = 90,
    max_quarantine_days: int = 30,
    max_versions_per_record: int = 50,
) -> dict[str, int]:
    """Prune expired runs, errors, quarantined rows, and excess record versions."""
    now = datetime.now(UTC)

    runs_res = await session.execute(
        delete(CollectionRun).where(
            CollectionRun.started_at < now - timedelta(days=max_run_days),
            CollectionRun.status != "running",
        )
    )
    err_res = await session.execute(
        delete(CollectionError).where(
            CollectionError.created_at < now - timedelta(days=max_error_days)
        )
    )
    quar_res = await session.execute(
        delete(QuarantinedRecord).where(
            QuarantinedRecord.created_at < now - timedelta(days=max_quarantine_days)
        )
    )

    # Keep only the latest N versions per record
    versions_deleted = 0
    if max_versions_per_record > 0:
        subq = (
            select(
                RecordVersion.id,
                func.row_number()
                .over(
                    partition_by=RecordVersion.record_id,
                    order_by=RecordVersion.version_number.desc(),
                )
                .label("rn"),
            )
            .subquery()
        )
        old_ver_ids = select(subq.c.id).where(subq.c.rn > max_versions_per_record)
        ver_res = await session.execute(
            delete(RecordVersion).where(RecordVersion.id.in_(old_ver_ids))
        )
        versions_deleted = int(ver_res.rowcount or 0)

    await session.commit()
    return {
        "runs_deleted": int(runs_res.rowcount or 0),
        "errors_deleted": int(err_res.rowcount or 0),
        "quarantined_deleted": int(quar_res.rowcount or 0),
        "versions_deleted": versions_deleted,
    }
