"""Layer 3: In-app notifications, email preferences, SSE broadcast & daily digest."""

import uuid
from collections.abc import Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from http import HTTPStatus
from typing import cast

from redis.asyncio import Redis
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.domain_errors import AppError
from app.core.i18n import DEFAULT_LOCALE, normalize_locale
from app.core.policy import AccessScope
from app.models.campaign import Notification
from app.models.user import User
from app.repositories.notification_repository import NotificationRepository
from app.schemas.notification import (
    EmailModeLiteral,
    MarkNotificationReadOut,
    NotificationOut,
    NotificationPrefsOut,
    NotificationPrefsUpdateRequest,
    PaginatedNotifications,
    ReadAllNotificationsOut,
)
from app.services.mailer import MailerService
from app.services.queue import JobQueueService
from app.services.realtime import RealtimePublisher

_EVENT_TO_PREF_KEY: dict[str, str] = {
    "analysis.completed": "analysis_completed",
    "analysis.failed": "analysis_completed",
    "document.validated_large": "large_document",
    "document.processed": "large_document",
    "review.decided": "review_decided",
    "review.note_added": "review_decided",
    "appeal.submitted": "review_decided",
    "appeal.resolved": "review_decided",
    "admin.submission_override": "review_decided",
    "submission.flagged": "submission_flagged",
    "campaign.schedule_updated": "campaign_schedule",
    "invite.received": "invites",
}


def prefs_from_user(user: User) -> NotificationPrefsOut:
    """Resolve typed NotificationPrefsOut safely from `user.notification_prefs` JSONB."""
    raw = dict(user.notification_prefs or {})
    mode = raw.get("email_mode", "immediate")
    if mode not in ("immediate", "daily_digest", "off"):
        mode = "immediate"
    return NotificationPrefsOut(
        email_mode=cast(EmailModeLiteral, mode),
        analysis_completed=bool(raw.get("analysis_completed", True)),
        review_decided=bool(raw.get("review_decided", True)),
        submission_flagged=bool(raw.get("submission_flagged", True)),
        campaign_schedule=bool(raw.get("campaign_schedule", True)),
        invites=bool(raw.get("invites", True)),
        large_document=bool(raw.get("large_document", True)),
        security_alerts=True,
    )


def should_send_immediate_email(prefs: NotificationPrefsOut, *, event_type: str) -> bool:
    """Return True if event should trigger an immediate email under user prefs."""
    if event_type.startswith("security."):
        return True
    if prefs.email_mode != "immediate":
        return False
    field = _EVENT_TO_PREF_KEY.get(event_type)
    if field is None:
        return True
    return bool(getattr(prefs, field, True))


def should_include_in_digest(prefs: NotificationPrefsOut, *, event_type: str) -> bool:
    """Return True if event belongs in daily digest batch for this user."""
    if event_type.startswith("security.") or prefs.email_mode != "daily_digest":
        return False
    field = _EVENT_TO_PREF_KEY.get(event_type)
    if field is None:
        return True
    return bool(getattr(prefs, field, True))


def _sanitize_notification_text(raw: str, *, max_len: int) -> str:
    collapsed = " ".join(raw.replace("\x00", "").splitlines()).strip()
    return collapsed[:max_len]


def _to_notification_out(row: Notification) -> NotificationOut:
    return NotificationOut(
        id=row.id,
        user_id=row.user_id,
        workspace_id=row.workspace_id,
        event_type=row.event_type,
        title=row.title,
        body=row.body,
        link_path=row.link_path,
        metadata_json=dict(row.metadata_json or {}),
        read_at=row.read_at,
        created_at=row.created_at,
    )


@dataclass(frozen=True, slots=True)
class PendingEmailDispatch:
    """Queued transactional email prepared during DB transaction for post-commit send."""

    to_email: str
    subject: str
    template_name: str
    context: dict[str, object]
    text_fallback: str
    locale: str


@dataclass(frozen=True, slots=True)
class NotificationDispatchPlan:
    """Post-commit SSE frames and immediate emails emitted after transaction commit."""

    created: tuple[NotificationOut, ...]
    emails: tuple[PendingEmailDispatch, ...]


class NotificationService:
    """Manage user notifications, unread counts, email prefs, and digest aggregation."""

    def __init__(
        self,
        *,
        settings: Settings,
        queue: JobQueueService | None = None,
        redis: Redis | None = None,
        realtime: RealtimePublisher | None = None,
    ) -> None:
        self._settings = settings
        self._queue = queue
        self._realtime = realtime or (
            RealtimePublisher(redis, settings) if redis is not None else None
        )
        self._repo = NotificationRepository()

    async def list_notifications(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        unread_only: bool = False,
        workspace_id: uuid.UUID | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedNotifications:
        """List caller's notifications cleanly with unread counter."""
        rows, total, unread_count = await self._repo.list_scoped(
            session,
            scope=scope,
            unread_only=unread_only,
            workspace_id=workspace_id,
            limit=limit,
            offset=offset,
        )
        return PaginatedNotifications(
            items=[_to_notification_out(r) for r in rows],
            total=total,
            unread_count=unread_count,
            limit=limit,
            offset=offset,
        )

    async def mark_read(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        notification_id: uuid.UUID,
    ) -> MarkNotificationReadOut:
        """Mark one caller-owned notification as read (404 on IDOR)."""
        notif = await self._repo.get_scoped(
            session, scope=scope, notification_id=notification_id, for_update=True
        )
        if notif is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy thông báo.",
                message_key="RESOURCE_NOT_FOUND",
            )
        if notif.read_at is None:
            notif.read_at = datetime.now(UTC)
            await session.flush()
            await session.refresh(notif)
        unread = await self._repo.count_unread_scoped(session, scope=scope)
        return MarkNotificationReadOut(
            notification=_to_notification_out(notif), unread_count=unread
        )

    async def mark_all_read(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        workspace_id: uuid.UUID | None = None,
    ) -> ReadAllNotificationsOut:
        """Mark all caller's unread notifications read without affecting other users."""
        updated_count = await self._repo.mark_all_read_scoped(
            session, scope=scope, read_at=datetime.now(UTC), workspace_id=workspace_id
        )
        unread = await self._repo.count_unread_scoped(session, scope=scope)
        return ReadAllNotificationsOut(updated_count=updated_count, unread_count=unread)

    async def get_prefs(self, session: AsyncSession, *, scope: AccessScope) -> NotificationPrefsOut:
        """Return typed user notification preferences."""
        user = await self._repo.get_user_scoped(session, scope=scope)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )
        return prefs_from_user(user)

    async def update_prefs(
        self,
        session: AsyncSession,
        *,
        scope: AccessScope,
        payload: NotificationPrefsUpdateRequest,
    ) -> NotificationPrefsOut:
        """Update caller notification preferences (`security_alerts` remains locked True)."""
        user = await self._repo.get_user_scoped(session, scope=scope)
        if user is None:
            raise AppError(
                status_code=HTTPStatus.NOT_FOUND,
                code="RESOURCE_NOT_FOUND",
                message="Không tìm thấy người dùng.",
                message_key="RESOURCE_NOT_FOUND",
            )
        merged = prefs_from_user(user).model_dump()
        for key, value in payload.model_dump(exclude_none=True).items():
            if key != "security_alerts":
                merged[key] = value
        merged["security_alerts"] = True
        user.notification_prefs = merged
        await session.flush()
        await session.refresh(user)
        return prefs_from_user(user)

    async def create_and_stage_notifications(
        self,
        session: AsyncSession,
        *,
        recipient_ids: Sequence[uuid.UUID],
        workspace_id: uuid.UUID | None,
        event_type: str,
        title: str,
        body: str,
        link_path: str | None = None,
        metadata_json: dict[str, object] | None = None,
        dedupe_prefix: str | None = None,
    ) -> NotificationDispatchPlan:
        """Insert sanitized in-app notifications & build post-commit SSE + email plan."""
        unique_ids = list(dict.fromkeys(recipient_ids))
        if not unique_ids:
            return NotificationDispatchPlan(created=(), emails=())

        users = await self._repo.list_users_by_ids_system(session, user_ids=unique_ids)
        if not users:
            return NotificationDispatchPlan(created=(), emails=())

        safe_title = _sanitize_notification_text(title, max_len=200)
        safe_body = _sanitize_notification_text(body, max_len=800)
        safe_meta = {
            k: v
            for k, v in (metadata_json or {}).items()
            if k.lower() not in {"password", "token", "secret", "object_key"}
        }

        rows: list[dict[str, object]] = []
        for usr in users:
            dedupe = f"{dedupe_prefix}:{usr.id}" if dedupe_prefix else None
            rows.append(
                {
                    "id": uuid.uuid4(),
                    "user_id": usr.id,
                    "workspace_id": workspace_id,
                    "event_type": event_type,
                    "title": safe_title,
                    "body": safe_body,
                    "link_path": link_path,
                    "metadata_json": safe_meta,
                    "dedupe_key": dedupe,
                }
            )

        inserted = await self._repo.create_bulk_deduped_system(session, rows=rows)
        inserted_user_ids = {item.user_id for item in inserted}
        emails: list[PendingEmailDispatch] = []
        origin = self._settings.public_origin.rstrip("/")
        action_url = f"{origin}{link_path}" if link_path and link_path.startswith("/") else ""

        for usr in users:
            if usr.id not in inserted_user_ids or usr.email_verified_at is None:
                continue
            prefs = prefs_from_user(usr)
            if not should_send_immediate_email(prefs, event_type=event_type):
                continue
            locale = normalize_locale(usr.locale) or DEFAULT_LOCALE
            action_label = "Mở trong AIDetector" if locale == "vi" else "Open in AIDetector"
            emails.append(
                PendingEmailDispatch(
                    to_email=usr.email,
                    subject=safe_title,
                    template_name="notification.html",
                    context={
                        "heading": safe_title,
                        "body": safe_body,
                        "action_url": action_url,
                        "action_label": action_label if action_url else "",
                        "note": None,
                    },
                    text_fallback=f"{safe_title}\n\n{safe_body}",
                    locale=locale,
                )
            )

        return NotificationDispatchPlan(
            created=tuple(_to_notification_out(row) for row in inserted),
            emails=tuple(emails),
        )

    async def emit_post_commit(self, plan: NotificationDispatchPlan) -> None:
        """Emit committed notifications via SSE Pub/Sub and enqueue immediate emails."""
        if self._realtime is not None:
            for item in plan.created:
                await self._realtime.publish_user_event(
                    item.user_id,
                    event_type="notification.created",
                    data=item.model_dump(mode="json"),
                )
        if self._queue is not None:
            for email in plan.emails:
                await self._queue.enqueue_email(
                    to_email=email.to_email,
                    subject=email.subject,
                    template_name=email.template_name,
                    context=email.context,
                    text_fallback=email.text_fallback,
                    locale=email.locale,
                )

    async def send_daily_digests(
        self,
        session: AsyncSession,
        *,
        mailer: MailerService,
        now: datetime | None = None,
    ) -> dict[str, int]:
        """Bundle undigested notifications for `daily_digest` users into 1 email each."""
        cutoff = now or datetime.now(UTC)
        groups = await self._repo.list_digest_candidates_system(session)
        digested_users = 0
        digested_notifications = 0
        origin = self._settings.public_origin.rstrip("/")

        for usr, items in groups:
            prefs = prefs_from_user(usr)
            eligible = [
                it for it in items if should_include_in_digest(prefs, event_type=it.event_type)
            ]
            if not eligible:
                continue

            slice_items = eligible[:25]
            locale = normalize_locale(usr.locale) or DEFAULT_LOCALE
            count = len(slice_items)
            heading = (
                f"Tổng hợp {count} thông báo mới"
                if locale == "vi"
                else f"Daily digest: {count} new notification(s)"
            )
            summary = (
                "Dưới đây là tóm tắt các hoạt động mới nhất trong tài khoản của bạn:"
                if locale == "vi"
                else "Here is a summary of recent activity on your account:"
            )
            action_label = "Xem tất cả thông báo" if locale == "vi" else "View all notifications"
            render_items = [{"title": it.title, "body": it.body} for it in slice_items]
            text_lines = [heading, "", *[f"- {it.title}: {it.body}" for it in slice_items]]

            await mailer.send_templated_email(
                to_email=usr.email,
                subject=heading,
                template_name="notification_digest.html",
                context={
                    "heading": heading,
                    "summary": summary,
                    "items": render_items,
                    "action_url": f"{origin}/notifications",
                    "action_label": action_label,
                },
                text_fallback="\n".join(text_lines),
                locale=locale,
            )
            await self._repo.mark_digested_system(
                session,
                notification_ids=[it.id for it in slice_items],
                digested_at=cutoff,
            )
            digested_users += 1
            digested_notifications += len(slice_items)

        return {"digested_users": digested_users, "digested_notifications": digested_notifications}
