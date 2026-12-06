"""Metadata, EXIF, XMP, and PNG text chunk forensics signal (AI signatures only — v2)."""

import io
import re
from typing import NamedTuple

import exifread
import piexif
import structlog
from PIL import ExifTags, Image

from app.forensics.base import (
    MAX_DETAILS_ITEMS,
    MAX_META_STR_LEN,
    ForensicsThresholds,
    ImageForensicsContext,
    SignalAxis,
    SignalOutcome,
    SignalResult,
    sanitize_text,
)

_MAX_XMP_SCAN_BYTES = 524_288
_MAX_XMP_SNIPPET_CHARS = 8_192

_AI_SIGNATURE_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Stable Diffusion", re.compile(r"(?i)(stable\s*diffusion|automatic1111|sdxl|sd_xl)")),
    ("Stable Diffusion Prompt Params", re.compile(r"(?i)steps:\s*\d+.*?(sampler:|cfg\s*scale:)")),
    ("ComfyUI", re.compile(r"(?i)(comfyui|\"class_type\"\s*:\s*\"ksampler\")")),
    ("Midjourney", re.compile(r"(?i)\bmidjourney\b")),
    ("DALL-E", re.compile(r"(?i)dall[\s·\-]?e")),
    ("Adobe Firefly", re.compile(r"(?i)(adobe\s*firefly|firefly\s*generative)")),
    ("Flux", re.compile(r"(?i)\bflux[\.\-_]?(1|pro|dev|schnell)\b")),
    ("Google Imagen", re.compile(r"(?i)\b(imagen\s*\d|made\s+with\s+google\s+ai)\b")),
    ("NovelAI / InvokeAI", re.compile(r"(?i)\b(novelai|invokeai)\b")),
    ("Leonardo / Bing AI", re.compile(r"(?i)(leonardo\.ai|bing\s*image\s*creator)")),
    ("AI Metadata Tag", re.compile(r"(?i)(trainedalgorithmicmedia|ai[\s\-_]?generated)")),
)


class _ParsedMetadata(NamedTuple):
    tags: dict[str, str]
    has_exif: bool
    has_camera_info: bool
    xmp_text: str


def _extract_xmp_text(image_bytes: bytes) -> str:
    """Extract bounded, sanitized XMP XML snippet if embedded in image bytes."""
    window = image_bytes[:_MAX_XMP_SCAN_BYTES]
    start = window.find(b"<x:xmpmeta")
    if start == -1:
        start = window.find(b"<rdf:RDF")
    if start == -1:
        return ""
    end = window.find(b"</x:xmpmeta>", start)
    if end == -1:
        end = window.find(b"</rdf:RDF>", start)
    snippet = window[start : (end + 12) if end != -1 else (start + _MAX_XMP_SNIPPET_CHARS)]
    return sanitize_text(snippet[:_MAX_XMP_SNIPPET_CHARS], max_len=2048)


def _read_pillow_exif(image_bytes: bytes, tags: dict[str, str]) -> bool:
    has_exif = False
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            exif_data = img.getexif()
            for tag_id, val in list(exif_data.items())[:MAX_DETAILS_ITEMS]:
                has_exif = True
                name = sanitize_text(ExifTags.TAGS.get(tag_id, tag_id), max_len=64)
                cleaned = sanitize_text(val, max_len=MAX_META_STR_LEN)
                if name and cleaned:
                    tags[name] = cleaned
    except Exception:
        return has_exif
    return has_exif


def _read_exifread_and_piexif(image_bytes: bytes, tags: dict[str, str]) -> bool:
    has_exif = False
    try:
        raw_tags = exifread.process_file(io.BytesIO(image_bytes), details=False, strict=False)
        for key, val in list(raw_tags.items())[:MAX_DETAILS_ITEMS]:
            has_exif = True
            clean_k = sanitize_text(key, max_len=64)
            clean_v = sanitize_text(val, max_len=MAX_META_STR_LEN)
            if clean_k and clean_v and clean_k not in tags:
                tags[clean_k] = clean_v
    except Exception as exc:
        structlog.get_logger(__name__).debug("exifread_skipped", error_type=type(exc).__name__)

    try:
        loaded = piexif.load(image_bytes)
        for ifd_name in ("0th", "Exif"):
            ifd = loaded.get(ifd_name, {})
            if isinstance(ifd, dict):
                has_exif = has_exif or bool(ifd)
    except Exception as exc:
        structlog.get_logger(__name__).debug("piexif_skipped", error_type=type(exc).__name__)
    return has_exif


def _parse_metadata(ctx: ImageForensicsContext) -> _ParsedMetadata:
    tags: dict[str, str] = {}
    pil_exif = _read_pillow_exif(ctx.image_bytes, tags)
    er_exif = _read_exifread_and_piexif(ctx.image_bytes, tags)
    for key, val in ctx.png_text_chunks.items():
        if len(tags) < MAX_DETAILS_ITEMS:
            tags[f"png:{key}"] = sanitize_text(val, max_len=MAX_META_STR_LEN)
    xmp_text = _extract_xmp_text(ctx.image_bytes)
    lower_keys = {k.lower() for k in tags}
    has_camera = any(
        k in lower_keys for k in ("make", "model", "image make", "image model", "exif lensmodel")
    )
    return _ParsedMetadata(
        tags=tags,
        has_exif=pil_exif or er_exif,
        has_camera_info=has_camera,
        xmp_text=xmp_text,
    )


class AiMetadataSignatureSignal:
    """Detect explicit AI image generator signatures in EXIF, PNG text chunks, and XMP."""

    signal_name = "img_ai_metadata_sig"
    display_name = "Chữ ký công cụ AI trong siêu dữ liệu"
    target_axis: SignalAxis = "ai"
    default_weight = 0.35

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        del thresholds
        meta = _parse_metadata(ctx)
        corpus = "\n".join([f"{k}: {v}" for k, v in meta.tags.items()] + [meta.xmp_text])
        matched_tools: list[str] = []
        for label, pattern in _AI_SIGNATURE_PATTERNS:
            if pattern.search(corpus):
                matched_tools.append(label)

        if matched_tools:
            tools_text = ", ".join(matched_tools[:4])
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=0.95,
                    weight=self.default_weight,
                    status="ok",
                    evidence=(
                        f"Phát hiện chữ ký quen thuộc của công cụ tạo ảnh AI ({tools_text}) "
                        "trong thông tin ẩn đi kèm tệp ảnh."
                    ),
                    details={
                        "matched_tools": matched_tools,
                        "metadata_tag_count": len(meta.tags),
                        "has_exif": meta.has_exif,
                        "has_camera_info": meta.has_camera_info,
                    },
                )
            )

        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=0.0,
                weight=0.10,
                status="ok",
                evidence=(
                    "Không tìm thấy chữ ký công cụ tạo ảnh AI trong thông tin đi kèm tệp "
                    "(lưu ý: thông tin này dễ bị xóa khi ảnh gửi qua mạng xã hội)."
                ),
                details={
                    "matched_tools": [],
                    "metadata_tag_count": len(meta.tags),
                    "has_exif": meta.has_exif,
                    "has_camera_info": meta.has_camera_info,
                },
                limitations=[
                    "Không thấy chữ ký AI trong metadata; ảnh tải qua mạng xã hội "
                    "hoặc chụp màn hình thường bị xóa sạch thông tin này."
                ],
            )
        )
