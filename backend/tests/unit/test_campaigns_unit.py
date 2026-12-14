"""Unit tests for Phase 6 Campaign & Calendar validation, ETag parsing, ICS escaping, & scope."""

import uuid
from datetime import UTC, datetime, timedelta

import pytest
from pydantic import ValidationError

from app.core.domain_errors import AppError
from app.core.policy import AccessScope
from app.repositories.base import ScopeViolationError
from app.repositories.campaign_repository import CampaignRepository
from app.schemas.calendar import SchedulePatchRequest, validate_iana_timezone
from app.schemas.campaign import ALLOWED_CAMPAIGN_MIME_TYPES, CampaignCreateRequest
from app.services.campaigns import allowed_statuses_for_scope, escape_ics_text, parse_campaign_etag


def test_campaign_create_validates_schedule_order_mime_and_resubmission() -> None:
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    valid = CampaignCreateRequest(
        title="  Midterm   AI   Essay  ",
        start_at=now,
        deadline=now + timedelta(days=5),
        end_at=now + timedelta(days=7),
        allowed_mime_types=["application/pdf", "application/pdf", "IMAGE/PNG"],
        allow_resubmission=False,
        max_resubmissions=10,
    )
    assert valid.title == "Midterm AI Essay"
    assert valid.allowed_mime_types == ["application/pdf", "image/png"]
    assert valid.max_resubmissions == 0

    with pytest.raises(ValidationError):
        CampaignCreateRequest(
            title="Broken order",
            start_at=now + timedelta(days=5),
            deadline=now,
            end_at=now + timedelta(days=7),
        )

    with pytest.raises(ValidationError):
        CampaignCreateRequest(
            title="Naive date",
            start_at=datetime(2026, 12, 1, 8, 0),  # missing tzinfo
            deadline=now + timedelta(days=2),
        )

    with pytest.raises(ValidationError):
        CampaignCreateRequest(
            title="Out of range year",
            start_at=datetime(2019, 12, 1, 8, 0, tzinfo=UTC),
            deadline=now,
        )

    with pytest.raises(ValidationError):
        CampaignCreateRequest(
            title="Bad MIME",
            start_at=now,
            deadline=now,
            allowed_mime_types=["text/html"],
        )

    with pytest.raises(ValidationError):
        CampaignCreateRequest.model_validate(
            {
                "title": "Invalid appeal window",
                "start_at": now.isoformat(),
                "deadline": now.isoformat(),
                "appeal_window_days": 5,
            }
        )

    assert len(ALLOWED_CAMPAIGN_MIME_TYPES) == 5


def test_schedule_patch_and_iana_timezone_validation() -> None:
    now = datetime(2026, 12, 1, 8, 0, tzinfo=UTC)
    ok = SchedulePatchRequest(
        start_at=now,
        deadline=now,
        end_at=now,
    )
    assert ok.start_at == ok.deadline == ok.end_at

    with pytest.raises(ValidationError):
        SchedulePatchRequest(
            start_at=now,
            deadline=now + timedelta(days=3),
            end_at=now + timedelta(days=2),
        )

    assert validate_iana_timezone("Asia/Ho_Chi_Minh") == "Asia/Ho_Chi_Minh"
    with pytest.raises(ValueError):
        validate_iana_timezone("../etc/passwd")


def test_parse_campaign_etag_enforces_428_on_missing_or_mismatched() -> None:
    cid = uuid.uuid4()
    other = uuid.uuid4()

    assert parse_campaign_etag(f'W/"campaign-{cid}-v1"', cid) == 1
    assert parse_campaign_etag(f'"campaign-{cid}-v42"', cid) == 42

    bad_values = (
        None,
        "",
        "   ",
        "*",
        "invalid-etag",
        f'W/"campaign-{cid}-v0"',
        f'W/"campaign-{other}-v1"',
    )
    for bad in bad_values:
        with pytest.raises(AppError) as exc_info:
            parse_campaign_etag(bad, cid)
        assert exc_info.value.status_code == 428
        assert exc_info.value.code == "PRECONDITION_REQUIRED"


def test_escape_ics_text_prevents_crlf_and_property_injection() -> None:
    raw = "Midterm; Part 1, AI\\Test\r\nBEGIN:VEVENT\r\nSUMMARY:Injected\x00"
    escaped = escape_ics_text(raw)
    assert "\r" not in escaped
    assert "\n" not in escaped
    assert "\x00" not in escaped
    assert "\\;" in escaped
    assert "\\," in escaped
    assert "\\\\" in escaped


def test_allowed_statuses_by_role_and_repository_scope_guard() -> None:
    uid = uuid.uuid4()
    ws_id = uuid.uuid4()
    assert allowed_statuses_for_scope(
        AccessScope(actor_id=uid, system_role="user", workspace_id=ws_id, workspace_role="guest")
    ) == ("open",)
    assert allowed_statuses_for_scope(
        AccessScope(actor_id=uid, system_role="user", workspace_id=ws_id, workspace_role="author")
    ) == ("open", "closed")
    assert allowed_statuses_for_scope(
        AccessScope(actor_id=uid, system_role="user", workspace_id=ws_id, workspace_role="reviewer")
    ) == ("draft", "open", "closed", "archived")

    with pytest.raises(ScopeViolationError):
        CampaignRepository.require_scope(None, require_workspace=True)
    with pytest.raises(ScopeViolationError):
        CampaignRepository.require_scope(AccessScope(actor_id=uid), require_workspace=True)
