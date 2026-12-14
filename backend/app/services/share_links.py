"""Layer 3: HTTP-agnostic Secure Public Share Links service (`/r/{token}`)."""

import hashlib
import secrets
import uuid
from datetime import UTC, datetime, timedelta
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import DEFAULT_LOCALE, normalize_locale
from app.core.policy import AccessScope
from app.core.security import PasswordService
from app.models.sharing_export_api import ShareLink, ShareLinkView
from app.repositories.share_export_repository import ShareExportRepository
from app.schemas.audit import AuditEventCreate
from app.schemas.document import SubmissionStatusLiteral
from app.schemas.sharing_export_api import (
    PublicReportDataOut,
    PublicReportResponse,
    PublicReportSignalOut,
    ShareLinkCreateRequest,
    ShareLinkCreateResponse,
    ShareLinkListResponse,
    ShareLinkOut,
)
from app.services.audit import AuditService
from app.services.auth import RequestContext


def hash_share_token(raw_token: str) -> str:
    """Compute SHA-256 hex digest of a raw share token (never store raw tokens in DB)."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def _map_share_link_out(row: ShareLink) -> ShareLinkOut:
    return ShareLinkOut(
        id=row.id,
        workspace_id=row.workspace_id,
        document_id=row.document_id,
        document_version_id=row.document_version_id,
        created_by=row.created_by,
        has_password=row.password_hash is not None,
        anonymize_author=row.anonymize_author,
        include_similarity=row.include_similarity,
        max_views=row.max_views,
        view_count=row.view_count,
        expires_at=row.expires_at,
        revoked_at=row.revoked_at,
        created_at=row.created_at,
    )


def _uniform_share_not_found() -> AppError:
    """Uniform 404 for wrong, expired, revoked, or exhausted share tokens (anti-enumeration)."""
    return AppError(
        status_code=HTTPStatus.NOT_FOUND,
        code="SHARE_LINK_UNAVAILABLE",
        message="Liên kết chia sẻ không tồn tại, đã hết hạn hoặc đã bị thu hồi.",
        message_key="SHARE_LINK_UNAVAILABLE",
    )


class ShareLinkService:
    """Business logic for creating, revoking, and securely serving `/r/{token}` reports."""

    def __init__(
        self,
        *,
        settings: Settings,
        passwords: PasswordService,
        audit: AuditService,
        redis: Redis | None = None,
        repo: ShareExportRepository | None = None,
    ) -> None:
        self._settings = settings
        self._passwords = passwords
        self._audit = audit
        self._redis = redis
        self._repo = repo or ShareExportRepository()

    async def create_share_link(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        payload: ShareLinkCreateRequest,
        ctx: RequestContext,
    ) -> ShareLinkCreateResponse:
        """Generate a >= 256-bit token, hash it with SHA-256, and return URL once."""
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if payload.expires_in_days > self._settings.share_link_max_ttl_days:
            raise AppError(
                status_code=HTTPStatus.UNPROCESSABLE_ENTITY,
                code="VALIDATION_ERROR",
                message="Thời hạn liên kết chia sẻ vượt quá giới hạn cho phép.",
                message_key="VALIDATION_ERROR",
            )

        raw_token = secrets.token_urlsafe(32)
        token_hash = hash_share_token(raw_token)
        pw_hash = (
            self._passwords.hash_password(payload.password)
            if payload.password is not None
            else None
        )
        expires_at = datetime.now(UTC) + timedelta(days=payload.expires_in_days)
        link = await self._repo.create_share_link(
            session,
            link=ShareLink(
                workspace_id=doc.workspace_id,
                document_id=doc.id,
                document_version_id=payload.document_version_id or doc.current_version_id,
                created_by=scope.actor_id,
                token_hash=token_hash,
                password_hash=pw_hash,
                anonymize_author=payload.anonymize_author,
                include_similarity=payload.include_similarity,
                max_views=payload.max_views,
                expires_at=expires_at,
            ),
        )
        await self._audit.record(
            session,
            AuditEventCreate(
                event_type="share_link.created",
                actor_user_id=scope.actor_id,
                resource_type="share_link",
                resource_id=link.id,
                outcome="success",
                request_id=ctx.request_id,
                ip_address=ctx.ip_address,
                metadata={
                    "document_id": str(doc.id),
                    "has_password": pw_hash is not None,
                    "anonymize_author": link.anonymize_author,
                    "max_views": link.max_views,
                },
            ),
        )
        origin = self._settings.public_origin.rstrip("/")
        return ShareLinkCreateResponse(
            share_link=_map_share_link_out(link),
            token=raw_token,
            share_url=f"{origin}/r/{raw_token}",
        )

    async def list_share_links(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
    ) -> ShareLinkListResponse:
        """List share links configured on `document_id`."""
        doc = await self._repo.get_document_scoped(session, scope=scope, document_id=document_id)
        if doc is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy tài liệu.",
                message_key="RESOURCE_NOT_FOUND",
            )
        rows = await self._repo.list_share_links_scoped(session, scope=scope, document_id=doc.id)
        return ShareLinkListResponse(items=[_map_share_link_out(r) for r in rows])

    async def revoke_share_link(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        document_id: uuid.UUID,
        link_id: uuid.UUID,
        ctx: RequestContext,
    ) -> None:
        """Immediately revoke a share link (`revoked_at = NOW()`)."""
        link = await self._repo.get_share_link_scoped(
            session, scope=scope, document_id=document_id, link_id=link_id
        )
        if link is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy liên kết chia sẻ.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if link.revoked_at is None:
            link.revoked_at = datetime.now(UTC)
            await session.flush()
            await self._audit.record(
                session,
                AuditEventCreate(
                    event_type="share_link.revoked",
                    actor_user_id=scope.actor_id,
                    resource_type="share_link",
                    resource_id=link.id,
                    outcome="success",
                    request_id=ctx.request_id,
                    ip_address=ctx.ip_address,
                    metadata={"document_id": str(document_id)},
                ),
            )

    async def access_public_report(
        self,
        session: AsyncSession,
        *,
        raw_token: str,
        password: str | None,
        ctx: RequestContext,
    ) -> PublicReportResponse:
        """Serve `/r/{token}` strictly by allowlist with Argon2id check & atomic view counting."""
        if not raw_token or len(raw_token) < 16 or len(raw_token) > 128:
            raise _uniform_share_not_found()

        now = datetime.now(UTC)
        token_hash = hash_share_token(raw_token)
        link = await self._repo.get_active_share_link_by_token_hash_public(
            session, token_hash=token_hash, now=now
        )
        if link is None:
            raise _uniform_share_not_found()

        if link.password_hash is not None:
            if password is None:
                rem = (
                    max(0, link.max_views - link.view_count) if link.max_views is not None else None
                )
                return PublicReportResponse(
                    password_required=True,
                    expires_at=link.expires_at,
                    remaining_views=rem,
                    report=None,
                )
            await self._enforce_password_rate_limit(token_hash=token_hash, ip=ctx.ip_address)
            if not self._passwords.verify_password(password, link.password_hash):
                raise AppError(
                    status_code=HTTPStatus.UNAUTHORIZED,
                    code="SHARE_PASSWORD_INVALID",
                    message="Mật khẩu mở báo cáo không đúng.",
                    message_key="SHARE_PASSWORD_INVALID",
                )

        # Atomic DB increment guarantees concurrent requests never exceed max_views
        incremented = await self._repo.increment_share_view_atomic_public(
            session, link_id=link.id, now=now
        )
        if incremented is None:
            raise _uniform_share_not_found()

        ip_hash = self._hash_ip(ctx.ip_address)
        ua = (ctx.user_agent or "")[:255] or None
        await self._repo.record_share_view_public(
            session,
            view=ShareLinkView(
                share_link_id=incremented.id,
                viewer_ip_hash=ip_hash,
                user_agent=ua,
            ),
        )

        report = await self._build_allowlisted_report(
            session, link=incremented, locale=ctx.locale, now=now
        )
        remaining = (
            max(0, incremented.max_views - incremented.view_count)
            if incremented.max_views is not None
            else None
        )
        return PublicReportResponse(
            password_required=False,
            expires_at=incremented.expires_at,
            remaining_views=remaining,
            report=report,
        )

    async def _enforce_password_rate_limit(self, *, token_hash: str, ip: str | None) -> None:
        if self._redis is None:
            return
        ip_key = self._hash_ip(ip) or "unknown"
        redis_key = f"rl:share_pw:{token_hash[:16]}:{ip_key[:16]}"
        attempts = int(await self._redis.incr(redis_key))
        if attempts == 1:
            await self._redis.expire(redis_key, self._settings.share_password_window_seconds)
        if attempts > self._settings.share_password_rate_limit:
            raise AppError(
                status_code=HTTPStatus.TOO_MANY_REQUESTS,
                code="RATE_LIMITED",
                message="Bạn đã nhập sai mật khẩu quá số lần cho phép. Vui lòng thử lại sau.",
                message_key="RATE_LIMITED",
            )

    def _hash_ip(self, ip: str | None) -> str | None:
        if not ip:
            return None
        salt = self._settings.db_password.get_secret_value()
        return hashlib.sha256(f"{salt}:{ip}".encode()).hexdigest()

    async def _build_allowlisted_report(
        self,
        session: AsyncSession,
        *,
        link: ShareLink,
        locale: str,
        now: datetime,
    ) -> PublicReportDataOut:
        doc, author_name, analysis, signals, sim = await self._repo.load_public_report_snapshot(
            session,
            document_id=link.document_id,
            version_id=link.document_version_id,
        )
        if doc is None:
            raise _uniform_share_not_found()

        lang = normalize_locale(locale) or DEFAULT_LOCALE
        doc_ref = f"DOC-{str(doc.id)[:8].upper()}"
        title = (
            (
                f"Anonymous Submission ({doc_ref})"
                if lang == "en"
                else f"Bài nộp ẩn danh ({doc_ref})"
            )
            if link.anonymize_author
            else doc.title
        )
        author_display = None if link.anonymize_author else author_name
        disclaimer = (
            "Probabilistic estimate for review support only, not legal proof."
            if lang == "en"
            else (
                "Kết quả chỉ mang tính ước lượng xác suất hỗ trợ kiểm duyệt, "
                "không phải bằng chứng pháp lý."
            )
        )
        sim_score: float | None = None
        if link.include_similarity and sim is not None:
            raw_sim = (
                sim.effective_similarity_score
                if sim.effective_similarity_score is not None
                else sim.similarity_score
            )
            sim_score = float(raw_sim) if raw_sim is not None else None

        safe_signals = [
            PublicReportSignalOut(
                code=s.signal_name,
                label=s.signal_name,
                score=float(s.value) if s.value is not None else None,
                severity=(
                    "high"
                    if s.value is not None and float(s.value) >= 0.7
                    else ("medium" if s.value is not None and float(s.value) >= 0.4 else "low")
                ),
            )
            for s in signals
            if s.target_axis == "ai"
        ]
        return PublicReportDataOut(
            document_ref=doc_ref,
            title=title,
            author_display=author_display,
            anonymized=link.anonymize_author,
            submission_status=cast(SubmissionStatusLiteral, doc.submission_status),
            ai_probability=(
                float(analysis.ai_probability)
                if analysis is not None and analysis.ai_probability is not None
                else None
            ),
            ai_confidence=(
                float(analysis.confidence)
                if analysis is not None and analysis.confidence is not None
                else None
            ),
            ai_verdict_level=analysis.verdict_level if analysis is not None else None,
            ai_explanation=analysis.explanation if analysis is not None else None,
            signals=safe_signals,
            similarity_score=sim_score,
            similarity_included=link.include_similarity,
            disclaimer=disclaimer,
            exported_at=now,
        )
