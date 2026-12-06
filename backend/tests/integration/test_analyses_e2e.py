"""End-to-end integration tests for Phase 8 Analyses API, worker pipeline, IDOR & cascades."""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models.analysis import Analysis, AnalysisSignal
from app.models.audit_log import AuditLog
from app.models.file import FileRecord
from app.schemas.analysis import AnalysisResult
from app.services.deepseek import DeepSeekUpstreamError, FakeDeepSeekClient
from app.services.storage import StorageService
from app.workers.analysis_task import process_analysis_job
from app.workers.tasks import process_file_validation
from tests.fixtures.forensics_images import make_spliced_jpeg
from tests.fixtures.malicious_files import make_valid_docx, make_valid_pdf

pytestmark = pytest.mark.skipif(
    os.environ.get("RUN_DB_INTEGRATION") != "1",
    reason="Set RUN_DB_INTEGRATION=1 to run live PostgreSQL + Redis + RustFS Phase 8 E2E tests",
)

_PASSWORD = "Phase8-Strong-Password!2026"  # gitleaks:allow
_DOCX_MIME = "application/vnd.openxmlformats-officedocument.wordprocessingml.document"
_ANALYSES_TEST_DB = "aidetector_analyses_test"
_BACKEND_ROOT = Path(__file__).resolve().parents[2]


def _run_alembic(*args: str) -> None:
    base = get_settings()
    env = os.environ.copy()
    env["POSTGRES_DB"] = _ANALYSES_TEST_DB
    env["POSTGRES_HOST"] = base.postgres_host
    env["POSTGRES_PORT"] = str(base.postgres_port)
    env["POSTGRES_USER"] = base.postgres_user
    res = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(_BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert res.returncode == 0, f"alembic {args} failed:\n{res.stdout}\n{res.stderr}"


async def _manage_analyses_db(*, create: bool) -> None:
    base = get_settings()
    conn = await asyncpg.connect(
        host=base.postgres_host,
        port=base.postgres_port,
        user=base.postgres_user,
        password=base.db_password.get_secret_value(),
        database="postgres",
    )
    try:
        await conn.execute(
            "SELECT pg_terminate_backend(pid) FROM pg_stat_activity "
            "WHERE datname = $1 AND pid <> pg_backend_pid()",
            _ANALYSES_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{_ANALYSES_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{_ANALYSES_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def analyses_test_db() -> Iterator[str]:
    """Provision an isolated migrated PostgreSQL DB for Phase 8 E2E tests."""
    asyncio.run(_manage_analyses_db(create=True))
    _run_alembic("upgrade", "head")
    try:
        yield _ANALYSES_TEST_DB
    finally:
        asyncio.run(_manage_analyses_db(create=False))


def _analyses_test_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": _ANALYSES_TEST_DB,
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
        "auth_login_ip_limit": 200,
        "auth_register_ip_limit": 200,
        "files_presign_rate_limit": 200,
        "analyses_create_rate_limit": 50,
        "analyses_daily_limit": 50,
        "analyses_list_rate_limit": 200,
        "analyses_get_rate_limit": 300,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    parsed = urlsplit(public_url)
    edge_base = os.environ.get("EDGE_HTTPS_URL", "https://nginx:8443").rstrip("/")
    path_and_query = parsed.path + (f"?{parsed.query}" if parsed.query else "")
    return f"{edge_base}{path_and_query}", parsed.netloc


@pytest_asyncio.fixture
async def analysis_env(
    analyses_test_db: str,
) -> AsyncIterator[
    tuple[httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings]
]:
    """Provide ASGI app wired to real test PostgreSQL, Redis DB 4, and RustFS."""
    cfg = _analyses_test_settings()
    engine: AsyncEngine = create_engine_from_settings(cfg, database_override=analyses_test_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis_client = create_redis_client(cfg, db=4)
    await redis_client.flushdb()
    app = create_app(cfg, redis_client=redis_client)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    storage = StorageService(cfg)

    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(
        transport=transport,
        base_url="https://localhost",
        headers={"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin"},
    ) as client:
        yield client, storage, factory, cfg

    await redis_client.flushdb()
    await redis_client.aclose()
    await engine.dispose()


async def _register_and_login(client: httpx.AsyncClient) -> tuple[str, str]:
    email = f"phase8-{uuid.uuid4().hex[:10]}@example.com"
    reg = await client.post("/api/v1/auth/register", json={"email": email, "password": _PASSWORD})
    assert reg.status_code == 202
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": _PASSWORD})
    assert login.status_code == 200
    body = login.json()
    return str(body["access_token"]), str(body["user"]["id"])


async def _upload_and_validate_file(
    *,
    client: httpx.AsyncClient,
    token: str,
    storage: StorageService,
    factory: async_sessionmaker[AsyncSession],
    settings: Settings,
    filename: str,
    content_type: str,
    payload: bytes,
) -> str:
    hdr = {"Authorization": f"Bearer {token}"}
    presign = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr,
        json={"filename": filename, "content_type": content_type, "size_bytes": len(payload)},
    )
    assert presign.status_code == 201
    pdata = presign.json()
    file_id = str(pdata["file_id"])

    edge_url, host_hdr = _route_through_edge(pdata["upload_url"])
    async with httpx.AsyncClient(verify=False, timeout=20.0) as edge_client:  # noqa: S501
        put_resp = await edge_client.put(
            edge_url, content=payload, headers={**pdata["headers"], "Host": host_hdr}
        )
        assert put_resp.status_code in (200, 201, 204)

    comp = await client.post(f"/api/v1/files/{file_id}/complete", headers=hdr)
    assert comp.status_code == 202

    val_status = await process_file_validation(
        file_id=uuid.UUID(file_id),
        session_factory=factory,
        storage=storage,
        settings=settings,
    )
    assert val_status == "ready"
    return file_id


async def test_e2e_image_pdf_docx_analyses_and_idempotency(
    analysis_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """Full E2E: upload image/PDF/DOCX -> validate -> analyze -> poll -> idempotent re-post."""
    client, storage, factory, cfg = analysis_env
    token, uid = await _register_and_login(client)
    hdr = {"Authorization": f"Bearer {token}"}
    fake_deepseek = FakeDeepSeekClient()

    try:
        # 1. Image (spliced JPEG) -> ELA heatmap presigned artifact + valid AnalysisResult
        img_id = await _upload_and_validate_file(
            client=client,
            token=token,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="spliced_evidence.jpg",
            content_type="image/jpeg",
            payload=make_spliced_jpeg(384, 384),
        )
        create_img = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": img_id})
        assert create_img.status_code == 202
        img_aid = str(create_img.json()["id"])
        assert create_img.json()["status"] == "queued"

        run_status = await process_analysis_job(
            analysis_id=uuid.UUID(img_aid),
            session_factory=factory,
            storage=storage,
            settings=cfg,
            deepseek_client=fake_deepseek,
        )
        assert run_status == "done"

        got_img = await client.get(f"/api/v1/analyses/{img_aid}", headers=hdr)
        assert got_img.status_code == 200
        payload_dict = got_img.json()
        assert "manipulation_probability" not in payload_dict
        parsed_img = AnalysisResult.model_validate(payload_dict)
        assert parsed_img.status == "done" and parsed_img.progress == 100
        assert parsed_img.ai_probability is not None
        assert parsed_img.algorithm_version == "2.0"
        assert parsed_img.explanation and len(parsed_img.remediation) >= 1
        assert len(parsed_img.signals) == 4
        assert all(s.target_axis == "ai" for s in parsed_img.signals)
        assert "ước lượng" in parsed_img.disclaimer.lower()
        assert len(parsed_img.artifacts) >= 1

        # Verify no internal hostnames, filesystem paths, or system prompt leaked
        raw_json = got_img.text
        assert "rustfs:9000" not in raw_json
        assert cfg.worker_temp_dir not in raw_json
        assert "<<<UNTRUSTED_CONTENT_" not in raw_json

        # Download ELA heatmap through live Nginx /storage/ presigned GET
        art_url, art_host = _route_through_edge(parsed_img.artifacts[0].url)
        async with httpx.AsyncClient(verify=False, timeout=15.0) as edge_client:  # noqa: S501
            art_resp = await edge_client.get(art_url, headers={"Host": art_host})
            assert art_resp.status_code == 200
            assert art_resp.content.startswith(b"\x89PNG\r\n\x1a\n")

        # Idempotent POST /analyses on same (file, algorithm_version) returns 200 with same id
        repost = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": img_id})
        assert repost.status_code == 200
        assert repost.json()["id"] == img_aid

        # 2. PDF + DOCX E2E
        pdf_id = await _upload_and_validate_file(
            client=client,
            token=token,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="report.pdf",
            content_type="application/pdf",
            payload=make_valid_pdf(page_count=2, embed_image=True),
        )
        docx_id = await _upload_and_validate_file(
            client=client,
            token=token,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="draft.docx",
            content_type=_DOCX_MIME,
            payload=make_valid_docx(with_tracked_changes=True, embed_image=True),
        )
        pdf_create = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": pdf_id})
        docx_create = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": docx_id})
        assert pdf_create.status_code == 202 and docx_create.status_code == 202

        pdf_aid = uuid.UUID(pdf_create.json()["id"])
        docx_aid = uuid.UUID(docx_create.json()["id"])
        statuses = await asyncio.gather(
            process_analysis_job(
                analysis_id=pdf_aid,
                session_factory=factory,
                storage=storage,
                settings=cfg,
                deepseek_client=fake_deepseek,
            ),
            process_analysis_job(
                analysis_id=docx_aid,
                session_factory=factory,
                storage=storage,
                settings=cfg,
                deepseek_client=fake_deepseek,
            ),
        )
        assert list(statuses) == ["done", "done"]

        docx_res = AnalysisResult.model_validate(
            (await client.get(f"/api/v1/analyses/{docx_aid}", headers=hdr)).json()
        )
        assert docx_res.status == "done"
        assert all(s.signal_name != "doc_tracked_changes" for s in docx_res.signals)
        assert all(s.target_axis == "ai" for s in docx_res.signals)
        for span in docx_res.suspicious_spans:
            assert 0 <= span.start <= span.end
    finally:
        await storage.delete_prefix(f"users/{uid}/")


async def test_idor_authz_and_malicious_query_parameters(
    analysis_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """User B gets 404 on A's files/analyses; invalid/SQLi pagination & sort params return 422."""
    client, storage, factory, cfg = analysis_env
    token_a, uid_a = await _register_and_login(client)
    token_b, uid_b = await _register_and_login(client)
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    try:
        # Anonymous rejected with 401
        assert (await client.get("/api/v1/analyses")).status_code == 401
        assert (
            await client.post("/api/v1/analyses", json={"file_id": str(uuid.uuid4())})
        ).status_code == 401

        # Pending (not ready) file owned by A -> 400 FILE_NOT_READY
        pending_presign = await client.post(
            "/api/v1/files/presign-upload",
            headers=hdr_a,
            json={"filename": "pending.jpg", "content_type": "image/jpeg", "size_bytes": 500},
        )
        pending_fid = pending_presign.json()["file_id"]
        not_ready = await client.post(
            "/api/v1/analyses", headers=hdr_a, json={"file_id": pending_fid}
        )
        assert not_ready.status_code == 400
        assert not_ready.json()["error"]["code"] == "FILE_NOT_READY"

        # Upload & analyze valid file for user A
        fid_a = await _upload_and_validate_file(
            client=client,
            token=token_a,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="a.jpg",
            content_type="image/jpeg",
            payload=make_spliced_jpeg(256, 256),
        )
        aid_a = (
            await client.post("/api/v1/analyses", headers=hdr_a, json={"file_id": fid_a})
        ).json()["id"]

        # IDOR: user B trying to create analysis on A's file, read or delete A's analysis -> 404
        for resp in (
            await client.post("/api/v1/analyses", headers=hdr_b, json={"file_id": fid_a}),
            await client.get(f"/api/v1/analyses/{aid_a}", headers=hdr_b),
            await client.delete(f"/api/v1/analyses/{aid_a}", headers=hdr_b),
        ):
            assert resp.status_code == 404
            assert resp.json()["error"]["code"] == "RESOURCE_NOT_FOUND"

        # List isolation: user B sees zero analyses from A
        list_b = await client.get("/api/v1/analyses", headers=hdr_b)
        assert list_b.status_code == 200 and list_b.json()["total"] == 0

        # Valid filter & whitelisted sort
        list_a = await client.get(
            "/api/v1/analyses?file_category=image&sort_by=ai_probability&sort_order=asc&limit=10",
            headers=hdr_a,
        )
        assert list_a.status_code == 200 and list_a.json()["total"] == 1

        # Malicious / out-of-range / SQLi query parameters -> 422 VALIDATION_ERROR
        for bad_qs in (
            "limit=-1",
            "limit=500",
            "offset=-5",
            "sort_by=owner_id",
            "sort_by=created_at;DROP TABLE analyses;--",
            "sort_order=random",
            "status=hacked",
            "file_category=exe",
        ):
            bad_resp = await client.get(f"/api/v1/analyses?{bad_qs}", headers=hdr_a)
            assert bad_resp.status_code == 422, bad_qs
    finally:
        await storage.delete_prefix(f"users/{uid_a}/")
        await storage.delete_prefix(f"users/{uid_b}/")


async def test_retry_idempotency_deepseek_fallback_cascade_and_concurrent_race(
    analysis_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """Covers concurrent POST race, mid-job retry, DeepSeek error fallback & file delete cascade."""
    client, storage, factory, cfg = analysis_env
    token, uid = await _register_and_login(client)
    hdr = {"Authorization": f"Bearer {token}"}

    try:
        fid = await _upload_and_validate_file(
            client=client,
            token=token,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="race.jpg",
            content_type="image/jpeg",
            payload=make_spliced_jpeg(256, 256),
        )

        # 1. Two concurrent POST /analyses for same file -> single Analysis row, no 500
        r1, r2 = await asyncio.gather(
            client.post("/api/v1/analyses", headers=hdr, json={"file_id": fid}),
            client.post("/api/v1/analyses", headers=hdr, json={"file_id": fid}),
        )
        assert r1.status_code in (200, 202) and r2.status_code in (200, 202)
        aid = uuid.UUID(r1.json()["id"])
        assert uuid.UUID(r2.json()["id"]) == aid

        # 2. Simulate partial crash leaving a stale AnalysisSignal row + running state,
        # then retry with failing DeepSeek -> completes via fallback without duplicate signals!
        async with factory() as session:
            session.add(
                AnalysisSignal(
                    analysis_id=aid,
                    owner_id=uuid.UUID(uid),
                    signal_name="img_ela",
                    target_axis="ai",
                    value=0.1,
                    weight=0.28,
                    effective_weight=0.28,
                    status="ok",
                    evidence="partial",
                    details={},
                )
            )
            await session.commit()

        failing_ds = FakeDeepSeekClient(
            error_to_raise=DeepSeekUpstreamError("deepseek 503", status_code=503)
        )
        res_retry = await process_analysis_job(
            analysis_id=aid,
            session_factory=factory,
            storage=storage,
            settings=cfg,
            deepseek_client=failing_ds,
        )
        assert res_retry == "done"

        # Running a second time after done is a clean no-op
        assert (
            await process_analysis_job(
                analysis_id=aid,
                session_factory=factory,
                storage=storage,
                settings=cfg,
                deepseek_client=failing_ds,
            )
            == "skipped"
        )

        got = AnalysisResult.model_validate(
            (await client.get(f"/api/v1/analyses/{aid}", headers=hdr)).json()
        )
        assert got.status == "done"
        assert got.explanation is not None and len(got.remediation) >= 1
        assert len(got.artifacts) >= 1
        derived_before = await storage.list_keys(f"users/{uid}/derived/{aid}/")
        assert len(derived_before) >= 1

        # 3. Deleting the file cascades DB Analysis + AnalysisSignal AND deletes derived S3 objects
        del_file = await client.delete(f"/api/v1/files/{fid}", headers=hdr)
        assert del_file.status_code == 204
        assert await storage.list_keys(f"users/{uid}/derived/{aid}/") == []
        async with factory() as session:
            assert await session.get(Analysis, aid) is None
            sig_rows = (
                (
                    await session.execute(
                        select(AnalysisSignal).where(AnalysisSignal.analysis_id == aid)
                    )
                )
                .scalars()
                .all()
            )
            assert sig_rows == []

        # 4. Direct DELETE /analyses/{id} wipes derived objects and writes audit log
        fid2 = await _upload_and_validate_file(
            client=client,
            token=token,
            storage=storage,
            factory=factory,
            settings=cfg,
            filename="del_analysis.jpg",
            content_type="image/jpeg",
            payload=make_spliced_jpeg(256, 256),
        )
        aid2 = uuid.UUID(
            (await client.post("/api/v1/analyses", headers=hdr, json={"file_id": fid2})).json()[
                "id"
            ]
        )
        await process_analysis_job(
            analysis_id=aid2,
            session_factory=factory,
            storage=storage,
            settings=cfg,
            deepseek_client=failing_ds,
        )
        assert len(await storage.list_keys(f"users/{uid}/derived/{aid2}/")) >= 1
        del_a = await client.delete(f"/api/v1/analyses/{aid2}", headers=hdr)
        assert del_a.status_code == 204
        assert await storage.list_keys(f"users/{uid}/derived/{aid2}/") == []
        async with factory() as session:
            audit_rows = (
                (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.event_type == "analysis.deleted",
                            AuditLog.resource_id == aid2,
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audit_rows) == 1
    finally:
        await storage.delete_prefix(f"users/{uid}/")


async def test_analysis_daily_quota_and_rate_limit(analyses_test_db: str) -> None:
    """Daily quota returns 403 QUOTA_EXCEEDED; rate limit returns 429 RATE_LIMITED + Retry-After."""
    cfg = _analyses_test_settings(analyses_daily_limit=1, analyses_create_rate_limit=2)
    engine: AsyncEngine = create_engine_from_settings(cfg, database_override=analyses_test_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis_client = create_redis_client(cfg, db=4)
    await redis_client.flushdb()
    app = create_app(cfg, redis_client=redis_client)

    async def _override_db() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_db
    storage = StorageService(cfg)
    transport = ASGITransport(app=app)
    uid = ""
    try:
        async with httpx.AsyncClient(
            transport=transport,
            base_url="https://localhost",
            headers={"Origin": "https://localhost", "Sec-Fetch-Site": "same-origin"},
        ) as client:
            token, uid = await _register_and_login(client)
            hdr = {"Authorization": f"Bearer {token}"}

            # Seed 2 ready files directly in DB for quota & rate-limit test
            f1 = uuid.uuid4()
            f2 = uuid.uuid4()
            async with factory() as session:
                for fid in (f1, f2):
                    session.add(
                        FileRecord(
                            id=fid,
                            owner_id=uuid.UUID(uid),
                            object_key=f"users/{uid}/{fid}",
                            original_filename="q.jpg",
                            declared_mime="image/jpeg",
                            detected_mime="image/jpeg",
                            file_category="image",
                            declared_size=500,
                            actual_size=500,
                            status="ready",
                            expires_at=datetime.now(UTC) + timedelta(days=30),
                        )
                    )
                await session.commit()

            first = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": str(f1)})
            assert first.status_code == 202

            # 2nd distinct file hits daily quota (limit=1) -> 403 QUOTA_EXCEEDED
            second = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": str(f2)})
            assert second.status_code == 403
            assert second.json()["error"]["code"] == "QUOTA_EXCEEDED"

            # 3rd create request hits rate limit (limit=2) -> 429 RATE_LIMITED + Retry-After
            third = await client.post("/api/v1/analyses", headers=hdr, json={"file_id": str(f2)})
            assert third.status_code == 429
            assert third.json()["error"]["code"] == "RATE_LIMITED"
            assert "retry-after" in third.headers
    finally:
        if uid:
            await storage.delete_prefix(f"users/{uid}/")
        await redis_client.flushdb()
        await redis_client.aclose()
        await engine.dispose()
