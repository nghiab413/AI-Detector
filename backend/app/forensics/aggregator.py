"""Pure, deterministic weighted AI-only signal aggregation and confidence calibration (v2)."""

import math
from dataclasses import dataclass

from app.core.i18n import normalize_locale
from app.forensics.base import (
    ForensicsThresholds,
    SignalResult,
    VerdictLevel,
)


@dataclass(frozen=True, slots=True)
class AggregatedResult:
    """Aggregated AI probability, calibrated confidence, normalized signals, and limitations."""

    signals: list[SignalResult]
    ai_probability: float
    confidence: float
    verdict_level: VerdictLevel
    limitations: list[str]


def _clamp(val: float, lo: float, hi: float) -> float:
    return max(lo, min(hi, val))


def _compute_ai_score(signals: list[SignalResult]) -> tuple[float, dict[str, float], bool]:
    """Normalize weights across ok AI signals and compute deterministic 0..100 score."""
    active = [
        sig
        for sig in signals
        if sig.status == "ok"
        and sig.value is not None
        and sig.weight > 0.0
        and sig.target_axis == "ai"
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


def _weighted_std(signals: list[SignalResult]) -> float:
    ok_sigs = [s for s in signals if s.status == "ok" and s.value is not None and s.weight > 0]
    if len(ok_sigs) < 2:
        return 0.0
    total_w = sum(s.weight for s in ok_sigs)
    mean = sum(s.weight * (s.value or 0.0) for s in ok_sigs) / total_w
    var = sum(s.weight * (((s.value or 0.0) - mean) ** 2) for s in ok_sigs) / total_w
    return math.sqrt(max(var, 0.0))


def _dedupe_limitations(items: list[str]) -> list[str]:
    seen: set[str] = set()
    out: list[str] = []
    for text in items:
        if text and text not in seen:
            seen.add(text)
            out.append(text)
    return out


def aggregate_image_signals(
    signals: list[SignalResult],
    *,
    orig_width: int,
    orig_height: int,
    is_animated: bool,
    format_name: str,
    thresholds: ForensicsThresholds,
    output_language: str = "vi",
) -> AggregatedResult:
    """Deterministically combine AI-only image forensics signals into AI score and confidence."""
    lang = normalize_locale(output_language)
    ai_prob, ai_eff, has_ai = _compute_ai_score(signals)

    normalized_signals: list[SignalResult] = []
    limitations: list[str] = []
    for sig in signals:
        eff_w = ai_eff.get(sig.signal_name, 0.0)
        normalized_signals.append(sig.model_copy(update={"effective_weight": eff_w}))
        limitations.extend(sig.limitations)

    expected_w = sum(
        s.weight
        for s in signals
        if s.signal_name != "img_c2pa" and not (format_name == "PNG" and s.signal_name == "img_ela")
    )
    ok_w = sum(s.weight for s in signals if s.status == "ok")
    coverage_ratio = min(1.0, (ok_w / expected_w)) if expected_w > 0 else 0.0
    agreement = 1.0 - min(1.0, 2.0 * _weighted_std(signals))
    base_conf = 100.0 * (0.55 * coverage_ratio + 0.45 * agreement)

    penalty = 0.0
    if min(orig_width, orig_height) < thresholds.min_signal_dim:
        penalty += 35.0
        limitations.append(
            (
                f"Image dimensions are too small ({orig_width}x{orig_height} px) to run "
                "pixel-level signals."
            )
            if lang == "en"
            else (
                f"Kích thước ảnh quá nhỏ ({orig_width}x{orig_height} px) nên không chạy được "
                "các tín hiệu phân tích điểm ảnh."
            )
        )
    elif min(orig_width, orig_height) < thresholds.low_res_confidence_dim:
        penalty += 15.0
        limitations.append(
            f"Low image resolution ({orig_width}x{orig_height} px) reduces AI analysis confidence."
            if lang == "en"
            else (
                f"Độ phân giải ảnh thấp ({orig_width}x{orig_height} px) "
                "làm giảm độ tin cậy của phân tích AI."
            )
        )
    if is_animated:
        penalty += 5.0
        limitations.append(
            "Animated multi-frame image; only the first frame was analyzed."
            if lang == "en"
            else "Ảnh động nhiều khung hình; hệ thống chỉ phân tích khung hình đầu tiên."
        )

    error_count = sum(1 for s in signals if s.status == "error")
    if error_count > 0:
        penalty += 10.0 * error_count
        limitations.append(
            f"{error_count} signal(s) failed or timed out; remaining weights were normalized."
            if lang == "en"
            else (
                f"Có {error_count} tín hiệu gặp lỗi kỹ thuật hoặc quá thời gian xử lý; "
                "trọng số đã được chuẩn hóa lại."
            )
        )

    by_name = {s.signal_name: s for s in signals}
    ai_meta_sig = by_name.get("img_ai_metadata_sig")
    if ai_meta_sig and ai_meta_sig.details.get("has_exif") is False:
        penalty += 10.0

    confidence = _clamp(base_conf - penalty, 5.0, 95.0)
    if not has_ai:
        confidence = min(confidence, 20.0)
        limitations.append(
            "Insufficient valid signals to estimate AI generation likelihood."
            if lang == "en"
            else "Không đủ tín hiệu hợp lệ để ước lượng khả năng tạo sinh bởi AI."
        )

    c2pa_sig = by_name.get("img_c2pa")
    no_c2pa = c2pa_sig is None or c2pa_sig.status != "ok"
    no_ai_meta = (
        ai_meta_sig is None or ai_meta_sig.status != "ok" or (ai_meta_sig.value or 0.0) < 0.5
    )
    if no_c2pa and no_ai_meta:
        confidence = min(confidence, 65.0)
        limitations.append(
            "Local pixel analysis lacks C2PA or AI metadata signatures; results are advisory only."
            if lang == "en"
            else (
                "Phân tích ảnh thuần cục bộ không có chữ ký C2PA hoặc chữ ký AI trong metadata "
                "nên khả năng nhận diện ảnh AI chỉ mang tính tham khảo."
            )
        )

    if format_name == "PNG" and not any("PNG" in item for item in limitations):
        limitations.append(
            "Lossless PNG images do not support JPEG Error Level Analysis (ELA)."
            if lang == "en"
            else "Ảnh PNG không nén mất dữ liệu nên tín hiệu mức lỗi nén (ELA) không áp dụng."
        )

    verdict: VerdictLevel
    if ai_prob < 35.0:
        verdict = "low"
    elif ai_prob < 70.0:
        verdict = "medium"
    else:
        verdict = "high"

    return AggregatedResult(
        signals=normalized_signals,
        ai_probability=ai_prob,
        confidence=round(confidence, 2),
        verdict_level=verdict,
        limitations=_dedupe_limitations(limitations),
    )
