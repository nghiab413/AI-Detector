"""FastAPI app factory with core config, logging, middleware, auth, and DB/Redis lifespan."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI
from redis.asyncio import Redis

from app.api.auth import account_router, auth_router
from app.api.files import files_router
from app.api.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, register_redacted_secrets
from app.core.middleware import register_middlewares
from app.core.rate_limit import AuthRateLimiter, create_redis_client
from app.core.security import PasswordService, TokenService
from app.db.session import dispose_db, init_db
from app.services.storage import StorageService


def create_app(
    settings: Settings | None = None,
    *,
    redis_client: Redis | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    register_redacted_secrets(cfg.secret_values())

    active_redis = redis_client or create_redis_client(cfg, db=1)
    owns_redis = redis_client is None

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(cfg)
        try:
            yield
        finally:
            await dispose_db()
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
    application.state.settings = cfg
    application.state.redis = active_redis
    application.state.password_service = PasswordService(cfg)
    application.state.token_service = TokenService(cfg)
    application.state.auth_rate_limiter = AuthRateLimiter(active_redis, cfg)
    application.state.storage_service = StorageService(cfg)

    register_exception_handlers(application)
    register_middlewares(application, cfg)
    application.include_router(health_router, prefix="/api/v1")
    application.include_router(auth_router, prefix="/api/v1")
    application.include_router(account_router, prefix="/api/v1")
    application.include_router(files_router, prefix="/api/v1")
    return application


def _default_app() -> FastAPI:
    """Build default ASGI app when running under Uvicorn."""
    return create_app()


app = _default_app()
