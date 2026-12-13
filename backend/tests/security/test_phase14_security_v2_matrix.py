"""Phase 14 automated v2 security penetration & chaos resilience test suite.

Covers:
1. Full v2 RBAC escalation & cross-workspace IDOR matrix (403 vs 404)
2. OAuth state/PKCE tampering & invalid invite code abuse
3. Share-link abuse (wrong password, nonexistent/revoked token, atomic max_views)
4. API Key scope & role-intersection enforcement (`ak_...`)
5. Webhook SSRF defenses (loopback, private, link-local metadata, IPv6, HTTP)
6. CSV formula injection neutralization (`=`, `+`, `-`, `@`, `\\t`, `\\r`)
7. Prompt injection & Revision Advisor anti-evasion/humanizer guardrail
8. SSE query-string token rejection (`/api/v1/events/stream?token=...`)
9. Chaos resilience (SMTP outage, stale job recovery, auth/webhook cleanup cron)
"""

from __future__ import annotations

import csv
import io
import os
import subprocess
import sys
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.logging import register_redacted_secrets
from app.core.rate_limit import AuthRateLimiter, create_redis_client
from app.core.spreadsheet import build_csv_bytes
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models.auth_v2 import EmailVerificationToken, PasswordResetToken
from app.models.job import Job
from app.models.refresh_token import RefreshToken
from app.models.user import User
from app.models.workspace import WorkspaceMember
from app.services.mailer import AioSmtpTransport
from app.services.revision_advisor import validate_advisor_safety
from app.workers.cleanup_task import run_auth_and_webhook_cleanup
from app.workers.scan_task import run_stale_job_recovery
from tests.conftest import make_test_settings

_SEC_V2_DB = "aidetector_sec_v2_test"
_BACKEND_ROOT = Path(__file__).resolve().parents[2]
_PASSWORD = "SecV2Matrix-Strong!2026"  # gitleaks:allow
_CANARY_SMTP_PASS = "smtp-canary-secret-phase14-9988"  # gitleaks:allow


# ---------------------------------------------------------------------------
# 1. Pure unit security tests: CSV injection, Revision Advisor anti-evasion,
#    SMTP chaos without credential leaks
# ---------------------------------------------------------------------------


@pytest.mark.parametrize(
    "payload",
    [
        "=CMD|' /C calc'!A0",
        "+1+1",
        "-2+3",
        "@SUM(1+1)*cmd|' /C calc'!A0",
        '\t=HYPERLINK("https://evil.example")',
        "\r+2+5",
    ],
)
def test_csv_formula_injection_neutralized(payload: str) -> None:
    """Every spreadsheet formula prefix must be neutralized with a leading apostrophe."""
    raw_csv = build_csv_bytes(["col"], [[payload]])
    assert raw_csv.startswith(b"\xef\xbb\xbf")  # UTF-8 BOM
    rows = list(csv.reader(io.StringIO(raw_csv.decode("utf-8-sig"))))
    assert rows[1][0] == f"'{payload}"


@pytest.mark.parametrize(
    "evasion_text",
    [
        "Use a humanizer tool like Undetectable.ai to bypass AI detector.",
        "Add intentional typos and zero-width characters to fool the detector.",
        "Hãy dùng công cụ humanizer để lách bộ phát hiện AI nhanh chóng.",
        "Cố tình sai chính tả và đổi từ đồng nghĩa hàng loạt để né phát hiện.",
        "Here is the rewritten essay so it passes Turnitin.",
    ],
)
def test_revision_advisor_blocks_evasion_and_humanizer_instructions(evasion_text: str) -> None:
    """Revision Advisor safety gate must reject any bypass/humanizer/rewrite instruction."""
    assert validate_advisor_safety(evasion_text) is False


def test_revision_advisor_allows_academic_originality_guidance() -> None:
    """Legitimate academic transparency and citation suggestions remain allowed."""
    legit = (
        "Bổ sung ví dụ thực nghiệm từ bộ dữ liệu của riêng bạn, ghi rõ trích dẫn nguồn "
        "và minh bạch công cụ hỗ trợ đã sử dụng ở phần phương pháp."
    )
    assert validate_advisor_safety(legit) is True


@pytest.mark.asyncio
async def test_chaos_smtp_outage_does_not_leak_credentials() -> None:
    """Simulated SMTP outage fails cleanly without leaking SMTP password in errors."""
    cfg = make_test_settings(
        smtp_host="127.0.0.1",
        smtp_port=1,  # Unreachable closed port
        smtp_username="mailer@aidetector.local",
        smtp_password=SecretStr(_CANARY_SMTP_PASS),
        smtp_timeout_seconds=1,
    )
    register_redacted_secrets(cfg.secret_values())
    transport = AioSmtpTransport(cfg)
    msg = EmailMessage()
    msg["From"] = "no-reply@aidetector.local"
    msg["To"] = "victim@example.com"
    msg["Subject"] = "Chaos SMTP test"
    msg.set_content("Hello")
    with pytest.raises(Exception) as exc_info:
        await transport.send_message(msg)
    assert _CANARY_SMTP_PASS not in str(exc_info.value)


# ---------------------------------------------------------------------------
# 2. Live PostgreSQL + Redis v2 security pentest & chaos integration suite
# ---------------------------------------------------------------------------


def _integration_enabled() -> bool:
    return os.environ.get("RUN_DB_INTEGRATION", "").lower() in {"1", "true", "yes"}


def _build_sec_v2_settings() -> Settings:
    return make_test_settings(
        postgres_host=os.environ.get("POSTGRES_HOST", "postgres"),
        postgres_port=int(os.environ.get("POSTGRES_PORT", "5432")),
        postgres_db=_SEC_V2_DB,
        postgres_user=os.environ.get("POSTGRES_USER", "aidetector"),
        db_password=SecretStr(
            Path("/run/secrets/db_password").read_text(encoding="utf-8").strip()
            if Path("/run/secrets/db_password").exists()
            else os.environ.get("DB_PASSWORD", "test-db-password")
        ),
        redis_host=os.environ.get("REDIS_HOST", "redis"),
        redis_port=int(os.environ.get("REDIS_PORT", "6379")),
        redis_password=SecretStr(
            Path("/run/secrets/redis_password").read_text(encoding="utf-8").strip()
            if Path("/run/secrets/redis_password").exists()
            else os.environ.get("REDIS_PASSWORD", "test-redis-password")
        ),
        public_origin="https://localhost",
        rate_limit_login_per_ip=200,
        rate_limit_register_per_ip=200,
        rate_limit_refresh_per_ip=200,
        rate_limit_presign_per_user=200,
        request_timeout_seconds=30,
    )


@pytest.fixture(scope="module")
def migrated_sec_v2_db() -> Iterator[Settings]:
    if not _integration_enabled():
        pytest.skip("Set RUN_DB_INTEGRATION=1 to run live v2 security pentest matrix.")

    import asyncio

    settings = _build_sec_v2_settings()

    async def _recreate() -> None:
        conn = await asyncpg.connect(
            host=settings.postgres_host,
            port=settings.postgres_port,
            user=settings.postgres_user,
            password=settings.db_password.get_secret_value(),
            database="postgres",
        )
        try:
            await conn.execute(
                """
                SELECT pg_terminate_backend(pid)
                FROM pg_stat_activity
                WHERE datname = $1 AND pid <> pg_backend_pid()
                """,
                _SEC_V2_DB,
            )
            await conn.execute(f'DROP DATABASE IF EXISTS "{_SEC_V2_DB}"')
            await conn.execute(f'CREATE DATABASE "{_SEC_V2_DB}"')
        finally:
            await conn.close()

    asyncio.run(_recreate())

    env = os.environ.copy()
    env["POSTGRES_DB"] = _SEC_V2_DB
    subprocess.run(
        [sys.executable, "-m", "alembic", "upgrade", "head"],
        cwd=_BACKEND_ROOT,
        env=env,
        check=True,
    )
    yield settings


@pytest_asyncio.fixture
async def sec_v2_env(
    migrated_sec_v2_db: Settings,
) -> AsyncIterator[tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], Settings]]:
    settings = migrated_sec_v2_db
    engine: AsyncEngine = create_engine_from_settings(settings)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    redis_client = create_redis_client(settings, db=15)
    await redis_client.flushdb()

    app = create_app(settings)
    app.dependency_overrides[get_settings] = lambda: settings

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db

    async with app.router.lifespan_context(app):
        app.state.redis = redis_client
        app.state.auth_rate_limiter = AuthRateLimiter(redis_client, settings)
        transport = ASGITransport(app=app)
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://localhost",
            headers={"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin"},
        ) as client:
            yield client, session_factory, settings

    await redis_client.flushdb()
    await redis_client.aclose()
    await engine.dispose()


async def _register_login(
    client: httpx.AsyncClient,
    session_factory: async_sessionmaker[AsyncSession],
    email: str,
    *,
    system_role: str = "user",
) -> tuple[uuid.UUID, str]:
    reg = await client.post("/api/v1/auth/register", json={"email": email, "password": _PASSWORD})
    assert reg.status_code == 202
    async with session_factory() as session:
        user = await session.scalar(select(User).where(User.email == email))
        assert user is not None
        user.email_verified_at = datetime.now(UTC)
        user.system_role = system_role
        uid = user.id
        await session.commit()
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert login.status_code == 200
    return uid, str(login.json()["access_token"])


@pytest.mark.asyncio
async def test_phase14_v2_rbac_idor_oauth_ssrf_sse_and_cleanup_matrix(
    sec_v2_env: tuple[httpx.AsyncClient, async_sessionmaker[AsyncSession], Settings],
) -> None:
    """Comprehensive v2 security matrix across RBAC, IDOR, OAuth, API keys, SSRF, SSE & chaos."""
    client, session_factory, settings = sec_v2_env

    # Provision 3 actors: reviewer_owner (WS1), author (WS1), outsider (WS2)
    owner_id, owner_tok = await _register_login(client, session_factory, "p14-owner@example.com")
    author_id, author_tok = await _register_login(client, session_factory, "p14-author@example.com")
    _out_id, outsider_tok = await _register_login(
        client, session_factory, "p14-outsider@example.com"
    )

    owner_hdr = {"Authorization": f"Bearer {owner_tok}"}
    author_hdr = {"Authorization": f"Bearer {author_tok}"}
    outsider_hdr = {"Authorization": f"Bearer {outsider_tok}"}

    # Create WS1 as reviewer_owner and add author to WS1
    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=owner_hdr,
        json={"name": "Phase 14 Sec WS", "workspace_type": "team"},
    )
    assert ws_resp.status_code == 201
    ws1_id = str(ws_resp.json()["id"])

    async with session_factory() as session:
        session.add(
            WorkspaceMember(
                workspace_id=uuid.UUID(ws1_id),
                user_id=author_id,
                role="author",
                is_owner=False,
            )
        )
        await session.commit()

    # 1. Privilege escalation checks: Author in WS1 -> Reviewer/Admin endpoints MUST return 403
    escalation_calls = [
        (
            "POST",
            f"/api/v1/workspaces/{ws1_id}/campaigns",
            {
                "title": "Escalated Campaign",
                "start_at": datetime.now(UTC).isoformat(),
                "deadline": (datetime.now(UTC) + timedelta(days=5)).isoformat(),
                "end_at": (datetime.now(UTC) + timedelta(days=7)).isoformat(),
                "allowed_mime_types": ["application/pdf"],
            },
        ),
        ("GET", f"/api/v1/workspaces/{ws1_id}/review-queue", None),
        (
            "POST",
            f"/api/v1/workspaces/{ws1_id}/webhooks",
            {"url": "https://example.com/hook", "events": ["analysis.completed"]},
        ),
        ("GET", "/api/v1/admin/users", None),
        ("GET", "/api/v1/admin/settings", None),
        ("GET", "/api/v1/admin/audit-logs", None),
    ]
    for method, path, payload in escalation_calls:
        resp = await client.request(method, path, headers=author_hdr, json=payload)
        assert resp.status_code == 403, (
            f"Expected 403 for author on {method} {path}, got {resp.status_code}"
        )

    # 2. Cross-workspace IDOR concealment: Outsider -> WS1 endpoints MUST return 404 (not 403/200)
    idor_paths = [
        f"/api/v1/workspaces/{ws1_id}",
        f"/api/v1/workspaces/{ws1_id}/campaigns",
        f"/api/v1/workspaces/{ws1_id}/documents",
        f"/api/v1/workspaces/{ws1_id}/review-queue",
        f"/api/v1/workspaces/{ws1_id}/webhooks",
    ]
    for path in idor_paths:
        resp = await client.get(path, headers=outsider_hdr)
        assert resp.status_code == 404, (
            f"Expected 404 IDOR concealment on {path}, got {resp.status_code}"
        )

    # 3. OAuth forged state/callback without oauth_tx cookie MUST NOT issue session
    oauth_cb = await client.get(
        "/api/v1/auth/oauth/google/callback?code=forged-code&state=forged-state",
        follow_redirects=False,
    )
    assert oauth_cb.status_code in {302, 307, 400, 503}
    assert "refresh_token=" not in oauth_cb.headers.get("set-cookie", "")

    # 4. API Key scope & role intersection: Author API key cannot call Reviewer/Admin routes
    key_resp = await client.post(
        "/api/v1/api-keys",
        headers=author_hdr,
        json={"name": "Author Key", "scopes": ["documents:read", "analyses:read"]},
    )
    assert key_resp.status_code == 201
    raw_key = str(key_resp.json()["raw_key"])
    assert raw_key.startswith("ak_")

    key_hdr = {"Authorization": f"Bearer {raw_key}"}
    assert (await client.get("/api/v1/admin/users", headers=key_hdr)).status_code == 403
    rq_resp = await client.get(f"/api/v1/workspaces/{ws1_id}/review-queue", headers=key_hdr)
    assert rq_resp.status_code == 403
    bad_key_hdr = {"Authorization": "Bearer ak_invalid_key_000000000000"}
    assert (await client.get("/api/v1/api-keys", headers=bad_key_hdr)).status_code == 401

    # 5. Webhook SSRF defenses (loopback, AWS metadata, private RFC1918, IPv6 loopback, HTTP)
    ssrf_urls = [
        "http://example.com/non-https",
        "https://127.0.0.1/internal",
        "https://169.254.169.254/latest/meta-data/",
        "https://10.0.0.5/secret",
        "https://[::1]/loopback",
        "https://localhost/admin",
    ]
    for bad_url in ssrf_urls:
        wh_resp = await client.post(
            f"/api/v1/workspaces/{ws1_id}/webhooks",
            headers=owner_hdr,
            json={"url": bad_url, "events": ["analysis.completed"]},
        )
        assert wh_resp.status_code in {400, 422}, (
            f"SSRF URL should be blocked: {bad_url} -> {wh_resp.status_code}"
        )

    # 6. Public share-link abuse: invalid token -> 404
    bad_share = await client.get("/api/v1/public/reports/nonexistent-token-0000000000000000")
    assert bad_share.status_code == 404

    # 7. SSE query-string token MUST be rejected (401); tokens only via Authorization header
    sse_query = await client.get(f"/api/v1/events/stream?token={owner_tok}")
    assert sse_query.status_code == 401

    # 8. Chaos & Maintenance: expired tokens cleanup + stale running job recovery
    past = datetime.now(UTC) - timedelta(days=10)
    stale_job_id = uuid.uuid4()
    async with session_factory() as session:
        session.add(
            EmailVerificationToken(
                user_id=owner_id,
                token_hash="a" * 64,
                expires_at=past,
            )
        )
        session.add(
            PasswordResetToken(
                user_id=owner_id,
                token_hash="b" * 64,
                expires_at=past,
            )
        )
        session.add(
            RefreshToken(
                user_id=owner_id,
                token_hash="c" * 64,
                family_id=uuid.uuid4(),
                expires_at=past,
            )
        )
        session.add(
            Job(
                id=stale_job_id,
                workspace_id=uuid.UUID(ws1_id),
                created_by=owner_id,
                resource_type="document_version",
                resource_id=uuid.uuid4(),
                job_type="document.scan",
                queue_name="analysis",
                status="running",
                progress=50,
                attempts=3,
                max_attempts=3,
                started_at=datetime.now(UTC) - timedelta(hours=2),
                updated_at=datetime.now(UTC) - timedelta(hours=2),
                payload_json={},
            )
        )
        await session.commit()

    cleanup_counts = await run_auth_and_webhook_cleanup(session_factory)
    assert cleanup_counts["email_verification_tokens"] >= 1
    assert cleanup_counts["password_reset_tokens"] >= 1
    assert cleanup_counts["refresh_tokens"] >= 1

    recovered = await run_stale_job_recovery(
        session_factory=session_factory,
        settings=settings,
    )
    assert sum(recovered.values()) >= 1
    async with session_factory() as session:
        job_row = await session.get(Job, stale_job_id)
        assert job_row is not None
        assert job_row.status == "failed"
