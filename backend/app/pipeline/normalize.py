import re
import unicodedata
from datetime import UTC, date, datetime
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from dateutil import parser as date_parser

_WS_RE = re.compile(r"\s+")
_TRACKING_PARAMS = {
    "utm_source",
    "utm_medium",
    "utm_campaign",
    "utm_term",
    "utm_content",
    "fbclid",
    "gclid",
    "mc_cid",
    "mc_eid",
}


def normalize_text(value: Any) -> str | None:
    if value is None:
        return None
    raw = value if isinstance(value, str) else str(value)
    text = raw if raw.isascii() else unicodedata.normalize("NFKC", raw)
    text = _WS_RE.sub(" ", text).strip()
    return text if text != "" else None


def canonicalize_url(
    url: Any,
    *,
    base_url: str | None = None,
    strip_tracking_params: bool = True,
) -> str | None:
    text = normalize_text(url)
    if not text:
        return None
    if base_url:
        text = urljoin(base_url, text)
    parsed = urlparse(text)
    if parsed.scheme.lower() not in {"http", "https"} or not parsed.netloc:
        return None

    scheme = parsed.scheme.lower()
    host = (parsed.hostname or "").lower()
    port = parsed.port
    if (scheme == "http" and port == 80) or (scheme == "https" and port == 443):
        port = None
    netloc = f"{host}:{port}" if port else host

    path = parsed.path or "/"
    if path != "/" and path.endswith("/"):
        path = path.rstrip("/")

    query_pairs = parse_qsl(parsed.query, keep_blank_values=False)
    if strip_tracking_params:
        query_pairs = [(k, v) for k, v in query_pairs if k.lower() not in _TRACKING_PARAMS]
    query_pairs.sort(key=lambda pair: (pair[0], pair[1]))
    query = urlencode(query_pairs)

    return urlunparse((scheme, netloc, path, "", query, ""))


def normalize_datetime(value: Any, *, default_tz: str = "UTC") -> datetime | None:
    if value is None:
        return None
    if isinstance(value, datetime):
        dt = value
    elif isinstance(value, date):
        dt = datetime(value.year, value.month, value.day, tzinfo=UTC)
    elif isinstance(value, (int, float)):
        # Unix epoch seconds (or milliseconds if very large)
        ts = float(value)
        if ts > 1e12:
            ts /= 1000.0
        dt = datetime.fromtimestamp(ts, tz=UTC)
    else:
        text = normalize_text(value)
        if not text:
            return None
        try:
            dt = datetime.fromisoformat(text)
        except ValueError:
            try:
                dt = date_parser.parse(text)
            except (ValueError, TypeError, OverflowError) as exc:
                raise ValueError(f"Invalid datetime value '{text}': {exc}") from exc

    if dt.tzinfo is None:
        try:
            tz = ZoneInfo(default_tz)
        except ZoneInfoNotFoundError:
            tz = UTC
        dt = dt.replace(tzinfo=tz)

    return dt.astimezone(UTC)


def coerce_field_value(
    value: Any,
    field_type: str,
    *,
    base_url: str | None = None,
    default_tz: str = "UTC",
) -> Any:
    if value is None:
        return None
    ftype = (field_type or "string").lower()

    if ftype == "string":
        return normalize_text(value)

    if ftype == "int":
        if isinstance(value, bool):
            raise ValueError("Expected integer, got boolean")
        if isinstance(value, int):
            return value
        text = normalize_text(value)
        if text is None:
            return None
        cleaned = text.replace(",", "")
        try:
            return int(float(cleaned)) if "." in cleaned and float(cleaned).is_integer() else int(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid integer '{text}'") from exc

    if ftype == "float":
        if isinstance(value, bool):
            raise ValueError("Expected float, got boolean")
        if isinstance(value, (int, float)):
            return float(value)
        text = normalize_text(value)
        if text is None:
            return None
        cleaned = re.sub(r"[^\d.\-+eE]", "", text.replace(",", ""))
        try:
            return float(cleaned)
        except ValueError as exc:
            raise ValueError(f"Invalid float '{text}'") from exc

    if ftype == "bool":
        if isinstance(value, bool):
            return value
        text = (normalize_text(value) or "").lower()
        if text in {"true", "1", "yes", "y", "on"}:
            return True
        if text in {"false", "0", "no", "n", "off"}:
            return False
        raise ValueError(f"Invalid boolean '{value}'")

    if ftype in {"datetime", "date"}:
        dt = normalize_datetime(value, default_tz=default_tz)
        if dt is None:
            return None
        return dt.date().isoformat() if ftype == "date" else dt.isoformat().replace("+00:00", "Z")

    if ftype == "url":
        canon = canonicalize_url(value, base_url=base_url)
        if canon is None and normalize_text(value):
            raise ValueError(f"Invalid URL '{value}'")
        return canon

    if ftype == "list":
        if isinstance(value, list):
            items = [normalize_text(v) for v in value]
            return [i for i in items if i is not None]
        text = normalize_text(value)
        if not text:
            return []
        return [part.strip() for part in text.split(",") if part.strip()]

    # Fallback: preserve dicts/lists with normalized strings
    if isinstance(value, str):
        return normalize_text(value)
    return value


def normalize_record(
    raw_data: dict[str, Any],
    *,
    field_mappings: dict[str, Any],
    base_url: str,
    default_tz: str = "UTC",
) -> tuple[dict[str, Any], datetime | None, list[str]]:
    """Normalize all fields according to field_mappings.

    Returns (normalized_data, parsed_published_at, coercion_errors).
    """
    normalized: dict[str, Any] = {}
    errors: list[str] = []
    published_at: datetime | None = None

    # Normalize explicitly mapped fields with type rules
    for field_name, spec in field_mappings.items():
        spec_dict = spec if isinstance(spec, dict) else {}
        ftype = str(spec_dict.get("type", "string"))
        raw_val = raw_data.get(field_name)
        if raw_val is None and "default" in spec_dict:
            raw_val = spec_dict["default"]

        try:
            coerced = coerce_field_value(
                raw_val,
                ftype,
                base_url=base_url,
                default_tz=str(spec_dict.get("timezone", default_tz)),
            )
            normalized[field_name] = coerced
        except ValueError as exc:
            errors.append(f"Field '{field_name}': {exc}")
            normalized[field_name] = None

    # Preserve additional unmapped fields cleanly normalized
    for key, raw_val in raw_data.items():
        if key in normalized:
            continue
        if isinstance(raw_val, str):
            normalized[key] = normalize_text(raw_val)
        elif isinstance(raw_val, list):
            normalized[key] = [
                normalize_text(el) if isinstance(el, str) else el for el in raw_val
            ]
        else:
            normalized[key] = raw_val

    # Canonicalize primary URL if present
    url_val = normalized.get("url") or normalized.get("link")
    if url_val and isinstance(url_val, str):
        canon = canonicalize_url(url_val, base_url=base_url)
        if canon:
            normalized["url"] = canon

    # Parse published_at if present
    pub_raw = raw_data.get("published_at") or normalized.get("published_at")
    if pub_raw is not None:
        try:
            published_at = normalize_datetime(pub_raw, default_tz=default_tz)
            if published_at is not None:
                normalized["published_at"] = published_at.isoformat().replace("+00:00", "Z")
        except ValueError as exc:
            if not any("published_at" in e for e in errors):
                errors.append(f"Field 'published_at': {exc}")

    return normalized, published_at, errors
