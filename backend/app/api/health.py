"""Health check API router."""

from fastapi import APIRouter, Request

from app.core.config import Settings
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check(request: Request) -> HealthResponse:
    """Return service liveness status without leaking internal details."""
    settings: Settings | None = getattr(request.app.state, "settings", None)
    version = settings.app_version if settings is not None else "0.1.0"
    return HealthResponse(status="ok", version=version)
