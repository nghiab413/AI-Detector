"""Health check response schema."""

from typing import Literal

from pydantic import BaseModel, ConfigDict


class HealthResponse(BaseModel):
    """Minimal service liveness payload for Phase 1."""

    model_config = ConfigDict(extra="forbid")

    status: Literal["ok"]
    version: str
