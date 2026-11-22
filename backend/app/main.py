"""FastAPI application factory with core config, logging, middleware, and DB lifespan."""

from collections.abc import AsyncIterator
from contextlib import asynccontextmanager

from fastapi import FastAPI

from app.api.health import router as health_router
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import configure_logging, register_redacted_secrets
from app.core.middleware import register_middlewares
from app.db.session import dispose_db, init_db


def create_app(settings: Settings | None = None) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    cfg = settings or get_settings()
    configure_logging(cfg.log_level)
    register_redacted_secrets(cfg.secret_values())

    @asynccontextmanager
    async def lifespan(_app: FastAPI) -> AsyncIterator[None]:
        init_db(cfg)
        try:
            yield
        finally:
            await dispose_db()

    application = FastAPI(
        title="AIDetector API",
        version=cfg.app_version,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        lifespan=lifespan,
    )
    application.state.settings = cfg

    register_exception_handlers(application)
    register_middlewares(application, cfg)
    application.include_router(health_router, prefix="/api/v1")
    return application


def _default_app() -> FastAPI:
    """Build default ASGI app when running under Uvicorn."""
    return create_app()


app = _default_app()
