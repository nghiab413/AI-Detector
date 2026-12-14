"""Authentication and account controller owning HTTP cookies and DB transaction boundaries."""

from fastapi import Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import Settings
from app.core.exceptions import AppError
from app.models.user import User
from app.schemas.user import (
    AcceptedMessageResponse,
    AuthTokenResponse,
    ConfirmEmailVerificationRequest,
    DeleteAccountRequest,
    ForgotPasswordRequest,
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    ResetPasswordRequest,
    UserPublic,
)
from app.services.auth import AuthService, RequestContext
from app.services.workspace_access import WorkspaceAccessService

REFRESH_COOKIE_NAME = "refresh_token"
CSRF_COOKIE_NAME = "csrf_token"
CSRF_HEADER_NAME = "X-CSRF-Token"
_REFRESH_COOKIE_PATH = "/api/v1/auth"


def set_auth_cookies(
    response: Response,
    *,
    refresh_token: str,
    csrf_token: str,
    settings: Settings,
    remember_device: bool = True,
) -> None:
    """Attach HttpOnly refresh token and SameSite=Strict CSRF cookies."""
    max_age: int | None = settings.jwt_refresh_ttl_days * 86400 if remember_device else None
    response.set_cookie(
        key=REFRESH_COOKIE_NAME,
        value=refresh_token,
        max_age=max_age,
        httponly=True,
        secure=True,
        samesite="strict",
        path=_REFRESH_COOKIE_PATH,
    )
    response.set_cookie(
        key=CSRF_COOKIE_NAME,
        value=csrf_token,
        max_age=max_age,
        httponly=False,
        secure=True,
        samesite="strict",
        path="/",
    )


_set_auth_cookies = set_auth_cookies


def _clear_auth_cookies(response: Response) -> None:
    response.delete_cookie(
        key=REFRESH_COOKIE_NAME,
        path=_REFRESH_COOKIE_PATH,
        httponly=True,
        secure=True,
        samesite="strict",
    )
    response.delete_cookie(
        key=CSRF_COOKIE_NAME,
        path="/",
        httponly=False,
        secure=True,
        samesite="strict",
    )


class AuthController:
    """Orchestrates AuthService calls, DB commit/rollback, and auth cookies."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        service: AuthService,
        settings: Settings,
        workspace_access: WorkspaceAccessService | None = None,
    ) -> None:
        self._session = session
        self._service = service
        self._settings = settings
        self._workspace_access = workspace_access or WorkspaceAccessService()

    async def register(self, *, payload: RegisterRequest, ctx: RequestContext) -> RegisterResponse:
        """Register a new account, commit, and dispatch verification email post-commit."""
        try:
            outcome = await self._service.register(
                self._session,
                email=payload.email,
                password=payload.password,
                display_name=payload.display_name,
                locale=payload.locale,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        await self._service.dispatch_emails(outcome.pending_emails)
        return outcome.response

    async def request_email_verification(
        self, *, user: User, ctx: RequestContext
    ) -> AcceptedMessageResponse:
        """Issue a fresh email verification token and queue email post-commit."""
        try:
            resp, pending_emails = await self._service.request_email_verification(
                self._session, user=user, ctx=ctx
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

    async def confirm_email_verification(
        self, *, payload: ConfirmEmailVerificationRequest, ctx: RequestContext
    ) -> AcceptedMessageResponse:
        """Consume single-use verification token atomically and mark email verified."""
        try:
            resp = await self._service.confirm_email_verification(
                self._session, raw_token=payload.token, ctx=ctx
            )
            await self._session.commit()
            return resp
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

    async def forgot_password(
        self, *, payload: ForgotPasswordRequest, ctx: RequestContext
    ) -> AcceptedMessageResponse:
        """Request password-reset email safely (anti-enumeration 202)."""
        try:
            resp, pending_emails = await self._service.request_password_reset(
                self._session, email=payload.email, ctx=ctx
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

    async def reset_password(
        self, *, payload: ResetPasswordRequest, ctx: RequestContext
    ) -> AcceptedMessageResponse:
        """Reset password atomically, revoke all sessions, and queue security alert."""
        try:
            resp, pending_emails = await self._service.confirm_password_reset(
                self._session,
                raw_token=payload.token,
                new_password=payload.new_password,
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

    async def login(
        self, *, payload: LoginRequest, response: Response, ctx: RequestContext
    ) -> AuthTokenResponse:
        """Authenticate, persist login/failure audit events, set cookies, & dispatch alerts."""
        try:
            issued = await self._service.login(
                self._session,
                email=payload.email,
                password=payload.password,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        await self._service.dispatch_emails(issued.pending_emails)
        _set_auth_cookies(
            response,
            refresh_token=issued.refresh_token,
            csrf_token=issued.csrf_token,
            settings=self._settings,
            remember_device=payload.remember_device,
        )
        return issued.response

    async def refresh_session(
        self, *, raw_refresh_token: str | None, response: Response, ctx: RequestContext
    ) -> AuthTokenResponse:
        """Rotate refresh token, persist revocation on reuse, and refresh cookies."""
        try:
            issued = await self._service.refresh(
                self._session,
                raw_refresh_token=raw_refresh_token,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        _set_auth_cookies(
            response,
            refresh_token=issued.refresh_token,
            csrf_token=issued.csrf_token,
            settings=self._settings,
        )
        return issued.response

    async def logout(self, *, raw_refresh_token: str | None, ctx: RequestContext) -> Response:
        """Revoke current refresh family and clear auth cookies."""
        try:
            await self._service.logout(
                self._session,
                raw_refresh_token=raw_refresh_token,
                ctx=ctx,
            )
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        resp = Response(status_code=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(resp)
        return resp

    async def logout_all(self, *, user: User, ctx: RequestContext) -> Response:
        """Revoke all active refresh families for the authenticated user."""
        try:
            await self._service.logout_all(self._session, user=user, ctx=ctx)
            await self._session.commit()
        except Exception:
            await self._session.rollback()
            raise

        resp = Response(status_code=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(resp)
        return resp

    async def get_me(self, *, user: User) -> UserPublic:
        """Map authenticated user ORM model plus active workspace memberships to public DTO."""
        memberships = await self._workspace_access.list_memberships(self._session, user=user)
        base = self._service.build_user_public(user)
        return base.model_copy(update={"memberships": memberships})

    async def delete_account(
        self, *, user: User, payload: DeleteAccountRequest, ctx: RequestContext
    ) -> Response:
        """Re-authenticate (password or email), delete account + S3 data, and clear cookies."""
        try:
            await self._service.delete_account(
                self._session,
                user=user,
                password=payload.password,
                confirm_email=payload.confirm_email,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        resp = Response(status_code=status.HTTP_204_NO_CONTENT)
        _clear_auth_cookies(resp)
        return resp
