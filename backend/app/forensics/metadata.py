"""Metadata, EXIF, XMP, and PNG text chunk forensics signals (AI signatures & edit traces)."""

import io
import re
from datetime import datetime
from typing import NamedTuple

import exifread
import numpy as np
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

_EDITOR_PATTERNS: tuple[tuple[str, re.Pattern[str]], ...] = (
    ("Adobe Photoshop", re.compile(r"(?i)photoshop")),
    ("GIMP", re.compile(r"(?i)\bgimp\b")),
    ("Adobe Lightroom", re.compile(r"(?i)lightroom")),
    ("Snapseed", re.compile(r"(?i)snapseed")),
    ("Canva", re.compile(r"(?i)\bcanva\b")),
    ("Photopea", re.compile(r"(?i)photopea")),
    ("Affinity Photo", re.compile(r"(?i)affinity")),
    ("Pixlr", re.compile(r"(?i)\bpixlr\b")),
    ("Capture One", re.compile(r"(?i)capture\s*one")),
    ("Paint.NET", re.compile(r"(?i)paint\.net")),
)


class _ParsedMetadata(NamedTuple):
    tags: dict[str, str]
    has_exif: bool
    has_camera_info: bool
    xmp_text: str
    thumbnail_bytes: bytes | None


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


def _read_exifread_and_piexif(
    image_bytes: bytes, tags: dict[str, str]
) -> tuple[bool, bytes | None]:
    has_exif = False
    thumbnail: bytes | None = None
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
        thumb = loaded.get("thumbnail")
        if isinstance(thumb, bytes) and len(thumb) > 16:
            thumbnail = thumb
        for ifd_name in ("0th", "Exif"):
            ifd = loaded.get(ifd_name, {})
            if isinstance(ifd, dict):
                has_exif = has_exif or bool(ifd)
    except Exception as exc:
        structlog.get_logger(__name__).debug("piexif_skipped", error_type=type(exc).__name__)
    return has_exif, thumbnail


def _parse_metadata(ctx: ImageForensicsContext) -> _ParsedMetadata:
    tags: dict[str, str] = {}
    pil_exif = _read_pillow_exif(ctx.image_bytes, tags)
    er_exif, thumbnail = _read_exifread_and_piexif(ctx.image_bytes, tags)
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
        thumbnail_bytes=thumbnail,
    )


def _parse_exif_dt(raw: str | None) -> datetime | None:
    if not raw:
        return None
    for fmt in ("%Y:%m:%d %H:%M:%S", "%Y-%m-%d %H:%M:%S"):
        try:
            return datetime.strptime(raw[:19], fmt)
        except ValueError:
            continue
    return None


def _check_thumbnail_mismatch(
    thumb_bytes: bytes | None, main_rgb: np.ndarray[tuple[int, int, int], np.dtype[np.uint8]]
) -> tuple[bool, float]:
    """Compare embedded EXIF thumbnail aspect ratio & coarse color signature with main image."""
    if not thumb_bytes:
        return False, 0.0
    try:
        with Image.open(io.BytesIO(thumb_bytes)) as t_img:
            tw, th = t_img.size
            if tw < 8 or th < 8:
                return False, 0.0
            thumb_small = np.asarray(t_img.convert("RGB").resize((32, 32)), dtype=np.float32)
    except Exception:
        return False, 0.0

    mh, mw = main_rgb.shape[:2]
    aspect_diff = abs((tw / max(th, 1)) - (mw / max(mh, 1)))
    main_small = np.asarray(Image.fromarray(main_rgb).resize((32, 32)), dtype=np.float32)
    mean_diff = float(np.mean(np.abs(thumb_small - main_small)) / 255.0)
    return (aspect_diff > 0.25 or mean_diff > 0.22), round(mean_diff, 4)


class AiMetadataSignatureSignal:
    """Detect explicit AI image generator signatures in EXIF, PNG text chunks, and XMP."""

    signal_name = "img_ai_metadata_sig"
    display_name = "Chữ ký công cụ AI trong siêu dữ liệu"
    target_axis: SignalAxis = "ai"
    default_weight = 0.30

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
                    details={"matched_tools": matched_tools, "metadata_tag_count": len(meta.tags)},
                )
            )

        # Absence of an AI tag is weak negative evidence (metadata is easily stripped),
        # so assign reduced weight (0.10) vs full weight (0.30) when an explicit tag matches.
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
                details={"matched_tools": [], "metadata_tag_count": len(meta.tags)},
                limitations=[
                    "Không thấy chữ ký AI trong metadata; ảnh tải qua mạng xã hội "
                    "hoặc chụp màn hình thường bị xóa sạch thông tin này."
                ],
            )
        )


class MetadataEditSignal:
    """Detect missing EXIF, photo-editor software, timestamp anomalies, and thumbnail mismatch."""

    signal_name = "img_metadata_edit"
    display_name = "Dấu vết chỉnh sửa trong thông tin tệp (EXIF)"
    target_axis: SignalAxis = "manipulation"
    default_weight = 0.20

    def analyze(self, ctx: ImageForensicsContext, thresholds: ForensicsThresholds) -> SignalOutcome:
        meta = _parse_metadata(ctx)
        limitations: list[str] = []
        corpus = "\n".join([f"{k}: {v}" for k, v in meta.tags.items()] + [meta.xmp_text])
        editors = [label for label, pat in _EDITOR_PATTERNS if pat.search(corpus)]

        dt_orig = _parse_exif_dt(
            meta.tags.get("DateTimeOriginal") or meta.tags.get("EXIF DateTimeOriginal")
        )
        dt_mod = _parse_exif_dt(meta.tags.get("DateTime") or meta.tags.get("Image DateTime"))
        time_mismatch = bool(dt_orig and dt_mod and abs((dt_mod - dt_orig).total_seconds()) > 120)
        thumb_mismatch, thumb_diff = _check_thumbnail_mismatch(meta.thumbnail_bytes, ctx.rgb_array)

        if not meta.has_exif and not editors:
            limitations.append(
                "Ảnh thiếu thông tin máy ảnh (EXIF); điều này thường gặp ở ảnh "
                "chụp màn hình hoặc ảnh gửi qua mạng xã hội (Zalo, Facebook)."
            )
            return SignalOutcome(
                signal=SignalResult(
                    signal_name=self.signal_name,
                    display_name=self.display_name,
                    target_axis=self.target_axis,
                    value=thresholds.missing_exif_score,
                    weight=self.default_weight,
                    status="ok",
                    evidence=(
                        "Ảnh không còn thông tin máy ảnh gốc (EXIF). Dấu hiệu này chỉ ở mức "
                        "trung bình vì ảnh nhắn tin hoặc chụp màn hình cũng mất EXIF."
                    ),
                    details={"has_exif": False, "editors": [], "has_camera_info": False},
                    limitations=limitations,
                )
            )

        score = 0.05 if meta.has_camera_info else 0.20
        reasons: list[str] = []
        if editors:
            score = max(score, 0.65)
            reasons.append(f"ghi nhận phần mềm chỉnh sửa ({', '.join(editors[:3])})")
        if time_mismatch:
            score = min(0.92, score + 0.12)
            reasons.append("thời gian chỉnh sửa lệch so với thời gian chụp gốc")
        if thumb_mismatch:
            score = min(0.95, score + 0.18)
            reasons.append("ảnh xem trước nhúng bên trong khác biệt với ảnh chính")

        evidence = (
            f"Thông tin tệp ảnh có dấu hiệu chỉnh sửa: {'; '.join(reasons)}."
            if reasons
            else "Thông tin máy ảnh (EXIF) có mặt và nhất quán, chưa thấy tên phần mềm chỉnh sửa."
        )
        return SignalOutcome(
            signal=SignalResult(
                signal_name=self.signal_name,
                display_name=self.display_name,
                target_axis=self.target_axis,
                value=round(score, 4),
                weight=self.default_weight,
                status="ok",
                evidence=evidence,
                details={
                    "has_exif": meta.has_exif,
                    "has_camera_info": meta.has_camera_info,
                    "editors": editors,
                    "time_mismatch": time_mismatch,
                    "thumbnail_mismatch": thumb_mismatch,
                    "thumbnail_diff": thumb_diff,
                },
                limitations=limitations,
            )
        )
