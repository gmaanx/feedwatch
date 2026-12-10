from datetime import datetime
from typing import Any
from uuid import UUID

from pydantic import BaseModel, ConfigDict


class RecordListItem(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    source_name: str = ""
    external_id: str
    canonical_url: str | None
    title: str
    summary: str | None
    published_at: datetime | None
    content_hash: str
    rss_guid: str
    version_count: int
    first_seen_at: datetime
    last_seen_at: datetime
    last_changed_at: datetime
    is_missing: bool
    missing_since: datetime | None
    categories: list[str] = []


class RecordVersionResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    record_id: UUID
    run_id: UUID | None
    version_number: int
    content_hash: str
    title: str
    summary: str | None
    canonical_url: str | None
    normalized_data: dict[str, Any]
    diff_from_previous: dict[str, Any] | None
    created_at: datetime


class RecordDetailResponse(RecordListItem):
    normalized_data: dict[str, Any]
    raw_data: dict[str, Any]
    consecutive_missing_runs: int
    versions: list[RecordVersionResponse] = []


class PaginatedRecordsResponse(BaseModel):
    items: list[RecordListItem]
    total: int
    page: int
    page_size: int
    total_pages: int


class VersionDiffResponse(BaseModel):
    record_id: UUID
    from_version: int
    to_version: int
    diff: dict[str, dict[str, Any]]
