from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from croniter import croniter
from pydantic import BaseModel, ConfigDict, Field, model_validator

from app.pipeline.identity import IdentityConfigError, validate_identity_config


class SourceConfigPayload(BaseModel):
    adapter_config: dict[str, Any] = Field(default_factory=dict)
    field_mappings: dict[str, Any] = Field(default_factory=dict)
    identity_config: dict[str, Any] = Field(
        default_factory=lambda: {"strategy": "field", "field": "id"}
    )
    pagination_config: dict[str, Any] = Field(default_factory=lambda: {"mode": "none"})
    detail_config: dict[str, Any] = Field(default_factory=lambda: {"enabled": False})
    filter_config: dict[str, Any] = Field(default_factory=dict)
    category_rules: list[dict[str, Any]] = Field(default_factory=list)
    volatile_fields: list[str] = Field(default_factory=list)
    notes: str = ""

    @model_validator(mode="after")
    def check_identity(self) -> "SourceConfigPayload":
        try:
            validate_identity_config(self.identity_config)
        except IdentityConfigError as exc:
            raise ValueError(str(exc)) from exc
        return self


class SourceCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    slug: str | None = Field(default=None, max_length=128)
    base_url: str = Field(..., min_length=8, max_length=2048)
    description: str = ""
    extraction_method: Literal["api_json", "html_static", "playwright_dynamic"] = "api_json"
    is_enabled: bool = True
    is_paused: bool = False
    schedule_type: Literal["interval", "cron"] = "interval"
    interval_seconds: int = Field(default=3600, ge=30, le=86400 * 30)
    cron_expression: str | None = None
    timeout_seconds: int = Field(default=30, ge=3, le=300)
    max_retries: int = Field(default=3, ge=0, le=10)
    rate_limit_rps: float = Field(default=2.0, gt=0.0, le=50.0)
    missing_threshold_runs: int = Field(default=2, ge=1, le=20)
    respect_robots_txt: bool = True
    default_categories: list[str] = Field(default_factory=list)
    config: SourceConfigPayload = Field(default_factory=SourceConfigPayload)

    @model_validator(mode="after")
    def validate_schedule_and_url(self) -> "SourceCreate":
        if not self.base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must begin with http:// or https://")
        if self.schedule_type == "cron":
            if not self.cron_expression or not croniter.is_valid(self.cron_expression):
                raise ValueError("Valid cron_expression is required when schedule_type is 'cron'")
        return self


class SourceUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    base_url: str | None = Field(default=None, min_length=8, max_length=2048)
    description: str | None = None
    extraction_method: Literal["api_json", "html_static", "playwright_dynamic"] | None = None
    is_enabled: bool | None = None
    is_paused: bool | None = None
    schedule_type: Literal["interval", "cron"] | None = None
    interval_seconds: int | None = Field(default=None, ge=30, le=86400 * 30)
    cron_expression: str | None = None
    timeout_seconds: int | None = Field(default=None, ge=3, le=300)
    max_retries: int | None = Field(default=None, ge=0, le=10)
    rate_limit_rps: float | None = Field(default=None, gt=0.0, le=50.0)
    missing_threshold_runs: int | None = Field(default=None, ge=1, le=20)
    respect_robots_txt: bool | None = None
    default_categories: list[str] | None = None
    config: SourceConfigPayload | None = None

    @model_validator(mode="after")
    def validate_optional_fields(self) -> "SourceUpdate":
        if self.base_url is not None and not self.base_url.startswith(("http://", "https://")):
            raise ValueError("base_url must begin with http:// or https://")
        if self.schedule_type == "cron" and self.cron_expression:
            if not croniter.is_valid(self.cron_expression):
                raise ValueError("Invalid cron_expression")
        return self


class SourceConfigResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    source_id: UUID
    version: int
    is_active: bool
    adapter_config: dict[str, Any]
    field_mappings: dict[str, Any]
    identity_config: dict[str, Any]
    pagination_config: dict[str, Any]
    detail_config: dict[str, Any]
    filter_config: dict[str, Any]
    category_rules: list[dict[str, Any]]
    volatile_fields: list[str]
    notes: str
    created_at: datetime


class SourceResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    base_url: str
    description: str
    extraction_method: str
    is_enabled: bool
    is_paused: bool
    schedule_type: str
    interval_seconds: int
    cron_expression: str | None
    timeout_seconds: int
    max_retries: int
    rate_limit_rps: float
    missing_threshold_runs: int
    respect_robots_txt: bool
    default_categories: list[str]
    last_run_at: datetime | None
    last_success_at: datetime | None
    next_run_at: datetime | None
    backoff_until: datetime | None
    consecutive_failures: int
    last_extracted_count: int | None
    schema_health_score: float
    created_at: datetime
    updated_at: datetime
    active_config: SourceConfigResponse | None = None
    record_count: int = 0


class AssessRequest(BaseModel):
    url: str = Field(..., min_length=8, max_length=2048)
    respect_robots_txt: bool = True
    headers: dict[str, str] = Field(default_factory=dict)


class AssessResponse(BaseModel):
    url: str
    reachable: bool
    http_status: int | None
    content_type: str | None
    robots_allowed: bool | None
    recommended_method: str | None
    detected_capabilities: list[str]
    block_reason: str | None
    suggested_alternatives: list[str]
    discovered_feeds: list[str]
    details: dict[str, Any]


class ValidateConfigResponse(BaseModel):
    valid: bool
    errors: list[str]
    warnings: list[str]


class TestExtractionRequest(BaseModel):
    base_url: str = Field(..., min_length=8, max_length=2048)
    extraction_method: Literal["api_json", "html_static", "playwright_dynamic"] = "api_json"
    timeout_seconds: int = Field(default=20, ge=3, le=120)
    rate_limit_rps: float = Field(default=2.0, gt=0.0, le=50.0)
    respect_robots_txt: bool = True
    default_categories: list[str] = Field(default_factory=list)
    config: SourceConfigPayload = Field(default_factory=SourceConfigPayload)
    preview_limit: int = Field(default=10, ge=1, le=50)


class TestExtractionResponse(BaseModel):
    success: bool
    pages_fetched: int
    extracted_count: int
    valid_count: int
    invalid_count: int
    duplicate_count: int
    filtered_count: int
    schema_health_score: float
    duration_ms: int
    warnings: list[str]
    error: str | None = None
    error_category: str | None = None
    preview_records: list[dict[str, Any]]
    quarantine_samples: list[dict[str, Any]]
