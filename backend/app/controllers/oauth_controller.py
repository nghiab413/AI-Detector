"""Layer 2: OAuth 2.0 PKCE HTTP controller & transaction cookie manager."""

from fastapi import Response, status
from fastapi.responses import RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from app.controllers.auth_controller import set_auth_cookies
from app.core.config import Settings
from app.core.domain_errors import AppError
from app.models.user import User
from app.schemas.oauth import (
    LinkedOAuthAccountsResponse,
    OAuthLinkStartRequest,
    OAuthLinkStartResponse,
    OAuthProviderName,
)
from app.services.auth import RequestContext
from app.services.oauth import (
    OAUTH_TX_COOKIE_NAME,
    OAUTH_TX_COOKIE_PATH,
    OAuthService,
)
from app.services.profile import ProfileService


def _set_oauth_tx_cookie(response: Response, *, sealed_value: str, max_age: int) -> None:
    response.set_cookie(
        key=OAUTH_TX_COOKIE_NAME,
        value=sealed_value,
        max_age=max_age,
        httponly=True,
        secure=True,
        samesite="lax",
        path=OAUTH_TX_COOKIE_PATH,
    )


def _clear_oauth_tx_cookie(response: Response) -> None:
    response.delete_cookie(
        key=OAUTH_TX_COOKIE_NAME,
        path=OAUTH_TX_COOKIE_PATH,
        httponly=True,
        secure=True,
        samesite="lax",
    )


class OAuthController:
    """Orchestrate OAuth start/callback redirects, cookies, DB commits, and linking."""

    def __init__(
        self,
        *,
        session: AsyncSession,
        oauth_service: OAuthService,
        profile_service: ProfileService,
        settings: Settings,
    ) -> None:
        self._session = session
        self._oauth = oauth_service
        self._profile = profile_service
        self._settings = settings

    async def start(
        self,
        *,
        provider: OAuthProviderName,
        next_path: str | None,
        redirect_uri: str | None,
        locale: str | None,
        accept_header: str = "",
        ctx: RequestContext,
    ) -> RedirectResponse:
        """Start unauthenticated OAuth login/signup and redirect to external provider."""
        try:
            res = await self._oauth.start_login(
                provider=provider,
                next_path=next_path,
                redirect_uri=redirect_uri,
                locale=locale,
                ctx=ctx,
            )
        except AppError as exc:
            if exc.code == "OAUTH_PROVIDER_DISABLED" and "text/html" in accept_header.lower():
                fallback_url = f"/oauth/callback?provider={provider}&error=provider_disabled"
                redirect = RedirectResponse(url=fallback_url, status_code=status.HTTP_302_FOUND)
                redirect.headers["Cache-Control"] = "no-store"
                return redirect
            raise
        redirect = RedirectResponse(url=res.authorize_url, status_code=status.HTTP_302_FOUND)
        _set_oauth_tx_cookie(redirect, sealed_value=res.sealed_cookie, max_age=res.cookie_max_age)
        redirect.headers["Cache-Control"] = "no-store"
        return redirect

    async def callback(
        self,
        *,
        provider: OAuthProviderName,
        code: str | None,
        state: str | None,
        error: str | None,
        cookie_raw: str | None,
        ctx: RequestContext,
    ) -> RedirectResponse:
        """Verify provider callback, commit user/session/audit, and redirect back to SPA."""
        try:
            outcome = await self._oauth.handle_callback(
                self._session,
                provider=provider,
                code=code,
                state=state,
                error=error,
                cookie_raw=cookie_raw,
                ctx=ctx,
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise

        if outcome.issued is not None:
            await self._oauth.dispatch_emails(outcome.issued.pending_emails)

        redirect = RedirectResponse(url=outcome.redirect_url, status_code=status.HTTP_302_FOUND)
        _clear_oauth_tx_cookie(redirect)
        redirect.headers["Cache-Control"] = "no-store"
        if outcome.issued is not None:
            set_auth_cookies(
                redirect,
                refresh_token=outcome.issued.refresh_token,
                csrf_token=outcome.issued.csrf_token,
                settings=self._settings,
            )
        return redirect

    async def start_link(
        self,
        *,
        user: User,
        provider: OAuthProviderName,
        payload: OAuthLinkStartRequest | None,
        response: Response,
        ctx: RequestContext,
    ) -> OAuthLinkStartResponse:
        """Issue authorize URL and set CSRF-bound transaction cookie for authenticated linking."""
        res = await self._oauth.start_link(
            self._session,
            user=user,
            provider=provider,
            next_path=payload.next_path if payload is not None else None,
            redirect_uri=payload.redirect_uri if payload is not None else None,
            ctx=ctx,
        )
        _set_oauth_tx_cookie(response, sealed_value=res.sealed_cookie, max_age=res.cookie_max_age)
        response.headers["Cache-Control"] = "no-store"
        return OAuthLinkStartResponse(authorize_url=res.authorize_url)

    async def list_linked_accounts(self, *, user: User) -> LinkedOAuthAccountsResponse:
        """List linked external OAuth identities for authenticated user."""
        return await self._profile.list_linked_oauth_accounts(self._session, user=user)

    async def unlink_account(
        self,
        *,
        user: User,
        provider: OAuthProviderName,
        ctx: RequestContext,
    ) -> Response:
        """Unlink external provider unless it is the user's sole authentication method."""
        try:
            await self._profile.unlink_oauth_account(
                self._session, user=user, provider=provider, ctx=ctx
            )
            await self._session.commit()
        except AppError:
            await self._session.commit()
            raise
        except Exception:
            await self._session.rollback()
            raise
        return Response(status_code=status.HTTP_204_NO_CONTENT)
