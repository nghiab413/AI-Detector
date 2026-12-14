"""Health check HTTP route."""

from typing import Annotated

from fastapi import APIRouter, Depends

from app.controllers.deps import get_health_controller
from app.controllers.health_controller import HealthController
from app.core.policy import public_endpoint
from app.schemas.health import HealthResponse

router = APIRouter(tags=["health"])

HealthControllerDep = Annotated[HealthController, Depends(get_health_controller)]


@router.get("/health", response_model=HealthResponse)
@public_endpoint
async def health_check(controller: HealthControllerDep) -> HealthResponse:
    """Return service liveness status without leaking internal details."""
    return controller.check_health()
