"""Repeatable Performance Benchmark Suite (Section 12).

Measures actual pipeline performance against live PostgreSQL at 1,000, 10,000, and 100,000 records:
- Synthetic fixture extraction / generation duration
- In-memory normalization, validation, identity & content hashing throughput
- PostgreSQL transactional batch write throughput (initial insert & idempotent duplicate pass)
- RSS 2.0 XML generation latency (cold miss, warm cache hit)
- API server-side paginated query latency
- Process resident memory (RSS MB) without profiler distortion
"""

import asyncio
import ctypes
import gc
import json
import os
import sys
import time
import uuid
from datetime import UTC, datetime, timedelta
from typing import Any

from sqlalchemy import delete, func, select

from app.config import get_settings
from app.db.models import Record, RssFeed, Source, SourceConfig
from app.db.session import dispose_engine, get_session_factory
from app.extraction.types import ExtractionResult, RawExtractedItem
from app.pipeline.ingest import (
    get_active_source_config,
    process_raw_items,
    run_source_collection,
)
from app.rss.cache import get_rss_cache
from app.rss.service import build_or_get_cached_rss


def get_process_rss_mb() -> float:
    if sys.platform == "win32":
        class _ProcessMemoryCounters(ctypes.Structure):
            _fields_ = [
                ("cb", ctypes.c_uint32),
                ("PageFaultCount", ctypes.c_uint32),
                ("PeakWorkingSetSize", ctypes.c_size_t),
                ("WorkingSetSize", ctypes.c_size_t),
                ("QuotaPeakPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPagedPoolUsage", ctypes.c_size_t),
                ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t),
                ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                ("PagefileUsage", ctypes.c_size_t),
                ("PeakPagefileUsage", ctypes.c_size_t),
            ]

        counters = _ProcessMemoryCounters()
        counters.cb = ctypes.sizeof(counters)
        get_proc = ctypes.windll.kernel32.GetCurrentProcess
        get_proc.restype = ctypes.c_void_p
        get_mem = ctypes.windll.psapi.GetProcessMemoryInfo
        get_mem.argtypes = [ctypes.c_void_p, ctypes.c_void_p, ctypes.c_uint32]
        get_mem.restype = ctypes.c_int
        handle = get_proc()
        if get_mem(handle, ctypes.byref(counters), counters.cb):
            return round(counters.WorkingSetSize / (1024 * 1024), 2)
        return 0.0
    else:
        import resource

        usage = resource.getrusage(resource.RUSAGE_SELF).ru_maxrss
        return round(usage / 1024.0, 2)


def generate_controlled_items(count: int, base_url: str) -> list[RawExtractedItem]:
    now = datetime(2026, 12, 1, 12, 0, 0, tzinfo=UTC)
    categories = ("Security", "Compliance", "Infrastructure", "Database", "Engineering")
    severities = ("Low", "Medium", "High", "Critical")
    items: list[RawExtractedItem] = []
    for i in range(count):
        pub = (now - timedelta(minutes=i)).isoformat()
        items.append(
            RawExtractedItem(
                data={
                    "id": f"BENCH-{count}-{i:06d}",
                    "title": f"Controlled Benchmark Record #{i + 1} for {categories[i % 5]}",
                    "url": f"{base_url}/bench/{count}/{i}?utm_source=bench",
                    "category": categories[i % 5],
                    "severity": severities[i % 4],
                    "status": "Published",
                    "published_at": pub,
                    "summary": f"Deterministic benchmark summary payload index {i + 1}.",
                    "scraped_epoch_volatile": "volatile-ts",
                },
                source_url=base_url,
                page_number=(i // 100) + 1,
            )
        )
    return items


async def cleanup_old_benchmarks() -> None:
    factory = get_session_factory()
    async with factory() as session:
        await session.execute(delete(RssFeed).where(RssFeed.slug.like("bench-%")))
        await session.execute(delete(Source).where(Source.slug.like("bench-%")))
        await session.commit()


async def run_tier_benchmark(record_count: int) -> dict[str, Any]:
    factory = get_session_factory()
    base_url = "https://benchmark.feedwatch.invalid"
    slug = f"bench-{record_count}-{uuid.uuid4().hex[:6]}"
    gc.collect()
    mem_before_mb = get_process_rss_mb()

    async with factory() as session:
        now = datetime.now(UTC)
        source = Source(
            id=uuid.uuid4(),
            name=f"Benchmark {record_count} ({slug})",
            slug=slug,
            base_url=base_url,
            extraction_method="api_json",
            is_enabled=False,
            created_at=now,
            updated_at=now,
        )
        cfg = SourceConfig(
            id=uuid.uuid4(),
            source_id=source.id,
            version=1,
            is_active=True,
            adapter_config={"items_path": "items"},
            field_mappings={
                "id": {"source": "id", "type": "string", "required": True},
                "title": {"source": "title", "type": "string", "required": True},
                "url": {"source": "url", "type": "url"},
                "category": {"source": "category", "type": "string"},
                "severity": {"source": "severity", "type": "string"},
                "published_at": {"source": "published_at", "type": "datetime"},
                "summary": {"source": "summary", "type": "string"},
            },
            identity_config={"strategy": "field", "field": "id"},
            volatile_fields=["scraped_epoch_volatile"],
            created_at=now,
        )
        feed = RssFeed(
            id=uuid.uuid4(),
            name=f"Bench Feed {record_count}",
            slug=slug,
            title=f"Benchmark Feed ({record_count} records)",
            description="Benchmark RSS 2.0 feed",
            source_id=source.id,
            item_limit=100,
            update_policy="keep_original",
            created_at=now,
            updated_at=now,
        )
        session.add(source)
        await session.flush()
        session.add_all([cfg, feed])
        await session.commit()
        source_id = source.id
        feed_id = feed.id

    try:
        t0 = time.perf_counter()
        raw_items = generate_controlled_items(record_count, base_url)
        extract_ms = (time.perf_counter() - t0) * 1000.0

        async with factory() as session:
            active_cfg = await get_active_source_config(session, source_id)
            assert active_cfg is not None
        t1 = time.perf_counter()
        prepared, _, _, _ = process_raw_items(
            raw_items,
            source_base_url=base_url,
            default_categories=[],
            config=active_cfg,
        )
        process_s = time.perf_counter() - t1
        process_rps = len(prepared) / max(process_s, 1e-6)
        del prepared

        extraction = ExtractionResult(
            items=raw_items,
            pages_fetched=max(1, record_count // 100),
            is_partial=False,
            duration_ms=int(extract_ms),
        )
        t2 = time.perf_counter()
        async with factory() as session:
            run_initial = await run_source_collection(
                session, source_id, trigger_type="manual", pre_extracted=extraction
            )
        initial_db_s = time.perf_counter() - t2
        initial_write_rps = record_count / max(initial_db_s, 1e-6)

        t3 = time.perf_counter()
        async with factory() as session:
            run_dup = await run_source_collection(
                session, source_id, trigger_type="manual", pre_extracted=extraction
            )
        dup_s = time.perf_counter() - t3
        dup_rps = record_count / max(dup_s, 1e-6)

        get_rss_cache().invalidate_all()
        async with factory() as session:
            feed_obj = await session.get(RssFeed, feed_id)
            assert feed_obj is not None
            t4 = time.perf_counter()
            cold_rss = await build_or_get_cached_rss(
                session, feed=feed_obj, app_base_url="http://localhost:8000"
            )
            rss_cold_ms = (time.perf_counter() - t4) * 1000.0

            t5 = time.perf_counter()
            warm_rss = await build_or_get_cached_rss(
                session, feed=feed_obj, app_base_url="http://localhost:8000"
            )
            rss_warm_ms = (time.perf_counter() - t5) * 1000.0
            assert cold_rss.etag == warm_rss.etag

        async with factory() as session:
            t6 = time.perf_counter()
            total = await session.scalar(
                select(func.count(Record.id)).where(Record.source_id == source_id)
            )
            page1 = (
                await session.execute(
                    select(Record)
                    .where(Record.source_id == source_id)
                    .order_by(Record.last_changed_at.desc())
                    .limit(25)
                    .offset(0)
                )
            ).scalars().all()
            api_page_ms = (time.perf_counter() - t6) * 1000.0
            assert total == record_count and len(page1) == 25

        mem_after_mb = get_process_rss_mb()
    finally:
        async with factory() as session:
            await session.execute(delete(RssFeed).where(RssFeed.id == feed_id))
            await session.execute(delete(Source).where(Source.id == source_id))
            await session.commit()

    return {
        "record_count": record_count,
        "extraction_fixture_ms": round(extract_ms, 2),
        "processing_seconds": round(process_s, 3),
        "processing_records_per_sec": round(process_rps, 1),
        "initial_ingest_seconds": round(initial_db_s, 3),
        "initial_write_records_per_sec": round(initial_write_rps, 1),
        "initial_new_count": run_initial.new_count,
        "duplicate_pass_seconds": round(dup_s, 3),
        "duplicate_pass_records_per_sec": round(dup_rps, 1),
        "duplicate_pass_new": run_dup.new_count,
        "duplicate_pass_updated": run_dup.updated_count,
        "duplicate_pass_unchanged": run_dup.unchanged_count,
        "rss_cold_ms": round(rss_cold_ms, 2),
        "rss_warm_cache_ms": round(rss_warm_ms, 3),
        "api_paginated_query_ms": round(api_page_ms, 2),
        "process_rss_before_mb": mem_before_mb,
        "process_rss_after_mb": mem_after_mb,
    }


async def main() -> None:
    tiers_env = os.getenv("BENCHMARK_TIERS", "1000,10000,100000")
    tiers = [int(t.strip()) for t in tiers_env.split(",") if t.strip()]
    results = []
    try:
        await cleanup_old_benchmarks()
        for tier in tiers:
            res = await run_tier_benchmark(tier)
            results.append(res)
            print(json.dumps(res), flush=True)
    finally:
        await dispose_engine()

    summary = {
        "timestamp_utc": datetime.now(UTC).isoformat(),
        "database_url_redacted": get_settings().database_url.split("@")[-1],
        "tiers": results,
    }
    print("\n=== BENCHMARK SUMMARY JSON ===")
    print(json.dumps(summary, indent=2))


if __name__ == "__main__":
    asyncio.run(main())
