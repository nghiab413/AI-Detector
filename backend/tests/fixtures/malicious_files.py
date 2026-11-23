"""Programmatic generators for valid and malicious file fixtures (safe for CI)."""

import io
import struct
import zipfile
import zlib

import pymupdf
from docx import Document
from PIL import Image, PngImagePlugin
from pypdf import PdfWriter


def make_valid_jpeg(*, width: int = 64, height: int = 64) -> bytes:
    """Create a valid RGB JPEG with an EXIF Software tag."""
    img = Image.new("RGB", (width, height), color=(120, 180, 220))
    exif = img.getexif()
    exif[305] = "AIDetector Camera Test"
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=90)
    return buf.getvalue()


def make_valid_png_with_text(*, width: int = 64, height: int = 64) -> bytes:
    """Create a valid RGBA PNG with a PNG text chunk."""
    img = Image.new("RGBA", (width, height), color=(40, 90, 140, 255))
    info = PngImagePlugin.PngInfo()
    info.add_text("parameters", "Prompt: landscape, Steps: 20")
    buf = io.BytesIO()
    img.save(buf, format="PNG", pnginfo=info)
    return buf.getvalue()


def make_valid_webp(*, width: int = 64, height: int = 64) -> bytes:
    """Create a valid WebP image."""
    img = Image.new("RGB", (width, height), color=(90, 140, 60))
    buf = io.BytesIO()
    img.save(buf, format="WEBP", quality=85)
    return buf.getvalue()


def make_valid_pdf(*, page_count: int = 2, embed_image: bool = True) -> bytes:
    """Create a valid PDF with metadata, Vietnamese/emoji/RTL text, and optional embedded image."""
    doc = pymupdf.open()  # type: ignore[no-untyped-call]
    doc.set_metadata(
        {
            "producer": "AIDetector PDF Generator",
            "creator": "Unit Test",
            "author": "Nguyễn Văn A",
            "title": "Báo cáo kiểm thử",
        }
    )
    for idx in range(page_count):
        page = doc.new_page()
        page.insert_text(
            (72, 72),
            f"Trang {idx + 1}: Xin chao Viet Nam! Hello World. (Page {idx + 1})",
            fontsize=12,
        )
        if embed_image and idx == 0:
            rect = pymupdf.Rect(72, 120, 136, 184)  # type: ignore[no-untyped-call]
            page.insert_image(rect, stream=make_valid_jpeg())  # type: ignore[no-untyped-call]
    data = bytes(doc.tobytes())  # type: ignore[no-untyped-call]
    doc.close()  # type: ignore[no-untyped-call]
    return data


def make_valid_docx(*, with_tracked_changes: bool = True, embed_image: bool = True) -> bytes:
    """Create a valid DOCX with Vietnamese/emoji/RTL text, tracked changes, comments, and image."""
    doc = Document()
    doc.core_properties.author = "Nguyễn Thị B"
    doc.core_properties.last_modified_by = "Trần Văn C"
    doc.core_properties.title = "Tài liệu kiểm thử tiếng Việt"
    doc.core_properties.revision = 3
    doc.add_paragraph("Đoạn văn tiếng Việt có dấu đầy đủ: ă â đ ê ô ơ ư 🎯 مرحبا")
    doc.add_paragraph("Second paragraph in English for mixed-language testing.")
    if embed_image:
        doc.add_picture(io.BytesIO(make_valid_jpeg()))

    base_buf = io.BytesIO()
    doc.save(base_buf)
    if not with_tracked_changes:
        return base_buf.getvalue()

    # Inject safe w:ins, w:del, and word/comments.xml to test tracked-changes extraction
    out_buf = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base_buf.getvalue()), "r") as zin,
        zipfile.ZipFile(out_buf, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            content = zin.read(item.filename)
            if item.filename == "word/document.xml":
                xml_str = content.decode("utf-8")
                tracked = (
                    '<w:p><w:ins w:id="1" w:author="Editor"><w:r><w:t>Nội dung thêm mới</w:t>'
                    '</w:r></w:ins><w:del w:id="2" w:author="Editor"><w:r>'
                    "<w:delText>Nội dung đã xóa</w:delText></w:r></w:del></w:p>"
                )
                xml_str = xml_str.replace("</w:body>", f"{tracked}</w:body>")
                content = xml_str.encode("utf-8")
            zout.writestr(item, content)
        zout.writestr(
            "word/comments.xml",
            (
                '<?xml version="1.0" encoding="UTF-8"?>'
                '<w:comments xmlns:w="http://schemas.openxmlformats.org/wordprocessingml/2006/main">'
                '<w:comment w:id="0" w:author="Reviewer"><w:p><w:r>'
                "<w:t>Cần kiểm tra lại nguồn trích dẫn</w:t></w:r></w:p></w:comment>"
                "</w:comments>"
            ).encode(),
        )
    return out_buf.getvalue()


def make_encrypted_pdf() -> bytes:
    """Create a password-protected PDF."""
    writer = PdfWriter()
    writer.add_blank_page(width=200, height=200)
    writer.encrypt("secret-pdf-pass")
    buf = io.BytesIO()
    writer.write(buf)
    return buf.getvalue()


def make_pdf_with_active_token(token: bytes) -> bytes:
    """Create a PDF containing an active exploit token (/JavaScript, /Launch, /EmbeddedFile)."""
    raw = make_valid_pdf(page_count=1, embed_image=False)
    return raw.replace(b"%%EOF", b"% " + token + b"\n%%EOF")


def make_pdf_zip_polyglot() -> bytes:
    """Create a PDF/ZIP polyglot carrying ZIP headers."""
    pdf = make_valid_pdf(page_count=1, embed_image=False)
    zbuf = io.BytesIO()
    with zipfile.ZipFile(zbuf, "w") as zf:
        zf.writestr("evil.txt", b"polyglot")
    return pdf + zbuf.getvalue()


def make_png_pixel_flood_bomb(*, width: int = 10000, height: int = 10000) -> bytes:
    """Craft a tiny valid PNG header claiming 100 MP dimensions (decompression bomb)."""
    ihdr_data = struct.pack(">IIBBBBB", width, height, 8, 2, 0, 0, 0)
    ihdr_crc = zlib.crc32(b"IHDR" + ihdr_data) & 0xFFFFFFFF
    ihdr = struct.pack(">I", len(ihdr_data)) + b"IHDR" + ihdr_data + struct.pack(">I", ihdr_crc)
    idat_payload = zlib.compress(b"\x00" * 1024)
    idat_crc = zlib.crc32(b"IDAT" + idat_payload) & 0xFFFFFFFF
    idat = (
        struct.pack(">I", len(idat_payload)) + b"IDAT" + idat_payload + struct.pack(">I", idat_crc)
    )
    iend_crc = zlib.crc32(b"IEND") & 0xFFFFFFFF
    iend = struct.pack(">I", 0) + b"IEND" + struct.pack(">I", iend_crc)
    return b"\x89PNG\r\n\x1a\n" + ihdr + idat + iend


def make_docx_zip_bomb() -> bytes:
    """Create a DOCX-shaped ZIP whose entry expands with > 100:1 compression ratio."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        zf.writestr("[Content_Types].xml", b"<Types/>")
        zf.writestr("word/document.xml", b"<document/>")
        zf.writestr("word/bomb.txt", b"A" * (2 * 1024 * 1024))
    return buf.getvalue()


def make_docx_too_many_entries(count: int = 505) -> bytes:
    """Create a DOCX-shaped ZIP exceeding MAX_ZIP_ENTRIES."""
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", zipfile.ZIP_STORED) as zf:
        zf.writestr("[Content_Types].xml", b"<Types/>")
        zf.writestr("word/document.xml", b"<document/>")
        for idx in range(count):
            zf.writestr(f"word/extra_{idx}.txt", b"x")
    return buf.getvalue()


def make_docx_with_malicious_entry(entry_name: str, entry_bytes: bytes) -> bytes:
    """Inject an arbitrary entry (traversal, macro, OLE, XXE, XML bomb, external rel) into DOCX."""
    base = make_valid_docx(with_tracked_changes=False, embed_image=False)
    out = io.BytesIO()
    with (
        zipfile.ZipFile(io.BytesIO(base), "r") as zin,
        zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as zout,
    ):
        for item in zin.infolist():
            if item.filename == entry_name:
                continue
            zout.writestr(item, zin.read(item.filename))
        zout.writestr(entry_name, entry_bytes)
    return out.getvalue()
