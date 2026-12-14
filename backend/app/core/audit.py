"""Pure domain helpers for immutable Audit Log redaction, SHA-256 hash-chain, and `@audited`."""

import functools
import hashlib
import json
import uuid
from collections.abc import Awaitable, Callable
from datetime import datetime
from typing import ParamSpec, TypeVar

GENESIS_AUDIT_HASH = "0" * 64

_SENSITIVE_KEY_TOKENS: tuple[str, ...] = (
    "password",
    "passwd",
    "secret",
    "token",
    "api_key",
    "raw_key",
    "authorization",
    "cookie",
    "private_key",
    "extracted_text",
    "raw_content",
    "file_content",
    "document_content",
)

P = ParamSpec("P")
R = TypeVar("R")


def _is_sensitive_key(key: str) -> bool:
    lowered = key.strip().lower()
    return any(tok in lowered for tok in _SENSITIVE_KEY_TOKENS)


def redact_audit_value(value: object) -> object:
    """Recursively redact sensitive fields (passwords, tokens, secrets, raw content)."""
    if isinstance(value, dict):
        sanitized: dict[str, object] = {}
        for k, v in value.items():
            key_str = str(k)
            if _is_sensitive_key(key_str):
                sanitized[key_str] = "[REDACTED]"
            else:
                sanitized[key_str] = redact_audit_value(v)
        return sanitized
    if isinstance(value, list):
        return [redact_audit_value(item) for item in value]
    if isinstance(value, tuple):
        return [redact_audit_value(item) for item in value]
    if isinstance(value, uuid.UUID):
        return str(value)
    if isinstance(value, datetime):
        return value.isoformat()
    if isinstance(value, (str, int, float, bool)) or value is None:
        return value
    return str(value)


def redact_audit_dict(payload: dict[str, object] | None) -> dict[str, object] | None:
    """Redact a JSONB audit dictionary (returns None when input is None)."""
    if payload is None:
        return None
    cleaned = redact_audit_value(payload)
    return cleaned if isinstance(cleaned, dict) else {}


def compute_audit_entry_hash(
    *,
    prev_hash: str | None,
    created_at_iso: str,
    actor_user_id: uuid.UUID | None,
    event_type: str,
    resource_type: str | None,
    resource_id: uuid.UUID | None,
    after_json: dict[str, object] | None,
) -> str:
    """Compute tamper-evident SHA-256 hash chaining each audit entry to `prev_hash`."""
    canonical_after = json.dumps(after_json or {}, sort_keys=True, separators=(",", ":"))
    parts = [
        prev_hash or GENESIS_AUDIT_HASH,
        created_at_iso,
        str(actor_user_id) if actor_user_id else "",
        event_type,
        resource_type or "",
        str(resource_id) if resource_id else "",
        canonical_after,
    ]
    raw = "|".join(parts).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()


def audited(
    event_type: str, *, resource_type: str | None = None
) -> Callable[
    [Callable[P, Awaitable[R]]],
    Callable[P, Awaitable[R]],
]:
    """Mark a Layer 2 controller method with its canonical security audit event metadata."""

    def _decorator(func: Callable[P, Awaitable[R]]) -> Callable[P, Awaitable[R]]:
        @functools.wraps(func)
        async def _wrapper(*args: P.args, **kwargs: P.kwargs) -> R:
            return await func(*args, **kwargs)

        _wrapper._audited_event_type = event_type  # type: ignore[attr-defined]
        _wrapper._audited_resource_type = resource_type  # type: ignore[attr-defined]
        return _wrapper

    return _decorator
