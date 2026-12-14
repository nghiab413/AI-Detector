"""Layer 1: Authenticated realtime SSE route (`/api/v1/events/stream`)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse

from app.controllers.deps import (
    AccessScope,
    Permission,
    get_current_user,
    get_events_controller,
    require,
)
from app.controllers.events_controller import EventsController
from app.models.user import User

events_router = APIRouter(prefix="/events", tags=["realtime"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
EventsCtrlDep = Annotated[EventsController, Depends(get_events_controller)]


@events_router.get("/stream")
async def stream_events(
    request: Request,
    current_user: CurrentUserDep,
    controller: EventsCtrlDep,
    _scope: Annotated[AccessScope, Depends(require(Permission.NOTIFICATION_READ))],
) -> StreamingResponse:
    """Open user-scoped SSE realtime stream supporting `Last-Event-ID` & heartbeat."""
    return await controller.stream_events(user=current_user, request=request)
