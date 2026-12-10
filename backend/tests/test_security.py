import pytest

from app.extraction.http_client import SafeHttpClient
from app.extraction.types import ErrorCategory, ExtractionError
from app.logging_config import redact_string, redact_value
from app.security.auth import hash_password, verify_password
from app.security.rate_limit import SlidingWindowRateLimiter
from app.security.ssrf import SSRFBlockedError, validate_url_for_ssrf


def test_argon2_password_hashing():
    pw = "SuperStrongPassword!2026"
    hashed = hash_password(pw)
    assert hashed != pw
    assert hashed.startswith("$argon2")
    assert verify_password(pw, hashed) is True
    assert verify_password("WrongPassword", hashed) is False


def test_ssrf_blocks_private_loopback_metadata_schemes_and_creds():
    blocked_urls = [
        "http://127.0.0.1:8000/admin",
        "http://localhost/secret",
        "http://10.0.0.1/internal",
        "http://172.16.0.5/internal",
        "http://192.168.1.1/router",
        "http://169.254.169.254/latest/meta-data/",
        "http://metadata.google.internal/computeMetadata/v1/",
        "http://[::1]:8080/",
        "file:///etc/passwd",
        "ftp://example.com/file.txt",
        "https://user:pass@example.com/api",
    ]
    for url in blocked_urls:
        with pytest.raises(SSRFBlockedError):
            validate_url_for_ssrf(url, allow_local_fixture=False)


@pytest.mark.asyncio
async def test_ssrf_blocks_http_302_redirect_to_cloud_metadata(fixture_server):
    client = SafeHttpClient()
    try:
        with pytest.raises(ExtractionError) as exc_info:
            await client.request(
                "GET",
                f"{fixture_server.base_url}/redirect-ssrf",
                max_retries=0,
                respect_robots=False,
            )
        assert exc_info.value.category == ErrorCategory.ACCESS_DENIED
        assert "redirect" in exc_info.value.message.lower()
    finally:
        await client.close()


def test_credential_redaction_in_structured_logs():
    raw_url = "postgresql+asyncpg://feedwatch:top_secret_pw@db.internal:5432/feedwatch"
    redacted_url = redact_string(raw_url)
    assert "top_secret_pw" not in redacted_url
    assert "[REDACTED]" in redacted_url

    raw_header = "Bearer eyJhbGciOiJIUzI1NiJ9.secretpayload.signature"
    assert "secretpayload" not in redact_string(raw_header)

    raw_qs = "https://feedwatch.local/rss/priv.xml?token=fwf_secret12345"
    assert "fwf_secret12345" not in redact_string(raw_qs)

    event = redact_value(
        None,
        {
            "username": "admin",
            "password": "my-secret-password",
            "authorization": "Bearer abc123",
            "nested": {"webhook_secret": "hmac_key_999", "safe": "ok"},
        },
    )
    assert event["password"] == "[REDACTED]"
    assert event["authorization"] == "[REDACTED]"
    assert event["nested"]["webhook_secret"] == "[REDACTED]"
    assert event["nested"]["safe"] == "ok"


def test_sliding_window_rate_limiter():
    limiter = SlidingWindowRateLimiter(max_requests=3, window_seconds=60)
    assert limiter.allow("client-1")[0] is True
    assert limiter.allow("client-1")[0] is True
    assert limiter.allow("client-1")[0] is True
    allowed, retry_after = limiter.allow("client-1")
    assert allowed is False
    assert retry_after >= 1
    assert limiter.allow("client-2")[0] is True


@pytest.mark.asyncio
async def test_admin_endpoints_require_authentication(api_client, auth_headers):
    protected = [
        ("GET", "/api/overview"),
        ("GET", "/api/sources"),
        ("GET", "/api/records"),
        ("GET", "/api/rss-feeds"),
        ("GET", "/api/scheduler/status"),
        ("GET", "/api/runs"),
        ("GET", "/api/errors"),
        ("GET", "/api/settings"),
    ]
    for method, path in protected:
        unauth = await api_client.request(method, path)
        assert unauth.status_code == 401, f"Expected 401 for {method} {path}, got {unauth.status_code}"

        bad = await api_client.request(
            method, path, headers={"Authorization": "Bearer invalid.jwt.token"}
        )
        assert bad.status_code == 401

        ok = await api_client.request(method, path, headers=auth_headers)
        assert ok.status_code == 200, f"Expected 200 for {method} {path}, got {ok.status_code}: {ok.text}"
