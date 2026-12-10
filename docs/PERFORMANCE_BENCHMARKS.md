# FeedWatch Performance Benchmarks

All measurements below are **actual measured results** executed on **2026-12-10 UTC** against a live **PostgreSQL 16.8** server (`127.0.0.1:5432/feedwatch`, default 128 MB shared buffers) running on Windows 64-bit with **Python 3.12.0**, **SQLAlchemy 2.1**, and **asyncpg 0.32**.

## How to Reproduce

```bash
cd backend
BENCHMARK_TIERS=1000,10000,100000 uv run python -m app.scripts.benchmark
```

Source harness: [`backend/app/scripts/benchmark.py`](../backend/app/scripts/benchmark.py).

## Measured Results (Controlled Fixtures: 1k, 10k, 100k Records)

Each tier inserts `N` unique records (creating `N` rows in `records`, `N` rows in `record_versions`, and `N` rows in `record_categories` = `3N` indexed PostgreSQL rows inside transactional 1,000-row chunks), runs a full idempotent duplicate pass over all `N` records, builds a 100-item RSS 2.0 XML feed (cold miss + warm cache hit), executes a server-side paginated query (`COUNT(*) + ORDER BY last_changed_at DESC LIMIT 25`), and measures Windows process working-set RSS memory.

| Metric | 1,000 Records | 10,000 Records | 100,000 Records |
|---|---:|---:|---:|
| Controlled fixture generation | 4.42 ms | 61.57 ms | 604.17 ms |
| In-memory processing duration (normalize + validate + hash + categorize) | 0.145 s | 1.456 s | 15.321 s |
| **Processing throughput** | **6,873.7 rec/s** | **6,869.6 rec/s** | **6,527.2 rec/s** |
| Initial transactional DB ingest (records + v1 versions + categories) | 0.726 s | 4.703 s | 53.887 s |
| **Initial DB write throughput** | **1,378.1 rec/s** | **2,126.2 rec/s** | **1,855.7 rec/s** |
| Initial new records persisted | 1,000 | 10,000 | 100,000 |
| Idempotent duplicate re-ingestion duration | 0.256 s | 2.550 s | 47.784 s |
| **Duplicate pass throughput** | **3,902.8 rec/s** | **3,921.6 rec/s** | **2,092.8 rec/s** |
| Duplicate pass new / updated / unchanged | 0 / 0 / 1,000 | 0 / 0 / 10,000 | 0 / 0 / 100,000 |
| **RSS 2.0 latency (cold DB build, 100 items)** | **16.61 ms** | **29.51 ms** | **461.36 ms** |
| **RSS 2.0 latency (warm cache hit)** | **0.011 ms** | **0.012 ms** | **0.010 ms** |
| **API paginated query latency (`COUNT` + page 1)** | **7.86 ms** | **8.21 ms** | **428.92 ms** |
| Process RSS memory (before -> after tier) | 81.12 -> 89.01 MB | 89.01 -> 109.33 MB | 106.33 -> 192.60 MB |

## Optimizations Verified Through Benchmarking

Running the benchmark at 10k and 100k scale surfaced and drove three major optimizations before final sign-off:

1. **Eliminated `NOT IN (seen_external_ids)` Bind-Parameter Explosion**: Replacing an `IN/NOT IN` list during missing-record reconciliation with a set-based SQL update over `WHERE source_id = :sid AND last_seen_at < :now` eliminated PostgreSQL/asyncpg's 32,767 bind-parameter ceiling at 100k records and removed Python memory overhead for unseen rows.
2. **Asyncpg Binary `executemany` Chunked Upserts**: Passing record/version/category chunks as parameter arrays to `pg_insert(...).on_conflict_do_nothing()` lifted initial DB write throughput from ~162 rec/s (pre-optimization) to **~1,856–2,126 rec/s** across 10k–100k records (**~12x improvement**).
3. **C `datetime.fromisoformat()` & ASCII Fast Paths**: Attempting Python 3.12's native C `fromisoformat()` before `dateutil.parser.parse()` and bypassing Unicode NFKC normalization for ASCII strings raised in-memory processing throughput from ~821 rec/s to **~6,527–6,874 rec/s** (**~8x improvement**), scaling linearly from 1k to 100k.

## Observed Bottlenecks & Scaling Notes
- At 100,000 records on a single source, cold RSS builds (~461 ms) and exact `COUNT(*)` pagination (~429 ms) reflect PostgreSQL sequential/bitmap scans across uncached pages; warm RSS cache hits remain sub-millisecond (**0.010 ms**). For multi-million-row deployments, adding PostgreSQL `pg_trgm` GIN indexes for substring search and keyset/cursor pagination or estimated counts would keep deep-page queries under 20 ms.
