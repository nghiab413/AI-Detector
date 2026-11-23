"""Isolated worker tasks for file validation, extraction, and scheduled storage cleanup."""

import asyncio
import shutil
import uuid
from collections.abc import Callable
from pathlib import Path

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.file import FileRecord
from app.schemas.audit import AuditEventCreate
from app.schemas.extraction import ValidationResult
from app.schemas.file import FileCategory
from app.services.audit import AuditService
from app.services.storage import StorageService
from app.services.storage_cleanup import (
    cleanup_expired_pending_files,
    cleanup_expired_ttl_files,
    cleanup_orphan_objects,
)
from app.workers.extractors import extract_docx, extract_image, extract_pdf
from app.workers.validator import validate_file_path

logger = structlog.get_logger(__name__)

_TIMEOUT_REJECT_REASON = "Tệp mất quá nhiều thời gian xử lý và đã bị từ chối."
_INTERNAL_REJECT_REASON = "Không thể xác thực tệp một cách an toàn."


def _validate_and_extract_sync(
    file_path: Path,
    *,
    work_dir: Path,
    expected_category: FileCategory,
    enable_ocr: bool,
    ocr_timeout_seconds: float,
) -> tuple[ValidationResult, dict[str, object] | None]:
    """Run CPU-bound validation + extraction synchronously inside worker threadpool."""
    validation = validate_file_path(file_path, expected_category=expected_category)
    if not validation.valid:
        return validation, None

    if validation.file_category == "image":
        img_dto = extract_image(
            file_path,
            work_dir=work_dir,
            sha256=validation.sha256,
            enable_ocr=enable_ocr,
            ocr_timeout_seconds=ocr_timeout_seconds,
        )
        return validation, img_dto.model_dump()

    if validation.file_category == "pdf":
        pdf_dto = extract_pdf(file_path, sha256=validation.sha256)
        meta = pdf_dto.model_dump(exclude={"pages"})
        meta["text_preview"] = ("".join(pdf_dto.pages))[:500]
        return validation, meta

    docx_dto = extract_docx(file_path, sha256=validation.sha256)
    meta = docx_dto.model_dump(exclude={"paragraphs"})
    meta["paragraph_count"] = len(docx_dto.paragraphs)
    meta["text_preview"] = ("\n".join(docx_dto.paragraphs))[:500]
    return validation, meta


async def _download_to_temp(storage: StorageService, *, object_key: str, dest_path: Path) -> None:
    """Stream object from RustFS strictly into isolated per-job temp path."""
    with dest_path.open("wb") as handle:
        async for chunk in storage.get_object_stream(object_key):
            handle.write(chunk)


async def process_file_validation(
    *,
    file_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    sync_runner: Callable[..., tuple[ValidationResult, dict[str, object] | None]] = (
        _validate_and_extract_sync
    ),
) -> str:
    """Validate and extract an uploaded file inside an isolated temporary directory."""
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())

    async with session_factory() as session:
        record = await session.get(FileRecord, file_id)
        if record is None or record.status not in ("uploaded", "validating"):
            return "skipped"
        record.status = "validating"
        object_key = record.object_key
        expected_category: FileCategory = record.file_category  # type: ignore[assignment]
        owner_id = record.owner_id
        await session.commit()

    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"job_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "input.bin"

    try:
        await asyncio.wait_for(
            _download_to_temp(storage, object_key=object_key, dest_path=local_file),
            timeout=settings.worker_validate_timeout_seconds,
        )
        validation, extracted_meta = await asyncio.wait_for(
            asyncio.to_thread(
                sync_runner,
                local_file,
                work_dir=job_dir,
                expected_category=expected_category,
                enable_ocr=settings.enable_ocr,
                ocr_timeout_seconds=settings.ocr_timeout_seconds,
            ),
            timeout=settings.worker_validate_timeout_seconds,
        )
    except TimeoutError:
        await _mark_rejected(
            session_factory=session_factory,
            audit=audit,
            file_id=file_id,
            owner_id=owner_id,
            reason=_TIMEOUT_REJECT_REASON,
            audit_code="timeout",
        )
        return "rejected"
    except Exception as exc:
        logger.error("worker_validation_error", file_id=str(file_id), error_type=type(exc).__name__)
        await _mark_rejected(
            session_factory=session_factory,
            audit=audit,
            file_id=file_id,
            owner_id=owner_id,
            reason=_INTERNAL_REJECT_REASON,
            audit_code="internal_error",
        )
        return "rejected"
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)

    if not validation.valid:
        await _mark_rejected(
            session_factory=session_factory,
            audit=audit,
            file_id=file_id,
            owner_id=owner_id,
            reason=validation.reject_reason or _INTERNAL_REJECT_REASON,
            audit_code="validation_failed",
        )
        return "rejected"

    async with session_factory() as session:
        rec = await session.get(FileRecord, file_id)
        if rec is None:
            return "missing"
        rec.status = "ready"
        rec.detected_mime = validation.detected_mime
        rec.sha256 = validation.sha256
        rec.actual_size = validation.size_bytes
        rec.extracted_meta = extracted_meta
        rec.reject_reason = None
        await session.commit()
    return "ready"


async def _mark_rejected(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    audit: AuditService,
    file_id: uuid.UUID,
    owner_id: uuid.UUID,
    reason: str,
    audit_code: str,
) -> None:
    async with session_factory() as session:
        rec = await session.get(FileRecord, file_id)
        if rec is None:
            return
        rec.status = "rejected"
        rec.reject_reason = reason[:255]
        await audit.record(
            session,
            AuditEventCreate(
                actor_user_id=owner_id,
                event_type="file.rejected",
                resource_type="file",
                resource_id=file_id,
                outcome="blocked",
                metadata={"reason_code": audit_code},
            ),
        )
        await session.commit()


async def run_scheduled_cleanup(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
) -> dict[str, int]:
    """Execute pending/TTL/orphan cleanup jobs from worker cron."""
    async with session_factory() as session:
        pending = await cleanup_expired_pending_files(
            session, storage, older_than_minutes=settings.file_pending_ttl_minutes
        )
        ttl = await cleanup_expired_ttl_files(session, storage)
        orphans = await cleanup_orphan_objects(session, storage)
    return {
        "pending_deleted": pending.deleted_db_records,
        "ttl_deleted": ttl.deleted_db_records,
        "orphans_deleted": orphans,
    }
