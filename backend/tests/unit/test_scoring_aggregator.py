"""Parameterized unit tests for the unified pure deterministic AI-only signal aggregator (v2)."""

import math

import pytest

from app.forensics.base import DISCLAIMER_VI, SignalResult, SignalStatus
from app.services.scoring import AggregationContext, aggregate_signals


def _mk(
    name: str,
    *,
    value: float | None = 0.5,
    weight: float = 0.25,
    status: SignalStatus = "ok",
) -> SignalResult:
    return SignalResult(
        signal_name=name,
        display_name=name,
        target_axis="ai",
        value=value,
        weight=weight,
        status=status,
        evidence="Tín hiệu kiểm thử AI.",
    )


@pytest.mark.parametrize(
    ("signals", "exp_ai", "exp_verdict"),
    [
        # All high signals -> 100.0, verdict=high
        ([_mk("s1", value=1.0, weight=0.4), _mk("s2", value=1.0, weight=0.6)], 100.0, "high"),
        # All low signals -> 0.0, verdict=low
        ([_mk("s1", value=0.0, weight=0.4), _mk("s2", value=0.0, weight=0.6)], 0.0, "low"),
        # Weighted average normalization across unequal weights: (0.3*0.8 + 0.1*0.2)/0.4 = 0.65
        ([_mk("a1", value=0.8, weight=0.3), _mk("a2", value=0.2, weight=0.1)], 65.0, "medium"),
        # Missing/n/a/error signals -> remaining ok signals re-normalized cleanly to sum 1.0
        (
            [
                _mk("a_ok", value=0.8, weight=0.2),
                _mk("a_na", value=None, weight=0.3, status="n/a"),
                _mk("a_err", value=None, weight=0.4, status="error"),
            ],
            80.0,
            "high",
        ),
        # Zero-weight signals ignored cleanly (no division by zero)
        ([_mk("a_zero", value=1.0, weight=0.0), _mk("a_real", value=0.2, weight=0.5)], 20.0, "low"),
        # Empty signals list -> 0.0, low verdict, low confidence
        ([], 0.0, "low"),
    ],
)
def test_aggregator_matrix_cases(
    signals: list[SignalResult],
    exp_ai: float,
    exp_verdict: str,
) -> None:
    """Parameterized matrix verifies exact weighted scoring, normalization, and bounds."""
    res = aggregate_signals(
        signals, file_category="docx", context=AggregationContext(word_count=300)
    )
    assert not hasattr(res, "manipulation_probability")
    assert res.ai_probability == exp_ai
    assert res.verdict_level == exp_verdict
    assert 0.0 <= res.ai_probability <= 100.0
    assert 5.0 <= res.confidence <= 95.0
    assert res.disclaimer == DISCLAIMER_VI

    ok_active = [s for s in res.signals if s.status == "ok" and s.weight > 0.0]
    if ok_active:
        assert abs(sum(s.effective_weight for s in ok_active) - 1.0) < 0.005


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


def test_aggregator_rejects_non_ai_target_axis() -> None:
    """Any bypassed signal attempting to pass target_axis='manipulation' raises ValueError."""
    bypassed = SignalResult.model_construct(
        signal_name="legacy_manip",
        display_name="Legacy",
        target_axis="manipulation",  # type: ignore[arg-type]
        value=0.5,
        weight=0.2,
        effective_weight=0.0,
        status="ok",
        evidence="legacy",
        details={},
        duration_ms=0,
        limitations=[],
    )
    with pytest.raises(ValueError, match="target_axis='ai'"):
        aggregate_signals([bypassed], file_category="image")


def test_aggregator_monotonicity_and_context_penalties() -> None:
    """Increasing active signal value never lowers probability; penalties lower confidence."""
    prev_ai = -1.0
    for step in (0.0, 0.2, 0.4, 0.6, 0.8, 1.0):
        res = aggregate_signals(
            [_mk("s1", value=step, weight=0.3), _mk("s2", value=0.3, weight=0.2)],
            file_category="docx",
            context=AggregationContext(word_count=500),
        )
        assert res.ai_probability >= prev_ai
        prev_ai = res.ai_probability

    long_doc = aggregate_signals(
        [_mk("a1", value=0.5, weight=0.4), _mk("a2", value=0.5, weight=0.4)],
        file_category="docx",
        context=AggregationContext(word_count=400),
    )
    short_doc = aggregate_signals(
        [_mk("a1", value=0.5, weight=0.4), _mk("a2", value=0.5, weight=0.4)],
        file_category="docx",
        context=AggregationContext(word_count=40),
    )
    assert short_doc.confidence < long_doc.confidence
    assert any("150" in lim for lim in short_doc.limitations)

    err_doc = aggregate_signals(
        [
            _mk("a1", value=0.5, weight=0.4),
            _mk("a2", value=None, weight=0.4, status="error"),
        ],
        file_category="docx",
        context=AggregationContext(word_count=400),
    )
    assert err_doc.confidence < long_doc.confidence

    r1 = aggregate_signals([_mk("a1", value=0.37), _mk("a2", value=0.61)], file_category="pdf")
    r2 = aggregate_signals([_mk("a1", value=0.37), _mk("a2", value=0.61)], file_category="pdf")
    assert r1 == r2
