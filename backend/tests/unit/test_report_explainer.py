"""Unit tests for DeepSeek JSON-signals report explainer & deterministic fallback (Phase 8)."""

from app.forensics.base import SignalResult
from app.services.deepseek import (
    DeepSeekInvalidOutputError,
    DeepSeekTimeoutError,
    DeepSeekUpstreamError,
    FakeDeepSeekClient,
)
from app.services.report_explainer import (
    build_default_remediation,
    build_fallback_report,
    generate_report_explanation,
)


def _sample_signals() -> list[SignalResult]:
    return [
        SignalResult(
            signal_name="img_ela",
            display_name="Phân tích mức sai lệch nén ảnh (ELA)",
            target_axis="manipulation",
            value=0.86,
            weight=0.28,
            effective_weight=0.42,
            status="ok",
            evidence="Vùng trung tâm có sai lệch nén cao rõ rệt so với nền.",
            details={"p98_zscore": 5.2},
        ),
        SignalResult(
            signal_name="img_noise_inconsistency",
            display_name="Độ đồng nhất nhiễu cảm biến theo vùng",
            target_axis="manipulation",
            value=0.78,
            weight=0.22,
            effective_weight=0.33,
            status="ok",
            evidence="Độ nhiễu hạt khác biệt giữa vùng ghép và nền.",
        ),
        SignalResult(
            signal_name="img_ai_metadata_sig",
            display_name="Chữ ký công cụ AI trong siêu dữ liệu",
            target_axis="ai",
            value=0.0,
            weight=0.10,
            effective_weight=0.22,
            status="ok",
            evidence="Không thấy chữ ký công cụ tạo ảnh AI trong EXIF.",
        ),
    ]


async def test_explainer_sends_only_wrapped_json_signals_and_validates_output() -> None:
    """Explainer sends compact JSON signals inside nonce tags (never pixels/S3 keys)."""
    fake = FakeDeepSeekClient()
    out, used_fallback = await generate_report_explanation(
        deepseek_client=fake,
        file_category="image",
        ai_probability=12.0,
        manipulation_probability=78.5,
        confidence=66.0,
        verdict_level="high",
        signals=_sample_signals(),
        limitations=["Thiếu C2PA."],
        user_id="user-1",
    )
    assert used_fallback is False
    assert len(fake.calls) == 1
    sys_msg = fake.calls[0].messages[0].content
    usr_msg = fake.calls[0].messages[1].content
    assert "<<<UNTRUSTED_CONTENT_" in sys_msg
    assert "<<<UNTRUSTED_CONTENT_" in usr_msg
    assert "img_ela" in usr_msg
    assert "users/" not in usr_msg
    assert len(out.explanation) >= 20
    assert len(out.remediation) >= 1


async def test_explainer_falls_back_gracefully_on_deepseek_errors() -> None:
    """Upstream 500, timeout, invalid JSON, or None client always yields deterministic fallback."""
    for client in (
        None,
        FakeDeepSeekClient(error_to_raise=DeepSeekUpstreamError("503", status_code=503)),
        FakeDeepSeekClient(error_to_raise=DeepSeekTimeoutError("timeout")),
        FakeDeepSeekClient(error_to_raise=DeepSeekInvalidOutputError("bad json")),
    ):
        out, used_fallback = await generate_report_explanation(
            deepseek_client=client,
            file_category="image",
            ai_probability=10.0,
            manipulation_probability=74.0,
            confidence=64.0,
            verdict_level="high",
            signals=_sample_signals(),
            limitations=[],
        )
        assert used_fallback is True
        assert "74.0%" in out.explanation
        assert "ELA" in out.explanation
        assert any("gốc" in step.title.lower() for step in out.remediation)


def test_remediation_covers_image_ai_document_and_low_risk_branches() -> None:
    """Default remediation selects relevant Vietnamese verification steps per category & risk."""
    img_ai = build_default_remediation(
        file_category="image", ai_probability=68.0, manipulation_probability=15.0
    )
    assert any("c2pa" in s.title.lower() or "ai" in s.title.lower() for s in img_ai)

    doc_high = build_default_remediation(
        file_category="docx", ai_probability=72.0, manipulation_probability=48.0
    )
    assert any("phiên bản" in s.title.lower() for s in doc_high)
    assert any("tác giả" in s.title.lower() for s in doc_high)

    low_risk = build_fallback_report(
        file_category="pdf",
        ai_probability=12.0,
        manipulation_probability=8.0,
        confidence=75.0,
        verdict_level="low",
        signals=[],
    )
    assert "thấp" in low_risk.explanation.lower()
    assert len(low_risk.remediation) >= 2
