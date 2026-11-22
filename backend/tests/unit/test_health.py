"""Unit and API tests for Phase 1 health endpoint and worker scaffold."""

import asyncio
from pathlib import Path

import httpx
import pytest
from httpx import ASGITransport

from app.main import app
from app.workers.main import get_heartbeat_path, run_worker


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


def test_worker_heartbeat_path_respects_env(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker heartbeat path honors WORKER_HEARTBEAT_PATH override."""
    custom = "/tmp/custom-worker-check"  # noqa: S108
    monkeypatch.setenv("WORKER_HEARTBEAT_PATH", custom)
    assert get_heartbeat_path() == Path(custom)


def test_worker_heartbeat_path_default(monkeypatch: pytest.MonkeyPatch) -> None:
    """Worker heartbeat path falls back to system temp directory."""
    monkeypatch.delenv("WORKER_HEARTBEAT_PATH", raising=False)
    assert get_heartbeat_path().name == "worker-healthy"


@pytest.mark.asyncio
async def test_run_worker_writes_and_cleans_heartbeat(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    """Worker writes heartbeat marker while running and removes it on shutdown."""
    marker = tmp_path / "worker-healthy"
    monkeypatch.setenv("WORKER_HEARTBEAT_PATH", str(marker))
    stop_event = asyncio.Event()

    task = asyncio.create_task(run_worker(stop_event=stop_event, interval_seconds=0.02))
    await asyncio.sleep(0.05)
    assert marker.exists()
    assert marker.read_text(encoding="utf-8") == "ok"

    stop_event.set()
    await task
    assert not marker.exists()
