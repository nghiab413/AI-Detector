"""Mandatory scope-enforcing repository base class (Phase 2 RBAC defense-in-depth)."""

from app.core.policy import AccessScope


class ScopeViolationError(RuntimeError):
    """Raised immediately when a repository query is invoked without a valid AccessScope."""


class ScopedRepository:
    """Base repository requiring explicit AccessScope on every user/workspace data query."""

    @staticmethod
    def require_scope(scope: AccessScope | None, *, require_workspace: bool = False) -> AccessScope:
        """Validate that `scope` is present and contains required tenant/user identifiers."""
        if scope is None or not isinstance(scope, AccessScope):
            raise ScopeViolationError(
                "Repository query rejected: an explicit AccessScope is mandatory."
            )
        if require_workspace and scope.workspace_id is None:
            raise ScopeViolationError(
                "Workspace-scoped repository query rejected: scope.workspace_id is None."
            )
        return scope
