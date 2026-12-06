"""Unit tests for Phase 3 avatar sanitizer worker, profile schemas, and security email builders."""

import io
import uuid
from collections.abc import AsyncIterator

import pytest
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from pydantic import ValidationError

from app.schemas.profile import (
    AvatarCompleteRequest,
    AvatarInitRequest,
    ChangePasswordRequest,
    UpdateProfileRequest,
)
from app.services.auth_emails import (
    approx_region,
    build_new_device_login_email,
    build_password_changed_email,
    build_password_reset_email,
    build_verification_email,
    sanitize_user_agent,
    summarize_device,
)
from app.services.storage import ObjectHead, StorageService
from app.workers.avatar_task import MAX_AVATAR_DIM, process_avatar_image, sanitize_avatar_bytes
from tests.conftest import make_test_settings
from tests.fixtures.malicious_files import (
    make_png_pixel_flood_bomb,
    make_valid_jpeg,
    make_valid_png_with_text,
    make_valid_webp,
)


def _jpeg_with_gps_and_icc() -> bytes:
    img = Image.new("RGB", (1024, 600), color=(30, 120, 210))
    exif = img.getexif()
    exif[271] = "SecretPhoneMaker"
    exif[272] = "GPS-Camera-9000"
    exif[305] = "AIDetector Camera Test"
    exif[0x8825] = {1: "N", 2: (IFDRational(10, 1), IFDRational(46, 1), IFDRational(0, 1))}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


def test_sanitize_avatar_bytes_strips_exif_gps_and_resizes_to_webp() -> None:
    """Valid JPEG with EXIF/GPS & oversized dims becomes clean <=512x512 WebP with zero EXIF."""
    raw = _jpeg_with_gps_and_icc()
    assert b"SecretPhoneMaker" in raw or b"AIDetector Camera Test" in raw

    cleaned = sanitize_avatar_bytes(raw)

    assert b"SecretPhoneMaker" not in cleaned
    assert b"GPS-Camera-9000" not in cleaned
    assert b"AIDetector Camera Test" not in cleaned

    with Image.open(io.BytesIO(cleaned)) as out_img:
        assert (out_img.format or "").upper() == "WEBP"
        assert out_img.width <= MAX_AVATAR_DIM
        assert out_img.height <= MAX_AVATAR_DIM
        assert out_img.width == 512
        assert out_img.height == 300
        assert len(out_img.getexif()) == 0
        assert "exif" not in out_img.info
        assert "icc_profile" not in out_img.info
        assert "xmp" not in out_img.info


def test_sanitize_avatar_bytes_preserves_png_alpha_and_strips_text_chunks() -> None:
    """Valid RGBA PNG strips metadata text chunks while preserving alpha transparency in WebP."""
    raw = make_valid_png_with_text(width=900, height=900)
    assert b"parameters" in raw

    cleaned = sanitize_avatar_bytes(raw)
    assert b"parameters" not in cleaned
    assert b"Landscape" not in cleaned
    with Image.open(io.BytesIO(cleaned)) as out_img:
        assert (out_img.format or "").upper() == "WEBP"
        assert out_img.size == (512, 512)
        assert out_img.mode in ("RGBA", "RGB")
        assert len(out_img.getexif()) == 0


def test_sanitize_avatar_bytes_accepts_webp() -> None:
    """Valid WebP passes validation and re-encodes safely."""
    raw = make_valid_webp(width=128, height=128)
    cleaned = sanitize_avatar_bytes(raw)
    with Image.open(io.BytesIO(cleaned)) as out_img:
        assert (out_img.format or "").upper() == "WEBP"
        assert out_img.size == (128, 128)


@pytest.mark.parametrize(
    ("payload", "expected_reason"),
    [
        (b"tiny", "invalid_size"),
        (
            b'<svg xmlns="http://www.w3.org/2000/svg"><script>alert(1)</script></svg>',
            "unsupported_magic_bytes",
        ),
        (b"<!DOCTYPE html><html><script>alert(1)</script></html>", "unsupported_magic_bytes"),
        (b"%PDF-1.7 fake image upload", "unsupported_magic_bytes"),
        (make_valid_jpeg() + b"<!-- <script>alert(1)</script> -->", "polyglot_or_script_payload"),
        (make_valid_jpeg() + b"\n<svg onload=alert(1)>", "polyglot_or_script_payload"),
        (make_valid_jpeg() + b"\n%PDF-1.4\n", "polyglot_or_script_payload"),
        (make_valid_jpeg() + b"PK\x03\x04evil.zip", "polyglot_or_script_payload"),
        (b"\xff\xd8\xff\xe0" + b"\x00" * 64, "corrupted_image"),
        (make_png_pixel_flood_bomb(width=10000, height=10000), "pixel_limit_exceeded"),
    ],
)
def test_sanitize_avatar_bytes_rejects_malicious_inputs(
    payload: bytes, expected_reason: str
) -> None:
    """SVG, HTML, fake extensions, polyglots, corrupt images, and pixel bombs are rejected."""
    with pytest.raises(ValueError, match=expected_reason):
        sanitize_avatar_bytes(payload)


def test_sanitize_avatar_bytes_rejects_oversized_payload() -> None:
    """Avatar exceeding configured 2 MB cap fails before image decode."""
    too_large = b"\xff\xd8\xff\xe0" + b"A" * (2 * 1024 * 1024)
    with pytest.raises(ValueError, match="invalid_size"):
        sanitize_avatar_bytes(too_large, max_bytes=2 * 1024 * 1024)


class _DummyStorage(StorageService):
    def __init__(self, payload: bytes = b"") -> None:
        self._payload = payload
        self.deleted: list[str] = []

    async def get_object_stream(
        self, object_key: str, *, chunk_size: int = 65536
    ) -> AsyncIterator[bytes]:
        del object_key, chunk_size
        yield self._payload

    async def head_object(self, object_key: str) -> ObjectHead | None:
        del object_key
        return None

    async def delete_object(self, object_key: str) -> None:
        self.deleted.append(object_key)


@pytest.mark.asyncio
async def test_process_avatar_image_rejects_cross_user_or_traversal_key() -> None:
    """Worker rejects avatar keys outside `users/{user_id}/avatar/raw/` before streaming."""
    from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

    uid = uuid.uuid4()
    other_uid = uuid.uuid4()
    settings = make_test_settings(app_role="worker", jwt_secret=None)
    storage = _DummyStorage()

    class _NoopSession:
        async def __aenter__(self) -> "_NoopSession":
            return self

        async def __aexit__(self, *args: object) -> None:
            return None

        def add(self, obj: object) -> None:
            del obj

        async def commit(self) -> None:
            return None

    class _NoopFactory:
        def __call__(self) -> _NoopSession:
            return _NoopSession()

    factory: async_sessionmaker[AsyncSession] = _NoopFactory()  # type: ignore[assignment]

    res_other = await process_avatar_image(
        user_id=uid,
        raw_object_key=f"users/{other_uid}/avatar/raw/abc",
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    res_traversal = await process_avatar_image(
        user_id=uid,
        raw_object_key=f"users/{uid}/avatar/raw/../../secret",
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert res_other == "rejected"
    assert res_traversal == "rejected"


def test_profile_schemas_validation_and_sanitization() -> None:
    """Profile, password, and avatar schemas enforce strict rules and IANA timezones."""
    req = UpdateProfileRequest(
        display_name="  TS. Nguyễn Văn A\t ",
        bio="Nghiên cứu <b>AI</b>\x07",
        timezone="Asia/Ho_Chi_Minh",
        locale="vi",
        week_start="monday",
    )
    assert req.display_name == "TS. Nguyễn Văn A"
    assert "\x07" not in (req.bio or "")

    with pytest.raises(ValidationError):
        UpdateProfileRequest(timezone="Mars/Olympus_Mons")

    with pytest.raises(ValidationError):
        UpdateProfileRequest(display_name="bad\x00name")

    with pytest.raises(ValidationError):
        UpdateProfileRequest.model_validate({"week_start": "friday"})

    with pytest.raises(ValidationError):
        ChangePasswordRequest(current_password="OldPass123456!", new_password="password123456")

    with pytest.raises(ValidationError):
        AvatarInitRequest.model_validate({"content_type": "image/svg+xml", "size_bytes": 512})

    with pytest.raises(ValidationError):
        AvatarInitRequest(content_type="image/jpeg", size_bytes=3_000_000)

    with pytest.raises(ValidationError):
        AvatarCompleteRequest(object_key="other/path/file.jpg")


def test_auth_emails_privacy_ip_masking_and_localization() -> None:
    """Email helpers summarize device/region safely without leaking raw IP or XSS HTML."""
    assert approx_region("203.113.140.55") == "Public Internet"
    assert approx_region("192.168.1.10") == "Private / Local Network"
    assert approx_region(None) is None

    ua = "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 Chrome/131.0.0.0\r\nEvil: 1"
    cleaned_ua = sanitize_user_agent(ua)
    assert cleaned_ua is not None and "\r" not in cleaned_ua and "\n" not in cleaned_ua
    assert summarize_device(ua) == "Chrome on Windows"

    ver_vi = build_verification_email(
        to_email="user@example.com",
        raw_token="raw_secret_token",
        public_origin="https://localhost",
        locale="vi",
        ttl_hours=24,
    )
    assert "/verify-email?token=raw_secret_token" in str(ver_vi.context["action_url"])

    reset_en = build_password_reset_email(
        to_email="user@example.com",
        raw_token="reset_tok_123",
        public_origin="https://localhost",
        locale="en",
        ttl_minutes=15,
    )
    assert "/reset-password?token=reset_tok_123" in str(reset_en.context["action_url"])
    assert reset_en.context["ttl_minutes"] == 15

    pw_changed = build_password_changed_email(
        to_email="user@example.com",
        public_origin="https://localhost",
        locale="vi",
    )
    assert "/settings" in str(pw_changed.context["action_url"])

    alert = build_new_device_login_email(
        to_email="user@example.com",
        device_summary="Firefox on Linux",
        region_approx="Public Internet",
        public_origin="https://localhost",
        locale="en",
    )
    assert "Firefox" in str(alert.context["body"])
    assert "203.113.140.55" not in str(alert.context["body"])
