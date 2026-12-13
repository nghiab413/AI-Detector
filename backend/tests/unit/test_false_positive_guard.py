"""Unit tests for False-Positive Guard contextual caveat assessment."""

from app.schemas.analysis import SignalOut, SignalStatus
from app.services.false_positive_guard import evaluate_false_positive_guard


def _sig(
    name: str,
    value: float | None,
    *,
    status: SignalStatus = "ok",
    details: dict[str, object] | None = None,
) -> SignalOut:
    return SignalOut(
        signal_name=name,
        display_name=name,
        target_axis="ai",
        value=value,
        weight=0.25,
        effective_weight=0.25 if status == "ok" else 0.0,
        status=status,
        evidence="test",
        details=details or {},
    )


def test_clean_document_returns_low_risk() -> None:
    """Adequate length, high confidence, and agreeing signals yield low false-positive risk."""
    guard = evaluate_false_positive_guard(
        file_category="pdf",
        ai_probability=18.0,
        confidence=85.0,
        signals=[
            _sig("txt_burstiness", 0.2, details={"word_count": 650}),
            _sig("txt_lexical_diversity", 0.15),
            _sig("txt_deepseek_judge", 0.22),
        ],
        extracted_meta={"full_text_length": 4200},
    )
    assert guard.risk_level == "low"
    assert guard.review_recommended is False
    assert guard.factors == []


def test_short_text_and_low_confidence_escalate_to_high_risk() -> None:
    """Short document (< 80 words) and low confidence flag high risk and review recommendation."""
    guard = evaluate_false_positive_guard(
        file_category="docx",
        ai_probability=78.0,
        confidence=28.0,
        signals=[
            _sig("txt_burstiness", 0.8, details={"word_count": 55}),
            _sig("txt_deepseek_judge", None, status="error"),
        ],
    )
    codes = {f.code for f in guard.factors}
    assert "low_signal_confidence" in codes
    assert "short_text_sample" in codes
    assert "partial_signal_coverage" in codes
    assert guard.risk_level == "high"
    assert guard.review_recommended is True


def test_conflicting_signals_and_formal_academic_style() -> None:
    """Wide spread between signals and high template markers trigger both caveats."""
    guard = evaluate_false_positive_guard(
        file_category="pdf",
        ai_probability=62.0,
        confidence=65.0,
        signals=[
            _sig("txt_template_markers", 0.90),
            _sig("txt_deepseek_judge", 0.20),
            _sig("txt_burstiness", 0.50, details={"word_count": 500}),
        ],
    )
    codes = {f.code for f in guard.factors}
    assert "conflicting_signals" in codes
    assert "formal_academic_style" in codes
    assert guard.risk_level == "high"
    assert guard.review_recommended is True


def test_stripped_image_metadata_flagged_when_no_ai_signature() -> None:
    """Image without EXIF and without AI generator tags triggers stripped_image_metadata."""
    guard = evaluate_false_positive_guard(
        file_category="image",
        ai_probability=68.0,
        confidence=60.0,
        signals=[
            _sig(
                "img_ai_metadata_sig",
                0.15,
                details={"has_exif": False, "matched_tools": []},
            ),
            _sig("img_frequency_spectrum", 0.55),
        ],
    )
    assert [f.code for f in guard.factors] == ["stripped_image_metadata"]
    assert guard.risk_level == "medium"
    assert guard.review_recommended is True


def test_gray_zone_recommends_review_even_with_low_fp_risk() -> None:
    """AI probability in the 40-75% gray zone still recommends human review."""
    guard = evaluate_false_positive_guard(
        file_category="pdf",
        ai_probability=55.0,
        confidence=82.0,
        signals=[
            _sig("txt_burstiness", 0.52, details={"word_count": 900}),
            _sig("txt_deepseek_judge", 0.58),
        ],
    )
    assert guard.risk_level == "low"
    assert guard.review_recommended is True
