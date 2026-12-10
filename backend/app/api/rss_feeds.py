import uuid
from datetime import UTC, datetime
from email.utils import parsedate_to_datetime
from typing import Any
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response, status
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_admin
from app.config import get_settings
from app.db.models import Category, CollectionError, RssFeed, Source, User
from app.db.session import get_db
from app.extraction.types import ErrorCategory
from app.pipeline.filter_categorize import slugify
from app.rss.cache import get_rss_cache
from app.rss.generator import (
    compute_item_guid,
    compute_item_pubdate,
    format_rfc2822,
    validate_rss_xml,
)
from app.rss.service import build_or_get_cached_rss, query_feed_records
from app.schemas.rss import RssFeedCreate, RssFeedResponse, RssFeedUpdate, RssPreviewResponse
from app.security.auth import generate_feed_token, verify_feed_token

router = APIRouter(tags=["rss"])


async def _serialize_feeds(
    db: AsyncSession,
    feeds: list[RssFeed],
    plaintext_tokens: dict[UUID, str] | None = None,
) -> list[RssFeedResponse]:
    if not feeds:
        return []
    settings = get_settings()
    source_ids = [f.source_id for f in feeds if f.source_id]
    cat_ids = [f.category_id for f in feeds if f.category_id]

    source_map: dict[UUID, str] = {}
    if source_ids:
        rows = (await db.execute(select(Source.id, Source.name).where(Source.id.in_(source_ids)))).all()
        source_map = {r[0]: r[1] for r in rows}

    cat_map: dict[UUID, str] = {}
    if cat_ids:
        rows = (
            await db.execute(select(Category.id, Category.name).where(Category.id.in_(cat_ids)))
        ).all()
        cat_map = {r[0]: r[1] for r in rows}

    out: list[RssFeedResponse] = []
    for f in feeds:
        dto = RssFeedResponse.model_validate(f)
        dto.source_name = source_map.get(f.source_id) if f.source_id else None
        dto.category_name = cat_map.get(f.category_id) if f.category_id else None
        dto.feed_url = f"{settings.app_base_url}/rss/{f.slug}.xml"
        if plaintext_tokens and f.id in plaintext_tokens:
            dto.plaintext_token = plaintext_tokens[f.id]
        out.append(dto)
    return out


@router.get("/api/rss-feeds", response_model=list[RssFeedResponse])
async def list_rss_feeds(
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> list[RssFeedResponse]:
    feeds = list(
        (await db.execute(select(RssFeed).order_by(RssFeed.created_at.desc()))).scalars().all()
    )
    return await _serialize_feeds(db, feeds)


@router.post("/api/rss-feeds", response_model=RssFeedResponse, status_code=status.HTTP_201_CREATED)
async def create_rss_feed(
    payload: RssFeedCreate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RssFeedResponse:
    slug = slugify(payload.slug or payload.name)
    exists = await db.scalar(select(RssFeed).where(RssFeed.slug == slug))
    if exists:
        raise HTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=f"An RSS feed with slug '{slug}' already exists",
        )

    plaintext_token: str | None = None
    token_hash: str | None = None
    token_prefix: str | None = None
    if payload.is_private:
        plaintext_token, token_hash, token_prefix = generate_feed_token()

    now = datetime.now(UTC)
    feed = RssFeed(
        id=uuid.uuid4(),
        name=payload.name.strip(),
        slug=slug,
        title=payload.title.strip(),
        description=payload.description,
        site_url=payload.site_url,
        source_id=payload.source_id,
        category_id=payload.category_id,
        filter_rules=payload.filter_rules,
        item_limit=payload.item_limit,
        update_policy=payload.update_policy,
        include_missing=payload.include_missing,
        is_enabled=payload.is_enabled,
        is_private=payload.is_private,
        access_token_hash=token_hash,
        access_token_prefix=token_prefix,
        cache_version=1,
        created_at=now,
        updated_at=now,
    )
    db.add(feed)
    await db.commit()
    await db.refresh(feed)
    return (
        await _serialize_feeds(
            db, [feed], {feed.id: plaintext_token} if plaintext_token else None
        )
    )[0]


@router.put("/api/rss-feeds/{feed_id}", response_model=RssFeedResponse)
async def update_rss_feed(
    feed_id: UUID,
    payload: RssFeedUpdate,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RssFeedResponse:
    feed = await db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")

    updates = payload.model_dump(exclude_unset=True)
    plaintext_token: str | None = None
    if updates.get("is_private") is True and not feed.access_token_hash:
        plaintext_token, feed.access_token_hash, feed.access_token_prefix = generate_feed_token()
    elif updates.get("is_private") is False:
        feed.access_token_hash = None
        feed.access_token_prefix = None

    for k, v in updates.items():
        setattr(feed, k, v)
    feed.cache_version += 1
    feed.updated_at = datetime.now(UTC)

    await db.commit()
    await db.refresh(feed)
    get_rss_cache().invalidate_slug(feed.slug)

    return (
        await _serialize_feeds(
            db, [feed], {feed.id: plaintext_token} if plaintext_token else None
        )
    )[0]


@router.delete("/api/rss-feeds/{feed_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_rss_feed(
    feed_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> None:
    feed = await db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")
    slug = feed.slug
    await db.delete(feed)
    await db.commit()
    get_rss_cache().invalidate_slug(slug)


@router.post("/api/rss-feeds/{feed_id}/rotate-token", response_model=RssFeedResponse)
async def rotate_feed_token(
    feed_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RssFeedResponse:
    feed = await db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")
    plaintext_token, token_hash, token_prefix = generate_feed_token()
    feed.is_private = True
    feed.access_token_hash = token_hash
    feed.access_token_prefix = token_prefix
    feed.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(feed)
    return (await _serialize_feeds(db, [feed], {feed.id: plaintext_token}))[0]


@router.post("/api/rss-feeds/{feed_id}/revoke-token", response_model=RssFeedResponse)
async def revoke_feed_token(
    feed_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RssFeedResponse:
    feed = await db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")
    feed.is_private = True
    feed.access_token_hash = None
    feed.access_token_prefix = None
    feed.updated_at = datetime.now(UTC)
    await db.commit()
    await db.refresh(feed)
    return (await _serialize_feeds(db, [feed]))[0]


@router.get("/api/rss-feeds/{feed_id}/preview", response_model=RssPreviewResponse)
async def preview_rss_feed(
    feed_id: UUID,
    db: AsyncSession = Depends(get_db),
    _: User = Depends(get_current_admin),
) -> RssPreviewResponse:
    feed = await db.get(RssFeed, feed_id)
    if feed is None:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")

    settings = get_settings()
    cached = await build_or_get_cached_rss(
        db, feed=feed, app_base_url=settings.app_base_url, bypass_cache=True
    )
    records, cats_by_rec = await query_feed_records(db, feed)
    validation = validate_rss_xml(cached.xml_bytes)

    preview_items: list[dict[str, Any]] = [
        {
            "record_id": str(r.id),
            "title": r.title,
            "link": r.canonical_url or f"{settings.app_base_url}/records/{r.id}",
            "guid": compute_item_guid(r, feed.update_policy),
            "pub_date": compute_item_pubdate(r, feed.update_policy).isoformat(),
            "summary": r.summary,
            "categories": cats_by_rec.get(r.id, []),
            "version_count": r.version_count,
        }
        for r in records
    ]

    return RssPreviewResponse(
        feed_id=feed.id,
        slug=feed.slug,
        item_count=cached.item_count,
        etag=cached.etag,
        last_modified=cached.last_modified,
        validation=validation,
        items=preview_items,
        raw_xml=cached.xml_bytes.decode("utf-8"),
    )


@router.get("/rss/{slug}.xml")
async def serve_rss_feed(
    slug: str,
    request: Request,
    token: str | None = Query(default=None),
    db: AsyncSession = Depends(get_db),
) -> Response:
    """Serve standards-compliant RSS 2.0 XML with ETag, Last-Modified, 304, and private token auth."""
    feed = await db.scalar(select(RssFeed).where(RssFeed.slug == slug))
    if feed is None or not feed.is_enabled:
        raise HTTPException(status_code=status.HTTP_404_NOT_FOUND, detail="RSS feed not found")

    if feed.is_private:
        presented_token = token
        auth_header = request.headers.get("authorization")
        if not presented_token and auth_header and auth_header.lower().startswith("bearer "):
            presented_token = auth_header[7:].strip()
        if not presented_token or not verify_feed_token(presented_token, feed.access_token_hash):
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Valid feed access token required",
                headers={"WWW-Authenticate": "Bearer"},
            )

    settings = get_settings()
    try:
        cached = await build_or_get_cached_rss(
            db, feed=feed, app_base_url=settings.app_base_url
        )
    except Exception as exc:
        db.add(
            CollectionError(
                id=uuid.uuid4(),
                source_id=feed.source_id,
                correlation_id=uuid.uuid4().hex[:16],
                severity="error",
                category=ErrorCategory.RSS_GENERATION_FAILURE.value,
                message=f"RSS generation failed for feed '{feed.slug}': {exc}",
                details={"feed_id": str(feed.id)},
            )
        )
        await db.commit()
        raise HTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail="Failed to generate RSS feed",
        ) from exc

    last_modified_str = format_rfc2822(cached.last_modified)
    common_headers = {
        "ETag": cached.etag,
        "Last-Modified": last_modified_str,
        "Cache-Control": "private, max-age=60" if feed.is_private else "public, max-age=60",
    }

    if_none_match = request.headers.get("if-none-match")
    if if_none_match and cached.etag in [t.strip() for t in if_none_match.split(",")]:
        return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=common_headers)

    if_modified_since = request.headers.get("if-modified-since")
    if if_modified_since:
        try:
            ims_dt = parsedate_to_datetime(if_modified_since)
            if ims_dt.tzinfo is None:
                ims_dt = ims_dt.replace(tzinfo=UTC)
            if cached.last_modified <= ims_dt.astimezone(UTC):
                return Response(status_code=status.HTTP_304_NOT_MODIFIED, headers=common_headers)
        except (TypeError, ValueError):
            pass

    return Response(
        content=cached.xml_bytes,
        media_type="application/rss+xml; charset=utf-8",
        headers=common_headers,
    )
