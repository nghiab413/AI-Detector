"""Integration tests for Phase 4 RustFS, presigned URLs, IDOR isolation, quotas & cleanup.

Runs against REAL RustFS, REAL Nginx (/storage/ proxy), REAL PostgreSQL, and REAL Redis.
"""

import asyncio
import os
import subprocess
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from httpx import ASGITransport
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.core.rate_limit import create_redis_client
from app.db.session import create_engine_from_settings, get_db_session
from app.main import create_app
from app.models import FileRecord
from app.services.storage import StorageService
from app.services.storage_cleanup import (
    cleanup_expired_pending_files,
    cleanup_expired_ttl_files,
    cleanup_orphan_objects,
)

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
STORAGE_TEST_DB = "aidetector_storage_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")
STRONG_PW = "StorageTestPass!2026#VN"


def _run_alembic_storage(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = STORAGE_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_storage_db(*, create: bool) -> None:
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
            STORAGE_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{STORAGE_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{STORAGE_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def storage_test_db() -> Iterator[str]:
    """Provision isolated migrated PostgreSQL DB for Phase 4 storage tests."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker/test stack to run storage tests")

    asyncio.run(_manage_storage_db(create=True))
    _run_alembic_storage("upgrade", "head")
    try:
        yield STORAGE_TEST_DB
    finally:
        asyncio.run(_manage_storage_db(create=False))


def _storage_test_settings(**overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": STORAGE_TEST_DB,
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
        "user_max_files": 5,
        "user_max_storage_bytes": 1_048_576,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


def _route_through_edge(public_url: str) -> tuple[str, str]:
    """Translate `https://localhost/storage/...` to internal Nginx edge URL preserving Host."""
    pub = urlsplit(public_url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    return target, pub.netloc


@pytest_asyncio.fixture
async def storage_env(
    storage_test_db: str,
) -> AsyncIterator[
    tuple[httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings]
]:
    """Provide API AsyncClient, real StorageService, and DB session factory."""
    settings = _storage_test_settings()
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=storage_test_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    redis = create_redis_client(settings, db=3)
    await redis.flushdb()

    app = create_app(settings, redis_client=redis)

    async def _override_session() -> AsyncIterator[AsyncSession]:
        async with factory() as session:
            yield session

    app.dependency_overrides[get_db_session] = _override_session
    storage: StorageService = app.state.storage_service
    transport = ASGITransport(app=app)
    async with httpx.AsyncClient(transport=transport, base_url="https://localhost") as client:
        try:
            yield client, storage, factory, settings
        finally:
            await redis.flushdb()
            await redis.aclose()
            await engine.dispose()


async def _register_and_login(client: httpx.AsyncClient) -> tuple[str, str]:
    email = f"u_{uuid.uuid4().hex[:10]}@example.com"
    reg = await client.post("/api/v1/auth/register", json={"email": email, "password": STRONG_PW})
    assert reg.status_code == 202
    login = await client.post("/api/v1/auth/login", json={"email": email, "password": STRONG_PW})
    assert login.status_code == 200
    body = login.json()
    return str(body["access_token"]), str(body["user"]["id"])


@pytest.mark.asyncio
async def test_presign_put_complete_download_stream_and_idor_isolation(
    storage_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """Full upload/download flow through Nginx+RustFS, strict IDOR 404, and no secret leaks."""
    client, storage, factory, settings = storage_env
    token_a, uid_a = await _register_and_login(client)
    token_b, _uid_b = await _register_and_login(client)
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    hdr_b = {"Authorization": f"Bearer {token_b}"}

    sample_bytes = b"\xff\xd8\xff\xe0" + (b"AIDetectorImageBytes" * 16)
    bad_name = "../../secret_\u202egpj.jpg"

    presign = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr_a,
        json={"filename": bad_name, "content_type": "image/jpeg", "size_bytes": len(sample_bytes)},
    )
    assert presign.status_code == 201
    p_data = presign.json()
    file_id = p_data["file_id"]
    upload_url = p_data["upload_url"]

    # Must not leak credentials or internal RustFS host
    assert "rustfs:9000" not in presign.text
    assert settings.rustfs_app_secret_key.get_secret_value() not in presign.text
    assert upload_url.startswith(f"https://localhost/storage/uploads/users/{uid_a}/")
    assert "secret" not in upload_url

    # Complete BEFORE uploading -> 400 UPLOAD_INCOMPLETE
    early = await client.post(f"/api/v1/files/{file_id}/complete", headers=hdr_a)
    assert early.status_code == 400
    assert early.json()["error"]["code"] == "UPLOAD_INCOMPLETE"

    # Real PUT through Nginx -> RustFS preserving Host header
    edge_put_url, pub_host = _route_through_edge(upload_url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        put_resp = await edge_client.put(
            edge_put_url,
            content=sample_bytes,
            headers={**p_data["headers"], "Host": pub_host},
        )
        assert put_resp.status_code in (200, 201, 204), put_resp.text

    # Concurrent + idempotent complete calls both succeed with 202
    c1, c2 = await asyncio.gather(
        client.post(f"/api/v1/files/{file_id}/complete", headers=hdr_a),
        client.post(f"/api/v1/files/{file_id}/complete", headers=hdr_a),
    )
    assert c1.status_code == 202
    assert c2.status_code == 202
    assert c1.json()["status"] == "uploaded"
    assert c1.json()["actual_size"] == len(sample_bytes)
    assert c1.json()["original_filename"] == "secret_gpj.jpg"
    assert "object_key" not in c1.json()

    # Verify streaming reader from internal RustFS matches exact bytes
    async with factory() as session:
        rec = await session.get(FileRecord, uuid.UUID(file_id))
        assert rec is not None
        object_key = rec.object_key
        assert object_key.startswith(f"users/{uid_a}/")
    streamed = b"".join([chunk async for chunk in storage.get_object_stream(object_key)])
    assert streamed == sample_bytes

    # Download URL & real GET through Nginx
    dl_resp = await client.get(f"/api/v1/files/{file_id}/download-url", headers=hdr_a)
    assert dl_resp.status_code == 200
    download_url = dl_resp.json()["download_url"]
    assert "rustfs:9000" not in dl_resp.text

    edge_get_url, get_host = _route_through_edge(download_url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        get_resp = await edge_client.get(edge_get_url, headers={"Host": get_host})
        assert get_resp.status_code == 200
        assert get_resp.content == sample_bytes
        assert "attachment" in get_resp.headers.get("content-disposition", "").lower()

    # IDOR Matrix: User B receives identical 404 on every file endpoint
    missing_id = str(uuid.uuid4())
    for method, path in (
        ("GET", f"/api/v1/files/{file_id}"),
        ("GET", f"/api/v1/files/{file_id}/download-url"),
        ("POST", f"/api/v1/files/{file_id}/complete"),
        ("DELETE", f"/api/v1/files/{file_id}"),
    ):
        b_resp = await client.request(method, path, headers=hdr_b)
        m_resp = await client.request(method, path.replace(file_id, missing_id), headers=hdr_b)
        assert b_resp.status_code == 404
        assert b_resp.json()["error"]["code"] == m_resp.json()["error"]["code"]
        assert b_resp.json()["error"]["message"] == m_resp.json()["error"]["message"]

    list_a = await client.get("/api/v1/files?status=uploaded&file_category=image", headers=hdr_a)
    list_b = await client.get("/api/v1/files", headers=hdr_b)
    assert list_a.json()["total"] == 1
    assert list_b.json()["total"] == 0

    detail_a = await client.get(f"/api/v1/files/{file_id}", headers=hdr_a)
    assert detail_a.status_code == 200
    assert detail_a.json()["id"] == file_id

    # Delete file removes S3 object and invalidates download URL reuse
    del_resp = await client.delete(f"/api/v1/files/{file_id}", headers=hdr_a)
    assert del_resp.status_code == 204
    assert await storage.head_object(object_key) is None

    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        reuse_after_del = await edge_client.get(edge_get_url, headers={"Host": get_host})
        assert reuse_after_del.status_code == 404

    # Size-mismatch on /complete deletes uploaded object, rejects file, and blocks download-url
    mismatch_pre = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr_a,
        json={"filename": "mismatch.jpg", "content_type": "image/jpeg", "size_bytes": 500},
    )
    assert mismatch_pre.status_code == 201
    mm_id = mismatch_pre.json()["file_id"]
    # Download URL on pending file -> 400 FILE_NOT_READY
    dl_pending = await client.get(f"/api/v1/files/{mm_id}/download-url", headers=hdr_a)
    assert dl_pending.status_code == 400
    assert dl_pending.json()["error"]["code"] == "FILE_NOT_READY"

    async with factory() as session:
        mm_rec = await session.get(FileRecord, uuid.UUID(mm_id))
        assert mm_rec is not None
        mm_key = mm_rec.object_key
    wrong_bytes = b"\xff\xd8\xff" + b"0" * 120  # 123 bytes != 500 declared
    alt_put = storage.create_presigned_put(
        object_key=mm_key, content_type="image/jpeg", content_length=len(wrong_bytes)
    )
    alt_edge, alt_host = _route_through_edge(alt_put.url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        up_mm = await edge_client.put(
            alt_edge, content=wrong_bytes, headers={**alt_put.headers, "Host": alt_host}
        )
        assert up_mm.status_code in (200, 201, 204)

    mm_complete = await client.post(f"/api/v1/files/{mm_id}/complete", headers=hdr_a)
    assert mm_complete.status_code == 400
    assert await storage.head_object(mm_key) is None
    # Re-calling complete on rejected file -> 400
    mm_again = await client.post(f"/api/v1/files/{mm_id}/complete", headers=hdr_a)
    assert mm_again.status_code == 400


@pytest.mark.asyncio
async def test_presigned_url_abuse_and_anonymous_bucket_access_denied(
    storage_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """Abused presigned URLs and unauthenticated bucket/object requests are rejected."""
    client, storage, _, settings = storage_env
    token_a, uid_a = await _register_and_login(client)
    hdr_a = {"Authorization": f"Bearer {token_a}"}
    payload = b"x" * 256

    presign = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr_a,
        json={"filename": "doc.pdf", "content_type": "application/pdf", "size_bytes": len(payload)},
    )
    p_data = presign.json()
    edge_put_url, pub_host = _route_through_edge(p_data["upload_url"])
    unsigned_obj_url = edge_put_url.split("?")[0]

    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        # 1. Wrong Content-Type -> 403
        bad_mime = await edge_client.put(
            edge_put_url,
            content=payload,
            headers={
                "Host": pub_host,
                "Content-Type": "text/html",
                "Content-Length": str(len(payload)),
            },
        )
        assert bad_mime.status_code == 403

        # 2. Oversized body (> signed Content-Length) -> 403
        bigger = payload + b"extra-bytes"
        bad_size = await edge_client.put(
            edge_put_url,
            content=bigger,
            headers={
                "Host": pub_host,
                "Content-Type": "application/pdf",
                "Content-Length": str(len(bigger)),
            },
        )
        assert bad_size.status_code == 403

        # 3. Wrong method (GET / DELETE on PUT presigned URL) -> 403 or 405
        wrong_get = await edge_client.get(edge_put_url, headers={"Host": pub_host})
        assert wrong_get.status_code == 403
        wrong_del = await edge_client.delete(edge_put_url, headers={"Host": pub_host})
        assert wrong_del.status_code in (403, 405)

        # 4. Path traversal & foreign key swap -> 403 or 404
        for tampered in (
            edge_put_url.replace(f"users/{uid_a}/", f"users/{uuid.uuid4()}/"),
            edge_put_url.replace(f"users/{uid_a}/", f"users/{uid_a}/%2e%2e/other/"),
        ):
            t_resp = await edge_client.put(
                tampered,
                content=payload,
                headers={**p_data["headers"], "Host": pub_host},
            )
            assert t_resp.status_code in (403, 404)

        # 5. Anonymous access to object & bucket listing -> rejected
        anon_obj = await edge_client.get(unsigned_obj_url, headers={"Host": pub_host})
        assert anon_obj.status_code in (403, 404)

        anon_edge_list = await edge_client.get(
            f"{EDGE_HTTPS_URL}/storage/uploads", headers={"Host": pub_host}
        )
        assert anon_edge_list.status_code in (403, 404)

    # Direct anonymous bucket listing against internal RustFS also denied (403)
    async with httpx.AsyncClient() as direct_client:
        anon_direct = await direct_client.get(f"{settings.rustfs_internal_endpoint}/uploads")
        assert anon_direct.status_code == 403

    # 6. Expired presigned PUT URL (1s TTL) -> 403
    short_key = f"users/{uid_a}/{uuid.uuid4()}"
    short_presign = storage.create_presigned_put(
        object_key=short_key,
        content_type="application/pdf",
        content_length=len(payload),
        expires_in=1,
    )
    await asyncio.sleep(2.1)
    short_edge, short_host = _route_through_edge(short_presign.url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        expired_resp = await edge_client.put(
            short_edge,
            content=payload,
            headers={**short_presign.headers, "Host": short_host},
        )
        assert expired_resp.status_code == 403


@pytest.mark.asyncio
async def test_quota_cleanup_jobs_and_account_delete_wipes_s3(
    storage_env: tuple[
        httpx.AsyncClient, StorageService, async_sessionmaker[AsyncSession], Settings
    ],
) -> None:
    """Enforce per-user file/byte quotas, run GC jobs, and wipe S3 prefix on account delete."""
    client, storage, factory, _ = storage_env
    token, uid = await _register_and_login(client)
    hdr = {"Authorization": f"Bearer {token}"}

    # Exceed byte quota (user_max_storage_bytes = 1 MiB in test settings)
    too_large = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr,
        json={"filename": "big.pdf", "content_type": "application/pdf", "size_bytes": 2_000_000},
    )
    assert too_large.status_code == 403
    assert too_large.json()["error"]["code"] == "QUOTA_EXCEEDED"

    # Create 5 files (reaches user_max_files=5), 6th rejected with 403
    created_ids: list[str] = []
    for idx in range(5):
        resp = await client.post(
            "/api/v1/files/presign-upload",
            headers=hdr,
            json={"filename": f"f{idx}.png", "content_type": "image/png", "size_bytes": 200},
        )
        assert resp.status_code == 201
        created_ids.append(resp.json()["file_id"])

    sixth = await client.post(
        "/api/v1/files/presign-upload",
        headers=hdr,
        json={"filename": "f6.png", "content_type": "image/png", "size_bytes": 200},
    )
    assert sixth.status_code == 403
    assert sixth.json()["error"]["code"] == "QUOTA_EXCEEDED"

    # Upload actual object for file[0] & file[1], upload orphan object to RustFS directly
    payload = b"Z" * 200
    async with factory() as session:
        rec0 = await session.get(FileRecord, uuid.UUID(created_ids[0]))
        rec1 = await session.get(FileRecord, uuid.UUID(created_ids[1]))
        assert rec0 is not None and rec1 is not None
        rec0.created_at = datetime.now(UTC) - timedelta(hours=2)  # stale pending
        rec1.status = "ready"
        rec1.expires_at = datetime.now(UTC) - timedelta(minutes=5)  # TTL expired
        key0, key1 = rec0.object_key, rec1.object_key
        await session.commit()

    orphan_key = f"users/{uid}/{uuid.uuid4()}"
    for key in (key0, key1, orphan_key):
        p = storage.create_presigned_put(
            object_key=key, content_type="image/png", content_length=len(payload)
        )
        edge_u, host_u = _route_through_edge(p.url)
        async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
            r = await edge_client.put(
                edge_u, content=payload, headers={**p.headers, "Host": host_u}
            )
            assert r.status_code in (200, 201, 204)

    async with factory() as session:
        pending_rep = await cleanup_expired_pending_files(session, storage, older_than_minutes=60)
        assert pending_rep.deleted_db_records >= 1
        ttl_rep = await cleanup_expired_ttl_files(session, storage)
        assert ttl_rep.deleted_db_records >= 1
        orphans_removed = await cleanup_orphan_objects(session, storage, prefix=f"users/{uid}/")
        assert orphans_removed >= 1

    assert await storage.head_object(key0) is None
    assert await storage.head_object(key1) is None
    assert await storage.head_object(orphan_key) is None

    # Upload object for remaining file[2], then DELETE /account -> wipes RustFS prefix too
    async with factory() as session:
        rec2 = await session.get(FileRecord, uuid.UUID(created_ids[2]))
        assert rec2 is not None
        key2 = rec2.object_key
    p2 = storage.create_presigned_put(
        object_key=key2, content_type="image/png", content_length=len(payload)
    )
    edge_u2, host_u2 = _route_through_edge(p2.url)
    async with httpx.AsyncClient(verify=False) as edge_client:  # noqa: S501
        r2 = await edge_client.put(
            edge_u2, content=payload, headers={**p2.headers, "Host": host_u2}
        )
        assert r2.status_code in (200, 201, 204)
    assert await storage.head_object(key2) is not None

    del_acc = await client.request(
        "DELETE", "/api/v1/account", headers=hdr, json={"password": STRONG_PW}
    )
    assert del_acc.status_code == 204
    assert await storage.head_object(key2) is None
