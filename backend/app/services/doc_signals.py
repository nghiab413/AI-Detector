"""Document informational metadata, structure metrics & embedded-image AI signals (v2)."""

import io
import math
import re
import statistics
import zipfile

import pymupdf
from PIL import Image

from app.forensics.base import SignalResult
from app.forensics.pipeline import run_image_forensics
from app.schemas.extraction import ExtractedDocx, ExtractedPdf

_MAX_EMBEDDED_IMAGES = 20
_MIN_EMBEDDED_IMAGE_DIM = 128

_AI_DOC_TOOL_RE = re.compile(
    r"(?i)(chatgpt|openai|claude|anthropic|gemini|bard|notion\s*ai|jasper|writesonic|"
    r"copy\.ai|gamma\.app|perplexity)"
)
_LIST_ITEM_RE = re.compile(r"^\s*(?:[-*•]|\d+[.)])\s+\S+", re.MULTILINE)
_CITATION_RE = re.compile(
    r"(\[\d{1,3}\]|\([A-Z][A-Za-z\s,&-]+,\s*\d{4}\)|doi:\s*10\.\d+|https?://\S+|\bet\s+al\.)",
    re.IGNORECASE,
)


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


def evaluate_doc_metadata_ai(doc: ExtractedPdf | ExtractedDocx) -> SignalResult:
    """Evaluate subtle AI-export clues inside PDF/DOCX document metadata (`weight=0.05`)."""
    meta = extract_doc_informational_metadata(doc)
    meta_corpus = " ".join(
        str(meta.get(k) or "") for k in ("author", "creator", "producer", "application")
    )
    matched = sorted({m.group(0) for m in _AI_DOC_TOOL_RE.finditer(meta_corpus)})
    has_author = bool(str(meta.get("author") or "").strip())

    if matched:
        return SignalResult(
            signal_name="doc_metadata_ai",
            display_name="Siêu dữ liệu phần mềm tạo tài liệu",
            target_axis="ai",
            value=0.75,
            weight=0.05,
            status="ok",
            evidence=(
                f"Metadata tài liệu có nhắc tới công cụ sinh nội dung ({', '.join(matched[:3])})."
            ),
            details={"matched_tools": matched[:5], "format": meta.get("format")},
        )
    return SignalResult(
        signal_name="doc_metadata_ai",
        display_name="Siêu dữ liệu phần mềm tạo tài liệu",
        target_axis="ai",
        value=0.10 if not has_author else 0.05,
        weight=0.05,
        status="ok",
        evidence="Siêu dữ liệu tác giả/phần mềm không có dấu hiệu trực tiếp từ công cụ AI.",
        details={"has_author": has_author, "format": meta.get("format")},
    )


def evaluate_doc_structure_ai(text: str) -> SignalResult:
    """Measure paragraph-length uniformity, bullet density & citation ratio (`weight=0.05`)."""
    paragraphs = [p.strip() for p in re.split(r"\n{2,}", text) if len(p.strip()) >= 20]
    if len(paragraphs) < 3:
        return SignalResult(
            signal_name="doc_structure_ai",
            display_name="Cấu trúc phân đoạn & trích dẫn văn bản",
            target_axis="ai",
            value=None,
            weight=0.05,
            status="n/a",
            evidence="Văn bản có ít hơn 3 đoạn rõ rệt nên chưa đủ dữ liệu đo cấu trúc.",
            details={"paragraph_count": len(paragraphs)},
        )

    lengths = [len(p.split()) for p in paragraphs]
    mean_len = sum(lengths) / len(lengths)
    stdev_len = statistics.pstdev(lengths)
    cv = stdev_len / max(mean_len, 1.0)
    list_count = len(_LIST_ITEM_RE.findall(text))
    citation_count = len(_CITATION_RE.findall(text))
    total_words = max(1, sum(lengths))

    # Highly uniform paragraphs (low CV) + dense bulleting without citations lean slightly AI
    uniformity_score = max(0.0, min(1.0, (0.55 - cv) / 0.45)) if cv < 0.55 else 0.0
    bullet_ratio = min(1.0, (list_count / max(len(paragraphs), 1)) * 0.6)
    citation_credit = min(0.35, (citation_count / max(total_words / 250.0, 1.0)) * 0.2)
    raw_score = max(0.0, min(1.0, 0.55 * uniformity_score + 0.45 * bullet_ratio - citation_credit))
    score = round(raw_score if not math.isnan(raw_score) else 0.0, 4)

    return SignalResult(
        signal_name="doc_structure_ai",
        display_name="Cấu trúc phân đoạn & trích dẫn văn bản",
        target_axis="ai",
        value=score,
        weight=0.05,
        status="ok",
        evidence=(
            f"Phân tích {len(paragraphs)} đoạn văn (CV độ dài {round(cv, 2)}, "
            f"{list_count} mục liệt kê, {citation_count} dấu hiệu trích dẫn)."
        ),
        details={
            "paragraph_count": len(paragraphs),
            "length_cv": round(cv, 3),
            "bullet_count": list_count,
            "citation_markers": citation_count,
        },
    )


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
