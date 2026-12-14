"""Unit tests for Phase 8 jobs state machine, backoff, error redaction, SSE & prefs."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.models.user import User
from app.schemas.notification import NotificationPrefsUpdateRequest
from app.services.jobs import (
    compute_backoff_seconds,
    is_valid_job_transition,
    sanitize_job_error_message,
)
from app.services.notifications import (
    prefs_from_user,
    should_include_in_digest,
    should_send_immediate_email,
)
from app.services.realtime import _sanitize_event_data, format_sse_frame


def test_job_state_machine_transitions() -> None:
    """Only permitted state transitions return True."""
    assert is_valid_job_transition("queued", "running")
    assert is_valid_job_transition("queued", "cancelled")
    assert is_valid_job_transition("running", "completed")
    assert is_valid_job_transition("running", "failed")
    assert is_valid_job_transition("running", "cancelled")
    assert is_valid_job_transition("failed", "queued")
    assert is_valid_job_transition("cancelled", "queued")

    assert not is_valid_job_transition("completed", "queued")
    assert not is_valid_job_transition("completed", "failed")
    assert not is_valid_job_transition("queued", "completed")


def test_compute_backoff_exponential_and_capped() -> None:
    """Retry delays double cleanly per attempt up to max_seconds."""
    assert compute_backoff_seconds(1, base_seconds=30, max_seconds=3600) == 30
    assert compute_backoff_seconds(2, base_seconds=30, max_seconds=3600) == 60
    assert compute_backoff_seconds(3, base_seconds=30, max_seconds=3600) == 120
    assert compute_backoff_seconds(10, base_seconds=30, max_seconds=3600) == 3600


def test_sanitize_job_error_message_redacts_secrets_and_truncates() -> None:
    """Multiline tracebacks & credentials are stripped cleanly."""
    raw = (
        "Failed calling upstream Bearer abc.def.ghi\n"
        "with key sk-secretapikey99999 password=supersecret\n" + ("x" * 300)
    )
    sanitized = sanitize_job_error_message(raw)
    assert sanitized is not None
    assert "abc.def.ghi" not in sanitized
    assert "sk-secretapikey99999" not in sanitized
    assert "supersecret" not in sanitized
    assert "[REDACTED]" in sanitized
    assert "\n" not in sanitized
    assert len(sanitized) <= 240
    assert sanitize_job_error_message(None) is None


def test_realtime_event_sanitization_and_sse_formatting() -> None:
    """Sensitive internal keys never leave RealtimePublisher; SSE frame is valid."""
    cleaned = _sanitize_event_data(
        {
            "id": "job-1",
            "token": "leak-me",
            "nested": {
                "object_key": "workspaces/123/secret.pdf",
                "extracted_text_key": "txt/abc",
                "status": "running",
            },
        }
    )
    assert cleaned["id"] == "job-1"
    assert "token" not in cleaned
    nested = cleaned["nested"]
    assert isinstance(nested, dict)
    assert "object_key" not in nested
    assert "extracted_text_key" not in nested
    assert nested["status"] == "running"

    frame = format_sse_frame(event="job.updated", data={"progress": 40}, event_id="170000-0")
    assert frame.startswith("id: 170000-0\nevent: job.updated\ndata: ")
    assert frame.endswith("\n\n")


def test_notification_prefs_defaults_delivery_rules_and_security_lock() -> None:
    """Security emails stay mandatory; digest vs immediate obey email_mode."""
    user = User(
        id=uuid.uuid4(),
        email="author@example.com",
        password_hash="hash",
        display_name="Author",
        role="user",
        system_role="user",
        status="active",
        is_active=True,
        locale="vi",
        email_verified_at=datetime.now(UTC),
        notification_prefs={"email_mode": "daily_digest", "analysis_completed": False},
    )
    prefs = prefs_from_user(user)
    assert prefs.email_mode == "daily_digest"
    assert prefs.analysis_completed is False
    assert prefs.invites is True
    assert prefs.security_alerts is True

    # Security notifications always trigger immediate email and are never digested.
    assert should_send_immediate_email(prefs, event_type="security.password_changed")
    assert not should_include_in_digest(prefs, event_type="security.password_changed")

    # Standard events in daily_digest mode obey per-category bools.
    assert not should_send_immediate_email(prefs, event_type="invite.received")
    assert should_include_in_digest(prefs, event_type="invite.received")
    assert not should_include_in_digest(prefs, event_type="analysis.completed")

    # Request schema strictly forbids mutating security_alerts or extra keys.
    with pytest.raises(ValidationError):
        NotificationPrefsUpdateRequest.model_validate({"security_alerts": False})
    with pytest.raises(ValidationError):
        NotificationPrefsUpdateRequest.model_validate({"unknown_key": True})
