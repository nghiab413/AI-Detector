"""Metadata, structured EXIF/XMP tree, GPS/serial redaction & AI-tool signatures (v2)."""

import io
import re
from typing import NamedTuple, cast

import defusedxml.ElementTree as DefusedET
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
_MAX_BRANCH_ITEMS = 32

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

_CAMERA_KEYS = frozenset(
    {
        "make",
        "model",
        "image make",
        "image model",
        "cameramodelname",
        "maker",
        "uniqueCameraModel",
    }
)
_LENS_KEYS = frozenset(
    {
        "lensmake",
        "lensmodel",
        "lens",
        "exif lensmodel",
        "exif lensmake",
        "focallength",
        "exif focallength",
        "fnumber",
        "exif fnumber",
        "exposuretime",
        "exif exposuretime",
        "isospeedratings",
        "exif isospeedratings",
        "photographicsensitivity",
        "aperturevalue",
        "shutterspeedvalue",
        "flash",
    }
)
_TIMESTAMP_KEYS = frozenset(
    {
        "datetime",
        "datetimeoriginal",
        "datetimedigitized",
        "exif datetimeoriginal",
        "exif datetimedigitized",
        "image datetime",
        "createdate",
        "modifydate",
        "metadatadate",
    }
)
_COLOR_KEYS = frozenset(
    {
        "colorspace",
        "exif colorspace",
        "orientation",
        "image orientation",
        "xresolution",
        "yresolution",
        "resolutionunit",
        "exifimagewidth",
        "exifimageheight",
        "whitebalance",
    }
)
_SENSITIVE_KEY_TOKENS = (
    "gps",
    "serialnumber",
    "bodyserial",
    "lensserial",
    "internalserial",
    "ownername",
)


class _ParsedMetadata(NamedTuple):
    tags: dict[str, str]
    has_exif: bool
    has_camera_info: bool
    has_xmp: bool
    xmp_text: str
    tree: dict[str, object]


def _extract_xmp_raw_bytes(image_bytes: bytes) -> bytes:
    """Locate bounded raw XML bytes of embedded XMP packet if present."""
    window = image_bytes[:_MAX_XMP_SCAN_BYTES]
    start = window.find(b"<x:xmpmeta")
    if start == -1:
        start = window.find(b"<rdf:RDF")
    if start == -1:
        return b""
    end_marker = b"</x:xmpmeta>"
    end = window.find(end_marker, start)
    if end == -1:
        end_marker = b"</rdf:RDF>"
        end = window.find(end_marker, start)
    if end != -1:
        return window[start : min(len(window), end + len(end_marker))]
    return window[start : start + _MAX_XMP_SNIPPET_CHARS]


def _parse_xmp_safely(raw_xmp: bytes, tags: dict[str, str]) -> str:
    """Parse XMP packet strictly with defusedxml to block XXE & extract sanitized fields."""
    if not raw_xmp:
        return ""
    try:
        root = DefusedET.fromstring(raw_xmp.decode("utf-8", errors="ignore"))
        count = 0
        for elem in root.iter():
            if count >= 40:
                break
            local_tag = elem.tag.rsplit("}", 1)[-1]
            for attr_k, attr_v in list(elem.attrib.items())[:12]:
                clean_k = sanitize_text(attr_k.rsplit("}", 1)[-1], max_len=64)
                clean_v = sanitize_text(attr_v, max_len=MAX_META_STR_LEN)
                if clean_k and clean_v and clean_k != "about":
                    tags.setdefault(f"xmp:{clean_k}", clean_v)
                    count += 1
            if elem.text and elem.text.strip():
                clean_tag = sanitize_text(local_tag, max_len=64)
                clean_val = sanitize_text(elem.text, max_len=MAX_META_STR_LEN)
                if clean_tag and clean_val and clean_tag not in ("li", "Seq", "Alt", "Bag"):
                    tags.setdefault(f"xmp:{clean_tag}", clean_val)
                    count += 1
    except Exception as exc:
        structlog.get_logger(__name__).debug(
            "xmp_defusedxml_rejected", error_type=type(exc).__name__
        )
    return sanitize_text(raw_xmp[:_MAX_XMP_SNIPPET_CHARS], max_len=2048)


def _read_pillow_exif(image_bytes: bytes, tags: dict[str, str]) -> bool:
    has_exif = False
    try:
        with Image.open(io.BytesIO(image_bytes)) as img:
            exif_data = img.getexif()
            for tag_id, val in list(exif_data.items())[:MAX_DETAILS_ITEMS]:
                has_exif = True
                name = sanitize_text(ExifTags.TAGS.get(tag_id, tag_id), max_len=64)
                cleaned = sanitize_text(val, max_len=MAX_META_STR_LEN)
                if name and cleaned and name != "GPSInfo":
                    tags[name] = cleaned

            # Extract detailed camera/lens/serial Exif sub-IFD safely
            try:
                exif_ifd = exif_data.get_ifd(ExifTags.IFD.Exif)
                for tag_id, val in list(exif_ifd.items())[:MAX_DETAILS_ITEMS]:
                    has_exif = True
                    name = sanitize_text(ExifTags.TAGS.get(tag_id, tag_id), max_len=64)
                    cleaned = sanitize_text(val, max_len=MAX_META_STR_LEN)
                    if name and cleaned and name not in tags:
                        tags[name] = cleaned
            except Exception as exc:
                structlog.get_logger(__name__).debug(
                    "pillow_exif_ifd_skipped", error_type=type(exc).__name__
                )

            # Extract GPS sub-IFD separately for the `sensitive` branch
            try:
                gps_ifd = exif_data.get_ifd(ExifTags.IFD.GPSInfo)
                for tag_id, val in list(gps_ifd.items())[:24]:
                    has_exif = True
                    gps_name = sanitize_text(
                        ExifTags.GPSTAGS.get(tag_id, f"GPS{tag_id}"), max_len=64
                    )
                    cleaned = sanitize_text(val, max_len=MAX_META_STR_LEN)
                    if gps_name and cleaned:
                        tags[gps_name] = cleaned
            except Exception as exc:
                structlog.get_logger(__name__).debug(
                    "pillow_gps_ifd_skipped", error_type=type(exc).__name__
                )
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
        for ifd_name in ("0th", "Exif", "GPS"):
            ifd = loaded.get(ifd_name, {})
            if isinstance(ifd, dict):
                has_exif = has_exif or bool(ifd)
    except Exception as exc:
        structlog.get_logger(__name__).debug("piexif_skipped", error_type=type(exc).__name__)
    return has_exif


def _classify_branch(key: str) -> str:
    bare = key.lower().split(":", 1)[-1].strip()
    compact = bare.replace(" ", "").replace("_", "")
    if any(tok in compact for tok in _SENSITIVE_KEY_TOKENS):
        return "sensitive"
    if bare in _CAMERA_KEYS or compact in ("make", "model", "imagemake", "imagemodel"):
        return "camera"
    if bare in _LENS_KEYS or compact in _LENS_KEYS:
        return "lens"
    if bare in _TIMESTAMP_KEYS or compact in _TIMESTAMP_KEYS:
        return "timestamps"
    if bare in _COLOR_KEYS or compact in _COLOR_KEYS:
        return "color_and_image"
    return "software_and_ai"


def _build_exif_tree(
    tags: dict[str, str],
    *,
    has_exif: bool,
    has_xmp: bool,
    dimensions: tuple[int, int] | None = None,
    color_mode: str | None = None,
) -> dict[str, object]:
    branches: dict[str, dict[str, str]] = {
        "camera": {},
        "lens": {},
        "timestamps": {},
        "software_and_ai": {},
        "color_and_image": {},
        "sensitive": {},
    }
    if dimensions is not None:
        branches["color_and_image"]["Dimensions"] = f"{dimensions[0]}x{dimensions[1]}"
    if color_mode:
        branches["color_and_image"]["ColorMode"] = sanitize_text(color_mode, max_len=32)

    for raw_k, raw_v in tags.items():
        clean_k = sanitize_text(raw_k, max_len=64)
        clean_v = sanitize_text(raw_v, max_len=MAX_META_STR_LEN)
        if not clean_k or not clean_v:
            continue
        branch_name = _classify_branch(clean_k)
        target_dict = branches[branch_name]
        if len(target_dict) < _MAX_BRANCH_ITEMS:
            target_dict[clean_k] = clean_v

    return {
        **branches,
        "sensitive_redacted": False,
        "has_exif": has_exif,
        "has_xmp": has_xmp,
    }


def extract_structured_exif_tree(
    image_bytes: bytes,
    *,
    png_text_chunks: dict[str, str] | None = None,
    dimensions: tuple[int, int] | None = None,
    color_mode: str | None = None,
) -> dict[str, object]:
    """Extract sanitized 6-branch EXIF/XMP tree from raw image bytes safely."""
    tags: dict[str, str] = {}
    pil_exif = _read_pillow_exif(image_bytes, tags)
    er_exif = _read_exifread_and_piexif(image_bytes, tags)
    if png_text_chunks:
        for key, val in png_text_chunks.items():
            if len(tags) < MAX_DETAILS_ITEMS:
                clean_k = sanitize_text(key, max_len=48)
                clean_v = sanitize_text(val, max_len=MAX_META_STR_LEN)
                if clean_k and clean_v:
                    tags[f"png:{clean_k}"] = clean_v
    raw_xmp = _extract_xmp_raw_bytes(image_bytes)
    _parse_xmp_safely(raw_xmp, tags)
    return _build_exif_tree(
        tags,
        has_exif=pil_exif or er_exif,
        has_xmp=bool(raw_xmp),
        dimensions=dimensions,
        color_mode=color_mode,
    )


def redact_exif_tree(
    raw_tree: dict[str, object] | None,
    *,
    include_sensitive: bool,
) -> dict[str, object]:
    """Strip `sensitive` branch (GPS, device/lens serial numbers) unless reviewer/admin."""
    source = dict(raw_tree or {})
    tree: dict[str, object] = {}
    for branch in (
        "camera",
        "lens",
        "timestamps",
        "software_and_ai",
        "color_and_image",
        "sensitive",
    ):
        raw_val = source.get(branch)
        if branch == "sensitive" and not include_sensitive:
            tree[branch] = {}
        elif isinstance(raw_val, dict):
            tree[branch] = {
                sanitize_text(k, max_len=64): sanitize_text(v, max_len=MAX_META_STR_LEN)
                for k, v in cast(dict[object, object], raw_val).items()
                if sanitize_text(k, max_len=64)
            }
        else:
            tree[branch] = {}
    tree["sensitive_redacted"] = not include_sensitive
    tree["has_exif"] = bool(source.get("has_exif", False))
    tree["has_xmp"] = bool(source.get("has_xmp", False))
    return tree


def _parse_metadata(ctx: ImageForensicsContext) -> _ParsedMetadata:
    tags: dict[str, str] = {}
    pil_exif = _read_pillow_exif(ctx.image_bytes, tags)
    er_exif = _read_exifread_and_piexif(ctx.image_bytes, tags)
    for key, val in ctx.png_text_chunks.items():
        if len(tags) < MAX_DETAILS_ITEMS:
            tags[f"png:{key}"] = sanitize_text(val, max_len=MAX_META_STR_LEN)
    raw_xmp = _extract_xmp_raw_bytes(ctx.image_bytes)
    xmp_text = _parse_xmp_safely(raw_xmp, tags)
    has_exif = pil_exif or er_exif
    has_xmp = bool(raw_xmp)
    lower_keys = {k.lower() for k in tags}
    has_camera = any(
        k in lower_keys for k in ("make", "model", "image make", "image model", "exif lensmodel")
    )
    tree = _build_exif_tree(
        tags,
        has_exif=has_exif,
        has_xmp=has_xmp,
        dimensions=(ctx.orig_width, ctx.orig_height),
        color_mode=ctx.original_mode,
    )
    return _ParsedMetadata(
        tags=tags,
        has_exif=has_exif,
        has_camera_info=has_camera,
        has_xmp=has_xmp,
        xmp_text=xmp_text,
        tree=tree,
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

        sensitive_branch = meta.tree.get("sensitive")
        has_sensitive = isinstance(sensitive_branch, dict) and bool(sensitive_branch)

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
                        "has_xmp": meta.has_xmp,
                        "has_camera_info": meta.has_camera_info,
                        "has_sensitive_fields": has_sensitive,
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
                    "has_xmp": meta.has_xmp,
                    "has_camera_info": meta.has_camera_info,
                    "has_sensitive_fields": has_sensitive,
                },
                limitations=[
                    "Không thấy chữ ký AI trong metadata; ảnh tải qua mạng xã hội "
                    "hoặc chụp màn hình thường bị xóa sạch thông tin này."
                ],
            )
        )
