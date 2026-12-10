from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class CollectionRunResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    source_name: str = ""
    correlation_id: str
    trigger_type: str
    status: str
    started_at: datetime
    finished_at: datetime | None
    duration_ms: int | None
    is_partial: bool
    pages_fetched: int
    extracted_count: int
    new_count: int
    updated_count: int
    unchanged_count: int
    duplicate_count: int
    invalid_count: int
    filtered_count: int
    missing_marked_count: int
    retry_count: int
    schema_health_score: float | None
    error_category: str | None
    error_summary: str | None
    metadata_json: dict[str, Any]


class CollectionErrorResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID | None
    source_name: str | None = None
    run_id: UUID | None
    correlation_id: str
    severity: str
    category: str
    message: str
    details: dict[str, Any]
    retry_attempt: int
    created_at: datetime
    resolved_at: datetime | None


class QuarantinedRecordResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    source_name: str = ""
    run_id: UUID | None
    external_id_candidate: str | None
    raw_payload: dict[str, Any]
    validation_errors: list[str]
    created_at: datetime


class CategoryResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    description: str
    record_count: int = 0


class ActivityPoint(BaseModel):
    date: str
    runs: int
    succeeded: int
    failed: int
    new_records: int
    updated_records: int


class OverviewResponse(BaseModel):
    active_sources: int
    total_sources: int
    paused_sources: int
    healthy_sources: int
    degraded_sources: int
    total_records: int
    new_records_24h: int
    updated_records_24h: int
    quarantined_records_24h: int
    total_feeds: int
    collection_success_rate: float
    recent_runs: list[CollectionRunResponse]
    upcoming_jobs: list[dict[str, Any]]
    activity_series: list[ActivityPoint]
    scheduler_healthy: bool
    data_mode: str = "live_database"


class RetentionSettingsPayload(BaseModel):
    max_run_days: int = Field(default=90, ge=1, le=3650)
    max_error_days: int = Field(default=90, ge=1, le=3650)
    max_quarantine_days: int = Field(default=30, ge=1, le=365)
    max_versions_per_record: int = Field(default=50, ge=1, le=1000)


class AlertingSettingsPayload(BaseModel):
    webhook_url: str = ""
    webhook_secret: str | None = None
    min_severity: Literal["info", "warning", "error", "critical"] = "error"


class SystemSettingsResponse(BaseModel):
    retention: RetentionSettingsPayload
    alerting: dict[str, Any]
    app_env: str
    app_base_url: str
    allow_local_fixture_hosts: bool
