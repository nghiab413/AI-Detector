"""Unit tests for Phase 5 workspace helpers, schemas, cover sanitizer, and emails."""

import io
import uuid
from collections.abc import AsyncIterator
from typing import cast

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from pydantic import ValidationError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.schemas.workspace import (
    AcceptInviteRequest,
    CoverCompleteRequest,
    CoverInitRequest,
    UpdateMemberRoleRequest,
    WorkspaceCreateRequest,
    WorkspaceInviteCreateRequest,
    WorkspaceUpdateRequest,
    normalize_invite_code,
    normalize_slug,
)
from app.services.auth_emails import (
    build_workspace_invite_email,
    build_workspace_joined_email,
)
from app.services.image_sanitizer import sanitize_image_bytes
from app.services.mailer import MailerService
from app.services.storage import ObjectHead, StorageService
from app.services.workspaces import fold_slug_from_name, generate_invite_code
from app.workers.avatar_task import MAX_COVER_DIM, process_workspace_cover_image
from tests.conftest import make_test_settings
from tests.fixtures.malicious_files import (
    make_png_pixel_flood_bomb,
    make_valid_jpeg,
    make_valid_webp,
)


def _cover_jpeg_with_gps(width: int = 2000, height: int = 1000) -> bytes:
    img = Image.new("RGB", (width, height), color=(18, 92, 168))
    exif = img.getexif()
    exif[271] = "CoverCamVendor"
    exif[272] = "CoverGPS-2026"
    exif[0x8825] = {1: "N", 2: (IFDRational(10, 1), IFDRational(45, 1), IFDRational(0, 1))}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=88)
    return buf.getvalue()


def test_fold_slug_from_name_handles_vietnamese_reserved_and_short() -> None:
    """Vietnamese text folds deterministically and avoids reserved/too-short slugs."""
    assert fold_slug_from_name("Lớp An toàn Thông tin 2026") == "lop-an-toan-thong-tin-2026"
    assert (
        fold_slug_from_name("Đoàn Kiểm định Kỹ thuật ĐH Bách Khoa")
        == "doan-kiem-dinh-ky-thuat-dh-bach-khoa"
    )
    reserved_folded = fold_slug_from_name("Admin")
    assert reserved_folded.startswith("ws-")
    assert reserved_folded != "admin"
    short_folded = fold_slug_from_name("A!")
    assert len(short_folded) >= 3
    long_folded = fold_slug_from_name("Khoa Công nghệ Thông tin " * 8)
    assert 3 <= len(long_folded) <= 80
    assert "--" not in long_folded


def test_normalize_slug_and_invite_code_validation() -> None:
    """Explicit slugs and invite codes enforce safe formats and normalization."""
    assert normalize_slug("  Lop-ATTT-2026 ") == "lop-attt-2026"
    for bad_slug in ("ab", "admin", "workspaces", "a--b", "bad_slug", "bad\x00slug"):
        with pytest.raises(ValueError):
            normalize_slug(bad_slug)

    raw_code, formatted, hint = generate_invite_code()
    assert len(raw_code) == 10
    assert formatted == f"{raw_code[:5]}-{raw_code[5:]}"
    assert hint == f"{raw_code[:4]}-••••"
    assert not any(ambiguous in raw_code for ambiguous in ("0", "O", "1", "I"))
    assert normalize_invite_code(f" {formatted.lower()} ") == raw_code
    for bad_code in ("123", "ABC!@#", "ABCD\x0012"):
        with pytest.raises(ValueError):
            normalize_invite_code(bad_code)


def test_workspace_schemas_forbid_extra_and_validate_boundaries() -> None:
    """Pydantic v2 DTOs forbid unknown fields, invalid timezones, and invalid invites."""
    with pytest.raises(ValidationError):
        WorkspaceCreateRequest.model_validate(
            {
                "name": "Nhóm Demo",
                "timezone": "Mars/Phobos",
            }
        )

    with pytest.raises(ValidationError):
        WorkspaceCreateRequest.model_validate(
            {
                "name": "Nhóm Demo",
                "extra_field": "unexpected",
            }
        )

    with pytest.raises(ValidationError):
        WorkspaceUpdateRequest.model_validate({"retention_days": 5})

    with pytest.raises(ValidationError):
        WorkspaceInviteCreateRequest.model_validate({"invite_type": "email", "role": "author"})

    email_invite = WorkspaceInviteCreateRequest.model_validate(
        {
            "invite_type": "email",
            "target_email": "  SinhVien@Example.COM ",
            "role": "author",
            "max_uses": 50,
        }
    )
    assert email_invite.target_email == "sinhvien@example.com"
    assert email_invite.max_uses == 1

    with pytest.raises(ValidationError):
        AcceptInviteRequest.model_validate({})

    with pytest.raises(ValidationError):
        AcceptInviteRequest.model_validate({"token": "t" * 24, "code": "ABCDEFGH"})

    with pytest.raises(ValidationError):
        CoverInitRequest.model_validate({"content_type": "image/svg+xml", "size_bytes": 1024})

    with pytest.raises(ValidationError):
        CoverCompleteRequest.model_validate({"object_key": "short"})

    with pytest.raises(ValidationError):
        UpdateMemberRoleRequest.model_validate({"role": "owner"})


def test_workspace_emails_escape_html_and_strip_crlf_in_both_locales() -> None:
    """Invite & joined emails strip CRLF from subjects and HTML-escape workspace names."""
    malicious_name = "Lớp <script>alert('xss')</script>\r\nBcc: evil@attacker.test"
    raw_token = "tok_test_workspace_invite_value_only"
    invite_vi = build_workspace_invite_email(
        to_email="student@example.com",
        workspace_name=malicious_name,
        inviter_name="GV <img src=x onerror=alert(1)>",
        role="author",
        raw_token=raw_token,
        public_origin="https://localhost:8443",
        locale="vi",
        ttl_days=7,
    )
    assert "\r" not in invite_vi.subject
    assert "\n" not in invite_vi.subject
    assert "/workspaces/accept-invite?token=" in str(invite_vi.context["action_url"])

    mailer = MailerService(make_test_settings())
    rendered = mailer.render(
        to_email=invite_vi.to_email,
        subject=invite_vi.subject,
        template_name=invite_vi.template_name,
        context=invite_vi.context,
        text_fallback=invite_vi.text_fallback,
        locale=invite_vi.locale,
    )
    assert "<script>" not in rendered.html_body
    assert "<img" not in rendered.html_body
    assert "&lt;script&gt;" in rendered.html_body

    joined_en = build_workspace_joined_email(
        to_email="student@example.com",
        workspace_name="Research <b>Team</b>\nX-Injected: 1",
        workspace_id="11111111-1111-4111-8111-111111111111",
        role="reviewer",
        public_origin="https://localhost:8443",
        locale="en",
    )
    assert "\r" not in joined_en.subject
    assert "\n" not in joined_en.subject
    rendered_en = mailer.render(
        to_email=joined_en.to_email,
        subject=joined_en.subject,
        template_name=joined_en.template_name,
        context=joined_en.context,
        text_fallback=joined_en.text_fallback,
        locale=joined_en.locale,
    )
    assert "<b>Team</b>" not in rendered_en.html_body
    assert "&lt;b&gt;Team&lt;/b&gt;" in rendered_en.html_body
    assert "11111111-1111-4111-8111-111111111111" in str(joined_en.context["action_url"])


def test_cover_sanitize_image_bytes_strips_gps_and_resizes_to_1600_webp() -> None:
    """Workspace cover image sanitizer enforces 1600px max dim and removes EXIF/GPS."""
    raw = _cover_jpeg_with_gps(2000, 1000)
    cleaned = sanitize_image_bytes(raw, max_bytes=2_097_152, max_dim=MAX_COVER_DIM)
    assert b"CoverCamVendor" not in cleaned
    assert b"CoverGPS-2026" not in cleaned
    with Image.open(io.BytesIO(cleaned)) as out:
        assert (out.format or "").upper() == "WEBP"
        assert out.size == (1600, 800)
        assert len(out.getexif()) == 0
        assert "exif" not in out.info

    # Also verifies WebP and rejects pixel flood bombs.
    assert sanitize_image_bytes(
        make_valid_webp(width=300, height=150), max_bytes=2_097_152, max_dim=1600
    )
    with pytest.raises(ValueError, match="pixel_limit_exceeded"):
        sanitize_image_bytes(
            make_png_pixel_flood_bomb(width=10000, height=10000),
            max_bytes=2_097_152,
            max_dim=MAX_COVER_DIM,
        )


class _DummyCoverStorage(StorageService):
    def __init__(self, payload: bytes = b"") -> None:
        self._payload = payload
        self.deleted: list[str] = []
        self.uploaded: dict[str, bytes] = {}

    async def get_object_stream(
        self, object_key: str, *, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        del object_key, chunk_size
        yield self._payload

    async def put_bytes(self, *, object_key: str, data: bytes, content_type: str) -> None:
        del content_type
        self.uploaded[object_key] = data

    async def head_object(self, object_key: str) -> ObjectHead | None:
        del object_key
        return None

    async def delete_object(self, object_key: str) -> None:
        self.deleted.append(object_key)


@pytest.mark.asyncio
async def test_process_workspace_cover_rejects_cross_workspace_and_invalid_payloads() -> None:
    """Cover worker rejects cross-workspace keys and cleans up corrupt raw objects."""
    ws_id = uuid.uuid4()
    other_ws = uuid.uuid4()
    actor_id = uuid.uuid4()
    settings = make_test_settings(app_role="worker", jwt_secret=None)

    class _UnusedSessionFactory:
        def __call__(self) -> AsyncSession:
            raise AssertionError("DB should not be touched for rejected inputs")

    factory = cast(async_sessionmaker[AsyncSession], _UnusedSessionFactory())
    storage = _DummyCoverStorage(payload=b"not-a-valid-image-payload")

    bad_prefix = await process_workspace_cover_image(
        workspace_id=ws_id,
        actor_user_id=actor_id,
        raw_object_key=f"workspaces/{other_ws}/cover/raw/evil.jpg",
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert bad_prefix == "rejected"

    bad_payload = await process_workspace_cover_image(
        workspace_id=ws_id,
        actor_user_id=actor_id,
        raw_object_key=f"workspaces/{ws_id}/cover/raw/corrupt.jpg",
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert bad_payload == "rejected"
    assert f"workspaces/{ws_id}/cover/raw/corrupt.jpg" in storage.deleted
    assert not storage.uploaded

    # Confirm valid JPEG helper runs cleanly too
    valid_cleaned = sanitize_image_bytes(
        make_valid_jpeg(width=640, height=320), max_bytes=2_097_152, max_dim=1600
    )
    assert len(valid_cleaned) > 0
