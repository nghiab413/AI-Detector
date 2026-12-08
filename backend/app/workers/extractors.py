"""Safe content & metadata extractors for images, PDF, and DOCX (worker-only)."""

import io
import shutil
import subprocess
import unicodedata
import zipfile
from pathlib import Path

import defusedxml.ElementTree as DefusedET
import pymupdf
from docx import Document
from PIL import ExifTags, Image

from app.schemas.extraction import (
    DocxCoreProperties,
    ExtractedDocx,
    ExtractedImage,
    ExtractedPdf,
    PdfMetadata,
)

MAX_EXTRACTED_CHARS = 500_000
MAX_EMBEDDED_IMAGES = 20
MAX_EXIF_VALUE_LEN = 512
MAX_EXIF_TAGS = 64

_W_NS = "{http://schemas.openxmlformats.org/wordprocessingml/2006/main}"


def _clean_meta_str(raw: object, *, max_len: int = MAX_EXIF_VALUE_LEN) -> str | None:
    if raw is None:
        return None
    text = str(raw)
    cleaned = "".join(ch for ch in text if not unicodedata.category(ch).startswith("C")).strip()
    return cleaned[:max_len] if cleaned else None


def _run_optional_ocr(image_path: Path, *, enable_ocr: bool, timeout_seconds: float) -> str:
    """Run bounded Tesseract OCR only when explicitly enabled and binary exists."""
    if not enable_ocr:
        return ""
    tesseract_bin = shutil.which("tesseract")
    if not tesseract_bin:
        return ""
    try:
        completed = subprocess.run(  # noqa: S603
            [tesseract_bin, str(image_path), "stdout", "-l", "vie+eng"],
            capture_output=True,
            text=True,
            timeout=timeout_seconds,
            check=False,
        )
    except (subprocess.TimeoutExpired, OSError):
        return ""
    return completed.stdout[:MAX_EXTRACTED_CHARS].strip() if completed.returncode == 0 else ""


def extract_image(
    file_path: Path,
    *,
    work_dir: Path,
    sha256: str,
    enable_ocr: bool = False,
    ocr_timeout_seconds: float = 15.0,
) -> ExtractedImage:
    """Extract sanitized image metadata separately and save an EXIF-stripped working copy."""
    with Image.open(file_path) as img:
        width, height = img.size
        original_mode = str(img.mode)
        format_name = str(img.format or "UNKNOWN").upper()
        has_alpha = original_mode in ("RGBA", "LA") or "transparency" in img.info
        is_animated = bool(getattr(img, "is_animated", False))

        exif_summary: dict[str, str] = {}
        try:
            exif_data = img.getexif()
            for idx, (tag_id, val) in enumerate(exif_data.items()):
                if idx >= MAX_EXIF_TAGS:
                    break
                tag_name = str(ExifTags.TAGS.get(tag_id, tag_id))
                cleaned = _clean_meta_str(val)
                if cleaned is not None:
                    exif_summary[tag_name] = cleaned
        except Exception:
            exif_summary = {}

        # Preserve safe text chunks (e.g. PNG parameters) in metadata summary separately
        for key, val in img.info.items():
            if isinstance(val, str) and len(exif_summary) < MAX_EXIF_TAGS:
                cleaned = _clean_meta_str(val)
                if cleaned is not None:
                    exif_summary[f"info:{key[:48]}"] = cleaned

        # Build EXIF-stripped normalized working RGB image in isolated temp dir
        rgb = img.convert("RGB")
        normalized_path = work_dir / "normalized.png"
        rgb.save(normalized_path, format="PNG")
        normalized_size = normalized_path.stat().st_size

    ocr_text = _run_optional_ocr(
        normalized_path, enable_ocr=enable_ocr, timeout_seconds=ocr_timeout_seconds
    )
    return ExtractedImage(
        width=width,
        height=height,
        original_mode=original_mode,
        format_name=format_name,
        has_alpha=has_alpha,
        is_animated=is_animated,
        sha256=sha256,
        normalized_size_bytes=normalized_size,
        exif_summary=exif_summary,
        ocr_text=ocr_text,
    )


def extract_pdf(file_path: Path, *, sha256: str) -> ExtractedPdf:
    """Extract text per page, metadata, incremental revisions, fonts, and embedded image count."""
    raw_bytes = file_path.read_bytes()
    revision_count = max(1, raw_bytes.count(b"%%EOF"))

    pages: list[str] = []
    fonts_set: set[str] = set()
    embedded_images = 0
    total_chars = 0

    with pymupdf.open(stream=raw_bytes, filetype="pdf") as doc:  # type: ignore[no-untyped-call]
        raw_meta = doc.metadata or {}
        metadata = PdfMetadata(
            producer=_clean_meta_str(raw_meta.get("producer")),
            creator=_clean_meta_str(raw_meta.get("creator")),
            author=_clean_meta_str(raw_meta.get("author")),
            title=_clean_meta_str(raw_meta.get("title")),
            keywords=_clean_meta_str(raw_meta.get("keywords")),
            subject=_clean_meta_str(raw_meta.get("subject")),
            creation_date=_clean_meta_str(raw_meta.get("creationDate")),
            mod_date=_clean_meta_str(raw_meta.get("modDate")),
            revision_count=revision_count,
        )
        for page in doc:
            text = str(page.get_text("text"))
            remaining = MAX_EXTRACTED_CHARS - total_chars
            if remaining > 0:
                clipped = text[:remaining]
                pages.append(clipped)
                total_chars += len(clipped)
            else:
                pages.append("")

            for font_tuple in page.get_fonts(full=False):
                if len(font_tuple) >= 4 and font_tuple[3]:
                    cleaned_font = _clean_meta_str(font_tuple[3], max_len=128)
                    if cleaned_font:
                        fonts_set.add(cleaned_font)

            if embedded_images < MAX_EMBEDDED_IMAGES:
                page_imgs = page.get_images(full=False)
                embedded_images = min(MAX_EMBEDDED_IMAGES, embedded_images + len(page_imgs))

        page_count = doc.page_count

    return ExtractedPdf(
        page_count=max(1, page_count),
        pages=pages,
        full_text_length=total_chars,
        metadata=metadata,
        fonts=sorted(fonts_set),
        embedded_image_count=embedded_images,
        sha256=sha256,
    )


def _extract_docx_xml_extras(
    raw_bytes: bytes,
) -> tuple[list[str], list[str], list[str], set[str], int, str | None, str | None]:
    """Use defusedxml to extract tracked changes, comments, fonts, media count, and app props."""
    insertions: list[str] = []
    deletions: list[str] = []
    comments: list[str] = []
    fonts: set[str] = set()
    media_count = 0
    application: str | None = None
    app_version: str | None = None

    with zipfile.ZipFile(io.BytesIO(raw_bytes), "r") as zf:
        names = set(zf.namelist())
        media_count = min(
            MAX_EMBEDDED_IMAGES,
            sum(1 for n in names if n.lower().startswith("word/media/")),
        )

        if "word/document.xml" in names:
            doc_root = DefusedET.fromstring(zf.read("word/document.xml"))
            for ins in doc_root.iter(f"{_W_NS}ins"):
                txt = "".join(t.text or "" for t in ins.iter(f"{_W_NS}t")).strip()
                if txt:
                    insertions.append(txt[:500])
            for dele in doc_root.iter(f"{_W_NS}del"):
                txt = "".join(t.text or "" for t in dele.iter(f"{_W_NS}delText")).strip()
                if txt:
                    deletions.append(txt[:500])
            for rfonts in doc_root.iter(f"{_W_NS}rFonts"):
                for attr in (f"{_W_NS}ascii", f"{_W_NS}hAnsi"):
                    font_val = _clean_meta_str(rfonts.attrib.get(attr), max_len=128)
                    if font_val:
                        fonts.add(font_val)

        if "word/comments.xml" in names:
            comm_root = DefusedET.fromstring(zf.read("word/comments.xml"))
            for comm in comm_root.iter(f"{_W_NS}comment"):
                txt = "".join(t.text or "" for t in comm.iter(f"{_W_NS}t")).strip()
                if txt:
                    comments.append(txt[:500])

        if "docProps/app.xml" in names:
            app_root = DefusedET.fromstring(zf.read("docProps/app.xml"))
            for elem in app_root:
                tag_local = elem.tag.rsplit("}", maxsplit=1)[-1]
                if tag_local == "Application":
                    application = _clean_meta_str(elem.text, max_len=128)
                elif tag_local == "AppVersion":
                    app_version = _clean_meta_str(elem.text, max_len=64)

    return insertions, deletions, comments, fonts, media_count, application, app_version


def extract_docx(file_path: Path, *, sha256: str) -> ExtractedDocx:
    """Extract DOCX paragraphs, core/app properties, tracked changes, comments, and media stats."""
    raw_bytes = file_path.read_bytes()
    doc = Document(io.BytesIO(raw_bytes))

    paragraphs: list[str] = []
    total_chars = 0
    for para in doc.paragraphs:
        if not para.text:
            continue
        remaining = MAX_EXTRACTED_CHARS - total_chars
        if remaining <= 0:
            break
        clipped = para.text[:remaining]
        paragraphs.append(clipped)
        total_chars += len(clipped)

    insertions, deletions, comments, fonts, media_count, app_name, app_ver = (
        _extract_docx_xml_extras(raw_bytes)
    )
    cp = doc.core_properties
    props = DocxCoreProperties(
        author=_clean_meta_str(cp.author),
        last_modified_by=_clean_meta_str(cp.last_modified_by),
        title=_clean_meta_str(cp.title),
        keywords=_clean_meta_str(cp.keywords),
        subject=_clean_meta_str(cp.subject),
        created=cp.created.isoformat() if cp.created else None,
        modified=cp.modified.isoformat() if cp.modified else None,
        revision=int(cp.revision) if cp.revision is not None else None,
        application=app_name,
        app_version=app_ver,
    )
    return ExtractedDocx(
        paragraphs=paragraphs,
        full_text_length=total_chars,
        properties=props,
        tracked_insertions=insertions,
        tracked_deletions=deletions,
        comments=comments,
        fonts=sorted(fonts),
        embedded_image_count=media_count,
        sha256=sha256,
    )
