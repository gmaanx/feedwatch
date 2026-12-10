import csv
import io
import json
from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Response, status
from fastapi.responses import StreamingResponse
from sqlalchemy import asc, desc, func, or_, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin
from app.db.models import Category, Record, RecordCategory, RecordVersion, Source, User
from app.db.session import get_db
from app.pipeline.diff import compute_field_diff
from app.schemas.ops import CategoryResponse
from app.schemas.record import (
    PaginatedRecordsResponse,
    RecordDetailResponse,
    RecordListItem,
    RecordVersionResponse,
    VersionDiffResponse,
)

router = APIRouter(tags=["records"])


def _build_record_filters(
    stmt: Any,
    *,
    q: str | None,
    source_id: UUID | None,
    category_id: UUID | None,
    is_missing: bool | None,
    date_from: datetime | None,
    date_to: datetime | None,
) -> Any:
    if source_id is not None:
        stmt = stmt.where(Record.source_id == source_id)
    if is_missing is not None:
        stmt = stmt.where(Record.is_missing.is_(is_missing))
    if category_id is not None:
        stmt = stmt.join(RecordCategory, RecordCategory.record_id == Record.id).where(
            RecordCategory.category_id == category_id
        )
    if q and q.strip():
        pattern = f"%{q.strip()}%"
        stmt = stmt.where(
            or_(
                Record.title.ilike(pattern),
                Record.summary.ilike(pattern),
                Record.external_id.ilike(pattern),
                Record.canonical_url.ilike(pattern),
            )
        )
    if date_from is not None:
        stmt = stmt.where(Record.last_changed_at >= date_from)
    if date_to is not None:
        stmt = stmt.where(Record.last_changed_at <= date_to)
    return stmt


async def _hydrate_record_list(
    db: AsyncSession, records: list[Record]
) -> list[RecordListItem]:
    if not records:
        return []
    rec_ids = [r.id for r in records]
    source_ids = list({r.source_id for r in records})

    source_rows = (
        await db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids)))
    ).all()
    source_map = {row[0]: row[1] for row in source_rows}

    cat_rows = (
        await db.execute(
            select(RecordCategory.record_id, Category.name)
            .join(Category, Category.id == RecordCategory.category_id)
            .where(RecordCategory.record_id.in_(rec_ids))
            .order_by(Category.name.asc())
        )
    ).all()
    cat_map: dict[UUID, list[str]] = {rid: [] for rid in rec_ids}
    for rid, cname in cat_rows:
        cat_map.setdefault(rid, []).append(cname)

    items: list[RecordListItem] = []
    for rec in records:
        dto = RecordListItem.model_validate(rec)
        dto.source_name = source_map.get(rec.source_id, "")
        dto.categories = cat_map.get(rec.id, [])
        items.append(dto)
    return items


@router.get("/api/categories", response_model=list[CategoryResponse])
async def list_categories(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[CategoryResponse]:
    rows = (
        await db.execute(
            select(Category, func.count(RecordCategory.record_id))
            .outerjoin(RecordCategory, RecordCategory.category_id == Category.id)
            .group_by(Category.id)
            .order_by(Category.name.asc())
        )
    ).all()
    out: list[CategoryResponse] = []
    for cat, cnt in rows:
        item = CategoryResponse.model_validate(cat)
        item.record_count = int(cnt or 0)
        out.append(item)
    return out


@router.get("/api/records", response_model=PaginatedRecordsResponse)
async def list_records(
    q: str | None = Query(default=None),
    source_id: UUID | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    is_missing: bool | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    sort_by: Literal[
        "last_changed_at", "first_seen_at", "last_seen_at", "published_at", "title", "version_count"
    ] = Query(default="last_changed_at"),
    sort_dir: Literal["asc", "desc"] = Query(default="desc"),
    page: int = Query(default=1, ge=1),
    page_size: int = Query(default=25, ge=1, le=200),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> PaginatedRecordsResponse:
    count_stmt = _build_record_filters(
        select(func.count(Record.id)),
        q=q,
        source_id=source_id,
        category_id=category_id,
        is_missing=is_missing,
        date_from=date_from,
        date_to=date_to,
    )
    total = int((await db.scalar(count_stmt)) or 0)

    sort_col = getattr(Record, sort_by)
    order_expr = asc(sort_col) if sort_dir == "asc" else desc(sort_col)

    data_stmt = _build_record_filters(
        select(Record),
        q=q,
        source_id=source_id,
        category_id=category_id,
        is_missing=is_missing,
        date_from=date_from,
        date_to=date_to,
    )
    data_stmt = (
        data_stmt.order_by(order_expr, desc(Record.id))
        .offset((page - 1) * page_size)
        .limit(page_size)
    )
    records = list((await db.execute(data_stmt)).scalars().all())
    hydrated = await _hydrate_record_list(db, records)
    total_pages = max(1, (total + page_size - 1) // page_size) if total > 0 else 1

    return PaginatedRecordsResponse(
        items=hydrated,
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
    )


@router.get("/api/records/export")
async def export_records(
    format: Literal["csv", "json"] = Query(default="csv"),
    q: str | None = Query(default=None),
    source_id: UUID | None = Query(default=None),
    category_id: UUID | None = Query(default=None),
    is_missing: bool | None = Query(default=None),
    date_from: datetime | None = Query(default=None),
    date_to: datetime | None = Query(default=None),
    limit: int = Query(default=5000, ge=1, le=50000),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> Response:
    stmt = _build_record_filters(
        select(Record),
        q=q,
        source_id=source_id,
        category_id=category_id,
        is_missing=is_missing,
        date_from=date_from,
        date_to=date_to,
    )
    stmt = stmt.order_by(desc(Record.last_changed_at)).limit(limit)
    records = list((await db.execute(stmt)).scalars().all())
    hydrated = await _hydrate_record_list(db, records)
    raw_by_id = {r.id: r for r in records}

    if format == "json":
        payload = [
            {
                **item.model_dump(mode="json"),
                "normalized_data": raw_by_id[item.id].normalized_data,
            }
            for item in hydrated
        ]
        return Response(
            content=json.dumps(payload, indent=2, default=str),
            media_type="application/json; charset=utf-8",
            headers={"Content-Disposition": 'attachment; filename="feedwatch-records.json"'},
        )

    buf = io.StringIO()
    writer = csv.writer(buf)
    writer.writerow(
        [
            "id",
            "source_name",
            "external_id",
            "title",
            "summary",
            "canonical_url",
            "categories",
            "version_count",
            "is_missing",
            "published_at",
            "first_seen_at",
            "last_seen_at",
            "last_changed_at",
            "rss_guid",
        ]
    )
    for item in hydrated:
        writer.writerow(
            [
                str(item.id),
                item.source_name,
                item.external_id,
                item.title,
                item.summary or "",
                item.canonical_url or "",
                "; ".join(item.categories),
                item.version_count,
                item.is_missing,
                item.published_at.isoformat() if item.published_at else "",
                item.first_seen_at.isoformat(),
                item.last_seen_at.isoformat(),
                item.last_changed_at.isoformat(),
                item.rss_guid,
            ]
        )

    buf.seek(0)
    return StreamingResponse(
        iter([buf.getvalue()]),
        media_type="text/csv; charset=utf-8",
        headers={"Content-Disposition": 'attachment; filename="feedwatch-records.csv"'},
    )


@router.get("/api/records/{record_id}", response_model=RecordDetailResponse)
async def get_record_detail(
    record_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RecordDetailResponse:
    record = await db.get(Record, record_id)
    if record is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="Record not found")

    hydrated = (await _hydrate_record_list(db, [record]))[0]
    versions = (
        await db.execute(
            select(RecordVersion)
            .where(RecordVersion.record_id == record.id)
            .order_by(RecordVersion.version_number.desc())
        )
    ).scalars().all()

    return RecordDetailResponse(
        **hydrated.model_dump(),
        normalized_data=record.normalized_data,
        raw_data=record.raw_data,
        consecutive_missing_runs=record.consecutive_missing_runs,
        versions=[RecordVersionResponse.model_validate(v) for v in versions],
    )


@router.get("/api/records/{record_id}/diff", response_model=VersionDiffResponse)
async def diff_record_versions(
    record_id: UUID,
    from_version: int = Query(..., ge=1),
    to_version: int = Query(..., ge=1),
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> VersionDiffResponse:
    v1 = await db.scalar(
        select(RecordVersion).where(
            RecordVersion.record_id == record_id,
            RecordVersion.version_number == from_version,
        )
    )
    v2 = await db.scalar(
        select(RecordVersion).where(
            RecordVersion.record_id == record_id,
            RecordVersion.version_number == to_version,
        )
    )
    if v1 is None or v2 is None:
        raise HTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Requested version number(s) not found for this record",
        )

    diff = compute_field_diff(v1.normalized_data, v2.normalized_data)
    if v1.title != v2.title and "title" not in diff:
        diff["title"] = {"change": "modified", "old": v1.title, "new": v2.title}
    if v1.summary != v2.summary and "summary" not in diff:
        diff["summary"] = {"change": "modified", "old": v1.summary, "new": v2.summary}
    if v1.canonical_url != v2.canonical_url and "url" not in diff:
        diff["url"] = {"change": "modified", "old": v1.canonical_url, "new": v2.canonical_url}

    return VersionDiffResponse(
        record_id=record_id,
        from_version=from_version,
        to_version=to_version,
        diff=diff,
    )
