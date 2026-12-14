"""Unit tests for Phase 7 sanitizers, hashing, schemas, and storage key safety."""

import io
import typing
import uuid
from pathlib import Path

import pytest
from PIL import Image
from pydantic import ValidationError

from app.core.sanitize import sanitize_display_name, sanitize_filename
from app.repositories.document_repository import _escape_like
from app.schemas.document import (
    ClipboardRequest,
    DocumentSortLiteral,
    DocumentUpdateRequest,
    DocumentUploadInitRequest,
    FolderCreateRequest,
    TagCreateRequest,
)
from app.services.storage import validate_object_key
from app.workers.document_task import compute_image_perceptual_hashes


def test_sanitize_filename_strips_rtlo_traversal_and_control_chars() -> None:
    """Block RTLO (\u202e), bidi controls, path traversal, and empty names."""
    malicious = "../../secret/\u202egpj.\x07exe   report..pdf."
    cleaned = sanitize_filename(malicious)
    assert "\u202e" not in cleaned
    assert "\x07" not in cleaned
    assert ".." not in cleaned
    assert "/" not in cleaned
    assert "\\" not in cleaned
    assert cleaned == "gpj.exe report.pdf"

    assert sanitize_filename("..\\..\\evil\\payload\u2066name.docx") == "payloadname.docx"
    assert sanitize_filename("...   \u202e   ...") == "unnamed"
    assert len(sanitize_filename("a" * 300 + ".pdf", max_len=180)) == 180


def test_sanitize_display_name_preserves_unicode_and_strips_controls() -> None:
    """Vietnamese diacritics stay intact while control/bidi chars are removed."""
    raw = "  Thư\u202e mục   Học\x00 máy  "
    cleaned = sanitize_display_name(raw, max_len=120)
    assert cleaned == "Thư mục Học máy"


def test_compute_image_perceptual_hashes_deterministic_and_invalid_safe(tmp_path: Path) -> None:
    """Identical images produce identical 16-hex hashes; corrupt file returns None pair."""
    img = Image.new("RGB", (64, 64), color=(110, 150, 200))
    for x in range(16, 48):
        img.putpixel((x, 20), (240, 30, 30))
    p1 = tmp_path / "one.png"
    p_dup = tmp_path / "one_copy.png"
    p2 = tmp_path / "two.jpg"
    img.save(p1, format="PNG")
    img.save(p_dup, format="PNG")
    img.save(p2, format="JPEG", quality=92)

    ph1, dh1 = compute_image_perceptual_hashes(p1)
    ph_dup, dh_dup = compute_image_perceptual_hashes(p_dup)
    ph2, dh2 = compute_image_perceptual_hashes(p2)
    assert ph1 is not None and len(ph1) == 16
    assert dh1 is not None and len(dh1) == 16
    assert ph1 == ph_dup
    assert dh1 == dh_dup
    assert ph2 is not None and dh2 is not None
    assert bin(int(ph1, 16) ^ int(ph2, 16)).count("1") <= 8
    assert bin(int(dh1, 16) ^ int(dh2, 16)).count("1") <= 8

    corrupt = tmp_path / "corrupt.jpg"
    corrupt.write_bytes(b"not an image at all")
    assert compute_image_perceptual_hashes(corrupt) == (None, None)


def test_document_schemas_enforce_strict_bounds_and_extra_forbid() -> None:
    """Validate max 20 files, size bounds, null bytes, and unknown fields."""
    with pytest.raises(ValidationError):
        DocumentUploadInitRequest.model_validate(
            {
                "files": [],
            }
        )

    files_21 = [
        {
            "filename": f"file_{idx}.pdf",
            "content_type": "application/pdf",
            "size_bytes": 1024,
        }
        for idx in range(21)
    ]
    with pytest.raises(ValidationError):
        DocumentUploadInitRequest.model_validate({"files": files_21})

    with pytest.raises(ValidationError):
        FolderCreateRequest.model_validate({"name": "Docs\x00Hidden", "extra_field": 1})

    with pytest.raises(ValidationError):
        TagCreateRequest.model_validate({"name": "Flag", "color": "neon_pink"})

    with pytest.raises(ValidationError):
        DocumentUpdateRequest.model_validate({"title": "   "})

    req = ClipboardRequest.model_validate(
        {
            "action": "copy",
            "document_ids": [str(uuid.uuid4())],
            "target_folder_id": None,
        }
    )
    assert req.action == "copy"


def test_validate_object_key_accepts_workspace_and_user_prefixes_only() -> None:
    """Both user/ and workspaces/ keys pass validation while traversal fails."""
    uid = uuid.uuid4()
    ws_id = uuid.uuid4()
    assert validate_object_key(f"users/{uid}/doc.pdf") == f"users/{uid}/doc.pdf"
    ws_key = f"workspaces/{ws_id}/users/{uid}/v1_doc.pdf"
    assert validate_object_key(ws_key) == ws_key

    for bad in ("etc/passwd", "workspaces/../secret.pdf", "public/file.jpg", "users/foo\\bar"):
        with pytest.raises(ValueError):
            validate_object_key(bad)


def test_repository_sort_allowlist_and_like_escape() -> None:
    """Confirm sort literal whitelist & LIKE wildcard escaping."""
    assert set(typing.get_args(DocumentSortLiteral)) == {
        "created_at_desc",
        "created_at_asc",
        "updated_at_desc",
        "title_asc",
        "title_desc",
        "size_desc",
        "size_asc",
    }
    assert _escape_like("100%_test\\x") == "100\\%\\_test\\\\x"
    buf = io.BytesIO(b"hello")
    assert buf.getvalue() == b"hello"
