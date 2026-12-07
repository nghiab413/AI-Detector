"""Layer 2: Controller for user Notifications and Email/Digest Preferences."""

import uuid

from sqlalchemy.ext.asyncio import AsyncSession

from app.core.policy import AccessScope
from app.schemas.notification import (
    MarkNotificationReadOut,
    NotificationPrefsOut,
    NotificationPrefsUpdateRequest,
    PaginatedNotifications,
    ReadAllNotificationsOut,
)
from app.services.notifications import NotificationService


class NotificationController:
    """Orchestrate notification reads, read-all transactions, and user preferences."""

    def __init__(self, *, session: AsyncSession, service: NotificationService) -> None:
        self._session = session
        self._service = service

    async def list_notifications(
        self,
        *,
        scope: AccessScope,
        unread_only: bool,
        workspace_id: uuid.UUID | None,
        limit: int,
        offset: int,
    ) -> PaginatedNotifications:
        """Return strictly user-scoped notifications list + unread count."""
        return await self._service.list_notifications(
            self._session,
            scope=scope,
            unread_only=unread_only,
            workspace_id=workspace_id,
            limit=limit,
            offset=offset,
        )

    async def mark_read(
        self, *, scope: AccessScope, notification_id: uuid.UUID
    ) -> MarkNotificationReadOut:
        """Mark single notification read within transaction."""
        try:
            out = await self._service.mark_read(
                self._session, scope=scope, notification_id=notification_id
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def mark_all_read(
        self, *, scope: AccessScope, workspace_id: uuid.UUID | None
    ) -> ReadAllNotificationsOut:
        """Mark all caller's unread notifications read."""
        try:
            out = await self._service.mark_all_read(
                self._session, scope=scope, workspace_id=workspace_id
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def get_prefs(self, *, scope: AccessScope) -> NotificationPrefsOut:
        """Read caller's email notification & digest preferences."""
        return await self._service.get_prefs(self._session, scope=scope)

    async def update_prefs(
        self, *, scope: AccessScope, payload: NotificationPrefsUpdateRequest
    ) -> NotificationPrefsOut:
        """Update caller's notification preferences (`security_alerts` locked True)."""
        try:
            out = await self._service.update_prefs(self._session, scope=scope, payload=payload)
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise
