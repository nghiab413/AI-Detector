/**
 * Client-side RBAC permission mirror (`can()` / `useCan()`).
 * UI gating is UX only — the backend Policy Engine (`app/core/policy.py`) is always authoritative.
 */

import { useSyncExternalStore } from "react";
import type { UserPublic, WorkspaceMembership, WorkspaceRole } from "../schemas/api";
import { useAuth } from "./useAuth";

export type Permission =
  | "profile:read"
  | "profile:update"
  | "profile:delete"
  | "workspace:list"
  | "workspace:create"
  | "workspace:read"
  | "workspace:update"
  | "workspace:delete"
  | "workspace:owner_transfer"
  | "member:read"
  | "member:invite"
  | "member:manage"
  | "campaign:read"
  | "campaign:manage"
  | "calendar:read"
  | "folder:read"
  | "folder:manage"
  | "tag:read"
  | "tag:manage"
  | "document:create"
  | "document:read"
  | "document:update"
  | "document:delete"
  | "document:purge"
  | "analysis:create"
  | "analysis:read"
  | "analysis:delete"
  | "analysis:rerun"
  | "similarity:read"
  | "similarity:rerun"
  | "chat:use"
  | "reference:read"
  | "reference:manage"
  | "job:read"
  | "notification:read"
  | "review:read"
  | "review:decide"
  | "note:read"
  | "note:create"
  | "appeal:create"
  | "appeal:resolve"
  | "share:manage"
  | "export:create"
  | "api_key:manage"
  | "webhook:manage"
  | "analytics:workspace:read"
  | "admin:analytics:read"
  | "admin:user:manage"
  | "admin:audit:read"
  | "admin:settings:manage";

const ADMIN_PERMISSIONS = new Set<Permission>([
  "admin:analytics:read",
  "admin:user:manage",
  "admin:audit:read",
  "admin:settings:manage",
]);

const SELF_PERMISSIONS = new Set<Permission>([
  "profile:read",
  "profile:update",
  "profile:delete",
  "workspace:list",
  "workspace:create",
  "calendar:read",
  "document:create",
  "document:read",
  "document:update",
  "document:delete",
  "analysis:create",
  "analysis:read",
  "analysis:delete",
  "analysis:rerun",
  "chat:use",
  "job:read",
  "notification:read",
  "api_key:manage",
]);

const REVIEWER_PERMS = new Set<Permission>([
  "workspace:read",
  "workspace:update",
  "member:read",
  "member:invite",
  "member:manage",
  "campaign:read",
  "campaign:manage",
  "calendar:read",
  "folder:read",
  "folder:manage",
  "tag:read",
  "tag:manage",
  "document:create",
  "document:read",
  "document:update",
  "document:delete",
  "document:purge",
  "analysis:create",
  "analysis:read",
  "analysis:delete",
  "analysis:rerun",
  "similarity:read",
  "similarity:rerun",
  "chat:use",
  "reference:read",
  "reference:manage",
  "job:read",
  "notification:read",
  "review:read",
  "review:decide",
  "note:read",
  "note:create",
  "appeal:resolve",
  "share:manage",
  "export:create",
  "api_key:manage",
  "webhook:manage",
  "analytics:workspace:read",
]);

const OWNER_PERMS = new Set<Permission>([
  ...REVIEWER_PERMS,
  "workspace:delete",
  "workspace:owner_transfer",
]);

const AUTHOR_PERMS = new Set<Permission>([
  "workspace:read",
  "member:read",
  "campaign:read",
  "calendar:read",
  "folder:read",
  "folder:manage",
  "tag:read",
  "document:create",
  "document:read",
  "document:update",
  "document:delete",
  "document:purge",
  "analysis:create",
  "analysis:read",
  "analysis:delete",
  "analysis:rerun",
  "similarity:read",
  "similarity:rerun",
  "chat:use",
  "job:read",
  "notification:read",
  "note:read",
  "note:create",
  "appeal:create",
  "share:manage",
  "export:create",
  "api_key:manage",
]);

const MEMBER_PERMS = new Set<Permission>([
  "workspace:read",
  "member:read",
  "campaign:read",
  "calendar:read",
  "folder:read",
  "tag:read",
  "document:read",
  "analysis:read",
  "similarity:read",
  "notification:read",
]);

const GUEST_PERMS = new Set<Permission>([
  "workspace:read",
  "campaign:read",
  "calendar:read",
  "folder:read",
  "tag:read",
  "document:read",
  "analysis:read",
  "similarity:read",
]);

const ROLE_PERM_MAP: Record<WorkspaceRole, Set<Permission>> = {
  reviewer: REVIEWER_PERMS,
  author: AUTHOR_PERMS,
  member: MEMBER_PERMS,
  guest: GUEST_PERMS,
};

let activeWorkspaceIdState: string | null = null;
const wsListeners = new Set<() => void>();

export function setActiveWorkspaceId(workspaceId: string | null): void {
  if (activeWorkspaceIdState !== workspaceId) {
    activeWorkspaceIdState = workspaceId;
    for (const listener of wsListeners) {
      listener();
    }
  }
}

export function getActiveWorkspaceId(): string | null {
  return activeWorkspaceIdState;
}

function subscribeWorkspace(listener: () => void): () => void {
  wsListeners.add(listener);
  return () => {
    wsListeners.delete(listener);
  };
}

/** Pure RBAC permission evaluator matching backend deny-by-default policy. */
export function hasPermission(
  user: UserPublic | null,
  permission: Permission,
  workspaceId?: string | null,
): boolean {
  if (!user) return false;
  const sysRole = user.system_role ?? user.role;

  if (ADMIN_PERMISSIONS.has(permission)) {
    return sysRole === "admin";
  }

  const memberships = user.memberships ?? [];
  if (workspaceId) {
    const membership = memberships.find((m) => m.workspace_id === workspaceId);
    if (!membership) return false;
    if (membership.is_owner && membership.role === "reviewer") {
      return OWNER_PERMS.has(permission);
    }
    return ROLE_PERM_MAP[membership.role].has(permission);
  }

  // Without explicit workspaceId, check active memberships first, then self-account permissions
  if (SELF_PERMISSIONS.has(permission)) {
    return true;
  }
  return memberships.some((m) =>
    m.is_owner && m.role === "reviewer"
      ? OWNER_PERMS.has(permission)
      : ROLE_PERM_MAP[m.role].has(permission),
  );
}

export interface UseCanResult {
  can: (permission: Permission, workspaceId?: string | null) => boolean;
  isAdmin: boolean;
  memberships: WorkspaceMembership[];
  activeWorkspaceId: string | null;
  activeMembership: WorkspaceMembership | null;
  setActiveWorkspaceId: (workspaceId: string | null) => void;
}

/** React hook providing `can(permission, workspaceId?)` and active workspace switcher state. */
export function useCan(): UseCanResult {
  const { user } = useAuth();
  const selectedWsId = useSyncExternalStore(
    subscribeWorkspace,
    getActiveWorkspaceId,
    getActiveWorkspaceId,
  );
  const memberships = user?.memberships ?? [];
  const effectiveWsId =
    selectedWsId && memberships.some((m) => m.workspace_id === selectedWsId)
      ? selectedWsId
      : (memberships[0]?.workspace_id ?? null);
  const activeMembership = memberships.find((m) => m.workspace_id === effectiveWsId) ?? null;

  return {
    can: (permission: Permission, workspaceId?: string | null) =>
      hasPermission(user, permission, workspaceId === undefined ? effectiveWsId : workspaceId),
    isAdmin: (user?.system_role ?? user?.role) === "admin",
    memberships,
    activeWorkspaceId: effectiveWsId,
    activeMembership,
    setActiveWorkspaceId,
  };
}
