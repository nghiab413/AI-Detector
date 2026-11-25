"""Document metadata, tracked changes, style inconsistency & embedded-image signals (Phase 7)."""

import io
import re
import zipfile
from datetime import datetime

import pymupdf
from PIL import Image

from app.forensics.base import SignalResult
from app.forensics.pipeline import run_image_forensics
from app.schemas.extraction import ExtractedDocx, ExtractedPdf

_SUSPICIOUS_PRODUCERS_RE = re.compile(
    r"(?i)(ilovepdf|smallpdf|pdftk|sejda|ghostscript|qpdf|nitro|foxit\s*editor|"
    r"pdfelement|pdf24|skia/pdf|phantompdf|canva)"
)
_LEGACY_VI_FONT_RE = re.compile(r"(?i)(vntime|vni-|abc|tcvn)")
_MAX_EMBEDDED_IMAGES = 20
_MIN_EMBEDDED_IMAGE_DIM = 128


def _parse_doc_timestamp(raw: str | None) -> datetime | None:
    if not raw:
        return None
    cleaned = raw.strip()
    if cleaned.startswith("D:"):
        digits = re.sub(r"[^0-9]", "", cleaned[2:])[:14]
        if len(digits) >= 14:
            try:
                return datetime.strptime(digits, "%Y%m%d%H%M%S")
            except ValueError:
                return None
    iso_candidate = cleaned.replace("Z", "+00:00")
    try:
        parsed = datetime.fromisoformat(iso_candidate)
        return parsed.replace(tzinfo=None)
    except ValueError:
        return None


def extract_embedded_images_from_pdf(
    pdf_bytes: bytes,
    *,
    max_images: int = _MAX_EMBEDDED_IMAGES,
    min_dim: int = _MIN_EMBEDDED_IMAGE_DIM,
) -> list[bytes]:
    """Safely extract up to 20 significant embedded images (>= 128x128) from a PDF."""
    extracted: list[bytes] = []
    seen_xrefs: set[int] = set()
    with pymupdf.open(stream=pdf_bytes, filetype="pdf") as doc:  # type: ignore[no-untyped-call]
        for page in doc:
            for info in page.get_images(full=False):
                if len(extracted) >= max_images:
                    return extracted
                xref = int(info[0])
                if xref in seen_xrefs:
                    continue
                seen_xrefs.add(xref)
                raw_img = doc.extract_image(xref)
                img_bytes = raw_img.get("image") if isinstance(raw_img, dict) else None
                w = int(raw_img.get("width", 0)) if isinstance(raw_img, dict) else 0
                h = int(raw_img.get("height", 0)) if isinstance(raw_img, dict) else 0
                if isinstance(img_bytes, bytes) and min(w, h) >= min_dim:
                    extracted.append(img_bytes)
    return extracted


def extract_embedded_images_from_docx(
    docx_bytes: bytes,
    *,
    max_images: int = _MAX_EMBEDDED_IMAGES,
    min_dim: int = _MIN_EMBEDDED_IMAGE_DIM,
) -> list[bytes]:
    """Safely extract up to 20 significant embedded media images (>= 128x128) from DOCX."""
    extracted: list[bytes] = []
    with zipfile.ZipFile(io.BytesIO(docx_bytes), "r") as zf:
        for info in zf.infolist():
            if len(extracted) >= max_images:
                break
            if not info.filename.startswith("word/media/") or info.file_size > 20 * 1024 * 1024:
                continue
            raw = zf.read(info.filename)
            try:
                with Image.open(io.BytesIO(raw)) as img:
                    if min(img.size) >= min_dim:
                        extracted.append(raw)
            except Exception:  # noqa: S112 — skip non-raster media (emf/svg)
                continue
    return extracted


def evaluate_doc_metadata_anomalies(doc: ExtractedPdf | ExtractedDocx) -> SignalResult:
    """Analyze producer/creator anomalies, timestamp gaps, revision counts & author changes."""
    score = 0.05
    reasons: list[str] = []
    details: dict[str, object] = {}

    if isinstance(doc, ExtractedPdf):
        meta = doc.metadata
        producer_blob = f"{meta.producer or ''} {meta.creator or ''}".strip()
        details["producer"] = meta.producer
        details["creator"] = meta.creator
        details["revision_count"] = meta.revision_count

        if producer_blob and _SUSPICIOUS_PRODUCERS_RE.search(producer_blob):
            score += 0.35
            reasons.append(
                f"tệp PDF được xuất lại qua công cụ chuyển đổi/biên tập ({producer_blob})"
            )
        if meta.revision_count > 1:
            score += min(0.35, 0.15 * (meta.revision_count - 1))
            reasons.append(
                f"có {meta.revision_count} lần lưu ghi đè tăng dần (incremental updates)"
            )

        created_dt = _parse_doc_timestamp(meta.creation_date)
        mod_dt = _parse_doc_timestamp(meta.mod_date)
        if created_dt and mod_dt:
            diff_sec = (mod_dt - created_dt).total_seconds()
            details["timestamp_diff_seconds"] = round(diff_sec, 1)
            if diff_sec < -60:
                score += 0.30
                reasons.append("ngày chỉnh sửa sớm hơn ngày tạo tài liệu")
            elif diff_sec > 3600:
                score += 0.18
                reasons.append("tệp được chỉnh sửa lại sau thời điểm tạo ban đầu")
    else:
        props = doc.properties
        details["application"] = props.application
        details["revision"] = props.revision
        if props.revision is not None and props.revision >= 4:
            score += min(0.30, 0.05 * props.revision)
            reasons.append(f"tài liệu có số lần sửa đổi cao (revision = {props.revision})")
        if (
            props.author
            and props.last_modified_by
            and props.author.strip().lower() != props.last_modified_by.strip().lower()
        ):
            score += 0.20
            reasons.append("người chỉnh sửa cuối khác với tác giả ban đầu")
        created_dt = _parse_doc_timestamp(props.created)
        mod_dt = _parse_doc_timestamp(props.modified)
        if created_dt and mod_dt:
            diff_sec = (mod_dt - created_dt).total_seconds()
            details["timestamp_diff_seconds"] = round(diff_sec, 1)
            if diff_sec < -60:
                score += 0.30
                reasons.append("thời gian chỉnh sửa sớm hơn thời gian tạo")
            elif diff_sec > 3600:
                score += 0.15
                reasons.append("thời gian sửa đổi cách xa thời điểm tạo tệp")

    clamped = round(max(0.0, min(1.0, score)), 4)
    evidence = (
        f"Phát hiện dấu vết chỉnh sửa/chuyển đổi trong siêu dữ liệu tài liệu: {'; '.join(reasons)}."
        if reasons
        else "Siêu dữ liệu tài liệu nhất quán, chưa thấy dấu hiệu chỉnh sửa bất thường."
    )
    return SignalResult(
        signal_name="doc_metadata_anomalies",
        display_name="Bất thường siêu dữ liệu & lịch sử lưu tài liệu",
        target_axis="manipulation",
        value=clamped,
        weight=0.35,
        status="ok",
        evidence=evidence,
        details=details,
        limitations=[
            "Xuất lại PDF từ trình duyệt hoặc chuyển đổi qua Google Docs cũng làm thay đổi "
            "thông tin Producer/ngày lưu dù không gian lận."
        ],
    )


def evaluate_doc_tracked_changes(doc: ExtractedPdf | ExtractedDocx) -> SignalResult:
    """Measure DOCX tracked changes (w:ins/w:del) and review comments; n/a for PDF."""
    name = "doc_tracked_changes"
    display = "Lịch sử theo dõi thay đổi & nhận xét (Tracked Changes)"
    weight = 0.25
    if isinstance(doc, ExtractedPdf):
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="manipulation",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Định dạng PDF không chứa dữ liệu theo dõi thay đổi kiểu Word Track Changes.",
            details={"format": "pdf"},
        )

    ins_cnt = len(doc.tracked_insertions)
    del_cnt = len(doc.tracked_deletions)
    cmt_cnt = len(doc.comments)
    total_edits = ins_cnt + del_cnt + cmt_cnt

    score = 0.0 if total_edits == 0 else min(0.85, 0.25 + 0.12 * total_edits)
    evidence = (
        f"Tài liệu còn lưu lịch sử chỉnh sửa ({ins_cnt} đoạn thêm, {del_cnt} đoạn xóa, "
        f"{cmt_cnt} nhận xét). Lưu ý: đây là dấu hiệu tài liệu đã qua biên tập/cộng tác, "
        "không tự động đồng nghĩa với giả mạo."
        if total_edits > 0
        else "Không phát hiện lịch sử theo dõi thay đổi (Track Changes) hoặc nhận xét ẩn."
    )
    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="manipulation",
        value=round(score, 4),
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "tracked_insertions": ins_cnt,
            "tracked_deletions": del_cnt,
            "comments": cmt_cnt,
        },
        limitations=[
            "Tài liệu làm việc nhóm bình thường vẫn có Track Changes; "
            "cần xem ngữ cảnh thay vì quy chụp gian lận."
        ],
    )


def evaluate_doc_style_inconsistency(doc: ExtractedPdf | ExtractedDocx) -> SignalResult:
    """Detect excessive font family fragmentation indicative of copy-paste from mixed sources."""
    fonts = doc.fonts
    normalized_families = {
        re.sub(r"^[A-Z]{6}\+", "", f).split("-")[0].split(",")[0].strip().lower()
        for f in fonts
        if f.strip()
    }
    family_count = len(normalized_families)
    has_legacy_vi = any(_LEGACY_VI_FONT_RE.search(f) for f in normalized_families)
    text_len = doc.full_text_length

    if family_count <= 2:
        score = 0.05
    elif family_count <= 4:
        score = 0.25
    else:
        density_boost = 0.15 if text_len < 3000 else 0.0
        score = min(0.85, 0.40 + 0.08 * (family_count - 4) + density_boost)
    if has_legacy_vi and family_count >= 2:
        score = min(0.90, score + 0.20)

    evidence = (
        f"Tài liệu sử dụng {family_count} họ phông chữ khác nhau"
        + (" (có pha trộn bộ mã phông cũ TCVN/VNI)" if has_legacy_vi else "")
        + " — có thể xuất hiện khi sao chép/dán ghép nội dung từ nhiều nguồn."
        if score >= 0.40
        else f"Hệ thống phông chữ tương đối đồng nhất ({family_count} họ phông)."
    )
    return SignalResult(
        signal_name="doc_style_inconsistency",
        display_name="Độ đồng nhất phông chữ & định dạng",
        target_axis="manipulation",
        value=round(score, 4),
        weight=0.25,
        status="ok",
        evidence=evidence,
        details={
            "font_family_count": family_count,
            "sample_fonts": sorted(normalized_families)[:10],
            "has_legacy_vi_encoding": has_legacy_vi,
        },
        limitations=[
            "Tài liệu tổng hợp nhiều chương hoặc có bảng biểu/trích dẫn "
            "tự nhiên thường dùng nhiều họ phông chữ khác nhau."
        ],
    )


async def evaluate_doc_embedded_images(embedded_images: list[bytes]) -> SignalResult:
    """Run up to 20 embedded document images through Phase 6 image forensics pipeline."""
    name = "doc_embedded_images"
    display = "Pháp y ảnh nhúng trong tài liệu"
    weight = 0.15
    if not embedded_images:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="both",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Tài liệu không chứa ảnh nhúng đáng kể (>= 128x128 px) để phân tích pháp y.",
            details={"analyzed_images": 0},
        )

    image_scores: list[float] = []
    for raw_img in embedded_images[:_MAX_EMBEDDED_IMAGES]:
        try:
            report = await run_image_forensics(raw_img, per_signal_timeout=4.0, total_timeout=10.0)
            peak = max(report.ai_probability, report.manipulation_probability) / 100.0
            image_scores.append(peak)
        except Exception:  # noqa: S112 — skip malformed embedded image
            continue

    if not image_scores:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="both",
            value=None,
            weight=weight,
            status="error",
            evidence="Không thể phân tích các ảnh nhúng bên trong tài liệu.",
            details={"analyzed_images": 0, "provided_images": len(embedded_images)},
        )

    top3 = sorted(image_scores, reverse=True)[:3]
    agg = 0.60 * top3[0] + 0.40 * (sum(top3) / len(top3))
    score = round(max(0.0, min(1.0, agg)), 4)
    evidence = (
        f"Đã kiểm tra pháp y {len(image_scores)} ảnh nhúng; ảnh nghi ngờ cao nhất đạt "
        f"{round(top3[0] * 100, 1)}% dấu hiệu chỉnh sửa/AI."
    )
    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="both",
        value=score,
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "analyzed_images": len(image_scores),
            "max_image_score": round(top3[0], 4),
            "top3_mean_score": round(sum(top3) / len(top3), 4),
        },
        limitations=[
            "Logo, biểu đồ xuất từ phần mềm hoặc ảnh tải từ web nhúng vào tài liệu "
            "có thể làm tăng điểm tín hiệu ảnh nhúng."
        ],
    )
