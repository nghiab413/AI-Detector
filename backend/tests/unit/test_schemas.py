"""Unit tests for Pydantic v2 input/output schemas and extra=forbid guarantees."""

import uuid
from datetime import UTC, datetime

import pytest
from pydantic import ValidationError

from app.schemas.analysis import AnalysisResult, SignalOut
from app.schemas.chat import SendChatMessageRequest
from app.schemas.common import PaginationParams
from app.schemas.file import FileOut, PresignUploadRequest
from app.schemas.user import ChangePasswordRequest, RegisterRequest, UserPublic


def test_register_request_normalizes_email_and_rejects_bad_inputs() -> None:
    """RegisterRequest lowercases email and enforces length, extra=forbid, and no null bytes."""
    valid = RegisterRequest(email="  User.Name@Example.COM ", password="StrongPassword!123")
    assert valid.email == "user.name@example.com"
    assert valid.password == "StrongPassword!123"

    with pytest.raises(ValidationError):
        RegisterRequest(email="not-an-email", password="StrongPassword!123")

    with pytest.raises(ValidationError):
        RegisterRequest(email="user@example.com", password="short")

    with pytest.raises(ValidationError):
        RegisterRequest(email="user@example.com", password="a" * 129)

    with pytest.raises(ValidationError):
        RegisterRequest(email="user@example.com", password="StrongPassword\x00123")

    with pytest.raises(ValidationError):
        RegisterRequest.model_validate(
            {
                "email": "user@example.com",
                "password": "StrongPassword!123",
                "role": "admin",
            }
        )


def test_change_password_request_enforces_strength_and_no_null_bytes() -> None:
    """ChangePasswordRequest validates both password fields and extra=forbid."""
    valid = ChangePasswordRequest(
        current_password="OldStrongPassword!123",
        new_password="NewStrongPassword!456",
    )
    assert valid.new_password == "NewStrongPassword!456"

    with pytest.raises(ValidationError):
        ChangePasswordRequest(
            current_password="OldStrongPassword!123",
            new_password="short",
        )

    with pytest.raises(ValidationError):
        ChangePasswordRequest(
            current_password="OldStrongPassword\x00123",
            new_password="NewStrongPassword!456",
        )

    with pytest.raises(ValidationError):
        ChangePasswordRequest.model_validate(
            {
                "current_password": "OldStrongPassword!123",
                "new_password": "NewStrongPassword!456",
                "role": "admin",
            }
        )


def test_presign_upload_request_enforces_mime_and_size_bounds() -> None:
    """PresignUploadRequest rejects disallowed MIME, 0-byte files, oversized files, extra keys."""
    ok = PresignUploadRequest(filename="photo.jpg", content_type="image/jpeg", size_bytes=4096)
    assert ok.filename == "photo.jpg"

    with pytest.raises(ValidationError):
        PresignUploadRequest.model_validate(
            {"filename": "evil.exe", "content_type": "application/x-msdownload", "size_bytes": 1000}
        )

    with pytest.raises(ValidationError):
        PresignUploadRequest(filename="empty.jpg", content_type="image/jpeg", size_bytes=0)

    with pytest.raises(ValidationError):
        PresignUploadRequest(
            filename="huge.pdf", content_type="application/pdf", size_bytes=30_000_000
        )

    with pytest.raises(ValidationError):
        PresignUploadRequest.model_validate(
            {
                "filename": "a.jpg",
                "content_type": "image/jpeg",
                "size_bytes": 1024,
                "owner_id": str(uuid.uuid4()),
            }
        )


def test_chat_and_pagination_and_analysis_schemas_enforce_bounds() -> None:
    """Chat messages, pagination, and analysis scores enforce strict bounds."""
    with pytest.raises(ValidationError):
        SendChatMessageRequest(content="")

    with pytest.raises(ValidationError):
        SendChatMessageRequest(content="x" * 2001)

    with pytest.raises(ValidationError):
        SendChatMessageRequest(content="hello\x00world")

    with pytest.raises(ValidationError):
        PaginationParams(limit=0, offset=0)

    with pytest.raises(ValidationError):
        PaginationParams(limit=101, offset=0)

    with pytest.raises(ValidationError):
        SignalOut(
            signal_name="img_ela",
            display_name="ELA",
            target_axis="ai",
            value=1.5,
            weight=0.2,
            effective_weight=0.2,
            status="ok",
            evidence="invalid value",
        )

    with pytest.raises(ValidationError):
        SignalOut.model_validate(
            {
                "signal_name": "img_copy_move",
                "display_name": "Removed",
                "target_axis": "manipulation",
                "value": 0.5,
                "weight": 0.2,
                "effective_weight": 0.2,
                "status": "ok",
                "evidence": "disallowed axis in v2",
            }
        )

    result = AnalysisResult(
        id=uuid.uuid4(),
        file_id=uuid.uuid4(),
        status="done",
        progress=100,
        algorithm_version="2.0",
        ai_probability=75.0,
        confidence=68.0,
        verdict_level="high",
        disclaimer="Chỉ là ước lượng xác suất.",
        created_at=datetime.now(UTC),
    )
    assert result.verdict_level == "high"
    assert "manipulation_probability" not in AnalysisResult.model_fields


def test_public_output_schemas_exclude_internal_secrets_and_keys() -> None:
    """Public response schemas never accept or expose password_hash or internal object_key."""
    assert "password_hash" not in UserPublic.model_fields
    assert "object_key" not in FileOut.model_fields

    with pytest.raises(ValidationError):
        UserPublic.model_validate(
            {
                "id": uuid.uuid4(),
                "email": "user@example.com",
                "role": "user",
                "created_at": datetime.now(UTC),
                "password_hash": "$argon2id$leaked",
            }
        )
