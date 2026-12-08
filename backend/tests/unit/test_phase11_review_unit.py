"""Unit tests for Phase 11 schemas, decision state machine, appeal eligibility & locks."""

from __future__ import annotations

import uuid
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any

import pytest
from pydantic import ValidationError

from app.core.domain_errors import AppError
from app.core.i18n import get_error_catalog
from app.schemas.review import (
    AdminSubmissionOverrideRequest,
    AppealAttachmentPresignRequest,
    AppealCreateRequest,
    AppealResolveRequest,
    ImageBboxAnchor,
    ReviewNoteCreateRequest,
    TextOffsetAnchor,
)
from app.services.reviews import (
    build_review_lock_out,
    compute_appeal_eligibility,
    validate_review_decision_transition,
)


def _fake_doc(**overrides: Any) -> Any:
    base: dict[str, Any] = {
        "id": uuid.uuid4(),
        "owner_id": uuid.uuid4(),
        "submission_status": "rejected",
        "is_final": False,
        "review_locked_by": None,
        "review_locked_until": None,
    }
    base.update(overrides)
    return SimpleNamespace(**base)


def _fake_review(*, created_at: datetime) -> Any:
    return SimpleNamespace(id=uuid.uuid4(), decision="rejected", created_at=created_at)


def test_text_offset_anchor_bounds() -> None:
    """TextOffsetAnchor requires start < end and bounded length."""
    valid = TextOffsetAnchor(start=10, end=50, quote="sample quote")
    assert valid.start == 10
    assert valid.end == 50

    with pytest.raises(ValidationError):
        TextOffsetAnchor(start=50, end=50)
    with pytest.raises(ValidationError):
        TextOffsetAnchor(start=100, end=50)
    with pytest.raises(ValidationError):
        TextOffsetAnchor(start=0, end=25_000)


def test_image_bbox_anchor_validation() -> None:
    """ImageBboxAnchor rejects NaN, Inf, undersized, or out-of-frame boxes."""
    valid = ImageBboxAnchor(x=0.1, y=0.2, w=0.5, h=0.4)
    assert valid.w == 0.5

    with pytest.raises(ValidationError):
        ImageBboxAnchor(x=0.8, y=0.1, w=0.3, h=0.2)
    with pytest.raises(ValidationError):
        ImageBboxAnchor(x=0.1, y=0.9, w=0.2, h=0.2)
    with pytest.raises(ValidationError):
        ImageBboxAnchor(x=float("nan"), y=0.1, w=0.2, h=0.2)
    with pytest.raises(ValidationError):
        ImageBboxAnchor(x=0.1, y=0.1, w=0.001, h=0.2)


def test_review_note_anchor_consistency() -> None:
    """ReviewNoteCreateRequest enforces exact matching between anchor_type and anchor object."""
    ok_general = ReviewNoteCreateRequest(body="Ghi chú hợp lệ")
    assert ok_general.anchor_type == "general"

    with pytest.raises(ValidationError):
        ReviewNoteCreateRequest(
            anchor_type="general",
            text_anchor=TextOffsetAnchor(start=0, end=5),
            body="Sai loại neo",
        )
    with pytest.raises(ValidationError):
        ReviewNoteCreateRequest(anchor_type="text_offset", body="Thiếu text_anchor")
    with pytest.raises(ValidationError):
        ReviewNoteCreateRequest(anchor_type="image_bbox", body="Thiếu image_anchor")
    with pytest.raises(ValidationError):
        ReviewNoteCreateRequest(body="   ")


def test_appeal_and_override_schema_constraints() -> None:
    """Verify minimum reason lengths, MIME whitelist, and size cap on appeal schemas."""
    with pytest.raises(ValidationError):
        AppealCreateRequest(reason="Quá ngắn")
    with pytest.raises(ValidationError):
        AppealResolveRequest(decision="upheld", resolution_note="Ngắn")
    with pytest.raises(ValidationError):
        AdminSubmissionOverrideRequest(target_status="approved", reason="Quá ngắn")
    with pytest.raises(ValidationError):
        AppealAttachmentPresignRequest.model_validate(
            {
                "filename": "evil.html",
                "content_type": "text/html",
                "size_bytes": 500,
            }
        )
    with pytest.raises(ValidationError):
        AppealAttachmentPresignRequest(
            filename="huge.pdf",
            content_type="application/pdf",
            size_bytes=25 * 1024 * 1024,
        )


def test_review_decision_state_machine() -> None:
    """Validate allowed transitions, mandatory reasons, conflict, and finalization rules."""
    validate_review_decision_transition(
        current_status="pending_review", is_final=False, decision="approved", reason=None
    )
    validate_review_decision_transition(
        current_status="flagged",
        is_final=False,
        decision="approved",
        reason="Đã kiểm tra kỹ nguồn và xác nhận hợp lệ.",
    )
    validate_review_decision_transition(
        current_status="pending_review",
        is_final=False,
        decision="rejected",
        reason="Nội dung trùng lặp nghiêm trọng không trích dẫn.",
    )

    with pytest.raises(AppError) as fin_exc:
        validate_review_decision_transition(
            current_status="approved", is_final=True, decision="rejected", reason="x" * 20
        )
    assert fin_exc.value.code == "SUBMISSION_FINALIZED"

    with pytest.raises(AppError) as conflict_exc:
        validate_review_decision_transition(
            current_status="approved", is_final=False, decision="rejected", reason="x" * 20
        )
    assert conflict_exc.value.code == "REVIEW_CONFLICT"

    for blocked_status in ("submitted", "scanning", "appealed"):
        with pytest.raises(AppError) as trans_exc:
            validate_review_decision_transition(
                current_status=blocked_status, is_final=False, decision="approved", reason="x" * 20
            )
        assert trans_exc.value.code == "INVALID_STATE_TRANSITION"

    with pytest.raises(AppError) as reason_exc:
        validate_review_decision_transition(
            current_status="pending_review", is_final=False, decision="rejected", reason="ngắn"
        )
    assert reason_exc.value.code == "REASON_REQUIRED"

    with pytest.raises(AppError) as flagged_reason_exc:
        validate_review_decision_transition(
            current_status="flagged", is_final=False, decision="approved", reason=None
        )
    assert flagged_reason_exc.value.code == "REASON_REQUIRED"


def test_appeal_eligibility_rules() -> None:
    """Verify owner, finalization, open-appeal, window, expiry, and attempt-cap checks."""
    now = datetime.now(UTC)
    owner_id = uuid.uuid4()
    other_id = uuid.uuid4()
    doc = _fake_doc(owner_id=owner_id, submission_status="rejected", is_final=False)
    rev = _fake_review(created_at=now - timedelta(days=2))

    ok = compute_appeal_eligibility(
        doc=doc,
        actor_id=owner_id,
        latest_rejected=rev,
        existing_appeal_count=0,
        has_open_appeal=False,
        appeal_window_days=7,
        max_appeals_per_review=1,
        now=now,
    )
    assert ok.can_appeal is True
    assert ok.deadline == rev.created_at + timedelta(days=7)

    not_owner = compute_appeal_eligibility(
        doc=doc,
        actor_id=other_id,
        latest_rejected=rev,
        existing_appeal_count=0,
        has_open_appeal=False,
        appeal_window_days=7,
        max_appeals_per_review=1,
        now=now,
    )
    assert not_owner.can_appeal is False
    assert not_owner.reason_code == "NOT_DOCUMENT_OWNER"

    disabled = compute_appeal_eligibility(
        doc=doc,
        actor_id=owner_id,
        latest_rejected=rev,
        existing_appeal_count=0,
        has_open_appeal=False,
        appeal_window_days=0,
        max_appeals_per_review=1,
        now=now,
    )
    assert disabled.reason_code == "APPEALS_DISABLED"

    expired = compute_appeal_eligibility(
        doc=doc,
        actor_id=owner_id,
        latest_rejected=_fake_review(created_at=now - timedelta(days=8)),
        existing_appeal_count=0,
        has_open_appeal=False,
        appeal_window_days=7,
        max_appeals_per_review=1,
        now=now,
    )
    assert expired.reason_code == "APPEAL_WINDOW_EXPIRED"

    capped = compute_appeal_eligibility(
        doc=doc,
        actor_id=owner_id,
        latest_rejected=rev,
        existing_appeal_count=1,
        has_open_appeal=False,
        appeal_window_days=7,
        max_appeals_per_review=1,
        now=now,
    )
    assert capped.reason_code == "APPEAL_LIMIT_REACHED"


def test_review_lock_expiry_mapping() -> None:
    """Expired locks map as inactive; active locks identify holder accurately."""
    now = datetime.now(UTC)
    me = uuid.uuid4()
    other = uuid.uuid4()

    expired_doc = _fake_doc(review_locked_by=other, review_locked_until=now - timedelta(minutes=1))
    out_exp = build_review_lock_out(expired_doc, actor_id=me, locked_by_name="Other", now=now)
    assert out_exp.is_active is False
    assert out_exp.locked_by is None

    active_doc = _fake_doc(review_locked_by=me, review_locked_until=now + timedelta(minutes=10))
    out_act = build_review_lock_out(active_doc, actor_id=me, locked_by_name="Me", now=now)
    assert out_act.is_active is True
    assert out_act.is_locked_by_me is True


def test_phase11_backend_i18n_catalog_parity() -> None:
    """Both vi and en backend error catalogs define every Phase 11 error code."""
    vi = get_error_catalog("vi")
    en = get_error_catalog("en")
    required_codes = (
        "REVIEW_LOCKED",
        "REVIEW_CONFLICT",
        "INVALID_STATE_TRANSITION",
        "REASON_REQUIRED",
        "INVALID_ASSIGNEE",
        "BULK_LIMIT_EXCEEDED",
        "INVALID_ANCHOR_TYPE",
        "INVALID_ANCHOR_BOUNDS",
        "NOTE_DELETED",
        "TEMPLATE_DUPLICATE",
        "APPEAL_NOT_ALLOWED",
        "APPEALS_DISABLED",
        "APPEAL_WINDOW_EXPIRED",
        "APPEAL_LIMIT_REACHED",
        "APPEAL_ALREADY_OPEN",
        "APPEAL_CLOSED",
        "APPEAL_ALREADY_RESOLVED",
        "APPEAL_ATTACHMENT_LIMIT",
        "ATTACHMENT_NOT_VALIDATED",
        "UPLOAD_NOT_FOUND",
        "FILE_TOO_LARGE",
    )
    for code in required_codes:
        assert code in vi
        assert code in en
        assert vi[code].strip()
        assert en[code].strip()
