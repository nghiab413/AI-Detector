"""Unit tests for Phase 13 audit redaction, hash-chain, and dynamic system_settings validation."""

from __future__ import annotations

import uuid

import pytest

from app.core.audit import (
    GENESIS_AUDIT_HASH,
    compute_audit_entry_hash,
    redact_audit_dict,
)
from app.core.domain_errors import AppError
from app.services.system_settings import validate_setting_value


def test_audit_redaction_strips_all_sensitive_fields_recursively() -> None:
    raw: dict[str, object] = {
        "email": "user@example.com",
        "password": "MySecretPassword!1",
        "nested": {
            "access_token": "jwt.token.here",
            "signing_secret": "hmac-secret-demo",
            "extracted_text": "Private essay content",
            "safe_flag": True,
        },
        "items": [{"api_key": "key-value", "count": 3}],
    }
    redacted = redact_audit_dict(raw)
    assert redacted is not None
    assert redacted["email"] == "user@example.com"
    assert redacted["password"] == "[REDACTED]"
    nested = redacted["nested"]
    assert isinstance(nested, dict)
    assert nested["access_token"] == "[REDACTED]"
    assert nested["signing_secret"] == "[REDACTED]"
    assert nested["extracted_text"] == "[REDACTED]"
    assert nested["safe_flag"] is True
    items = redacted["items"]
    assert isinstance(items, list) and isinstance(items[0], dict)
    assert items[0]["api_key"] == "[REDACTED]"
    assert items[0]["count"] == 3


def test_audit_hash_chain_detects_tampering() -> None:
    actor = uuid.uuid4()
    res_id = uuid.uuid4()
    h1 = compute_audit_entry_hash(
        prev_hash=GENESIS_AUDIT_HASH,
        created_at_iso="2026-12-13T10:00:00+00:00",
        actor_user_id=actor,
        event_type="admin.setting_updated",
        resource_type="system_setting",
        resource_id=res_id,
        after_json={"max_upload_size_mb": 15},
    )
    h1_same = compute_audit_entry_hash(
        prev_hash=GENESIS_AUDIT_HASH,
        created_at_iso="2026-12-13T10:00:00+00:00",
        actor_user_id=actor,
        event_type="admin.setting_updated",
        resource_type="system_setting",
        resource_id=res_id,
        after_json={"max_upload_size_mb": 15},
    )
    h1_tampered = compute_audit_entry_hash(
        prev_hash=GENESIS_AUDIT_HASH,
        created_at_iso="2026-12-13T10:00:00+00:00",
        actor_user_id=actor,
        event_type="admin.setting_updated",
        resource_type="system_setting",
        resource_id=res_id,
        after_json={"max_upload_size_mb": 99},
    )
    assert len(h1) == 64
    assert h1 == h1_same
    assert h1 != h1_tampered


def test_system_settings_validation_types_bounds_and_nginx_ceiling() -> None:
    assert validate_setting_value("registration_enabled", False, nginx_max_body_mb=50) is False
    assert validate_setting_value("max_upload_size_mb", 25, nginx_max_body_mb=50) == 25
    assert validate_setting_value("smtp_from_name", "  AIDetector VN  ", nginx_max_body_mb=50) == (
        "AIDetector VN"
    )
    assert validate_setting_value(
        "banned_extensions", ["EXE", ".bat", ".exe"], nginx_max_body_mb=50
    ) == [".exe", ".bat"]

    # Unknown key -> 404
    with pytest.raises(AppError) as e_unk:
        validate_setting_value("nonexistent_key", 1, nginx_max_body_mb=50)
    assert e_unk.value.code == "SETTING_UNKNOWN_KEY"

    # Exceeds Nginx static ceiling -> 422 SETTING_EXCEEDS_INFRA_LIMIT
    with pytest.raises(AppError) as e_ceil:
        validate_setting_value("max_upload_size_mb", 60, nginx_max_body_mb=50)
    assert e_ceil.value.code == "SETTING_EXCEEDS_INFRA_LIMIT"

    # Wrong types & out-of-range
    with pytest.raises(AppError):
        validate_setting_value("registration_enabled", "false", nginx_max_body_mb=50)
    with pytest.raises(AppError):
        validate_setting_value("max_upload_size_mb", True, nginx_max_body_mb=50)
    with pytest.raises(AppError):
        validate_setting_value("default_ai_flag_threshold", 5, nginx_max_body_mb=50)
    with pytest.raises(AppError):
        validate_setting_value("smtp_from_name", "", nginx_max_body_mb=50)
    with pytest.raises(AppError):
        validate_setting_value("banned_keywords", "not-a-list", nginx_max_body_mb=50)
