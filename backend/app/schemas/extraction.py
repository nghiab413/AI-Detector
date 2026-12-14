"""Pydantic v2 DTOs for worker file validation and content extraction."""

from pydantic import BaseModel, ConfigDict, Field

from app.schemas.file import FileCategory


class ValidationResult(BaseModel):
    """Outcome of strict magic-bytes and structural safety validation."""

    model_config = ConfigDict(extra="forbid")

    valid: bool
    detected_mime: str | None = None
    file_category: FileCategory | None = None
    sha256: str
    size_bytes: int = Field(ge=0)
    reject_reason: str | None = None


class ExtractedImage(BaseModel):
    """Normalized image metadata and working artifact info (EXIF stripped from working image)."""

    model_config = ConfigDict(extra="forbid")

    width: int = Field(ge=1)
    height: int = Field(ge=1)
    original_mode: str
    format_name: str
    has_alpha: bool
    is_animated: bool
    sha256: str
    normalized_size_bytes: int = Field(ge=0)
    exif_summary: dict[str, str] = Field(default_factory=dict)
    ocr_text: str = ""


class PdfMetadata(BaseModel):
    """Sanitized PDF document metadata."""

    model_config = ConfigDict(extra="forbid")

    producer: str | None = None
    creator: str | None = None
    author: str | None = None
    title: str | None = None
    keywords: str | None = None
    subject: str | None = None
    creation_date: str | None = None
    mod_date: str | None = None
    revision_count: int = Field(default=1, ge=1)


class ExtractedPdf(BaseModel):
    """Extracted text, metadata, fonts, and embedded image stats from a PDF."""

    model_config = ConfigDict(extra="forbid")

    page_count: int = Field(ge=1)
    pages: list[str] = Field(default_factory=list)
    full_text_length: int = Field(ge=0)
    metadata: PdfMetadata
    fonts: list[str] = Field(default_factory=list)
    embedded_image_count: int = Field(default=0, ge=0)
    sha256: str
    ocr_text: str = ""


class DocxCoreProperties(BaseModel):
    """Sanitized DOCX core & app XML properties."""

    model_config = ConfigDict(extra="forbid")

    author: str | None = None
    last_modified_by: str | None = None
    title: str | None = None
    keywords: str | None = None
    subject: str | None = None
    created: str | None = None
    modified: str | None = None
    revision: int | None = None
    application: str | None = None
    app_version: str | None = None


class ExtractedDocx(BaseModel):
    """Extracted paragraphs, tracked changes, comments, fonts, and embedded images from DOCX."""

    model_config = ConfigDict(extra="forbid")

    paragraphs: list[str] = Field(default_factory=list)
    full_text_length: int = Field(ge=0)
    properties: DocxCoreProperties
    tracked_insertions: list[str] = Field(default_factory=list)
    tracked_deletions: list[str] = Field(default_factory=list)
    comments: list[str] = Field(default_factory=list)
    fonts: list[str] = Field(default_factory=list)
    embedded_image_count: int = Field(default=0, ge=0)
    sha256: str
