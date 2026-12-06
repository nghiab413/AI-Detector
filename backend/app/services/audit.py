"""Security audit logging service (persists privacy-safe events via AuditRepository)."""

import hashlib
import hmac

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.logging import sanitize_value
from app.models.audit_log import AuditLog
from app.repositories.audit_repository import AuditRepository
from app.schemas.audit import AuditEventCreate


def hash_ip_address(ip_address: str | None, *, salt: str) -> str | None:
    """Hash client IP with HMAC-SHA256 so raw IPs are not stored in audit_logs."""
    if not ip_address:
        return None
    digest = hmac.new(salt.encode("utf-8"), ip_address.strip().encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()


class AuditService:
    """Service responsible for writing sanitized security audit records."""

    def __init__(self, *, ip_hash_salt: str, audit_repo: AuditRepository | None = None) -> None:
        self._ip_hash_salt = ip_hash_salt
        self._audit_repo = audit_repo or AuditRepository()

    async def record(self, session: AsyncSession, event: AuditEventCreate) -> AuditLog:
        """Persist a sanitized security audit event without committing caller transaction."""
        sanitized_meta = sanitize_value(event.metadata)
        clean_metadata: dict[str, object] = (
            dict(sanitized_meta) if isinstance(sanitized_meta, dict) else {}
        )
        entry = AuditLog(
            actor_user_id=event.actor_user_id,
            event_type=event.event_type,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            outcome=event.outcome,
            request_id=event.request_id,
            ip_hash=hash_ip_address(event.ip_address, salt=self._ip_hash_salt),
            event_metadata=clean_metadata,
        )
        return await self._audit_repo.add(session, entry)
