import logging
import re
import sys
from contextvars import ContextVar
from typing import Any

import structlog

correlation_id_ctx: ContextVar[str] = ContextVar("correlation_id", default="-")

_SENSITIVE_KEYS = {
    "password",
    "passwd",
    "secret",
    "secret_key",
    "token",
    "access_token",
    "refresh_token",
    "authorization",
    "api_key",
    "apikey",
    "cookie",
    "set-cookie",
    "webhook_secret",
    "password_hash",
    "access_token_hash",
}

_URL_CREDS_RE = re.compile(r"(https?://|postgresql(?:\+\w+)?://)([^:/\s]+):([^@/\s]+)@")
_BEARER_RE = re.compile(r"(Bearer\s+)[A-Za-z0-9\-._~+/]+=*", re.IGNORECASE)
_QUERY_TOKEN_RE = re.compile(r"([?&](?:token|api_key|apikey|secret|password)=)[^&\s]+", re.IGNORECASE)


def redact_string(value: str) -> str:
    value = _URL_CREDS_RE.sub(r"\1\2:[REDACTED]@", value)
    value = _BEARER_RE.sub(r"\1[REDACTED]", value)
    value = _QUERY_TOKEN_RE.sub(r"\1[REDACTED]", value)
    return value


def redact_value(key: str | None, value: Any) -> Any:
    if key and any(s in key.lower() for s in _SENSITIVE_KEYS):
        return "[REDACTED]"
    if isinstance(value, str):
        return redact_string(value)
    if isinstance(value, dict):
        return {k: redact_value(str(k), v) for k, v in value.items()}
    if isinstance(value, list):
        return [redact_value(None, item) for item in value]
    return value


def _redact_processor(_: Any, __: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    return {k: redact_value(k, v) for k, v in event_dict.items()}


def _inject_correlation_id(_: Any, __: str, event_dict: dict[str, Any]) -> dict[str, Any]:
    event_dict.setdefault("correlation_id", correlation_id_ctx.get())
    return event_dict


def configure_logging(log_level: str = "INFO", log_format: str = "json") -> None:
    level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s",
        stream=sys.stdout,
        level=level,
        force=True,
    )

    shared_processors: list[Any] = [
        structlog.contextvars.merge_contextvars,
        _inject_correlation_id,
        structlog.processors.add_log_level,
        structlog.processors.TimeStamper(fmt="iso", utc=True),
        _redact_processor,
        structlog.processors.StackInfoRenderer(),
        structlog.processors.format_exc_info,
    ]

    renderer: Any = (
        structlog.processors.JSONRenderer()
        if log_format == "json"
        else structlog.dev.ConsoleRenderer()
    )

    structlog.configure(
        processors=[*shared_processors, renderer],
        wrapper_class=structlog.make_filtering_bound_logger(level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=True,
    )


def get_logger(name: str) -> Any:
    return structlog.get_logger(name)
