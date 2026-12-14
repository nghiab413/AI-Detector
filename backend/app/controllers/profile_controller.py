"""Profile, avatar upload, password change, and security activity controller."""

import uuid

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.exceptions import AppError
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
from app.services.auth import RequestContext
from app.services.profile import ProfileService


class ProfileController:
    """Orchestrates ProfileService calls, transaction boundaries, and post-commit jobs."""

    def __init__(self, *, session: AsyncSession, service: ProfileService) -> None:
        self._session = session
        self._service = service

    async def get_profile(self, *, user: User) -> ProfileOut:
        """Return authenticated user's profile and signed avatar URL."""
        return await self._service.get_profile(self._session, user=user)

    async def update_profile(
        self, *, user: User, payload: UpdateProfileRequest, ctx: RequestContext
    ) -> ProfileOut:
        """Update user profile fields and commit transaction."""
        try:
            out = await self._service.update_profile(
                self._session, user=user, payload=payload, ctx=ctx
            )
            await self._session.commit()
            return out
        except Exception:
            await self._session.rollback()
            raise

    async def change_password(
        self,
        *,
        user: User,
        payload: ChangePasswordRequest,
        raw_refresh_token: str | None,
        ctx: RequestContext,
    ) -> AcceptedMessageResponse:
        """Verify current password, update hash, revoke other sessions, & alert email."""
        try:
            resp, pending_emails = await self._service.change_password(
                self._session,
                user=user,
                current_password=payload.current_password,
                new_password=payload.new_password,
                current_refresh_token=raw_refresh_token,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        await self._service.dispatch_emails(pending_emails)
        return resp

    def init_avatar_upload(self, *, user: User, payload: AvatarInitRequest) -> AvatarInitResponse:
        """Return presigned RustFS PUT payload for direct avatar upload."""
        return self._service.init_avatar_upload(user=user, payload=payload)

    async def complete_avatar_upload(
        self, *, user: User, payload: AvatarCompleteRequest, ctx: RequestContext
    ) -> AcceptedMessageResponse:
        """Verify uploaded raw avatar, commit audit, and enqueue EXIF-stripping worker."""
        try:
            resp, raw_key = await self._service.complete_avatar_upload(
                self._session, user=user, raw_object_key=payload.object_key, ctx=ctx
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        await self._service.enqueue_avatar_job(user_id=user.id, raw_object_key=raw_key)
        return resp

    async def delete_avatar(self, *, user: User, ctx: RequestContext) -> Response:
        """Remove active avatar image and commit transaction."""
        try:
            await self._service.delete_avatar(self._session, user=user, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)

    async def list_login_activity(
        self,
        *,
        user: User,
        method: LoginMethod | None = None,
        outcome: LoginOutcome | None = None,
        limit: int = 20,
        offset: int = 0,
    ) -> PaginatedLoginActivity:
        """Return owner-scoped paginated authentication activity log."""
        return await self._service.list_login_activity(
            self._session, user=user, method=method, outcome=outcome, limit=limit, offset=offset
        )

    async def get_login_stats(self, *, user: User, days: int = 30) -> LoginStatsOut:
        """Return 30-day login statistics and top devices for `user`."""
        return await self._service.get_login_stats(self._session, user=user, days=days)

    async def list_active_sessions(
        self, *, user: User, raw_refresh_token: str | None
    ) -> ActiveSessionsResponse:
        """Return active session families for `user`."""
        return await self._service.list_active_sessions(
            self._session, user=user, current_refresh_token=raw_refresh_token
        )

    async def revoke_session(
        self, *, user: User, family_id: uuid.UUID, ctx: RequestContext
    ) -> Response:
        """Revoke one active session family owned by `user`."""
        try:
            await self._service.revoke_session(
                self._session, user=user, family_id=family_id, ctx=ctx
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)
