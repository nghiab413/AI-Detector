"""Authentication and account HTTP routers (thin HTTP layer, zero business logic)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import (
    CSRF_COOKIE_NAME,
    REFRESH_COOKIE_NAME,
    get_app_settings,
    get_auth_service,
    get_current_user,
    get_request_context,
    verify_csrf,
)
from app.core.config import Settings
from app.db.session import get_db_session
from app.models.user import User
from app.schemas.user import (
    AuthTokenResponse,
    ChangePasswordRequest,
    DeleteAccountRequest,
    LoginRequest,
    RegisterRequest,
    RegisterResponse,
    UserPublic,
)
from app.services.auth import AuthService, RequestContext

auth_router = APIRouter(prefix="/auth", tags=["auth"])
account_router = APIRouter(tags=["account"])

_REFRESH_COOKIE_PATH = "/api/v1/auth"

DbSessionDep = Annotated[AsyncSession, Depends(get_db_session)]
AuthServiceDep = Annotated[AuthService, Depends(get_auth_service)]
SettingsDep = Annotated[Settings, Depends(get_app_settings)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]


def _set_auth_cookies(
    response: Response, *, refresh_token: str, csrf_token: str, settings: Settings
) -> None:
    max_age = settings.jwt_refresh_ttl_days * 86400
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


@auth_router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def register(
    payload: RegisterRequest,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    ctx: RequestCtxDep,
) -> RegisterResponse:
    """Register a new account without disclosing whether the email already exists."""
    return await auth_service.register(
        session,
        email=payload.email,
        password=payload.password,
        ctx=ctx,
    )


@auth_router.post("/login", response_model=AuthTokenResponse)
async def login(
    payload: LoginRequest,
    response: Response,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
    ctx: RequestCtxDep,
) -> AuthTokenResponse:
    """Authenticate and issue an in-memory access token plus HttpOnly refresh cookie."""
    issued = await auth_service.login(
        session,
        email=payload.email,
        password=payload.password,
        ctx=ctx,
    )
    _set_auth_cookies(
        response,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        settings=settings,
    )
    return issued.response


@auth_router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    dependencies=[Depends(verify_csrf)],
)
async def refresh_session(
    request: Request,
    response: Response,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    settings: SettingsDep,
    ctx: RequestCtxDep,
) -> AuthTokenResponse:
    """Rotate refresh cookie and issue a fresh access JWT."""
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    issued = await auth_service.refresh(session, raw_refresh_token=raw_refresh, ctx=ctx)
    _set_auth_cookies(
        response,
        refresh_token=issued.refresh_token,
        csrf_token=issued.csrf_token,
        settings=settings,
    )
    return issued.response


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
async def logout(
    request: Request,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Revoke the current refresh token family and clear auth cookies."""
    raw_refresh = request.cookies.get(REFRESH_COOKIE_NAME)
    await auth_service.logout(session, raw_refresh_token=raw_refresh, ctx=ctx)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(resp)
    return resp


@auth_router.post("/logout-all", status_code=status.HTTP_204_NO_CONTENT)
async def logout_all(
    current_user: CurrentUserDep,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Revoke every active session of the authenticated user."""
    await auth_service.logout_all(session, user=current_user, ctx=ctx)
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(resp)
    return resp


@auth_router.post(
    "/change-password",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
async def change_password(
    payload: ChangePasswordRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Change password, revoke all refresh sessions, and clear auth cookies."""
    await auth_service.change_password(
        session,
        user=current_user,
        current_password=payload.current_password,
        new_password=payload.new_password,
        ctx=ctx,
    )
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(resp)
    return resp


@auth_router.get("/me", response_model=UserPublic)
async def get_me(current_user: CurrentUserDep) -> UserPublic:
    """Return the authenticated user's public profile."""
    return UserPublic.model_validate(current_user)


@account_router.delete("/account", status_code=status.HTTP_204_NO_CONTENT)
async def delete_account(
    payload: DeleteAccountRequest,
    current_user: CurrentUserDep,
    session: DbSessionDep,
    auth_service: AuthServiceDep,
    ctx: RequestCtxDep,
) -> Response:
    """Re-verify password and permanently delete account and owned records."""
    await auth_service.delete_account(
        session,
        user=current_user,
        password=payload.password,
        ctx=ctx,
    )
    resp = Response(status_code=status.HTTP_204_NO_CONTENT)
    _clear_auth_cookies(resp)
    return resp
