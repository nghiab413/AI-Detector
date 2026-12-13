"""Deterministic AI Disclosure consistency evaluation (HTTP-agnostic domain logic)."""

from datetime import datetime
from typing import cast

from app.schemas.analysis import AiDisclosureComparisonOut
from app.schemas.file import AiDisclosureLevel, DisclosureAlignmentStatus

_LOW_CONFIDENCE_THRESHOLD = 40.0
_NONE_MISMATCH_HIGH = 70.0
_NONE_MISMATCH_MODERATE = 50.0
_GRAMMAR_MISMATCH_HIGH = 80.0
_GRAMMAR_MISMATCH_MODERATE = 65.0


def evaluate_disclosure_alignment(
    *,
    level: AiDisclosureLevel | None,
    ai_probability: float | None,
    confidence: float | None,
) -> DisclosureAlignmentStatus:
    """Compare author-declared AI usage against probabilistic AI estimation.

    Never alters `ai_probability` and conservatively returns `low_confidence`
    when signal confidence is too low to flag a mismatch.
    """
    if level is None:
        return "not_disclosed"
    if ai_probability is None:
        return "pending_analysis"
    if confidence is not None and confidence < _LOW_CONFIDENCE_THRESHOLD:
        return "low_confidence"

    if level == "none":
        if ai_probability >= _NONE_MISMATCH_HIGH:
            return "mismatch_high"
        if ai_probability >= _NONE_MISMATCH_MODERATE:
            return "mismatch_moderate"
        return "consistent"

    if level == "grammar_only":
        if ai_probability >= _GRAMMAR_MISMATCH_HIGH:
            return "mismatch_high"
        if ai_probability >= _GRAMMAR_MISMATCH_MODERATE:
            return "mismatch_moderate"
        return "consistent"

    # outline_brainstorm, assisted_draft, co_authored openly declare AI assistance
    return "consistent"


def build_disclosure_comparison(
    *,
    level: str | None,
    tools: str | None,
    note: str | None,
    disclosed_at: datetime | None,
    ai_probability: float | None,
    confidence: float | None,
) -> AiDisclosureComparisonOut:
    """Build structured disclosure-vs-detection comparison DTO for analysis responses."""
    typed_level = cast(AiDisclosureLevel | None, level)
    alignment = evaluate_disclosure_alignment(
        level=typed_level,
        ai_probability=ai_probability,
        confidence=confidence,
    )
    return AiDisclosureComparisonOut(
        level=typed_level,
        tools=tools,
        note=note,
        disclosed_at=disclosed_at,
        alignment_status=alignment,
    )
