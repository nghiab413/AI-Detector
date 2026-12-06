"""Parametrized RBAC Policy Engine matrix tests (deny-by-default, IDOR 404 vs 403, API keys)."""

import uuid

import pytest

from app.core.domain_errors import AppError
from app.core.policy import (
    ActorContext,
    Permission,
    ResourceContext,
    WorkspaceRole,
    authorize,
    effective_workspace_permissions,
)

_WS_ID = uuid.uuid4()
_OTHER_WS_ID = uuid.uuid4()
_ACTOR_ID = uuid.uuid4()
_OTHER_USER_ID = uuid.uuid4()


def _role_cases() -> list[tuple[WorkspaceRole, bool, Permission, bool, int | None]]:
    """Generate exhaustive (role, is_owner, permission, is_resource_owner, expected_status)."""
    cases: list[tuple[WorkspaceRole, bool, Permission, bool, int | None]] = []
    role_specs: list[tuple[WorkspaceRole, bool]] = [
        ("reviewer", True),
        ("reviewer", False),
        ("author", False),
        ("member", False),
        ("guest", False),
    ]
    admin_perms = {
        Permission.ADMIN_ANALYTICS_READ,
        Permission.ADMIN_USER_MANAGE,
        Permission.ADMIN_AUDIT_READ,
        Permission.ADMIN_SETTINGS_MANAGE,
        Permission.ADMIN_SUBMISSION_OVERRIDE,
    }
    for role, is_owner in role_specs:
        perm_map = effective_workspace_permissions(role, is_owner=is_owner)
        for perm in Permission:
            if perm in admin_perms:
                cases.append((role, is_owner, perm, True, 403))
                continue
            granted = perm_map.get(perm)
            for is_res_owner in (True, False):
                if granted is None:
                    expected: int | None = 403
                elif granted == "own" and not is_res_owner:
                    expected = 404
                else:
                    expected = None
                cases.append((role, is_owner, perm, is_res_owner, expected))
    return cases


@pytest.mark.parametrize(
    ("role", "is_owner", "permission", "is_res_owner", "expected_error"),
    _role_cases(),
)
def test_workspace_policy_matrix_matches_spec(
    role: WorkspaceRole,
    is_owner: bool,
    permission: Permission,
    is_res_owner: bool,
    expected_error: int | None,
) -> None:
    """Every (workspace_role x is_owner x ownership x Permission) matches 10-rbac-policy."""
    actor = ActorContext(
        user_id=_ACTOR_ID,
        system_role="user",
        workspace_id=_WS_ID,
        workspace_role=role,
        is_workspace_owner=is_owner,
    )
    resource = ResourceContext(
        workspace_id=_WS_ID,
        owner_id=_ACTOR_ID if is_res_owner else _OTHER_USER_ID,
        is_public_in_workspace=True,
    )
    if expected_error is None:
        decision = authorize(actor, permission, resource)
        assert decision.allowed is True
        assert decision.scope.workspace_id == _WS_ID
    else:
        with pytest.raises(AppError) as exc_info:
            authorize(actor, permission, resource)
        assert exc_info.value.status_code == expected_error


def test_non_member_idor_returns_404_not_403() -> None:
    """User outside workspace MUST receive 404 Not Found to prevent resource enumeration."""
    outsider = ActorContext(user_id=_ACTOR_ID, system_role="user", workspace_role=None)
    for perm in (
        Permission.WORKSPACE_READ,
        Permission.DOCUMENT_READ,
        Permission.CAMPAIGN_MANAGE,
        Permission.REVIEW_DECIDE,
    ):
        with pytest.raises(AppError) as exc_info:
            authorize(outsider, perm, ResourceContext(workspace_id=_WS_ID))
        assert exc_info.value.status_code == 404

    # Member of Workspace A accessing Workspace B -> 404
    ws_a_reviewer = ActorContext(
        user_id=_ACTOR_ID,
        system_role="user",
        workspace_id=_WS_ID,
        workspace_role="reviewer",
        is_workspace_owner=True,
    )
    with pytest.raises(AppError) as exc_info:
        authorize(
            ws_a_reviewer,
            Permission.DOCUMENT_READ,
            ResourceContext(workspace_id=_OTHER_WS_ID),
        )
    assert exc_info.value.status_code == 404


def test_guest_and_member_boundaries_and_finalized_submission_lock() -> None:
    """Guest write -> 403; member non-public read -> 403; author editing finalized doc -> 409."""
    guest = ActorContext(
        user_id=_ACTOR_ID, system_role="user", workspace_id=_WS_ID, workspace_role="guest"
    )
    for write_perm in (
        Permission.DOCUMENT_CREATE,
        Permission.DOCUMENT_UPDATE,
        Permission.CAMPAIGN_MANAGE,
        Permission.REVIEW_DECIDE,
    ):
        with pytest.raises(AppError) as exc_info:
            authorize(guest, write_perm, ResourceContext(workspace_id=_WS_ID))
        assert exc_info.value.status_code == 403

    member = ActorContext(
        user_id=_ACTOR_ID, system_role="user", workspace_id=_WS_ID, workspace_role="member"
    )
    with pytest.raises(AppError) as exc_info:
        authorize(
            member,
            Permission.DOCUMENT_READ,
            ResourceContext(workspace_id=_WS_ID, is_public_in_workspace=False),
        )
    assert exc_info.value.status_code == 403

    author = ActorContext(
        user_id=_ACTOR_ID, system_role="user", workspace_id=_WS_ID, workspace_role="author"
    )
    with pytest.raises(AppError) as exc_info:
        authorize(
            author,
            Permission.DOCUMENT_UPDATE,
            ResourceContext(workspace_id=_WS_ID, owner_id=_ACTOR_ID, is_final=True),
        )
    assert exc_info.value.status_code == 409


def test_admin_permissions_and_audited_submission_read() -> None:
    """Admin can run ADMIN_* with audit flag; reading user submissions outside WS requires audit."""
    admin = ActorContext(user_id=_ACTOR_ID, system_role="admin")
    dec_admin = authorize(admin, Permission.ADMIN_AUDIT_READ)
    assert dec_admin.allowed is True
    assert dec_admin.audit_required is True

    # Admin reading user submission content outside workspace -> allowed ONLY with audit_required
    dec_read = authorize(
        admin,
        Permission.DOCUMENT_READ,
        ResourceContext(workspace_id=_WS_ID, owner_id=_OTHER_USER_ID, is_submission_content=True),
    )
    assert dec_read.allowed is True
    assert dec_read.audit_required is True
    assert dec_read.audit_action == "admin.read_submission_content"

    # Admin still gets 404 for non-submission workspace resources they aren't a member of
    with pytest.raises(AppError) as exc_info:
        authorize(
            admin,
            Permission.CAMPAIGN_MANAGE,
            ResourceContext(workspace_id=_WS_ID, is_submission_content=False),
        )
    assert exc_info.value.status_code == 404


def test_api_key_scope_intersection_and_personal_scope_idor() -> None:
    """API key permissions are strictly capped to key.scopes ∩ actor permissions."""
    reviewer_with_narrow_key = ActorContext(
        user_id=_ACTOR_ID,
        system_role="user",
        workspace_id=_WS_ID,
        workspace_role="reviewer",
        api_key_scopes=frozenset({Permission.DOCUMENT_READ}),
    )
    assert authorize(
        reviewer_with_narrow_key, Permission.DOCUMENT_READ, ResourceContext(workspace_id=_WS_ID)
    ).allowed
    with pytest.raises(AppError) as exc_info:
        authorize(
            reviewer_with_narrow_key, Permission.REVIEW_DECIDE, ResourceContext(workspace_id=_WS_ID)
        )
    assert exc_info.value.status_code == 403

    # Personal scope: own resource allowed, other user's resource -> 404, non-self perm -> 403
    personal = ActorContext(user_id=_ACTOR_ID, system_role="user")
    assert authorize(
        personal, Permission.DOCUMENT_READ, ResourceContext(owner_id=_ACTOR_ID)
    ).allowed
    with pytest.raises(AppError) as exc_info:
        authorize(personal, Permission.DOCUMENT_READ, ResourceContext(owner_id=_OTHER_USER_ID))
    assert exc_info.value.status_code == 404
    with pytest.raises(AppError) as exc_info:
        authorize(personal, Permission.REVIEW_DECIDE)
    assert exc_info.value.status_code == 403
