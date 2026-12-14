/** Route guard ensuring unauthenticated users are redirected to /login. */

import type { ReactNode } from "react";
import { Navigate, useLocation } from "react-router-dom";
import { useAuth } from "../lib/useAuth";

export function ProtectedRoute({
  children,
  requiredRole,
}: {
  children: ReactNode;
  requiredRole?: "user" | "admin";
}): ReactNode {
  const { user, isAuthenticated, initialized } = useAuth();
  const location = useLocation();

  if (!initialized) {
    return (
      <div
        role="status"
        aria-live="polite"
        className="flex min-h-[40vh] flex-col items-center justify-center gap-3 text-slate-600 dark:text-slate-300"
      >
        <div className="h-8 w-8 animate-spin rounded-full border-4 border-indigo-200 border-t-indigo-600 dark:border-slate-700 dark:border-t-indigo-400" />
        <p className="text-sm font-medium">Đang kiểm tra phiên đăng nhập...</p>
      </div>
    );
  }

  if (!isAuthenticated) {
    return <Navigate to="/login" state={{ from: location.pathname }} replace />;
  }

  if (requiredRole && user?.role !== requiredRole) {
    return (
      <div
        role="alert"
        className="mx-auto max-w-xl rounded-2xl border border-rose-200 bg-white p-8 text-center dark:border-rose-900 dark:bg-slate-900"
      >
        <h1 className="text-xl font-bold text-slate-900 dark:text-white">
          Không có quyền truy cập
        </h1>
        <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
          Trang này chỉ dành cho tài khoản quản trị viên.
        </p>
      </div>
    );
  }

  return <>{children}</>;
}
