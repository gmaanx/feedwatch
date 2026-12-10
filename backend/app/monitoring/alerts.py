import hashlib
import hmac
import json
from datetime import UTC, datetime
from typing import Any

import httpx
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import get_settings
from app.db.models import SystemSetting
from app.logging_config import get_logger
from app.security.ssrf import SSRFBlockedError, async_validate_url_for_ssrf

logger = get_logger(__name__)

_SEVERITY_RANK = {"info": 0, "warning": 1, "error": 2, "critical": 3}


async def get_alert_config(session: AsyncSession | None = None) -> dict[str, Any]:
    settings = get_settings()
    cfg: dict[str, Any] = {
        "webhook_url": settings.alert_webhook_url,
        "webhook_secret": settings.alert_webhook_secret,
        "min_severity": settings.alert_min_severity,
    }
    if session is not None:
        row = await session.scalar(select(SystemSetting).where(SystemSetting.key == "alerting"))
        if row and isinstance(row.value_json, dict):
            if row.value_json.get("webhook_url") is not None:
                cfg["webhook_url"] = row.value_json["webhook_url"]
            if row.value_json.get("webhook_secret") is not None:
                cfg["webhook_secret"] = row.value_json["webhook_secret"]
            if row.value_json.get("min_severity") is not None:
                cfg["min_severity"] = row.value_json["min_severity"]
    return cfg


async def send_alert_webhook(
    *,
    severity: str,
    category: str,
    message: str,
    source_name: str | None = None,
    correlation_id: str | None = None,
    details: dict[str, Any] | None = None,
    session: AsyncSession | None = None,
) -> bool:
    """Dispatch an alert to the configured webhook URL if severity meets threshold."""
    cfg = await get_alert_config(session)
    webhook_url = str(cfg.get("webhook_url") or "").strip()
    if not webhook_url:
        return False

    min_sev = str(cfg.get("min_severity") or "error").lower()
    if _SEVERITY_RANK.get(severity.lower(), 2) < _SEVERITY_RANK.get(min_sev, 2):
        return False

    try:
        validated_url = await async_validate_url_for_ssrf(webhook_url)
    except SSRFBlockedError as exc:
        logger.error("alert_webhook_ssrf_blocked", reason=str(exc))
        return False

    payload = {
        "event": "feedwatch.alert",
        "timestamp": datetime.now(UTC).isoformat(),
        "severity": severity,
        "category": category,
        "source": source_name,
        "correlation_id": correlation_id,
        "message": message,
        "details": details or {},
    }
    body_bytes = json.dumps(payload, separators=(",", ":"), default=str).encode("utf-8")
    headers = {"Content-Type": "application/json", "User-Agent": "FeedWatch-Alert/1.0"}

    secret = str(cfg.get("webhook_secret") or "")
    if secret:
        sig = hmac.new(secret.encode("utf-8"), body_bytes, hashlib.sha256).hexdigest()
        headers["X-FeedWatch-Signature"] = f"sha256={sig}"

    try:
        async with httpx.AsyncClient(timeout=8.0, follow_redirects=False) as client:
            resp = await client.post(validated_url, content=body_bytes, headers=headers)
            if resp.status_code >= 400:
                logger.warning("alert_webhook_non_2xx", status_code=resp.status_code)
                return False
            return True
    except Exception as exc:
        logger.warning("alert_webhook_delivery_failed", error=str(exc))
        return False
