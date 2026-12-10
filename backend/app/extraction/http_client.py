import asyncio
import random
import re
import time
from typing import Any
from urllib.parse import urljoin, urlparse

import httpx

from app.config import get_settings
from app.extraction.types import ErrorCategory, ExtractionError
from app.logging_config import get_logger
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf

logger = get_logger(__name__)

_CAPTCHA_PATTERNS = (
    re.compile(r"g-recaptcha|h-captcha|cf-turnstile|challenges\.cloudflare\.com", re.I),
    re.compile(r"verify you are human|are you a robot|complete the captcha", re.I),
    re.compile(r"access denied.*cloudflare|attention required.*cloudflare", re.I),
)

_PAYWALL_AUTH_PATTERNS = (
    re.compile(r"subscribe to continue reading|subscription required|paywall", re.I),
    re.compile(r"sign in to continue|please log in to view", re.I),
)


class HostRateLimiter:
    """Async per-host rate limiter with bounded host table."""

    def __init__(self, max_hosts: int = 2048) -> None:
        self._next_allowed: dict[str, float] = {}
        self._locks: dict[str, asyncio.Lock] = {}
        self._max_hosts = max_hosts

    async def wait(self, host: str, rps: float) -> None:
        if rps <= 0:
            return
        key = host.lower()
        if len(self._locks) >= self._max_hosts and key not in self._locks:
            oldest = next(iter(self._locks))
            self._locks.pop(oldest, None)
            self._next_allowed.pop(oldest, None)

        lock = self._locks.setdefault(key, asyncio.Lock())
        interval = 1.0 / rps
        async with lock:
            now = time.monotonic()
            scheduled = self._next_allowed.get(key, now)
            if scheduled > now:
                await asyncio.sleep(scheduled - now)
                now = time.monotonic()
            self._next_allowed[key] = now + interval


class _Rfc9309Robots:
    """RFC 9309 longest-path-prefix robots.txt evaluator."""

    def __init__(self, lines: list[str]) -> None:
        self._groups: list[tuple[list[str], list[tuple[str, str]]]] = []
        current_agents: list[str] = []
        current_rules: list[tuple[str, str]] = []
        seen_rule = False

        for raw_line in lines:
            line = raw_line.split("#", 1)[0].strip()
            if not line or ":" not in line:
                continue
            directive, value = [part.strip() for part in line.split(":", 1)]
            d_lower = directive.lower()
            if d_lower == "user-agent":
                if seen_rule and current_agents:
                    self._groups.append((current_agents, current_rules))
                    current_agents = []
                    current_rules = []
                    seen_rule = False
                current_agents.append(value.lower())
            elif d_lower in {"allow", "disallow"}:
                seen_rule = True
                if value:
                    current_rules.append((d_lower, value))

        if current_agents:
            self._groups.append((current_agents, current_rules))

    def can_fetch(self, user_agent: str, url: str) -> bool:
        ua_token = (user_agent or "*").split("/", 1)[0].strip().lower()
        parsed = urlparse(url)
        path = parsed.path or "/"
        if parsed.query:
            path = f"{path}?{parsed.query}"

        matched_rules: list[tuple[str, str]] = []
        best_agent_len = -1
        for agents, rules in self._groups:
            for agent in agents:
                if agent == "*":
                    if best_agent_len < 0:
                        best_agent_len = 0
                        matched_rules = list(rules)
                    elif best_agent_len == 0:
                        matched_rules.extend(rules)
                elif ua_token.startswith(agent) or agent in ua_token:
                    if len(agent) > best_agent_len:
                        best_agent_len = len(agent)
                        matched_rules = list(rules)
                    elif len(agent) == best_agent_len:
                        matched_rules.extend(rules)

        best_len = -1
        best_allow = True
        for kind, pattern in matched_rules:
            if self._matches(path, pattern):
                plen = len(pattern)
                if plen > best_len or (plen == best_len and kind == "allow"):
                    best_len = plen
                    best_allow = kind == "allow"
        return best_allow

    @staticmethod
    def _matches(path: str, pattern: str) -> bool:
        end_anchor = pattern.endswith("$")
        clean = pattern[:-1] if end_anchor else pattern
        regex_parts = [re.escape(part) for part in clean.split("*")]
        regex_str = "^" + ".*".join(regex_parts) + ("$" if end_anchor else "")
        return bool(re.match(regex_str, path))


class RobotsCache:
    """Per-origin cached RFC 9309 robots.txt evaluator."""

    def __init__(self, ttl_seconds: int = 1800) -> None:
        self._ttl = ttl_seconds
        self._cache: dict[str, tuple[float, _Rfc9309Robots | None]] = {}

    async def is_allowed(
        self,
        url: str,
        user_agent: str,
        http_service: "SafeHttpClient",
    ) -> bool:
        parsed = urlparse(url)
        origin = f"{parsed.scheme}://{parsed.netloc}"
        now = time.monotonic()
        cached = self._cache.get(origin)
        if cached and (now - cached[0]) < self._ttl:
            parser = cached[1]
            return True if parser is None else parser.can_fetch(user_agent, url)

        robots_url = f"{origin}/robots.txt"
        parser: _Rfc9309Robots | None = None
        try:
            resp, _ = await http_service.request(
                "GET",
                robots_url,
                timeout=8.0,
                max_retries=1,
                rate_limit_rps=5.0,
                respect_robots=False,
                check_block_signals=False,
            )
            if resp.status_code == 200 and resp.text:
                parser = _Rfc9309Robots(resp.text.splitlines())
            elif resp.status_code in (401, 403):
                # Per RFC 9309, 401/403 on robots.txt implies full disallow
                parser = _Rfc9309Robots(["User-agent: *", "Disallow: /"])
        except ExtractionError:
            parser = None

        self._cache[origin] = (now, parser)
        return True if parser is None else parser.can_fetch(user_agent, url)


def detect_access_block(status_code: int, headers: httpx.Headers, body_text: str) -> str | None:
    if status_code == 401:
        return "HTTP 401 Unauthorized: authentication is required and will not be bypassed"
    if status_code == 402:
        return "HTTP 402 Payment Required: paywalled resource"
    if status_code == 403:
        return "HTTP 403 Forbidden: access denied by target server or WAF"
    if status_code == 451:
        return "HTTP 451 Unavailable For Legal Reasons"

    sample = body_text[:12000] if body_text else ""
    content_type = (headers.get("content-type") or "").lower()
    if "html" in content_type or not content_type:
        for pat in _CAPTCHA_PATTERNS:
            if pat.search(sample):
                return "Anti-bot or CAPTCHA challenge detected; automated bypass is prohibited"
        if status_code in (403, 429, 503):
            for pat in _PAYWALL_AUTH_PATTERNS:
                if pat.search(sample):
                    return "Authentication or paywall gate detected"
    return None


class SafeHttpClient:
    """Pooled HTTPX client enforcing SSRF checks, redirect validation, rate limits, and retries."""

    def __init__(self) -> None:
        self._client: httpx.AsyncClient | None = None
        self._rate_limiter = HostRateLimiter()
        self._robots = RobotsCache()

    def _get_client(self) -> httpx.AsyncClient:
        if self._client is None or self._client.is_closed:
            settings = get_settings()
            limits = httpx.Limits(
                max_connections=settings.http_max_connections,
                max_keepalive_connections=settings.http_max_keepalive,
                keepalive_expiry=30.0,
            )
            self._client = httpx.AsyncClient(
                limits=limits,
                follow_redirects=False,  # Manually handled so every redirect hop is SSRF-checked
                headers={"User-Agent": settings.default_user_agent},
            )
        return self._client

    async def close(self) -> None:
        if self._client is not None and not self._client.is_closed:
            await self._client.aclose()
            self._client = None

    async def check_robots(self, url: str, user_agent: str | None = None) -> bool:
        ua = user_agent or get_settings().default_user_agent
        return await self._robots.is_allowed(url, ua, self)

    async def request(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        timeout: float | None = None,
        max_retries: int = 3,
        rate_limit_rps: float = 2.0,
        max_redirects: int = 5,
        respect_robots: bool = True,
        check_block_signals: bool = True,
    ) -> tuple[httpx.Response, int]:
        """Execute an SSRF-safe HTTP request with retries, backoff+jitter, and redirect validation.

        Returns (response, retry_count).
        """
        settings = get_settings()
        req_timeout = timeout or settings.http_timeout_seconds
        req_headers = {"User-Agent": settings.default_user_agent, **(headers or {})}

        try:
            validated_url = await async_validate_url_for_ssrf(url)
        except SSRFBlockedError as exc:
            raise ExtractionError(
                f"SSRF protection blocked URL: {exc}",
                category=ErrorCategory.ACCESS_DENIED,
                retryable=False,
                details={"url": url, "reason": str(exc)},
            ) from exc

        if respect_robots:
            allowed = await self.check_robots(validated_url, req_headers.get("User-Agent"))
            if not allowed:
                raise ExtractionError(
                    f"Collection disallowed by target robots.txt for {validated_url}",
                    category=ErrorCategory.ACCESS_DENIED,
                    retryable=False,
                    details={"url": validated_url, "robots_allowed": False},
                )

        retries_used = 0
        last_exc: Exception | None = None

        for attempt in range(max_retries + 1):
            current_url = validated_url
            current_params = params
            try:
                client = self._get_client()
                response: httpx.Response | None = None

                for hop in range(max_redirects + 1):
                    parsed = urlparse(current_url)
                    await self._rate_limiter.wait(parsed.netloc, rate_limit_rps)
                    response = await client.request(
                        method,
                        current_url,
                        params=current_params if hop == 0 else None,
                        headers=req_headers,
                        timeout=req_timeout,
                    )

                    if response.status_code in (301, 302, 303, 307, 308):
                        location = response.headers.get("location")
                        if not location:
                            break
                        next_url = urljoin(current_url, location)
                        try:
                            current_url = await async_validate_url_for_ssrf(next_url)
                        except SSRFBlockedError as exc:
                            raise ExtractionError(
                                f"SSRF protection blocked redirect destination: {exc}",
                                category=ErrorCategory.ACCESS_DENIED,
                                retryable=False,
                                details={"redirect_from": url, "redirect_to": next_url},
                            ) from exc
                        if hop == max_redirects:
                            raise ExtractionError(
                                f"Exceeded maximum redirect limit ({max_redirects})",
                                category=ErrorCategory.NETWORK_FAILURE,
                                retryable=False,
                                details={"url": url},
                            )
                        continue
                    break

                assert response is not None

                # Retryable transient statuses
                if response.status_code in (429, 500, 502, 503, 504):
                    if attempt < max_retries:
                        retries_used += 1
                        delay = self._compute_backoff(attempt, response.headers.get("retry-after"))
                        logger.warning(
                            "http_retryable_status",
                            url=current_url,
                            status_code=response.status_code,
                            attempt=attempt + 1,
                            delay_seconds=round(delay, 3),
                        )
                        await asyncio.sleep(delay)
                        continue
                    cat = (
                        ErrorCategory.ACCESS_DENIED
                        if response.status_code == 429
                        else ErrorCategory.NETWORK_FAILURE
                    )
                    raise ExtractionError(
                        f"HTTP {response.status_code} after {retries_used} retries for {current_url}",
                        category=cat,
                        status_code=response.status_code,
                        retryable=True,
                        details={"url": current_url, "retries": retries_used},
                    )

                if check_block_signals:
                    block_reason = detect_access_block(
                        response.status_code, response.headers, response.text
                    )
                    if block_reason:
                        raise ExtractionError(
                            block_reason,
                            category=ErrorCategory.ACCESS_DENIED,
                            status_code=response.status_code,
                            retryable=False,
                            details={"url": current_url, "status_code": response.status_code},
                        )

                if response.status_code >= 400 and check_block_signals:
                    raise ExtractionError(
                        f"HTTP {response.status_code} error for {current_url}",
                        category=ErrorCategory.NETWORK_FAILURE,
                        status_code=response.status_code,
                        retryable=False,
                        details={"url": current_url, "status_code": response.status_code},
                    )

                return response, retries_used

            except ExtractionError:
                raise
            except httpx.TimeoutException as exc:
                last_exc = exc
                if attempt < max_retries:
                    retries_used += 1
                    await asyncio.sleep(self._compute_backoff(attempt, None))
                    continue
                raise ExtractionError(
                    f"Request timed out after {req_timeout}s ({retries_used} retries) for {url}",
                    category=ErrorCategory.TIMEOUT,
                    retryable=True,
                    details={"url": url, "timeout_seconds": req_timeout, "retries": retries_used},
                ) from exc
            except httpx.HTTPError as exc:
                last_exc = exc
                if attempt < max_retries:
                    retries_used += 1
                    await asyncio.sleep(self._compute_backoff(attempt, None))
                    continue
                raise ExtractionError(
                    f"Network error after {retries_used} retries for {url}: {exc}",
                    category=ErrorCategory.NETWORK_FAILURE,
                    retryable=True,
                    details={"url": url, "error": str(exc), "retries": retries_used},
                ) from exc

        raise ExtractionError(
            f"HTTP request failed for {url}: {last_exc}",
            category=ErrorCategory.NETWORK_FAILURE,
            retryable=True,
        )

    @staticmethod
    def _compute_backoff(attempt: int, retry_after_header: str | None) -> float:
        if retry_after_header:
            try:
                parsed = float(retry_after_header)
                return min(max(parsed, 0.1), 30.0)
            except ValueError:
                pass
        base = min(0.5 * (2**attempt), 15.0)
        return random.uniform(base * 0.5, base * 1.25)


_shared_http_client: SafeHttpClient | None = None


def get_http_client() -> SafeHttpClient:
    global _shared_http_client
    if _shared_http_client is None:
        _shared_http_client = SafeHttpClient()
    return _shared_http_client


async def close_http_client() -> None:
    global _shared_http_client
    if _shared_http_client is not None:
        await _shared_http_client.close()
        _shared_http_client = None
