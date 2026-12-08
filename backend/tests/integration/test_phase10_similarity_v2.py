"""Integration tests for Phase 10 isolated similarity, reference library, privacy & 1k benchmark."""

from __future__ import annotations

import asyncio
import hashlib
import io
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import cast

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from PIL import Image, ImageDraw
from sqlalchemy import insert, select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.core.security import PasswordService
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import (
    Analysis,
    AnalysisSignal,
    Document,
    DocumentFingerprint,
    DocumentVersion,
    Job,
    User,
    WorkspaceMember,
)
from app.services.deepseek import FakeDeepSeekClient
from app.services.queue import JobQueueService
from app.services.storage import StorageService
from app.similarity import build_winnowing_fingerprints, tokenize_vietnamese_document
from app.workers.document_task import process_document_version_validation
from app.workers.reference_task import process_reference_index
from app.workers.scan_task import process_document_scan
from app.workers.similarity_task import process_similarity_check
from tests.integration.test_phase8_jobs_sse_notifications import (
    _RecordingJobQueue,
    _route_through_edge,
)
from tests.integration.test_phase9_ai_core_v2 import _make_rich_docx

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
PHASE10_TEST_DB = "aidetector_phase10_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
STRONG_PW = "Phase10StrongPass!2026#VN"
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"


def _make_distinct_image_bytes(seed_offset: int, *, fmt: str = "PNG") -> bytes:
    img = Image.new("RGB", (256, 256), color=(235, 238, 242))
    draw = ImageDraw.Draw(img)
    draw.rectangle([20 + seed_offset, 25, 130, 195], fill=(20, 60, 180))
    draw.ellipse([140, 55, 230, 210], fill=(210, 45, 55))
    buf = io.BytesIO()
    if fmt == "JPEG":
        img.resize((224, 224)).save(buf, format="JPEG", quality=82)
    else:
        img.save(buf, format="PNG")
    return buf.getvalue()


def _run_alembic_phase10(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = PHASE10_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_phase10_db(*, create: bool) -> None:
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
            PHASE10_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{PHASE10_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{PHASE10_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def phase10_db() -> Iterator[str]:
    """Verify reversible `0011_phase10_similarity <-> 0010_phase9_ai_core_v2` migration."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker stack to run Phase 10 tests")

    asyncio.run(_manage_phase10_db(create=True))
    _run_alembic_phase10("upgrade", "head")
    _run_alembic_phase10("downgrade", "0010_phase9_ai_core_v2")
    _run_alembic_phase10("upgrade", "head")
    try:
        yield PHASE10_TEST_DB
    finally:
        asyncio.run(_manage_phase10_db(create=False))


def _phase10_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": PHASE10_TEST_DB,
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
        "analyses_rerun_rate_limit": 50,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


@pytest_asyncio.fixture
async def phase10_env(
    phase10_db: str,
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
    """Provide API client, Postgres session factory, Redis DB 10, StorageService & FakeQueue."""
    settings = _phase10_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=phase10_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=10)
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


async def _create_user(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    *,
    prefix: str,
    system_role: str = "user",
    client_ip: str = "198.51.100.10",
) -> tuple[uuid.UUID, dict[str, str]]:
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
    return uid, {"Authorization": f"Bearer {token}", "X-Forwarded-For": client_ip}


async def _create_workspace_and_campaign(
    client: httpx.AsyncClient,
    factory: async_sessionmaker[AsyncSession],
    *,
    hdr_owner: dict[str, str],
    members: list[tuple[uuid.UUID, str]],
    similarity_flag_threshold: int = 40,
    similarity_exclude_quotes: bool = False,
    similarity_exclude_references: bool = False,
    similarity_author_visible: bool = True,
    allow_cross_workspace_matching: bool = False,
) -> tuple[str, str]:
    ws_resp = await client.post(
        "/api/v1/workspaces",
        headers=hdr_owner,
        json={"name": f"WS P10 {uuid.uuid4().hex[:5]}", "workspace_type": "department"},
    )
    assert ws_resp.status_code == 201
    ws_id = str(ws_resp.json()["id"])

    if allow_cross_workspace_matching:
        upd = await client.patch(
            f"/api/v1/workspaces/{ws_id}",
            headers=hdr_owner,
            json={"allow_cross_workspace_matching": True},
        )
        assert upd.status_code == 200

    async with factory() as session:
        for uid, role in members:
            session.add(
                WorkspaceMember(
                    workspace_id=uuid.UUID(ws_id), user_id=uid, role=role, is_owner=False
                )
            )
        await session.commit()

    now = datetime.now(UTC)
    cmp_resp = await client.post(
        f"/api/v1/workspaces/{ws_id}/campaigns",
        headers=hdr_owner,
        json={
            "title": f"Campaign P10 {uuid.uuid4().hex[:5]}",
            "status": "open",
            "start_at": (now - timedelta(days=1)).isoformat(),
            "deadline": (now + timedelta(days=5)).isoformat(),
            "end_at": (now + timedelta(days=7)).isoformat(),
            "allowed_mime_types": [
                "image/jpeg",
                "image/png",
                "application/pdf",
                _DOCX_MIME,
            ],
            "auto_scan": True,
            "ai_flag_threshold": 90,
            "similarity_flag_threshold": similarity_flag_threshold,
            "similarity_exclude_quotes": similarity_exclude_quotes,
            "similarity_exclude_references": similarity_exclude_references,
            "similarity_author_visible": similarity_author_visible,
            "allow_resubmission": True,
            "max_resubmissions": 10,
        },
    )
    assert cmp_resp.status_code == 201, cmp_resp.text
    return ws_id, str(cmp_resp.json()["id"])


async def _upload_validate_and_scan_all(
    client: httpx.AsyncClient,
    *,
    factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    redis: object,
    fake_queue: _RecordingJobQueue,
    ws_id: str,
    campaign_id: str,
    headers: dict[str, str],
    filename: str,
    content_type: str,
    payload: bytes,
    document_id: str | None = None,
) -> tuple[str, str]:
    if document_id is None:
        init_r = await client.post(
            f"/api/v1/workspaces/{ws_id}/documents/upload-init",
            headers=headers,
            json={
                "campaign_id": campaign_id,
                "files": [
                    {
                        "filename": filename,
                        "content_type": content_type,
                        "size_bytes": len(payload),
                    }
                ],
            },
        )
        assert init_r.status_code == 201, init_r.text
        slot = init_r.json()["items"][0]
        doc_id = str(slot["document_id"])
        ver_id = str(slot["version_id"])
        put_url = str(slot["upload_url"])
        put_headers = dict(slot["headers"])
    else:
        init_v = await client.post(
            f"/api/v1/workspaces/{ws_id}/documents/{document_id}/versions",
            headers=headers,
            json={
                "filename": filename,
                "content_type": content_type,
                "size_bytes": len(payload),
            },
        )
        assert init_v.status_code == 201, init_v.text
        vbody = init_v.json()
        doc_id = document_id
        ver_id = str(vbody["version_id"])
        put_url = str(vbody["upload_url"])
        put_headers = dict(vbody["headers"])

    edge_url, pub_host = _route_through_edge(put_url)
    async with httpx.AsyncClient(verify=False) as edge:  # noqa: S501
        put_r = await edge.put(edge_url, content=payload, headers={**put_headers, "Host": pub_host})
        assert put_r.status_code in (200, 201, 204)

    comp = await client.post(
        f"/api/v1/workspaces/{ws_id}/documents/{doc_id}/versions/complete",
        headers=headers,
        json={"version_id": ver_id},
    )
    assert comp.status_code == 202

    val_res = await process_document_version_validation(
        version_id=uuid.UUID(ver_id),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
    )
    assert val_res == "validated"

    scan_res = await process_document_scan(
        version_id=uuid.UUID(ver_id),
        session_factory=factory,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        storage=storage,
        deepseek_client=FakeDeepSeekClient(),
    )
    assert scan_res == "completed"

    # Verify scan_task automatically queued similarity_check_job for run_no == 1
    sim_jobs = [
        j
        for j in fake_queue.jobs
        if j.job_type == "similarity_check_job" and j.args and str(j.args[0]) == ver_id
    ]
    assert len(sim_jobs) >= 1

    sim_res = await process_similarity_check(
        version_id=uuid.UUID(ver_id),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
    )
    assert sim_res == "completed"
    return doc_id, ver_id


@pytest.mark.asyncio
async def test_phase10_end_to_end_self_exclusion_privacy_citations_compare_and_trash_purge(
    phase10_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify chain scan->similarity, privacy mask, citations, compare & trash cleanup."""
    client, factory, storage, settings, fake_queue, redis = phase10_env
    _, hdr_rev = await _create_user(
        client, factory, settings, prefix="p10_rev", client_ip="198.51.100.1"
    )
    a1_id, hdr_a1 = await _create_user(
        client, factory, settings, prefix="p10_a1", client_ip="198.51.100.2"
    )
    a2_id, hdr_a2 = await _create_user(
        client, factory, settings, prefix="p10_a2", client_ip="198.51.100.3"
    )
    outsider_id, hdr_out = await _create_user(
        client, factory, settings, prefix="p10_out", client_ip="198.51.100.4"
    )
    del outsider_id

    ws_id, cmp_id = await _create_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev,
        members=[(a1_id, "author"), (a2_id, "author")],
        similarity_flag_threshold=40,
    )

    shared_para = (
        "Hệ thống đánh giá tương đồng văn bản sử dụng năm từ liên tiếp kết hợp winnowing "
        "cửa sổ bốn để đảm bảo phát hiện mọi đoạn sao chép dài từ tám từ trở lên."
    )
    doc_src_bytes = _make_rich_docx(
        [shared_para, "Phần kết luận bổ sung thông tin riêng của tác giả thứ nhất."]
    )
    doc1_id, _ = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_a1,
        filename="author1.docx",
        content_type=_DOCX_MIME,
        payload=doc_src_bytes,
    )

    # Author 2 submits matching v1 (>=40% similarity) -> flagged + AI isolated!
    doc2_v1_bytes = _make_rich_docx([shared_para, "Câu ngắn thêm vào cuối bài."])
    doc2_id, doc2_v1_id = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_a2,
        filename="author2_v1.docx",
        content_type=_DOCX_MIME,
        payload=doc2_v1_bytes,
    )

    # Reviewer inspects unmasked submission match
    rev_sim = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity", headers=hdr_rev
    )
    assert rev_sim.status_code == 200, rev_sim.text
    r_data = rev_sim.json()
    assert r_data["similarity_score"] >= 60.0
    assert r_data["effective_similarity_score"] == r_data["similarity_score"]
    assert r_data["flagged_by_similarity"] is True
    assert len(r_data["matches"]) == 1
    match_sub = r_data["matches"][0]
    assert match_sub["matched_source_type"] == "submission"
    assert match_sub["is_masked"] is False
    assert match_sub["matched_document_id"] == doc1_id
    match_id = str(match_sub["id"])

    # Verify AI score isolation & document status flagged
    async with factory() as session:
        d2_row = await session.get(Document, uuid.UUID(doc2_id))
        a2_row = (
            await session.execute(
                select(Analysis).where(Analysis.document_version_id == uuid.UUID(doc2_v1_id))
            )
        ).scalar_one()
        a2_signals = (
            (
                await session.execute(
                    select(AnalysisSignal).where(AnalysisSignal.analysis_id == a2_row.id)
                )
            )
            .scalars()
            .all()
        )
        assert d2_row is not None and d2_row.submission_status == "flagged"
        assert "manipulation_probability" not in r_data
        assert all("manipulation" not in s.signal_name for s in a2_signals)

    # Author 2 sees masked identity for Author 1's submission & 403 on source-preview
    a2_sim = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity", headers=hdr_a2
    )
    assert a2_sim.status_code == 200
    a2_match = a2_sim.json()["matches"][0]
    assert a2_match["is_masked"] is True
    assert a2_match["matched_source_id"] is None
    assert a2_match["matched_document_id"] is None
    assert "Một bài nộp khác" in a2_match["display_label"]
    assert a2_match["matched_spans"][0]["target_snippet"] is None

    prev_a2 = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/matches/{match_id}/source-preview",
        headers=hdr_a2,
    )
    assert prev_a2.status_code == 403

    # Reviewer gets 200 source-preview & Outsider gets 404 anti-IDOR
    prev_rev = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/matches/{match_id}/source-preview",
        headers=hdr_rev,
    )
    assert prev_rev.status_code == 200
    assert shared_para[:25] in prev_rev.json()["target_text"]
    assert (
        await client.get(
            f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity", headers=hdr_out
        )
    ).status_code == 404

    # Author (403) & Outsider (404) cannot toggle citations; Reviewer accepts -> effective 0%
    cite_a2 = await client.patch(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/matches/{match_id}/citation",
        headers=hdr_a2,
        json={"accepted_citation": True},
    )
    assert cite_a2.status_code == 403
    cite_out = await client.patch(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/matches/{match_id}/citation",
        headers=hdr_out,
        json={"accepted_citation": True},
    )
    assert cite_out.status_code == 404

    # Reviewer accepts citation -> effective score drops to 0 while raw stays >=60%
    cite_r = await client.patch(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/matches/{match_id}/citation",
        headers=hdr_rev,
        json={"accepted_citation": True, "citation_note": "Valid rubric passage"},
    )
    assert cite_r.status_code == 200
    assert cite_r.json()["accepted_citation"] is True
    assert cite_r.json()["effective_similarity_score"] == 0.0

    # Author 2 submits v2 containing a DIFFERENT unique text + mild partial quote of v1:
    # must NOT match v1 of same document (`doc2_id`), only check other docs!
    doc2_v2_bytes = _make_rich_docx(
        [
            "Nội dung hoàn toàn mới do tác giả hai biên soạn cho phiên bản cập nhật số hai.",
            "Câu ngắn thêm vào cuối bài với số liệu thực tế tự thu thập trong phòng thí nghiệm.",
        ]
    )
    _, doc2_v2_id = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_id,
        campaign_id=cmp_id,
        headers=hdr_a2,
        filename="author2_v2.docx",
        content_type=_DOCX_MIME,
        payload=doc2_v2_bytes,
        document_id=doc2_id,
    )
    v2_sim = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v2_id}/similarity", headers=hdr_rev
    )
    assert v2_sim.status_code == 200
    assert v2_sim.json()["similarity_score"] == 0.0
    assert v2_sim.json()["self_version_count"] >= 1

    # Compare endpoint now includes real similarity_v1, similarity_v2 & delta_similarity!
    cmp_res = await client.get(
        f"/api/v1/documents/{doc2_id}/compare?v1={doc2_v1_id}&v2={doc2_v2_id}",
        headers=hdr_rev,
    )
    assert cmp_res.status_code == 200
    cmp_json = cmp_res.json()
    assert cmp_json["similarity_v1"] == r_data["similarity_score"]
    assert cmp_json["similarity_v2"] == 0.0
    assert cmp_json["delta_similarity"] == round(0.0 - r_data["similarity_score"], 2)

    # Permanent delete doc1 -> Trash purge -> fingerprints deleted & rerun scores 0%!
    assert (
        await client.delete(f"/api/v1/workspaces/{ws_id}/documents/{doc1_id}", headers=hdr_rev)
    ).status_code == 200
    assert (
        await client.delete(f"/api/v1/workspaces/{ws_id}/trash/{doc1_id}/purge", headers=hdr_rev)
    ).status_code == 204

    async with factory() as session:
        left_fps = (
            (
                await session.execute(
                    select(DocumentFingerprint).where(
                        DocumentFingerprint.document_id == uuid.UUID(doc1_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert left_fps == []

    # Trigger rerun -> run_no == 2 -> scores 0.0% because purged doc1 no longer in corpus!
    rerun_r = await client.post(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity/rerun",
        headers=hdr_rev,
        json={"output_language": "vi"},
    )
    assert rerun_r.status_code == 202
    assert rerun_r.json()["run_no"] == 2
    assert (
        await process_similarity_check(
            version_id=uuid.UUID(doc2_v1_id),
            session_factory=factory,
            storage=storage,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
        )
        == "completed"
    )
    run2 = await client.get(
        f"/api/v1/documents/{doc2_id}/versions/{doc2_v1_id}/similarity?run_no=2", headers=hdr_rev
    )
    assert run2.status_code == 200
    assert run2.json()["similarity_score"] == 0.0


@pytest.mark.asyncio
async def test_phase10_reference_library_rbac_cross_workspace_and_image_similarity(
    phase10_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Verify Reference RBAC/S3 cleanup, strict cross-workspace masking & image matching."""
    client, factory, storage, settings, fake_queue, redis = phase10_env
    _, hdr_rev_a = await _create_user(
        client, factory, settings, prefix="p10_ra", client_ip="198.51.100.21"
    )
    a_auth_id, hdr_a_auth = await _create_user(
        client, factory, settings, prefix="p10_aa", client_ip="198.51.100.22"
    )
    _, hdr_rev_b = await _create_user(
        client, factory, settings, prefix="p10_rb", client_ip="198.51.100.23"
    )
    b_auth_id, hdr_b_auth = await _create_user(
        client, factory, settings, prefix="p10_ba", client_ip="198.51.100.24"
    )

    # WS A enables cross-workspace; WS B initially does NOT!
    ws_a, cmp_a = await _create_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev_a,
        members=[(a_auth_id, "author")],
        similarity_flag_threshold=20,
        allow_cross_workspace_matching=True,
    )
    ws_b, cmp_b = await _create_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev_b,
        members=[(b_auth_id, "author")],
        allow_cross_workspace_matching=False,
    )

    # RBAC on Reference Library: Author gets 403, Outsider gets 404
    assert (
        await client.get(f"/api/v1/workspaces/{ws_a}/references", headers=hdr_a_auth)
    ).status_code == 403
    assert (
        await client.get(f"/api/v1/workspaces/{ws_a}/references", headers=hdr_rev_b)
    ).status_code == 404

    # Reviewer A uploads Reference DOCX & indexes it
    ref_clause = (
        "Khai phá mẫu phổ biến trên đồ thị giao dịch tài chính bằng thuật toán phân tán "
        "hiệu năng cao."
    )
    ref_bytes = _make_rich_docx([ref_clause, "Tài liệu tham khảo chuẩn mực nội bộ."])
    ref_init = await client.post(
        f"/api/v1/workspaces/{ws_a}/references/upload-init",
        headers=hdr_rev_a,
        json={
            "title": "Giáo trình Đồ thị Phân tán 2026",
            "source_label": "Khoa KHMT",
            "original_filename": "ref_graph.docx",
            "mime_type": _DOCX_MIME,
            "size_bytes": len(ref_bytes),
        },
    )
    assert ref_init.status_code == 201
    ref_id = str(ref_init.json()["reference_id"])
    r_url, r_host = _route_through_edge(str(ref_init.json()["upload_url"]))
    async with httpx.AsyncClient(verify=False) as edge:  # noqa: S501
        put_ref = await edge.put(
            r_url, content=ref_bytes, headers={**ref_init.json()["headers"], "Host": r_host}
        )
        assert put_ref.status_code in (200, 201, 204)

    assert (
        await client.post(
            f"/api/v1/workspaces/{ws_a}/references/{ref_id}/complete",
            headers=hdr_rev_a,
            json={},
        )
    ).status_code == 202
    assert (
        await process_reference_index(
            reference_id=uuid.UUID(ref_id),
            session_factory=factory,
            storage=storage,
            settings=settings,
            redis=redis,  # type: ignore[arg-type]
            queue=cast(JobQueueService, fake_queue),
        )
        == "indexed"
    )

    # WS B uploads partner submission while WS B has cross_workspace=False (no leak!)
    cross_clause = (
        "Chuỗi dữ liệu đặc trưng từ phòng nghiên cứu đối tác thuộc workspace B cần được bảo vệ kín."
    )
    await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_b,
        campaign_id=cmp_b,
        headers=hdr_b_auth,
        filename="ws_b_paper.docx",
        content_type=_DOCX_MIME,
        payload=_make_rich_docx([cross_clause]),
    )

    doc_a_id, doc_a_vid = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_a,
        campaign_id=cmp_a,
        headers=hdr_a_auth,
        filename="ws_a_paper.docx",
        content_type=_DOCX_MIME,
        payload=_make_rich_docx([ref_clause, cross_clause]),
    )

    sim_single = (
        await client.get(
            f"/api/v1/documents/{doc_a_id}/versions/{doc_a_vid}/similarity", headers=hdr_rev_a
        )
    ).json()
    src_types_single = {m["matched_source_type"] for m in sim_single["matches"]}
    assert "reference" in src_types_single
    assert "cross_workspace" not in src_types_single

    # Enable cross_workspace on WS B as well -> rerun on WS A now detects masked cross_workspace!
    assert (
        await client.patch(
            f"/api/v1/workspaces/{ws_b}",
            headers=hdr_rev_b,
            json={"allow_cross_workspace_matching": True},
        )
    ).status_code == 200
    assert (
        await client.post(
            f"/api/v1/documents/{doc_a_id}/versions/{doc_a_vid}/similarity/rerun",
            headers=hdr_rev_a,
            json={},
        )
    ).status_code == 202
    await process_similarity_check(
        version_id=uuid.UUID(doc_a_vid),
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
    )

    sim_dual = (
        await client.get(
            f"/api/v1/documents/{doc_a_id}/versions/{doc_a_vid}/similarity?run_no=2",
            headers=hdr_rev_a,
        )
    ).json()
    cross_matches = [
        m for m in sim_dual["matches"] if m["matched_source_type"] == "cross_workspace"
    ]
    assert len(cross_matches) == 1
    cm = cross_matches[0]
    assert cm["is_masked"] is True
    assert cm["matched_source_id"] is None
    assert cm["matched_document_id"] is None
    assert "workspace đối tác" in cm["display_label"].lower()
    assert cm["matched_spans"][0]["target_snippet"] is None
    assert cm["matched_spans"][0]["target_start"] is None

    # Even Reviewer A gets 403 SIMILARITY_MATCH_MASKED for source-preview on cross_workspace!
    assert (
        await client.get(
            f"/api/v1/documents/{doc_a_id}/versions/{doc_a_vid}/similarity/matches/{cm['id']}/source-preview",
            headers=hdr_rev_a,
        )
    ).status_code == 403

    # Reviewer A deletes reference -> cleans fingerprints & storage!
    assert (
        await client.delete(f"/api/v1/workspaces/{ws_a}/references/{ref_id}", headers=hdr_rev_a)
    ).status_code == 204
    async with factory() as session:
        ref_fps = (
            (
                await session.execute(
                    select(DocumentFingerprint).where(
                        DocumentFingerprint.source_id == uuid.UUID(ref_id)
                    )
                )
            )
            .scalars()
            .all()
        )
        assert ref_fps == []

    # Image perceptual near-match between two distinct images
    png_bytes = _make_distinct_image_bytes(0, fmt="PNG")
    jpg_bytes = _make_distinct_image_bytes(0, fmt="JPEG")
    await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_a,
        campaign_id=cmp_a,
        headers=hdr_rev_a,
        filename="base_img.png",
        content_type="image/png",
        payload=png_bytes,
    )
    img2_id, img2_vid = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_a,
        campaign_id=cmp_a,
        headers=hdr_a_auth,
        filename="recompressed.jpg",
        content_type="image/jpeg",
        payload=jpg_bytes,
    )
    img_sim = (
        await client.get(
            f"/api/v1/documents/{img2_id}/versions/{img2_vid}/similarity", headers=hdr_rev_a
        )
    ).json()
    assert img_sim["similarity_score"] >= 70.0
    assert img_sim["matches"][0]["match_type"] == "image_perceptual"

    # Exact SHA-256 image match -> 100.0%
    exact_id, exact_vid = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_a,
        campaign_id=cmp_a,
        headers=hdr_a_auth,
        filename="exact_copy.png",
        content_type="image/png",
        payload=png_bytes,
    )
    exact_sim = (
        await client.get(
            f"/api/v1/documents/{exact_id}/versions/{exact_vid}/similarity", headers=hdr_rev_a
        )
    ).json()
    assert exact_sim["similarity_score"] == 100.0
    assert any(m["match_type"] == "image_sha256" for m in exact_sim["matches"])

    # Rerun active dedupe: queuing twice back-to-back returns deduped=True
    r1 = await client.post(
        f"/api/v1/documents/{exact_id}/versions/{exact_vid}/similarity/rerun",
        headers=hdr_rev_a,
        json={},
    )
    r2 = await client.post(
        f"/api/v1/documents/{exact_id}/versions/{exact_vid}/similarity/rerun",
        headers=hdr_rev_a,
        json={},
    )
    assert r1.status_code == 202 and r2.status_code == 202
    assert r2.json()["deduped"] is True

    # Campaign policy: exclude_quotes=True, exclude_references=True & author_visible=False
    ws_p, cmp_p = await _create_workspace_and_campaign(
        client,
        factory,
        hdr_owner=hdr_rev_a,
        members=[(a_auth_id, "author")],
        similarity_flag_threshold=40,
        similarity_exclude_quotes=True,
        similarity_exclude_references=True,
        similarity_author_visible=False,
    )
    shared_quote = '"Trích dẫn dài tiêu chuẩn được đặt trọn vẹn trong dấu ngoặc kép mẫu."'
    ref_line = "\nTài liệu tham khảo\n[1] Trần Văn Bình, Nghiên cứu Hệ thống Thông tin năm 2025.\n"
    await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_p,
        campaign_id=cmp_p,
        headers=hdr_rev_a,
        filename="policy_src.docx",
        content_type=_DOCX_MIME,
        payload=_make_rich_docx([shared_quote, ref_line]),
    )
    pol_id, pol_vid = await _upload_validate_and_scan_all(
        client,
        factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,
        fake_queue=fake_queue,
        ws_id=ws_p,
        campaign_id=cmp_p,
        headers=hdr_a_auth,
        filename="policy_sub.docx",
        content_type=_DOCX_MIME,
        payload=_make_rich_docx(
            [
                "Bài làm phân tích độc lập của sinh viên về tối ưu truy vấn cơ sở dữ liệu.",
                f"Đoạn văn bổ sung ngữ cảnh thực tế của tác giả. {shared_quote} {ref_line}",
            ]
        ),
    )
    rev_pol = (
        await client.get(
            f"/api/v1/documents/{pol_id}/versions/{pol_vid}/similarity", headers=hdr_rev_a
        )
    ).json()
    assert rev_pol["exclude_quotes"] is True
    assert rev_pol["exclude_references"] is True
    assert rev_pol["similarity_score"] == 0.0

    auth_pol = (
        await client.get(
            f"/api/v1/documents/{pol_id}/versions/{pol_vid}/similarity", headers=hdr_a_auth
        )
    ).json()
    assert auth_pol["author_visibility_restricted"] is True
    assert auth_pol["similarity_score"] is None
    assert auth_pol["matches"] == []


@pytest.mark.asyncio
async def test_phase10_benchmark_1000_documents_completes_under_3_seconds(
    phase10_env: tuple[
        httpx.AsyncClient,
        async_sessionmaker[AsyncSession],
        StorageService,
        Settings,
        _RecordingJobQueue,
        object,
    ],
) -> None:
    """Benchmark: scanning ~3,000-word doc against 1,000 Postgres docs runs < 3.0s."""
    client, factory, storage, settings, fake_queue, redis = phase10_env
    rev_id, hdr_rev = await _create_user(
        client, factory, settings, prefix="p10_bm", client_ip="198.51.100.31"
    )
    ws_id_str, cmp_id_str = await _create_workspace_and_campaign(
        client, factory, hdr_owner=hdr_rev, members=[]
    )
    ws_id = uuid.UUID(ws_id_str)
    cmp_id = uuid.UUID(cmp_id_str)

    # Seed 1,000 validated docs with winnowing fingerprints in PostgreSQL
    shared_excerpt = (
        "kiến trúc phân tán xử lý song song kết hợp chỉ mục đảo winnowing "
        "nhằm tăng tốc độ truy xuất tài liệu học thuật trong kho dữ liệu lớn."
    )
    top_cand_text = f"Tài liệu đối chiếu chuẩn số một. {shared_excerpt} " + " ".join(
        f"nộidungriêng_{idx}" for idx in range(250)
    )
    top_cand_tok = tokenize_vietnamese_document(top_cand_text)
    top_cand_fps = build_winnowing_fingerprints(top_cand_tok)

    filler_tok = tokenize_vietnamese_document(" ".join(f"từmẫu{i % 900}" for i in range(420)))
    filler_fps = build_winnowing_fingerprints(filler_tok)[:60]

    docs_to_insert: list[Document] = []
    vers_to_insert: list[DocumentVersion] = []
    fp_mappings: list[dict[str, object]] = []

    top_text_key = f"workspaces/{ws_id}/bench/top_cand_text.txt"
    await storage.put_bytes(
        object_key=top_text_key,
        data=top_cand_text.encode("utf-8"),
        content_type="text/plain; charset=utf-8",
    )

    async with factory() as session:
        for i in range(1000):
            did = uuid.uuid4()
            vid = uuid.uuid4()
            is_top = i == 0
            docs_to_insert.append(
                Document(
                    id=did,
                    workspace_id=ws_id,
                    campaign_id=cmp_id,
                    owner_id=rev_id,
                    title=f"Corpus Doc {i}",
                    submission_status="pending_review",
                )
            )
            vers_to_insert.append(
                DocumentVersion(
                    id=vid,
                    document_id=did,
                    version_no=1,
                    object_key=f"workspaces/{ws_id}/bench/{i}.docx",
                    extracted_text_key=top_text_key if is_top else None,
                    original_filename=f"doc_{i}.docx",
                    mime_type=_DOCX_MIME,
                    media_kind="document",
                    size_bytes=10240,
                    sha256=hashlib.sha256(f"corpus-{i}".encode()).hexdigest(),
                    word_count=top_cand_tok.countable_count if is_top else 420,
                    upload_status="validated",
                    created_by=rev_id,
                )
            )
            src_fps = top_cand_fps if is_top else filler_fps
            for idx_fp, fp in enumerate(src_fps):
                hv = fp.hash_value if is_top else (fp.hash_value ^ ((i + 1) * 1009 + idx_fp))
                fp_mappings.append(
                    {
                        "workspace_id": ws_id,
                        "source_type": "submission",
                        "source_id": vid,
                        "document_id": did,
                        "hash_value": hv,
                        "token_offset": fp.token_offset,
                        "char_start": fp.char_start,
                        "char_end": fp.char_end,
                    }
                )
        session.add_all(docs_to_insert)
        await session.flush()
        session.add_all(vers_to_insert)
        await session.flush()
        # Chunked bulk insert for fingerprints
        for offset in range(0, len(fp_mappings), 5000):
            await session.execute(insert(DocumentFingerprint), fp_mappings[offset : offset + 5000])
        await session.commit()

    # Upload ~3,000-word query submission into RustFS & create queued SimilarityResult + Job
    query_text = f"Mở đầu báo cáo thực nghiệm. {shared_excerpt} " + " ".join(
        f"chữbài_{k}" for k in range(2950)
    )
    query_tok = tokenize_vietnamese_document(query_text)
    query_fps = build_winnowing_fingerprints(query_tok)
    query_doc_id = uuid.uuid4()
    query_ver_id = uuid.uuid4()
    query_text_key = f"workspaces/{ws_id}/bench/query_text.txt"
    await storage.put_bytes(
        object_key=query_text_key,
        data=query_text.encode("utf-8"),
        content_type="text/plain; charset=utf-8",
    )
    query_job_id = uuid.uuid4()
    async with factory() as session:
        session.add(
            Document(
                id=query_doc_id,
                workspace_id=ws_id,
                campaign_id=cmp_id,
                owner_id=rev_id,
                title="Query 3k words",
                submission_status="scanning",
            )
        )
        await session.flush()
        session.add(
            DocumentVersion(
                id=query_ver_id,
                document_id=query_doc_id,
                version_no=1,
                object_key=f"workspaces/{ws_id}/bench/query.docx",
                extracted_text_key=query_text_key,
                original_filename="query_3k.docx",
                mime_type=_DOCX_MIME,
                media_kind="document",
                size_bytes=25000,
                sha256=hashlib.sha256(b"query-3k").hexdigest(),
                word_count=query_tok.countable_count,
                upload_status="validated",
                created_by=rev_id,
            )
        )
        await session.flush()
        await session.execute(
            insert(DocumentFingerprint),
            [
                {
                    "workspace_id": ws_id,
                    "source_type": "submission",
                    "source_id": query_ver_id,
                    "document_id": query_doc_id,
                    "hash_value": fp.hash_value,
                    "token_offset": fp.token_offset,
                    "char_start": fp.char_start,
                    "char_end": fp.char_end,
                }
                for fp in query_fps
            ],
        )
        session.add(
            Job(
                id=query_job_id,
                queue_name="analysis",
                job_type="similarity",
                status="queued",
                workspace_id=ws_id,
                created_by=rev_id,
                resource_type="document_version",
                resource_id=query_ver_id,
                idempotency_key=f"bench:{query_ver_id}",
                payload_json={"version_id": str(query_ver_id)},
            )
        )
        await session.commit()

    t0 = time.perf_counter()
    outcome = await process_similarity_check(
        version_id=query_ver_id,
        session_factory=factory,
        storage=storage,
        settings=settings,
        redis=redis,  # type: ignore[arg-type]
        queue=cast(JobQueueService, fake_queue),
        job_id=query_job_id,
    )
    elapsed = time.perf_counter() - t0
    assert outcome == "completed"
    assert elapsed < 3.0, f"1,000-doc similarity check took {elapsed:.3f}s (expected < 3.0s)"

    bm_res = await client.get(
        f"/api/v1/documents/{query_doc_id}/versions/{query_ver_id}/similarity",
        headers=hdr_rev,
    )
    assert bm_res.status_code == 200
    assert bm_res.json()["matches"], "Top matching document from 1,000-doc corpus must be detected"
