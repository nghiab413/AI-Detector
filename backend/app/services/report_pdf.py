"""Generate a safe, printable PDF report from an existing analysis result."""

from datetime import UTC, datetime
from textwrap import wrap

import pymupdf

from app.schemas.analysis import AnalysisResult

_FONT_FILE = "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf"
_FONT_NAME = "AIDetectorSans"
_PAGE_WIDTH = 595
_PAGE_HEIGHT = 842
_MARGIN = 48


def _format_percent(value: float | None) -> str:
    return "—" if value is None else f"{value:.1f}%"


def _format_datetime(value: datetime | None) -> str:
    if value is None:
        return "—"
    return value.astimezone(UTC).strftime("%d/%m/%Y %H:%M UTC")


def _draw_block(
    doc: pymupdf.Document,
    page: pymupdf.Page,
    *,
    text: str,
    y: float,
    font_size: float,
    color: tuple[float, float, float],
) -> tuple[pymupdf.Page, float]:
    """Draw wrapped text, adding pages whenever the block reaches the page bottom."""
    wrapped_lines: list[str] = []
    for raw_line in text.splitlines() or [""]:
        wrapped_lines.extend(wrap(raw_line, width=92, break_long_words=True) or [""])

    line_height = font_size * 1.45
    for line in wrapped_lines:
        if y + line_height > _PAGE_HEIGHT - _MARGIN:
            page = doc.new_page(width=_PAGE_WIDTH, height=_PAGE_HEIGHT)
            y = float(_MARGIN)
        if line:
            page.insert_text(
                (_MARGIN, y + font_size),
                line,
                fontsize=font_size,
                fontname=_FONT_NAME,
                fontfile=_FONT_FILE,
                color=color,
                lineheight=1.35,
            )
        y += line_height
    return page, y


def build_analysis_report_pdf(
    *,
    analysis: AnalysisResult,
    filename: str,
) -> bytes:
    """Build a PDF containing probabilities, evidence, limitations and disclaimer."""
    doc = pymupdf.open()  # type: ignore[no-untyped-call]
    page = doc.new_page(width=_PAGE_WIDTH, height=_PAGE_HEIGHT)
    y: float = float(_MARGIN)

    page, y = _draw_block(
        doc,
        page,
        text="BAO CAO PHAN TICH AIDETECTOR",
        y=y,
        font_size=18,
        color=(0.08, 0.12, 0.22),
    )
    y += 18
    page, y = _draw_block(
        doc,
        page,
        text=f"Ten tep: {filename}\nMa ket qua: {analysis.id}",
        y=y,
        font_size=10,
        color=(0.25, 0.30, 0.40),
    )
    y += 14
    page, y = _draw_block(
        doc,
        page,
        text=(
            f"Thoi gian tao: {_format_datetime(analysis.created_at)}\n"
            f"Thoi gian hoan tat: {_format_datetime(analysis.completed_at)}\n"
            f"Phien ban thuat toan: {analysis.algorithm_version}"
        ),
        y=y,
        font_size=10,
        color=(0.25, 0.30, 0.40),
    )
    y += 18

    page, y = _draw_block(
        doc,
        page,
        text=(
            "KET QUA UOC LUONG\n"
            f"Kha nang do AI tao: {_format_percent(analysis.ai_probability)}\n"
            f"Kha nang da chinh sua: {_format_percent(analysis.manipulation_probability)}\n"
            f"Muc do tin cay: {_format_percent(analysis.confidence)}"
        ),
        y=y,
        font_size=12,
        color=(0.08, 0.12, 0.22),
    )
    y += 18

    if analysis.explanation:
        page, y = _draw_block(
            doc,
            page,
            text=f"GIAI THICH\n{analysis.explanation}",
            y=y,
            font_size=10,
            color=(0.15, 0.20, 0.30),
        )
        y += 18

    if analysis.signals:
        signal_lines = [
            f"- {signal.display_name}: {signal.evidence}"
            for signal in analysis.signals
            if signal.status == "ok"
        ]
        if signal_lines:
            page, y = _draw_block(
                doc,
                page,
                text="TIN HIEU CHINH\n" + "\n".join(signal_lines),
                y=y,
                font_size=9,
                color=(0.15, 0.20, 0.30),
            )
            y += 18

    if analysis.limitations:
        page, y = _draw_block(
            doc,
            page,
            text="GIOI HAN\n" + "\n".join(f"- {item}" for item in analysis.limitations),
            y=y,
            font_size=9,
            color=(0.15, 0.20, 0.30),
        )
        y += 18

    _draw_block(
        doc,
        page,
        text=f"CANH BAO\n{analysis.disclaimer}",
        y=y,
        font_size=9,
        color=(0.55, 0.30, 0.05),
    )

    pdf_bytes = bytes(doc.tobytes())  # type: ignore[no-untyped-call]
    doc.close()  # type: ignore[no-untyped-call]
    return pdf_bytes
