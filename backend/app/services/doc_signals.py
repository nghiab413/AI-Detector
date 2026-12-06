"""Document informational metadata & AI-only embedded-image signal helpers (v2)."""

import io
import zipfile

import pymupdf
from PIL import Image

from app.forensics.base import SignalResult
from app.forensics.pipeline import run_image_forensics
from app.schemas.extraction import ExtractedDocx, ExtractedPdf

_MAX_EMBEDDED_IMAGES = 20
_MIN_EMBEDDED_IMAGE_DIM = 128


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


def extract_doc_informational_metadata(doc: ExtractedPdf | ExtractedDocx) -> dict[str, object]:
    """Read document metadata & DOCX tracked changes as informational context only."""
    if isinstance(doc, ExtractedPdf):
        meta = doc.metadata
        return {
            "format": "pdf",
            "author": meta.author,
            "creator": meta.creator,
            "producer": meta.producer,
            "creation_date": meta.creation_date,
            "mod_date": meta.mod_date,
            "revision_count": meta.revision_count,
            "font_count": len(doc.fonts),
        }
    props = doc.properties
    return {
        "format": "docx",
        "author": props.author,
        "last_modified_by": props.last_modified_by,
        "application": props.application,
        "created": props.created,
        "modified": props.modified,
        "revision": props.revision,
        "tracked_insertions_count": len(doc.tracked_insertions),
        "tracked_deletions_count": len(doc.tracked_deletions),
        "comments_count": len(doc.comments),
        "font_count": len(doc.fonts),
    }


async def evaluate_doc_embedded_images(embedded_images: list[bytes]) -> SignalResult:
    """Run up to 20 embedded document images through the v2 AI-only image forensics pipeline."""
    name = "doc_embedded_images"
    display = "Phân tích AI ảnh nhúng trong tài liệu"
    weight = 0.15
    if not embedded_images:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
            value=None,
            weight=weight,
            status="n/a",
            evidence="Tài liệu không chứa ảnh nhúng đáng kể (>= 128x128 px) để phân tích AI.",
            details={"analyzed_images": 0},
        )

    image_scores: list[float] = []
    for raw_img in embedded_images[:_MAX_EMBEDDED_IMAGES]:
        try:
            report = await run_image_forensics(raw_img, per_signal_timeout=4.0, total_timeout=10.0)
            image_scores.append(report.ai_probability / 100.0)
        except Exception:  # noqa: S112 — skip malformed embedded image
            continue

    if not image_scores:
        return SignalResult(
            signal_name=name,
            display_name=display,
            target_axis="ai",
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
        f"Đã kiểm tra AI cho {len(image_scores)} ảnh nhúng; ảnh có khả năng AI cao nhất đạt "
        f"{round(top3[0] * 100, 1)}%."
    )
    return SignalResult(
        signal_name=name,
        display_name=display,
        target_axis="ai",
        value=score,
        weight=weight,
        status="ok",
        evidence=evidence,
        details={
            "analyzed_images": len(image_scores),
            "max_image_ai_score": round(top3[0], 4),
            "top3_mean_score": round(sum(top3) / len(top3), 4),
        },
        limitations=[
            "Logo, biểu đồ xuất từ phần mềm hoặc ảnh tải từ web nhúng vào tài liệu "
            "có thể làm tăng điểm ước lượng AI của ảnh nhúng."
        ],
    )
