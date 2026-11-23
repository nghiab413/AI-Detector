"""arq worker entrypoint and WorkerSettings configuration."""

import uuid
from typing import Any, ClassVar

import structlog
from arq import cron
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import configure_logging, register_redacted_secrets
from app.db.session import create_engine_from_settings
from app.services.queue import build_arq_redis_settings
from app.services.storage import StorageService
from app.workers.tasks import process_file_validation, run_scheduled_cleanup

logger = structlog.get_logger(__name__)


async def validate_and_extract_file(
    ctx: dict[str, Any],  # arq context dict holds heterogeneous runtime dependencies
    file_id: str,
) -> str:
    """arq task wrapper that validates and extracts an uploaded file."""
    return await process_file_validation(
        file_id=uuid.UUID(file_id),
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
    )


async def run_storage_cleanup(
    ctx: dict[str, Any],  # arq context dict holds heterogeneous runtime dependencies
) -> dict[str, int]:
    """arq cron job removing stale pending uploads, TTL-expired files, and orphans."""
    return await run_scheduled_cleanup(
        session_factory=ctx["session_factory"],
        storage=ctx["storage"],
        settings=ctx["settings"],
    )


async def startup(ctx: dict[str, Any]) -> None:  # arq lifecycle hook signature
    """Initialize DB engine, StorageService, and redacted logging for the worker."""
    settings = get_settings()
    configure_logging(settings.log_level)
    register_redacted_secrets(settings.secret_values())
    engine = create_engine_from_settings(settings)
    ctx["settings"] = settings
    ctx["engine"] = engine
    ctx["session_factory"] = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    ctx["storage"] = StorageService(settings)
    logger.info("worker_started", role=settings.app_role)


async def shutdown(ctx: dict[str, Any]) -> None:  # arq lifecycle hook signature
    """Dispose worker DB engine cleanly."""
    engine: AsyncEngine | None = ctx.get("engine")
    if engine is not None:
        await engine.dispose()
    logger.info("worker_stopped")


def _worker_redis_settings() -> Any:  # arq expects RedisSettings class attribute
    settings: Settings = get_settings()
    return build_arq_redis_settings(settings, db=0)


class WorkerSettings:
    """arq worker configuration loaded by `arq app.workers.main.WorkerSettings`."""

    functions: ClassVar[list[Any]] = [validate_and_extract_file]  # arq expects heterogeneous fns
    cron_jobs: ClassVar[list[Any]] = [cron(run_storage_cleanup, minute=15)]  # arq CronJob list
    on_startup = startup
    on_shutdown = shutdown
    redis_settings = _worker_redis_settings()
    max_jobs = 4
    job_timeout = 60
    max_tries = 2
    health_check_interval = 10
