"""Worker task for avatar validation, pixel-flood guard, EXIF/XMP/GPS stripping, and WebP output."""

import asyncio
import uuid
from typing import Final

import structlog
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.core.config import Settings
from app.repositories.user_repository import UserRepository
from app.repositories.workspace_repository import WorkspaceRepository
from app.schemas.audit import AuditEventCreate
from app.services.audit import AuditService
from app.services.image_sanitizer import MAX_IMAGE_PIXELS, sanitize_image_bytes
from app.services.storage import StorageService, validate_object_key

logger = structlog.get_logger(__name__)

MAX_AVATAR_BYTES: Final[int] = 2 * 1024 * 1024
MAX_AVATAR_PIXELS: Final[int] = MAX_IMAGE_PIXELS
MAX_AVATAR_DIM: Final[int] = 512
MAX_COVER_DIM: Final[int] = 1600


def sanitize_avatar_bytes(raw_bytes: bytes, *, max_bytes: int = MAX_AVATAR_BYTES) -> bytes:
    """Validate magic bytes, block SVG/polyglots/pixel-floods, strip all metadata, and emit WebP."""
    return sanitize_image_bytes(
        raw_bytes,
        max_bytes=max_bytes,
        max_dim=MAX_AVATAR_DIM,
        max_pixels=MAX_AVATAR_PIXELS,
    )


async def _read_bounded_stream(
    storage: StorageService,
    *,
    object_key: str,
    max_bytes: int,
) -> bytes:
    buf = bytearray()
    async for chunk in storage.get_object_stream(object_key):
        buf.extend(chunk)
        if len(buf) > max_bytes:
            raise ValueError("invalid_size")
    return bytes(buf)


async def _safe_delete_object(storage: StorageService, object_key: str | None) -> None:
    if not object_key:
        return
    try:
        await storage.delete_object(object_key)
    except Exception as exc:  # pragma: no cover - cleanup best effort
        logger.warning(
            "avatar_cleanup_failed",
            error_type=type(exc).__name__,
        )


async def _record_avatar_rejection(
    *,
    session_factory: async_sessionmaker[AsyncSession],
    audit: AuditService,
    user_id: uuid.UUID,
    reason_code: str,
) -> None:
    try:
        async with session_factory() as session:
            await audit.record(
                session,
                AuditEventCreate(
                    actor_user_id=user_id,
                    event_type="profile.avatar.rejected",
                    resource_type="user",
                    resource_id=user_id,
                    outcome="blocked",
                    metadata={"reason_code": reason_code},
                ),
            )
            await session.commit()
    except Exception as exc:  # pragma: no cover - defensive audit fallback
        logger.warning(
            "avatar_rejection_audit_failed",
            user_id=str(user_id),
            error_type=type(exc).__name__,
        )


async def process_avatar_image(
    *,
    user_id: uuid.UUID,
    raw_object_key: str,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    audit: AuditService | None = None,
) -> str:
    """Download uploaded raw avatar, sanitize into metadata-free WebP, and bind to User."""
    audit_service = audit or AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    user_repo = UserRepository()

    try:
        safe_raw_key = validate_object_key(raw_object_key)
    except ValueError:
        await _record_avatar_rejection(
            session_factory=session_factory,
            audit=audit_service,
            user_id=user_id,
            reason_code="invalid_key",
        )
        return "rejected"

    expected_prefix = f"users/{user_id}/avatar/raw/"
    if not safe_raw_key.startswith(expected_prefix):
        await _record_avatar_rejection(
            session_factory=session_factory,
            audit=audit_service,
            user_id=user_id,
            reason_code="ownership_mismatch",
        )
        return "rejected"

    try:
        raw_bytes = await _read_bounded_stream(
            storage,
            object_key=safe_raw_key,
            max_bytes=settings.avatar_max_bytes,
        )
        clean_webp = await asyncio.to_thread(
            sanitize_avatar_bytes,
            raw_bytes,
            max_bytes=settings.avatar_max_bytes,
        )
    except ValueError as exc:
        logger.warning(
            "avatar_sanitization_rejected",
            user_id=str(user_id),
            reason=str(exc),
        )
        await _safe_delete_object(storage, safe_raw_key)
        await _record_avatar_rejection(
            session_factory=session_factory,
            audit=audit_service,
            user_id=user_id,
            reason_code=str(exc),
        )
        return "rejected"
    except Exception as exc:
        logger.error(
            "avatar_worker_error",
            user_id=str(user_id),
            error_type=type(exc).__name__,
        )
        await _safe_delete_object(storage, safe_raw_key)
        await _record_avatar_rejection(
            session_factory=session_factory,
            audit=audit_service,
            user_id=user_id,
            reason_code="internal_error",
        )
        return "rejected"

    clean_key = f"users/{user_id}/avatar/clean/{uuid.uuid4().hex}.webp"
    await storage.put_bytes(
        object_key=clean_key,
        data=clean_webp,
        content_type="image/webp",
    )

    previous_key: str | None = None
    try:
        async with session_factory() as session:
            user = await user_repo.get_by_id(session, user_id)
            if user is None:
                await _safe_delete_object(storage, clean_key)
                await _safe_delete_object(storage, safe_raw_key)
                return "missing"

            previous_key = user.avatar_object_key
            user.avatar_object_key = clean_key
            await audit_service.record(
                session,
                AuditEventCreate(
                    actor_user_id=user.id,
                    event_type="profile.avatar.updated",
                    resource_type="user",
                    resource_id=user.id,
                    outcome="success",
                    metadata={"bytes": len(clean_webp)},
                ),
            )
            await session.commit()
    except Exception:
        await _safe_delete_object(storage, clean_key)
        await _safe_delete_object(storage, safe_raw_key)
        raise

    await _safe_delete_object(storage, safe_raw_key)
    if previous_key and previous_key != clean_key:
        await _safe_delete_object(storage, previous_key)
    return "ready"


async def process_workspace_cover_image(
    *,
    workspace_id: uuid.UUID,
    actor_user_id: uuid.UUID,
    raw_object_key: str,
    session_factory: async_sessionmaker[AsyncSession],
    storage: StorageService,
    settings: Settings,
    audit: AuditService | None = None,
) -> str:
    """Download raw workspace cover, strip EXIF/polyglots to WebP, and bind cleanly."""
    audit_service = audit or AuditService(ip_hash_salt=settings.db_password.get_secret_value())
    ws_repo = WorkspaceRepository()
    expected_prefix = f"workspaces/{workspace_id}/cover/raw/"
    try:
        safe_raw_key = validate_object_key(raw_object_key)
    except ValueError:
        return "rejected"
    if not safe_raw_key.startswith(expected_prefix):
        return "rejected"

    try:
        raw_bytes = await _read_bounded_stream(
            storage,
            object_key=safe_raw_key,
            max_bytes=settings.workspace_cover_max_bytes,
        )
        clean_webp = await asyncio.to_thread(
            sanitize_image_bytes,
            raw_bytes,
            max_bytes=settings.workspace_cover_max_bytes,
            max_dim=MAX_COVER_DIM,
        )
    except ValueError as exc:
        logger.warning("workspace_cover_rejected", workspace_id=str(workspace_id), reason=str(exc))
        await _safe_delete_object(storage, safe_raw_key)
        return "rejected"

    clean_key = f"workspaces/{workspace_id}/cover/clean/{uuid.uuid4().hex}.webp"
    await storage.put_bytes(object_key=clean_key, data=clean_webp, content_type="image/webp")

    previous_key: str | None = None
    try:
        async with session_factory() as session:
            ws = await ws_repo.get_by_id_raw(session, workspace_id)
            if ws is None:
                await _safe_delete_object(storage, clean_key)
                await _safe_delete_object(storage, safe_raw_key)
                return "missing"
            previous_key = ws.cover_object_key
            ws.cover_object_key = clean_key
            await audit_service.record(
                session,
                AuditEventCreate(
                    actor_user_id=actor_user_id,
                    event_type="workspace.cover.updated",
                    resource_type="workspace",
                    resource_id=workspace_id,
                    outcome="success",
                    metadata={"workspace_id": str(workspace_id), "bytes": len(clean_webp)},
                ),
            )
            await session.commit()
    except Exception:
        await _safe_delete_object(storage, clean_key)
        await _safe_delete_object(storage, safe_raw_key)
        raise

    await _safe_delete_object(storage, safe_raw_key)
    if previous_key and previous_key != clean_key:
        await _safe_delete_object(storage, previous_key)
    return "ready"
