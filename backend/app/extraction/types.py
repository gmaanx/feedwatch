from dataclasses import dataclass, field
from enum import StrEnum
from typing import Any


class ErrorCategory(StrEnum):
    NETWORK_FAILURE = "network_failure"
    TIMEOUT = "timeout"
    ACCESS_DENIED = "access_denied"
    INVALID_CONFIGURATION = "invalid_configuration"
    STRUCTURE_CHANGED = "structure_changed"
    INVALID_DATA = "invalid_data"
    DATABASE_FAILURE = "database_failure"
    RSS_GENERATION_FAILURE = "rss_generation_failure"


class ExtractionError(Exception):
    def __init__(
        self,
        message: str,
        *,
        category: ErrorCategory,
        status_code: int | None = None,
        retryable: bool = False,
        details: dict[str, Any] | None = None,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.category = category
        self.status_code = status_code
        self.retryable = retryable
        self.details = details or {}


@dataclass(slots=True)
class RawExtractedItem:
    data: dict[str, Any]
    source_url: str
    detail_url: str | None = None
    page_number: int = 1


@dataclass(slots=True)
class ExtractionResult:
    items: list[RawExtractedItem] = field(default_factory=list)
    pages_fetched: int = 0
    is_partial: bool = False
    warnings: list[str] = field(default_factory=list)
    retry_count: int = 0
    duration_ms: int = 0
    metadata: dict[str, Any] = field(default_factory=dict)


@dataclass(slots=True)
class CapabilityAssessment:
    url: str
    reachable: bool
    http_status: int | None
    content_type: str | None
    robots_allowed: bool | None
    recommended_method: str | None
    detected_capabilities: list[str] = field(default_factory=list)
    block_reason: str | None = None
    suggested_alternatives: list[str] = field(default_factory=list)
    discovered_feeds: list[str] = field(default_factory=list)
    details: dict[str, Any] = field(default_factory=dict)
