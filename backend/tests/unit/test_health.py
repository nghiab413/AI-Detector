"""Unit and API tests for Phase 1/5 health endpoint and arq WorkerSettings."""

import httpx
import pytest
from httpx import ASGITransport

from app.main import app
from app.workers.main import AnalysisWorkerSettings, DefaultWorkerSettings, WorkerSettings


@pytest.mark.asyncio
async def test_health_happy_path() -> None:
    """GET /api/v1/health returns 200 with strict schema."""
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.get("/api/v1/health")

    assert response.status_code == 200
    payload = response.json()
    assert payload["status"] == "ok"
    assert isinstance(payload["version"], str)
    assert set(payload.keys()) == {"status", "version"}


@pytest.mark.asyncio
async def test_health_rejects_post_method() -> None:
    """Unsupported HTTP methods return 405."""
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        response = await client.post("/api/v1/health", json={"unexpected": True})

    assert response.status_code == 405


@pytest.mark.asyncio
async def test_unknown_api_route_returns_404_without_docs_exposure() -> None:
    """Unknown paths and disabled OpenAPI/Swagger endpoints return 404."""
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="http://test") as client:
        for path in ("/docs", "/redoc", "/openapi.json", "/api/v1/../../etc/passwd"):
            response = await client.get(path)
            assert response.status_code == 404


def test_arq_worker_settings_registers_validation_and_cleanup_jobs() -> None:
    """Analysis and default arq queues register validation, analysis, and storage cleanup jobs."""
    assert WorkerSettings is AnalysisWorkerSettings
    fn_names = [fn.__name__ for fn in AnalysisWorkerSettings.functions]
    assert "validate_and_extract_file" in fn_names
    assert "run_analysis_job" in fn_names
    assert AnalysisWorkerSettings.job_timeout > 0
    assert len(DefaultWorkerSettings.cron_jobs) >= 1
    assert DefaultWorkerSettings.job_timeout > 0
