"""Unit and Hypothesis fuzz tests for Phase 5 file validator and content extractors."""

from pathlib import Path

from hypothesis import given, settings
from hypothesis import strategies as st
from PIL import Image

from app.workers.extractors import extract_docx, extract_image, extract_pdf
from app.workers.validator import validate_file_bytes
from tests.fixtures.malicious_files import (
    make_docx_too_many_entries,
    make_docx_with_malicious_entry,
    make_docx_zip_bomb,
    make_encrypted_pdf,
    make_pdf_with_active_token,
    make_pdf_zip_polyglot,
    make_png_pixel_flood_bomb,
    make_valid_docx,
    make_valid_jpeg,
    make_valid_pdf,
    make_valid_png_with_text,
    make_valid_webp,
)


def test_valid_files_pass_validator_and_extract_accurately(tmp_path: Path) -> None:
    """Valid JPEG, PNG, WebP, PDF, and DOCX pass validation and extract structured DTOs."""
    # JPEG: EXIF captured separately; working copy stripped of EXIF
    jpg_bytes = make_valid_jpeg()
    jpg_res = validate_file_bytes(jpg_bytes, expected_category="image")
    assert jpg_res.valid is True
    assert jpg_res.detected_mime == "image/jpeg"
    jpg_path = tmp_path / "sample.jpg"
    jpg_path.write_bytes(jpg_bytes)
    img_dto = extract_image(jpg_path, work_dir=tmp_path, sha256=jpg_res.sha256)
    assert img_dto.width == 64 and img_dto.height == 64
    assert img_dto.exif_summary.get("Software") == "AIDetector Camera Test"
    with Image.open(tmp_path / "normalized.png") as norm:
        assert len(norm.getexif()) == 0

    # PNG with text chunk + WebP
    png_bytes = make_valid_png_with_text()
    png_res = validate_file_bytes(png_bytes, expected_category="image")
    assert png_res.valid is True and png_res.detected_mime == "image/png"
    png_path = tmp_path / "sample.png"
    png_path.write_bytes(png_bytes)
    png_dto = extract_image(png_path, work_dir=tmp_path, sha256=png_res.sha256)
    assert "Stable" not in png_dto.exif_summary.get("info:parameters", "")
    assert "Steps: 20" in png_dto.exif_summary.get("info:parameters", "")

    webp_res = validate_file_bytes(make_valid_webp(), expected_category="image")
    assert webp_res.valid is True and webp_res.detected_mime == "image/webp"

    # PDF with metadata, fonts, and embedded image
    pdf_bytes = make_valid_pdf(page_count=2, embed_image=True)
    pdf_res = validate_file_bytes(pdf_bytes, expected_category="pdf")
    assert pdf_res.valid is True and pdf_res.detected_mime == "application/pdf"
    pdf_path = tmp_path / "sample.pdf"
    pdf_path.write_bytes(pdf_bytes)
    pdf_dto = extract_pdf(pdf_path, sha256=pdf_res.sha256)
    assert pdf_dto.page_count == 2
    assert "Xin chao Viet Nam" in pdf_dto.pages[0]
    assert pdf_dto.metadata.producer == "AIDetector PDF Generator"
    assert pdf_dto.embedded_image_count >= 1
    assert len(pdf_dto.fonts) >= 1

    # DOCX with Vietnamese diacritics, emoji, RTL, tracked changes, comments, and embedded image
    docx_bytes = make_valid_docx(with_tracked_changes=True, embed_image=True)
    docx_res = validate_file_bytes(docx_bytes, expected_category="docx")
    assert docx_res.valid is True and docx_res.file_category == "docx"
    docx_path = tmp_path / "sample.docx"
    docx_path.write_bytes(docx_bytes)
    docx_dto = extract_docx(docx_path, sha256=docx_res.sha256)
    joined = "\n".join(docx_dto.paragraphs)
    assert "ă â đ ê ô ơ ư 🎯 مرحبا" in joined
    assert docx_dto.properties.author == "Nguyễn Thị B"
    assert docx_dto.properties.revision == 3
    assert "Nội dung thêm mới" in docx_dto.tracked_insertions
    assert "Nội dung đã xóa" in docx_dto.tracked_deletions
    assert "Cần kiểm tra lại nguồn trích dẫn" in docx_dto.comments
    assert docx_dto.embedded_image_count >= 1


def test_spoofed_empty_truncated_and_polyglot_files_rejected() -> None:
    """Empty, spoofed EXE/HTML, truncated, category-mismatched, and polyglot files are rejected."""
    for bad in (
        b"",
        b"tiny",
        b"MZ" + b"\x00" * 200,  # PE/EXE disguised as image
        b"<!DOCTYPE html><html><script>alert(1)</script></html>" + b" " * 100,
        b"GIF89a/*<script>alert(1)</script>*/" + b"\x00" * 100,  # GIF/JS polyglot
        make_valid_jpeg()[:60],  # truncated JPEG
        make_valid_jpeg() + b"<script>alert(1)</script>",  # JPEG/HTML polyglot
        make_pdf_zip_polyglot(),  # PDF/ZIP polyglot
    ):
        res = validate_file_bytes(bad)
        assert res.valid is False
        assert res.reject_reason

    # Category mismatch (valid PDF claiming to be image)
    mismatch = validate_file_bytes(make_valid_pdf(page_count=1), expected_category="image")
    assert mismatch.valid is False


def test_bombs_xxe_macros_traversal_and_active_pdf_rejected() -> None:
    """Decompression bomb, zip bomb, XXE, XML bomb, macros, traversal, and PDF JS are blocked."""
    xxe_xml = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE foo [<!ENTITY xxe SYSTEM "file:///etc/passwd">]>'
        b"<w:document>&xxe;</w:document>"
    )
    billion_laughs_xml = (
        b'<?xml version="1.0"?>'
        b'<!DOCTYPE lolz [<!ENTITY lol "lol">'
        b'<!ENTITY lol2 "&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;&lol;">]>'
        b"<w:document>&lol2;</w:document>"
    )
    external_rels = (
        b'<?xml version="1.0" encoding="UTF-8"?>'
        b'<Relationships xmlns="http://schemas.openxmlformats.org/package/2006/relationships">'
        b'<Relationship Id="rId99" '
        b'Type="http://schemas.openxmlformats.org/officeDocument/2006/'
        b'relationships/attachedTemplate" '
        b'Target="https://evil.example/payload.dotm" TargetMode="External"/>'
        b"</Relationships>"
    )

    malicious_cases = [
        ("pixel_flood_bomb", make_png_pixel_flood_bomb()),
        ("tiny_1x1_png", make_valid_png_with_text(width=1, height=1)),
        ("docx_zip_bomb", make_docx_zip_bomb()),
        ("docx_too_many_entries", make_docx_too_many_entries()),
        ("docx_zip_traversal", make_docx_with_malicious_entry("../evil.txt", b"escape")),
        ("docx_macro_vba", make_docx_with_malicious_entry("word/vbaProject.bin", b"macro")),
        ("docx_ole_embed", make_docx_with_malicious_entry("word/embeddings/ole1.bin", b"ole")),
        ("docx_xxe", make_docx_with_malicious_entry("word/document.xml", xxe_xml)),
        ("docx_xml_bomb", make_docx_with_malicious_entry("word/document.xml", billion_laughs_xml)),
        (
            "docx_ext_rel",
            make_docx_with_malicious_entry("word/_rels/settings.xml.rels", external_rels),
        ),
        ("pdf_encrypted", make_encrypted_pdf()),
        ("pdf_too_many_pages", make_valid_pdf(page_count=105, embed_image=False)),
        ("pdf_javascript", make_pdf_with_active_token(b"/JavaScript")),
        ("pdf_launch", make_pdf_with_active_token(b"/Launch")),
        ("pdf_embedded_file", make_pdf_with_active_token(b"/EmbeddedFile")),
    ]
    for label, payload in malicious_cases:
        res = validate_file_bytes(payload)
        assert res.valid is False, f"Expected malicious fixture '{label}' to be rejected!"
        assert res.reject_reason is not None
        assert "Traceback" not in res.reject_reason


@settings(max_examples=40, deadline=None, database=None)
@given(raw=st.binary(min_size=0, max_size=4096))
def test_fuzz_validator_never_crashes_on_arbitrary_bytes(raw: bytes) -> None:
    """Hypothesis fuzzing verifies validator always returns a structured ValidationResult."""
    res = validate_file_bytes(raw)
    assert isinstance(res.valid, bool)
    assert len(res.sha256) == 64
    if not res.valid:
        assert res.reject_reason is not None
