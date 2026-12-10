from datetime import UTC, datetime
from uuid import UUID

from sqlalchemy import desc, func, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.models import Category, Record, RecordCategory, RssFeed
from app.pipeline.filter_categorize import matches_filters
from app.rss.cache import CachedRssResponse, get_rss_cache
from app.rss.generator import generate_rss_xml


async def query_feed_records(
    session: AsyncSession,
    feed: RssFeed,
) -> tuple[list[Record], dict[UUID, list[str]]]:
    """Query persisted records matching a feed's source, category, and custom filter rules."""
    stmt = select(Record)
    if feed.source_id is not None:
        stmt = stmt.where(Record.source_id == feed.source_id)
    if not feed.include_missing:
        stmt = stmt.where(Record.is_missing.is_(False))
    if feed.category_id is not None:
        stmt = stmt.join(RecordCategory, RecordCategory.record_id == Record.id).where(
            RecordCategory.category_id == feed.category_id
        )

    if feed.update_policy in {"bump_pubdate", "new_entry_on_update"}:
        order_col = Record.last_changed_at
    else:
        order_col = func.coalesce(Record.published_at, Record.first_seen_at)

    limit = max(1, min(int(feed.item_limit or 50), 500))
    has_custom_filters = bool(
        feed.filter_rules
        and (feed.filter_rules.get("include") or feed.filter_rules.get("exclude"))
    )
    fetch_limit = min(limit * 4, 2000) if has_custom_filters else limit

    stmt = stmt.order_by(desc(order_col), desc(Record.first_seen_at)).limit(fetch_limit)
    rows = list((await session.execute(stmt)).scalars().all())

    if has_custom_filters:
        filtered: list[Record] = []
        for rec in rows:
            candidate = {
                "title": rec.title,
                "summary": rec.summary,
                "url": rec.canonical_url,
                **(rec.normalized_data or {}),
            }
            if matches_filters(candidate, feed.filter_rules):
                filtered.append(rec)
                if len(filtered) >= limit:
                    break
        rows = filtered

    record_ids = [r.id for r in rows]
    cats_by_record: dict[UUID, list[str]] = {rid: [] for rid in record_ids}
    if record_ids:
        cat_rows = (
            await session.execute(
                select(RecordCategory.record_id, Category.name)
                .join(Category, Category.id == RecordCategory.category_id)
                .where(RecordCategory.record_id.in_(record_ids))
                .order_by(Category.name.asc())
            )
        ).all()
        for rid, cname in cat_rows:
            cats_by_record.setdefault(rid, []).append(cname)

    return rows, cats_by_record


async def build_or_get_cached_rss(
    session: AsyncSession,
    *,
    feed: RssFeed,
    app_base_url: str,
    bypass_cache: bool = False,
) -> CachedRssResponse:
    cache = get_rss_cache()
    if not bypass_cache:
        cached = cache.get(feed.slug, feed.cache_version)
        if cached is not None:
            return cached

    records, cats_by_record = await query_feed_records(session, feed)
    self_url = f"{app_base_url}/rss/{feed.slug}.xml"
    generated = generate_rss_xml(
        feed=feed,
        records=records,
        record_categories=cats_by_record,
        self_url=self_url,
        app_base_url=app_base_url,
    )
    entry = CachedRssResponse(
        xml_bytes=generated.xml_bytes,
        etag=generated.etag,
        last_modified=generated.last_modified,
        item_count=generated.item_count,
        cache_version=feed.cache_version,
    )
    cache.put(feed.slug, entry)

    await session.execute(
        update(RssFeed).where(RssFeed.id == feed.id).values(last_built_at=datetime.now(UTC))
    )
    await session.commit()
    return entry
