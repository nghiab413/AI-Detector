"""arq worker entrypoint and WorkerSettings configuration."""

import uuid
from typing import Any, ClassVar

import structlog
from arq import cron
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, register_redacted_secrets
from app.core.rate_limit import create_redis_client
from app.db.session import create_engine_from_settings
from app.services.analysis_cache import RedisAnalysisCache
from app.services.deepseek import HttpDeepSeekClient, RedisTokenBudgetTracker
from app.services.document_scoring import DocumentScoringReport
from app.services.mailer import MailerService
from app.services.queue import JobQueueService, build_arq_redis_settings
from app.services.storage import StorageService
from app.workers.analysis_task import process_analysis_job
from app.workers.appeal_task import process_appeal_attachment_validation
from app.workers.avatar_task import process_avatar_image, process_workspace_cover_image
from app.workers.cleanup_task import run_auth_and_webhook_cleanup
from app.workers.document_task import (
    process_document_version_validation,
    run_scheduled_trash_purge,
)
from app.workers.export_task import process_pdf_export, process_tabular_export
from app.workers.reference_task import process_reference_index
from app.workers.scan_task import (
    process_document_scan,
    run_daily_notification_digest,
    run_stale_job_recovery,
)
from app.workers.similarity_task import process_similarity_check
from app.workers.tasks import process_file_validation, run_scheduled_cleanup
from app.workers.webhook_task import process_webhook_delivery

logger = structlog.get_logger(__name__)


async def process_avatar_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    user_id: str,
    raw_object_key: str,
) -> str:
    """arq job entrypoint for avatar validation, EXIF stripping, and WebP storage."""
    return await process_avatar_image(
        user_id=uuid.UUID(user_id),
        raw_object_key=raw_object_key,
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        audit=ctx.get("audit"),
    )


async def process_workspace_cover_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    workspace_id: str,
    actor_user_id: str,
    raw_object_key: str,
) -> str:
    """arq job entrypoint for workspace cover EXIF stripping and WebP storage."""
    return await process_workspace_cover_image(
        workspace_id=uuid.UUID(workspace_id),
        actor_user_id=uuid.UUID(actor_user_id),
        raw_object_key=raw_object_key,
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        audit=ctx.get("audit"),
    )


async def validate_and_extract_file(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    file_id: str,
) -> str:
    """arq task wrapper that validates and extracts an uploaded file."""
    return await process_file_validation(
        file_id=uuid.UUID(file_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
    )


async def validate_document_version_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    version_id: str,
    job_id: str | None = None,
) -> str:
    """arq task validating Phase 7 DocumentVersion, SHA-256 dedupe, and auto-scan."""
    return await process_document_version_validation(
        version_id=uuid.UUID(version_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
        queue=ctx.get("queue"),
        job_id=uuid.UUID(job_id) if job_id else None,
    )


async def scan_document_version_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    version_id: str,
    job_id: str | None = None,
    output_language: str | None = None,
) -> str:
    """arq task running Phase 9 document AI scan with realtime progress & notifications."""
    return await process_document_scan(
        version_id=uuid.UUID(version_id),
        session_factory=ctx["session_factory"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
        queue=ctx.get("queue"),
        job_id=uuid.UUID(job_id) if job_id else None,
        storage=ctx.get("storage"),
        deepseek_client=ctx.get("deepseek"),
        analysis_cache=ctx.get("analysis_cache"),
        output_language=output_language,
    )


async def similarity_check_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    version_id: str,
    job_id: str | None = None,
    output_language: str | None = None,
) -> str:
    """arq task running Phase 10 plagiarism / similarity matching on `analysis` queue."""
    return await process_similarity_check(
        version_id=uuid.UUID(version_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
        queue=ctx.get("queue"),
        job_id=uuid.UUID(job_id) if job_id else None,
        output_language=output_language,
    )


async def index_reference_document_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    reference_id: str,
    job_id: str | None = None,
) -> str:
    """arq task indexing a Reference Library document cleanly on `analysis` queue."""
    return await process_reference_index(
        reference_id=uuid.UUID(reference_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
        queue=ctx.get("queue"),
        job_id=uuid.UUID(job_id) if job_id else None,
    )


async def recover_stale_jobs_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
) -> dict[str, int]:
    """arq cron recovering stuck running jobs past stale timeout cleanly."""
    return await run_stale_job_recovery(
        session_factory=ctx["session_factory"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
        queue=ctx.get("queue"),
    )


async def run_notification_digest_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
) -> dict[str, int]:
    """arq cron aggregating unread notifications into daily email digests."""
    return await run_daily_notification_digest(
        session_factory=ctx["session_factory"],
        settings=ctx["settings"],
        mailer=ctx["mailer"],
    )


async def run_trash_purge_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
) -> dict[str, int]:
    """arq cron task permanently removing Trash documents past retention window."""
    return await run_scheduled_trash_purge(
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
    )


async def run_analysis_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    analysis_id: str,
    output_language: str = "vi",
) -> str:
    """arq task wrapper executing image forensics or document scoring & report explanation."""
    return await process_analysis_job(
        analysis_id=uuid.UUID(analysis_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        deepseek_client=ctx["deepseek"],
        analysis_cache=ctx["analysis_cache"],
        output_language=output_language,
    )


async def run_storage_cleanup(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
) -> dict[str, int]:
    """arq cron job removing stale pending uploads, TTL-expired files, and orphans."""
    return await run_scheduled_cleanup(
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
    )


async def send_email_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    to_email: str,
    subject: str,
    template_name: str,
    context: dict[str, object],
    text_fallback: str | None = None,
    locale: str | None = None,
) -> str:
    """arq task delivering a templated email via MailerService on the `default` queue."""
    mailer: MailerService = ctx["mailer"]
    await mailer.send_templated_email(
        to_email=to_email,
        subject=subject,
        template_name=template_name,
        context=context,
        text_fallback=text_fallback,
        locale=locale,
    )
    return "sent"


async def validate_appeal_attachment_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    attachment_id: str,
) -> str:
    """arq task validating Phase 11 appeal evidence attachment via magic bytes & SHA-256."""
    return await process_appeal_attachment_validation(
        attachment_id=uuid.UUID(attachment_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
    )


async def generate_pdf_export_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    export_id: str,
    job_id: str,
) -> str:
    """arq task rendering Phase 12 PDF+QR verification report on `default` queue."""
    return await process_pdf_export(
        export_id=uuid.UUID(export_id),
        job_id=uuid.UUID(job_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
    )


async def generate_tabular_export_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    export_id: str,
    job_id: str,
) -> str:
    """arq task building Phase 12 formula-safe CSV/XLSX summary on `default` queue."""
    return await process_tabular_export(
        export_id=uuid.UUID(export_id),
        job_id=uuid.UUID(job_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
        redis=ctx.get("redis"),
    )


async def deliver_webhook_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
    delivery_id: str,
) -> str:
    """arq task delivering Phase 12 SSRF-safe HMAC-signed webhook on `default` queue."""
    return await process_webhook_delivery(
        delivery_id=uuid.UUID(delivery_id),
        session_factory=ctx["session_factory"],
        settings=ctx["settings"],
        queue=ctx.get("queue"),
    )


async def startup(ctx: dict[str, Any]) -> None:  # arq lifecycle hook signature
    """Initialize DB engine, Redis cache/budget, StorageService, and DeepSeek client."""
    settings = get_settings()
    configure_logging(settings.log_level)
    register_redacted_secrets(settings.secret_values())
    engine = create_engine_from_settings(settings)
    redis_client = create_redis_client(settings, db=1)
    budget = RedisTokenBudgetTracker(
        redis_client, daily_limit=settings.deepseek_daily_token_budget_per_user
    )
    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["redis"] = redis_client
    ctx["session_factory"] = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    ctx["storage"] = StorageService(settings)
    ctx["mailer"] = MailerService(settings)
    ctx["queue"] = JobQueueService(settings, db=0)
    ctx["deepseek"] = HttpDeepSeekClient.from_settings(settings, budget_tracker=budget)
    ctx["analysis_cache"] = RedisAnalysisCache[DocumentScoringReport](redis_client)
    logger.info("worker_started", role=settings.app_role)


async def run_auth_webhook_cleanup_job(
    # arq context dict holds heterogeneous runtime dependencies
    ctx: dict[str, Any],
) -> dict[str, int]:
    """Scheduled cron job purging expired auth tokens and old webhook deliveries."""
    return await run_auth_and_webhook_cleanup(session_factory=ctx["session_factory"])


async def shutdown(ctx: dict[str, Any]) -> None:  # arq lifecycle hook signature
    """Dispose worker DB engine and Redis client cleanly."""
    queue_svc: JobQueueService | None = ctx.get("queue")
    if queue_svc is not None:
        await queue_svc.close()
    redis_client: Redis | None = ctx.get("redis")
    if redis_client is not None:
        await redis_client.aclose()
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()
    logger.info("worker_stopped")


def _worker_redis_settings() -> Any:  # arq expects RedisSettings class attribute
    settings: Settings = get_settings()
    return build_arq_redis_settings(settings, db=0)


ANALYSIS_QUEUE_NAME = "arq:analysis"
DEFAULT_QUEUE_NAME = "arq:default"


class AnalysisWorkerSettings:
    """arq worker for heavy validation, AI forensics, and similarity jobs (`analysis` queue)."""

    queue_name = ANALYSIS_QUEUE_NAME
    functions: ClassVar[list[Any]] = [
        validate_and_extract_file,
        validate_document_version_job,
        scan_document_version_job,
        similarity_check_job,
        index_reference_document_job,
        run_analysis_job,
        process_avatar_job,
        process_workspace_cover_job,
    ]  # arq expects heterogeneous fns
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _worker_redis_settings()
    max_jobs = 4
    job_timeout = 180
    max_tries = 2
    health_check_interval = 10


class DefaultWorkerSettings:
    """arq worker for lightweight mail, export, webhook, and cleanup jobs (`default` queue)."""

    queue_name = DEFAULT_QUEUE_NAME
    functions: ClassVar[list[Any]] = [
        run_storage_cleanup,
        run_trash_purge_job,
        recover_stale_jobs_job,
        run_notification_digest_job,
        send_email_job,
        validate_appeal_attachment_job,
        generate_pdf_export_job,
        generate_tabular_export_job,
        deliver_webhook_job,
        run_auth_webhook_cleanup_job,
    ]  # arq expects heterogeneous fns
    cron_jobs: ClassVar[list[Any]] = [
        cron(run_storage_cleanup, minute=15),
        cron(run_trash_purge_job, hour=2, minute=30),
        cron(run_auth_webhook_cleanup_job, hour=3, minute=15),
        cron(recover_stale_jobs_job, minute={0, 5, 10, 15, 20, 25, 30, 35, 40, 45, 50, 55}),
        cron(run_notification_digest_job, hour=7, minute=0),
    ]  # arq CronJob list
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _worker_redis_settings()
    max_jobs = 10
    job_timeout = 60
    max_tries = 3
    health_check_interval = 10


# Backwards-compatible alias pointing to the analysis queue worker
WorkerSettings = AnalysisWorkerSettings
