import json
import re
from urllib.parse import urljoin

from bs4 import BeautifulSoup

from app.extraction.http_client import SafeHttpClient, detect_access_block, get_http_client
from app.extraction.types import CapabilityAssessment, ExtractionError
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf

_SPA_MARKERS = re.compile(
    r'id="(?:root|app|__next)"|data-reactroot|ng-version|window\.__INITIAL_STATE__|fetch\(',
    re.I,
)
_JSON_API_HINT_RE = re.compile(r"""["'](/api/[^"'\s<>]+|https?://[^"'\s<>]+?\.json(?:\?[^"'\s<>]*)?)["']""")


async def assess_source_capability(
    url: str,
    *,
    respect_robots_txt: bool = True,
    headers: dict[str, str] | None = None,
    http_client: SafeHttpClient | None = None,
) -> CapabilityAssessment:
    """Inspect a candidate URL and recommend the safest HTTP-first extraction strategy.

    Never attempts to bypass CAPTCHAs, authentication gates, paywalls, or robots restrictions.
    """
    client = http_client or get_http_client()

    try:
        validated = await async_validate_url_for_ssrf(url)
    except SSRFBlockedError as exc:
        return CapabilityAssessment(
            url=url,
            reachable=False,
            http_status=None,
            content_type=None,
            robots_allowed=None,
            recommended_method=None,
            block_reason=f"SSRF protection blocked URL: {exc}",
            suggested_alternatives=[
                "Provide a public internet URL or explicitly authorized external API endpoint."
            ],
        )

    robots_allowed = await client.check_robots(validated)
    if respect_robots_txt and not robots_allowed:
        return CapabilityAssessment(
            url=validated,
            reachable=False,
            http_status=None,
            content_type=None,
            robots_allowed=False,
            recommended_method=None,
            block_reason="Target robots.txt disallows automated access for this path.",
            suggested_alternatives=[
                "Use an official public API or bulk dataset provided by the site owner.",
                "Check if the publisher offers an official RSS/Atom feed.",
                "Obtain explicit written permission and an authorized API endpoint from the site owner.",
            ],
        )

    try:
        resp, _ = await client.request(
            "GET",
            validated,
            headers=headers,
            timeout=15.0,
            max_retries=1,
            rate_limit_rps=2.0,
            respect_robots=False,
            check_block_signals=False,
        )
    except ExtractionError as exc:
        return CapabilityAssessment(
            url=validated,
            reachable=False,
            http_status=exc.status_code,
            content_type=None,
            robots_allowed=robots_allowed,
            recommended_method=None,
            block_reason=exc.message,
            suggested_alternatives=[
                "Verify the URL is reachable and accepts standard HTTPS requests.",
                "Check if the publisher exposes a documented JSON/REST API.",
            ],
        )

    content_type = (resp.headers.get("content-type") or "").split(";")[0].strip().lower()
    body = resp.text or ""

    block_reason = detect_access_block(resp.status_code, resp.headers, body)
    if block_reason:
        return CapabilityAssessment(
            url=validated,
            reachable=False,
            http_status=resp.status_code,
            content_type=content_type,
            robots_allowed=robots_allowed,
            recommended_method=None,
            block_reason=block_reason,
            suggested_alternatives=[
                "Request an official API key or partner feed from the website provider.",
                "Look for an existing RSS/Atom syndication feed or public CSV/JSON data export.",
                "Do not attempt to bypass CAPTCHA, authentication, or paywall controls.",
            ],
        )

    if resp.status_code >= 400:
        return CapabilityAssessment(
            url=validated,
            reachable=False,
            http_status=resp.status_code,
            content_type=content_type,
            robots_allowed=robots_allowed,
            recommended_method=None,
            block_reason=f"Target returned HTTP {resp.status_code}.",
            suggested_alternatives=["Verify the URL path and query parameters."],
        )

    capabilities: list[str] = []
    discovered_feeds: list[str] = []
    details: dict[str, object] = {}

    # Priority 1 & 2: Direct JSON / API response
    if "json" in content_type or body.lstrip().startswith(("{", "[")):
        try:
            parsed_json = json.loads(body)
            capabilities.append("json_api_response")
            if isinstance(parsed_json, list):
                details["root_type"] = "list"
                details["sample_item_count"] = len(parsed_json)
            elif isinstance(parsed_json, dict):
                details["root_type"] = "object"
                details["top_level_keys"] = list(parsed_json.keys())[:20]
            return CapabilityAssessment(
                url=validated,
                reachable=True,
                http_status=resp.status_code,
                content_type=content_type or "application/json",
                robots_allowed=robots_allowed,
                recommended_method="api_json",
                detected_capabilities=capabilities,
                details=details,
            )
        except json.JSONDecodeError:
            pass

    # HTML analysis (Priority 3 vs Priority 4)
    soup = BeautifulSoup(body, "lxml")

    for link in soup.select('link[rel="alternate"]'):
        ltype = (link.get("type") or "").lower()
        href = link.get("href")
        if href and ("rss" in ltype or "atom" in ltype or "xml" in ltype):
            discovered_feeds.append(urljoin(validated, str(href)))

    tables = soup.find_all("table")
    table_rows = sum(len(t.find_all("tr")) for t in tables)
    api_hints = sorted({urljoin(validated, m) for m in _JSON_API_HINT_RE.findall(body)})[:10]
    has_spa_markers = bool(_SPA_MARKERS.search(body))

    details["table_count"] = len(tables)
    details["table_row_count"] = table_rows
    details["api_hints"] = api_hints
    details["has_spa_markers"] = has_spa_markers

    if discovered_feeds:
        capabilities.append("existing_rss_or_atom_feed")
    if api_hints:
        capabilities.append("embedded_json_endpoint_hints")
    if table_rows >= 2:
        capabilities.append("server_rendered_html_tables")

    text_length = len(soup.get_text(" ", strip=True))
    details["visible_text_length"] = text_length

    if table_rows >= 2 and not (has_spa_markers and table_rows <= 2):
        recommended = "html_static"
    elif api_hints and text_length < 400:
        recommended = "api_json"
        capabilities.append("js_hydrated_page_with_json_endpoint")
    elif has_spa_markers and text_length < 500:
        recommended = "playwright_dynamic"
        capabilities.append("requires_javascript_rendering")
    else:
        recommended = "html_static"
        capabilities.append("server_rendered_html")

    alternatives: list[str] = []
    if discovered_feeds:
        alternatives.append(f"Publisher exposes native feed(s): {', '.join(discovered_feeds[:3])}")
    if api_hints and recommended != "api_json":
        alternatives.append(
            f"Consider inspecting permitted JSON endpoint(s) first: {', '.join(api_hints[:3])}"
        )

    return CapabilityAssessment(
        url=validated,
        reachable=True,
        http_status=resp.status_code,
        content_type=content_type or "text/html",
        robots_allowed=robots_allowed,
        recommended_method=recommended,
        detected_capabilities=capabilities,
        suggested_alternatives=alternatives,
        discovered_feeds=discovered_feeds,
        details=details,
    )
