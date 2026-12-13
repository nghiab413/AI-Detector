"""Worker tasks for v2 document AI scan, stale-job recovery & email digest."""

import asyncio
import shutil
import uuid
from dataclasses import dataclass
from datetime import UTC, datetime
from pathlib import Path

import structlog
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.core.i18n import normalize_locale
from app.models.analysis import Analysis
from app.models.campaign import Campaign
from app.models.document import Document, DocumentVersion
from app.models.job import Job
from app.models.user import User
from app.models.workspace import Workspace
from app.repositories.analysis_repository import AnalysisRepository
from app.repositories.notification_repository import NotificationRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.file import FileCategory
from app.services.analysis_cache import AnalysisCache
from app.services.audit import AuditService
from app.services.deepseek import DeepSeekBudgetExceededError, DeepSeekClient
from app.services.developer import DeveloperService
from app.services.document_scoring import DocumentScoringReport
from app.services.jobs import JobService, StagedDispatch
from app.services.mailer import MailerService
from app.services.notifications import NotificationDispatchPlan, NotificationService
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher
from app.services.storage import StorageService
from app.workers.ai_pipeline import (
    PipelineOutcome,
    apply_pipeline_outcome_to_analysis,
    execute_ai_pipeline,
)
from app.workers.job_runner import (
    JobCancelledError,
    advance_job_progress,
    fail_or_retry_worker_job,
    finish_worker_job,
    is_job_cancel_requested,
    start_worker_job,
)

logger = structlog.get_logger(__name__)


@dataclass(frozen=True, slots=True)
class _PreparedScanContext:
    document_id: uuid.UUID
    version_id: uuid.UUID
    workspace_id: uuid.UUID
    owner_id: uuid.UUID
    analysis_id: uuid.UUID
    run_no: int
    object_key: str
    file_category: FileCategory
    file_sha256: str
    doc_title: str
    version_no: int
    threshold: float
    campaign_title: str | None
    campaign_context: dict[str, object] | None
    language: str
    algorithm_version: str


def _resolve_file_category(ver: DocumentVersion) -> FileCategory:
    if ver.media_kind == "image" or (ver.mime_type or "").startswith("image/"):
        return "image"
    if (ver.mime_type or "").lower() == "application/pdf":
        return "pdf"
    return "docx"


async def _prepare_scan_context(
    session: AsyncSession,
    *,
    version_id: uuid.UUID,
    resolved_job_id: uuid.UUID | None,
    settings: Settings,
    explicit_lang: str | None,
) -> _PreparedScanContext | None:
    analysis_repo = AnalysisRepository()
    ver = await session.get(DocumentVersion, version_id)
    doc = await session.get(Document, ver.document_id) if ver is not None else None
    if ver is None or doc is None or doc.deleted_at is not None:
        return None
    if ver.upload_status != "validated":
        raise RuntimeError("DOCUMENT_VERSION_NOT_VALIDATED")

    campaign = await session.get(Campaign, doc.campaign_id) if doc.campaign_id else None
    workspace = await session.get(Workspace, doc.workspace_id)
    owner = await session.get(User, doc.owner_id)
    job = await session.get(Job, resolved_job_id) if resolved_job_id is not None else None

    job_payload = dict(job.payload_json or {}) if job is not None else {}
    job_lang_raw = job_payload.get("output_language")
    lang = normalize_locale(
        explicit_lang
        or (str(job_lang_raw) if isinstance(job_lang_raw, str) else None)
        or (owner.locale if owner is not None else "vi")
    )

    threshold = (
        float(campaign.ai_flag_threshold)
        if campaign is not None
        else (float(workspace.default_ai_flag_threshold) if workspace is not None else 70.0)
    )
    campaign_context: dict[str, object] | None = (
        {"campaign_title": campaign.title, "ai_flag_threshold": threshold}
        if campaign is not None
        else None
    )

    analysis: Analysis | None = None
    pre_id_raw = job_payload.get("analysis_id")
    if isinstance(pre_id_raw, str):
        try:
            candidate = await session.get(Analysis, uuid.UUID(pre_id_raw))
            if candidate is not None and candidate.document_version_id == ver.id:
                analysis = candidate
        except ValueError:
            analysis = None

    if analysis is None:
        analysis = await analysis_repo.find_active_for_version(session, version_id=ver.id)

    now = datetime.now(UTC)
    if analysis is None:
        next_run = await analysis_repo.next_run_no_for_version(session, version_id=ver.id)
        analysis = Analysis(
            owner_id=doc.owner_id,
            workspace_id=doc.workspace_id,
            document_version_id=ver.id,
            file_id=None,
            run_no=next_run,
            algorithm_version=settings.algorithm_version,
            content_sha256=ver.sha256,
            status="running",
            progress=15,
            started_at=now,
        )
        await analysis_repo.add(session, analysis)
    else:
        analysis.status = "running"
        analysis.progress = max(analysis.progress, 15)
        analysis.started_at = analysis.started_at or now
        analysis.error_code = None

    return _PreparedScanContext(
        document_id=doc.id,
        version_id=ver.id,
        workspace_id=doc.workspace_id,
        owner_id=doc.owner_id,
        analysis_id=analysis.id,
        run_no=analysis.run_no,
        object_key=ver.object_key,
        file_category=_resolve_file_category(ver),
        file_sha256=ver.sha256 or "",
        doc_title=doc.title,
        version_no=ver.version_no,
        threshold=threshold,
        campaign_title=campaign.title if campaign is not None else None,
        campaign_context=campaign_context,
        language=lang,
        algorithm_version=analysis.algorithm_version,
    )


async def _stage_scan_notifications(
    session: AsyncSession,
    *,
    notif_svc: NotificationService,
    doc: Document,
    ver: DocumentVersion,
    ctx_info: _PreparedScanContext,
    outcome: PipelineOutcome,
    is_flagged: bool,
    reviewers: list[uuid.UUID],
) -> tuple[list[NotificationDispatchPlan], list[uuid.UUID]]:
    plans: list[NotificationDispatchPlan] = []
    camp_suffix = f" ({ctx_info.campaign_title})" if ctx_info.campaign_title else ""
    pct = f"{outcome.ai_probability:.1f}%"
    link_path = f"/documents/{doc.id}/analysis?workspace_id={doc.workspace_id}&version_id={ver.id}"
    meta = {
        "document_id": str(doc.id),
        "version_id": str(ver.id),
        "analysis_id": str(ctx_info.analysis_id),
        "run_no": ctx_info.run_no,
        "ai_probability": round(outcome.ai_probability, 2),
        "flagged": is_flagged,
    }

    owner_plan = await notif_svc.create_and_stage_notifications(
        session,
        recipient_ids=[doc.owner_id],
        workspace_id=doc.workspace_id,
        event_type="analysis.completed",
        title=f"Đã phân tích xong: {doc.title}",
        body=(
            f"Phiên bản v{ver.version_no} (lượt #{ctx_info.run_no}){camp_suffix} "
            f"đạt xác suất AI {pct}."
        ),
        link_path=link_path,
        metadata_json=meta,
        dedupe_prefix=f"scan_done:{ctx_info.analysis_id}:owner",
    )
    plans.append(owner_plan)

    other_reviewers = [rid for rid in reviewers if rid != doc.owner_id]
    if other_reviewers:
        rev_event = "submission.flagged" if is_flagged else "analysis.completed"
        rev_title = (
            f"Cảnh báo ngưỡng AI: {doc.title}" if is_flagged else f"Đã phân tích xong: {doc.title}"
        )
        rev_body = (
            f"Bài nộp {doc.title} (v{ver.version_no}){camp_suffix} đạt {pct} "
            f"(>= ngưỡng {ctx_info.threshold:.0f}%) và cần kiểm duyệt."
            if is_flagged
            else f"Phiên bản v{ver.version_no}{camp_suffix} đã hoàn tất phân tích ({pct})."
        )
        rev_plan = await notif_svc.create_and_stage_notifications(
            session,
            recipient_ids=other_reviewers,
            workspace_id=doc.workspace_id,
            event_type=rev_event,
            title=rev_title,
            body=rev_body,
            link_path=link_path,
            metadata_json=meta,
            dedupe_prefix=f"scan_{'flag' if is_flagged else 'done'}:{ctx_info.analysis_id}:rev",
        )
        plans.append(rev_plan)

    all_recipients = list(dict.fromkeys([doc.owner_id, *reviewers]))
    return plans, all_recipients


async def _mark_scan_failure_state(
    session_factory: async_sessionmaker[AsyncSession],
    *,
    version_id: uuid.UUID,
    analysis_id: uuid.UUID | None,
    error_code: str,
) -> None:
    async with session_factory() as session:
        if analysis_id is not None:
            rec = await session.get(Analysis, analysis_id)
            if rec is not None and rec.status != "done":
                rec.status = "failed"
                rec.error_code = error_code[:64]
                rec.completed_at = datetime.now(UTC)
        ver = await session.get(DocumentVersion, version_id)
        doc = await session.get(Document, ver.document_id) if ver is not None else None
        if doc is not None and doc.submission_status == "scanning":
            doc.submission_status = "pending_review"
        await session.commit()


async def process_document_scan(
    *,
    version_id: uuid.UUID,
    session_factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    redis: Redis | None = None,
    queue: JobQueueService | None = None,
    job_id: uuid.UUID | None = None,
    storage: StorageService | None = None,
    deepseek_client: DeepSeekClient | None = None,
    analysis_cache: AnalysisCache[DocumentScoringReport] | None = None,
    output_language: str | None = None,
) -> str:
    """Execute full Phase 9 AI scan pipeline on a validated DocumentVersion."""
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

    active_storage = storage or StorageService(settings)
    notif_svc = NotificationService(settings=settings, queue=queue, redis=redis)
    notif_repo = NotificationRepository()
    analysis_repo = AnalysisRepository()
    audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
    publisher = RealtimePublisher(redis, settings) if redis is not None else None

    ctx_info: _PreparedScanContext | None = None
    base_temp = Path(settings.worker_temp_dir)
    job_dir = base_temp / f"scan_{uuid.uuid4().hex}"
    job_dir.mkdir(parents=True, exist_ok=True)
    local_file = job_dir / "input.bin"

    try:
        async with session_factory() as session:
            ctx_info = await _prepare_scan_context(
                session,
                version_id=version_id,
                resolved_job_id=resolved_job_id,
                settings=settings,
                explicit_lang=output_language,
            )
            if ctx_info is None:
                await session.rollback()
                await finish_worker_job(
                    session_factory=session_factory,
                    settings=settings,
                    redis=redis,
                    job_id=resolved_job_id,
                    result_json={"skipped": True},
                )
                return "skipped"
            await session.commit()

        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=30,
        )

        outcome = await execute_ai_pipeline(
            analysis_id=ctx_info.analysis_id,
            owner_id=ctx_info.owner_id,
            object_key=ctx_info.object_key,
            local_file=local_file,
            file_category=ctx_info.file_category,
            file_sha256=ctx_info.file_sha256,
            algorithm_version=ctx_info.algorithm_version,
            storage=active_storage,
            settings=settings,
            deepseek_client=deepseek_client,
            analysis_cache=analysis_cache,
            output_language=ctx_info.language,
            campaign_context=ctx_info.campaign_context,
            generate_revisions=True,
        )

        await advance_job_progress(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            job_id=resolved_job_id,
            progress=75,
        )

        if resolved_job_id is not None and await is_job_cancel_requested(
            session_factory, job_id=resolved_job_id, redis=redis
        ):
            raise JobCancelledError

        is_flagged = float(outcome.ai_probability) >= ctx_info.threshold
        job_svc = JobService(settings=settings, queue=queue, redis=redis, audit=audit)
        sim_ticket: StagedDispatch | None = None
        doc_payload: dict[str, object]
        analysis_payload: dict[str, object]
        plans: list[NotificationDispatchPlan]
        recipients: list[uuid.UUID]

        async with session_factory() as session:
            analysis_obj = await session.get(Analysis, ctx_info.analysis_id)
            ver = await session.get(DocumentVersion, version_id)
            doc = await session.get(Document, ver.document_id) if ver is not None else None
            if analysis_obj is None or ver is None or doc is None or doc.deleted_at is not None:
                await session.rollback()
                return "skipped"

            await apply_pipeline_outcome_to_analysis(
                session,
                repo=analysis_repo,
                analysis=analysis_obj,
                owner_id=doc.owner_id,
                outcome=outcome,
            )
            doc.submission_status = "flagged" if is_flagged else "pending_review"

            if analysis_obj.run_no == 1:
                _, sim_ticket = await job_svc.stage_job(
                    session,
                    queue_name="analysis",
                    job_type="similarity",
                    workspace_id=doc.workspace_id,
                    created_by=doc.owner_id,
                    resource_type="document_version",
                    resource_id=ver.id,
                    arq_func="similarity_check_job",
                    args=(str(ver.id),),
                    idempotency_key=f"sim_auto:{ver.id}",
                    payload_json={
                        "document_id": str(doc.id),
                        "version_id": str(ver.id),
                        "title": doc.title,
                        "output_language": ctx_info.language,
                    },
                )

            await audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=doc.owner_id,
                    event_type="document.scan_completed",
                    resource_type="document",
                    resource_id=doc.id,
                    outcome="success",
                    metadata={
                        "version_id": str(ver.id),
                        "analysis_id": str(analysis_obj.id),
                        "run_no": analysis_obj.run_no,
                        "ai_probability": round(outcome.ai_probability, 2),
                        "threshold": ctx_info.threshold,
                        "flagged": is_flagged,
                    },
                ),
            )

            reviewers = await notif_repo.list_workspace_reviewer_ids_system(
                session, workspace_id=doc.workspace_id
            )
            plans, recipients = await _stage_scan_notifications(
                session,
                notif_svc=notif_svc,
                doc=doc,
                ver=ver,
                ctx_info=ctx_info,
                outcome=outcome,
                is_flagged=is_flagged,
                reviewers=reviewers,
            )
            doc_status = doc.submission_status
            doc_payload = {
                "document_id": str(doc.id),
                "workspace_id": str(doc.workspace_id),
                "version_id": str(ver.id),
                "analysis_id": str(analysis_obj.id),
                "run_no": analysis_obj.run_no,
                "ai_probability": round(outcome.ai_probability, 2),
                "submission_status": doc_status,
                "upload_status": ver.upload_status,
            }
            analysis_payload = {
                "analysis_id": str(analysis_obj.id),
                "document_id": str(doc.id),
                "version_id": str(ver.id),
                "run_no": analysis_obj.run_no,
                "status": "done",
                "ai_probability": round(outcome.ai_probability, 2),
                "verdict_level": outcome.verdict_level,
            }
            dev_audit = AuditService(ip_hash_salt=settings.require_jwt_secret())
            dev_svc = DeveloperService(settings=settings, audit=dev_audit, redis=redis)
            webhook_delivery_ids: list[uuid.UUID] = await dev_svc.stage_workspace_event_deliveries(
                session,
                workspace_id=doc.workspace_id,
                event_type="analysis.completed",
                data=analysis_payload,
            )
            if is_flagged:
                webhook_delivery_ids.extend(
                    await dev_svc.stage_workspace_event_deliveries(
                        session,
                        workspace_id=doc.workspace_id,
                        event_type="submission.flagged",
                        data=doc_payload,
                    )
                )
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
            result_json=doc_payload,
        )
        await job_svc.dispatch_ticket(sim_ticket)
        if queue is not None:
            for delivery_id in webhook_delivery_ids:
                await queue.enqueue(
                    "deliver_webhook_job",
                    str(delivery_id),
                    queue="default",
                    job_id=f"whdel:{delivery_id}",
                )
        for plan in plans:
            await notif_svc.emit_post_commit(plan)
        if publisher is not None:
            await publisher.publish_to_users(
                recipients, event_type="document.updated", data=doc_payload
            )
            await publisher.publish_to_users(
                recipients, event_type="analysis.completed", data=analysis_payload
            )
        return "completed"
    except JobCancelledError:
        await _mark_scan_failure_state(
            session_factory,
            version_id=version_id,
            analysis_id=ctx_info.analysis_id if ctx_info else None,
            error_code="SCAN_CANCELLED",
        )
        return "cancelled"
    except DeepSeekBudgetExceededError as exc:
        logger.warning("document_scan_budget_exceeded", version_id=str(version_id))
        await _mark_scan_failure_state(
            session_factory,
            version_id=version_id,
            analysis_id=ctx_info.analysis_id if ctx_info else None,
            error_code="TOKEN_BUDGET_EXCEEDED",
        )
        await fail_or_retry_worker_job(
            session_factory=session_factory,
            settings=settings,
            redis=redis,
            queue=queue,
            job_id=resolved_job_id,
            error_code="TOKEN_BUDGET_EXCEEDED",
            error_message=str(exc),
            retryable=False,
        )
        return "failed"
    except Exception as exc:
        logger.exception("document_scan_failed", version_id=str(version_id))
        await _mark_scan_failure_state(
            session_factory,
            version_id=version_id,
            analysis_id=ctx_info.analysis_id if ctx_info else None,
            error_code="SCAN_FAILED",
        )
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
    finally:
        shutil.rmtree(job_dir, ignore_errors=True)
        await asyncio.sleep(0)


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
