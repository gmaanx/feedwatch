# FeedWatch System Architecture

## High-Level Component Architecture

```mermaid
flowchart TB
    subgraph ClientLayer["Client & Consumer Layer"]
        UI["Admin Dashboard\n(React + TypeScript + Tailwind)"]
        RSSReader["RSS Readers & Aggregators\n(Conditional GET: ETag / Last-Modified)"]
        Webhook["Alert Webhook Receiver"]
    end

    subgraph ControlPlane["FastAPI Control Plane (API Server)"]
        Auth["Auth & Security Middleware\n(JWT, Rate Limit, CORS, Correlation ID)"]
        API["REST API Routers\n(Sources, Records, RSS, Scheduler, Runs, Errors, Settings)"]
        RSSRouter["RSS 2.0 Delivery Engine\n(Cache + ETag + Revocable Token Auth)"]
    end

    subgraph ExecutionPlane["Collection & Scheduling Plane"]
        Sched["Persistent Scheduler Worker\n(Interval / Cron + Advisory Locks + Heartbeat)"]
        subgraph Extractors["HTTP-First Extraction Engine"]
            Assess["Capability Assessor\n(robots.txt / HTTP / JS / Block Diagnostics)"]
            A1["1-2. API / AJAX JSON Adapter"]
            A2["3. Static HTML Table & List Adapter"]
            A3["4. Playwright Dynamic Browser Pool"]
            SSRF["SSRF & Redirect Guard + Per-Host Rate Limiter"]
        end
        Pipeline["Processing Pipeline\nNormalize -> Validate -> Identify -> Compare -> Persist -> Categorize -> Publish"]
    end

    subgraph DataLayer["PostgreSQL 16 Persistent Storage"]
        PG[("Normalized Schema:\nsources, source_configs, records, record_versions,\ncategories, collection_runs, collection_errors,\nquarantined_records, rss_feeds, scheduler_state")]
    end

    UI --> Auth --> API --> PG
    RSSReader --> RSSRouter --> PG
    API -->|Manual Trigger / Test Extract| Extractors
    Sched -->|Acquire PG Advisory Lock| PG
    Sched --> Extractors
    Assess --> SSRF
    A1 --> SSRF
    A2 --> SSRF
    A3 --> SSRF
    Extractors --> Pipeline
    Pipeline -->|Transactional Batch Upsert + Version History| PG
    Pipeline -->|Invalidate Feed Cache| RSSRouter
    Pipeline -->|Severity >= Threshold| Webhook
```

## Data Processing & Change Detection Pipeline

```mermaid
flowchart LR
    Raw["Raw Extracted Items"] --> Norm["1. Normalize\n(NFKC, whitespace, UTC dates,\ncanonical URL, typed fields)"]
    Norm --> Val{"2. Validate\nRequired fields &\ntypes valid?"}
    Val -->|No| Quar["Quarantine Table\n(quarantined_records)"]
    Val -->|Yes| Id["3. Stable Identity\n(source_id + external_id;\nno row position)"]
    Id --> IntraDedup["4. Intra-Run Dedup\n& Content Hash\n(exclude volatile fields)"]
    IntraDedup --> Filter{"5. Include / Exclude\nFilters"}
    Filter -->|Excluded| Skip["Skipped (filtered)"]
    Filter -->|Included| Compare["6. Transactional Upsert\nunder PG Advisory Lock"]
    Compare -->|New| InsertRec["Insert Record + v1\nStable rss_guid"]
    Compare -->|Hash Changed| UpdateRec["Update Record + v(N+1)\nStore Field-Level Diff"]
    Compare -->|Hash Unchanged| TouchRec["Update last_seen_at only\n(no new version, no RSS flood)"]
    InsertRec --> Cat["7. Categorize &\nInvalidate RSS Cache"]
    UpdateRec --> Cat
    TouchRec --> MissingCheck{"8. Complete non-partial\nrun?"}
    MissingCheck -->|Yes| MarkMissing["Increment missing counter;\nmark is_missing after threshold"]
    MissingCheck -->|No| Preserve["Preserve existing records\n(partial-scrape protection)"]
```

## Database Entity Relationship Overview

```mermaid
erDiagram
    sources ||--o{ source_configs : "has versions"
    sources ||--o{ records : "owns"
    sources ||--o{ collection_runs : "executes"
    sources ||--o{ collection_errors : "logs"
    sources ||--o{ quarantined_records : "quarantines"
    sources ||--o| scheduler_state : "schedules"
    records ||--o{ record_versions : "retains history"
    records }o--o{ categories : "categorized via record_categories"
    collection_runs ||--o{ record_versions : "created by"
    collection_runs ||--o{ collection_errors : "emits"
    collection_runs ||--o{ quarantined_records : "produces"
    sources ||--o{ rss_feeds : "optional filter"
```
