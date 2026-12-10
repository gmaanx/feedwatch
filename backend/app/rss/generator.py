import hashlib
import re
from dataclasses import dataclass
from datetime import UTC, datetime
from email.utils import format_datetime
from typing import Any
from urllib.parse import urlparse

from lxml import etree

from app.db.models import Record, RssFeed

ATOM_NS = "http://www.w3.org/2005/Atom"
NSMAP = {"atom": ATOM_NS}

# XML 1.0 forbids control characters 0x00-0x08, 0x0B-0x0C, 0x0E-0x1F, 0x7F
_ILLEGAL_XML_CHARS_RE = re.compile(r"[\x00-\x08\x0B\x0C\x0E-\x1F\x7F]")


def sanitize_xml_text(value: Any) -> str:
    if value is None:
        return ""
    return _ILLEGAL_XML_CHARS_RE.sub("", str(value))


def format_rfc2822(dt: datetime) -> str:
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=UTC)
    return format_datetime(dt.astimezone(UTC), usegmt=True)


def compute_item_guid(record: Record, update_policy: str) -> str:
    """Stable item GUID respecting configured update publication policy.

    - keep_original / bump_pubdate: uses persisted record.rss_guid (never regenerated per request)
    - new_entry_on_update: appends version suffix only when version_count > 1
    """
    if update_policy == "new_entry_on_update" and record.version_count > 1:
        return f"{record.rss_guid}#v{record.version_count}"
    return record.rss_guid


def compute_item_pubdate(record: Record, update_policy: str) -> datetime:
    if update_policy in {"bump_pubdate", "new_entry_on_update"} and record.version_count > 1:
        return record.last_changed_at
    return record.published_at or record.first_seen_at


def _resolve_absolute_link(url: str | None, fallback_base: str) -> str:
    if url:
        parsed = urlparse(url)
        if parsed.scheme in {"http", "https"} and parsed.netloc:
            return url
    return fallback_base


@dataclass(slots=True)
class GeneratedRss:
    xml_bytes: bytes
    etag: str
    last_modified: datetime
    item_count: int


def generate_rss_xml(
    *,
    feed: RssFeed,
    records: list[Record],
    record_categories: dict[Any, list[str]],
    self_url: str,
    app_base_url: str,
) -> GeneratedRss:
    """Generate standards-compliant UTF-8 RSS 2.0 XML from persisted database records."""
    rss_el = etree.Element("rss", version="2.0", nsmap=NSMAP)
    channel = etree.SubElement(rss_el, "channel")

    site_link = _resolve_absolute_link(feed.site_url, app_base_url)

    etree.SubElement(channel, "title").text = sanitize_xml_text(feed.title)
    etree.SubElement(channel, "link").text = sanitize_xml_text(site_link)
    etree.SubElement(channel, "description").text = sanitize_xml_text(
        feed.description or f"Automated FeedWatch RSS feed for {feed.title}"
    )
    etree.SubElement(channel, "language").text = "en-us"
    etree.SubElement(channel, "generator").text = "FeedWatch RSS Engine 1.0"
    etree.SubElement(channel, "ttl").text = "15"

    atom_self = etree.SubElement(channel, f"{{{ATOM_NS}}}link")
    atom_self.set("href", sanitize_xml_text(self_url))
    atom_self.set("rel", "self")
    atom_self.set("type", "application/rss+xml")

    last_modified = feed.updated_at or datetime.now(UTC)
    if records:
        latest_record_ts = max(
            (r.last_changed_at or r.first_seen_at for r in records),
            default=last_modified,
        )
        if latest_record_ts > last_modified:
            last_modified = latest_record_ts

    etree.SubElement(channel, "lastBuildDate").text = format_rfc2822(last_modified)

    for rec in records:
        item = etree.SubElement(channel, "item")
        etree.SubElement(item, "title").text = sanitize_xml_text(rec.title)

        item_link = _resolve_absolute_link(
            rec.canonical_url,
            f"{app_base_url}/records/{rec.id}",
        )
        etree.SubElement(item, "link").text = sanitize_xml_text(item_link)

        guid_val = compute_item_guid(rec, feed.update_policy)
        guid_el = etree.SubElement(item, "guid", isPermaLink="false")
        guid_el.text = sanitize_xml_text(guid_val)

        pub_dt = compute_item_pubdate(rec, feed.update_policy)
        etree.SubElement(item, "pubDate").text = format_rfc2822(pub_dt)

        desc_text = rec.summary or ""
        if not desc_text and rec.normalized_data:
            # Build concise structured text summary from normalized fields
            parts = []
            for k, v in rec.normalized_data.items():
                if k in {"title", "url", "summary", "published_at"} or v is None:
                    continue
                parts.append(f"{k}: {v}")
                if len(parts) >= 6:
                    break
            desc_text = " | ".join(parts)
        etree.SubElement(item, "description").text = sanitize_xml_text(desc_text)

        for cat_name in record_categories.get(rec.id, []):
            etree.SubElement(item, "category").text = sanitize_xml_text(cat_name)

    xml_bytes = etree.tostring(
        rss_el,
        xml_declaration=True,
        encoding="UTF-8",
        pretty_print=True,
    )
    etag = f'"{hashlib.sha256(xml_bytes).hexdigest()[:32]}"'
    return GeneratedRss(
        xml_bytes=xml_bytes,
        etag=etag,
        last_modified=last_modified.replace(microsecond=0),
        item_count=len(records),
    )


def validate_rss_xml(xml_bytes: bytes) -> dict[str, Any]:
    """Validate RSS 2.0 XML well-formedness, required elements, absolute links, and GUID uniqueness."""
    errors: list[str] = []
    warnings: list[str] = []
    item_count = 0

    try:
        parser = etree.XMLParser(resolve_entities=False, no_network=True)
        root = etree.fromstring(xml_bytes, parser=parser)
    except etree.XMLSyntaxError as exc:
        return {"valid": False, "errors": [f"XML syntax error: {exc}"], "warnings": [], "item_count": 0}

    if root.tag != "rss" or root.get("version") != "2.0":
        errors.append("Root element must be <rss version='2.0'>")

    channel = root.find("channel")
    if channel is None:
        errors.append("Missing required <channel> element")
        return {"valid": False, "errors": errors, "warnings": warnings, "item_count": 0}

    for req_tag in ("title", "link", "description"):
        el = channel.find(req_tag)
        if el is None or not (el.text or "").strip():
            errors.append(f"Channel missing required <{req_tag}> element")

    seen_guids: set[str] = set()
    items = channel.findall("item")
    item_count = len(items)
    for idx, item in enumerate(items, start=1):
        title = item.find("title")
        link = item.find("link")
        guid = item.find("guid")
        pub_date = item.find("pubDate")

        if title is None or not (title.text or "").strip():
            errors.append(f"Item #{idx} missing <title>")
        if link is None or not (link.text or "").strip():
            errors.append(f"Item #{idx} missing <link>")
        else:
            parsed = urlparse(link.text.strip())
            if parsed.scheme not in {"http", "https"} or not parsed.netloc:
                errors.append(f"Item #{idx} <link> is not an absolute HTTP(S) URL: {link.text}")
        if guid is None or not (guid.text or "").strip():
            errors.append(f"Item #{idx} missing <guid>")
        else:
            g = guid.text.strip()
            if g in seen_guids:
                errors.append(f"Duplicate <guid> detected: {g}")
            seen_guids.add(g)
        if pub_date is None or not (pub_date.text or "").strip():
            warnings.append(f"Item #{idx} missing <pubDate>")

    return {
        "valid": len(errors) == 0,
        "errors": errors,
        "warnings": warnings,
        "item_count": item_count,
    }
