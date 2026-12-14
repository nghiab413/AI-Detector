"""Isolated worker task executing File v1 image forensics or document AI scoring."""

import asyncio
import shutil
import uuid
from datetime import UTC, datetime
from pathlib import Path

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.i18n import normalize_locale
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.file_repository import FileRepository
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache
from app.services.deepseek import DeepSeekBudgetExceededError, DeepSeekClient
from app.services.document_scoring import DocumentScoringReport
from app.services.storage import StorageService
from app.workers.ai_pipeline import (
    apply_pipeline_outcome_to_analysis,
    execute_ai_pipeline,
)

logger = structlog.get_logger(__name__)


async def _set_progress(
    session_factory: async_sessionmaker[AsyncSession],
    analysis_id: uuid.UUID,
    progress: int,
) -> None:
    repo = AnalysisRepository()
    async with session_factory() as session:
        rec = await repo.get_by_id_worker(session, analysis_id=analysis_id)
        if rec is not None and rec.status == "running":
            rec.progress = max(0, min(100, progress))
            await session.commit()


async def _mark_failed(
    session_factory: async_sessionmaker[AsyncSession],
    analysis_id: uuid.UUID,
    error_code: str,
) -> None:
    repo = AnalysisRepository()
    async with session_factory() as session:
        rec = await repo.get_by_id_worker(session, analysis_id=analysis_id)
        if rec is None:
            return
        rec.status = "failed"
        rec.error_code = error_code[:64]
        rec.completed_at = datetime.now(UTC)
        await session.commit()


async def process_analysis_job(
    *,
    analysis_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    deepseek_client: DeepSeekClient | None,
    analysis_cache: AnalysisCache[DocumentScoringReport] | None = None,
    output_language: str = "vi",
) -> str:
    """Run complete image forensics or document scoring pipeline for a File Analysis record."""
    lang = normalize_locale(output_language)
    analysis_repo = AnalysisRepository()
    file_repo = FileRepository()
    async with session_factory() as session:
        analysis = await analysis_repo.get_by_id_worker(session, analysis_id=analysis_id)
        if analysis is None or analysis.status == "done":
            return "skipped"

        file_rec = (
            await file_repo.get_by_id_scoped(
                session, file_id=analysis.file_id, owner_id=analysis.owner_id
            )
            if analysis.file_id is not None
            else None
        )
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
        await _set_progress(session_factory, analysis_id, 30)
        outcome = await execute_ai_pipeline(
            analysis_id=analysis_id,
            owner_id=owner_id,
            object_key=object_key,
            local_file=local_file,
            file_category=file_category,
            file_sha256=file_sha256,
            algorithm_version=algorithm_version,
            storage=storage,
            settings=settings,
            deepseek_client=deepseek_client,
            analysis_cache=analysis_cache,
            output_language=lang,
            generate_revisions=False,
        )
        await _set_progress(session_factory, analysis_id, 85)

        async with session_factory() as session:
            rec = await analysis_repo.get_by_id_worker(session, analysis_id=analysis_id)
            if rec is None:
                return "missing"
            await apply_pipeline_outcome_to_analysis(
                session,
                repo=analysis_repo,
                analysis=rec,
                owner_id=owner_id,
                outcome=outcome,
            )
            await session.commit()
        return "done"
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
        await asyncio.sleep(0)
