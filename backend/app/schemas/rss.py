from datetime import datetime
from typing import Any, Literal
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field


class RssFeedCreate(BaseModel):
    name: str = Field(..., min_length=2, max_length=255)
    slug: str | None = Field(default=None, max_length=128)
    title: str = Field(..., min_length=2, max_length=255)
    description: str = ""
    site_url: str | None = None
    source_id: UUID | None = None
    category_id: UUID | None = None
    filter_rules: dict[str, Any] = Field(default_factory=dict)
    item_limit: int = Field(default=50, ge=1, le=500)
    update_policy: Literal["keep_original", "bump_pubdate", "new_entry_on_update"] = (
        "keep_original"
    )
    include_missing: bool = False
    is_enabled: bool = True
    is_private: bool = False


class RssFeedUpdate(BaseModel):
    name: str | None = Field(default=None, min_length=2, max_length=255)
    title: str | None = Field(default=None, min_length=2, max_length=255)
    description: str | None = None
    site_url: str | None = None
    source_id: UUID | None = None
    category_id: UUID | None = None
    filter_rules: dict[str, Any] | None = None
    item_limit: int | None = Field(default=None, ge=1, le=500)
    update_policy: Literal["keep_original", "bump_pubdate", "new_entry_on_update"] | None = None
    include_missing: bool | None = None
    is_enabled: bool | None = None
    is_private: bool | None = None


class RssFeedResponse(BaseModel):
    model_config = ConfigDict(from_attributes=True)

    id: UUID
    name: str
    slug: str
    title: str
    description: str
    site_url: str | None
    source_id: UUID | None
    source_name: str | None = None
    category_id: UUID | None
    category_name: str | None = None
    filter_rules: dict[str, Any]
    item_limit: int
    update_policy: str
    include_missing: bool
    is_enabled: bool
    is_private: bool
    access_token_prefix: str | None
    cache_version: int
    last_built_at: datetime | None
    feed_url: str = ""
    created_at: datetime
    updated_at: datetime
    # Only populated once upon creation or token rotation
    plaintext_token: str | None = None


class RssPreviewResponse(BaseModel):
    feed_id: UUID
    slug: str
    item_count: int
    etag: str
    last_modified: datetime
    validation: dict[str, Any]
    items: list[dict[str, Any]]
    raw_xml: str
