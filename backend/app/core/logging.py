"""Structured JSON logging with mandatory secret and header redaction."""

import logging
import re
import sys
from collections.abc import Iterable, Mapping, MutableMapping
from typing import Any

import structlog

REDACTED = "[REDACTED]"

_SENSITIVE_KEY_SUBSTRINGS = (
    "authorization",
    "cookie",
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "apikey",
    "deepseek",
    "access_key",
    "private_key",
    "csrf",
)

_SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"(?i)\bBearer\s+[A-Za-z0-9._\-~+/]+=*"),
    re.compile(r"(?i)\bBasic\s+[A-Za-z0-9+/]+=*"),
    re.compile(r"\bsk-[A-Za-z0-9_\-]{12,}"),
    re.compile(r"(?i)(postgresql(?:\+\w+)?|redis|rediss)://[^:\s/@]+:[^@\s/]+@"),
)

_REGISTERED_SECRETS: set[str] = set()


def register_redacted_secrets(secrets: Iterable[str]) -> None:
    """Register runtime secret values so they are always masked if echoed in logs."""
    _REGISTERED_SECRETS.clear()
    for secret in secrets:
        if len(secret) >= 6:
            _REGISTERED_SECRETS.add(secret)


def _is_sensitive_key(key: str) -> bool:
    lowered = key.lower()
    return any(part in lowered for part in _SENSITIVE_KEY_SUBSTRINGS)


def redact_text(value: str) -> str:
    """Mask secret patterns and registered secret literals inside a string."""
    cleaned = value
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(REDACTED, cleaned)
    for literal in _REGISTERED_SECRETS:
        if literal in cleaned:
            cleaned = cleaned.replace(literal, REDACTED)
    return cleaned


def sanitize_value(value: Any) -> Any:  # Any required to walk arbitrary JSON-like log payloads
    """Recursively sanitize nested mappings, sequences, and strings for safe logging."""
    if isinstance(value, str):
        return redact_text(value)
    if isinstance(value, Mapping):
        return {
            str(k): (REDACTED if _is_sensitive_key(str(k)) else sanitize_value(v))
            for k, v in value.items()
        }
    if isinstance(value, list):
        return [sanitize_value(item) for item in value]
    if isinstance(value, tuple):
        return tuple(sanitize_value(item) for item in value)
    return value


def redact_secrets_processor(
    _logger: Any,  # structlog processor signature requires logger: Any
    _method_name: str,
    event_dict: MutableMapping[str, Any],  # structlog event_dict holds heterogeneous values
) -> MutableMapping[str, Any]:
    """Structlog processor that strips sensitive keys and masks secret strings."""
    sanitized: dict[str, Any] = {}
    for key, val in event_dict.items():
        if _is_sensitive_key(str(key)):
            sanitized[str(key)] = REDACTED
        else:
            sanitized[str(key)] = sanitize_value(val)
    return sanitized


def configure_logging(log_level: str = "INFO") -> None:
    """Configure structlog to emit redacted JSON logs to dynamic stdout."""
    numeric_level = getattr(logging, log_level.upper(), logging.INFO)
    logging.basicConfig(
        format="%(message)s", stream=sys.__stdout__, level=numeric_level, force=True
    )

    structlog.configure(
        processors=[
            structlog.contextvars.merge_contextvars,
            structlog.processors.add_log_level,
            structlog.processors.TimeStamper(fmt="iso", utc=True),
            redact_secrets_processor,
            structlog.processors.JSONRenderer(),
        ],
        wrapper_class=structlog.make_filtering_bound_logger(numeric_level),
        context_class=dict,
        logger_factory=structlog.PrintLoggerFactory(),
        cache_logger_on_first_use=False,
    )
