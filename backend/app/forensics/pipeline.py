"""Asynchronous isolated runner for pure-local image forensics signals."""

import asyncio
import time
from collections.abc import Sequence

import structlog

from app.core.i18n import normalize_locale
from app.forensics.aggregator import aggregate_image_signals
from app.forensics.base import (
    DerivedOverlay,
    ForensicsSignal,
    ForensicsThresholds,
    ImageForensicsContext,
    ImageForensicsReport,
    SignalOutcome,
    SignalResult,
    get_disclaimer,
    load_forensics_context,
)
from app.forensics.c2pa import C2paSignal
from app.forensics.ela import ElaSignal
from app.forensics.frequency import FrequencySpectrumSignal
from app.forensics.metadata import AiMetadataSignatureSignal, extract_structured_exif_tree

logger = structlog.get_logger(__name__)


def default_image_signals() -> list[ForensicsSignal]:
    """Return the deterministic ordered set of v2 AI-only image forensics signals."""
    return [
        AiMetadataSignatureSignal(),
        C2paSignal(),
        ElaSignal(),
        FrequencySpectrumSignal(),
    ]


async def _run_single_signal(
    signal: ForensicsSignal,
    ctx: ImageForensicsContext,
    thresholds: ForensicsThresholds,
    timeout_seconds: float,
) -> SignalOutcome:
    """Execute one forensics signal with hard timeout; errors never abort the pipeline."""
    started = time.perf_counter()
    try:
        outcome = await asyncio.wait_for(
            asyncio.to_thread(signal.analyze, ctx, thresholds),
            timeout=timeout_seconds,
        )
        elapsed_ms = max(0, int((time.perf_counter() - started) * 1000))
        updated_sig = outcome.signal.model_copy(update={"duration_ms": elapsed_ms})
        return SignalOutcome(signal=updated_sig, overlay=outcome.overlay)
    except TimeoutError:
        elapsed_ms = max(0, int((time.perf_counter() - started) * 1000))
        logger.warning(
            "forensics_signal_timeout",
            signal_name=signal.signal_name,
            duration_ms=elapsed_ms,
        )
        return SignalOutcome(
            signal=SignalResult(
                signal_name=signal.signal_name,
                display_name=signal.display_name,
                target_axis=signal.target_axis,
                value=None,
                weight=signal.default_weight,
                status="error",
                evidence=(
                    "Tín hiệu này vượt quá thời gian xử lý cho phép nên đã được bỏ qua; "
                    "trọng số tự động chuyển sang các tín hiệu còn lại."
                ),
                details={"error_type": "TimeoutError"},
                duration_ms=elapsed_ms,
            )
        )
    except Exception as exc:
        elapsed_ms = max(0, int((time.perf_counter() - started) * 1000))
        logger.warning(
            "forensics_signal_error",
            signal_name=signal.signal_name,
            error_type=type(exc).__name__,
            duration_ms=elapsed_ms,
        )
        return SignalOutcome(
            signal=SignalResult(
                signal_name=signal.signal_name,
                display_name=signal.display_name,
                target_axis=signal.target_axis,
                value=None,
                weight=signal.default_weight,
                status="error",
                evidence=(
                    "Không thể chạy tín hiệu này trên định dạng ảnh hiện tại; "
                    "các tín hiệu khác vẫn tiếp tục đánh giá bình thường."
                ),
                details={"error_type": type(exc).__name__},
                duration_ms=elapsed_ms,
            )
        )


async def run_image_forensics(
    image_bytes: bytes,
    *,
    signals: Sequence[ForensicsSignal] | None = None,
    thresholds: ForensicsThresholds | None = None,
    per_signal_timeout: float = 8.0,
    total_timeout: float = 25.0,
    max_working_dim: int = 2048,
    output_language: str = "vi",
) -> ImageForensicsReport:
    """Run all local image forensics signals with isolation, timeouts, and pure aggregation."""
    lang = normalize_locale(output_language)
    pipeline_start = time.perf_counter()
    active_thresholds = thresholds or ForensicsThresholds()
    active_signals = list(signals) if signals is not None else default_image_signals()

    ctx = await asyncio.to_thread(
        load_forensics_context, image_bytes, max_working_dim=max_working_dim
    )

    signal_results: list[SignalResult] = []
    overlays: list[DerivedOverlay] = []

    for sig in active_signals:
        elapsed_total = time.perf_counter() - pipeline_start
        remaining = total_timeout - elapsed_total
        if remaining <= 0.05:
            signal_results.append(
                SignalResult(
                    signal_name=sig.signal_name,
                    display_name=sig.display_name,
                    target_axis=sig.target_axis,
                    value=None,
                    weight=sig.default_weight,
                    status="error",
                    evidence=(
                        "Total image analysis time limit exceeded."
                        if lang == "en"
                        else "Hết giới hạn thời gian tổng của phiên phân tích ảnh."
                    ),
                    details={"error_type": "PipelineTimeout"},
                    duration_ms=0,
                )
            )
            continue

        effective_timeout = min(per_signal_timeout, remaining)
        outcome = await _run_single_signal(sig, ctx, active_thresholds, effective_timeout)
        signal_results.append(outcome.signal)
        if outcome.overlay is not None:
            overlays.append(outcome.overlay)

    aggregated = aggregate_image_signals(
        signal_results,
        orig_width=ctx.orig_width,
        orig_height=ctx.orig_height,
        is_animated=ctx.is_animated,
        format_name=ctx.format_name,
        thresholds=active_thresholds,
        output_language=lang,
    )
    exif_tree = await asyncio.to_thread(
        extract_structured_exif_tree,
        image_bytes,
        png_text_chunks=ctx.png_text_chunks,
        dimensions=(ctx.orig_width, ctx.orig_height),
        color_mode=ctx.original_mode,
    )
    total_ms = max(0, int((time.perf_counter() - pipeline_start) * 1000))
    return ImageForensicsReport(
        signals=aggregated.signals,
        overlays=overlays,
        ai_probability=aggregated.ai_probability,
        confidence=aggregated.confidence,
        verdict_level=aggregated.verdict_level,
        limitations=aggregated.limitations,
        disclaimer=get_disclaimer(lang),
        exif_tree=exif_tree,
        total_duration_ms=total_ms,
    )
