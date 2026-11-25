"""Parameterized unit tests for the unified pure deterministic signal aggregator (Phase 7)."""

import math

import pytest

from app.forensics.base import DISCLAIMER_VI, SignalAxis, SignalResult, SignalStatus
from app.services.scoring import AggregationContext, aggregate_signals


def _mk(
    name: str,
    *,
    axis: SignalAxis = "ai",
    value: float | None = 0.5,
    weight: float = 0.25,
    status: SignalStatus = "ok",
) -> SignalResult:
    return SignalResult(
        signal_name=name,
        display_name=name,
        target_axis=axis,
        value=value,
        weight=weight,
        status=status,
        evidence="Tín hiệu kiểm thử.",
    )


@pytest.mark.parametrize(
    ("signals", "exp_ai", "exp_manip", "exp_verdict"),
    [
        # All high signals -> 100.0, verdict=high
        (
            [
                _mk("s1", axis="ai", value=1.0, weight=0.4),
                _mk("s2", axis="manipulation", value=1.0, weight=0.5),
            ],
            100.0,
            100.0,
            "high",
        ),
        # All low signals -> 0.0, verdict=low
        (
            [
                _mk("s1", axis="ai", value=0.0, weight=0.4),
                _mk("s2", axis="manipulation", value=0.0, weight=0.5),
            ],
            0.0,
            0.0,
            "low",
        ),
        # Weighted average normalization across unequal weights
        (
            [
                _mk("a1", axis="ai", value=0.8, weight=0.3),
                _mk("a2", axis="ai", value=0.2, weight=0.1),
                _mk("m1", axis="manipulation", value=0.4, weight=0.5),
            ],
            65.0,
            40.0,
            "medium",
        ),
        # Missing/n/a/error signals -> remaining ok signals re-normalized cleanly
        (
            [
                _mk("a_ok", axis="ai", value=0.8, weight=0.2),
                _mk("a_na", axis="ai", value=None, weight=0.3, status="n/a"),
                _mk("a_err", axis="ai", value=None, weight=0.4, status="error"),
                _mk("m_ok", axis="manipulation", value=0.2, weight=0.3),
            ],
            80.0,
            20.0,
            "high",
        ),
        # Zero-weight signals ignored cleanly (no division by zero)
        (
            [
                _mk("a_zero", axis="ai", value=1.0, weight=0.0),
                _mk("a_real", axis="ai", value=0.2, weight=0.5),
                _mk("m_zero", axis="manipulation", value=1.0, weight=0.0),
            ],
            20.0,
            0.0,
            "low",
        ),
        # Empty signals list -> 0.0 on both axes, low verdict, low confidence
        ([], 0.0, 0.0, "low"),
        # Both-axis signal contributes to both ai and manipulation
        (
            [_mk("both_sig", axis="both", value=0.75, weight=0.5)],
            75.0,
            75.0,
            "high",
        ),
    ],
)
def test_aggregator_matrix_cases(
    signals: list[SignalResult],
    exp_ai: float,
    exp_manip: float,
    exp_verdict: str,
) -> None:
    """Parameterized matrix verifies exact weighted scoring, normalization, and bounds."""
    res = aggregate_signals(
        signals, file_category="docx", context=AggregationContext(word_count=300)
    )
    assert res.ai_probability == exp_ai
    assert res.manipulation_probability == exp_manip
    assert res.verdict_level == exp_verdict
    assert 0.0 <= res.ai_probability <= 100.0
    assert 0.0 <= res.manipulation_probability <= 100.0
    assert 5.0 <= res.confidence <= 95.0
    assert res.disclaimer == DISCLAIMER_VI


@pytest.mark.parametrize(
    ("bad_value", "bad_weight", "bad_status"),
    [
        (-0.01, 0.2, "ok"),
        (1.01, 0.2, "ok"),
        (math.nan, 0.2, "ok"),
        (math.inf, 0.2, "ok"),
        (None, 0.2, "ok"),
        (0.5, -0.1, "ok"),
        (0.5, 1.5, "ok"),
        (0.5, math.nan, "ok"),
        (0.4, 0.2, "error"),
        (0.4, 0.2, "n/a"),
    ],
)
def test_aggregator_rejects_out_of_range_or_inconsistent_signals(
    bad_value: float | None,
    bad_weight: float,
    bad_status: SignalStatus,
) -> None:
    """Out-of-range values/weights or status/value mismatches raise ValueError."""
    bypassed = SignalResult.model_construct(
        signal_name="bad_sig",
        display_name="Bad",
        target_axis="ai",
        value=bad_value,
        weight=bad_weight,
        effective_weight=0.0,
        status=bad_status,
        evidence="bad",
        details={},
        duration_ms=0,
        limitations=[],
    )
    with pytest.raises(ValueError):
        aggregate_signals([bypassed], file_category="pdf")


def test_aggregator_monotonicity_and_context_penalties() -> None:
    """Increasing active signal value never lowers probability; penalties lower confidence."""
    prev_ai = -1.0
    for step in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        res = aggregate_signals(
            [
                _mk("s1", axis="ai", value=step, weight=0.3),
                _mk("s2", axis="ai", value=0.3, weight=0.2),
                _mk("m1", axis="manipulation", value=0.2, weight=0.3),
            ],
            file_category="docx",
            context=AggregationContext(word_count=500),
        )
        assert res.ai_probability >= prev_ai
        prev_ai = res.ai_probability

    # Short text (< 150 words) lowers confidence and appends limitation
    long_doc = aggregate_signals(
        [
            _mk("a1", axis="ai", value=0.5, weight=0.4),
            _mk("m1", axis="manipulation", value=0.5, weight=0.4),
        ],
        file_category="docx",
        context=AggregationContext(word_count=400),
    )
    short_doc = aggregate_signals(
        [
            _mk("a1", axis="ai", value=0.5, weight=0.4),
            _mk("m1", axis="manipulation", value=0.5, weight=0.4),
        ],
        file_category="docx",
        context=AggregationContext(word_count=40),
    )
    assert short_doc.confidence < long_doc.confidence
    assert any("150" in lim for lim in short_doc.limitations)

    # Error signal reduces confidence vs healthy run
    err_doc = aggregate_signals(
        [
            _mk("a1", axis="ai", value=0.5, weight=0.4),
            _mk("a2", axis="ai", value=None, weight=0.4, status="error"),
            _mk("m1", axis="manipulation", value=0.5, weight=0.4),
        ],
        file_category="docx",
        context=AggregationContext(word_count=400),
    )
    assert err_doc.confidence < long_doc.confidence

    # Determinism check
    r1 = aggregate_signals(
        [_mk("a1", value=0.37), _mk("m1", axis="manipulation", value=0.61)], file_category="pdf"
    )
    r2 = aggregate_signals(
        [_mk("a1", value=0.37), _mk("m1", axis="manipulation", value=0.61)], file_category="pdf"
    )
    assert r1 == r2
