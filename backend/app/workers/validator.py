"""Strict binary, magic-bytes, structural, and anti-exploit file validator (worker-only)."""

import hashlib
import io
import re
import zipfile
from pathlib import Path, PurePosixPath

import defusedxml.ElementTree as DefusedET
import magic
from defusedxml import DefusedXmlException
from PIL import Image, ImageFile, UnidentifiedImageError
from pypdf import PdfReader
from pypdf.errors import PdfReadError

from app.schemas.extraction import ValidationResult
from app.schemas.file import MAX_DOC_BYTES, MAX_IMAGE_BYTES, FileCategory

Image.MAX_IMAGE_PIXELS = 25_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = False

MIN_FILE_BYTES = 16
MIN_IMAGE_DIM = 32
MAX_IMAGE_PIXELS = 25_000_000
MAX_PDF_PAGES = 100
MAX_ZIP_ENTRIES = 500
MAX_ZIP_UNCOMPRESSED_BYTES = 50 * 1024 * 1024
MAX_ZIP_COMPRESSION_RATIO = 100.0
MAX_XML_ENTRY_BYTES = 10 * 1024 * 1024

_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_IMAGE_MIMES: dict[str, str] = {
    "image/jpeg": "JPEG",
    "image/png": "PNG",
    "image/webp": "WEBP",
}
_POLYGLOT_IMAGE_PATTERNS = (
    re.compile(rb"(?i)<script[\s>]"),
    re.compile(rb"(?i)<!doctype\s+html"),
    re.compile(rb"(?i)<html[\s>]"),
    re.compile(rb"PK\x03\x04"),
    re.compile(rb"%PDF-"),
)
_DANGEROUS_PDF_TOKENS = (
    re.compile(rb"/JavaScript\b"),
    re.compile(rb"/JS\b"),
    re.compile(rb"/Launch\b"),
    re.compile(rb"/EmbeddedFile\b"),
    re.compile(rb"/EmbeddedFiles\b"),
    re.compile(rb"/RichMedia\b"),
    re.compile(rb"/XFA\b"),
)
_BLOCKED_DOCX_EXTERNAL_TYPES = (
    "attachedtemplate",
    "externallink",
    "oleobject",
    "image",
    "frame",
    "subdocument",
)


def _reject(sha256: str, size_bytes: int, reason: str) -> ValidationResult:
    return ValidationResult(valid=False, sha256=sha256, size_bytes=size_bytes, reject_reason=reason)


def _detect_magic_mime(data: bytes) -> tuple[str | None, FileCategory | None]:
    """Identify true MIME type strictly from binary header bytes, ignoring filenames."""
    head = data[:65536]
    detected = str(magic.from_buffer(head, mime=True)).lower()

    if data.startswith(b"\xff\xd8\xff") and detected == "image/jpeg":
        return "image/jpeg", "image"
    if data.startswith(b"\x89PNG\r\n\x1a\n") and detected == "image/png":
        return "image/png", "image"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP" and detected == "image/webp":
        return "image/webp", "image"
    if data.startswith(b"%PDF-") and detected == "application/pdf":
        return "application/pdf", "pdf"
    if data.startswith(b"PK\x03\x04") and detected in (
        _DOCX_MIME,
        "application/zip",
        "application/octet-stream",
    ):
        return _DOCX_MIME, "docx"
    return None, None


def _validate_image(data: bytes, expected_mime: str, sha256: str) -> ValidationResult:
    """Validate JPEG/PNG/WebP against polyglots, decompression bombs, and truncation."""
    size = len(data)
    if size > MAX_IMAGE_BYTES:
        return _reject(sha256, size, "Kích thước ảnh vượt quá giới hạn 20 MB.")

    for pattern in _POLYGLOT_IMAGE_PATTERNS:
        if pattern.search(data):
            return _reject(sha256, size, "Phát hiện cấu trúc tệp đa định dạng không an toàn.")

    expected_format = _IMAGE_MIMES[expected_mime]
    try:
        with Image.open(io.BytesIO(data)) as img:
            if (img.format or "").upper() != expected_format:
                return _reject(sha256, size, "Định dạng ảnh thực tế không hợp lệ.")
            width, height = img.size
            if width < MIN_IMAGE_DIM or height < MIN_IMAGE_DIM:
                return _reject(sha256, size, "Kích thước ảnh nhỏ hơn mức tối thiểu 32x32 pixel.")
            if width * height > MAX_IMAGE_PIXELS:
                return _reject(sha256, size, "Độ phân giải ảnh vượt quá giới hạn cho phép.")
            img.load()
    except (Image.DecompressionBombError, Image.DecompressionBombWarning):
        return _reject(
            sha256, size, "Ảnh vượt quá giới hạn pixel an toàn (nghi decompression bomb)."
        )
    except (UnidentifiedImageError, OSError, ValueError, SyntaxError):
        return _reject(sha256, size, "Tệp ảnh bị hỏng, cắt cụt hoặc không thể giải mã an toàn.")

    return ValidationResult(
        valid=True,
        detected_mime=expected_mime,
        file_category="image",
        sha256=sha256,
        size_bytes=size,
    )


def _check_zip_entry_safety(info: zipfile.ZipInfo) -> str | None:
    """Validate a single ZIP entry name and declared compression ratio."""
    name = info.filename
    if not name or "\x00" in name or "\\" in name or name.startswith("/"):
        return "Tệp tài liệu chứa đường dẫn nội bộ không hợp lệ."
    if ":" in name.split("/", maxsplit=1)[0]:
        return "Tệp tài liệu chứa đường dẫn nội bộ không hợp lệ."
    if any(part == ".." for part in PurePosixPath(name).parts):
        return "Tệp tài liệu chứa đường dẫn vượt cấp không an toàn."

    lowered = name.lower()
    if "vbaproject.bin" in lowered or "/vba" in lowered or lowered.endswith(".bin"):
        if "embeddings/" in lowered or "vba" in lowered or "activex" in lowered:
            return "Tài liệu chứa macro hoặc đối tượng nhúng (OLE/ActiveX) bị cấm."
    if lowered.startswith("word/embeddings/") or lowered.startswith("word/activex/"):
        return "Tài liệu chứa đối tượng nhúng hoặc ActiveX không được phép."
    if info.file_size > MAX_ZIP_UNCOMPRESSED_BYTES:
        return "Tài liệu có kích thước giải nén vượt giới hạn an toàn."
    if info.compress_size > 0 and (info.file_size / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO:
        return "Tài liệu có tỉ lệ nén bất thường (nghi zip bomb)."
    return None


def _validate_xml_bytes(raw_xml: bytes, *, is_rels: bool) -> str | None:
    """Parse XML with defusedxml to block XXE/Billion Laughs and dangerous external rels."""
    if len(raw_xml) > MAX_XML_ENTRY_BYTES:
        return "Thành phần XML trong tài liệu quá lớn."
    try:
        root = DefusedET.fromstring(
            raw_xml, forbid_dtd=True, forbid_entities=True, forbid_external=True
        )
    except (DefusedXmlException, Exception):
        return "Tài liệu chứa cấu trúc XML không an toàn hoặc bị hỏng."

    if is_rels:
        for elem in root.iter():
            target_mode = (elem.attrib.get("TargetMode") or "").lower()
            rel_type = (elem.attrib.get("Type") or "").lower()
            if target_mode == "external" and any(
                blocked in rel_type for blocked in _BLOCKED_DOCX_EXTERNAL_TYPES
            ):
                return "Tài liệu chứa liên kết tài nguyên ngoài không an toàn."
    return None


def _read_bounded_entry(zf: zipfile.ZipFile, info: zipfile.ZipInfo, remaining: int) -> bytes | None:
    """Stream a ZIP entry while strictly enforcing uncompressed byte budget."""
    chunks: list[bytes] = []
    total = 0
    with zf.open(info, "r") as handle:
        while True:
            chunk = handle.read(65536)
            if not chunk:
                break
            total += len(chunk)
            if total > remaining:
                return None
            chunks.append(chunk)
    return b"".join(chunks)


def _validate_docx(data: bytes, sha256: str) -> ValidationResult:
    """Validate DOCX ZIP structure, XML safety (defusedxml), macros, and compression ratios."""
    size = len(data)
    if size > MAX_DOC_BYTES:
        return _reject(sha256, size, "Kích thước tài liệu vượt quá giới hạn 25 MB.")

    try:
        with zipfile.ZipFile(io.BytesIO(data), "r") as zf:
            infos = zf.infolist()
            if not infos or len(infos) > MAX_ZIP_ENTRIES:
                return _reject(sha256, size, "Số lượng thành phần trong tệp DOCX vượt giới hạn.")

            names = {info.filename for info in infos}
            if "[Content_Types].xml" not in names or "word/document.xml" not in names:
                return _reject(sha256, size, "Tệp không phải tài liệu DOCX hợp lệ.")

            total_uncompressed = 0
            for info in infos:
                entry_err = _check_zip_entry_safety(info)
                if entry_err is not None:
                    return _reject(sha256, size, entry_err)

                remaining = MAX_ZIP_UNCOMPRESSED_BYTES - total_uncompressed
                raw = _read_bounded_entry(zf, info, remaining)
                if raw is None:
                    return _reject(sha256, size, "Kích thước giải nén DOCX vượt giới hạn an toàn.")
                total_uncompressed += len(raw)

                if (
                    info.compress_size > 0
                    and (len(raw) / info.compress_size) > MAX_ZIP_COMPRESSION_RATIO
                ):
                    return _reject(
                        sha256, size, "Tài liệu có tỉ lệ nén bất thường (nghi zip bomb)."
                    )

                lowered = info.filename.lower()
                if lowered.endswith(".xml") or lowered.endswith(".rels"):
                    xml_err = _validate_xml_bytes(raw, is_rels=lowered.endswith(".rels"))
                    if xml_err is not None:
                        return _reject(sha256, size, xml_err)
    except (zipfile.BadZipFile, zipfile.LargeZipFile, RuntimeError, OSError, ValueError):
        return _reject(sha256, size, "Tệp DOCX bị hỏng hoặc không thể giải nén an toàn.")

    return ValidationResult(
        valid=True,
        detected_mime=_DOCX_MIME,
        file_category="docx",
        sha256=sha256,
        size_bytes=size,
    )


def _validate_pdf(data: bytes, sha256: str) -> ValidationResult:
    """Validate PDF against encryption, excessive pages, polyglots, and active JS/Launch content."""
    size = len(data)
    if size > MAX_DOC_BYTES:
        return _reject(sha256, size, "Kích thước tệp PDF vượt quá giới hạn 25 MB.")
    if b"PK\x03\x04" in data[:4096] or b"PK\x05\x06" in data[-1024:]:
        return _reject(sha256, size, "Phát hiện cấu trúc PDF/ZIP đa định dạng không an toàn.")

    for pattern in _DANGEROUS_PDF_TOKENS:
        if pattern.search(data):
            return _reject(
                sha256,
                size,
                "Tệp PDF chứa thành phần chủ động (JavaScript/Launch/EmbeddedFile) bị cấm.",
            )

    try:
        reader = PdfReader(io.BytesIO(data), strict=False)
        if reader.is_encrypted:
            return _reject(sha256, size, "Tệp PDF được bảo vệ bằng mật khẩu không được hỗ trợ.")
        page_count = len(reader.pages)
        if page_count < 1 or page_count > MAX_PDF_PAGES:
            return _reject(sha256, size, f"Số trang PDF phải nằm trong khoảng 1-{MAX_PDF_PAGES}.")
    except (PdfReadError, OSError, ValueError, KeyError, IndexError, RecursionError):
        return _reject(sha256, size, "Tệp PDF bị hỏng hoặc có cấu trúc không hợp lệ.")

    return ValidationResult(
        valid=True,
        detected_mime="application/pdf",
        file_category="pdf",
        sha256=sha256,
        size_bytes=size,
    )


def validate_file_bytes(
    data: bytes,
    *,
    expected_category: FileCategory | None = None,
) -> ValidationResult:
    """Run full magic-byte and structural safety checks on raw untrusted file bytes."""
    size = len(data)
    sha256 = hashlib.sha256(data).hexdigest()
    if size < MIN_FILE_BYTES:
        return _reject(sha256, size, "Tệp rỗng hoặc quá nhỏ so với định dạng hợp lệ.")

    detected_mime, category = _detect_magic_mime(data)
    if detected_mime is None or category is None:
        return _reject(sha256, size, "Định dạng tệp thực tế không thuộc danh sách được hỗ trợ.")

    if expected_category is not None and category != expected_category:
        return _reject(sha256, size, "Nội dung tệp thực tế không khớp với loại tệp đã khai báo.")

    if category == "image":
        return _validate_image(data, detected_mime, sha256)
    if category == "docx":
        return _validate_docx(data, sha256)
    return _validate_pdf(data, sha256)


def validate_file_path(
    file_path: Path,
    *,
    expected_category: FileCategory | None = None,
) -> ValidationResult:
    """Read bounded file from isolated temp directory and run strict validation."""
    size = file_path.stat().st_size
    if size > MAX_DOC_BYTES:
        return _reject("0" * 64, size, "Kích thước tệp vượt quá giới hạn 25 MB.")
    return validate_file_bytes(file_path.read_bytes(), expected_category=expected_category)
