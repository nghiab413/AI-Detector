"""Pure-Python ReportLab PDF + QR verification report generator (zero HTML-to-PDF SSRF)."""

import hashlib
import hmac
import io
import re
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape as xml_escape

import qrcode
from reportlab.lib import colors
from reportlab.lib.pagesizes import A4
from reportlab.lib.styles import ParagraphStyle, getSampleStyleSheet
from reportlab.lib.units import mm
from reportlab.pdfbase import pdfmetrics
from reportlab.pdfbase.ttfonts import TTFont
from reportlab.platypus import Image as RLImage
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

_DEJAVU_REGULAR = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf")
_DEJAVU_BOLD = Path("/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf")
_FONTS_REGISTERED = False
_CONTROL_AND_BIDI_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1f\x7f\u200e\u200f\u202a-\u202e\u2066-\u2069]"
)
_LONG_TOKEN_RE = re.compile(r"\S{80,}")


@dataclass(frozen=True, slots=True)
class PdfReportPayload:
    """Typed, pre-redacted data rendered into a verification PDF."""

    export_id: str
    verify_code: str
    verify_url: str
    locale: str
    exported_at: datetime
    workspace_name: str
    campaign_title: str | None
    document_ref: str
    document_title: str
    author_display: str | None
    anonymized: bool
    file_sha256: str | None
    submission_status: str
    ai_probability: float | None
    ai_confidence: float | None
    ai_explanation: str | None
    signals: tuple[tuple[str, str, str], ...]
    similarity_included: bool
    similarity_score: float | None
    similarity_sources: tuple[tuple[str, str], ...]
    reviews: tuple[tuple[str, str, str, str], ...]


def _ensure_fonts() -> tuple[str, str]:
    """Register bundled DejaVuSans TTF fonts for native Vietnamese Unicode glyphs."""
    global _FONTS_REGISTERED
    if _DEJAVU_REGULAR.is_file() and _DEJAVU_BOLD.is_file():
        if not _FONTS_REGISTERED:
            pdfmetrics.registerFont(TTFont("DejaVuSans", str(_DEJAVU_REGULAR)))
            pdfmetrics.registerFont(TTFont("DejaVuSans-Bold", str(_DEJAVU_BOLD)))
            _FONTS_REGISTERED = True
        return "DejaVuSans", "DejaVuSans-Bold"
    return "Helvetica", "Helvetica-Bold"


def sanitize_pdf_text(raw: str | None, *, max_len: int = 2000) -> str:
    """Strip control/RTLO chars, break adversarial unbroken tokens & escape ReportLab XML."""
    if not raw:
        return ""
    cleaned = _CONTROL_AND_BIDI_RE.sub("", str(raw)).strip()
    if len(cleaned) > max_len:
        cleaned = f"{cleaned[:max_len]}…"

    def _split_long(match: re.Match[str]) -> str:
        tok = match.group(0)
        return " ".join(tok[i : i + 60] for i in range(0, len(tok), 60))

    wrapped = _LONG_TOKEN_RE.sub(_split_long, cleaned)
    return xml_escape(wrapped)


def sign_pdf_verification(
    *,
    secret: str,
    export_id: str,
    pdf_sha256: str,
    exported_at_iso: str,
) -> str:
    """Compute HMAC-SHA256 signature binding export_id, pdf_sha256 & timestamp."""
    payload = f"{export_id}:{pdf_sha256}:{exported_at_iso}".encode()
    return hmac.new(secret.encode("utf-8"), payload, hashlib.sha256).hexdigest()


def verify_pdf_hmac(
    *,
    secret: str,
    export_id: str,
    pdf_sha256: str,
    exported_at_iso: str,
    expected_signature: str,
) -> bool:
    """Verify PDF verification signature in constant time."""
    computed = sign_pdf_verification(
        secret=secret,
        export_id=export_id,
        pdf_sha256=pdf_sha256,
        exported_at_iso=exported_at_iso,
    )
    return hmac.compare_digest(computed, expected_signature)


def _make_qr_png_bytes(url: str) -> bytes:
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=6,
        border=2,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="black", back_color="white")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    return buf.getvalue()


def generate_verification_pdf(data: PdfReportPayload) -> tuple[bytes, str]:
    """Render a Vietnamese-safe verification PDF with embedded QR -> (bytes, sha256)."""
    font_reg, font_bold = _ensure_fonts()
    styles = getSampleStyleSheet()
    title_style = ParagraphStyle(
        "TitleVN",
        parent=styles["Title"],
        fontName=font_bold,
        fontSize=15,
        leading=20,
        textColor=colors.HexColor("#1e293b"),
    )
    heading_style = ParagraphStyle(
        "HeadingVN",
        parent=styles["Heading2"],
        fontName=font_bold,
        fontSize=11,
        leading=15,
        spaceBefore=8,
        spaceAfter=4,
        textColor=colors.HexColor("#312e81"),
    )
    body_style = ParagraphStyle(
        "BodyVN",
        parent=styles["BodyText"],
        fontName=font_reg,
        fontSize=9,
        leading=13,
        textColor=colors.HexColor("#0f172a"),
    )
    note_style = ParagraphStyle(
        "NoteVN",
        parent=body_style,
        fontSize=8,
        leading=11,
        textColor=colors.HexColor("#475569"),
    )

    is_en = data.locale == "en"
    buf = io.BytesIO()
    doc = SimpleDocTemplate(
        buf,
        pagesize=A4,
        leftMargin=16 * mm,
        rightMargin=16 * mm,
        topMargin=16 * mm,
        bottomMargin=16 * mm,
        title="AIDetector Verification Report",
    )

    story: list[object] = []
    heading_title = (
        "AIDetector v2 — Verification & Analysis Report"
        if is_en
        else "AIDetector v2 — Biên bản Phân tích & Kiểm định Nội dung"
    )
    story.append(Paragraph(heading_title, title_style))
    story.append(Spacer(1, 3 * mm))

    disclaimer = (
        "Disclaimer: All scores are probabilistic estimates for review support, not legal proof."
        if is_en
        else (
            "Lưu ý: Mọi chỉ số chỉ mang tính ước lượng xác suất hỗ trợ kiểm duyệt, "
            "không phải bằng chứng pháp lý."
        )
    )
    story.append(Paragraph(disclaimer, note_style))
    story.append(Spacer(1, 4 * mm))

    meta_rows = [
        ["Workspace", sanitize_pdf_text(data.workspace_name, max_len=160)],
        [
            "Campaign" if is_en else "Đợt nộp",
            sanitize_pdf_text(data.campaign_title or "—", max_len=160),
        ],
        [
            "Submission" if is_en else "Bài nộp",
            (
                f"{sanitize_pdf_text(data.document_title, max_len=200)} "
                f"({sanitize_pdf_text(data.document_ref, max_len=32)})"
            ),
        ],
        [
            "Author" if is_en else "Tác giả",
            (
                ("Anonymized" if is_en else "Đã ẩn danh")
                if data.anonymized
                else sanitize_pdf_text(data.author_display or "—", max_len=120)
            ),
        ],
        [
            "Status" if is_en else "Trạng thái",
            sanitize_pdf_text(data.submission_status, max_len=32),
        ],
        [
            "Exported at" if is_en else "Thời điểm xuất",
            data.exported_at.strftime("%Y-%m-%d %H:%M:%S UTC"),
        ],
        [
            "Source SHA-256" if is_en else "SHA-256 tệp gốc",
            sanitize_pdf_text(data.file_sha256 or "—", max_len=80),
        ],
    ]
    meta_table = Table(
        [[Paragraph(r[0], body_style), Paragraph(r[1], body_style)] for r in meta_rows],
        colWidths=[42 * mm, 134 * mm],
    )
    meta_table.setStyle(
        TableStyle(
            [
                ("BACKGROUND", (0, 0), (0, -1), colors.HexColor("#f1f5f9")),
                ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 4),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 4),
            ]
        )
    )
    story.append(meta_table)
    story.append(Spacer(1, 5 * mm))

    # Axis 1: AI-only detection summary
    story.append(
        Paragraph(
            "1. AI Generation Axis (Isolated)" if is_en else "1. Trục Phát hiện AI (Độc lập)",
            heading_style,
        )
    )
    ai_val = f"{data.ai_probability:.1f}%" if data.ai_probability is not None else "N/A"
    conf_val = f"{data.ai_confidence:.1f}%" if data.ai_confidence is not None else "N/A"
    story.append(
        Paragraph(
            f"AI Probability: <b>{ai_val}</b> | Confidence: <b>{conf_val}</b>"
            if is_en
            else f"Ước lượng AI: <b>{ai_val}</b> | Độ tin cậy: <b>{conf_val}</b>",
            body_style,
        )
    )
    if data.ai_explanation:
        story.append(Spacer(1, 2 * mm))
        story.append(Paragraph(sanitize_pdf_text(data.ai_explanation, max_len=1500), body_style))

    if data.signals:
        story.append(Spacer(1, 2 * mm))
        sig_rows = [
            [
                Paragraph("Signal" if is_en else "Tín hiệu", body_style),
                Paragraph("Score" if is_en else "Điểm", body_style),
                Paragraph("Severity" if is_en else "Mức độ", body_style),
            ],
            *[
                [
                    Paragraph(sanitize_pdf_text(label, max_len=120), body_style),
                    Paragraph(sanitize_pdf_text(score, max_len=24), body_style),
                    Paragraph(sanitize_pdf_text(sev, max_len=24), body_style),
                ]
                for label, score, sev in data.signals[:20]
            ],
        ]
        sig_table = Table(sig_rows, colWidths=[116 * mm, 30 * mm, 30 * mm])
        sig_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(sig_table)

    # Axis 2: Similarity summary (separate)
    if data.similarity_included:
        story.append(Spacer(1, 4 * mm))
        story.append(
            Paragraph(
                "2. Similarity Axis (Isolated)" if is_en else "2. Trục Tương đồng (Độc lập)",
                heading_style,
            )
        )
        sim_val = f"{data.similarity_score:.1f}%" if data.similarity_score is not None else "N/A"
        story.append(
            Paragraph(
                f"Effective Similarity Score: <b>{sim_val}</b>"
                if is_en
                else f"Chỉ số tương đồng hiệu dụng: <b>{sim_val}</b>",
                body_style,
            )
        )
        if data.similarity_sources:
            src_rows = [
                [
                    Paragraph("Matched Source" if is_en else "Nguồn đối chiếu", body_style),
                    Paragraph("Match %" if is_en else "Tỷ lệ khớp", body_style),
                ],
                *[
                    [
                        Paragraph(sanitize_pdf_text(lbl, max_len=160), body_style),
                        Paragraph(sanitize_pdf_text(pct, max_len=24), body_style),
                    ]
                    for lbl, pct in data.similarity_sources[:15]
                ],
            ]
            src_table = Table(src_rows, colWidths=[146 * mm, 30 * mm])
            src_table.setStyle(
                TableStyle(
                    [
                        ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                        ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ]
                )
            )
            story.append(Spacer(1, 2 * mm))
            story.append(src_table)

    # Review history
    if data.reviews:
        story.append(Spacer(1, 4 * mm))
        story.append(
            Paragraph(
                "3. Review History" if is_en else "3. Lịch sử Kiểm duyệt",
                heading_style,
            )
        )
        rev_rows = [
            [
                Paragraph("Decision" if is_en else "Quyết định", body_style),
                Paragraph("Reviewer" if is_en else "Người duyệt", body_style),
                Paragraph("Time" if is_en else "Thời điểm", body_style),
                Paragraph("Reason" if is_en else "Lý do", body_style),
            ],
            *[
                [
                    Paragraph(sanitize_pdf_text(dec, max_len=32), body_style),
                    Paragraph(sanitize_pdf_text(rev_name, max_len=80), body_style),
                    Paragraph(sanitize_pdf_text(ts, max_len=32), body_style),
                    Paragraph(sanitize_pdf_text(rsn, max_len=300), body_style),
                ]
                for dec, rev_name, ts, rsn in data.reviews[:10]
            ],
        ]
        rev_table = Table(rev_rows, colWidths=[26 * mm, 38 * mm, 34 * mm, 78 * mm])
        rev_table.setStyle(
            TableStyle(
                [
                    ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e0e7ff")),
                    ("GRID", (0, 0), (-1, -1), 0.4, colors.HexColor("#cbd5e1")),
                    ("VALIGN", (0, 0), (-1, -1), "TOP"),
                ]
            )
        )
        story.append(rev_table)

    # QR Verification block
    story.append(Spacer(1, 6 * mm))
    qr_png = _make_qr_png_bytes(data.verify_url)
    qr_img = RLImage(io.BytesIO(qr_png), width=30 * mm, height=30 * mm)
    qr_caption = (
        f"<b>Verify authenticity online</b><br/>"
        f"Code: {sanitize_pdf_text(data.verify_code, max_len=80)}<br/>"
        f"URL: {sanitize_pdf_text(data.verify_url, max_len=200)}"
        if is_en
        else f"<b>Xác thực tính toàn vẹn báo cáo</b><br/>"
        f"Mã xác thực: {sanitize_pdf_text(data.verify_code, max_len=80)}<br/>"
        f"Liên kết: {sanitize_pdf_text(data.verify_url, max_len=200)}"
    )
    qr_table = Table(
        [[qr_img, Paragraph(qr_caption, note_style)]],
        colWidths=[34 * mm, 142 * mm],
    )
    qr_table.setStyle(
        TableStyle(
            [
                ("BOX", (0, 0), (-1, -1), 0.5, colors.HexColor("#94a3b8")),
                ("VALIGN", (0, 0), (-1, -1), "MIDDLE"),
                ("LEFTPADDING", (0, 0), (-1, -1), 6),
                ("RIGHTPADDING", (0, 0), (-1, -1), 6),
                ("TOPPADDING", (0, 0), (-1, -1), 6),
                ("BOTTOMPADDING", (0, 0), (-1, -1), 6),
            ]
        )
    )
    story.append(qr_table)

    doc.build(story)
    pdf_bytes = buf.getvalue()
    pdf_sha256 = hashlib.sha256(pdf_bytes).hexdigest()
    return pdf_bytes, pdf_sha256
