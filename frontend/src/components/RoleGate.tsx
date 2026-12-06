/**
 * Declarative RBAC guard component for conditional UI elements and protected routes.
 */

import type { ReactNode } from "react";
import { type Permission, useCan } from "../lib/permissions";
import { ForbiddenPage } from "../pages/ErrorPages";

export interface RoleGateProps {
  permission: Permission;
  workspaceId?: string | null;
  fallback?: ReactNode;
  showForbiddenPage?: boolean;
  children: ReactNode;
}

export function RoleGate({
  permission,
  workspaceId,
  fallback = null,
  showForbiddenPage = false,
  children,
}: RoleGateProps): ReactNode {
  const { can } = useCan();

  if (!can(permission, workspaceId)) {
    return showForbiddenPage ? <ForbiddenPage /> : fallback;
  }

  return children;
}
