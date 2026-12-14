"""Unit tests for AI Disclosure alignment logic and Pydantic schema validation."""

from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.campaign import CampaignCreateRequest
from app.schemas.document import (
    DocumentUploadFileItem,
    DocumentUploadInitRequest,
    DocumentVersionInitRequest,
)
from app.schemas.file import (
    AiDisclosureLevel,
    DisclosureAlignmentStatus,
    PresignUploadRequest,
    UpdateFileDisclosureRequest,
)
from app.services.ai_disclosure import build_disclosure_comparison, evaluate_disclosure_alignment


@pytest.mark.parametrize(
    ("level", "ai_prob", "confidence", "expected"),
    [
        (None, 85.0, 90.0, "not_disclosed"),
        ("none", None, None, "pending_analysis"),
        ("none", 92.0, 30.0, "low_confidence"),
        ("none", 25.0, 80.0, "consistent"),
        ("none", 55.0, 80.0, "mismatch_moderate"),
        ("none", 75.0, 80.0, "mismatch_high"),
        ("grammar_only", 40.0, 80.0, "consistent"),
        ("grammar_only", 70.0, 80.0, "mismatch_moderate"),
        ("grammar_only", 85.0, 80.0, "mismatch_high"),
        ("outline_brainstorm", 90.0, 85.0, "consistent"),
        ("assisted_draft", 95.0, 85.0, "consistent"),
        ("co_authored", 99.0, 95.0, "consistent"),
    ],
)
def test_evaluate_disclosure_alignment_matrix(
    level: AiDisclosureLevel | None,
    ai_prob: float | None,
    confidence: float | None,
    expected: DisclosureAlignmentStatus,
) -> None:
    """Alignment status accurately reflects declaration vs probabilistic estimate."""
    assert (
        evaluate_disclosure_alignment(
            level=level,
            ai_probability=ai_prob,
            confidence=confidence,
        )
        == expected
    )


def test_build_disclosure_comparison_preserves_metadata() -> None:
    """Comparison DTO carries tools, note, timestamp, and computed alignment."""
    now = datetime.now(UTC)
    out = build_disclosure_comparison(
        level="assisted_draft",
        tools="ChatGPT",
        note="Used for section 2 outline and draft.",
        disclosed_at=now,
        ai_probability=82.5,
        confidence=78.0,
    )
    assert out.level == "assisted_draft"
    assert out.tools == "ChatGPT"
    assert out.note == "Used for section 2 outline and draft."
    assert out.disclosed_at == now
    assert out.alignment_status == "consistent"


def test_presign_upload_disclosure_validation() -> None:
    """PresignUploadRequest rejects orphan tools/note and clears tools when level is `none`."""
    with pytest.raises(ValidationError):
        PresignUploadRequest(
            filename="essay.pdf",
            content_type="application/pdf",
            size_bytes=2048,
            ai_disclosure_tools="ChatGPT",
        )

    cleaned = PresignUploadRequest(
        filename="essay.pdf",
        content_type="application/pdf",
        size_bytes=2048,
        ai_disclosure_level="none",
        ai_disclosure_tools="Should be cleared",
        ai_disclosure_note="  Written manually.  ",
    )
    assert cleaned.ai_disclosure_level == "none"
    assert cleaned.ai_disclosure_tools is None
    assert cleaned.ai_disclosure_note == "Written manually."


def test_update_disclosure_rejects_null_bytes() -> None:
    """UpdateFileDisclosureRequest rejects null bytes in tools or note."""
    with pytest.raises(ValidationError):
        UpdateFileDisclosureRequest(
            ai_disclosure_level="assisted_draft",
            ai_disclosure_tools="Chat\x00GPT",
        )


def test_campaign_create_require_ai_disclosure_flag() -> None:
    """CampaignCreateRequest defaults require_ai_disclosure to False and accepts True."""
    now = datetime(2026, 12, 15, 8, 0, tzinfo=UTC)
    default_req = CampaignCreateRequest(
        title="Midterm Essay",
        start_at=now,
        deadline=now,
        end_at=now,
    )
    assert default_req.require_ai_disclosure is False

    enabled_req = CampaignCreateRequest(
        title="Final Thesis",
        start_at=now,
        deadline=now,
        end_at=now,
        require_ai_disclosure=True,
    )
    assert enabled_req.require_ai_disclosure is True


def test_v2_document_upload_disclosure_validation() -> None:
    """DocumentUploadInitRequest and DocumentVersionInitRequest enforce disclosure coherence."""
    file_item = DocumentUploadFileItem(
        filename="thesis.pdf",
        content_type="application/pdf",
        size_bytes=4096,
    )
    with pytest.raises(ValidationError):
        DocumentUploadInitRequest(
            files=[file_item],
            ai_disclosure_note="Orphan note without level",
        )

    batch_ok = DocumentUploadInitRequest(
        files=[file_item],
        ai_disclosure_level="none",
        ai_disclosure_tools="Should be cleared",
        ai_disclosure_note="  Self-authored. ",
    )
    assert batch_ok.ai_disclosure_level == "none"
    assert batch_ok.ai_disclosure_tools is None
    assert batch_ok.ai_disclosure_note == "Self-authored."

    ver_ok = DocumentVersionInitRequest(
        filename="thesis-v2.pdf",
        content_type="application/pdf",
        size_bytes=4096,
        ai_disclosure_level="grammar_only",
        ai_disclosure_tools="Grammarly",
    )
    assert ver_ok.ai_disclosure_level == "grammar_only"
    assert ver_ok.ai_disclosure_tools == "Grammarly"
