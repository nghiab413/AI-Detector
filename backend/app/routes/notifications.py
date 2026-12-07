"""Layer 1: In-app notifications inbox & email/digest preferences routes."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query

from app.controllers.deps import (
    AccessScope,
    Permission,
    get_notification_controller,
    require,
)
from app.controllers.notification_controller import NotificationController
from app.schemas.notification import (
    MarkNotificationReadOut,
    NotificationPrefsOut,
    NotificationPrefsUpdateRequest,
    PaginatedNotifications,
    ReadAllNotificationsOut,
    ReadAllNotificationsRequest,
)

notifications_router = APIRouter(prefix="/notifications", tags=["notifications"])
me_notifications_router = APIRouter(prefix="/me/notifications", tags=["notifications"])

NotifCtrlDep = Annotated[NotificationController, Depends(get_notification_controller)]


@notifications_router.get("", response_model=PaginatedNotifications)
async def list_notifications(
    controller: NotifCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.NOTIFICATION_READ))],
    unread_only: Annotated[bool, Query()] = False,
    workspace_id: Annotated[uuid.UUID | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedNotifications:
    """List authenticated user's notifications cleanly with unread counter."""
    return await controller.list_notifications(
        scope=scope,
        unread_only=unread_only,
        workspace_id=workspace_id,
        limit=limit,
        offset=offset,
    )


@notifications_router.patch("/{notif_id}/read", response_model=MarkNotificationReadOut)
async def mark_notification_read(
    notif_id: uuid.UUID,
    controller: NotifCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.NOTIFICATION_READ))],
) -> MarkNotificationReadOut:
    """Mark one caller-owned notification as read (404 anti-IDOR)."""
    return await controller.mark_read(scope=scope, notification_id=notif_id)


@notifications_router.post("/read-all", response_model=ReadAllNotificationsOut)
async def mark_all_notifications_read(
    controller: NotifCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.NOTIFICATION_READ))],
    payload: ReadAllNotificationsRequest | None = None,
) -> ReadAllNotificationsOut:
    """Mark all unread notifications owned by caller as read."""
    return await controller.mark_all_read(
        scope=scope, workspace_id=payload.workspace_id if payload else None
    )


@me_notifications_router.get("/prefs", response_model=NotificationPrefsOut)
async def get_my_notification_prefs(
    controller: NotifCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.PROFILE_READ))],
) -> NotificationPrefsOut:
    """Fetch caller's notification delivery preferences."""
    return await controller.get_prefs(scope=scope)


@me_notifications_router.patch("/prefs", response_model=NotificationPrefsOut)
async def update_my_notification_prefs(
    payload: NotificationPrefsUpdateRequest,
    controller: NotifCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.PROFILE_UPDATE))],
) -> NotificationPrefsOut:
    """Update caller's notification email & digest preferences."""
    return await controller.update_prefs(scope=scope, payload=payload)
