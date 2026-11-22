"""Health check API router."""

import os

from fastapi import APIRouter

from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])


@router.get("/health", response_model=HealthResponse)
async def health_check() -> HealthResponse:
    """Return service liveness status without leaking internal details."""
    version = os.getenv("APP_VERSION", "0.1.0")
    return HealthResponse(status="ok", version=version)
