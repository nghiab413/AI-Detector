"""User profile, password change, avatar, session & login-activity routes (/me/*)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.controllers.deps import (
    REFRESH_COOKIE_NAME,
    Permission,
    RequestContext,
    get_current_user,
    get_profile_controller,
    get_request_context,
    require,
)
from app.controllers.profile_controller import ProfileController
from app.models.user import User
from app.schemas.profile import (
    ActiveSessionsResponse,
    AvatarCompleteRequest,
    AvatarInitRequest,
    AvatarInitResponse,
    ChangePasswordRequest,
    LoginMethod,
    LoginOutcome,
    LoginStatsOut,
    PaginatedLoginActivity,
    ProfileOut,
    UpdateProfileRequest,
)
from app.schemas.user import AcceptedMessageResponse

me_router = APIRouter(prefix="/me", tags=["profile"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
ProfileControllerDep = Annotated[ProfileController, Depends(get_profile_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@me_router.get(
    "/profile",
    response_model=ProfileOut,
    dependencies=[Depends(require(Permission.PROFILE_READ))],
)
async def get_my_profile(
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
) -> ProfileOut:
    """Fetch authenticated user's profile and short-lived presigned avatar URL."""
    return await controller.get_profile(user=current_user)


@me_router.patch(
    "/profile",
    response_model=ProfileOut,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def update_my_profile(
    payload: UpdateProfileRequest,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    ctx: RequestCtxDep,
) -> ProfileOut:
    """Update authenticated user's display name, bio, timezone, locale, or week_start."""
    return await controller.update_profile(user=current_user, payload=payload, ctx=ctx)


@me_router.post(
    "/password",
    response_model=AcceptedMessageResponse,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def change_my_password(
    payload: ChangePasswordRequest,
    request: Request,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Verify current password, set new Argon2id hash, and revoke other sessions."""
    return await controller.change_password(
        user=current_user,
        payload=payload,
        raw_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
        ctx=ctx,
    )


@me_router.post(
    "/avatar/init",
    response_model=AvatarInitResponse,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def init_my_avatar(
    payload: AvatarInitRequest,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
) -> AvatarInitResponse:
    """Generate short-lived presigned PUT for raw avatar upload (<= 2 MB)."""
    return controller.init_avatar_upload(user=current_user, payload=payload)


@me_router.post(
    "/avatar/complete",
    response_model=AcceptedMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def complete_my_avatar(
    payload: AvatarCompleteRequest,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Complete avatar upload and queue Pillow EXIF-stripping worker task."""
    return await controller.complete_avatar_upload(user=current_user, payload=payload, ctx=ctx)


@me_router.delete(
    "/avatar",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def delete_my_avatar(
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Delete active user avatar from object storage and profile."""
    return await controller.delete_avatar(user=current_user, ctx=ctx)


@me_router.get(
    "/security/login-activity",
    response_model=PaginatedLoginActivity,
    dependencies=[Depends(require(Permission.PROFILE_READ))],
)
async def list_my_login_activity(
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    method: Annotated[LoginMethod | None, Query()] = None,
    outcome: Annotated[LoginOutcome | None, Query()] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedLoginActivity:
    """Return owner-scoped paginated authentication event history."""
    return await controller.list_login_activity(
        user=current_user,
        method=method,
        outcome=outcome,
        limit=limit,
        offset=offset,
    )


@me_router.get(
    "/security/stats",
    response_model=LoginStatsOut,
    dependencies=[Depends(require(Permission.PROFILE_READ))],
)
async def get_my_login_stats(
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    days: Annotated[int, Query(ge=7, le=90)] = 30,
) -> LoginStatsOut:
    """Return 30-day login chart buckets, top devices, and unusual sign-ins."""
    return await controller.get_login_stats(user=current_user, days=days)


@me_router.get(
    "/sessions",
    response_model=ActiveSessionsResponse,
    dependencies=[Depends(require(Permission.SESSION_MANAGE))],
)
async def list_my_sessions(
    request: Request,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
) -> ActiveSessionsResponse:
    """List active refresh-token sessions belonging to the authenticated user."""
    return await controller.list_active_sessions(
        user=current_user,
        raw_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
    )


@me_router.delete(
    "/sessions/{family_id}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.SESSION_MANAGE))],
)
async def revoke_my_session(
    family_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: ProfileControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Revoke one active session family owned by the authenticated user."""
    return await controller.revoke_session(user=current_user, family_id=family_id, ctx=ctx)
