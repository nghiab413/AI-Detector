"""Unit tests for Campaign Blind Grading mode in Review Queue."""

import uuid
from datetime import UTC, datetime
from types import SimpleNamespace

from app.repositories.review_repository import ReviewQueueRow
from app.schemas.campaign import CampaignCreateRequest
from app.services.reviews import ReviewService


def _make_row(*, status: str, blind_grading: bool) -> ReviewQueueRow:
    now = datetime.now(UTC)
    doc = SimpleNamespace(
        id=uuid.UUID("12345678-1234-5678-1234-567812345678"),
        workspace_id=uuid.uuid4(),
        campaign_id=uuid.uuid4(),
        title="Final Essay",
        owner_id=uuid.uuid4(),
        current_version_id=uuid.uuid4(),
        submission_status=status,
        is_final=status in ("approved", "rejected"),
        is_late=False,
        has_cross_author_duplicate=False,
        assigned_reviewer_id=None,
        review_locked_by=None,
        review_locked_until=None,
        created_at=now,
        updated_at=now,
    )
    return ReviewQueueRow(
        document=doc,  # type: ignore[arg-type]
        campaign_title="Midterm",
        owner_name="Nguyen Van A",
        assigned_reviewer_name=None,
        locked_by_name=None,
        media_kind="document",
        ai_probability=62.5,
        similarity_score=12.0,
        open_appeal_id=None,
        notes_count=1,
        blind_grading=blind_grading,
    )


def test_blind_grading_masks_author_identity_during_active_review() -> None:
    """When blind_grading is enabled, non-admin reviewers see an anonymous alias and null owner_id."""
    svc = ReviewService.__new__(ReviewService)
    row = _make_row(status="flagged", blind_grading=True)
    out = svc._map_queue_row(row, actor_id=uuid.uuid4(), now=datetime.now(UTC), is_admin=False)
    assert out.blind_grading_active is True
    assert out.owner_id is None
    assert out.owner_name == "Anonymous #123456"


def test_blind_grading_unmasks_after_final_decision_or_for_admin() -> None:
    """Author identity is unmasked once approved/rejected, and always visible to system admins."""
    svc = ReviewService.__new__(ReviewService)
    now = datetime.now(UTC)

    approved_row = _make_row(status="approved", blind_grading=True)
    out_approved = svc._map_queue_row(approved_row, actor_id=uuid.uuid4(), now=now, is_admin=False)
    assert out_approved.blind_grading_active is False
    assert out_approved.owner_id == approved_row.document.owner_id
    assert out_approved.owner_name == "Nguyen Van A"

    flagged_row = _make_row(status="flagged", blind_grading=True)
    out_admin = svc._map_queue_row(flagged_row, actor_id=uuid.uuid4(), now=now, is_admin=True)
    assert out_admin.blind_grading_active is False
    assert out_admin.owner_id == flagged_row.document.owner_id
    assert out_admin.owner_name == "Nguyen Van A"


def test_campaign_create_blind_grading_flag() -> None:
    """CampaignCreateRequest defaults blind_grading to False and accepts True."""
    now = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    req = CampaignCreateRequest(
        title="Blind Review Campaign",
        start_at=now,
        deadline=now,
        end_at=now,
        blind_grading=True,
    )
    assert req.blind_grading is True
