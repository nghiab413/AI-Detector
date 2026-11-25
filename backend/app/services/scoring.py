"""Unified pure, deterministic signal aggregator for images and documents (05-detection-spec)."""

import math
from collections.abc import Sequence
from dataclasses import dataclass

from pydantic import BaseModel, ConfigDict, Field

from app.forensics.base import DISCLAIMER_VI, SignalAxis, SignalResult, VerdictLevel
from app.schemas.file import FileCategory


class AggregationContext(BaseModel):
    """Optional contextual metadata used to calibrate confidence and known limitations."""

    model_config = ConfigDict(extra="forbid")

    word_count: int | None = Field(default=None, ge=0)
    language: str | None = None
    orig_width: int | None = Field(default=None, ge=1)
    orig_height: int | None = Field(default=None, ge=1)
    is_animated: bool = False
    format_name: str | None = None
    missing_exif: bool = False
    recompressed_jpeg: bool = False


@dataclass(frozen=True, slots=True)
class AggregatedScore:
    """Deterministic aggregated outcome across AI and manipulation axes."""

    signals: list[SignalResult]
    ai_probability: float
    manipulation_probability: float
    confidence: float
    verdict_level: VerdictLevel
    limitations: list[str]
    disclaimer: str = DISCLAIMER_VI


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _validate_signal_bounds(sig: SignalResult) -> None:
    """Strictly validate signal value & weight bounds even for bypassed/constructed instances."""
    if math.isnan(sig.weight) or math.isinf(sig.weight) or not (0.0 <= sig.weight <= 1.0):
        raise ValueError(f"Signal '{sig.signal_name}' weight must be within [0.0, 1.0]")
    if sig.status == "ok":
        if sig.value is None or math.isnan(sig.value) or math.isinf(sig.value):
            raise ValueError(f"Signal '{sig.signal_name}' with status='ok' requires finite value")
        if not (0.0 <= sig.value <= 1.0):
            raise ValueError(
                f"Signal '{sig.signal_name}' value {sig.value} is outside allowed range [0.0, 1.0]"
            )
    elif sig.value is not None:
        raise ValueError(f"Signal '{sig.signal_name}' with status!='ok' must have value=None")


def _axis_score(
    signals: Sequence[SignalResult], axis: SignalAxis
) -> tuple[float, dict[str, float], bool]:
    active = [
        sig
        for sig in signals
        if sig.status == "ok"
        and sig.value is not None
        and sig.weight > 0.0
        and sig.target_axis in (axis, "both")
    ]
    if not active:
        return 0.0, {}, False

    total_w = sum(sig.weight for sig in active)
    eff_weights: dict[str, float] = {}
    weighted_sum = 0.0
    for sig in active:
        w_norm = sig.weight / total_w
        eff_weights[sig.signal_name] = round(w_norm, 4)
        assert sig.value is not None
        weighted_sum += w_norm * sig.value

    score = round(_clamp(100.0 * weighted_sum, 0.0, 100.0), 2)
    return score, eff_weights, True


def _weighted_std(signals: Sequence[SignalResult]) -> float:
    ok_sigs = [s for s in signals if s.status == "ok" and s.value is not None and s.weight > 0.0]
    if len(ok_sigs) < 2:
        return 0.0
    total_w = sum(s.weight for s in ok_sigs)
    mean = sum(s.weight * (s.value or 0.0) for s in ok_sigs) / total_w
    var = sum(s.weight * (((s.value or 0.0) - mean) ** 2) for s in ok_sigs) / total_w
    return math.sqrt(max(var, 0.0))


def _dedupe(items: Sequence[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for item in items:
        if item and item not in seen:
            seen.add(item)
            out.append(item)
    return out


def aggregate_signals(
    signals: Sequence[SignalResult],
    *,
    file_category: FileCategory,
    context: AggregationContext | None = None,
) -> AggregatedScore:
    """Pure, deterministic aggregation following docs/specs/05-detection-spec.md Section 4."""
    ctx = context or AggregationContext()
    for sig in signals:
        _validate_signal_bounds(sig)

    ai_prob, ai_eff, has_ai = _axis_score(signals, "ai")
    manip_prob, manip_eff, has_manip = _axis_score(signals, "manipulation")

    normalized: list[SignalResult] = []
    limitations: list[str] = []
    for sig in signals:
        eff_w = max(ai_eff.get(sig.signal_name, 0.0), manip_eff.get(sig.signal_name, 0.0))
        normalized.append(sig.model_copy(update={"effective_weight": eff_w}))
        limitations.extend(sig.limitations)

    expected_w = sum(
        s.weight
        for s in signals
        if s.weight > 0.0
        and s.signal_name not in ("img_c2pa", "doc_embedded_images")
        and not (file_category == "pdf" and s.signal_name == "doc_tracked_changes")
        and not (ctx.format_name == "PNG" and s.signal_name in ("img_ela", "img_double_jpeg"))
        and not (
            ctx.format_name and ctx.format_name != "JPEG" and s.signal_name == "img_double_jpeg"
        )
    )
    ok_w = sum(s.weight for s in signals if s.status == "ok" and s.weight > 0.0)
    coverage_ratio = min(1.0, ok_w / expected_w) if expected_w > 0.0 else 0.0
    agreement = 1.0 - min(1.0, 2.0 * _weighted_std(signals))
    base_conf = 100.0 * (0.55 * coverage_ratio + 0.45 * agreement)

    penalty = 0.0
    error_count = sum(1 for s in signals if s.status == "error")
    if error_count > 0:
        penalty += 10.0 * error_count
        limitations.append(
            f"Có {error_count} tín hiệu gặp lỗi xử lý; trọng số các tín hiệu còn lại đã được "
            "chuẩn hóa tự động."
        )

    if file_category in ("pdf", "docx") and ctx.word_count is not None and ctx.word_count < 150:
        penalty += 25.0
        limitations.append(
            f"Văn bản ngắn ({ctx.word_count} từ, dưới ngưỡng khuyến nghị 150 từ) "
            "làm giảm độ tin cậy của phân tích thống kê và ngữ nghĩa."
        )

    if file_category == "image":
        if ctx.orig_width is not None and ctx.orig_height is not None:
            min_dim = min(ctx.orig_width, ctx.orig_height)
            if min_dim < 32:
                penalty += 35.0
                limitations.append("Ảnh quá nhỏ nên không thể chạy các tín hiệu pháp y điểm ảnh.")
            elif min_dim < 400:
                penalty += 15.0
                limitations.append(
                    f"Độ phân giải ảnh thấp ({ctx.orig_width}x{ctx.orig_height} px) "
                    "làm giảm độ tin cậy."
                )
        if ctx.missing_exif:
            penalty += 10.0
        if ctx.recompressed_jpeg:
            penalty += 8.0
        if ctx.is_animated:
            penalty += 5.0

    confidence = _clamp(base_conf - penalty, 5.0, 95.0)
    if not has_ai or not has_manip:
        confidence = min(confidence, 20.0)
        limitations.append(
            "Không đủ tín hiệu hợp lệ trên ít nhất một trục đánh giá nên độ tin cậy bị hạ thấp."
        )

    if file_category == "image":
        by_name = {s.signal_name: s for s in signals}
        c2pa_sig = by_name.get("img_c2pa")
        ai_meta_sig = by_name.get("img_ai_metadata_sig")
        no_c2pa = c2pa_sig is None or c2pa_sig.status != "ok"
        no_ai_meta = (
            ai_meta_sig is None or ai_meta_sig.status != "ok" or (ai_meta_sig.value or 0.0) < 0.5
        )
        if no_c2pa and no_ai_meta and (ai_prob >= manip_prob or not has_manip):
            confidence = min(confidence, 65.0)

    max_prob = max(ai_prob, manip_prob)
    verdict: VerdictLevel
    if max_prob < 35.0:
        verdict = "low"
    elif max_prob < 70.0:
        verdict = "medium"
    else:
        verdict = "high"

    return AggregatedScore(
        signals=normalized,
        ai_probability=ai_prob,
        manipulation_probability=manip_prob,
        confidence=round(confidence, 2),
        verdict_level=verdict,
        limitations=_dedupe(limitations),
        disclaimer=DISCLAIMER_VI,
    )
