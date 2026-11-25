"""End-to-end Phase 7 document & text scoring pipeline with DeepSeek-Judge and caching."""

import uuid

from pydantic import BaseModel, ConfigDict, Field

from app.forensics.base import DISCLAIMER_VI, SignalResult, VerdictLevel
from app.schemas.analysis import SuspiciousSpanOut
from app.schemas.extraction import ExtractedDocx, ExtractedPdf
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache, compute_content_sha256
from app.services.deepseek import DeepSeekClient
from app.services.deepseek_judge import evaluate_deepseek_judge
from app.services.doc_signals import (
    evaluate_doc_embedded_images,
    evaluate_doc_metadata_anomalies,
    evaluate_doc_style_inconsistency,
    evaluate_doc_tracked_changes,
)
from app.services.scoring import AggregationContext, aggregate_signals
from app.services.text_signals import analyze_local_text


class DocumentScoringReport(BaseModel):
    """Structured Phase 7 scoring result combining local signals, doc metadata & DeepSeek-Judge."""

    model_config = ConfigDict(extra="forbid")

    content_sha256: str
    algorithm_version: str
    file_category: FileCategory
    language: str
    word_count: int = Field(ge=0)
    ai_probability: float = Field(ge=0.0, le=100.0)
    manipulation_probability: float = Field(ge=0.0, le=100.0)
    confidence: float = Field(ge=5.0, le=95.0)
    verdict_level: VerdictLevel
    signals: list[SignalResult]
    suspicious_spans: list[SuspiciousSpanOut] = Field(default_factory=list)
    edit_signs: list[str] = Field(default_factory=list)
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
    deepseek_client: DeepSeekClient,
    owner_id: uuid.UUID | str | None = None,
    algorithm_version: str = "v1.0.0",
    embedded_images: list[bytes] | None = None,
    cache: AnalysisCache[DocumentScoringReport] | None = None,
) -> DocumentScoringReport:
    """Evaluate a PDF or DOCX document with owner-scoped content-hash caching."""
    text, file_category = _extract_plain_text(doc)
    content_sha256 = doc.sha256 or compute_content_sha256(text)

    if cache is not None and owner_id is not None:
        cached = await cache.get(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
            model_cls=DocumentScoringReport,
        )
        if cached is not None:
            return cached.model_copy(update={"cache_hit": True, "deepseek_tokens_used": 0})

    local = analyze_local_text(text)
    doc_meta_sig = evaluate_doc_metadata_anomalies(doc)
    doc_track_sig = evaluate_doc_tracked_changes(doc)
    doc_style_sig = evaluate_doc_style_inconsistency(doc)
    doc_img_sig = await evaluate_doc_embedded_images(embedded_images or [])

    user_id_str = str(owner_id) if owner_id is not None else None
    judge_res = await evaluate_deepseek_judge(
        text,
        client=deepseek_client,
        user_id=user_id_str,
    )

    all_signals = [
        *local.signals,
        judge_res.signal,
        doc_meta_sig,
        doc_track_sig,
        doc_style_sig,
        doc_img_sig,
    ]
    aggregated = aggregate_signals(
        all_signals,
        file_category=file_category,
        context=AggregationContext(word_count=local.word_count, language=local.language),
    )

    report = DocumentScoringReport(
        content_sha256=content_sha256,
        algorithm_version=algorithm_version,
        file_category=file_category,
        language=local.language,
        word_count=local.word_count,
        ai_probability=aggregated.ai_probability,
        manipulation_probability=aggregated.manipulation_probability,
        confidence=aggregated.confidence,
        verdict_level=aggregated.verdict_level,
        signals=aggregated.signals,
        suspicious_spans=judge_res.suspicious_spans,
        edit_signs=judge_res.edit_signs,
        limitations=aggregated.limitations,
        disclaimer=aggregated.disclaimer,
        deepseek_tokens_used=judge_res.total_tokens,
        cache_hit=False,
    )

    # Cache only clean completions (do not cache degraded upstream DeepSeek errors)
    if cache is not None and owner_id is not None and judge_res.signal.status != "error":
        await cache.set(
            owner_id=owner_id,
            content_sha256=content_sha256,
            algorithm_version=algorithm_version,
            report=report,
        )
    return report
