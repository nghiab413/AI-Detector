"""Integration tests for Phase 7 Documents, Versions, Dedupe, Folders, Clipboard & Trash."""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from dataclasses import dataclass, field
from datetime import UTC, datetime, timedelta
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
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import AuditLog, Document, DocumentVersion, User, WorkspaceMember
from app.services.queue import JobQueueService, QueueName
from app.services.storage import StorageService
from app.workers.document_task import (
    process_document_version_validation,
    run_scheduled_trash_purge,
)
from tests.fixtures.malicious_files import (
    make_docx_zip_bomb,
    make_pdf_with_active_token,
    make_pdf_zip_polyglot,
    make_valid_docx,
    make_valid_jpeg,
    make_valid_pdf,
)

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE7_TEST_DB = "aidetector_phase7_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")
STRONG_PW = "Phase7StrongPass!2026#VN"


@dataclass
class RecordedJob:
    """In-memory record of queued arq tasks during Phase 7 HTTP calls."""

    job_type: str
    args: tuple[object, ...]
    queue: str


@dataclass
class _RecordingJobQueue:
    """Test double capturing `enqueue_document_validation` and email jobs."""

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

    async def enqueue_document_validation(self, version_id: uuid.UUID) -> str | None:
        return await self.enqueue(
            "validate_document_version_job",
            str(version_id),
            queue="analysis",
        )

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


def _run_alembic_phase7(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE7_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase7_db(*, create: bool) -> None:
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
            PHASE7_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE7_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE7_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase7_db() -> Iterator[str]:
    """Provision isolated DB and verify reversible 0008 <-> 0007 migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 7 tests")

    asyncio.run(_manage_phase7_db(create=True))
    _run_alembic_phase7("upgrade", "head")
    _run_alembic_phase7("downgrade", "0007_phase6_campaigns")
    _run_alembic_phase7("upgrade", "head")
    try:
        yield PHASE7_TEST_DB
    finally:
        asyncio.run(_manage_phase7_db(create=False))


def _phase7_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE7_TEST_DB,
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
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    pub = urlsplit(public_url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    return target, pub.netloc


@pytest_asyncio.fixture
async def phase7_env(
    phase7_db: str,
) -> AsyncIterator[
    tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
    ]
]:
    """Provide API client, Postgres session factory, real RustFS StorageService & job queue."""
    settings = _phase7_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase7_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=9)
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
            yield client, factory, storage, settings, fake_queue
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
    system_role: str = "user",
    client_ip: str = "198.51.100.70",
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
                role=system_role,
                system_role=system_role,
                status="active",
                is_active=True,
                locale="vi",
                email_verified_at=datetime.now(UTC),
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
        session.add(
            WorkspaceMember(
                workspace_id=ws_id,
                user_id=user_id,
                role=role,
                is_owner=False,
            )
        )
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
async def test_phase7_pg_trgm_index_and_batch_upload_extraction_stats(
    phase7_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify pg_trgm GIN index, 25-file batch chunking, real validation, and campaign stats."""
    client, factory, storage, settings, fake_queue = phase7_env
    _, _, hdr_owner = await _provision_user(client, factory, settings, prefix="owner")

    async with factory() as session:
        idx_res = await session.execute(
            text("SELECT indexname FROM pg_indexes WHERE tablename = 'documents'")
        )
        idx_names = {row[0] for row in idx_res.all()}
        assert "idx_documents_title_trgm" in idx_names

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": "WS Docs", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = str(ws_resp.json()["id"])

    now = datetime.now(UTC)
    camp_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": "K68 Open",
            "status": "open",
            "start_at": (now - timedelta(hours=2)).isoformat(),
            "deadline": (now + timedelta(days=3)).isoformat(),
            "end_at": (now + timedelta(days=5)).isoformat(),
            "allowed_mime_types": [
                "application/pdf",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "image/jpeg",
            ],
            "max_file_size_mb": 20,
            "max_files_per_submission": 20,
        },
    )
    assert camp_resp.status_code == 201
    camp_id = str(camp_resp.json()["id"])

    # Reject >20 files in single batch-init request
    too_many = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_owner,
        json={
            "files": [
                {
                    "filename": f"doc_{i}.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": 1000,
                }
                for i in range(21)
            ]
        },
    )
    assert too_many.status_code == 422

    # Prepare valid PDF, DOCX, JPEG + malicious zip bomb + JS PDF + polyglot
    pdf_bytes = make_valid_pdf(page_count=1, embed_image=False)
    docx_bytes = make_valid_docx(with_tracked_changes=False, embed_image=False)
    jpeg_bytes = make_valid_jpeg(width=64, height=64)

    batch_init = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_owner,
        json={
            "campaign_id": camp_id,
            "files": [
                {
                    "filename": "../../\u202esecret_report.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(pdf_bytes),
                },
                {
                    "filename": "Essay_Draft.docx",
                    "content_type": (
                        "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
                    ),
                    "size_bytes": len(docx_bytes),
                },
                {
                    "filename": "Photo_Scan.jpg",
                    "content_type": "image/jpeg",
                    "size_bytes": len(jpeg_bytes),
                },
            ],
        },
    )
    assert batch_init.status_code == 201
    slots = batch_init.json()["items"]
    assert len(slots) == 3
    assert "\u202e" not in slots[0]["original_filename"]

    await _upload_via_slot(
        client, headers=hdr_owner, ws_id=ws_id, slot=slots[0], payload_bytes=pdf_bytes
    )
    await _upload_via_slot(
        client, headers=hdr_owner, ws_id=ws_id, slot=slots[1], payload_bytes=docx_bytes
    )
    await _upload_via_slot(
        client, headers=hdr_owner, ws_id=ws_id, slot=slots[2], payload_bytes=jpeg_bytes
    )

    assert len(fake_queue.jobs) >= 3
    for slot in slots:
        outcome = await process_document_version_validation(
            version_id=uuid.UUID(str(slot["version_id"])),
            session_factory=factory,
            storage=storage,
            settings=settings,
        )
        assert outcome == "validated"

    # Check extracted word counts & perceptual image hashes
    ver_jpeg = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents/{slots[2]['document_id']}/versions",
        headers=hdr_owner,
    )
    assert ver_jpeg.status_code == 200
    jpeg_v = ver_jpeg.json()["items"][0]
    assert jpeg_v["upload_status"] == "validated"
    assert len(jpeg_v["image_phash"]) == 16
    assert len(jpeg_v["image_dhash"]) == 16

    ver_pdf = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents/{slots[0]['document_id']}/versions",
        headers=hdr_owner,
    )
    assert ver_pdf.json()["items"][0]["word_count"] > 0

    # Campaign live stats reflect real uploaded documents
    cal = await client.get(
        "/api/v1/calendar/events",
        headers=hdr_owner,
        params={
            "workspace_id": ws_id,
            "start": (now - timedelta(days=1)).date().isoformat(),
            "end": (now + timedelta(days=7)).date().isoformat(),
        },
    )
    assert cal.status_code == 200
    assert cal.json()["items"][0]["stats"]["total_documents"] == 3

    # Also test malicious payloads get rejected in worker and deleted from RustFS
    malicious_cases = [
        (
            "bomb.docx",
            "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            make_docx_zip_bomb(),
        ),
        ("js.pdf", "application/pdf", make_pdf_with_active_token(b"/JavaScript")),
        ("poly.pdf", "application/pdf", make_pdf_zip_polyglot()),
    ]
    for fname, mime, payload in malicious_cases:
        m_init = await client.post(
            f"/api/v1/workspaces/{ws_id}/documents/upload-init",
            headers=hdr_owner,
            json={"files": [{"filename": fname, "content_type": mime, "size_bytes": len(payload)}]},
        )
        assert m_init.status_code == 201
        m_slot = m_init.json()["items"][0]
        await _upload_via_slot(
            client, headers=hdr_owner, ws_id=ws_id, slot=m_slot, payload_bytes=payload
        )
        res = await process_document_version_validation(
            version_id=uuid.UUID(str(m_slot["version_id"])),
            session_factory=factory,
            storage=storage,
            settings=settings,
        )
        assert res == "failed"
        async with factory() as session:
            ver_row = await session.get(DocumentVersion, uuid.UUID(str(m_slot["version_id"])))
            assert ver_row is not None
            assert ver_row.upload_status == "failed"
            assert ver_row.validation_error
            assert (await storage.head_object(ver_row.object_key)) is None


@pytest.mark.asyncio
async def test_phase7_dedupe_isolation_campaign_deadlines_and_versions_race(
    phase7_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Enforce SHA-256 dedupe rules, cross-author reviewer visibility, deadlines, & v2 race."""
    client, factory, storage, settings, _ = phase7_env
    _, _, hdr_rev = await _provision_user(client, factory, settings, prefix="rev_dedupe")
    uid_a, _, hdr_a = await _provision_user(client, factory, settings, prefix="auth_a")
    uid_b, _, hdr_b = await _provision_user(client, factory, settings, prefix="auth_b")
    uid_adm, _, hdr_adm = await _provision_user(
        client, factory, settings, prefix="adm_dedupe", system_role="admin"
    )

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_rev,
        json={"name": "WS Dedupe", "workspace_type": "department"},
    )
    ws_id = str(ws_resp.json()["id"])
    await _add_member(factory, ws_id=uuid.UUID(ws_id), user_id=uid_a, role="author")
    await _add_member(factory, ws_id=uuid.UUID(ws_id), user_id=uid_b, role="author")
    await _add_member(factory, ws_id=uuid.UUID(ws_id), user_id=uid_adm, role="reviewer")

    now = datetime.now(UTC)
    # Late-allowed campaign (deadline already passed, end_at still in future)
    camp_late = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_rev,
        json={
            "title": "Late Window Open",
            "status": "open",
            "start_at": (now - timedelta(days=5)).isoformat(),
            "deadline": (now - timedelta(hours=2)).isoformat(),
            "end_at": (now + timedelta(days=2)).isoformat(),
            "allow_late_submission": True,
            "allowed_mime_types": ["application/pdf"],
            "max_file_size_mb": 2,
            "max_files_per_submission": 2,
            "allow_resubmission": True,
            "max_resubmissions": 3,
        },
    )
    assert camp_late.status_code == 201
    camp_id = str(camp_late.json()["id"])

    # Campaign policy blocks: bad MIME, oversized >2MB, >2 files
    bad_mime = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_a,
        json={
            "campaign_id": camp_id,
            "files": [{"filename": "img.jpg", "content_type": "image/jpeg", "size_bytes": 500}],
        },
    )
    assert bad_mime.status_code == 400
    assert bad_mime.json()["error"]["code"] == "DOCUMENT_MIME_NOT_ALLOWED"

    too_big = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_a,
        json={
            "campaign_id": camp_id,
            "files": [
                {
                    "filename": "big.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": 3 * 1024 * 1024,
                }
            ],
        },
    )
    assert too_big.status_code == 400
    assert too_big.json()["error"]["code"] == "DOCUMENT_SIZE_EXCEEDED"

    # Author A uploads PDF v1 -> late flag True + validated
    shared_pdf = make_valid_pdf(page_count=1, embed_image=False)
    init_a1 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_a,
        json={
            "campaign_id": camp_id,
            "files": [
                {
                    "filename": "SharedEssay.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(shared_pdf),
                }
            ],
        },
    )
    slot_a1 = init_a1.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_a, ws_id=ws_id, slot=slot_a1, payload_bytes=shared_pdf
    )
    assert (
        await process_document_version_validation(
            version_id=uuid.UUID(str(slot_a1["version_id"])),
            session_factory=factory,
            storage=storage,
            settings=settings,
        )
        == "validated"
    )

    doc_a_detail = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents/{slot_a1['document_id']}",
        headers=hdr_a,
    )
    assert doc_a_detail.status_code == 200
    assert doc_a_detail.json()["is_late"] is True

    # Author A submits identical PDF again -> BLOCKED with DUPLICATE_SUBMISSION_BY_SAME_AUTHOR
    init_a_dup = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_a,
        json={
            "campaign_id": camp_id,
            "files": [
                {
                    "filename": "ResubmitIdentical.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(shared_pdf),
                }
            ],
        },
    )
    slot_a_dup = init_a_dup.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_a, ws_id=ws_id, slot=slot_a_dup, payload_bytes=shared_pdf
    )
    assert (
        await process_document_version_validation(
            version_id=uuid.UUID(str(slot_a_dup["version_id"])),
            session_factory=factory,
            storage=storage,
            settings=settings,
        )
        == "failed"
    )
    async with factory() as session:
        dup_v = await session.get(DocumentVersion, uuid.UUID(str(slot_a_dup["version_id"])))
        assert dup_v is not None
        assert dup_v.validation_error == "DUPLICATE_SUBMISSION_BY_SAME_AUTHOR"
        assert (await storage.head_object(dup_v.object_key)) is None

    # Author B uploads exact same PDF -> ACCEPTED with cross_author_duplicate, distinct S3 key
    init_b = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_b,
        json={
            "campaign_id": camp_id,
            "files": [
                {
                    "filename": "AuthB_Copy.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(shared_pdf),
                }
            ],
        },
    )
    slot_b = init_b.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_b, ws_id=ws_id, slot=slot_b, payload_bytes=shared_pdf
    )
    assert (
        await process_document_version_validation(
            version_id=uuid.UUID(str(slot_b["version_id"])),
            session_factory=factory,
            storage=storage,
            settings=settings,
        )
        == "validated"
    )

    async with factory() as session:
        va = await session.get(DocumentVersion, uuid.UUID(str(slot_a1["version_id"])))
        vb = await session.get(DocumentVersion, uuid.UUID(str(slot_b["version_id"])))
        assert va is not None and vb is not None
        assert va.sha256 == vb.sha256
        assert va.object_key != vb.object_key  # Independent physical objects

    # Author B sees has_cross_author_duplicate=None; Reviewer sees True!
    b_list = await client.get(f"/api/v1/workspaces/{ws_id}/documents", headers=hdr_b)
    assert b_list.status_code == 200
    assert len(b_list.json()["items"]) == 1
    assert b_list.json()["items"][0]["has_cross_author_duplicate"] is None

    rev_list = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents",
        headers=hdr_rev,
        params={"has_duplicate": "true"},
    )
    assert rev_list.status_code == 200
    assert len(rev_list.json()["items"]) == 1
    assert rev_list.json()["items"][0]["has_cross_author_duplicate"] is True

    # Presigned GET download returns exact original bytes
    dl_meta = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents/{slot_b['document_id']}/versions/{slot_b['version_id']}/download",
        headers=hdr_b,
    )
    assert dl_meta.status_code == 200
    dl_edge, dl_host = _route_through_edge(str(dl_meta.json()["download_url"]))
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        dl_bytes = await edge_client.get(dl_edge, headers={"Host": dl_host})
        assert dl_bytes.status_code == 200
        assert dl_bytes.content == shared_pdf

    # Concurrent v2/v3 creation via FOR UPDATE produces unique monotonic version numbers
    doc_b_id = str(slot_b["document_id"])
    r1, r2 = await asyncio.gather(
        client.post(
            f"/api/v1/workspaces/{ws_id}/documents/{doc_b_id}/versions",
            headers=hdr_b,
            json={"filename": "v2_a.pdf", "content_type": "application/pdf", "size_bytes": 500},
        ),
        client.post(
            f"/api/v1/workspaces/{ws_id}/documents/{doc_b_id}/versions",
            headers=hdr_b,
            json={"filename": "v2_b.pdf", "content_type": "application/pdf", "size_bytes": 500},
        ),
    )
    assert {r1.status_code, r2.status_code} == {201}
    assert {r1.json()["version_no"], r2.json()["version_no"]} == {2, 3}

    # 3rd resubmission (v4) succeeds within max_resubmissions=3; 4th resubmission (v5) is blocked
    r4 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_b_id}/versions",
        headers=hdr_b,
        json={"filename": "v4.pdf", "content_type": "application/pdf", "size_bytes": 500},
    )
    assert r4.status_code == 201
    assert r4.json()["version_no"] == 4

    r5 = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_b_id}/versions",
        headers=hdr_b,
        json={"filename": "v5.pdf", "content_type": "application/pdf", "size_bytes": 500},
    )
    assert r5.status_code == 409
    assert r5.json()["error"]["code"] == "MAX_RESUBMISSIONS_REACHED"

    # Admin reads Author B document -> recorded in immutable audit_logs
    adm_read = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_b_id}",
        headers=hdr_adm,
    )
    assert adm_read.status_code == 200
    async with factory() as session:
        audit_rows = (
            (
                await session.execute(
                    select(AuditLog).where(
                        AuditLog.actor_user_id == uid_adm,
                        AuditLog.resource_id == uuid.UUID(doc_b_id),
                    )
                )
            )
            .scalars()
            .all()
        )
        assert len(audit_rows) >= 1


@pytest.mark.asyncio
async def test_phase7_folders_cte_search_clipboard_trash_and_cron_purge(
    phase7_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
    ],
) -> None:
    """Verify folder cycle/depth guards, SQLi search safety, S3 copy, Trash restore & cron."""
    client, factory, storage, settings, _ = phase7_env
    _, _, hdr_rev = await _provision_user(client, factory, settings, prefix="rev_fold")
    uid_auth, _, hdr_auth = await _provision_user(client, factory, settings, prefix="auth_fold")
    _, _, hdr_outsider = await _provision_user(client, factory, settings, prefix="outsider")

    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_rev,
        json={"name": "WS Folders", "workspace_type": "department"},
    )
    ws_id = str(ws_resp.json()["id"])
    await _add_member(factory, ws_id=uuid.UUID(ws_id), user_id=uid_auth, role="author")

    # Build depth 0..5 chain, reject depth 6
    parent_id: str | None = None
    folder_ids: list[str] = []
    for d in range(6):
        f_resp = await client.post(
            f"/api/v1/workspaces/{ws_id}/folders",
            headers=hdr_rev,
            json={"name": f"Level_{d}", "parent_id": parent_id},
        )
        assert f_resp.status_code == 201
        assert f_resp.json()["depth"] == d
        parent_id = str(f_resp.json()["id"])
        folder_ids.append(parent_id)

    depth_6 = await client.post(
        f"/api/v1/workspaces/{ws_id}/folders",
        headers=hdr_rev,
        json={"name": "TooDeep", "parent_id": parent_id},
    )
    assert depth_6.status_code == 400
    assert depth_6.json()["error"]["code"] == "FOLDER_MAX_DEPTH_EXCEEDED"

    # CTE Cycle guard: moving root Level_0 under Level_2 must fail 400
    cyc = await client.patch(
        f"/api/v1/workspaces/{ws_id}/folders/{folder_ids[0]}",
        headers=hdr_rev,
        json={"parent_id": folder_ids[2]},
    )
    assert cyc.status_code == 400
    assert cyc.json()["error"]["code"] == "FOLDER_CYCLE_DETECTED"

    # Author cannot delete Reviewer folder; Outsider gets 404 anti-IDOR
    forbid_del = await client.delete(
        f"/api/v1/workspaces/{ws_id}/folders/{folder_ids[5]}",
        headers=hdr_auth,
    )
    assert forbid_del.status_code == 403
    idor = await client.get(f"/api/v1/workspaces/{ws_id}/documents", headers=hdr_outsider)
    assert idor.status_code == 404

    # Upload real PDF into folder_ids[0], test tag, SQLi search & invalid sort
    tag_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/tags",
        headers=hdr_rev,
        json={"name": "Important", "color": "amber"},
    )
    tag_id = str(tag_resp.json()["id"])

    pdf_bytes = make_valid_pdf(page_count=1, embed_image=False)
    init_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/upload-init",
        headers=hdr_auth,
        json={
            "folder_id": folder_ids[0],
            "files": [
                {
                    "title": "BaoCao_LichSu_2026",
                    "filename": "report.pdf",
                    "content_type": "application/pdf",
                    "size_bytes": len(pdf_bytes),
                }
            ],
        },
    )
    slot = init_res.json()["items"][0]
    await _upload_via_slot(
        client, headers=hdr_auth, ws_id=ws_id, slot=slot, payload_bytes=pdf_bytes
    )
    await process_document_version_validation(
        version_id=uuid.UUID(str(slot["version_id"])),
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    doc_id = str(slot["document_id"])

    await client.patch(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_id}",
        headers=hdr_rev,
        json={"tag_ids": [tag_id]},
    )

    # SQLi string in search q does not crash; invalid sort returns 422
    sqli = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents",
        headers=hdr_auth,
        params={"q": "%'; DROP TABLE documents;--"},
    )
    assert sqli.status_code == 200
    assert sqli.json()["total"] == 0

    bad_sort = await client.get(
        f"/api/v1/workspaces/{ws_id}/documents",
        headers=hdr_auth,
        params={"sort": "id; DROP TABLE documents"},
    )
    assert bad_sort.status_code == 422

    # Clipboard COPY clones S3 object to independent key; purging original preserves copy
    copy_res = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/clipboard",
        headers=hdr_auth,
        json={
            "action": "copy",
            "document_ids": [doc_id],
            "target_folder_id": None,
        },
    )
    assert copy_res.status_code == 200
    copied_doc_id = str(copy_res.json()["items"][0]["id"])
    assert copied_doc_id != doc_id

    # Move original into Trash -> verify in Trash -> Purge Permanently
    trashed = await client.delete(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_id}",
        headers=hdr_auth,
    )
    assert trashed.status_code == 200
    assert trashed.json()["purge_after"] is not None

    async with factory() as session:
        orig_ver = (
            await session.execute(
                select(DocumentVersion).where(DocumentVersion.document_id == uuid.UUID(doc_id))
            )
        ).scalar_one()
        copy_ver = (
            await session.execute(
                select(DocumentVersion).where(
                    DocumentVersion.document_id == uuid.UUID(copied_doc_id)
                )
            )
        ).scalar_one()
        orig_key = orig_ver.object_key
        copy_key = copy_ver.object_key
        assert orig_key != copy_key

    purge_res = await client.delete(
        f"/api/v1/workspaces/{ws_id}/trash/{doc_id}/purge",
        headers=hdr_rev,
    )
    assert purge_res.status_code == 204
    assert (await storage.head_object(orig_key)) is None
    assert (await storage.head_object(copy_key)) is not None

    # Restore within retention & block restore after purge_after expiry; test cron idempotence
    copy_trash = await client.delete(
        f"/api/v1/workspaces/{ws_id}/documents/{copied_doc_id}",
        headers=hdr_auth,
    )
    assert copy_trash.status_code == 200

    restored = await client.post(
        f"/api/v1/workspaces/{ws_id}/trash/{copied_doc_id}/restore",
        headers=hdr_auth,
    )
    assert restored.status_code == 200
    assert restored.json()["deleted_at"] is None

    # Now finalize doc -> verify modification/trash blocked with 409 SUBMISSION_FINALIZED
    async with factory() as session:
        d_row = await session.get(Document, uuid.UUID(copied_doc_id))
        assert d_row is not None
        d_row.is_final = True
        await session.commit()

    fin_trash = await client.delete(
        f"/api/v1/workspaces/{ws_id}/documents/{copied_doc_id}",
        headers=hdr_auth,
    )
    assert fin_trash.status_code == 409
    assert fin_trash.json()["error"]["code"] == "SUBMISSION_FINALIZED"

    # Unfinalize, soft delete with expired purge_after -> restore blocked + cron cleans up
    async with factory() as session:
        d_row = await session.get(Document, uuid.UUID(copied_doc_id))
        assert d_row is not None
        d_row.is_final = False
        d_row.deleted_at = datetime.now(UTC) - timedelta(days=31)
        d_row.purge_after = datetime.now(UTC) - timedelta(minutes=5)
        await session.commit()

    expired_restore = await client.post(
        f"/api/v1/workspaces/{ws_id}/trash/{copied_doc_id}/restore",
        headers=hdr_auth,
    )
    assert expired_restore.status_code == 409
    assert expired_restore.json()["error"]["code"] == "TRASH_ITEM_EXPIRED"

    cron_1 = await run_scheduled_trash_purge(
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert cron_1["purged_documents"] == 1
    assert (await storage.head_object(copy_key)) is None

    cron_2 = await run_scheduled_trash_purge(
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert cron_2["purged_documents"] == 0
