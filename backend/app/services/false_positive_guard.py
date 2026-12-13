"""Deterministic False-Positive Guard for AI-only analyses (HTTP-agnostic)."""

from collections.abc import Sequence

from app.schemas.analysis import (
    FalsePositiveFactorOut,
    FalsePositiveGuardOut,
    FalsePositiveRiskLevel,
    SignalOut,
)
from app.schemas.file import FileCategory

_CONFIDENCE_HIGH_RISK = 30.0
_CONFIDENCE_MED_RISK = 45.0
_SPREAD_HIGH_RISK = 0.65
_SPREAD_MED_RISK = 0.45
_SHORT_TEXT_HIGH_CHARS = 500
_SHORT_TEXT_MED_CHARS = 1200
_SHORT_WORDS_HIGH = 80
_SHORT_WORDS_MED = 200
_GRAY_ZONE_LOW = 40.0
_GRAY_ZONE_HIGH = 75.0


def _extract_int(mapping: dict[str, object] | None, key: str) -> int | None:
    if not isinstance(mapping, dict):
        return None
    raw = mapping.get(key)
    if isinstance(raw, bool):
        return None
    if isinstance(raw, int):
        return raw
    if isinstance(raw, float):
        return int(raw)
    return None


def _check_confidence_and_signals(
    *, confidence: float | None, signals: Sequence[SignalOut]
) -> list[FalsePositiveFactorOut]:
    factors: list[FalsePositiveFactorOut] = []

    if confidence is not None and confidence < _CONFIDENCE_MED_RISK:
        sev: FalsePositiveRiskLevel = "high" if confidence < _CONFIDENCE_HIGH_RISK else "medium"
        factors.append(
            FalsePositiveFactorOut(
                code="low_signal_confidence",
                severity=sev,
                metric=f"{confidence:.1f}%",
            )
        )

    ok_values = [s.value for s in signals if s.status == "ok" and s.value is not None]
    if len(ok_values) >= 2:
        spread = max(ok_values) - min(ok_values)
        if spread >= _SPREAD_MED_RISK:
            sev = "high" if spread >= _SPREAD_HIGH_RISK else "medium"
            factors.append(
                FalsePositiveFactorOut(
                    code="conflicting_signals",
                    severity=sev,
                    metric=f"{spread * 100:.0f}%",
                )
            )

    if signals:
        non_ok = sum(1 for s in signals if s.status != "ok")
        if non_ok * 2 >= len(signals):
            factors.append(
                FalsePositiveFactorOut(
                    code="partial_signal_coverage",
                    severity="medium",
                    metric=f"{len(signals) - non_ok}/{len(signals)}",
                )
            )
    return factors


def _check_document_factors(
    *,
    ai_probability: float | None,
    signals: Sequence[SignalOut],
    extracted_meta: dict[str, object] | None,
) -> list[FalsePositiveFactorOut]:
    factors: list[FalsePositiveFactorOut] = []
    by_name = {s.signal_name: s for s in signals}

    word_count: int | None = None
    for sig_name in ("txt_burstiness", "txt_lexical_diversity"):
        sig = by_name.get(sig_name)
        if sig is not None:
            word_count = _extract_int(sig.details, "word_count")
            if word_count is not None:
                break

    text_len = _extract_int(extracted_meta, "full_text_length")
    if word_count is not None and word_count < _SHORT_WORDS_MED:
        sev: FalsePositiveRiskLevel = "high" if word_count < _SHORT_WORDS_HIGH else "medium"
        factors.append(
            FalsePositiveFactorOut(
                code="short_text_sample",
                severity=sev,
                metric=f"{word_count} words",
            )
        )
    elif word_count is None and text_len is not None and text_len < _SHORT_TEXT_MED_CHARS:
        sev = "high" if text_len < _SHORT_TEXT_HIGH_CHARS else "medium"
        factors.append(
            FalsePositiveFactorOut(
                code="short_text_sample",
                severity=sev,
                metric=f"{text_len} chars",
            )
        )

    tmpl = by_name.get("txt_template_markers")
    judge = by_name.get("txt_deepseek_judge")
    judge_low_or_absent = (
        judge is None or judge.status != "ok" or (judge.value is not None and judge.value < 0.55)
    )
    if (
        ai_probability is not None
        and ai_probability >= 50.0
        and tmpl is not None
        and tmpl.status == "ok"
        and tmpl.value is not None
        and tmpl.value >= 0.70
        and judge_low_or_absent
    ):
        factors.append(
            FalsePositiveFactorOut(
                code="formal_academic_style",
                severity="medium",
                metric=f"{tmpl.value * 100:.0f}%",
            )
        )
    return factors


def _check_image_factors(
    *,
    signals: Sequence[SignalOut],
    extracted_meta: dict[str, object] | None,
) -> list[FalsePositiveFactorOut]:
    by_name = {s.signal_name: s for s in signals}
    meta_sig = by_name.get("img_ai_metadata_sig")
    if meta_sig is not None and isinstance(meta_sig.details, dict):
        matched = meta_sig.details.get("matched_tools")
        has_exif = meta_sig.details.get("has_exif")
        if has_exif is False and not matched:
            return [
                FalsePositiveFactorOut(
                    code="stripped_image_metadata",
                    severity="medium",
                    metric="EXIF: 0",
                )
            ]

    if isinstance(extracted_meta, dict):
        exif_summary = extracted_meta.get("exif_summary")
        if isinstance(exif_summary, dict) and len(exif_summary) == 0:
            return [
                FalsePositiveFactorOut(
                    code="stripped_image_metadata",
                    severity="medium",
                    metric="EXIF: 0",
                )
            ]
    return []


def evaluate_false_positive_guard(
    *,
    file_category: FileCategory | None,
    ai_probability: float | None,
    confidence: float | None,
    signals: Sequence[SignalOut],
    extracted_meta: dict[str, object] | None = None,
) -> FalsePositiveGuardOut:
    """Assess false-positive risk factors without altering `ai_probability`."""
    factors = _check_confidence_and_signals(confidence=confidence, signals=signals)
    if file_category in ("pdf", "docx"):
        factors.extend(
            _check_document_factors(
                ai_probability=ai_probability,
                signals=signals,
                extracted_meta=extracted_meta,
            )
        )
    elif file_category == "image":
        factors.extend(
            _check_image_factors(
                signals=signals,
                extracted_meta=extracted_meta,
            )
        )

    has_high = any(f.severity == "high" for f in factors)
    risk_level: FalsePositiveRiskLevel
    if has_high or len(factors) >= 3:
        risk_level = "high"
    elif len(factors) >= 1:
        risk_level = "medium"
    else:
        risk_level = "low"

    in_gray_zone = (
        ai_probability is not None and _GRAY_ZONE_LOW <= ai_probability <= _GRAY_ZONE_HIGH
    )
    review_recommended = risk_level in ("medium", "high") or in_gray_zone
    return FalsePositiveGuardOut(
        risk_level=risk_level,
        review_recommended=review_recommended,
        factors=factors,
    )
