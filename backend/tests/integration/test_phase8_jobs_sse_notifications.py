"""Integration tests for Phase 8 Jobs, Realtime SSE, Auto-scan & Notifications."""

import asyncio
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
from email.message import EmailMessage
from pathlib import Path
from typing import cast
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select, text
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService, TokenService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    Document,
    Job,
    Notification,
    User,
    WorkspaceMember,
)
from app.services.mailer import MailerService
from app.services.notifications import NotificationService
from app.services.queue import JobQueueService, QueueName
from app.services.realtime import RealtimePublisher
from app.services.storage import StorageService
from app.workers.document_task import process_document_version_validation
from app.workers.job_runner import (
    JobCancelledError,
    advance_job_progress,
    fail_or_retry_worker_job,
    start_worker_job,
)
from app.workers.scan_task import (
    process_document_scan,
    run_daily_notification_digest,
    run_stale_job_recovery,
)
from tests.fixtures.malicious_files import make_valid_docx, make_valid_pdf

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE8_TEST_DB = "aidetector_phase8_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")
STRONG_PW = "Phase8StrongPass!2026#VN"


@dataclass
class RecordedJob:
    """In-memory record of queued arq tasks (regular or delayed)."""

    job_type: str
    args: tuple[object, ...]
    queue: str
    defer_by_seconds: int = 0


@dataclass
class _RecordingJobQueue:
    """Async JobQueueService test double supporting immediate & delayed jobs."""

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

    async def enqueue_delayed(
        self,
        job_type: str,
        *args: object,
        defer_by_seconds: int,
        queue: QueueName = "default",
        job_id: str | None = None,
    ) -> str | None:
        del job_id
        self.jobs.append(
            RecordedJob(
                job_type=job_type,
                args=args,
                queue=queue,
                defer_by_seconds=defer_by_seconds,
            )
        )
        return f"delayed-{len(self.jobs)}"

    async def enqueue_document_validation(self, version_id: uuid.UUID) -> str | None:
        return await self.enqueue(
            "validate_document_version_job", str(version_id), queue="analysis"
        )

    async def enqueue_document_scan(self, version_id: uuid.UUID) -> str | None:
        return await self.enqueue("scan_document_version_job", str(version_id), queue="analysis")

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

    async def close(self) -> None:
        return None


@dataclass
class _RecordingEmailTransport:
    """In-memory EmailTransport recording rendered MIME EmailMessages."""

    messages: list[EmailMessage] = field(default_factory=list)

    async def send_message(self, message: EmailMessage) -> None:
        self.messages.append(message)


def _run_alembic_phase8(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE8_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase8_db(*, create: bool) -> None:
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
            PHASE8_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE8_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE8_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase8_db() -> Iterator[str]:
    """Provision isolated DB and verify reversible 0009 <-> 0008 migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 8 tests")

    asyncio.run(_manage_phase8_db(create=True))
    _run_alembic_phase8("upgrade", "head")
    _run_alembic_phase8("downgrade", "0008_phase7_documents")
    _run_alembic_phase8("upgrade", "head")
    try:
        yield PHASE8_TEST_DB
    finally:
        asyncio.run(_manage_phase8_db(create=False))


def _phase8_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE8_TEST_DB,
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
        "auth_login_ip_limit": 500,
        "files_presign_rate_limit": 500,
        "sse_heartbeat_interval_seconds": 0.2,
        "sse_max_duration_seconds": 2.5,
        "sse_max_concurrent_connections_per_user": 3,
        "job_stale_timeout_seconds": 10,
        "job_retry_base_seconds": 5,
        "large_file_bytes_threshold": 4_000,
        "large_doc_word_threshold": 120,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    pub = urlsplit(public_url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    return target, pub.netloc


@pytest_asyncio.fixture
async def phase8_env(
    phase8_db: str,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ]
]:
    """Provide API client, Postgres factory, Redis DB 8, RustFS StorageService & FakeQueue."""
    settings = _phase8_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase8_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=8)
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
            yield client, factory, storage, settings, fake_queue, redis
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


async def _provision_user(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    prefix: str,
    locale: str = "vi",
    verified: bool = True,
    client_ip: str = "198.51.100.80",
) -> tuple[uuid.UUID, str, dict[str, str]]:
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
                locale=locale,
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


async def _add_member(
    factory: async_sessionmaker[AsyncSession],
    *,
    ws_id: uuid.UUID,
    user_id: uuid.UUID,
    role: str,
) -> None:
    async with factory() as session:
        session.add(WorkspaceMember(workspace_id=ws_id, user_id=user_id, role=role, is_owner=False))
        await session.commit()


async def _upload_via_slot(
    client: httpx.AsyncClient,
    *,
    headers: dict[str, str],
    ws_id: str,
    slot: dict[str, object],
    payload_bytes: bytes,
) -> dict[str, object]:
    upload_url = str(slot["upload_url"])
    slot_headers = cast(dict[str, str], slot["headers"])
    edge_url, pub_host = _route_through_edge(upload_url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        put_resp = await edge_client.put(
            edge_url,
            content=payload_bytes,
            headers={**slot_headers, "Host": pub_host},
        )
        assert put_resp.status_code in (200, 201, 204), put_resp.text

    comp = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{slot['document_id']}/versions/complete",
        headers=headers,
        json={"version_id": slot["version_id"]},
    )
    assert comp.status_code == 202, comp.text
    return cast(dict[str, object], comp.json())


@pytest.mark.asyncio
async def test_phase8_job_lifecycle_idempotency_cancel_retry_and_stale_recovery(
    phase8_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify idempotency, anti-IDOR, cancel/retry, cooperative checkpoint & stale recovery."""
    client, factory, _, settings, fake_queue, redis = phase8_env
    user_a_id, _, hdr_a = await _provision_user(client, factory, settings, prefix="user_a")
    _, _, hdr_b = await _provision_user(
        client, factory, settings, prefix="user_b", client_ip="198.51.100.81"
    )

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_a,
        json={"name": "WS Jobs Phase 8", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = str(ws_resp.json()["id"])

    pdf_bytes = make_valid_pdf(page_count=1, embed_image=False)
    init_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_a,
        json={
            "files": [
                {
                    "filename": "tiny.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(pdf_bytes),
                }
            ]
        },
    )
    assert init_resp.status_code == 201
    slot = init_resp.json()["items"][0]
    await _upload_via_slot(client, headers=hdr_a, ws_id=ws_id, slot=slot, payload_bytes=pdf_bytes)
    assert len(fake_queue.jobs) >= 1

    # Query GET /api/v1/jobs for the newly staged `validate` job
    a_jobs_resp = await client.get("/api/v1/jobs?limit=20&offset=0", headers=hdr_a)
    assert a_jobs_resp.status_code == 200
    a_items = a_jobs_resp.json()["items"]
    validate_job = next(j for j in a_items if j["resource_id"] == slot["version_id"])
    job_id = str(validate_job["id"])

    # Duplicate complete on same version idempotently reuses active job without extra row
    comp_again = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{slot['document_id']}/versions/complete",
        headers=hdr_a,
        json={"version_id": slot["version_id"]},
    )
    assert comp_again.status_code == 202
    after_dup_resp = await client.get("/api/v1/jobs?limit=20&offset=0", headers=hdr_a)
    matching_jobs = [
        j for j in after_dup_resp.json()["items"] if j["resource_id"] == slot["version_id"]
    ]
    assert len(matching_jobs) == 1
    assert str(matching_jobs[0]["id"]) == job_id

    # User B cannot view, cancel, or retry User A's job (404 anti-IDOR)
    assert (await client.get(f"/api/v1/jobs/{job_id}", headers=hdr_b)).status_code == 404
    assert (await client.post(f"/api/v1/jobs/{job_id}/cancel", headers=hdr_b)).status_code == 404
    assert (await client.post(f"/api/v1/jobs/{job_id}/retry", headers=hdr_b)).status_code == 404
    b_list = await client.get("/api/v1/jobs", headers=hdr_b)
    assert b_list.status_code == 200
    assert b_list.json()["items"] == []

    # Cancel queued job -> immediate cancelled; second cancel -> 409; retry -> re-queued
    c1 = await client.post(f"/api/v1/jobs/{job_id}/cancel", headers=hdr_a)
    assert c1.status_code == 200
    assert c1.json()["job"]["status"] == "cancelled"
    c2 = await client.post(f"/api/v1/jobs/{job_id}/cancel", headers=hdr_a)
    assert c2.status_code == 409
    assert c2.json()["error"]["code"] == "JOB_NOT_CANCELLABLE"

    r1 = await client.post(f"/api/v1/jobs/{job_id}/retry", headers=hdr_a)
    assert r1.status_code == 200
    assert r1.json()["job"]["status"] == "queued"
    r2 = await client.post(f"/api/v1/jobs/{job_id}/retry", headers=hdr_a)
    assert r2.status_code == 409
    assert r2.json()["error"]["code"] == "JOB_NOT_RETRYABLE"

    # Running cooperative checkpoint cancellation
    resolved_id, skipped = await start_worker_job(
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        job_id=uuid.UUID(job_id),
        resource_type="document_version",
        resource_id=uuid.UUID(str(slot["version_id"])),
        job_type="validate",
    )
    assert not skipped
    c_run = await client.post(f"/api/v1/jobs/{job_id}/cancel", headers=hdr_a)
    assert c_run.status_code == 200
    assert c_run.json()["job"]["cancel_requested"] is True

    with pytest.raises(JobCancelledError):
        await advance_job_progress(
            session_factory=factory,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            job_id=resolved_id,
            progress=40,
        )

    async with factory() as session:
        j_row = await session.get(Job, uuid.UUID(job_id))
        assert j_row is not None and j_row.status == "cancelled"

    # Retryable backoff + dead-lettering + stale worker recovery
    retry_job = Job(
        queue_name="analysis",
        job_type="scan",
        workspace_id=uuid.UUID(ws_id),
        created_by=user_a_id,
        resource_type="document_version",
        resource_id=uuid.UUID(str(slot["version_id"])),
        status="running",
        progress=20,
        attempts=1,
        max_attempts=2,
    )
    stale_job = Job(
        queue_name="analysis",
        job_type="validate",
        workspace_id=uuid.UUID(ws_id),
        created_by=user_a_id,
        resource_type="document_version",
        resource_id=uuid.UUID(str(slot["version_id"])),
        status="running",
        progress=35,
        attempts=2,
        max_attempts=2,
    )
    async with factory() as session:
        session.add_all([retry_job, stale_job])
        await session.commit()
        retry_id = retry_job.id
        stale_id = stale_job.id

    await fail_or_retry_worker_job(
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=retry_id,
        error_code="TRANSIENT_UPSTREAM",
        error_message="Bearer secretToken123 failed temporary call",
        retryable=True,
        arq_func="scan_document_version_job",
        args=(str(slot["version_id"]),),
    )
    delayed = [j for j in fake_queue.jobs if j.defer_by_seconds > 0]
    assert len(delayed) >= 1 and delayed[-1].defer_by_seconds == 5

    async with factory() as session:
        r_row = await session.get(Job, retry_id)
        assert r_row is not None
        assert r_row.status == "queued"
        assert r_row.error_message is not None
        assert "secretToken123" not in r_row.error_message
        assert "[REDACTED]" in r_row.error_message

        # Force stale_job updated_at far past stale timeout
        await session.execute(
            text("UPDATE jobs SET updated_at = :old WHERE id = :jid"),
            {"old": datetime.now(UTC) - timedelta(seconds=60), "jid": stale_id},
        )
        await session.commit()

    rec = await run_stale_job_recovery(
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
    )
    assert rec["dead_lettered"] >= 1
    async with factory() as session:
        s_row = await session.get(Job, stale_id)
        assert s_row is not None
        assert s_row.status == "failed"
        assert s_row.dead_lettered is True
        assert s_row.error_code == "WORKER_TIMEOUT"


@pytest.mark.asyncio
async def test_phase8_auto_scan_manual_scan_and_large_document_notification(
    phase8_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify auto_scan=True vs False, manual scan endpoint, and large-file alert."""
    client, factory, storage, settings, fake_queue, redis = phase8_env
    rev_id, _, hdr_rev = await _provision_user(client, factory, settings, prefix="rev8")
    auth_id, _, hdr_auth = await _provision_user(
        client, factory, settings, prefix="auth8", client_ip="198.51.100.82"
    )

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_rev,
        json={"name": "WS AutoScan", "workspace_type": "department"},
    )
    ws_id = str(ws_resp.json()["id"])
    await _add_member(factory, ws_id=uuid.UUID(ws_id), user_id=auth_id, role="author")

    now = datetime.now(UTC)
    c_auto = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_rev,
        json={
            "title": "Auto Scan Camp",
            "status": "open",
            "auto_scan": True,
            "start_at": (now - timedelta(hours=1)).isoformat(),
            "deadline": (now + timedelta(days=5)).isoformat(),
            "end_at": (now + timedelta(days=6)).isoformat(),
        },
    )
    assert c_auto.status_code == 201
    camp_auto_id = str(c_auto.json()["id"])

    c_manual = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_rev,
        json={
            "title": "Manual Scan Camp",
            "status": "open",
            "auto_scan": False,
            "start_at": (now - timedelta(hours=1)).isoformat(),
            "deadline": (now + timedelta(days=5)).isoformat(),
            "end_at": (now + timedelta(days=6)).isoformat(),
        },
    )
    assert c_manual.status_code == 201
    camp_manual_id = str(c_manual.json()["id"])

    # Large PDF (> 4KB threshold in test settings) into auto_scan=True campaign
    large_pdf = make_valid_pdf(page_count=8, embed_image=True)
    assert len(large_pdf) > settings.large_file_bytes_threshold
    small_docx = make_valid_docx(with_tracked_changes=False, embed_image=False)

    up1 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_auth,
        json={
            "campaign_id": camp_auto_id,
            "files": [
                {
                    "filename": "large_thesis.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(large_pdf),
                }
            ],
        },
    )
    assert up1.status_code == 201, up1.text
    slot1 = up1.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_auth, ws_id=ws_id, slot=slot1, payload_bytes=large_pdf
    )

    up2 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_auth,
        json={
            "campaign_id": camp_manual_id,
            "files": [
                {
                    "filename": "manual_essay.docx",
                    "content_type": (
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    "size_bytes": len(small_docx),
                }
            ],
        },
    )
    assert up2.status_code == 201, up2.text
    slot2 = up2.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_auth, ws_id=ws_id, slot=slot2, payload_bytes=small_docx
    )

    auth_jobs = (await client.get("/api/v1/jobs?limit=20&offset=0", headers=hdr_auth)).json()[
        "items"
    ]
    job1_id = str(next(j["id"] for j in auth_jobs if j["resource_id"] == slot1["version_id"]))
    job2_id = str(next(j["id"] for j in auth_jobs if j["resource_id"] == slot2["version_id"]))

    # Validate doc1 -> large notification + auto scan job queued & run
    res1 = await process_document_version_validation(
        version_id=uuid.UUID(str(slot1["version_id"])),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=uuid.UUID(job1_id),
    )
    assert res1 == "validated"
    scan_queued_1 = [
        j
        for j in fake_queue.jobs
        if j.job_type == "scan_document_version_job" and str(slot1["version_id"]) in str(j.args)
    ]
    assert len(scan_queued_1) == 1

    scan_res_1 = await process_document_scan(
        version_id=uuid.UUID(str(slot1["version_id"])),
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
    )
    assert scan_res_1 == "completed"

    # Author received `document.validated_large` + `analysis.completed`; Reviewer got submitted/scan
    async with factory() as session:
        n_rows = (
            (await session.execute(select(Notification).where(Notification.user_id == auth_id)))
            .scalars()
            .all()
        )
        ev_types = {n.event_type for n in n_rows}
        assert "document.validated_large" in ev_types
        assert "analysis.completed" in ev_types
        rev_rows = (
            (await session.execute(select(Notification).where(Notification.user_id == rev_id)))
            .scalars()
            .all()
        )
        assert any(n.event_type == "document.submitted" for n in rev_rows)

    # Validate doc2 (auto_scan=False) -> NO scan queued until Reviewer clicks Scan Now
    fake_queue.jobs.clear()
    res2 = await process_document_version_validation(
        version_id=uuid.UUID(str(slot2["version_id"])),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=uuid.UUID(job2_id),
    )
    assert res2 == "validated"
    assert not any(j.job_type == "scan_document_version_job" for j in fake_queue.jobs)

    async with factory() as session:
        d2 = await session.get(Document, uuid.UUID(str(slot2["document_id"])))
        assert d2 is not None and d2.submission_status == "pending_review"

    manual_trig = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{slot2['document_id']}/scan",
        headers=hdr_rev,
    )
    assert manual_trig.status_code == 202
    manual_job_id = str(manual_trig.json()["job"]["id"])
    assert any(j.job_type == "scan_document_version_job" for j in fake_queue.jobs)

    scan_res_2 = await process_document_scan(
        version_id=uuid.UUID(str(slot2["version_id"])),
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=uuid.UUID(manual_job_id),
    )
    assert scan_res_2 == "completed"


@pytest.mark.asyncio
async def test_phase8_sse_security_isolation_replay_concurrency_and_expiry(
    phase8_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify header-only auth, user isolation, Last-Event-ID replay, max slots, and expiry."""
    client, factory, _, settings, _, redis = phase8_env
    user_a_id, _, hdr_a = await _provision_user(client, factory, settings, prefix="sse_a")
    user_b_id, _, _hdr_b = await _provision_user(
        client, factory, settings, prefix="sse_b", client_ip="198.51.100.83"
    )

    # Security: token in query parameter MUST be rejected with 401
    q_tok = await client.get("/api/v1/events/stream?token=leaked", headers=hdr_a)
    assert q_tok.status_code == 401
    q_acc = await client.get("/api/v1/events/stream?access_token=leaked", headers=hdr_a)
    assert q_acc.status_code == 401

    publisher = RealtimePublisher(redis, settings)  # type: ignore[arg-type]

    # Publish initial event + missed event while disconnected, then verify Last-Event-ID replay
    ev_start = await publisher.publish_user_event(
        user_a_id, event_type="job.updated", data={"seq": 1, "token": "must_strip"}
    )
    ev_missed = await publisher.publish_user_event(
        user_a_id, event_type="job.updated", data={"seq": 2, "object_key": "must_strip"}
    )
    await publisher.publish_user_event(
        user_b_id, event_type="job.updated", data={"seq": 99, "owner": "B"}
    )
    assert ev_start is not None and ev_missed is not None

    replayed_text = ""
    async with client.stream(
        "GET",
        "/api/v1/events/stream",
        headers={**hdr_a, "Last-Event-ID": ev_start},
    ) as stream_resp:
        assert stream_resp.status_code == 200
        assert "text/event-stream" in stream_resp.headers["content-type"]
        async for chunk in stream_resp.aiter_text():
            replayed_text += chunk
            if ev_missed in replayed_text:
                break

    assert f"id: {ev_missed}" in replayed_text
    assert '"seq":2' in replayed_text
    assert "must_strip" not in replayed_text
    assert '"seq":99' not in replayed_text  # Strict user A isolation (no User B leak)

    # Replaying again from ev_missed sends no duplicate seq:2
    no_dup_text = ""
    async with client.stream(
        "GET",
        "/api/v1/events/stream",
        headers={**hdr_a, "Last-Event-ID": ev_missed},
    ) as stream_resp2:
        async for chunk in stream_resp2.aiter_text():
            no_dup_text += chunk
            if ": ping" in no_dup_text or len(no_dup_text) > 10:
                break
    assert '"seq":2' not in no_dup_text

    # Concurrent slot guard: 3 live streams concurrently allowed, 4th returns 429
    concurrent_tasks = [
        asyncio.create_task(client.get("/api/v1/events/stream", headers=hdr_a)) for _ in range(3)
    ]
    await asyncio.sleep(0.25)

    fourth = await client.get("/api/v1/events/stream", headers=hdr_a)
    assert fourth.status_code == 429
    assert fourth.json()["error"]["code"] == "SSE_TOO_MANY_CONNECTIONS"

    completed_streams = await asyncio.gather(*concurrent_tasks)
    for st_resp in completed_streams:
        assert st_resp.status_code == 200
        assert "event: connected" in st_resp.text

    # Slots released after streams terminate -> new connection succeeds immediately
    await asyncio.sleep(0.05)
    reopened = await client.get("/api/v1/events/stream", headers=hdr_a)
    assert reopened.status_code == 200
    assert "event: connected" in reopened.text

    # Deterministic mid-stream JWT expiry emits error frame `AUTH_TOKEN_EXPIRED`
    tok_svc = TokenService(settings)
    short_jwt = tok_svc.create_access_token(
        user_id=user_a_id,
        now=datetime.now(UTC) - timedelta(seconds=tok_svc.access_ttl_seconds - 1),
    )
    expiry_stream_text = ""
    async with client.stream(
        "GET",
        "/api/v1/events/stream",
        headers={"Authorization": f"Bearer {short_jwt}", "X-Forwarded-For": "198.51.100.80"},
    ) as exp_resp:
        assert exp_resp.status_code == 200
        async for chunk in exp_resp.aiter_text():
            expiry_stream_text += chunk

    assert "event: error" in expiry_stream_text
    assert "AUTH_TOKEN_EXPIRED" in expiry_stream_text


@pytest.mark.asyncio
async def test_phase8_notifications_prefs_daily_digest_and_load(
    phase8_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify notifications CRUD, prefs lock, immediate vs digest emails, and 200-job load."""
    client, factory, _, settings, fake_queue, redis = phase8_env
    u_digest_id, email_digest, hdr_digest = await _provision_user(
        client, factory, settings, prefix="ndigest", locale="vi"
    )
    u_imm_id, email_imm, hdr_imm = await _provision_user(
        client, factory, settings, prefix="nimm", locale="en", client_ip="198.51.100.84"
    )
    u_off_id, email_off, hdr_off = await _provision_user(
        client, factory, settings, prefix="noff", locale="vi", client_ip="198.51.100.85"
    )

    # Security alerts toggle cannot be disabled (`extra="forbid"`)
    bad_pref = await client.patch(
        "/api/v1/me/notifications/prefs",
        headers=hdr_digest,
        json={"security_alerts": False},
    )
    assert bad_pref.status_code == 422

    assert (
        await client.patch(
            "/api/v1/me/notifications/prefs",
            headers=hdr_digest,
            json={"email_mode": "daily_digest"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            "/api/v1/me/notifications/prefs",
            headers=hdr_imm,
            json={"email_mode": "immediate"},
        )
    ).status_code == 200
    assert (
        await client.patch(
            "/api/v1/me/notifications/prefs",
            headers=hdr_off,
            json={"email_mode": "off"},
        )
    ).status_code == 200

    # Stage standard event across all 3 users + security alert for `off` user
    notif_svc = NotificationService(
        settings=settings,
        queue=cast(JobQueueService, fake_queue),
        redis=redis,  # type: ignore[arg-type]
    )
    fake_queue.jobs.clear()
    async with factory() as session:
        plan_std = await notif_svc.create_and_stage_notifications(
            session,
            recipient_ids=[u_digest_id, u_imm_id, u_off_id],
            workspace_id=None,
            event_type="analysis.completed",
            title="Hoàn tất xử lý bài nộp",
            body="Báo cáo sơ bộ đã sẵn sàng.",
            link_path="/documents",
            metadata_json={"safe": True},
            dedupe_prefix=f"digest_std:{uuid.uuid4().hex[:8]}",
        )
        plan_sec = await notif_svc.create_and_stage_notifications(
            session,
            recipient_ids=[u_off_id],
            workspace_id=None,
            event_type="security.password_changed",
            title="Cảnh báo đổi mật khẩu",
            body="Mật khẩu tài khoản vừa được cập nhật.",
            link_path="/settings?tab=security",
            metadata_json={},
            dedupe_prefix=f"sec:{uuid.uuid4().hex[:8]}",
        )
        await session.commit()

    await notif_svc.emit_post_commit(plan_std)
    await notif_svc.emit_post_commit(plan_sec)

    emailed_recipients = [str(j.args[0]) for j in fake_queue.jobs if j.job_type == "send_email_job"]
    assert email_imm in emailed_recipients
    assert email_off in emailed_recipients  # Mandatory security alert delivered even with `off`
    assert email_digest not in emailed_recipients  # Held for daily digest cron

    # Run daily digest cron twice with Fake EmailTransport -> bundled 1 vi email, idempotent
    transport = _RecordingEmailTransport()
    mailer = MailerService(settings, transport=transport)
    d_res_1 = await run_daily_notification_digest(
        session_factory=factory, settings=settings, mailer=mailer
    )
    assert d_res_1["digested_users"] == 1
    assert d_res_1["digested_notifications"] == 1
    assert len(transport.messages) == 1
    assert email_digest in str(transport.messages[0]["To"])
    assert "Tổng hợp" in str(transport.messages[0]["Subject"])

    d_res_2 = await run_daily_notification_digest(
        session_factory=factory, settings=settings, mailer=mailer
    )
    assert d_res_2["digested_users"] == 0
    assert len(transport.messages) == 1

    # Notification read, anti-IDOR, read-all
    list_a = await client.get("/api/v1/notifications", headers=hdr_digest)
    assert list_a.status_code == 200
    assert list_a.json()["unread_count"] == 1
    notif_a_id = str(list_a.json()["items"][0]["id"])

    assert (
        await client.patch(f"/api/v1/notifications/{notif_a_id}/read", headers=hdr_imm)
    ).status_code == 404

    read_one = await client.patch(f"/api/v1/notifications/{notif_a_id}/read", headers=hdr_digest)
    assert read_one.status_code == 200
    assert read_one.json()["unread_count"] == 0

    read_all_off = await client.post("/api/v1/notifications/read-all", headers=hdr_off, json={})
    assert read_all_off.status_code == 200
    assert read_all_off.json()["updated_count"] == 2
    assert read_all_off.json()["unread_count"] == 0

    # Lightweight load verification: seed 200 jobs -> fast paginated GET & non-blocking /healthz
    async with factory() as session:
        session.add_all(
            [
                Job(
                    queue_name="analysis",
                    job_type="scan",
                    workspace_id=None,
                    created_by=u_digest_id,
                    resource_type="document_version",
                    resource_id=uuid.uuid4(),
                    status="completed",
                    progress=100,
                )
                for _ in range(200)
            ]
        )
        await session.commit()

    t0 = time.monotonic()
    jobs_res, health_res = await asyncio.gather(
        client.get("/api/v1/jobs?limit=50&offset=0", headers=hdr_digest),
        client.get("/api/v1/health"),
    )
    elapsed_ms = (time.monotonic() - t0) * 1000.0
    assert jobs_res.status_code == 200
    assert jobs_res.json()["total"] == 200
    assert len(jobs_res.json()["items"]) == 50
    assert health_res.status_code == 200
    assert elapsed_ms < 1000.0
