"""Isolated worker task executing image forensics or document scoring & report explanation."""

import asyncio
import shutil
import uuid
from datetime import UTC, datetime
from decimal import Decimal
from pathlib import Path

import structlog
from sqlalchemy import delete, select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.forensics.artifacts import persist_derived_overlays
from app.forensics.base import SignalResult
from app.forensics.pipeline import run_image_forensics
from app.models.analysis import Analysis, AnalysisSignal
from app.models.file import FileRecord
from app.schemas.analysis import VerdictLevel
from app.schemas.extraction import ExtractedDocx, ExtractedPdf
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache
from app.services.deepseek import DeepSeekBudgetExceededError, DeepSeekClient
from app.services.doc_signals import (
    extract_embedded_images_from_docx,
    extract_embedded_images_from_pdf,
)
from app.services.document_scoring import DocumentScoringReport, score_document
from app.services.report_explainer import generate_report_explanation
from app.services.storage import StorageService
from app.workers.extractors import extract_docx, extract_pdf

logger = structlog.get_logger(__name__)


async def _stream_to_path(storage: StorageService, *, object_key: str, dest: Path) -> None:
    with dest.open("wb") as handle:
        async for chunk in storage.get_object_stream(object_key):
            handle.write(chunk)


async def _set_progress(
    session_factory: async_sessionmaker[AsyncSession],
    analysis_id: uuid.UUID,
    progress: int,
) -> None:
    async with session_factory() as session:
        rec = await session.get(Analysis, analysis_id)
        if rec is not None and rec.status == "running":
            rec.progress = max(0, min(100, progress))
            await session.commit()


async def _mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
    analysis_id: uuid.UUID,
    error_code: str,
) -> None:
    async with session_factory() as session:
        rec = await session.get(Analysis, analysis_id)
        if rec is None:
            return
        rec.status = "failed"
        rec.error_code = error_code[:64]
        rec.completed_at = datetime.now(UTC)
        await session.commit()


def _to_decimal(val: float | None) -> Decimal | None:
    if val is None:
        return None
    return Decimal(f"{val:.4f}")


async def _persist_completed_analysis(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    analysis_id: uuid.UUID,
    owner_id: uuid.UUID,
    content_sha256: str | None,
    ai_probability: float,
    manipulation_probability: float,
    confidence: float,
    verdict_level: VerdictLevel,
    signals: list[SignalResult],
    explanation: str,
    remediation: list[dict[str, object]],
    limitations: list[str],
    suspicious_spans: list[dict[str, object]],
    derived_artifacts: list[dict[str, object]],
) -> str:
    """Atomically replace any partial signals and mark the analysis done (retry-safe)."""
    async with session_factory() as session:
        rec = await session.get(Analysis, analysis_id)
        if rec is None:
            return "missing"

        # Clear any partial signals left by an interrupted earlier attempt (retry idempotency)
        await session.execute(
            delete(AnalysisSignal).where(AnalysisSignal.analysis_id == analysis_id)
        )
        for sig in signals:
            session.add(
                AnalysisSignal(
                    analysis_id=analysis_id,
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
            )

        rec.content_sha256 = content_sha256
        rec.status = "done"
        rec.progress = 100
        rec.ai_probability = Decimal(f"{ai_probability:.2f}")
        rec.manipulation_probability = Decimal(f"{manipulation_probability:.2f}")
        rec.confidence = Decimal(f"{confidence:.2f}")
        rec.verdict_level = verdict_level
        rec.explanation = explanation
        rec.remediation = remediation
        rec.limitations = limitations
        rec.suspicious_spans = suspicious_spans
        rec.derived_artifacts = derived_artifacts
        rec.error_code = None
        rec.completed_at = datetime.now(UTC)
        await session.commit()
    return "done"


async def process_analysis_job(
    *,
    analysis_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    deepseek_client: DeepSeekClient | None,
    analysis_cache: AnalysisCache[DocumentScoringReport] | None = None,
) -> str:
    """Run complete image forensics or document scoring pipeline for an Analysis record."""
    async with session_factory() as session:
        analysis = await session.get(Analysis, analysis_id)
        if analysis is None or analysis.status == "done":
            return "skipped"

        file_stmt = select(FileRecord).where(
            FileRecord.id == analysis.file_id,
            FileRecord.owner_id == analysis.owner_id,
        )
        file_rec = (await session.execute(file_stmt)).scalar_one_or_none()
        if file_rec is None or file_rec.status != "ready":
            analysis.status = "failed"
            analysis.error_code = "FILE_NOT_READY"
            analysis.completed_at = datetime.now(UTC)
            await session.commit()
            return "failed"

        analysis.status = "running"
        analysis.progress = 10
        analysis.started_at = datetime.now(UTC)
        analysis.error_code = None
        owner_id = analysis.owner_id
        object_key = file_rec.object_key
        file_category: FileCategory = file_rec.file_category  # type: ignore[assignment]
        file_sha256 = file_rec.sha256 or ""
        algorithm_version = analysis.algorithm_version
        await session.commit()

    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"analysis_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "input.bin"

    try:
        await asyncio.wait_for(
            _stream_to_path(storage, object_key=object_key, dest=local_file),
            timeout=settings.worker_validate_timeout_seconds,
        )
        await _set_progress(session_factory, analysis_id, 30)

        derived_records: list[dict[str, object]] = []
        suspicious_spans: list[dict[str, object]] = []
        content_sha256: str | None = file_sha256 or None

        if file_category == "image":
            raw_bytes = await asyncio.to_thread(local_file.read_bytes)
            img_report = await run_image_forensics(
                raw_bytes,
                per_signal_timeout=settings.forensics_signal_timeout_seconds,
                total_timeout=settings.forensics_total_timeout_seconds,
                max_working_dim=settings.forensics_max_working_dim,
            )
            await _set_progress(session_factory, analysis_id, 65)

            if img_report.overlays:
                stored_overlays = await persist_derived_overlays(
                    storage=storage,
                    owner_id=owner_id,
                    analysis_id=analysis_id,
                    overlays=img_report.overlays,
                )
                derived_records = [item.model_dump() for item in stored_overlays]

            ai_prob = img_report.ai_probability
            manip_prob = img_report.manipulation_probability
            confidence = img_report.confidence
            verdict_level = img_report.verdict_level
            signals = img_report.signals
            limitations = img_report.limitations
        else:
            raw_bytes = await asyncio.to_thread(local_file.read_bytes)
            extracted_doc: ExtractedPdf | ExtractedDocx
            if file_category == "pdf":
                extracted_doc = await asyncio.to_thread(extract_pdf, local_file, sha256=file_sha256)
                embedded_imgs = await asyncio.to_thread(extract_embedded_images_from_pdf, raw_bytes)
            else:
                extracted_doc = await asyncio.to_thread(
                    extract_docx, local_file, sha256=file_sha256
                )
                embedded_imgs = await asyncio.to_thread(
                    extract_embedded_images_from_docx, raw_bytes
                )

            if deepseek_client is None:
                raise RuntimeError("DeepSeek client is required for document analysis")
            doc_report = await score_document(
                extracted_doc,
                deepseek_client=deepseek_client,
                owner_id=owner_id,
                algorithm_version=algorithm_version,
                embedded_images=embedded_imgs,
                cache=analysis_cache,
            )
            await _set_progress(session_factory, analysis_id, 65)

            content_sha256 = doc_report.content_sha256
            ai_prob = doc_report.ai_probability
            manip_prob = doc_report.manipulation_probability
            confidence = doc_report.confidence
            verdict_level = doc_report.verdict_level
            signals = doc_report.signals
            limitations = doc_report.limitations
            suspicious_spans = [sp.model_dump() for sp in doc_report.suspicious_spans]

        explainer_out, _used_fallback = await generate_report_explanation(
            deepseek_client=deepseek_client,
            file_category=file_category,
            ai_probability=ai_prob,
            manipulation_probability=manip_prob,
            confidence=confidence,
            verdict_level=verdict_level,
            signals=signals,
            limitations=limitations,
            user_id=str(owner_id),
        )
        await _set_progress(session_factory, analysis_id, 85)

        return await _persist_completed_analysis(
            session_factory=session_factory,
            analysis_id=analysis_id,
            owner_id=owner_id,
            content_sha256=content_sha256,
            ai_probability=ai_prob,
            manipulation_probability=manip_prob,
            confidence=confidence,
            verdict_level=verdict_level,
            signals=signals,
            explanation=explainer_out.explanation,
            remediation=[step.model_dump() for step in explainer_out.remediation],
            limitations=limitations,
            suspicious_spans=suspicious_spans,
            derived_artifacts=derived_records,
        )
    except DeepSeekBudgetExceededError:
        await _mark_failed(session_factory, analysis_id, "TOKEN_BUDGET_EXCEEDED")
        return "failed"
    except TimeoutError:
        logger.warning("worker_analysis_timeout", analysis_id=str(analysis_id))
        await _mark_failed(session_factory, analysis_id, "ANALYSIS_TIMEOUT")
        return "failed"
    except Exception as exc:
        logger.error(
            "worker_analysis_error",
            analysis_id=str(analysis_id),
            error_type=type(exc).__name__,
        )
        await _mark_failed(session_factory, analysis_id, "ANALYSIS_FAILED")
        return "failed"
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
