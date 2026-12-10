import hashlib
import json
from typing import Any
from uuid import UUID

_FORBIDDEN_STRATEGIES = {"row_index", "position", "index", "row_number", "offset"}
_ALLOWED_STRATEGIES = {"field", "url", "composite"}

DEFAULT_VOLATILE_FIELDS = {
    "scraped_at",
    "fetched_at",
    "collected_at",
    "last_checked_at",
    "scraped_epoch_volatile",
}


class IdentityConfigError(ValueError):
    """Raised when identity configuration is invalid or uses forbidden row positioning."""


def validate_identity_config(identity_config: dict[str, Any]) -> None:
    if not isinstance(identity_config, dict):
        raise IdentityConfigError("identity_config must be an object")

    strategy = str(identity_config.get("strategy", "")).strip().lower()
    if strategy in _FORBIDDEN_STRATEGIES:
        raise IdentityConfigError(
            f"Identity strategy '{strategy}' is forbidden: never rely on table row position for record identity"
        )
    if strategy not in _ALLOWED_STRATEGIES:
        raise IdentityConfigError(
            f"Unsupported identity strategy '{strategy}'. Allowed: {', '.join(sorted(_ALLOWED_STRATEGIES))}"
        )

    if strategy == "field":
        field = str(identity_config.get("field", "")).strip()
        if not field or field.lower() in _FORBIDDEN_STRATEGIES:
            raise IdentityConfigError("identity_config.field must name a stable domain identifier field")
    elif strategy == "composite":
        fields = identity_config.get("fields")
        if not isinstance(fields, list) or len(fields) < 2:
            raise IdentityConfigError("Composite identity requires at least 2 stable field names")
        for f in fields:
            if not str(f).strip() or str(f).strip().lower() in _FORBIDDEN_STRATEGIES:
                raise IdentityConfigError(f"Invalid composite identity field '{f}'")


def compute_external_id(
    normalized: dict[str, Any],
    identity_config: dict[str, Any],
) -> str:
    """Compute a deterministic, source-specific stable external ID (never row-position based)."""
    validate_identity_config(identity_config)
    strategy = str(identity_config["strategy"]).strip().lower()

    if strategy == "field":
        field = str(identity_config.get("field", "id"))
        val = normalized.get(field)
        if val is None or str(val).strip() == "":
            raise ValueError(f"Missing identity value for field '{field}'")
        return str(val).strip()[:512]

    if strategy == "url":
        field = str(identity_config.get("field", "url"))
        val = normalized.get(field)
        if val is None or str(val).strip() == "":
            raise ValueError(f"Missing identity URL value for field '{field}'")
        return str(val).strip()[:512]

    # composite
    fields = [str(f) for f in identity_config["fields"]]
    parts: list[str] = []
    for f in fields:
        val = normalized.get(f)
        if val is None or str(val).strip() == "":
            raise ValueError(f"Missing composite identity value for field '{f}'")
        parts.append(f"{f}={str(val).strip()}")
    joined = "|".join(parts)
    if len(joined) <= 512:
        return joined
    return hashlib.sha256(joined.encode("utf-8")).hexdigest()


def compute_rss_guid(source_id: UUID, external_id: str) -> str:
    """Deterministic, globally unique, persistent RSS GUID per (source_id, external_id)."""
    ext_hash = hashlib.sha256(external_id.encode("utf-8")).hexdigest()[:32]
    return f"urn:feedwatch:{source_id}:{ext_hash}"


def compute_content_hash(
    normalized: dict[str, Any],
    *,
    title: str,
    summary: str | None,
    canonical_url: str | None,
    volatile_fields: list[str] | None = None,
) -> str:
    """Compute canonical SHA-256 content hash excluding volatile metadata."""
    excluded = set(DEFAULT_VOLATILE_FIELDS)
    if volatile_fields:
        excluded.update(str(f) for f in volatile_fields)

    canonical_payload = {
        "title": title,
        "summary": summary,
        "canonical_url": canonical_url,
        "data": {k: v for k, v in sorted(normalized.items()) if k not in excluded},
    }
    serialized = json.dumps(
        canonical_payload,
        sort_keys=True,
        ensure_ascii=False,
        separators=(",", ":"),
        default=str,
    )
    return hashlib.sha256(serialized.encode("utf-8")).hexdigest()
