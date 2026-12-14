"""Security audit logging service with recursive redaction, hash-chain & CSV export."""

import hashlib
import hmac
import json
import uuid
from datetime import UTC, datetime
from typing import cast

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.audit import (
    GENESIS_AUDIT_HASH,
    compute_audit_entry_hash,
    redact_audit_dict,
)
from app.core.logging import sanitize_value
from app.core.spreadsheet import build_csv_bytes
from app.models.audit_log import AuditLog
from app.repositories.audit_repository import AuditRepository
from app.schemas.admin_analytics import AuditChainVerifyResponse, AuditLogListResponse
from app.schemas.audit import AuditEventCreate, AuditLogOut, AuditOutcome


def hash_ip_address(ip_address: str | None, *, salt: str) -> str | None:
    """Hash client IP with HMAC-SHA256 so raw IPs are not stored in audit_logs."""
    if not ip_address:
        return None
    digest = hmac.new(salt.encode("utf-8"), ip_address.strip().encode("utf-8"), hashlib.sha256)
    return digest.hexdigest()


def _map_audit_out(row: AuditLog) -> AuditLogOut:
    return AuditLogOut(
        id=row.id,
        actor_user_id=row.actor_user_id,
        workspace_id=row.workspace_id,
        event_type=row.event_type,
        resource_type=row.resource_type,
        resource_id=row.resource_id,
        outcome=cast(AuditOutcome, row.outcome),
        request_id=row.request_id,
        ip_hash=row.ip_hash,
        event_metadata=dict(row.event_metadata or {}),
        before_json=dict(row.before_json) if isinstance(row.before_json, dict) else None,
        after_json=dict(row.after_json) if isinstance(row.after_json, dict) else None,
        prev_hash=row.prev_hash,
        entry_hash=row.entry_hash,
        created_at=row.created_at,
    )


class AuditService:
    """Service responsible for writing, searching, exporting, and verifying immutable audit logs."""

    def __init__(self, *, ip_hash_salt: str, audit_repo: AuditRepository | None = None) -> None:
        self._ip_hash_salt = ip_hash_salt
        self._audit_repo = audit_repo or AuditRepository()

    async def record(self, session: AsyncSession, event: AuditEventCreate) -> AuditLog:
        """Persist a redacted, hash-chained security audit event without committing."""
        sanitized_meta = sanitize_value(event.metadata)
        clean_metadata = (
            redact_audit_dict(dict(sanitized_meta)) if isinstance(sanitized_meta, dict) else {}
        ) or {}
        clean_before = redact_audit_dict(event.before_json)
        clean_after = redact_audit_dict(event.after_json)

        ws_id = event.workspace_id
        if ws_id is None and isinstance(clean_metadata.get("workspace_id"), str):
            try:
                ws_id = uuid.UUID(str(clean_metadata["workspace_id"]))
            except ValueError:
                ws_id = None

        now = datetime.now(UTC)
        prev_hash = await self._audit_repo.acquire_chain_lock_and_latest_hash(session)
        effective_prev = prev_hash or GENESIS_AUDIT_HASH
        entry_hash = compute_audit_entry_hash(
            prev_hash=effective_prev,
            created_at_iso=now.isoformat(),
            actor_user_id=event.actor_user_id,
            event_type=event.event_type,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            after_json=clean_after,
        )

        entry = AuditLog(
            actor_user_id=event.actor_user_id,
            workspace_id=ws_id,
            event_type=event.event_type,
            resource_type=event.resource_type,
            resource_id=event.resource_id,
            outcome=event.outcome,
            request_id=event.request_id,
            ip_hash=hash_ip_address(event.ip_address, salt=self._ip_hash_salt),
            event_metadata=clean_metadata,
            before_json=clean_before,
            after_json=clean_after,
            prev_hash=effective_prev,
            entry_hash=entry_hash,
            created_at=now,
        )
        return await self._audit_repo.add(session, entry)

    async def search_logs(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None = None,
        actor_user_id: uuid.UUID | None = None,
        event_type: str | None = None,
        resource_type: str | None = None,
        outcome: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
        limit: int = 50,
        offset: int = 0,
    ) -> AuditLogListResponse:
        """Query immutable audit logs with optional workspace scoping and filters."""
        safe_limit = min(max(limit, 1), 200)
        safe_offset = max(offset, 0)
        rows, total = await self._audit_repo.search_audit_logs(
            session,
            workspace_id=workspace_id,
            actor_user_id=actor_user_id,
            event_type=event_type,
            resource_type=resource_type,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
            limit=safe_limit,
            offset=safe_offset,
        )
        return AuditLogListResponse(
            items=[_map_audit_out(r) for r in rows],
            total=total,
            limit=safe_limit,
            offset=safe_offset,
        )

    async def verify_hash_chain(
        self, session: AsyncSession, *, limit: int = 2000
    ) -> AuditChainVerifyResponse:
        """Verify SHA-256 hash-chain continuity across persisted audit log records."""
        entries = await self._audit_repo.list_chained_entries_asc(session, limit=limit)
        expected_prev = GENESIS_AUDIT_HASH
        for idx, row in enumerate(entries):
            if idx > 0 and row.prev_hash != expected_prev:
                return AuditChainVerifyResponse(
                    valid=False,
                    checked_count=idx + 1,
                    first_broken_id=row.id,
                    reason="PREV_HASH_MISMATCH",
                )
            recomputed = compute_audit_entry_hash(
                prev_hash=row.prev_hash,
                created_at_iso=row.created_at.isoformat(),
                actor_user_id=row.actor_user_id,
                event_type=row.event_type,
                resource_type=row.resource_type,
                resource_id=row.resource_id,
                after_json=dict(row.after_json) if isinstance(row.after_json, dict) else None,
            )
            if not row.entry_hash or not hmac.compare_digest(recomputed, row.entry_hash):
                return AuditChainVerifyResponse(
                    valid=False,
                    checked_count=idx + 1,
                    first_broken_id=row.id,
                    reason="ENTRY_HASH_TAMPERED",
                )
            expected_prev = row.entry_hash

        return AuditChainVerifyResponse(valid=True, checked_count=len(entries))

    async def export_logs_csv(
        self,
        session: AsyncSession,
        *,
        workspace_id: uuid.UUID | None = None,
        event_type: str | None = None,
        outcome: str | None = None,
        date_from: datetime | None = None,
        date_to: datetime | None = None,
    ) -> bytes:
        """Export filtered audit logs as formula-safe UTF-8 BOM CSV."""
        rows, _total = await self._audit_repo.search_audit_logs(
            session,
            workspace_id=workspace_id,
            event_type=event_type,
            outcome=outcome,
            date_from=date_from,
            date_to=date_to,
            limit=5000,
            offset=0,
        )
        headers = [
            "ID",
            "Created At (UTC)",
            "Actor User ID",
            "Workspace ID",
            "Event Type",
            "Resource Type",
            "Resource ID",
            "Outcome",
            "Before JSON",
            "After JSON",
            "Entry Hash",
        ]
        csv_rows: list[list[object]] = [
            [
                str(r.id),
                r.created_at.isoformat(),
                str(r.actor_user_id) if r.actor_user_id else "",
                str(r.workspace_id) if r.workspace_id else "",
                r.event_type,
                r.resource_type or "",
                str(r.resource_id) if r.resource_id else "",
                r.outcome,
                json.dumps(r.before_json, ensure_ascii=False) if r.before_json else "",
                json.dumps(r.after_json, ensure_ascii=False) if r.after_json else "",
                r.entry_hash or "",
            ]
            for r in rows
        ]
        return build_csv_bytes(headers, csv_rows)
