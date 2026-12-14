"""Layer 1: Workspace, Member, Ownership & Invite routes (1 controller call per route)."""

import uuid
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Response, status

from app.controllers.deps import (
    AccessScope,
    Permission,
    RequestContext,
    get_current_user,
    get_request_context,
    get_workspace_controller,
    require,
)
from app.controllers.workspace_controller import WorkspaceController
from app.models.user import User
from app.schemas.user import AcceptedMessageResponse
from app.schemas.workspace import (
    AcceptInviteRequest,
    AcceptInviteResponse,
    CoverCompleteRequest,
    CoverInitRequest,
    CoverInitResponse,
    PaginatedWorkspaceMembers,
    TransferOwnershipRequest,
    UpdateMemberRoleRequest,
    WorkspaceCreateRequest,
    WorkspaceInviteCreateRequest,
    WorkspaceInviteListResponse,
    WorkspaceInviteOut,
    WorkspaceListResponse,
    WorkspaceMemberOut,
    WorkspaceRoleLiteral,
    WorkspaceSummaryOut,
    WorkspaceUpdateRequest,
)

workspaces_router = APIRouter(prefix="/workspaces", tags=["workspaces"])
invites_router = APIRouter(prefix="/invites", tags=["workspaces"])

CurrentUserDep = Annotated[User, Depends(get_current_user)]
WorkspaceCtrlDep = Annotated[WorkspaceController, Depends(get_workspace_controller)]
RequestCtxDep = Annotated[RequestContext, Depends(get_request_context)]


@workspaces_router.get("", response_model=WorkspaceListResponse)
async def list_workspaces(
    controller: WorkspaceCtrlDep,
    scope: Annotated[AccessScope, Depends(require(Permission.WORKSPACE_LIST))],
) -> WorkspaceListResponse:
    """List non-archived workspaces accessible by the authenticated user."""
    return await controller.list_workspaces(scope=scope)


@workspaces_router.post(
    "",
    response_model=WorkspaceSummaryOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require(Permission.WORKSPACE_CREATE))],
)
async def create_workspace(
    payload: WorkspaceCreateRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
) -> WorkspaceSummaryOut:
    """Create a workspace (verified email required; creator becomes owner)."""
    return await controller.create_workspace(user=current_user, payload=payload, ctx=ctx)


@workspaces_router.get("/{ws_id}", response_model=WorkspaceSummaryOut)
async def get_workspace(
    controller: WorkspaceCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_READ, workspace_id_param="ws_id")),
    ],
) -> WorkspaceSummaryOut:
    """Fetch workspace details scoped cleanly to caller membership."""
    return await controller.get_workspace(scope=scope)


@workspaces_router.patch("/{ws_id}", response_model=WorkspaceSummaryOut)
async def update_workspace(
    payload: WorkspaceUpdateRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_UPDATE, workspace_id_param="ws_id")),
    ],
) -> WorkspaceSummaryOut:
    """Update workspace configuration (reviewer/owner only)."""
    return await controller.update_workspace(
        scope=scope, actor=current_user, payload=payload, ctx=ctx
    )


@workspaces_router.delete("/{ws_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace(
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_DELETE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Soft-archive workspace (Owner only)."""
    return await controller.archive_workspace(scope=scope, actor=current_user, ctx=ctx)


@workspaces_router.post("/{ws_id}/cover/init", response_model=CoverInitResponse)
def init_workspace_cover_upload(
    payload: CoverInitRequest,
    controller: WorkspaceCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_UPDATE, workspace_id_param="ws_id")),
    ],
) -> CoverInitResponse:
    """Issue presigned PUT URL for workspace cover upload."""
    return controller.init_cover_upload(scope=scope, payload=payload)


@workspaces_router.post(
    "/{ws_id}/cover/complete",
    response_model=AcceptedMessageResponse,
    status_code=status.HTTP_202_ACCEPTED,
)
async def complete_workspace_cover_upload(
    payload: CoverCompleteRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_UPDATE, workspace_id_param="ws_id")),
    ],
) -> AcceptedMessageResponse:
    """Validate uploaded raw cover and enqueue EXIF sanitization job."""
    return await controller.complete_cover_upload(
        scope=scope, actor=current_user, payload=payload, ctx=ctx
    )


@workspaces_router.delete("/{ws_id}/cover", status_code=status.HTTP_204_NO_CONTENT)
async def delete_workspace_cover(
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_UPDATE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Remove workspace cover image from storage and database."""
    return await controller.delete_cover(scope=scope, actor=current_user, ctx=ctx)


@workspaces_router.post("/{ws_id}/transfer-ownership", response_model=WorkspaceMemberOut)
async def transfer_workspace_ownership(
    payload: TransferOwnershipRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_OWNER_TRANSFER, workspace_id_param="ws_id")),
    ],
) -> WorkspaceMemberOut:
    """Transfer owner flag atomically from current owner to an existing reviewer."""
    return await controller.transfer_ownership(
        scope=scope, actor=current_user, payload=payload, ctx=ctx
    )


@workspaces_router.get("/{ws_id}/members", response_model=PaginatedWorkspaceMembers)
async def list_workspace_members(
    controller: WorkspaceCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_READ, workspace_id_param="ws_id")),
    ],
    role: Annotated[WorkspaceRoleLiteral | None, Query()] = None,
    q: Annotated[str | None, Query(max_length=120)] = None,
    limit: Annotated[int, Query(ge=1, le=100)] = 20,
    offset: Annotated[int, Query(ge=0, le=10_000)] = 0,
) -> PaginatedWorkspaceMembers:
    """List workspace members (paginated, optional role and text filter)."""
    return await controller.list_members(
        scope=scope, role_filter=role, q=q, limit=limit, offset=offset
    )


@workspaces_router.patch("/{ws_id}/members/{uid}", response_model=WorkspaceMemberOut)
async def update_workspace_member_role(
    uid: uuid.UUID,
    payload: UpdateMemberRoleRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_MANAGE, workspace_id_param="ws_id")),
    ],
) -> WorkspaceMemberOut:
    """Update target member role (enforces sole-owner and non-owner guards)."""
    return await controller.update_member_role(
        scope=scope, actor=current_user, target_user_id=uid, payload=payload, ctx=ctx
    )


@workspaces_router.delete("/{ws_id}/members/{uid}", status_code=status.HTTP_204_NO_CONTENT)
async def remove_workspace_member(
    uid: uuid.UUID,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_MANAGE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Remove member from workspace (blocks removing sole or unpermitted owner)."""
    return await controller.remove_member(
        scope=scope, actor=current_user, target_user_id=uid, ctx=ctx
    )


@workspaces_router.post("/{ws_id}/leave", status_code=status.HTTP_204_NO_CONTENT)
async def leave_workspace(
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.WORKSPACE_READ, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Self-remove caller from workspace unless sole owner."""
    return await controller.leave_workspace(scope=scope, user=current_user, ctx=ctx)


@workspaces_router.get("/{ws_id}/invites", response_model=WorkspaceInviteListResponse)
async def list_workspace_invites(
    controller: WorkspaceCtrlDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_INVITE, workspace_id_param="ws_id")),
    ],
    include_inactive: Annotated[bool, Query()] = False,
) -> WorkspaceInviteListResponse:
    """List invitations for the workspace (never exposing plaintext codes/tokens)."""
    return await controller.list_invites(scope=scope, include_inactive=include_inactive)


@workspaces_router.post(
    "/{ws_id}/invites",
    response_model=WorkspaceInviteOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_workspace_invite(
    payload: WorkspaceInviteCreateRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_INVITE, workspace_id_param="ws_id")),
    ],
) -> WorkspaceInviteOut:
    """Issue email invitation or shareable code invitation (code returned once)."""
    return await controller.create_invite(scope=scope, actor=current_user, payload=payload, ctx=ctx)


@workspaces_router.post("/{ws_id}/invites/{invite_id}/rotate", response_model=WorkspaceInviteOut)
async def rotate_workspace_invite_code(
    invite_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_INVITE, workspace_id_param="ws_id")),
    ],
) -> WorkspaceInviteOut:
    """Revoke old code invitation and issue a freshly rotated code."""
    return await controller.rotate_invite_code(
        scope=scope, actor=current_user, invite_id=invite_id, ctx=ctx
    )


@workspaces_router.delete("/{ws_id}/invites/{invite_id}", status_code=status.HTTP_204_NO_CONTENT)
async def revoke_workspace_invite(
    invite_id: uuid.UUID,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
    scope: Annotated[
        AccessScope,
        Depends(require(Permission.MEMBER_INVITE, workspace_id_param="ws_id")),
    ],
) -> Response:
    """Revoke an existing invitation within the workspace."""
    return await controller.revoke_invite(
        scope=scope, actor=current_user, invite_id=invite_id, ctx=ctx
    )


@invites_router.post(
    "/accept",
    response_model=AcceptInviteResponse,
    dependencies=[Depends(require(Permission.WORKSPACE_LIST))],
)
async def accept_workspace_invite(
    payload: AcceptInviteRequest,
    current_user: CurrentUserDep,
    controller: WorkspaceCtrlDep,
    ctx: RequestCtxDep,
) -> AcceptInviteResponse:
    """Claim an email invite token or shareable code atomically (rate-limited)."""
    return await controller.accept_invite(user=current_user, payload=payload, ctx=ctx)
