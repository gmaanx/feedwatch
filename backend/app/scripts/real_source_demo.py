"""Real Public Data Demonstration (Section 14B).

Verifies accessibility & robots.txt for the US Federal Register official public API
(https://www.federalregister.gov/api/v1/documents.json) — a documented, open-access,
US public-domain REST API requiring no authentication — extracts live records,
persists them to PostgreSQL, runs an idempotent second pass, generates a live RSS 2.0
feed, and validates XML with both FeedWatch validator and feedparser.
"""

import asyncio
import json
import uuid
from datetime import UTC, datetime

import feedparser
from sqlalchemy import func, select

from app.config import get_settings
from app.db.models import Record, RssFeed, Source, SourceConfig
from app.db.session import dispose_engine, get_session_factory
from app.extraction.assessment import assess_source_capability
from app.extraction.http_client import close_http_client
from app.pipeline.ingest import run_source_collection
from app.rss.generator import validate_rss_xml
from app.rss.service import build_or_get_cached_rss

REAL_PUBLIC_API_URL = "https://www.federalregister.gov/api/v1/documents.json"


async def run_real_source_demo() -> dict:
    # Step 1: Verify accessibility, HTTP status, and robots.txt permissions
    assessment = await assess_source_capability(
        f"{REAL_PUBLIC_API_URL}?per_page=10&order=newest",
        respect_robots_txt=True,
    )
    if not assessment.reachable:
        return {
            "status": "blocked",
            "source_url": REAL_PUBLIC_API_URL,
            "block_reason": assessment.block_reason,
            "robots_allowed": assessment.robots_allowed,
            "http_status": assessment.http_status,
            "suggested_alternatives": assessment.suggested_alternatives,
        }

    factory = get_session_factory()
    now = datetime.now(UTC)
    slug = "us-federal-register-public-api"

    async with factory() as session:
        source = await session.scalar(select(Source).where(Source.slug == slug))
        if source is None:
            source = Source(
                id=uuid.uuid4(),
                name="US Federal Register (Public API Demo)",
                slug=slug,
                base_url=REAL_PUBLIC_API_URL,
                description=(
                    "Demonstration Mode B: Official US Government Federal Register public JSON API "
                    "(public domain, documented REST API, robots.txt verified)."
                ),
                extraction_method="api_json",
                is_enabled=True,
                is_paused=False,
                schedule_type="interval",
                interval_seconds=3600,
                timeout_seconds=25,
                max_retries=2,
                rate_limit_rps=1.0,
                respect_robots_txt=True,
                default_categories=["Public Demo", "Federal Register"],
                created_at=now,
                updated_at=now,
            )
            cfg = SourceConfig(
                id=uuid.uuid4(),
                source_id=source.id,
                version=1,
                is_active=True,
                adapter_config={
                    "items_path": "results",
                    "query_params": {"per_page": 15, "order": "newest"},
                },
                field_mappings={
                    "id": {"source": "document_number", "type": "string", "required": True},
                    "title": {"source": "title", "type": "string", "required": True},
                    "url": {"source": "html_url", "type": "url", "required": True},
                    "summary": {"source": "abstract", "type": "string"},
                    "category": {"source": "type", "type": "string"},
                    "published_at": {"source": "publication_date", "type": "datetime"},
                    "citation": {"source": "citation", "type": "string"},
                    "agencies": {"source": "agencies[*].name", "type": "list"},
                },
                identity_config={"strategy": "field", "field": "id"},
                pagination_config={"mode": "none"},
                detail_config={"enabled": False},
                filter_config={},
                category_rules=[],
                volatile_fields=[],
                notes="Real public API demonstration source",
                created_at=now,
            )
            session.add_all([source, cfg])
            await session.commit()
        source_id = source.id

    # Step 2: Run live extraction & persistence (Run 1)
    async with factory() as session:
        run1 = await run_source_collection(session, source_id, trigger_type="manual")

    # Step 3: Run idempotent verification pass (Run 2 -> 0 duplicates)
    async with factory() as session:
        run2 = await run_source_collection(session, source_id, trigger_type="manual")

    # Step 4: Create/refresh RSS 2.0 feed & validate XML
    async with factory() as session:
        feed = await session.scalar(select(RssFeed).where(RssFeed.slug == slug))
        if feed is None:
            feed = RssFeed(
                id=uuid.uuid4(),
                name="Federal Register Live Demo Feed",
                slug=slug,
                title="FeedWatch Real Public Demo — US Federal Register Documents",
                description="Live RSS 2.0 feed generated from persisted Federal Register API records.",
                site_url="https://www.federalregister.gov/",
                source_id=source_id,
                item_limit=25,
                update_policy="keep_original",
                is_enabled=True,
                is_private=False,
                created_at=now,
                updated_at=now,
            )
            session.add(feed)
            await session.commit()

        rss_resp = await build_or_get_cached_rss(
            session,
            feed=feed,
            app_base_url=get_settings().app_base_url,
            bypass_cache=True,
        )
        validation = validate_rss_xml(rss_resp.xml_bytes)
        parsed = feedparser.parse(rss_resp.xml_bytes)

        total_persisted = await session.scalar(
            select(func.count(Record.id)).where(Record.source_id == source_id)
        )
        sample_records = (
            await session.execute(
                select(Record)
                .where(Record.source_id == source_id)
                .order_by(Record.published_at.desc().nullslast())
                .limit(5)
            )
        ).scalars().all()

    return {
        "status": "verified",
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "source_url": REAL_PUBLIC_API_URL,
        "assessment": {
            "reachable": assessment.reachable,
            "http_status": assessment.http_status,
            "content_type": assessment.content_type,
            "robots_allowed": assessment.robots_allowed,
            "recommended_method": assessment.recommended_method,
        },
        "run1": {
            "status": run1.status,
            "extracted_count": run1.extracted_count,
            "new_count": run1.new_count,
            "updated_count": run1.updated_count,
            "invalid_count": run1.invalid_count,
            "duration_ms": run1.duration_ms,
        },
        "run2_idempotency": {
            "status": run2.status,
            "extracted_count": run2.extracted_count,
            "new_count": run2.new_count,
            "updated_count": run2.updated_count,
            "unchanged_count": run2.unchanged_count,
        },
        "total_persisted_records": int(total_persisted or 0),
        "rss_feed": {
            "slug": slug,
            "item_count": rss_resp.item_count,
            "etag": rss_resp.etag,
            "xml_valid": validation["valid"],
            "xml_errors": validation["errors"],
            "feedparser_bozo": int(parsed.bozo),
            "feedparser_entries": len(parsed.entries),
        },
        "sample_records": [
            {
                "external_id": r.external_id,
                "title": r.title,
                "canonical_url": r.canonical_url,
                "published_at": r.published_at.isoformat() if r.published_at else None,
                "rss_guid": r.rss_guid,
            }
            for r in sample_records
        ],
    }


async def main() -> None:
    try:
        result = await run_real_source_demo()
        print(json.dumps(result, indent=2))
    finally:
        await close_http_client()
        await dispose_engine()


if __name__ == "__main__":
    asyncio.run(main())
