"""FastAPI application entrypoint (Phase 1 minimal scaffold)."""

from fastapi import FastAPI

from app.api.health import router as health_router


def create_app() -> FastAPI:
    """Create and configure the FastAPI application instance."""
    application = FastAPI(
        title="AIDetector API",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
    )
    application.include_router(health_router, prefix="/api/v1")
    return application


app = create_app()
