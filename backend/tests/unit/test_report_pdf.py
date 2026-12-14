"""PDF report generation tests."""

from datetime import UTC, datetime
from uuid import uuid4

import pymupdf

from app.schemas.analysis import AnalysisResult, SignalOut
from app.services.report_pdf import build_analysis_report_pdf


def test_build_analysis_report_pdf_returns_valid_pdf() -> None:
    analysis = AnalysisResult(
        id=uuid4(),
        file_id=uuid4(),
        status="done",
        progress=100,
        algorithm_version="v1.0.0",
        ai_probability=72.5,
        manipulation_probability=35.0,
        confidence=80.0,
        verdict_level="medium",
        disclaimer="Kết quả chỉ mang tính tham khảo.",
        signals=[
            SignalOut(
                signal_name=f"signal-{index}",
                display_name=f"Tín hiệu kỹ thuật {index}",
                target_axis="both",
                value=0.5,
                weight=0.5,
                effective_weight=0.5,
                status="ok",
                evidence="Bằng chứng rất dài " * 8,
            )
            for index in range(30)
        ],
        explanation="Kết quả thử nghiệm.",
        remediation=[],
        limitations=["Dữ liệu thử nghiệm."],
        suspicious_spans=[],
        artifacts=[],
        error_code=None,
        created_at=datetime.now(UTC),
        completed_at=datetime.now(UTC),
    )

    pdf_bytes = build_analysis_report_pdf(
        analysis=analysis,
        filename="sample-image.jpg",
    )

    assert pdf_bytes.startswith(b"%PDF")
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as document:
        assert document.page_count >= 2
        assert "BAO CAO PHAN TICH AIDETECTOR" in "".join(
            page.get_text() for page in document
        )
