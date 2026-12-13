"""FastAPI app factory with core config, logging, middleware, auth, and DB/Redis lifespan."""

from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, register_redacted_secrets
from app.core.middleware import register_middlewares
from app.core.rate_limit import AuthRateLimiter, create_redis_client
from app.core.security import PasswordService, TokenService
from app.db.session import dispose_db, init_db
from app.routes.admin_analytics import router as admin_analytics_router
from app.routes.analyses import analyses_router, v2_analyses_router
from app.routes.auth import account_router, auth_router
from app.routes.campaigns import (
    calendar_router,
    campaign_schedule_router,
    workspace_campaigns_router,
)
from app.routes.chat import chat_router
from app.routes.documents import ws_docs_router
from app.routes.events import events_router
from app.routes.files import files_router
from app.routes.health import router as health_router
from app.routes.jobs import jobs_router, ws_scan_router
from app.routes.notifications import me_notifications_router, notifications_router
from app.routes.oauth import oauth_auth_router, oauth_me_router
from app.routes.profile import me_router
from app.routes.reviews import reviews_router
from app.routes.sharing_export import router as sharing_export_router
from app.routes.similarity import references_router, similarity_router
from app.routes.workspaces import invites_router, workspaces_router
from app.services.chat import ConcurrentStreamLimiter
from app.services.deepseek import (
    DeepSeekClient,
    HttpDeepSeekClient,
    RedisTokenBudgetTracker,
    TokenBudgetTracker,
)
from app.services.oauth_client import HttpOAuthProviderClient, OAuthProviderClient
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher, SseConnectionLimiter
from app.services.storage import StorageService


def create_app(
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
    job_queue: JobQueueService | None = None,
    deepseek_client: DeepSeekClient | None = None,
    budget_tracker: TokenBudgetTracker | None = None,
    oauth_client: OAuthProviderClient | None = None,
    db_session_factory: Callable[[], AbstractAsyncContextManager[AsyncSession]] | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    register_redacted_secrets(cfg.secret_values())

    active_redis = redis_client or create_redis_client(cfg, db=1)
    owns_redis = redis_client is None
    active_queue = (
        job_queue
        if job_queue is not None
        else (JobQueueService(cfg, db=0) if cfg.app_env != "test" else None)
    )
    owns_queue = job_queue is None and active_queue is not None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(cfg)
        try:
            yield
        finally:
            await dispose_db()
            if owns_queue and active_queue is not None:
                await active_queue.close()
            if owns_redis:
                await active_redis.aclose()

    application = FastAPI(
        title="AIDetector API",
        version=cfg.app_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    active_budget: TokenBudgetTracker = budget_tracker or RedisTokenBudgetTracker(
        active_redis, daily_limit=cfg.deepseek_daily_token_budget_per_user
    )
    active_deepseek: DeepSeekClient = deepseek_client or HttpDeepSeekClient.from_settings(
        cfg, budget_tracker=active_budget
    )
    application.state.settings = cfg
    application.state.redis = active_redis
    application.state.password_service = PasswordService(cfg)
    application.state.token_service = TokenService(cfg)
    application.state.auth_rate_limiter = AuthRateLimiter(active_redis, cfg)
    application.state.storage_service = StorageService(cfg)
    application.state.job_queue_service = active_queue
    application.state.deepseek_budget_tracker = active_budget
    application.state.deepseek_client = active_deepseek
    application.state.chat_stream_limiter = ConcurrentStreamLimiter(
        active_redis, max_concurrent=cfg.chat_max_concurrent_streams_per_user
    )
    application.state.realtime_publisher = RealtimePublisher(active_redis, cfg)
    application.state.sse_connection_limiter = SseConnectionLimiter(
        active_redis,
        max_concurrent=cfg.sse_max_concurrent_connections_per_user,
        slot_ttl_seconds=int(cfg.sse_max_duration_seconds) + 60,
    )
    application.state.db_session_factory = db_session_factory
    application.state.oauth_client = oauth_client or HttpOAuthProviderClient(cfg)

    register_exception_handlers(application)
    register_middlewares(application, cfg)
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(oauth_auth_router, prefix="/api/v1")
    application.include_router(account_router, prefix="/api/v1")
    application.include_router(me_router, prefix="/api/v1")
    application.include_router(oauth_me_router, prefix="/api/v1")
    application.include_router(files_router, prefix="/api/v1")
    application.include_router(analyses_router, prefix="/api/v1")
    application.include_router(v2_analyses_router, prefix="/api/v1")
    application.include_router(chat_router, prefix="/api/v1")
    application.include_router(workspaces_router, prefix="/api/v1")
    application.include_router(invites_router, prefix="/api/v1")
    application.include_router(workspace_campaigns_router, prefix="/api/v1")
    application.include_router(campaign_schedule_router, prefix="/api/v1")
    application.include_router(calendar_router, prefix="/api/v1")
    application.include_router(ws_docs_router, prefix="/api/v1")
    application.include_router(events_router, prefix="/api/v1")
    application.include_router(jobs_router, prefix="/api/v1")
    application.include_router(ws_scan_router, prefix="/api/v1")
    application.include_router(notifications_router, prefix="/api/v1")
    application.include_router(me_notifications_router, prefix="/api/v1")
    application.include_router(similarity_router, prefix="/api/v1")
    application.include_router(references_router, prefix="/api/v1")
    application.include_router(reviews_router, prefix="/api/v1")
    application.include_router(sharing_export_router, prefix="/api/v1")
    application.include_router(admin_analytics_router, prefix="/api/v1")
    return application


def _default_app() -> FastAPI:
    """Build default ASGI app when running under Uvicorn."""
    return create_app()


app = _default_app()
