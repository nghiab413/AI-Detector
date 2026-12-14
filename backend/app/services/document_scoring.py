"""End-to-end v2 AI-only document & text scoring pipeline with DeepSeek-Judge and caching."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.core.i18n import normalize_locale
from app.forensics.base import DISCLAIMER_VI, SignalResult, VerdictLevel
from app.schemas.analysis import SuspiciousSpanOut
from app.schemas.extraction import ExtractedDocx, ExtractedPdf
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache, compute_content_sha256
from app.services.deepseek import DeepSeekClient
from app.services.deepseek_judge import evaluate_deepseek_judge
from app.services.doc_signals import (
    evaluate_doc_embedded_images,
    evaluate_doc_metadata_ai,
    evaluate_doc_structure_ai,
    extract_doc_informational_metadata,
)
from app.services.scoring import AggregationContext, aggregate_signals
from app.services.text_signals import analyze_local_text


class DocumentScoringReport(BaseModel):
    """Structured v2 AI-only scoring result combining local text signals & DeepSeek-Judge."""

    model_config = ConfigDict(extra="forbid")

    content_sha256: str
    algorithm_version: str
    file_category: FileCategory
    language: str
    word_count: int = Field(ge=0)
    ai_probability: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=5.0, le=95.0)
    verdict_level: VerdictLevel
    signals: list[SignalResult]
    suspicious_spans: list[SuspiciousSpanOut] = Field(default_factory=list)
    document_metadata: dict[str, object] = Field(default_factory=dict)
    limitations: list[str] = Field(default_factory=list)
    disclaimer: str = DISCLAIMER_VI
    deepseek_tokens_used: int = Field(default=0, ge=0)
    cache_hit: bool = False


def _extract_plain_text(doc: ExtractedPdf | ExtractedDocx) -> tuple[str, FileCategory]:
    if isinstance(doc, ExtractedPdf):
        parts = [p for p in doc.pages if p.strip()]
        if doc.ocr_text.strip():
            parts.append(doc.ocr_text.strip())
        return "\n\n".join(parts), "pdf"
    return "\n\n".join(p for p in doc.paragraphs if p.strip()), "docx"


async def score_document(
    doc: ExtractedPdf | ExtractedDocx,
    *,
    deepseek_client: DeepSeekClient | None = None,
    owner_id: uuid.UUID | str | None = None,
    algorithm_version: str = "2.0",
    embedded_images: list[bytes] | None = None,
    cache: AnalysisCache[DocumentScoringReport] | None = None,
    output_language: str = "vi",
) -> DocumentScoringReport:
    """Evaluate a PDF or DOCX document on the AI axis with owner-scoped content-hash caching."""
    lang = normalize_locale(output_language)
    cache_algo_version = algorithm_version if lang == "vi" else f"{algorithm_version}:{lang}"
    text, file_category = _extract_plain_text(doc)
    content_sha256 = doc.sha256 or compute_content_sha256(text)

    if cache is not None and owner_id is not None:
        cached = await cache.get(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=cache_algo_version,
            model_cls=DocumentScoringReport,
        )
        if cached is not None:
            return cached.model_copy(update={"cache_hit": True, "deepseek_tokens_used": 0})

    local = analyze_local_text(text)
    doc_metadata = extract_doc_informational_metadata(doc)
    doc_meta_sig = evaluate_doc_metadata_ai(doc)
    doc_struct_sig = evaluate_doc_structure_ai(text)
    doc_img_sig = await evaluate_doc_embedded_images(embedded_images or [])

    user_id_str = str(owner_id) if owner_id is not None else None
    judge_res = await evaluate_deepseek_judge(
        text,
        client=deepseek_client,
        user_id=user_id_str,
        output_language=lang,
    )

    all_signals = [
        *local.signals,
        doc_meta_sig,
        doc_struct_sig,
        judge_res.signal,
        doc_img_sig,
    ]
    aggregated = aggregate_signals(
        all_signals,
        file_category=file_category,
        context=AggregationContext(word_count=local.word_count, language=local.language),
        output_language=lang,
    )
    report = DocumentScoringReport(
        content_sha256=content_sha256,
        algorithm_version=algorithm_version,
        file_category=file_category,
        language=local.language,
        word_count=local.word_count,
        ai_probability=aggregated.ai_probability,
        confidence=aggregated.confidence,
        verdict_level=aggregated.verdict_level,
        signals=aggregated.signals,
        suspicious_spans=judge_res.suspicious_spans,
        document_metadata=doc_metadata,
        limitations=aggregated.limitations,
        disclaimer=aggregated.disclaimer,
        deepseek_tokens_used=judge_res.total_tokens,
        cache_hit=False,
    )

    if cache is not None and owner_id is not None and judge_res.signal.status != "error":
        await cache.set(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=cache_algo_version,
            report=report,
        )
    return report
