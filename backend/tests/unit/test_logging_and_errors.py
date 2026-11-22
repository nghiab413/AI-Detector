"""Unit tests for secret log redaction, unified error handlers, and core middleware."""

import asyncio
import json

import httpx
import pytest
import structlog
from fastapi import FastAPI
from httpx import ASGITransport
from pydantic import BaseModel, ConfigDict

from app.core.exceptions import AppError
from app.core.logging import REDACTED, configure_logging, register_redacted_secrets
from app.main import create_app
from tests.conftest import CANARY_DEEPSEEK_KEY, CANARY_JWT_SECRET, make_test_settings


class _DemoPayload(BaseModel):
    model_config = ConfigDict(extra="forbid")

    name: str


def _build_test_app(*, max_body_bytes: int = 2048, timeout_seconds: float = 0.25) -> FastAPI:
    settings = make_test_settings(
        max_request_body_bytes=max_body_bytes,
        request_timeout_seconds=timeout_seconds,
    )
    app = create_app(settings)

    @app.get("/api/v1/_test/boom")
    async def boom() -> dict[str, str]:
        raise RuntimeError(
            f"SQL failure SELECT * FROM users WHERE key={CANARY_DEEPSEEK_KEY} at /app/app/secret.py"
        )

    @app.get("/api/v1/_test/app-error")
    async def domain_error() -> dict[str, str]:
        raise AppError(status_code=403, code="QUOTA_EXCEEDED", message="Vượt hạn mức.")

    @app.post("/api/v1/_test/echo")
    async def echo(payload: _DemoPayload) -> dict[str, str]:
        return {"name": payload.name}

    @app.get("/api/v1/_test/slow")
    async def slow() -> dict[str, str]:
        await asyncio.sleep(1.0)
        return {"ok": "late"}

    return app


@pytest.mark.asyncio
async def test_unhandled_500_hides_stacktrace_sql_and_secrets() -> None:
    """Intentional 500 error returns unified JSON without stacktrace, SQL, path, or canary."""
    app = _build_test_app()
    transport = ASGITransport(app=app, raise_app_exceptions=False)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        response = await client.get("/api/v1/_test/boom")

    assert response.status_code == 500
    assert "X-Request-ID" in response.headers
    body = response.json()
    assert body["error"]["code"] == "INTERNAL_ERROR"
    assert body["error"]["request_id"] == response.headers["X-Request-ID"]

    raw_text = response.text
    for forbidden in ("Traceback", "RuntimeError", "SELECT *", "/app/", CANARY_DEEPSEEK_KEY):
        assert forbidden not in raw_text


@pytest.mark.asyncio
async def test_app_error_and_validation_error_use_unified_schema() -> None:
    """AppError and 422 validation errors conform to ErrorResponse."""
    app = _build_test_app()
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        err_resp = await client.get("/api/v1/_test/app-error")
        val_resp = await client.post(
            "/api/v1/_test/echo", json={"name": "ok", "extra_field": "nope"}
        )

    assert err_resp.status_code == 403
    assert err_resp.json()["error"]["code"] == "QUOTA_EXCEEDED"

    assert val_resp.status_code == 422
    val_body = val_resp.json()
    assert val_body["error"]["code"] == "VALIDATION_ERROR"
    assert any(d["field"] == "extra_field" for d in val_body["error"]["details"])


@pytest.mark.asyncio
async def test_body_size_limit_and_timeout_and_cors() -> None:
    """Middleware enforces body limit (413), timeout (504), request-id, and strict CORS."""
    app = _build_test_app(max_body_bytes=1024, timeout_seconds=0.15)
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        # Oversized body -> 413
        big_resp = await client.post(
            "/api/v1/_test/echo",
            content=json.dumps({"name": "x" * 2000}),
            headers={"Content-Type": "application/json"},
        )
        assert big_resp.status_code == 413
        assert big_resp.json()["error"]["code"] == "PAYLOAD_TOO_LARGE"

        # Timeout -> 504
        timeout_resp = await client.get("/api/v1/_test/slow")
        assert timeout_resp.status_code == 504
        assert timeout_resp.json()["error"]["code"] == "REQUEST_TIMEOUT"

        # Valid X-Request-ID preserved; unsafe X-Request-ID replaced
        good_id = await client.get("/api/v1/health", headers={"X-Request-ID": "req_valid_12345"})
        assert good_id.headers["X-Request-ID"] == "req_valid_12345"

        bad_id = await client.get("/api/v1/health", headers={"X-Request-ID": "bad\r\nid"})
        assert bad_id.headers["X-Request-ID"].startswith("req_")

        # Strict CORS allows configured origin and blocks evil origin
        allowed_cors = await client.get("/api/v1/health", headers={"Origin": "https://localhost"})
        assert allowed_cors.headers.get("access-control-allow-origin") == "https://localhost"

        blocked_cors = await client.get(
            "/api/v1/health", headers={"Origin": "https://evil.example"}
        )
        assert "access-control-allow-origin" not in blocked_cors.headers


def test_log_redaction_strips_canary_secrets(capsys: pytest.CaptureFixture[str]) -> None:
    """Structlog JSON output redacts sensitive keys, auth patterns, DSNs, and canary values."""
    configure_logging("INFO")
    register_redacted_secrets([CANARY_DEEPSEEK_KEY, CANARY_JWT_SECRET])
    log = structlog.get_logger("security_canary_test")

    log.info(
        "canary_check",
        authorization=f"Bearer {CANARY_JWT_SECRET}",
        cookie="refresh_token=super_secret_cookie_value",
        password="my_secret_password_1234",
        nested={"deepseek_api_key": CANARY_DEEPSEEK_KEY, "safe": "visible_value"},
        message=(
            f"Failed calling with {CANARY_DEEPSEEK_KEY} and "
            "postgresql+asyncpg://aidetector:db_secret_pass@postgres:5432/aidetector"
        ),
    )

    output = capsys.readouterr().out
    assert output.strip()
    for canary in (
        CANARY_DEEPSEEK_KEY,
        CANARY_JWT_SECRET,
        "super_secret_cookie_value",
        "my_secret_password_1234",
        "db_secret_pass",
    ):
        assert canary not in output

    parsed = json.loads(output.strip().splitlines()[-1])
    assert parsed["authorization"] == REDACTED
    assert parsed["cookie"] == REDACTED
    assert parsed["password"] == REDACTED
    assert parsed["nested"]["deepseek_api_key"] == REDACTED
    assert parsed["nested"]["safe"] == "visible_value"
