"""Unit tests for object key validation, filename sanitization, and presigned URL properties."""

import uuid

import pytest
from pydantic import ValidationError

from app.schemas.file import MAX_IMAGE_BYTES, PresignUploadRequest
from app.services.files import sanitize_filename
from app.services.storage import StorageService, validate_object_key
from tests.conftest import CANARY_RUSTFS_SECRET, make_test_settings


def test_validate_object_key_blocks_traversal_and_foreign_prefixes() -> None:
    """validate_object_key permits only strict `users/{uuid}/{...}` keys."""
    uid = uuid.uuid4()
    fid = uuid.uuid4()
    valid = f"users/{uid}/{fid}"
    assert validate_object_key(valid) == valid
    assert validate_object_key(f"users/{uid}/derived/{fid}/ela.png").startswith("users/")

    for bad in (
        "",
        "other/bucket/file.jpg",
        "/users/abc/def",
        f"users/{uid}/../other/{fid}",
        f"users/{uid}\\evil",
        f"users/{uid}/{fid}\x00.jpg",
        "users/onlytwo",
    ):
        with pytest.raises(ValueError):
            validate_object_key(bad)


def test_sanitize_filename_strips_traversal_rtlo_null_control_and_overlong() -> None:
    """Malicious filenames are neutralized without losing valid Vietnamese Unicode."""
    assert sanitize_filename("../../etc/passwd") == "passwd"
    assert sanitize_filename("C:\\Users\\evil\\..\\photo.jpg") == "photo.jpg"
    assert sanitize_filename("invoice_\u202egpj.exe") == "invoice_gpj.exe"
    assert sanitize_filename("null\x00byte\r\n\tfile.pdf") == "nullbytefile.pdf"
    assert sanitize_filename("báo_cáo_tiếng_Việt.docx") == "báo_cáo_tiếng_Việt.docx"
    assert sanitize_filename("   ...  ") == "unnamed"
    assert len(sanitize_filename("a" * 300 + ".jpg")) == 180


def test_presign_upload_request_category_size_limits() -> None:
    """Images are capped at 20 MB while PDF/DOCX allow up to 25 MB."""
    with pytest.raises(ValidationError, match="20 MB"):
        PresignUploadRequest(
            filename="huge.jpg",
            content_type="image/jpeg",
            size_bytes=MAX_IMAGE_BYTES + 1,
        )

    pdf_ok = PresignUploadRequest(
        filename="report.pdf",
        content_type="application/pdf",
        size_bytes=MAX_IMAGE_BYTES + 1024,
    )
    assert pdf_ok.size_bytes == MAX_IMAGE_BYTES + 1024


def test_storage_presigned_urls_use_public_host_and_never_leak_internal_host_or_secret() -> None:
    """Presigned PUT/GET URLs target public /storage/ origin and hide rustfs:9000 & secret."""
    settings = make_test_settings()
    storage = StorageService(settings)
    key = f"users/{uuid.uuid4()}/{uuid.uuid4()}"

    put_res = storage.create_presigned_put(
        object_key=key,
        content_type="image/jpeg",
        content_length=1024,
        expires_in=9999,  # Clamped to settings.presign_put_ttl_seconds (<= 300s)
    )
    assert put_res.url.startswith(f"https://localhost/storage/uploads/{key}?")
    assert "rustfs:9000" not in put_res.url
    assert CANARY_RUSTFS_SECRET not in put_res.url
    assert put_res.headers == {"Content-Type": "image/jpeg", "Content-Length": "1024"}

    get_res = storage.create_presigned_get(
        object_key=key,
        download_filename='ảnh "mẫu".jpg',
        content_type="image/jpeg",
        expires_in=9999,  # Clamped to settings.presign_get_ttl_seconds (<= 120s)
    )
    assert get_res.url.startswith(f"https://localhost/storage/uploads/{key}?")
    assert "response-content-disposition=attachment" in get_res.url.lower()
    assert "rustfs:9000" not in get_res.url
    assert CANARY_RUSTFS_SECRET not in get_res.url

    with pytest.raises(ValueError):
        storage.create_presigned_put(
            object_key=key, content_type="image/jpeg", content_length=100, expires_in=-1
        )
    with pytest.raises(ValueError):
        storage.create_presigned_get(
            object_key=key, download_filename="a.jpg", content_type="image/jpeg", expires_in=-1
        )
    with pytest.raises(ValueError):
        StorageService(make_test_settings(rustfs_public_endpoint="ftp://bad-scheme"))


@pytest.mark.asyncio
async def test_storage_list_keys_rejects_foreign_prefix() -> None:
    """list_keys refuses any prefix outside `users/` or containing `..`."""
    storage = StorageService(make_test_settings())
    with pytest.raises(ValueError):
        await storage.list_keys("other/")
    with pytest.raises(ValueError):
        await storage.list_keys("users/../secrets/")
