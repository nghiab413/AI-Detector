/**
 * AIDetector v2 Application Shell (Stitch S00 design system).
 * Collapsible sidebar, Workspace Switcher, RBAC-gated nav, Topbar with search/bell/jobs/avatar,
 * Dark/Light toggle, zero inline styles (strict CSP), WCAG 2.1 AA landmarks.
 */

import {
  Activity,
  BarChart3,
  Bell,
  Calendar,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  Code2,
  FileCheck2,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  Moon,
  Search,
  Settings,
  Shield,
  SlidersHorizontal,
  Sun,
  Upload,
  Users,
} from "lucide-react";
import { type ReactNode, useState } from "react";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { logoutUser } from "../lib/apiClient";
import { type Permission, useCan } from "../lib/permissions";
import { useTheme } from "../lib/theme";
import { useAuth } from "../lib/useAuth";
import { RoleGate } from "./RoleGate";

interface NavItem {
  to: string;
  label: string;
  icon: typeof LayoutDashboard;
  permission?: Permission;
}

const PRIMARY_NAV: readonly NavItem[] = [
  { to: "/dashboard", label: "Tổng quan", icon: LayoutDashboard },
  { to: "/upload", label: "Tải lên", icon: Upload, permission: "document:create" },
  { to: "/calendar", label: "Lịch", icon: Calendar, permission: "calendar:read" },
  { to: "/documents", label: "Tài liệu", icon: FolderKanban, permission: "document:read" },
  { to: "/review-queue", label: "Hàng đợi duyệt", icon: CheckSquare, permission: "review:read" },
  { to: "/analytics", label: "Thống kê", icon: BarChart3, permission: "analytics:workspace:read" },
  { to: "/developer", label: "Nhà phát triển", icon: Code2, permission: "api_key:manage" },
  { to: "/settings", label: "Cài đặt", icon: Settings },
];

const ADMIN_NAV: readonly NavItem[] = [
  { to: "/admin/users", label: "Người dùng", icon: Users, permission: "admin:user:manage" },
  { to: "/admin/audit", label: "Nhật ký kiểm toán", icon: Shield, permission: "admin:audit:read" },
  {
    to: "/admin/settings",
    label: "Cấu hình hệ thống",
    icon: SlidersHorizontal,
    permission: "admin:settings:manage",
  },
];

export function AppShell({ children }: { children: ReactNode }): ReactNode {
  const { isAuthenticated, user } = useAuth();
  const { can, memberships, activeWorkspaceId, setActiveWorkspaceId } = useCan();
  const { theme, toggleTheme } = useTheme();
  const location = useLocation();
  const navigate = useNavigate();

  const [collapsed, setCollapsed] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);

  async function handleLogout(): Promise<void> {
    setLoggingOut(true);
    try {
      await logoutUser();
    } finally {
      setLoggingOut(false);
      navigate("/login", { replace: true });
    }
  }

  // Minimal public shell for /login, /register, and unauthenticated screens
  if (!isAuthenticated) {
    return (
      <div className="min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-slate-950 dark:text-slate-100">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
        >
          Chuyển tới nội dung chính
        </a>
        <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
          <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
            <Link
              to="/"
              className="flex items-center gap-2 text-base font-bold tracking-tight text-indigo-700 dark:text-indigo-400"
            >
              <FileCheck2 className="h-5 w-5" aria-hidden="true" />
              <span>AIDetector</span>
            </Link>
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
              className="rounded-lg border border-slate-300 p-2 text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>
          </div>
        </header>
        <main id="main-content" className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    );
  }

  const displayLabel = user?.display_name || user?.email || "";
  const initials = displayLabel.slice(0, 1).toUpperCase() || "U";

  return (
    <div className="flex min-h-screen bg-slate-50 text-slate-900 transition-colors dark:bg-slate-950 dark:text-slate-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-3 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Chuyển tới nội dung chính
      </a>

      {/* Left Collapsible Sidebar */}
      <aside
        aria-label="Thanh điều hướng chính"
        className={`hidden shrink-0 flex-col border-r border-slate-200 bg-white transition-all md:flex dark:border-slate-800 dark:bg-slate-900 ${
          collapsed ? "w-20" : "w-64"
        }`}
      >
        <div className="flex h-16 items-center justify-between border-b border-slate-200 px-4 dark:border-slate-800">
          <Link
            to="/dashboard"
            className="flex items-center gap-2 text-base font-bold tracking-tight text-indigo-700 dark:text-indigo-400"
          >
            <FileCheck2 className="h-5 w-5 shrink-0" aria-hidden="true" />
            {!collapsed && <span>AIDetector</span>}
          </Link>
          <button
            type="button"
            onClick={() => setCollapsed((prev) => !prev)}
            aria-label={collapsed ? "Mở rộng thanh bên" : "Thu gọn thanh bên"}
            aria-expanded={!collapsed}
            className="rounded-lg p-1.5 text-slate-600 hover:bg-slate-100 dark:text-slate-400 dark:hover:bg-slate-800"
          >
            {collapsed ? (
              <ChevronRight className="h-4 w-4" aria-hidden="true" />
            ) : (
              <ChevronLeft className="h-4 w-4" aria-hidden="true" />
            )}
          </button>
        </div>

        {/* Workspace Switcher */}
        {!collapsed && (
          <div className="border-b border-slate-200 p-3 dark:border-slate-800">
            <label
              htmlFor="workspace-switcher"
              className="mb-1 block text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400"
            >
              Workspace
            </label>
            <select
              id="workspace-switcher"
              aria-label="Chọn workspace"
              value={activeWorkspaceId ?? ""}
              onChange={(e) => setActiveWorkspaceId(e.target.value || null)}
              className="w-full rounded-lg border border-slate-300 bg-slate-50 px-2.5 py-1.5 text-sm font-medium text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            >
              {memberships.length === 0 ? (
                <option value="">Không gian cá nhân</option>
              ) : (
                memberships.map((m) => (
                  <option key={m.workspace_id} value={m.workspace_id}>
                    {m.workspace_name} ({m.is_owner ? "Owner" : m.role})
                  </option>
                ))
              )}
            </select>
          </div>
        )}

        <nav aria-label="Điều hướng chính" className="flex-1 space-y-1 overflow-y-auto p-3">
          {PRIMARY_NAV.map((item) => {
            if (item.permission && !can(item.permission)) {
              return null;
            }
            const Icon = item.icon;
            const active =
              location.pathname === item.to || location.pathname.startsWith(`${item.to}/`);
            return (
              <Link
                key={item.to}
                to={item.to}
                title={collapsed ? item.label : undefined}
                aria-current={active ? "page" : undefined}
                className={`flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-medium transition ${
                  active
                    ? "bg-indigo-50 text-indigo-700 dark:bg-indigo-950/70 dark:text-indigo-300"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                {!collapsed && <span className="truncate">{item.label}</span>}
              </Link>
            );
          })}

          <RoleGate permission="admin:analytics:read">
            <div className="pt-4">
              {!collapsed && (
                <p className="px-3 pb-1 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
                  Quản trị hệ thống
                </p>
              )}
              <div className="space-y-1">
                {ADMIN_NAV.map((item) => {
                  const Icon = item.icon;
                  const active = location.pathname.startsWith(item.to);
                  return (
                    <Link
                      key={item.to}
                      to={item.to}
                      title={collapsed ? item.label : undefined}
                      aria-current={active ? "page" : undefined}
                      className={`flex items-center gap-2.5 rounded-xl px-3 py-2 text-sm font-medium transition ${
                        active
                          ? "bg-teal-50 text-teal-800 dark:bg-teal-950/70 dark:text-teal-300"
                          : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                      }`}
                    >
                      <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                      {!collapsed && <span className="truncate">{item.label}</span>}
                    </Link>
                  );
                })}
              </div>
            </div>
          </RoleGate>
        </nav>
      </aside>

      {/* Main Column: Topbar + Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-slate-200 bg-white/95 px-4 backdrop-blur sm:px-6 dark:border-slate-800 dark:bg-slate-900/95">
          {/* Global Search Placeholder */}
          <div className="flex flex-1 items-center gap-3">
            <Link
              to="/dashboard"
              className="flex items-center gap-1.5 text-sm font-bold text-indigo-700 md:hidden dark:text-indigo-400"
            >
              <FileCheck2 className="h-5 w-5" aria-hidden="true" />
              <span>AIDetector</span>
            </Link>
            <div className="relative hidden w-full max-w-sm sm:block">
              <Search
                className="pointer-events-none absolute top-1/2 left-3 h-4 w-4 -translate-y-1/2 text-slate-400"
                aria-hidden="true"
              />
              <input
                type="search"
                aria-label="Tìm kiếm nhanh"
                placeholder="Tìm tài liệu, đợt nộp... (Ctrl+K)"
                className="w-full rounded-xl border border-slate-200 bg-slate-50 py-1.5 pr-3 pl-9 text-sm text-slate-900 placeholder:text-slate-400 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
            </div>
          </div>

          {/* Right Controls: Jobs indicator, Notification bell, Theme, User */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              aria-label="Tiến độ tác vụ nền"
              title="Hàng đợi tác vụ nền (SSE ở Phase 8)"
              className="rounded-lg border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Activity className="h-4 w-4" aria-hidden="true" />
            </button>

            <button
              type="button"
              aria-label="Thông báo"
              title="Trung tâm thông báo"
              className="relative rounded-lg border border-slate-200 p-2 text-slate-600 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Bell className="h-4 w-4" aria-hidden="true" />
              <span className="sr-only">Không có thông báo mới</span>
            </button>

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
              className="rounded-lg border border-slate-200 p-2 text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            <Link
              to="/settings"
              title="Hồ sơ & Bảo mật"
              className="hidden items-center gap-2 rounded-xl border border-slate-200 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 sm:inline-flex dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-indigo-600 text-xs font-bold text-white">
                {initials}
              </span>
              <span className="max-w-36 truncate">{displayLabel}</span>
            </Link>

            <button
              type="button"
              disabled={loggingOut}
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 transition hover:bg-slate-100 disabled:opacity-60 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Đăng xuất</span>
            </button>
          </div>
        </header>

        <main id="main-content" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    </div>
  );
}
