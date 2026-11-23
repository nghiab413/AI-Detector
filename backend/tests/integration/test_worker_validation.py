"""Integration tests for Phase 5 worker validation, extraction, timeout & temp-dir isolation.

Runs against REAL RustFS, REAL PostgreSQL, and REAL Redis (`arq` queue).
"""

import asyncio
import os
import subprocess
import time
import uuid
from collections.abc import AsyncIterator, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from urllib.parse import urlsplit, urlunsplit

import asyncpg
import httpx
import pytest
import pytest_asyncio
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncEngine, AsyncSession, async_sessionmaker

from app.core.config import Settings, get_settings
from app.db.session import create_engine_from_settings
from app.models import AuditLog, FileRecord, User
from app.schemas.extraction import ValidationResult
from app.services.queue import JobQueueService
from app.services.storage import StorageService
from app.workers.tasks import process_file_validation, run_scheduled_cleanup
from tests.fixtures.malicious_files import (
    make_docx_zip_bomb,
    make_valid_docx,
    make_valid_jpeg,
    make_valid_pdf,
)

RUN_DB_INTEGRATION = os.getenv("RUN_DB_INTEGRATION", "0") == "1"
WORKER_TEST_DB = "aidetector_worker_test"
BACKEND_ROOT = Path(__file__).resolve().parents[2]
EDGE_HTTPS_URL = os.getenv("EDGE_HTTPS_URL", "https://nginx:8443")


def _run_alembic_worker(*args: str) -> None:
    env = os.environ.copy()
    env["ALEMBIC_DATABASE_OVERRIDE"] = WORKER_TEST_DB
    result = subprocess.run(  # noqa: S603
        ["alembic", *args],  # noqa: S607
        cwd=str(BACKEND_ROOT),
        env=env,
        capture_output=True,
        text=True,
        check=False,
    )
    assert result.returncode == 0, f"alembic {args} failed:\n{result.stdout}\n{result.stderr}"


async def _manage_worker_db(*, create: bool) -> None:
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
            WORKER_TEST_DB,
        )
        await conn.execute(f'DROP DATABASE IF EXISTS "{WORKER_TEST_DB}"')
        if create:
            await conn.execute(f'CREATE DATABASE "{WORKER_TEST_DB}"')
    finally:
        await conn.close()


@pytest.fixture(scope="module")
def worker_test_db() -> Iterator[str]:
    """Provision isolated migrated PostgreSQL DB for Phase 5 worker tests."""
    if not RUN_DB_INTEGRATION:
        pytest.skip("Set RUN_DB_INTEGRATION=1 inside Docker/test stack to run worker tests")

    asyncio.run(_manage_worker_db(create=True))
    _run_alembic_worker("upgrade", "head")
    try:
        yield WORKER_TEST_DB
    finally:
        asyncio.run(_manage_worker_db(create=False))


def _worker_settings(temp_dir: Path, **overrides: object) -> Settings:
    base = get_settings()
    data: dict[str, object] = {
        "app_env": "test",
        "app_role": "worker",
        "postgres_host": base.postgres_host,
        "postgres_port": base.postgres_port,
        "postgres_db": WORKER_TEST_DB,
        "postgres_user": base.postgres_user,
        "db_password": base.db_password,
        "redis_host": base.redis_host,
        "redis_port": base.redis_port,
        "redis_password": base.redis_password,
        "jwt_secret": None,
        "rustfs_internal_endpoint": base.rustfs_internal_endpoint,
        "rustfs_public_endpoint": "https://localhost/storage",
        "rustfs_bucket": base.rustfs_bucket,
        "rustfs_app_access_key": base.rustfs_app_access_key,
        "rustfs_app_secret_key": base.rustfs_app_secret_key,
        "deepseek_api_key": base.deepseek_api_key,
        "worker_temp_dir": str(temp_dir),
        "worker_validate_timeout_seconds": 15.0,
    }
    data.update(overrides)
    return Settings(_secrets_dir=None, **data)  # type: ignore[arg-type]


async def _upload_bytes(storage: StorageService, *, key: str, mime: str, data: bytes) -> None:
    presigned = storage.create_presigned_put(
        object_key=key, content_type=mime, content_length=len(data)
    )
    pub = urlsplit(presigned.url)
    edge = urlsplit(EDGE_HTTPS_URL)
    target = urlunsplit((edge.scheme, edge.netloc, pub.path, pub.query, pub.fragment))
    async with httpx.AsyncClient(verify=False) as client:  # noqa: S501
        resp = await client.put(
            target, content=data, headers={**presigned.headers, "Host": pub.netloc}
        )
        assert resp.status_code in (200, 201, 204), resp.text


@pytest_asyncio.fixture
async def worker_env(
    worker_test_db: str, tmp_path: Path
) -> AsyncIterator[tuple[async_sessionmaker[AsyncSession], StorageService, Settings, Path]]:
    """Provide DB session factory, real StorageService, and isolated temp dir."""
    work_root = tmp_path / "worker-sandbox"
    work_root.mkdir(parents=True, exist_ok=True)
    settings = _worker_settings(work_root)
    engine: AsyncEngine = create_engine_from_settings(settings, database_override=worker_test_db)
    factory = async_sessionmaker(engine, expire_on_commit=False, autoflush=False)
    storage = StorageService(settings)
    try:
        yield factory, storage, settings, work_root
    finally:
        await engine.dispose()


async def _seed_uploaded_file(
    factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    *,
    user_id: uuid.UUID,
    filename: str,
    mime: str,
    category: str,
    data: bytes,
) -> tuple[uuid.UUID, str]:
    key = f"users/{user_id}/{uuid.uuid4()}"
    await _upload_bytes(storage, key=key, mime=mime, data=data)
    async with factory() as session:
        rec = FileRecord(
            owner_id=user_id,
            object_key=key,
            original_filename=filename,
            declared_mime=mime,
            file_category=category,
            declared_size=len(data),
            actual_size=len(data),
            status="uploaded",
            expires_at=datetime.now(UTC) + timedelta(days=30),
        )
        session.add(rec)
        await session.commit()
        return rec.id, key


@pytest.mark.asyncio
async def test_worker_validates_valid_malicious_timeout_and_cleans_temp_dir(
    worker_env: tuple[async_sessionmaker[AsyncSession], StorageService, Settings, Path],
) -> None:
    """Worker transitions valid->ready, malicious/timeout->rejected, and wipes job temp dirs."""
    factory, storage, settings, work_root = worker_env
    async with factory() as session:
        user = User(email=f"worker_{uuid.uuid4().hex[:8]}@example.com", password_hash="$argon2id$h")
        session.add(user)
        await session.commit()
        uid = user.id

    uploaded_keys: list[str] = []
    try:
        # 1. Valid JPEG, PDF, DOCX -> ready + extracted_meta populated
        for fname, mime, cat, blob in (
            ("ok.jpg", "image/jpeg", "image", make_valid_jpeg()),
            ("ok.pdf", "application/pdf", "pdf", make_valid_pdf(page_count=1)),
            (
                "ok.docx",
                "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
                "docx",
                make_valid_docx(),
            ),
        ):
            fid, key = await _seed_uploaded_file(
                factory, storage, user_id=uid, filename=fname, mime=mime, category=cat, data=blob
            )
            uploaded_keys.append(key)
            outcome = await process_file_validation(
                file_id=fid, session_factory=factory, storage=storage, settings=settings
            )
            assert outcome == "ready"
            async with factory() as session:
                rec = await session.get(FileRecord, fid)
                assert rec is not None
                assert rec.status == "ready"
                assert rec.detected_mime == mime
                assert rec.sha256 is not None and len(rec.sha256) == 64
                assert rec.extracted_meta is not None
                assert rec.reject_reason is None

        # 2. Malicious DOCX zip bomb -> rejected + audit log + safe reject_reason
        bomb_id, bomb_key = await _seed_uploaded_file(
            factory,
            storage,
            user_id=uid,
            filename="bomb.docx",
            mime="application/vnd.openxmlformats-officedocument.wordprocessingml.document",
            category="docx",
            data=make_docx_zip_bomb(),
        )
        uploaded_keys.append(bomb_key)
        bomb_outcome = await process_file_validation(
            file_id=bomb_id, session_factory=factory, storage=storage, settings=settings
        )
        assert bomb_outcome == "rejected"
        async with factory() as session:
            bomb_rec = await session.get(FileRecord, bomb_id)
            assert bomb_rec is not None
            assert bomb_rec.status == "rejected"
            assert bomb_rec.reject_reason is not None
            assert "zip bomb" in bomb_rec.reject_reason.lower()
            audits = (
                (
                    await session.execute(
                        select(AuditLog).where(
                            AuditLog.resource_id == bomb_id,
                            AuditLog.event_type == "file.rejected",
                        )
                    )
                )
                .scalars()
                .all()
            )
            assert len(audits) == 1

        # 3. Hard worker timeout -> rejected cleanly without hanging
        slow_id, slow_key = await _seed_uploaded_file(
            factory,
            storage,
            user_id=uid,
            filename="slow.jpg",
            mime="image/jpeg",
            category="image",
            data=make_valid_jpeg(),
        )
        uploaded_keys.append(slow_key)
        short_timeout_settings = _worker_settings(work_root, worker_validate_timeout_seconds=0.15)

        def _slow_runner(*_args: object, **_kwargs: object) -> tuple[ValidationResult, None]:
            time.sleep(0.5)
            return ValidationResult(valid=True, sha256="0" * 64, size_bytes=1), None

        timeout_outcome = await process_file_validation(
            file_id=slow_id,
            session_factory=factory,
            storage=storage,
            settings=short_timeout_settings,
            sync_runner=_slow_runner,
        )
        assert timeout_outcome == "rejected"
        async with factory() as session:
            slow_rec = await session.get(FileRecord, slow_id)
            assert slow_rec is not None
            assert slow_rec.status == "rejected"
            assert slow_rec.reject_reason is not None
            assert "thời gian" in slow_rec.reject_reason.lower()

        # 4. Filesystem isolation: no residual job_* temp directories left in work_root
        assert list(work_root.iterdir()) == []

        # 5. Enqueueing onto real Redis/arq pool + running scheduled cleanup succeed
        queue = JobQueueService(settings, db=4)
        try:
            job_id = await queue.enqueue_file_validation(str(slow_id))
            assert job_id == f"validate:{slow_id}"
        finally:
            await queue.close()

        cleanup_stats = await run_scheduled_cleanup(
            session_factory=factory, storage=storage, settings=settings
        )
        assert set(cleanup_stats.keys()) == {"pending_deleted", "ttl_deleted", "orphans_deleted"}
    finally:
        for key in uploaded_keys:
            await storage.delete_object(key)
