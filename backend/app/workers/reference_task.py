"""Worker task for validating, extracting & indexing Workspace Reference Documents (Phase 10)."""

import asyncio
import shutil
import uuid
from pathlib import Path

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.repositories.notification_repository import NotificationRepository
from app.repositories.reference_repository import ReferenceRepository
from app.repositories.similarity_repository import SimilarityRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.file import FileCategory
from app.services.audit import AuditService
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher
from app.services.similarity_cache import bump_workspace_corpus_version
from app.services.storage import StorageService
from app.similarity import build_winnowing_fingerprints, tokenize_vietnamese_document
from app.workers.extraction_bundle import (
    ExtractedBundle,
    download_object_to_file,
    extract_validated_bundle_sync,
)
from app.workers.job_runner import (
    advance_job_progress,
    fail_or_retry_worker_job,
    finish_worker_job,
    start_worker_job,
)

logger = structlog.get_logger(__name__)


def _expected_category_from_mime(mime_type: str) -> FileCategory:
    low = mime_type.lower()
    if low.startswith("image/"):
        return "image"
    if low == "application/pdf":
        return "pdf"
    return "docx"


async def process_reference_index(
    *,
    reference_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: Redis | None = None,
    queue: JobQueueService | None = None,
    job_id: uuid.UUID | None = None,
) -> str:
    """Validate uploaded ReferenceDocument, extract normalized text/hashes & index fingerprints."""
    ref_repo = ReferenceRepository()
    sim_repo = SimilarityRepository()
    notif_repo = NotificationRepository()
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    publisher = RealtimePublisher(redis, settings) if redis is not None else None

    resolved_job_id, skipped = await start_worker_job(
        session_factory=session_factory,
        settings=settings,
        redis=redis,
        job_id=job_id,
        resource_type="reference_document",
        resource_id=reference_id,
        job_type="reference_index",
    )
    if skipped:
        return "cancelled"

    async with session_factory() as session:
        ref = await ref_repo.get_for_worker_system(session, reference_id=reference_id)
        if ref is None:
            return "skipped"
        ws_id = ref.workspace_id
        object_key = ref.object_key
        mime_type = ref.mime_type
        uploader_id = ref.uploaded_by
        title = ref.title

    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"ref_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "ref.bin"
    expected_cat = _expected_category_from_mime(mime_type)

    try:
        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=30,
        )
        await asyncio.wait_for(
            download_object_to_file(storage, object_key=object_key, dest_path=local_file),
            timeout=settings.worker_validate_timeout_seconds,
        )
        bundle: ExtractedBundle = await asyncio.wait_for(
            asyncio.to_thread(
                extract_validated_bundle_sync,
                local_file,
                work_dir=job_dir,
                expected_category=expected_cat,
                enable_ocr=settings.enable_ocr,
                ocr_timeout_seconds=settings.ocr_timeout_seconds,
            ),
            timeout=settings.worker_validate_timeout_seconds,
        )
    except Exception as exc:
        logger.exception("reference_index_failed", reference_id=str(reference_id))
        async with session_factory() as session:
            ref_err = await ref_repo.get_for_worker_system(session, reference_id=reference_id)
            if ref_err is not None:
                ref_err.status = "failed"
                ref_err.error_code = "REFERENCE_INDEX_FAILED"
                await session.commit()
        await fail_or_retry_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            queue=queue,
            job_id=resolved_job_id,
            error_code="REFERENCE_INDEX_FAILED",
            error_message=str(exc),
            retryable=False,
        )
        return "failed"
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)

    validation = bundle.validation
    if not validation.valid or validation.detected_mime is None:
        async with session_factory() as session:
            ref_bad = await ref_repo.get_for_worker_system(session, reference_id=reference_id)
            if ref_bad is not None:
                ref_bad.status = "failed"
                ref_bad.error_code = "VALIDATION_REJECTED"
                await session.commit()
        await storage.delete_object(object_key)
        await fail_or_retry_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            queue=queue,
            job_id=resolved_job_id,
            error_code="VALIDATION_REJECTED",
            error_message=validation.reject_reason or "Invalid reference file.",
            retryable=False,
        )
        return "failed"

    extracted_key: str | None = None
    if bundle.normalized_text:
        extracted_key = f"workspaces/{ws_id}/references/{reference_id}_text.txt"
        await storage.put_bytes(
            object_key=extracted_key,
            data=bundle.normalized_text.encode("utf-8"),
            content_type="text/plain; charset=utf-8",
        )

    fingerprints = (
        build_winnowing_fingerprints(tokenize_vietnamese_document(bundle.normalized_text))
        if bundle.normalized_text
        else []
    )
    reviewers: list[uuid.UUID] = []
    async with session_factory() as session:
        ref_row = await ref_repo.get_for_worker_system(session, reference_id=reference_id)
        if ref_row is None:
            return "skipped"
        ref_row.mime_type = validation.detected_mime
        ref_row.media_kind = "image" if validation.file_category == "image" else "document"
        ref_row.size_bytes = validation.size_bytes
        ref_row.sha256 = validation.sha256.lower()
        ref_row.extracted_text_key = extracted_key
        ref_row.word_count = bundle.word_count
        ref_row.image_phash = bundle.phash
        ref_row.image_dhash = bundle.dhash
        ref_row.embedded_image_hashes_json = bundle.embedded_image_hashes
        ref_row.metadata_json = bundle.metadata_json
        ref_row.status = "indexed"
        ref_row.error_code = None

        await sim_repo.replace_reference_fingerprints_system(
            session,
            workspace_id=ws_id,
            reference_id=ref_row.id,
            fingerprints=fingerprints,
        )
        await audit.record(
            session,
            AuditEventCreate(
                actor_user_id=uploader_id,
                event_type="reference.indexed",
                resource_type="reference_document",
                resource_id=ref_row.id,
                outcome="success",
                metadata={"workspace_id": str(ws_id), "fingerprints": len(fingerprints)},
            ),
        )
        reviewers = await notif_repo.list_workspace_reviewer_ids_system(session, workspace_id=ws_id)
        await session.commit()

    await bump_workspace_corpus_version(redis, workspace_id=ws_id)
    result_payload = {
        "reference_id": str(reference_id),
        "workspace_id": str(ws_id),
        "title": title,
        "status": "indexed",
        "fingerprints_count": len(fingerprints),
    }
    await finish_worker_job(
        session_factory=session_factory,
        settings=settings,
        redis=redis,
        job_id=resolved_job_id,
        result_json=result_payload,
    )
    if publisher is not None and reviewers:
        await publisher.publish_to_users(
            reviewers, event_type="reference.updated", data=result_payload
        )
    return "indexed"
