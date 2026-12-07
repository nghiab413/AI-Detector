"""Worker tasks for Phase 8 document scan, stale-job recovery & email digest."""

import asyncio
import uuid
from datetime import UTC, datetime

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.repositories.notification_repository import NotificationRepository
from app.services.audit import AuditService
from app.services.jobs import JobService
from app.services.mailer import MailerService
from app.services.notifications import NotificationService
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher
from app.workers.job_runner import (
    JobCancelledError,
    advance_job_progress,
    fail_or_retry_worker_job,
    finish_worker_job,
    start_worker_job,
)

logger = structlog.get_logger(__name__)


async def process_document_scan(
    *,
    version_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None = None,
    queue: JobQueueService | None = None,
    job_id: uuid.UUID | None = None,
) -> str:
    """Execute Phase 8 document scan lifecycle (0->100), cancel checks & notifications."""
    resolved_job_id, skipped = await start_worker_job(
        session_factory=session_factory,
        settings=settings,
        redis=redis,
        job_id=job_id,
        resource_type="document_version",
        resource_id=version_id,
        job_type="scan",
    )
    if skipped:
        return "cancelled"

    notif_svc = NotificationService(settings=settings, queue=queue, redis=redis)
    notif_repo = NotificationRepository()
    publisher = RealtimePublisher(redis, settings) if redis is not None else None
    doc_payload: dict[str, object] | None = None
    doc_recipients: list[uuid.UUID] = []

    try:
        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=25,
        )
        await asyncio.sleep(0.01)

        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=65,
        )

        async with session_factory() as session:
            ver = await session.get(DocumentVersion, version_id)
            doc = await session.get(Document, ver.document_id) if ver is not None else None
            if ver is None or doc is None or doc.deleted_at is not None:
                await finish_worker_job(
                    session_factory=session_factory,
                    settings=settings,
                    redis=redis,
                    job_id=resolved_job_id,
                    result_json={"skipped": True},
                )
                return "skipped"

            if ver.upload_status != "validated":
                raise RuntimeError("DOCUMENT_VERSION_NOT_VALIDATED")

            campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
            doc.submission_status = "pending_review"
            reviewers = await notif_repo.list_workspace_reviewer_ids_system(
                session, workspace_id=doc.workspace_id
            )
            recipients = list(dict.fromkeys([doc.owner_id, *reviewers]))
            title = f"Đã quét xong: {doc.title}"
            camp_label = f" ({campaign.title})" if campaign is not None else ""
            body = (
                f"Phiên bản v{ver.version_no}"
                f" đã hoàn tất chuẩn bị quét{camp_label} và sẵn sàng kiểm duyệt."
            )
            plan = await notif_svc.create_and_stage_notifications(
                session,
                recipient_ids=recipients,
                workspace_id=doc.workspace_id,
                event_type="analysis.completed",
                title=title,
                body=body,
                link_path=f"/documents?workspace_id={doc.workspace_id}",
                metadata_json={"document_id": str(doc.id), "version_id": str(ver.id)},
                dedupe_prefix=f"scan_done:{ver.id}",
            )
            doc_id_str = str(doc.id)
            ws_id_str = str(doc.workspace_id)
            doc_status = doc.submission_status
            doc_payload = {
                "document_id": doc_id_str,
                "workspace_id": ws_id_str,
                "version_id": str(ver.id),
                "submission_status": doc_status,
                "upload_status": ver.upload_status,
            }
            doc_recipients = recipients
            await session.commit()

        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=95,
        )
        await finish_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            result_json={
                "document_id": doc_id_str,
                "version_id": str(version_id),
                "submission_status": doc_status,
            },
        )
        await notif_svc.emit_post_commit(plan)
        if publisher is not None and doc_payload is not None:
            await publisher.publish_to_users(
                doc_recipients, event_type="document.updated", data=doc_payload
            )
        return "completed"
    except JobCancelledError:
        async with session_factory() as session:
            ver = await session.get(DocumentVersion, version_id)
            doc = await session.get(Document, ver.document_id) if ver is not None else None
            if doc is not None and doc.submission_status == "scanning":
                doc.submission_status = "pending_review"
                await session.commit()
        return "cancelled"
    except Exception as exc:
        logger.exception("document_scan_failed", version_id=str(version_id))
        await fail_or_retry_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            queue=queue,
            job_id=resolved_job_id,
            error_code="SCAN_FAILED",
            error_message=str(exc),
            retryable=False,
            arq_func="scan_document_version_job",
            args=(str(version_id), str(resolved_job_id) if resolved_job_id else None),
        )
        return "failed"


async def run_stale_job_recovery(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None = None,
    queue: JobQueueService | None = None,
    now: datetime | None = None,
) -> dict[str, int]:
    """Recover stalled `running` jobs via backoff re-queue or dead-letter marking."""
    audit = AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    job_svc = JobService(settings=settings, queue=queue, redis=redis, audit=audit)
    async with session_factory() as session:
        tickets, dead_count = await job_svc.recover_stale_jobs(
            session, now=now or datetime.now(UTC)
        )
        await session.commit()
    for ticket in tickets:
        await job_svc.dispatch_ticket(ticket)
    return {"requeued": len(tickets), "dead_lettered": dead_count}


async def run_daily_notification_digest(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    mailer: MailerService,
    now: datetime | None = None,
) -> dict[str, int]:
    """Cron task aggregating daily digest emails for opted-in users cleanly."""
    notif_svc = NotificationService(settings=settings)
    async with session_factory() as session:
        stats = await notif_svc.send_daily_digests(
            session, mailer=mailer, now=now or datetime.now(UTC)
        )
        await session.commit()
    return stats
