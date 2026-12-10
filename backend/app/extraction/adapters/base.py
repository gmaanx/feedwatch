import asyncio
import re
from abc import ABC, abstractmethod
from dataclasses import dataclass, field
from typing import Any
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

from bs4 import BeautifulSoup, Tag

from app.extraction.http_client import SafeHttpClient, get_http_client
from app.extraction.types import ExtractionError, ExtractionResult, RawExtractedItem

_INDEX_RE = re.compile(r"^([^\[\]]+)\[(\d+|\*)\]$")
_ATTR_EXPR_RE = re.compile(r"^(.*?)::(attr\(([^)]+)\)|text|html|all_text)$")
_SNAKE_RE = re.compile(r"[^a-z0-9]+")


@dataclass(slots=True)
class AdapterContext:
    base_url: str
    adapter_config: dict[str, Any] = field(default_factory=dict)
    field_mappings: dict[str, Any] = field(default_factory=dict)
    pagination_config: dict[str, Any] = field(default_factory=dict)
    detail_config: dict[str, Any] = field(default_factory=dict)
    timeout_seconds: float = 30.0
    max_retries: int = 3
    rate_limit_rps: float = 2.0
    respect_robots_txt: bool = True
    max_items: int | None = None
    http_client: SafeHttpClient | None = None


def normalize_header_key(header: str) -> str:
    cleaned = _SNAKE_RE.sub("_", header.strip().lower()).strip("_")
    return cleaned or "column"


def extract_json_path(obj: Any, path: str) -> Any:
    """Resolve dot/bracket paths like 'data.items[0].title' or 'tags[*].name'."""
    if not path:
        return obj
    current: Any = obj
    parts = [p for p in path.split(".") if p]
    for idx, part in enumerate(parts):
        if current is None:
            return None
        match = _INDEX_RE.match(part)
        if match:
            key, index_token = match.group(1), match.group(2)
            if isinstance(current, dict):
                current = current.get(key)
            else:
                return None
            if not isinstance(current, list):
                return None
            if index_token == "*":
                remaining = ".".join(parts[idx + 1 :])
                if not remaining:
                    return current
                return [extract_json_path(el, remaining) for el in current]
            pos = int(index_token)
            if pos >= len(current):
                return None
            current = current[pos]
        else:
            if isinstance(current, dict):
                current = current.get(part)
            elif isinstance(current, list) and part.isdigit():
                pos = int(part)
                current = current[pos] if pos < len(current) else None
            else:
                return None
    return current


def extract_css_value(node: Tag | BeautifulSoup, expr: str, base_url: str) -> Any:
    """Extract text, attribute, or HTML via CSS selector syntax.

    Supported suffixes:
      - `selector` or `selector::text` -> cleaned text
      - `selector::attr(href)` -> attribute (auto-resolved with urljoin for href/src)
      - `selector::html` -> inner HTML
      - `selector::all_text` -> list of cleaned text strings for all matched elements
    """
    if not expr:
        return None
    expr = expr.strip()
    mode = "text"
    attr_name: str | None = None
    selector = expr

    m = _ATTR_EXPR_RE.match(expr)
    if m:
        selector = m.group(1).strip()
        spec = m.group(2)
        if spec.startswith("attr("):
            mode = "attr"
            attr_name = m.group(3).strip()
        else:
            mode = spec

    if mode == "all_text":
        targets = node.select(selector) if selector else [node]
        return [t.get_text(" ", strip=True) for t in targets if t.get_text(" ", strip=True)]

    target: Tag | BeautifulSoup | None
    if not selector or selector == ":scope":
        target = node
    else:
        target = node.select_one(selector)

    if target is None:
        return None

    if mode == "attr" and attr_name:
        raw_val = target.get(attr_name)
        if raw_val is None:
            return None
        val_str = " ".join(raw_val) if isinstance(raw_val, list) else str(raw_val)
        val_str = val_str.strip()
        if attr_name.lower() in {"href", "src"} and val_str:
            return urljoin(base_url, val_str)
        return val_str

    if mode == "html":
        return target.decode_contents().strip()

    return target.get_text(" ", strip=True)


def extract_table_rows(
    soup: BeautifulSoup,
    *,
    table_selector: str = "table",
    header_selector: str = "thead tr th",
    row_selector: str = "tbody tr",
    base_url: str = "",
) -> list[tuple[dict[str, Any], Tag]]:
    """Extract rows from a dynamic HTML table by header name and keep the row Tag for CSS overrides."""
    table = soup.select_one(table_selector) if table_selector else soup.find("table")
    if table is None:
        return []

    header_cells = table.select(header_selector) if header_selector else []
    if not header_cells:
        first_tr = table.find("tr")
        if first_tr:
            header_cells = first_tr.find_all(["th", "td"])

    headers = [normalize_header_key(th.get_text(" ", strip=True)) for th in header_cells]

    rows = table.select(row_selector) if row_selector else table.find_all("tr")
    results: list[tuple[dict[str, Any], Tag]] = []
    for row in rows:
        cells = row.find_all("td")
        if not cells:
            continue
        row_dict: dict[str, Any] = {}
        first_link: str | None = None
        for idx, cell in enumerate(cells):
            col_name = headers[idx] if idx < len(headers) else f"col_{idx}"
            row_dict[col_name] = cell.get_text(" ", strip=True)
            a_tag = cell.find("a", href=True)
            if a_tag and a_tag.get("href"):
                abs_href = urljoin(base_url, str(a_tag["href"]))
                row_dict[f"{col_name}_url"] = abs_href
                if first_link is None:
                    first_link = abs_href
        if first_link:
            row_dict["row_url"] = first_link
        # Include data-* attributes on the <tr> element (common in dynamic tables)
        for attr_k, attr_v in row.attrs.items():
            if attr_k.startswith("data-"):
                key = normalize_header_key(attr_k[5:])
                row_dict[f"data_{key}"] = (
                    " ".join(attr_v) if isinstance(attr_v, list) else str(attr_v)
                )
        results.append((row_dict, row))
    return results


def set_query_param(url: str, param: str, value: Any) -> str:
    parsed = urlparse(url)
    params = dict(parse_qsl(parsed.query, keep_blank_values=True))
    params[param] = str(value)
    return urlunparse(parsed._replace(query=urlencode(params)))


def get_field_source_expr(mapping_spec: Any) -> str | None:
    if isinstance(mapping_spec, str):
        return mapping_spec
    if isinstance(mapping_spec, dict):
        return mapping_spec.get("source") or mapping_spec.get("selector") or mapping_spec.get("path")
    return None


class BaseAdapter(ABC):
    method_name: str = ""

    @abstractmethod
    async def extract(self, ctx: AdapterContext) -> ExtractionResult:
        raise NotImplementedError

    async def enrich_details_http(
        self,
        items: list[RawExtractedItem],
        ctx: AdapterContext,
    ) -> tuple[int, list[str], bool]:
        """Fetch detail pages concurrently with bounded semaphore and merge mapped fields."""
        detail_cfg = ctx.detail_config or {}
        if not detail_cfg.get("enabled") or not items:
            return 0, [], False

        url_field = detail_cfg.get("url_field", "url")
        url_template = detail_cfg.get("url_template")
        detail_format = detail_cfg.get("format", "html")
        detail_mappings: dict[str, Any] = detail_cfg.get("field_mappings") or {}
        concurrency = max(1, min(int(detail_cfg.get("max_concurrency", 4)), 10))
        headers = ctx.adapter_config.get("headers") or {}

        http_client = ctx.http_client or get_http_client()
        sem = asyncio.Semaphore(concurrency)
        total_retries = 0
        warnings: list[str] = []
        any_partial = False

        async def _enrich_one(item: RawExtractedItem) -> None:
            nonlocal total_retries, any_partial
            target_url: str | None = item.detail_url
            if not target_url and url_field and item.data.get(url_field):
                target_url = urljoin(ctx.base_url, str(item.data[url_field]))
            elif not target_url and url_template:
                try:
                    target_url = urljoin(ctx.base_url, url_template.format(**item.data))
                except KeyError:
                    target_url = None
            if not target_url:
                return

            item.detail_url = target_url
            async with sem:
                try:
                    resp, retries = await http_client.request(
                        "GET",
                        target_url,
                        headers=headers,
                        timeout=ctx.timeout_seconds,
                        max_retries=ctx.max_retries,
                        rate_limit_rps=ctx.rate_limit_rps,
                        respect_robots=ctx.respect_robots_txt,
                    )
                    total_retries += retries
                except ExtractionError as exc:
                    if exc.status_code != 404:
                        any_partial = True
                    warnings.append(f"Detail fetch failed for {target_url}: {exc.message}")
                    return

                if detail_format == "json":
                    try:
                        payload = resp.json()
                    except ValueError as exc:
                        warnings.append(f"Invalid JSON in detail page {target_url}: {exc}")
                        return
                    for field_name, spec in detail_mappings.items():
                        expr = get_field_source_expr(spec)
                        if expr:
                            val = extract_json_path(payload, expr)
                            if val is not None:
                                item.data[field_name] = val
                else:
                    soup = BeautifulSoup(resp.text, "lxml")
                    for field_name, spec in detail_mappings.items():
                        expr = get_field_source_expr(spec)
                        if expr:
                            val = extract_css_value(soup, expr, target_url)
                            if val is not None:
                                item.data[field_name] = val

        await asyncio.gather(*(_enrich_one(item) for item in items))
        return total_retries, warnings, any_partial
