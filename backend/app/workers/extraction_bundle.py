"""Shared safe validation, text normalization, metadata & image hash extraction for workers."""

from dataclasses import dataclass
from pathlib import Path

from app.schemas.extraction import ValidationResult
from app.schemas.file import FileCategory
from app.services.storage import StorageService
from app.similarity import (
    compute_image_perceptual_hashes,
    extract_embedded_image_hashes_docx,
    extract_embedded_image_hashes_pdf,
    normalize_document_text,
)
from app.workers.extractors import extract_docx, extract_image, extract_pdf
from app.workers.validator import validate_file_path


async def download_object_to_file(
    storage: StorageService, *, object_key: str, dest_path: Path
) -> None:
    """Stream an S3 object safely into an isolated temporary file."""
    with dest_path.open("wb") as handle:
        async for chunk in storage.get_object_stream(object_key):
            handle.write(chunk)


@dataclass(frozen=True, slots=True)
class ExtractedBundle:
    """Normalized content, metadata & perceptual hashes produced from a validated upload."""

    validation: ValidationResult
    normalized_text: str
    word_count: int | None
    phash: str | None
    dhash: str | None
    metadata_json: dict[str, object]
    embedded_image_hashes: list[dict[str, object]]


def _drop_empty(raw: dict[str, object | None]) -> dict[str, object]:
    return {k: v for k, v in raw.items() if v is not None and v != ""}


def extract_validated_bundle_sync(
    file_path: Path,
    *,
    work_dir: Path,
    expected_category: FileCategory,
    enable_ocr: bool,
    ocr_timeout_seconds: float,
) -> ExtractedBundle:
    """Validate magic bytes and safely extract normalized text, metadata, & image hashes."""
    validation = validate_file_path(file_path, expected_category=expected_category)
    if not validation.valid:
        return ExtractedBundle(
            validation=validation,
            normalized_text="",
            word_count=None,
            phash=None,
            dhash=None,
            metadata_json={},
            embedded_image_hashes=[],
        )

    if validation.file_category == "image":
        img_dto = extract_image(
            file_path,
            work_dir=work_dir,
            sha256=validation.sha256,
            enable_ocr=enable_ocr,
            ocr_timeout_seconds=ocr_timeout_seconds,
        )
        phash, dhash = compute_image_perceptual_hashes(file_path)
        norm_text = normalize_document_text(img_dto.ocr_text).strip()
        words = len(norm_text.split()) if norm_text else None
        return ExtractedBundle(
            validation=validation,
            normalized_text=norm_text,
            word_count=words,
            phash=phash,
            dhash=dhash,
            metadata_json={},
            embedded_image_hashes=[],
        )

    raw_bytes = file_path.read_bytes()
    if validation.file_category == "pdf":
        pdf_dto = extract_pdf(file_path, sha256=validation.sha256)
        raw_text = "\n\n".join(p.strip() for p in pdf_dto.pages if p.strip())
        norm_text = normalize_document_text(raw_text)
        words = len(norm_text.split()) if norm_text else 0
        meta = _drop_empty(
            {
                "author": pdf_dto.metadata.author,
                "title": pdf_dto.metadata.title,
                "keywords": pdf_dto.metadata.keywords,
                "subject": pdf_dto.metadata.subject,
                "creator": pdf_dto.metadata.creator,
                "producer": pdf_dto.metadata.producer,
                "creation_date": pdf_dto.metadata.creation_date,
                "char_count": len(norm_text),
            }
        )
        embedded = extract_embedded_image_hashes_pdf(raw_bytes)
        return ExtractedBundle(
            validation=validation,
            normalized_text=norm_text,
            word_count=words,
            phash=None,
            dhash=None,
            metadata_json=meta,
            embedded_image_hashes=embedded,
        )

    docx_dto = extract_docx(file_path, sha256=validation.sha256)
    raw_text = "\n".join(docx_dto.paragraphs)
    norm_text = normalize_document_text(raw_text)
    words = len(norm_text.split()) if norm_text else 0
    meta = _drop_empty(
        {
            "author": docx_dto.properties.author,
            "title": docx_dto.properties.title,
            "keywords": docx_dto.properties.keywords,
            "subject": docx_dto.properties.subject,
            "creator": docx_dto.properties.application,
            "creation_date": docx_dto.properties.created,
            "char_count": len(norm_text),
        }
    )
    embedded = extract_embedded_image_hashes_docx(raw_bytes)
    return ExtractedBundle(
        validation=validation,
        normalized_text=norm_text,
        word_count=words,
        phash=None,
        dhash=None,
        metadata_json=meta,
        embedded_image_hashes=embedded,
    )
