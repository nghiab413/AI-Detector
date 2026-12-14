"""Layer 1: OAuth 2.0 PKCE routes (/auth/oauth/* public, /me/oauth/* RBAC-protected)."""

from typing import Annotated

from fastapi import APIRouter, Body, Depends, Query, Request, Response, status
from fastapi.responses import RedirectResponse

from app.controllers.deps import (
    RequestContext,
    get_current_user,
    get_oauth_controller,
    get_request_context,
    require,
)
from app.controllers.oauth_controller import OAuthController
from app.core.policy import Permission, public_endpoint
from app.models.user import User
from app.schemas.oauth import (
    LinkedOAuthAccountsResponse,
    OAuthLinkStartRequest,
    OAuthLinkStartResponse,
    OAuthProviderName,
)

oauth_auth_router = APIRouter(prefix="/auth/oauth", tags=["oauth"])
oauth_me_router = APIRouter(prefix="/me/oauth", tags=["oauth"])

OAuthControllerDep = Annotated[OAuthController, Depends(get_oauth_controller)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]

_OAUTH_TX_COOKIE_NAME = "oauth_tx"


@oauth_auth_router.get("/{provider}/start")
@public_endpoint
async def start_oauth(
    provider: OAuthProviderName,
    request: Request,
    controller: OAuthControllerDep,
    ctx: RequestCtxDep,
    next_path: Annotated[str | None, Query(alias="next", max_length=256)] = None,
    redirect_uri: Annotated[str | None, Query(max_length=512)] = None,
    locale: Annotated[str | None, Query(max_length=16)] = None,
) -> RedirectResponse:
    """Redirect browser to Google OIDC or Facebook Graph authorization endpoint."""
    return await controller.start(
        provider=provider,
        next_path=next_path,
        redirect_uri=redirect_uri,
        locale=locale,
        accept_header=request.headers.get("accept", ""),
        ctx=ctx,
    )


@oauth_auth_router.get("/{provider}/callback")
@public_endpoint
async def oauth_callback(
    provider: OAuthProviderName,
    request: Request,
    controller: OAuthControllerDep,
    ctx: RequestCtxDep,
    code: Annotated[str | None, Query(max_length=2048)] = None,
    state: Annotated[str | None, Query(max_length=512)] = None,
    error: Annotated[str | None, Query(max_length=128)] = None,
) -> RedirectResponse:
    """Handle Google/Facebook callback, establish session/link, and redirect back to SPA."""
    return await controller.callback(
        provider=provider,
        code=code,
        state=state,
        error=error,
        cookie_raw=request.cookies.get(_OAUTH_TX_COOKIE_NAME),
        ctx=ctx,
    )


@oauth_me_router.post(
    "/{provider}/link-start",
    response_model=OAuthLinkStartResponse,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def start_oauth_link(
    provider: OAuthProviderName,
    response: Response,
    current_user: CurrentUserDep,
    controller: OAuthControllerDep,
    ctx: RequestCtxDep,
    payload: Annotated[OAuthLinkStartRequest | None, Body()] = None,
) -> OAuthLinkStartResponse:
    """Generate provider authorize URL bound to the authenticated user for linking."""
    return await controller.start_link(
        user=current_user,
        provider=provider,
        payload=payload,
        response=response,
        ctx=ctx,
    )


@oauth_me_router.get(
    "",
    response_model=LinkedOAuthAccountsResponse,
    dependencies=[Depends(require(Permission.PROFILE_READ))],
)
async def list_my_oauth_accounts(
    current_user: CurrentUserDep,
    controller: OAuthControllerDep,
) -> LinkedOAuthAccountsResponse:
    """List external OAuth providers currently linked to the authenticated user."""
    return await controller.list_linked_accounts(user=current_user)


@oauth_me_router.delete(
    "/{provider}",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def unlink_my_oauth_account(
    provider: OAuthProviderName,
    current_user: CurrentUserDep,
    controller: OAuthControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Remove linked external OAuth identity unless it is the sole sign-in method."""
    return await controller.unlink_account(user=current_user, provider=provider, ctx=ctx)
