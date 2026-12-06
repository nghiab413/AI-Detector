"""Authentication and account HTTP routes (each endpoint invokes one AuthController method)."""

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.controllers.auth_controller import REFRESH_COOKIE_NAME, AuthController
from app.controllers.deps import (
    Permission,
    RequestContext,
    get_auth_controller,
    get_current_user,
    get_request_context,
    require,
    verify_csrf,
)
from app.core.policy import public_endpoint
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

auth_router = APIRouter(prefix="/auth", tags=["auth"])
account_router = APIRouter(tags=["account"])

AuthControllerDep = Annotated[AuthController, Depends(get_auth_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]
CurrentUserDep = Annotated[User, Depends(get_current_user)]


@auth_router.post(
    "/register",
    response_model=RegisterResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@public_endpoint
async def register(
    payload: RegisterRequest,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> RegisterResponse:
    """Register a new account without disclosing whether the email already exists."""
    return await controller.register(payload=payload, ctx=ctx)


@auth_router.post("/login", response_model=AuthTokenResponse)
@public_endpoint
async def login(
    payload: LoginRequest,
    response: Response,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AuthTokenResponse:
    """Authenticate and issue an in-memory access token plus HttpOnly refresh cookie."""
    return await controller.login(payload=payload, response=response, ctx=ctx)


@auth_router.post(
    "/refresh",
    response_model=AuthTokenResponse,
    dependencies=[Depends(verify_csrf)],
)
@public_endpoint
async def refresh_session(
    request: Request,
    response: Response,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AuthTokenResponse:
    """Rotate refresh cookie and issue a fresh access JWT."""
    return await controller.refresh_session(
        raw_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
        response=response,
        ctx=ctx,
    )


@auth_router.post(
    "/logout",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(verify_csrf)],
)
@public_endpoint
async def logout(
    request: Request,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Revoke the current refresh token family and clear auth cookies."""
    return await controller.logout(
        raw_refresh_token=request.cookies.get(REFRESH_COOKIE_NAME),
        ctx=ctx,
    )


@auth_router.post(
    "/logout-all",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.SESSION_MANAGE))],
)
async def logout_all(
    current_user: CurrentUserDep,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Revoke every active session of the authenticated user."""
    return await controller.logout_all(user=current_user, ctx=ctx)


@auth_router.get(
    "/me",
    response_model=UserPublic,
    dependencies=[Depends(require(Permission.PROFILE_READ))],
)
async def get_me(
    current_user: CurrentUserDep,
    controller: AuthControllerDep,
) -> UserPublic:
    """Return the authenticated user's public profile and workspace memberships."""
    return await controller.get_me(user=current_user)


@auth_router.post(
    "/verify-email/request",
    response_model=AcceptedMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
    dependencies=[Depends(require(Permission.PROFILE_UPDATE))],
)
async def request_email_verification(
    current_user: CurrentUserDep,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Resend a single-use 24h email verification link to the authenticated user."""
    return await controller.request_email_verification(user=current_user, ctx=ctx)


@auth_router.post(
    "/verify-email/confirm",
    response_model=AcceptedMessageResponse,
)
@public_endpoint
async def confirm_email_verification(
    payload: ConfirmEmailVerificationRequest,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Verify user email address using single-use token."""
    return await controller.confirm_email_verification(payload=payload, ctx=ctx)


@auth_router.post(
    "/forgot-password",
    response_model=AcceptedMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
@public_endpoint
async def forgot_password(
    payload: ForgotPasswordRequest,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Send password reset instructions without disclosing account existence."""
    return await controller.forgot_password(payload=payload, ctx=ctx)


@auth_router.post(
    "/reset-password",
    response_model=AcceptedMessageResponse,
)
@public_endpoint
async def reset_password(
    payload: ResetPasswordRequest,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> AcceptedMessageResponse:
    """Reset account password using single-use token and revoke all active sessions."""
    return await controller.reset_password(payload=payload, ctx=ctx)


@account_router.delete(
    "/account",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require(Permission.PROFILE_DELETE))],
)
async def delete_account(
    payload: DeleteAccountRequest,
    current_user: CurrentUserDep,
    controller: AuthControllerDep,
    ctx: RequestCtxDep,
) -> Response:
    """Re-verify password and permanently delete account and owned records."""
    return await controller.delete_account(user=current_user, payload=payload, ctx=ctx)
