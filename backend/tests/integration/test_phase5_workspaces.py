"""Integration tests for Phase 5 Workspaces, Members, Sole-Owner Guards, Invites & Cover."""

import asyncio
import io
import os
import re
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast
from urllib.parse import unquote, urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from PIL import Image
from PIL.TiffImagePlugin import IFDRational
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService, hash_opaque_token
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import AuditLog, User, WorkspaceInvite, WorkspaceMember
from app.services.queue import JobQueueService, QueueName
from app.services.storage import StorageService
from app.workers.avatar_task import process_workspace_cover_image

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE5_TEST_DB = "aidetector_phase5_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")
STRONG_PW = "Phase5StrongPass!2026#VN"


@dataclass
class RecordedJob:
    """In-memory record of enqueued arq background task calls."""

    job_type: str
    args: tuple[object, ...]
    queue: str


@dataclass
class _RecordingJobQueue:
    """Test double implementing JobQueueService without network/arq pool overhead."""

    jobs: list[RecordedJob] = field(default_factory=list)

    async def enqueue(
        self,
        job_type: str,
        *args: object,
        queue: QueueName = "default",
        job_id: str | None = None,
    ) -> str | None:
        del job_id
        self.jobs.append(RecordedJob(job_type=job_type, args=args, queue=queue))
        return f"fake-{len(self.jobs)}"

    async def enqueue_email(
        self,
        *,
        to_email: str,
        subject: str,
        template_name: str,
        context: dict[str, object],
        text_fallback: str | None = None,
        locale: str | None = None,
    ) -> str | None:
        return await self.enqueue(
            "send_email_job",
            to_email,
            subject,
            template_name,
            context,
            text_fallback,
            locale,
            queue="default",
        )

    async def enqueue_workspace_cover_processing(
        self,
        *,
        workspace_id: str,
        actor_user_id: str,
        raw_object_key: str,
    ) -> str | None:
        return await self.enqueue(
            "process_workspace_cover_job",
            workspace_id,
            actor_user_id,
            raw_object_key,
            queue="analysis",
        )

    async def close(self) -> None:
        return None


def _run_alembic_phase5(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE5_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase5_db(*, create: bool) -> None:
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
            PHASE5_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE5_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE5_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase5_db() -> Iterator[str]:
    """Provision isolated Postgres DB and verify reversible migration 0006 <-> 0005."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 5 tests")

    asyncio.run(_manage_phase5_db(create=True))
    _run_alembic_phase5("upgrade", "head")
    _run_alembic_phase5("downgrade", "0005_phase4_oauth")
    _run_alembic_phase5("upgrade", "head")
    try:
        yield PHASE5_TEST_DB
    finally:
        asyncio.run(_manage_phase5_db(create=False))


def _phase5_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE5_TEST_DB,
        "postgres_user": base.postgres_user,
        "db_password": base.db_password,
        "redis_host": base.redis_host,
        "redis_port": base.redis_port,
        "redis_password": base.redis_password,
        "jwt_secret": base.jwt_secret,
        "rustfs_internal_endpoint": base.rustfs_internal_endpoint,
        "rustfs_public_endpoint": "https://localhost/storage",
        "rustfs_bucket": base.rustfs_bucket,
        "rustfs_app_access_key": base.rustfs_app_access_key,
        "rustfs_app_secret_key": base.rustfs_app_secret_key,
        "deepseek_api_key": base.deepseek_api_key,
        "argon2_time_cost": 1,
        "argon2_memory_cost": 8192,
        "argon2_parallelism": 1,
        "auth_login_ip_limit": 400,
        "workspace_invite_accept_limit": 10,
        "workspace_invite_accept_window_seconds": 900,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    pub = urlsplit(public_url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    return target, pub.netloc


def _cover_jpeg_with_gps() -> bytes:
    img = Image.new("RGB", (1800, 900), color=(24, 108, 192))
    exif = img.getexif()
    exif[271] = "Phase5PhoneMaker"
    exif[305] = "CoverGPS Secret App"
    exif[0x8825] = {1: "N", 2: (IFDRational(10, 1), IFDRational(45, 1), IFDRational(0, 1))}
    buf = io.BytesIO()
    img.save(buf, format="JPEG", exif=exif.tobytes(), quality=88)
    return buf.getvalue()


@pytest_asyncio.fixture
async def phase5_env(
    phase5_db: str,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ]
]:
    """Provide AsyncClient, real Postgres/Redis/RustFS, and recorded background jobs."""
    settings = _phase5_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase5_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=7)
    await redis.flushdb()

    fake_queue = _RecordingJobQueue()
    app = create_app(
        settings,
        redis_client=redis,
        job_queue=cast(JobQueueService, fake_queue),
        db_session_factory=factory,
    )

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    storage: StorageService = app.state.storage_service
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, storage, factory, settings, fake_queue
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


async def _provision_user_headers(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    prefix: str,
    verified: bool = True,
    client_ip: str = "198.51.100.10",
) -> tuple[uuid.UUID, str, dict[str, str]]:
    """Insert user in real DB and sign in through HTTP login for valid Bearer headers."""
    pw = PasswordService(settings)
    email = f"{prefix}_{uuid.uuid4().hex[:8]}@example.com"
    uid = uuid.uuid4()
    async with factory() as session:
        session.add(
            User(
                id=uid,
                email=email,
                password_hash=pw.hash_password(STRONG_PW),
                display_name=prefix.title(),
                role="user",
                system_role="user",
                status="active",
                is_active=True,
                email_verified_at=datetime.now(UTC) if verified else None,
            )
        )
        await session.commit()

    login = await client.post(
        "/api/v1/auth/login",
        headers={"X-Forwarded-For": client_ip},
        json={"email": email, "password": STRONG_PW},
    )
    assert login.status_code == 200
    token = str(login.json()["access_token"])
    return uid, email, {"Authorization": f"Bearer {token}", "X-Forwarded-For": client_ip}


def _extract_invite_token(job: RecordedJob) -> str:
    context = job.args[3]
    assert isinstance(context, dict)
    action_url = str(context["action_url"])
    match = re.search(r"[?&]token=([^&]+)", action_url)
    assert match is not None, f"Missing invite token in {action_url}"
    return unquote(match.group(1))


@pytest.mark.asyncio
async def test_phase5_workspace_crud_rbac_matrix_and_sole_owner_guards(
    phase5_env: tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify verified-email requirement, 6-role RBAC/IDOR matrix, and sole-owner protections."""
    client, _storage, factory, settings, _queue = phase5_env

    # 1. Unverified user cannot create workspace -> 403 EMAIL_VERIFICATION_REQUIRED
    uid_unv, _, hdr_unv = await _provision_user_headers(
        client, factory, settings, prefix="unverified", verified=False, client_ip="198.51.100.11"
    )
    deny_unv = await client.post(
        "/api/v1/workspaces",
        headers=hdr_unv,
        json={"name": "Chưa xác minh", "workspace_type": "class"},
    )
    assert deny_unv.status_code == 403
    assert deny_unv.json()["error"]["code"] == "EMAIL_VERIFICATION_REQUIRED"

    # Mark verified -> create works + Vietnamese slug folding + duplicate auto-suffix & conflict
    async with factory() as session:
        user_row = await session.get(User, uid_unv)
        assert user_row is not None
        user_row.email_verified_at = datetime.now(UTC)
        await session.commit()

    ws_create = await client.post(
        "/api/v1/workspaces",
        headers=hdr_unv,
        json={
            "name": "Lớp An toàn Thông tin 2026",
            "workspace_type": "class",
            "timezone": "Asia/Ho_Chi_Minh",
            "description": "Đợt kiểm duyệt đồ án",
        },
    )
    assert ws_create.status_code == 201
    ws = ws_create.json()
    ws_id = ws["id"]
    assert ws["slug"] == "lop-an-toan-thong-tin-2026"
    assert ws["my_role"] == "reviewer"
    assert ws["my_is_owner"] is True
    assert ws["member_count"] == 1

    dup_auto = await client.post(
        "/api/v1/workspaces",
        headers=hdr_unv,
        json={"name": "Lớp An toàn Thông tin 2026", "workspace_type": "team"},
    )
    assert dup_auto.status_code == 201
    assert dup_auto.json()["slug"] != ws["slug"]
    assert dup_auto.json()["slug"].startswith("lop-an-toan-thong-tin-2026-")

    explicit_conflict = await client.post(
        "/api/v1/workspaces",
        headers=hdr_unv,
        json={"name": "Khác tên", "slug": "lop-an-toan-thong-tin-2026"},
    )
    assert explicit_conflict.status_code == 409
    assert explicit_conflict.json()["error"]["code"] == "WORKSPACE_SLUG_CONFLICT"

    # 2. Provision reviewer, author, member, guest, outsider and verify 6-role RBAC/IDOR matrix
    uid_rev, _, hdr_rev = await _provision_user_headers(
        client, factory, settings, prefix="reviewer", client_ip="198.51.100.12"
    )
    uid_auth, _, hdr_auth = await _provision_user_headers(
        client, factory, settings, prefix="author", client_ip="198.51.100.13"
    )
    uid_mem, _, hdr_mem = await _provision_user_headers(
        client, factory, settings, prefix="member", client_ip="198.51.100.14"
    )
    uid_guest, _, hdr_guest = await _provision_user_headers(
        client, factory, settings, prefix="guest", client_ip="198.51.100.15"
    )
    _, _, hdr_out = await _provision_user_headers(
        client, factory, settings, prefix="outsider", client_ip="198.51.100.16"
    )

    async with factory() as session:
        ws_uuid = uuid.UUID(ws_id)
        for uid_val, role_val in (
            (uid_rev, "reviewer"),
            (uid_auth, "author"),
            (uid_mem, "member"),
            (uid_guest, "guest"),
        ):
            session.add(
                WorkspaceMember(
                    workspace_id=ws_uuid,
                    user_id=uid_val,
                    role=role_val,
                    is_owner=False,
                )
            )
        await session.commit()

    # Outsider -> 404 everywhere, no workspace name leakage
    for method, path, payload in (
        ("GET", f"/api/v1/workspaces/{ws_id}", None),
        ("PATCH", f"/api/v1/workspaces/{ws_id}", {"name": "Hijacked"}),
        ("DELETE", f"/api/v1/workspaces/{ws_id}", None),
        ("GET", f"/api/v1/workspaces/{ws_id}/members", None),
        ("GET", f"/api/v1/workspaces/{ws_id}/invites", None),
        (
            "POST",
            f"/api/v1/workspaces/{ws_id}/transfer-ownership",
            {"target_user_id": str(uid_rev)},
        ),
    ):
        resp = await client.request(method, path, headers=hdr_out, json=payload)
        assert resp.status_code == 404, (
            f"Expected 404 for outsider on {method} {path}, got {resp.status_code}"
        )
        assert "An toàn Thông tin" not in resp.text

    # Author/Member read workspace & members; Guest reads workspace (403 on /members);
    # all blocked 403 on write/invite/manage/delete/transfer
    for low_hdr, expected_mem_status in ((hdr_auth, 200), (hdr_mem, 200), (hdr_guest, 403)):
        r_ws = await client.get(f"/api/v1/workspaces/{ws_id}", headers=low_hdr)
        assert r_ws.status_code == 200
        r_mem = await client.get(f"/api/v1/workspaces/{ws_id}/members", headers=low_hdr)
        assert r_mem.status_code == expected_mem_status
        r_patch = await client.patch(
            f"/api/v1/workspaces/{ws_id}", headers=low_hdr, json={"name": "Nope"}
        )
        assert r_patch.status_code == 403
        r_invs = await client.get(f"/api/v1/workspaces/{ws_id}/invites", headers=low_hdr)
        assert r_invs.status_code == 403
        assert (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/invites",
                headers=low_hdr,
                json={"invite_type": "code", "role": "member", "max_uses": 5},
            )
        ).status_code == 403
        r_del = await client.delete(f"/api/v1/workspaces/{ws_id}", headers=low_hdr)
        assert r_del.status_code == 403
        assert (
            await client.post(
                f"/api/v1/workspaces/{ws_id}/transfer-ownership",
                headers=low_hdr,
                json={"target_user_id": str(uid_rev)},
            )
        ).status_code == 403

    # Non-owner Reviewer can update & manage author/guest, but not owner/delete/transfer
    upd_rev = await client.patch(
        f"/api/v1/workspaces/{ws_id}",
        headers=hdr_rev,
        json={"default_ai_flag_threshold": 65, "allow_cross_workspace_matching": True},
    )
    assert upd_rev.status_code == 200
    assert upd_rev.json()["default_ai_flag_threshold"] == 65
    assert upd_rev.json()["allow_cross_workspace_matching"] is True

    assert (await client.delete(f"/api/v1/workspaces/{ws_id}", headers=hdr_rev)).status_code == 403
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_id}/members/{uid_unv}",
            headers=hdr_rev,
            json={"role": "member"},
        )
    ).status_code == 403
    r_del_owner = await client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{uid_unv}", headers=hdr_rev
    )
    assert r_del_owner.status_code == 403
    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_id}/transfer-ownership",
            headers=hdr_rev,
            json={"target_user_id": str(uid_rev)},
        )
    ).status_code == 403

    # Reviewer promotes author -> member and removes guest
    prom = await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{uid_auth}",
        headers=hdr_rev,
        json={"role": "member"},
    )
    assert prom.status_code == 200
    assert prom.json()["role"] == "member"
    r_del_guest = await client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{uid_guest}", headers=hdr_rev
    )
    assert r_del_guest.status_code == 204

    # 3. Sole-Owner Lock: cannot self-demote, remove self, or leave while sole owner
    demote_sole = await client.patch(
        f"/api/v1/workspaces/{ws_id}/members/{uid_unv}",
        headers=hdr_unv,
        json={"role": "author"},
    )
    assert demote_sole.status_code == 409
    assert demote_sole.json()["error"]["code"] == "LAST_OWNER_CANNOT_LEAVE"

    remove_sole = await client.delete(
        f"/api/v1/workspaces/{ws_id}/members/{uid_unv}", headers=hdr_unv
    )
    assert remove_sole.status_code == 409
    assert remove_sole.json()["error"]["code"] == "LAST_OWNER_CANNOT_LEAVE"

    leave_sole = await client.post(f"/api/v1/workspaces/{ws_id}/leave", headers=hdr_unv)
    assert leave_sole.status_code == 409
    assert leave_sole.json()["error"]["code"] == "LAST_OWNER_CANNOT_LEAVE"

    # Transfer to non-reviewer rejected -> transfer to reviewer succeeds -> former owner leaves
    bad_transfer = await client.post(
        f"/api/v1/workspaces/{ws_id}/transfer-ownership",
        headers=hdr_unv,
        json={"target_user_id": str(uid_mem)},
    )
    assert bad_transfer.status_code == 400

    ok_transfer = await client.post(
        f"/api/v1/workspaces/{ws_id}/transfer-ownership",
        headers=hdr_unv,
        json={"target_user_id": str(uid_rev)},
    )
    assert ok_transfer.status_code == 200
    assert ok_transfer.json()["is_owner"] is True
    assert ok_transfer.json()["role"] == "reviewer"

    # Former owner now succeeds on leave
    leave_after = await client.post(f"/api/v1/workspaces/{ws_id}/leave", headers=hdr_unv)
    assert leave_after.status_code == 204
    assert (await client.get(f"/api/v1/workspaces/{ws_id}", headers=hdr_unv)).status_code == 404


@pytest.mark.asyncio
async def test_phase5_invites_security_race_cover_and_audit(
    phase5_env: tuple[
        httpx.AsyncClient,
        StorageService,
        async_sessionmaker[AsyncSession],
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify email invites, wrong-email, code rotation, rate-limit, race, and cover worker."""
    client, storage, factory, settings, queue = phase5_env

    uid_owner, _, hdr_owner = await _provision_user_headers(
        client, factory, settings, prefix="invowner", client_ip="198.51.100.30"
    )
    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": "Khoa Kỹ thuật Phần mềm", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = ws_resp.json()["id"]

    # 1. Email invite: wrong user gets 403 INVITE_EMAIL_MISMATCH without burning use_count
    uid_target, email_target, hdr_target = await _provision_user_headers(
        client, factory, settings, prefix="invited", client_ip="198.51.100.31"
    )
    _, _, hdr_wrong = await _provision_user_headers(
        client, factory, settings, prefix="wronguser", client_ip="198.51.100.32"
    )
    del uid_target

    queue.jobs.clear()
    email_inv = await client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=hdr_owner,
        json={"invite_type": "email", "target_email": email_target, "role": "author"},
    )
    assert email_inv.status_code == 201
    email_inv_id = email_inv.json()["id"]
    email_jobs = [j for j in queue.jobs if j.job_type == "send_email_job"]
    assert len(email_jobs) == 1
    raw_token = _extract_invite_token(email_jobs[0])

    # Listed invites never reveal plaintext token
    inv_list = await client.get(f"/api/v1/workspaces/{ws_id}/invites", headers=hdr_owner)
    assert raw_token not in inv_list.text

    mismatch = await client.post(
        "/api/v1/invites/accept", headers=hdr_wrong, json={"token": raw_token}
    )
    assert mismatch.status_code == 403
    assert mismatch.json()["error"]["code"] == "INVITE_EMAIL_MISMATCH"

    async with factory() as session:
        inv_row = await session.get(WorkspaceInvite, uuid.UUID(email_inv_id))
        assert inv_row is not None and inv_row.use_count == 0

    accepted_email = await client.post(
        "/api/v1/invites/accept",
        headers=hdr_target,
        json={"token": raw_token},
    )
    assert accepted_email.status_code == 200
    assert accepted_email.json()["joined_role"] == "author"
    assert len([j for j in queue.jobs if j.job_type == "send_email_job"]) == 2  # invite + joined

    # Reuse email invite -> 409 INVITE_EXHAUSTED_OR_EXPIRED
    reused = await client.post(
        "/api/v1/invites/accept", headers=hdr_target, json={"token": raw_token}
    )
    assert reused.status_code == 409
    assert reused.json()["error"]["code"] == "INVITE_EXHAUSTED_OR_EXPIRED"

    # 2. Shareable code: already-member does NOT burn count; rotate invalidates old; revoke stops
    code_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=hdr_owner,
        json={"invite_type": "code", "role": "member", "max_uses": 5, "expires_in_hours": 24},
    )
    assert code_resp.status_code == 201
    code_inv_id = code_resp.json()["id"]
    first_code = code_resp.json()["invite_code"]
    assert first_code is not None and "-" in first_code

    already = await client.post(
        "/api/v1/invites/accept", headers=hdr_target, json={"code": first_code}
    )
    assert already.status_code == 409
    assert already.json()["error"]["code"] == "ALREADY_WORKSPACE_MEMBER"

    async with factory() as session:
        code_row = await session.get(WorkspaceInvite, uuid.UUID(code_inv_id))
        assert code_row is not None and code_row.use_count == 0

    rotated = await client.post(
        f"/api/v1/workspaces/{ws_id}/invites/{code_inv_id}/rotate", headers=hdr_owner
    )
    assert rotated.status_code == 200
    rotated_id = rotated.json()["id"]
    rotated_code = rotated.json()["invite_code"]
    assert rotated_code and rotated_code != first_code

    _, _, hdr_late = await _provision_user_headers(
        client, factory, settings, prefix="latejoin", client_ip="198.51.100.33"
    )
    old_rejected = await client.post(
        "/api/v1/invites/accept", headers=hdr_late, json={"code": first_code}
    )
    assert old_rejected.status_code == 409
    assert old_rejected.json()["error"]["code"] == "INVITE_EXHAUSTED_OR_EXPIRED"

    # Revoke rotated code -> unusable
    assert (
        await client.delete(f"/api/v1/workspaces/{ws_id}/invites/{rotated_id}", headers=hdr_owner)
    ).status_code == 204
    revoked_rejected = await client.post(
        "/api/v1/invites/accept", headers=hdr_late, json={"code": rotated_code}
    )
    assert revoked_rejected.status_code == 409

    # Expired invite rejected 409
    expired_code = "EXPIR23456"
    async with factory() as session:
        session.add(
            WorkspaceInvite(
                workspace_id=uuid.UUID(ws_id),
                invite_type="code",
                token_or_code_hash=hash_opaque_token(expired_code),
                code_hint="EXPI-••••",
                role="member",
                max_uses=5,
                use_count=0,
                expires_at=datetime.now(UTC) - timedelta(minutes=5),
                created_by=uid_owner,
            )
        )
        await session.commit()
    exp_resp = await client.post(
        "/api/v1/invites/accept", headers=hdr_late, json={"code": expired_code}
    )
    assert exp_resp.status_code == 409

    # 3. True asyncio.gather concurrency race on max_uses=1 and max_uses=2
    racers = [
        await _provision_user_headers(
            client, factory, settings, prefix=f"race1_{i}", client_ip=f"198.51.100.{40 + i}"
        )
        for i in range(5)
    ]
    one_use = await client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=hdr_owner,
        json={"invite_type": "code", "role": "guest", "max_uses": 1},
    )
    assert one_use.status_code == 201
    one_id = one_use.json()["id"]
    one_code = one_use.json()["invite_code"]

    res_one = await asyncio.gather(
        *[
            client.post("/api/v1/invites/accept", headers=hdr, json={"code": one_code})
            for _, _, hdr in racers
        ]
    )
    assert sum(1 for r in res_one if r.status_code == 200) == 1
    assert sum(1 for r in res_one if r.status_code == 409) == 4
    async with factory() as session:
        row1 = await session.get(WorkspaceInvite, uuid.UUID(one_id))
        assert row1 is not None and row1.use_count == 1

    racers2 = [
        await _provision_user_headers(
            client, factory, settings, prefix=f"race2_{i}", client_ip=f"198.51.100.{50 + i}"
        )
        for i in range(5)
    ]
    two_use = await client.post(
        f"/api/v1/workspaces/{ws_id}/invites",
        headers=hdr_owner,
        json={"invite_type": "code", "role": "member", "max_uses": 2},
    )
    assert two_use.status_code == 201
    two_id = two_use.json()["id"]
    two_code = two_use.json()["invite_code"]

    res_two = await asyncio.gather(
        *[
            client.post("/api/v1/invites/accept", headers=hdr, json={"code": two_code})
            for _, _, hdr in racers2
        ]
    )
    assert sum(1 for r in res_two if r.status_code == 200) == 2
    assert sum(1 for r in res_two if r.status_code == 409) == 3
    async with factory() as session:
        row2 = await session.get(WorkspaceInvite, uuid.UUID(two_id))
        assert row2 is not None and row2.use_count == 2

    # 4. Brute-force rate limit on /invites/accept -> 11th request hits 429 RATE_LIMITED
    _, _, hdr_bf = await _provision_user_headers(
        client, factory, settings, prefix="bruteforce", client_ip="198.51.100.99"
    )
    for idx in range(10):
        bad = await client.post(
            "/api/v1/invites/accept",
            headers=hdr_bf,
            json={"code": f"WRONGCODE{idx}"},
        )
        assert bad.status_code == 409
    throttled = await client.post(
        "/api/v1/invites/accept",
        headers=hdr_bf,
        json={"code": "WRONGCODE99"},
    )
    assert throttled.status_code == 429
    assert throttled.json()["error"]["code"] == "RATE_LIMITED"
    assert "retry-after" in {k.lower() for k in throttled.headers}

    # 5. Cover presign PUT -> RustFS -> EXIF worker -> signed GET -> delete + archive + audit
    cover_bytes = _cover_jpeg_with_gps()
    init_cover = await client.post(
        f"/api/v1/workspaces/{ws_id}/cover/init",
        headers=hdr_owner,
        json={"content_type": "image/jpeg", "size_bytes": len(cover_bytes)},
    )
    assert init_cover.status_code == 200
    cov_data = init_cover.json()
    raw_cov_key = str(cov_data["object_key"])
    edge_put, put_host = _route_through_edge(str(cov_data["upload_url"]))
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        put_res = await edge_client.put(
            edge_put,
            content=cover_bytes,
            headers={**cov_data["headers"], "Host": put_host},
        )
        assert put_res.status_code in (200, 201, 204)

    comp_cover = await client.post(
        f"/api/v1/workspaces/{ws_id}/cover/complete",
        headers=hdr_owner,
        json={"object_key": raw_cov_key},
    )
    assert comp_cover.status_code == 202
    assert any(
        j.job_type == "process_workspace_cover_job" and j.queue == "analysis" for j in queue.jobs
    )

    cov_status = await process_workspace_cover_image(
        workspace_id=uuid.UUID(ws_id),
        actor_user_id=uid_owner,
        raw_object_key=raw_cov_key,
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert cov_status == "ready"
    assert await storage.head_object(raw_cov_key) is None

    ws_after_cover = await client.get(f"/api/v1/workspaces/{ws_id}", headers=hdr_owner)
    assert ws_after_cover.status_code == 200
    cover_url = ws_after_cover.json()["cover_url"]
    assert cover_url is not None and "rustfs:9000" not in cover_url

    edge_get, get_host = _route_through_edge(cover_url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        cov_dl = await edge_client.get(edge_get, headers={"Host": get_host})
        assert cov_dl.status_code == 200
        assert b"Phase5PhoneMaker" not in cov_dl.content
        assert b"CoverGPS" not in cov_dl.content
        with Image.open(io.BytesIO(cov_dl.content)) as out_cov:
            assert (out_cov.format or "").upper() == "WEBP"
            assert len(out_cov.getexif()) == 0
            assert out_cov.width <= 1600

    r_del_cov = await client.delete(f"/api/v1/workspaces/{ws_id}/cover", headers=hdr_owner)
    assert r_del_cov.status_code == 204
    ws_no_cover = await client.get(f"/api/v1/workspaces/{ws_id}", headers=hdr_owner)
    assert ws_no_cover.json()["cover_url"] is None

    # Archive workspace -> disappears from list & 404
    r_arch = await client.delete(f"/api/v1/workspaces/{ws_id}", headers=hdr_owner)
    assert r_arch.status_code == 204
    assert (await client.get(f"/api/v1/workspaces/{ws_id}", headers=hdr_owner)).status_code == 404

    # Audit log completeness check
    async with factory() as session:
        events = set(
            (
                await session.execute(
                    select(AuditLog.event_type).where(AuditLog.resource_id == uuid.UUID(ws_id))
                )
            )
            .scalars()
            .all()
        )
        assert {
            "workspace.created",
            "workspace.cover.updated",
            "workspace.cover.deleted",
            "workspace.archived",
        }.issubset(events)
