"""Common interfaces, schemas, safe image loader, and metadata sanitizers for image forensics."""

import io
import unicodedata
from dataclasses import dataclass
from typing import Literal, Protocol

import numpy as np
from numpy.typing import NDArray
from PIL import Image, ImageFile
from pydantic import BaseModel, ConfigDict, Field, model_validator

Image.MAX_IMAGE_PIXELS = 25_000_000
ImageFile.LOAD_TRUNCATED_IMAGES = False

DISCLAIMER_VI = "Kết quả chỉ mang tính ước lượng xác suất, không phải bằng chứng pháp lý."
MAX_META_STR_LEN = 512
MAX_DETAILS_ITEMS = 64

SignalAxis = Literal["ai", "manipulation", "both"]
SignalStatus = Literal["ok", "n/a", "error"]
VerdictLevel = Literal["low", "medium", "high"]

_STRIP_UNICODE_CATS = frozenset({"Cc", "Cf", "Cs"})


def sanitize_text(raw: object, *, max_len: int = MAX_META_STR_LEN) -> str:
    """Strip control, bidi-override (RTLO), and surrogate characters and bound length."""
    if raw is None:
        return ""
    if isinstance(raw, bytes):
        text = raw.decode("utf-8", errors="replace")
    else:
        text = str(raw)
    cleaned = "".join(
        ch if (ch == "\n" or unicodedata.category(ch) not in _STRIP_UNICODE_CATS) else " "
        for ch in text
    )
    collapsed = " ".join(cleaned.split())
    return collapsed[:max_len]


def sanitize_details(details: dict[str, object]) -> dict[str, object]:
    """Ensure every detail entry is JSON-safe, bounded, and free of control characters."""
    safe: dict[str, object] = {}
    for idx, (key, val) in enumerate(details.items()):
        if idx >= MAX_DETAILS_ITEMS:
            break
        clean_key = sanitize_text(key, max_len=64)
        if not clean_key:
            continue
        safe[clean_key] = _sanitize_value(val)
    return safe


def _sanitize_value(val: object) -> object:
    if val is None or isinstance(val, bool | int):
        return val
    if isinstance(val, float):
        return 0.0 if (np.isnan(val) or np.isinf(val)) else round(val, 4)
    if isinstance(val, str | bytes):
        return sanitize_text(val)
    if isinstance(val, list | tuple):
        return [_sanitize_value(item) for item in val[:32]]
    if isinstance(val, dict):
        return {
            sanitize_text(k, max_len=64): _sanitize_value(v)
            for k, v in list(val.items())[:32]
            if sanitize_text(k, max_len=64)
        }
    return sanitize_text(val)


class SignalResult(BaseModel):
    """Normalized forensics signal result matching docs/specs/05-detection-spec.md."""

    model_config = ConfigDict(extra="forbid")

    signal_name: str
    display_name: str
    target_axis: SignalAxis
    value: float | None = Field(default=None, ge=0.0, le=1.0)
    weight: float = Field(ge=0.0, le=1.0)
    effective_weight: float = Field(default=0.0, ge=0.0, le=1.0)
    status: SignalStatus
    evidence: str
    details: dict[str, object] = Field(default_factory=dict)
    duration_ms: int = Field(default=0, ge=0)
    limitations: list[str] = Field(default_factory=list)

    @model_validator(mode="after")
    def validate_status_value_consistency(self) -> "SignalResult":
        """Require value in [0, 1] when status is ok, and None otherwise."""
        if self.status == "ok" and self.value is None:
            raise ValueError("Signal with status='ok' must provide a numeric value in [0, 1]")
        if self.status != "ok" and self.value is not None:
            raise ValueError("Signal with status != 'ok' must have value=None")
        self.evidence = sanitize_text(self.evidence, max_len=1000)
        self.details = sanitize_details(self.details)
        self.limitations = [sanitize_text(item, max_len=300) for item in self.limitations if item]
        return self


class DerivedOverlay(BaseModel):
    """Generated visual overlay PNG ready to persist under users/{id}/derived/."""

    model_config = ConfigDict(extra="forbid")

    kind: str
    label: str
    filename: str
    png_bytes: bytes
    width: int = Field(ge=1)
    height: int = Field(ge=1)


@dataclass(frozen=True, slots=True)
class SignalOutcome:
    """Return container pairing a signal result with an optional visual overlay."""

    signal: SignalResult
    overlay: DerivedOverlay | None = None


class ForensicsThresholds(BaseModel):
    """Configurable per-signal detection thresholds and calibration knobs."""

    model_config = ConfigDict(extra="forbid")

    min_signal_dim: int = Field(default=32, ge=8, le=256)
    low_res_confidence_dim: int = Field(default=400, ge=64, le=1024)
    ela_quality: int = Field(default=90, ge=70, le=98)
    ela_block_size: int = Field(default=16, ge=8, le=32)
    ela_zscore_trigger: float = Field(default=3.0, ge=1.5, le=8.0)
    noise_block_size: int = Field(default=32, ge=8, le=64)
    noise_zscore_trigger: float = Field(default=2.6, ge=1.5, le=8.0)
    copy_move_max_features: int = Field(default=1500, ge=200, le=4000)
    copy_move_min_distance_ratio: float = Field(default=0.06, ge=0.02, le=0.3)
    copy_move_min_cluster: int = Field(default=8, ge=4, le=50)
    freq_peak_zscore_trigger: float = Field(default=3.2, ge=1.5, le=8.0)
    double_jpeg_comb_trigger: float = Field(default=0.35, ge=0.1, le=0.95)
    missing_exif_score: float = Field(default=0.45, ge=0.0, le=0.6)


class ImageForensicsReport(BaseModel):
    """Full pure-local image forensics report returned by the Phase 6 pipeline."""

    model_config = ConfigDict(extra="forbid")

    signals: list[SignalResult]
    overlays: list[DerivedOverlay] = Field(default_factory=list)
    ai_probability: float = Field(ge=0.0, le=100.0)
    manipulation_probability: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=5.0, le=95.0)
    verdict_level: VerdictLevel
    limitations: list[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER_VI
    total_duration_ms: int = Field(default=0, ge=0)


@dataclass(frozen=True, slots=True)
class ImageForensicsContext:
    """Safe pre-decoded image payload shared across independent forensics signals."""

    image_bytes: bytes
    format_name: str
    original_mode: str
    orig_width: int
    orig_height: int
    is_animated: bool
    has_alpha: bool
    rgb_array: NDArray[np.uint8]
    png_text_chunks: dict[str, str]
    jpeg_quantization: dict[int, list[int]] | None


class ForensicsSignal(Protocol):
    """Interface implemented by every standalone image forensics signal module."""

    signal_name: str
    display_name: str
    target_axis: SignalAxis
    default_weight: float

    def analyze(
        self,
        ctx: ImageForensicsContext,
        thresholds: ForensicsThresholds,
    ) -> SignalOutcome:
        """Compute normalized signal score and optional overlay deterministically."""
        ...


def load_forensics_context(
    image_bytes: bytes,
    *,
    max_working_dim: int = 2048,
) -> ImageForensicsContext:
    """Decode image strictly via Pillow (never cv2.imdecode) into a bounded RGB array."""
    with Image.open(io.BytesIO(image_bytes)) as img:
        orig_width, orig_height = img.size
        format_name = str(img.format or "UNKNOWN").upper()
        original_mode = str(img.mode)
        is_animated = bool(getattr(img, "is_animated", False))
        has_alpha = original_mode in ("RGBA", "LA", "PA") or "transparency" in img.info

        if is_animated:
            img.seek(0)

        png_chunks: dict[str, str] = {}
        for key, val in img.info.items():
            if isinstance(val, str | bytes) and len(png_chunks) < MAX_DETAILS_ITEMS:
                clean_k = sanitize_text(key, max_len=64)
                clean_v = sanitize_text(val, max_len=MAX_META_STR_LEN)
                if clean_k and clean_v:
                    png_chunks[clean_k] = clean_v

        raw_qtables = getattr(img, "quantization", None)
        qtables: dict[int, list[int]] | None = None
        if isinstance(raw_qtables, dict) and raw_qtables:
            qtables = {int(k): [int(x) for x in v] for k, v in raw_qtables.items()}

        rgb_img = img.convert("RGB")
        if max(rgb_img.size) > max_working_dim:
            rgb_img.thumbnail((max_working_dim, max_working_dim), Image.Resampling.LANCZOS)
        rgb_array = np.asarray(rgb_img, dtype=np.uint8).copy()

    return ImageForensicsContext(
        image_bytes=image_bytes,
        format_name=format_name,
        original_mode=original_mode,
        orig_width=orig_width,
        orig_height=orig_height,
        is_animated=is_animated,
        has_alpha=has_alpha,
        rgb_array=rgb_array,
        png_text_chunks=png_chunks,
        jpeg_quantization=qtables,
    )
