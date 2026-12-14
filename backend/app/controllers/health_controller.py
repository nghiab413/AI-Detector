"""Health check controller."""

from app.core.config import Settings
from app.schemas.health import HealthResponse


class HealthController:
    """Returns service liveness metadata without exposing internal implementation details."""

    def __init__(self, *, settings: Settings | None) -> None:
        self._settings = settings

    def check_health(self) -> HealthResponse:
        """Return service status and configured application version."""
        version = self._settings.app_version if self._settings is not None else "0.1.0"
        return HealthResponse(status="ok", version=version)
