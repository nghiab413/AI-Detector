"""Worker task validating uploaded appeal evidence attachments via magic bytes & SHA-256."""

import asyncio
import shutil
import uuid
from pathlib import Path

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.policy import AccessScope
from app.repositories.review_repository import ReviewRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.file import category_for_mime
from app.services.audit import AuditService
from app.services.realtime import RealtimePublisher
from app.services.storage import StorageService
from app.workers.extraction_bundle import download_object_to_file
from app.workers.validator import validate_file_path

logger = structlog.get_logger(__name__)


async def process_appeal_attachment_validation(
    *,
    attachment_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: Redis | None = None,
) -> str:
    """Download appeal evidence from RustFS, verify magic bytes/anti-exploit, delete if unsafe."""
    repo = ReviewRepository()
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    publisher = RealtimePublisher(redis, settings) if redis is not None else None

    async with session_factory() as session:
        loaded = await repo.get_attachment_for_worker_system(session, attachment_id=attachment_id)
        if loaded is None:
            return "skipped"
        att, appeal, doc = loaded
        object_key = att.object_key
        mime_type = att.mime_type
        ws_id = att.workspace_id
        appeal_id = appeal.id
        doc_id = doc.id
        author_id = appeal.author_id

    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"appeal_att_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "evidence.bin"

    try:
        expected_cat = category_for_mime(mime_type)
        await asyncio.wait_for(
            download_object_to_file(storage, object_key=object_key, dest_path=local_file),
            timeout=settings.worker_validate_timeout_seconds,
        )
        result = await asyncio.wait_for(
            asyncio.to_thread(validate_file_path, local_file, expected_category=expected_cat),
            timeout=settings.worker_validate_timeout_seconds,
        )
    except Exception:
        logger.exception("appeal_attachment_validation_error", attachment_id=str(attachment_id))
        await _mark_attachment_failed(
            session_factory=session_factory,
            storage=storage,
            repo=repo,
            attachment_id=attachment_id,
            object_key=object_key,
            reason="Không thể xác thực tệp minh chứng an toàn.",
        )
        return "failed"
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)

    if not result.valid or result.detected_mime is None:
        reason = (result.reject_reason or "Tệp minh chứng không hợp lệ.")[:255]
        await _mark_attachment_failed(
            session_factory=session_factory,
            storage=storage,
            repo=repo,
            attachment_id=attachment_id,
            object_key=object_key,
            reason=reason,
        )
        await _broadcast_validation_status(
            session_factory=session_factory,
            repo=repo,
            publisher=publisher,
            ws_id=ws_id,
            doc_id=doc_id,
            appeal_id=appeal_id,
            attachment_id=attachment_id,
            author_id=author_id,
            upload_status="failed",
            validation_error=reason,
        )
        return "rejected"

    async with session_factory() as session:
        loaded_ok = await repo.get_attachment_for_worker_system(
            session, attachment_id=attachment_id
        )
        if loaded_ok is None:
            return "skipped"
        att_ok, _, _ = loaded_ok
        att_ok.mime_type = result.detected_mime
        att_ok.size_bytes = result.size_bytes
        att_ok.sha256 = result.sha256
        att_ok.upload_status = "validated"
        att_ok.validation_error = None
        await audit.record(
            session,
            AuditEventCreate(
                event_type="appeal.attachment_validated",
                actor_user_id=author_id,
                resource_type="appeal_attachment",
                resource_id=attachment_id,
                outcome="success",
                metadata={"appeal_id": str(appeal_id), "mime_type": result.detected_mime},
            ),
        )
        await session.commit()

    await _broadcast_validation_status(
        session_factory=session_factory,
        repo=repo,
        publisher=publisher,
        ws_id=ws_id,
        doc_id=doc_id,
        appeal_id=appeal_id,
        attachment_id=attachment_id,
        author_id=author_id,
        upload_status="validated",
        validation_error=None,
    )
    return "validated"


async def _mark_attachment_failed(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    repo: ReviewRepository,
    attachment_id: uuid.UUID,
    object_key: str,
    reason: str,
) -> None:
    try:
        await storage.delete_object(object_key)
    except Exception:
        logger.warning("appeal_attachment_delete_failed", attachment_id=str(attachment_id))
    async with session_factory() as session:
        loaded = await repo.get_attachment_for_worker_system(session, attachment_id=attachment_id)
        if loaded is not None:
            att, _, _ = loaded
            att.upload_status = "failed"
            att.validation_error = reason[:255]
            await session.commit()


async def _broadcast_validation_status(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    repo: ReviewRepository,
    publisher: RealtimePublisher | None,
    ws_id: uuid.UUID,
    doc_id: uuid.UUID,
    appeal_id: uuid.UUID,
    attachment_id: uuid.UUID,
    author_id: uuid.UUID,
    upload_status: str,
    validation_error: str | None,
) -> None:
    if publisher is None:
        return
    async with session_factory() as session:
        scope = AccessScope(actor_id=author_id, system_role="user", workspace_id=ws_id)
        reviewers = await repo.list_workspace_reviewer_ids(session, scope=scope)
    recipients = tuple(dict.fromkeys([author_id, *reviewers]))
    await publisher.publish_to_users(
        recipients,
        event_type="appeal.attachment_validated",
        data={
            "document_id": str(doc_id),
            "appeal_id": str(appeal_id),
            "attachment_id": str(attachment_id),
            "upload_status": upload_status,
            "validation_error": validation_error,
        },
    )
