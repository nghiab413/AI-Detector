"""Integration & security tests for Phase 13 Analytics, Audit, Dynamic Settings & Admin Users."""

from __future__ import annotations

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from decimal import Decimal
from pathlib import Path

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select, text
from sqlalchemy.exc import DBAPIError
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    Analysis,
    AuditLog,
    Campaign,
    Document,
    DocumentVersion,
    Job,
    SimilarityResult,
    User,
    Workspace,
    WorkspaceMember,
)
from app.services.deepseek import FakeDeepSeekClient
from tests.integration.test_phase8_jobs_sse_notifications import _RecordingJobQueue

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE13_TEST_DB = "aidetector_phase13_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase13StrongPass!2026#VN"

P13Env = tuple[
    httpx.AsyncClient,
    async_sessionmaker[AsyncSession],
    Settings,
]


def _run_alembic_phase13(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE13_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase13_db(*, create: bool) -> None:
    settings = get_settings()
    conn = await asyncpg.connect(
        host=settings.postgres_host,
        port=settings.postgres_port,
        user=settings.postgres_user,
        password=settings.db_password.get_secret_value(),
        database="postgres",
    )
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            PHASE13_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE13_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE13_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase13_db() -> Iterator[str]:
    """Verify reversible `0014_phase13 <-> 0013_phase12` migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 13 tests")

    asyncio.run(_manage_phase13_db(create=True))
    _run_alembic_phase13("upgrade", "head")
    _run_alembic_phase13("downgrade", "0013_phase12_sharing_export_api")
    _run_alembic_phase13("upgrade", "head")
    yield PHASE13_TEST_DB
    asyncio.run(_manage_phase13_db(create=False))


@pytest_asyncio.fixture
async def p13_env(phase13_db: str) -> AsyncIterator[P13Env]:
    """Provide ASGI client, real Postgres session factory & isolated Redis DB."""
    settings = get_settings().model_copy(
        update={
            "postgres_db": phase13_db,
            "public_origin": "https://localhost",
            "nginx_max_body_mb": 50,
        }
    )
    engine: AsyncEngine = create_engine_from_settings(settings)
    session_factory = async_sessionmaker(
        bind=engine, class_=AsyncSession, expire_on_commit=False, autoflush=False
    )
    redis_client = create_redis_client(settings, db=13)
    await redis_client.flushdb()
    queue = _RecordingJobQueue()

    app = create_app(
        settings=settings,
        redis_client=redis_client,
        deepseek_client=FakeDeepSeekClient(),
        job_queue=queue,  # type: ignore[arg-type]
        db_session_factory=session_factory,
    )

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with session_factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        yield client, session_factory, settings

    await redis_client.flushdb()
    await redis_client.aclose()
    await engine.dispose()


async def _seed_user_and_login(
    client: httpx.AsyncClient,
    sf: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    email: str,
    display_name: str,
    system_role: str = "user",
) -> tuple[uuid.UUID, str]:
    pw_hash = PasswordService(settings).hash_password(STRONG_PW)
    uid = uuid.uuid4()
    async with sf() as session:
        session.add(
            User(
                id=uid,
                email=email,
                display_name=display_name,
                password_hash=pw_hash,
                system_role=system_role,
                is_active=True,
                email_verified_at=datetime.now(UTC),
            )
        )
        await session.commit()
    resp = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert resp.status_code == 200, resp.text
    return uid, str(resp.json()["access_token"])


@pytest.mark.asyncio
async def test_analytics_scopes_accuracy_empty_range_and_timezone(p13_env: P13Env) -> None:
    client, sf, settings = p13_env
    admin_id, admin_tok = await _seed_user_and_login(
        client,
        sf,
        settings,
        email="admin13a@example.com",
        display_name="Sys Admin",
        system_role="admin",
    )
    rev_id, rev_tok = await _seed_user_and_login(
        client, sf, settings, email="rev13a@example.com", display_name="Reviewer A"
    )
    auth_id, auth_tok = await _seed_user_and_login(
        client, sf, settings, email="auth13a@example.com", display_name="Author A"
    )

    ws_id = uuid.uuid4()
    camp_id = uuid.uuid4()
    now = datetime.now(UTC)
    async with sf() as session:
        session.add(
            Workspace(id=ws_id, name="Analytics WS", slug=f"ws-{ws_id.hex[:8]}", created_by=rev_id)
        )
        await session.flush()
        session.add_all(
            [
                WorkspaceMember(workspace_id=ws_id, user_id=rev_id, role="reviewer", is_owner=True),
                WorkspaceMember(workspace_id=ws_id, user_id=auth_id, role="author", is_owner=False),
            ]
        )
        session.add(
            Campaign(
                id=camp_id,
                workspace_id=ws_id,
                title="Đợt 1",
                status="open",
                start_at=now - timedelta(days=1),
                deadline=now + timedelta(days=7),
                end_at=now + timedelta(days=10),
                allowed_mime_types=["application/pdf"],
                ai_flag_threshold=70,
                created_by=rev_id,
            )
        )
        await session.flush()

        # Seed 3 documents: Clean (15%), Suspicious (50%), Flagged (85%)
        for idx, (ai_score, status_str, size_b) in enumerate(
            [
                (Decimal("15.00"), "approved", 1000),
                (Decimal("50.00"), "submitted", 2000),
                (Decimal("85.00"), "flagged", 3000),
            ]
        ):
            doc_id = uuid.uuid4()
            ver_id = uuid.uuid4()
            session.add(
                Document(
                    id=doc_id,
                    workspace_id=ws_id,
                    campaign_id=camp_id,
                    owner_id=auth_id,
                    title=f"Doc {idx}",
                    submission_status=status_str,
                    is_late=(idx == 2),
                )
            )
            await session.flush()
            session.add(
                DocumentVersion(
                    id=ver_id,
                    document_id=doc_id,
                    version_no=1,
                    object_key=f"workspaces/{ws_id}/docs/{doc_id}/v1.pdf",
                    original_filename=f"doc{idx}.pdf",
                    mime_type="application/pdf",
                    media_kind="document",
                    size_bytes=size_b,
                    sha256=f"{idx}" * 64,
                    upload_status="validated",
                    created_by=auth_id,
                )
            )
            await session.flush()
            doc_obj = await session.get(Document, doc_id)
            assert doc_obj is not None
            doc_obj.current_version_id = ver_id
            session.add(
                Analysis(
                    owner_id=auth_id,
                    workspace_id=ws_id,
                    document_version_id=ver_id,
                    run_no=1,
                    algorithm_version="2.0",
                    status="done",
                    progress=100,
                    ai_probability=ai_score,
                    confidence=Decimal("90.00"),
                    completed_at=now,
                )
            )
            session.add(
                SimilarityResult(
                    document_version_id=ver_id,
                    workspace_id=ws_id,
                    status="completed",
                    similarity_score=Decimal("12.00"),
                    effective_similarity_score=Decimal("12.00"),
                    completed_at=now,
                )
            )
        session.add(
            Job(
                workspace_id=ws_id,
                created_by=admin_id,
                job_type="scan",
                queue_name="analysis",
                resource_type="document_version",
                status="completed",
                progress=100,
                started_at=now - timedelta(seconds=5),
                finished_at=now,
            )
        )
        await session.commit()

    # Reviewer workspace analytics matches exact seeded counts
    ws_resp = await client.get(
        f"/api/v1/analytics/workspace/{ws_id}?tz=Asia/Ho_Chi_Minh",
        headers={"Authorization": f"Bearer {rev_tok}"},
    )
    assert ws_resp.status_code == 200, ws_resp.text
    ws_data = ws_resp.json()
    assert ws_data["total_documents"] == 3
    assert ws_data["storage_bytes"] == 6000
    assert ws_data["ai_classification"]["clean"] == 1
    assert ws_data["ai_classification"]["suspicious"] == 1
    assert ws_data["ai_classification"]["flagged"] == 1
    assert ws_data["avg_ai_probability"] == pytest.approx(50.0, abs=0.1)
    assert ws_data["avg_similarity_score"] == pytest.approx(12.0, abs=0.1)

    # Author cannot call workspace/admin analytics (403), but can call /analytics/me
    assert (
        await client.get(
            f"/api/v1/analytics/workspace/{ws_id}",
            headers={"Authorization": f"Bearer {auth_tok}"},
        )
    ).status_code == 403
    assert (
        await client.get(
            "/api/v1/admin/analytics/overview",
            headers={"Authorization": f"Bearer {auth_tok}"},
        )
    ).status_code == 403
    me_resp = await client.get(
        "/api/v1/analytics/me?date_from=2025-01-01&date_to=2025-01-05",
        headers={"Authorization": f"Bearer {auth_tok}"},
    )
    assert me_resp.status_code == 200
    assert me_resp.json()["total_documents"] == 0
    assert len(me_resp.json()["daily_series"]) == 5

    # Admin global overview returns system stats & both queues
    adm_resp = await client.get(
        "/api/v1/admin/analytics/overview",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert adm_resp.status_code == 200, adm_resp.text
    assert adm_resp.json()["total_documents"] >= 3
    assert {q["queue_name"] for q in adm_resp.json()["queues"]} == {"analysis", "default"}


@pytest.mark.asyncio
async def test_audit_immutability_trigger_hash_chain_and_admin_read_audit(p13_env: P13Env) -> None:
    client, sf, settings = p13_env
    _admin_id, admin_tok = await _seed_user_and_login(
        client,
        sf,
        settings,
        email="admin13b@example.com",
        display_name="Sys Admin B",
        system_role="admin",
    )
    rev_id, rev_tok = await _seed_user_and_login(
        client, sf, settings, email="rev13b@example.com", display_name="Rev B"
    )
    ws_id = uuid.uuid4()
    async with sf() as session:
        session.add(
            Workspace(id=ws_id, name="Audit WS", slug=f"ws-{ws_id.hex[:8]}", created_by=rev_id)
        )
        await session.flush()
        session.add(
            WorkspaceMember(workspace_id=ws_id, user_id=rev_id, role="reviewer", is_owner=True)
        )
        await session.commit()

    # Admin reads workspace documents -> triggers automatic `admin.submission_content_read` audit
    docs_resp = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert docs_resp.status_code == 200

    # Verify audit log entry exists & hash-chain is valid
    logs_resp = await client.get(
        "/api/v1/admin/audit-logs?event_type=admin.read_submission_content",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert logs_resp.status_code == 200
    assert logs_resp.json()["total"] >= 1

    chain_resp = await client.get(
        "/api/v1/admin/audit-logs/verify-chain",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert chain_resp.status_code == 200
    assert chain_resp.json()["valid"] is True
    assert chain_resp.json()["checked_count"] >= 1

    # CSV export returns UTF-8 BOM
    csv_resp = await client.get(
        "/api/v1/admin/audit-logs/export",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert csv_resp.status_code == 200
    assert csv_resp.content.startswith(b"\xef\xbb\xbf")

    # Reviewer cannot access global admin audit logs (403)
    assert (
        await client.get(
            "/api/v1/admin/audit-logs",
            headers={"Authorization": f"Bearer {rev_tok}"},
        )
    ).status_code == 403

    # PostgreSQL immutability trigger MUST block direct UPDATE and DELETE on audit_logs
    async with sf() as session:
        first_log = (await session.execute(select(AuditLog).limit(1))).scalar_one()
        target_log_id = first_log.id
        with pytest.raises(DBAPIError):
            await session.execute(
                text("UPDATE audit_logs SET outcome = 'failure' WHERE id = :id"),
                {"id": target_log_id},
            )
        await session.rollback()

        with pytest.raises(DBAPIError):
            await session.execute(
                text("DELETE FROM audit_logs WHERE id = :id"),
                {"id": target_log_id},
            )
        await session.rollback()


@pytest.mark.asyncio
async def test_dynamic_settings_live_enforcement_and_admin_user_management(p13_env: P13Env) -> None:
    client, sf, settings = p13_env
    admin_id, admin_tok = await _seed_user_and_login(
        client,
        sf,
        settings,
        email="admin13c@example.com",
        display_name="Sys Admin C",
        system_role="admin",
    )
    user_id, user_tok = await _seed_user_and_login(
        client, sf, settings, email="user13c@example.com", display_name="Regular User"
    )

    # Non-admin cannot read/update settings (403)
    assert (
        await client.get("/api/v1/admin/settings", headers={"Authorization": f"Bearer {user_tok}"})
    ).status_code == 403

    # Exceeding Nginx ceiling -> 422 SETTING_EXCEEDS_INFRA_LIMIT
    ceil_resp = await client.patch(
        "/api/v1/admin/settings/max_upload_size_mb",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"value": 99},
    )
    assert ceil_resp.status_code == 422
    assert ceil_resp.json()["error"]["code"] == "SETTING_EXCEEDS_INFRA_LIMIT"

    # Disable registration dynamically -> immediate 403 on POST /auth/register
    reg_off = await client.patch(
        "/api/v1/admin/settings/registration_enabled",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"value": False},
    )
    assert reg_off.status_code == 200
    assert reg_off.json()["value"] is False

    blocked_reg = await client.post(
        "/api/v1/auth/register",
        json={"email": "newbie13@example.com", "password": STRONG_PW, "display_name": "Newbie"},
    )
    assert blocked_reg.status_code == 403

    # Re-enable registration
    assert (
        await client.patch(
            "/api/v1/admin/settings/registration_enabled",
            headers={"Authorization": f"Bearer {admin_tok}"},
            json={"value": True},
        )
    ).status_code == 200

    # Create a personal API key for Regular User, then Admin locks Regular User -> key revoked!
    key_resp = await client.post(
        "/api/v1/api-keys",
        headers={"Authorization": f"Bearer {user_tok}"},
        json={"name": "User Key", "scopes": ["documents:read"]},
    )
    assert key_resp.status_code == 201
    raw_key = key_resp.json()["raw_key"]

    # Admin cannot self-lock (409 LAST_ADMIN_PROTECTED)
    self_lock = await client.patch(
        f"/api/v1/admin/users/{admin_id}/status",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"is_active": False, "reason": "self test"},
    )
    assert self_lock.status_code == 409
    assert self_lock.json()["error"]["code"] == "LAST_ADMIN_PROTECTED"

    # Admin locks Regular User -> succeeds & revokes API key immediately
    lock_resp = await client.patch(
        f"/api/v1/admin/users/{user_id}/status",
        headers={"Authorization": f"Bearer {admin_tok}"},
        json={"is_active": False, "reason": "policy violation"},
    )
    assert lock_resp.status_code == 200
    assert lock_resp.json()["is_active"] is False

    # Regular User's API key is now rejected with 401
    revoked_call = await client.get(
        "/api/v1/workspaces",
        headers={"Authorization": f"Bearer {raw_key}"},
    )
    assert revoked_call.status_code == 401

    # Admin inspects user activity & unlocks user
    act_resp = await client.get(
        f"/api/v1/admin/users/{user_id}/activity",
        headers={"Authorization": f"Bearer {admin_tok}"},
    )
    assert act_resp.status_code == 200
    assert act_resp.json()["active_api_keys_count"] == 0
    assert len(act_resp.json()["recent_logins"]) >= 1
