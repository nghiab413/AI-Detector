"""Shared AI-only forensics, scoring, explainer & revision-advisor worker pipeline (v2)."""

import asyncio
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.i18n import normalize_locale
from app.forensics.artifacts import persist_derived_overlays
from app.forensics.base import SignalResult
from app.forensics.pipeline import run_image_forensics
from app.models.analysis import Analysis, AnalysisSignal, RevisionSuggestion
from app.repositories.analysis_repository import AnalysisRepository
from app.schemas.analysis import SuspiciousSpanOut, VerdictLevel
from app.schemas.extraction import ExtractedDocx, ExtractedPdf
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache
from app.services.deepseek import DeepSeekClient
from app.services.doc_signals import (
    extract_embedded_images_from_docx,
    extract_embedded_images_from_pdf,
)
from app.services.document_scoring import DocumentScoringReport, score_document
from app.services.report_explainer import generate_report_explanation
from app.services.revision_advisor import (
    StagedRevisionAdvisory,
    generate_revision_suggestions,
)
from app.services.storage import StorageService
from app.workers.extractors import extract_docx, extract_pdf


@dataclass(frozen=True, slots=True)
class PipelineOutcome:
    """Complete Phase 9 AI-only output persisted into Analysis, Signals & Advisories."""

    content_sha256: str | None
    ai_probability: float
    confidence: float
    verdict_level: VerdictLevel
    signals: list[SignalResult]
    explanation: str
    remediation: list[dict[str, object]]
    limitations: list[str]
    suspicious_spans: list[dict[str, object]]
    derived_artifacts: list[dict[str, object]]
    exif_tree_json: dict[str, object] | None
    ela_artifact_key: str | None
    extracted_doc_meta_json: dict[str, object] | None
    model_used: str
    revision_advisories: list[StagedRevisionAdvisory]


async def stream_object_to_path(storage: StorageService, *, object_key: str, dest: Path) -> None:
    """Download private RustFS object into local sandbox file in streaming chunks."""
    with dest.open("wb") as handle:
        async for chunk in storage.get_object_stream(object_key):
            handle.write(chunk)


def _to_decimal(val: float | None) -> Decimal | None:
    if val is None:
        return None
    return Decimal(f"{val:.4f}")


async def execute_ai_pipeline(
    *,
    analysis_id: uuid.UUID,
    owner_id: uuid.UUID,
    object_key: str,
    local_file: Path,
    file_category: FileCategory,
    file_sha256: str,
    algorithm_version: str,
    storage: StorageService,
    settings: Settings,
    deepseek_client: DeepSeekClient | None,
    analysis_cache: AnalysisCache[DocumentScoringReport] | None,
    output_language: str,
    campaign_context: dict[str, object] | None = None,
    generate_revisions: bool = False,
) -> PipelineOutcome:
    """Run AI forensics or document scoring, DeepSeek explainer & optional Revision Advisor."""
    lang = normalize_locale(output_language)
    await asyncio.wait_for(
        stream_object_to_path(storage, object_key=object_key, dest=local_file),
        timeout=settings.worker_validate_timeout_seconds,
    )

    derived_records: list[dict[str, object]] = []
    suspicious_spans_dicts: list[dict[str, object]] = []
    parsed_spans: list[SuspiciousSpanOut] = []
    content_sha256: str | None = file_sha256 or None
    exif_tree_json: dict[str, object] | None = None
    ela_artifact_key: str | None = None
    extracted_doc_meta_json: dict[str, object] | None = None
    used_deepseek = False

    raw_bytes = await asyncio.to_thread(local_file.read_bytes)

    if file_category == "image":
        img_report = await run_image_forensics(
            raw_bytes,
            per_signal_timeout=settings.forensics_signal_timeout_seconds,
            total_timeout=settings.forensics_total_timeout_seconds,
            max_working_dim=settings.forensics_max_working_dim,
            output_language=lang,
        )
        if img_report.overlays:
            stored_overlays = await persist_derived_overlays(
                storage=storage,
                owner_id=owner_id,
                analysis_id=analysis_id,
                overlays=img_report.overlays,
            )
            derived_records = [item.model_dump() for item in stored_overlays]
            for item in stored_overlays:
                if item.kind.startswith("ela"):
                    ela_artifact_key = item.object_key
                    break

        ai_prob = img_report.ai_probability
        confidence = img_report.confidence
        verdict_level = img_report.verdict_level
        signals = img_report.signals
        limitations = img_report.limitations
        exif_tree_json = dict(img_report.exif_tree) if img_report.exif_tree else None
    else:
        extracted_doc: ExtractedPdf | ExtractedDocx
        if file_category == "pdf":
            extracted_doc = await asyncio.to_thread(extract_pdf, local_file, sha256=file_sha256)
            embedded_imgs = await asyncio.to_thread(extract_embedded_images_from_pdf, raw_bytes)
        else:
            extracted_doc = await asyncio.to_thread(extract_docx, local_file, sha256=file_sha256)
            embedded_imgs = await asyncio.to_thread(extract_embedded_images_from_docx, raw_bytes)

        doc_report = await score_document(
            extracted_doc,
            deepseek_client=deepseek_client,
            owner_id=owner_id,
            algorithm_version=algorithm_version,
            embedded_images=embedded_imgs,
            cache=analysis_cache,
            output_language=lang,
        )
        content_sha256 = doc_report.content_sha256
        ai_prob = doc_report.ai_probability
        confidence = doc_report.confidence
        verdict_level = doc_report.verdict_level
        signals = doc_report.signals
        limitations = doc_report.limitations
        parsed_spans = list(doc_report.suspicious_spans)
        suspicious_spans_dicts = [sp.model_dump() for sp in parsed_spans]
        extracted_doc_meta_json = (
            dict(doc_report.document_metadata) if doc_report.document_metadata else None
        )
        if any(s.signal_name == "txt_deepseek_judge" and s.status == "ok" for s in signals):
            used_deepseek = True

    explainer_out, explainer_fallback = await generate_report_explanation(
        deepseek_client=deepseek_client,
        file_category=file_category,
        ai_probability=ai_prob,
        confidence=confidence,
        verdict_level=verdict_level,
        signals=signals,
        limitations=limitations,
        user_id=str(owner_id),
        output_language=lang,
        campaign_context=campaign_context,
    )
    if not explainer_fallback and deepseek_client is not None:
        used_deepseek = True

    advisories: list[StagedRevisionAdvisory] = []
    if generate_revisions:
        advisories, advisor_fallback = await generate_revision_suggestions(
            deepseek_client=deepseek_client,
            is_image=(file_category == "image"),
            ai_probability=ai_prob,
            signals=signals,
            spans=parsed_spans,
            user_id=str(owner_id),
            output_language=lang,
        )
        if advisories and not advisor_fallback and deepseek_client is not None:
            used_deepseek = True

    model_used = settings.deepseek_model if used_deepseek else "heuristic-fallback"

    return PipelineOutcome(
        content_sha256=content_sha256,
        ai_probability=ai_prob,
        confidence=confidence,
        verdict_level=verdict_level,
        signals=signals,
        explanation=explainer_out.explanation,
        remediation=[step.model_dump() for step in explainer_out.remediation],
        limitations=limitations,
        suspicious_spans=suspicious_spans_dicts,
        derived_artifacts=derived_records,
        exif_tree_json=exif_tree_json,
        ela_artifact_key=ela_artifact_key,
        extracted_doc_meta_json=extracted_doc_meta_json,
        model_used=model_used,
        revision_advisories=advisories,
    )


async def apply_pipeline_outcome_to_analysis(
    session: AsyncSession,
    *,
    repo: AnalysisRepository,
    analysis: Analysis,
    owner_id: uuid.UUID,
    outcome: PipelineOutcome,
) -> None:
    """Persist completed PipelineOutcome atomically into `Analysis`, signals & advisories."""
    signal_rows = [
        AnalysisSignal(
            analysis_id=analysis.id,
            owner_id=owner_id,
            signal_name=sig.signal_name[:64],
            target_axis=sig.target_axis,
            value=_to_decimal(sig.value),
            weight=Decimal(f"{sig.weight:.4f}"),
            effective_weight=Decimal(f"{sig.effective_weight:.4f}"),
            status=sig.status,
            evidence=sig.evidence,
            details=sig.details,
            duration_ms=sig.duration_ms,
        )
        for sig in outcome.signals
    ]
    await repo.replace_signals(session, analysis_id=analysis.id, signals=signal_rows)

    revision_rows = [
        RevisionSuggestion(
            analysis_id=analysis.id,
            owner_id=owner_id,
            span_index=item.span_index,
            span_start=item.span_start,
            span_end=item.span_end,
            span_quote=item.span_quote,
            explanation=item.explanation,
            suggestions_json=list(item.suggestions),
            self_check_questions_json=list(item.self_check_questions),
            is_fallback=item.is_fallback,
        )
        for item in outcome.revision_advisories
    ]
    await repo.replace_revision_suggestions(
        session, analysis_id=analysis.id, suggestions=revision_rows
    )

    analysis.content_sha256 = outcome.content_sha256
    analysis.status = "done"
    analysis.progress = 100
    analysis.ai_probability = Decimal(f"{outcome.ai_probability:.2f}")
    analysis.confidence = Decimal(f"{outcome.confidence:.2f}")
    analysis.verdict_level = outcome.verdict_level
    analysis.explanation = outcome.explanation
    analysis.remediation = outcome.remediation
    analysis.limitations = outcome.limitations
    analysis.suspicious_spans = outcome.suspicious_spans
    analysis.derived_artifacts = outcome.derived_artifacts
    analysis.exif_tree_json = dict(outcome.exif_tree_json or {})
    analysis.ela_artifact_key = outcome.ela_artifact_key
    analysis.extracted_doc_meta_json = dict(outcome.extracted_doc_meta_json or {})
    analysis.model_used = outcome.model_used
    analysis.error_code = None
    analysis.completed_at = datetime.now(UTC)
