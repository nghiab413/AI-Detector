/**
 * AIDetector v2 Application Shell (Stitch S00 + Language Switcher Top Bar).
 * Collapsible sidebar, Workspace Switcher, RBAC-gated nav, Topbar with search/jobs/bell/language/theme/avatar,
 * zero inline styles (strict CSP), WCAG 2.1 AA landmarks.
 */

import {
  Activity,
  BarChart3,
  Calendar,
  CheckSquare,
  ChevronLeft,
  ChevronRight,
  ClipboardList,
  Code2,
  FolderKanban,
  LayoutDashboard,
  LogOut,
  Menu,
  Moon,
  Search,
  Settings,
  Shield,
  ShieldCheck,
  SlidersHorizontal,
  Sun,
  Upload,
  Users,
  X,
} from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { Link, useLocation, useNavigate } from "react-router-dom";
import { logoutUser } from "../lib/apiClient";
import { type Permission, useCan } from "../lib/permissions";
import { useTheme } from "../lib/theme";
import { useAuth } from "../lib/useAuth";
import { LanguageSwitcher } from "./LanguageSwitcher";
import { JobsDrawer } from "./realtime/JobsDrawer";
import { NotificationBellPopover } from "./realtime/NotificationBellPopover";
import { useRealtime } from "./realtime/RealtimeContext";
import { RoleGate } from "./RoleGate";

interface NavItem {
  to: string;
  labelKey:
    | "nav.dashboard"
    | "nav.workspaces"
    | "nav.campaigns"
    | "nav.upload"
    | "nav.calendar"
    | "nav.documents"
    | "nav.reviewQueue"
    | "nav.analytics"
    | "nav.developer"
    | "nav.settings";
  icon: typeof LayoutDashboard;
  permission?: Permission;
}

interface AdminNavItem {
  to: string;
  labelKey: "nav.adminUsers" | "nav.adminAudit" | "nav.adminSettings";
  icon: typeof Users;
  permission: Permission;
}

const PRIMARY_NAV: readonly NavItem[] = [
  { to: "/dashboard", labelKey: "nav.dashboard", icon: LayoutDashboard },
  { to: "/workspaces", labelKey: "nav.workspaces", icon: Users, permission: "workspace:list" },
  { to: "/campaigns", labelKey: "nav.campaigns", icon: ClipboardList, permission: "campaign:read" },
  { to: "/upload", labelKey: "nav.upload", icon: Upload, permission: "document:create" },
  { to: "/calendar", labelKey: "nav.calendar", icon: Calendar, permission: "calendar:read" },
  { to: "/documents", labelKey: "nav.documents", icon: FolderKanban, permission: "document:read" },
  { to: "/review-queue", labelKey: "nav.reviewQueue", icon: CheckSquare, permission: "review:read" },
  { to: "/analytics", labelKey: "nav.analytics", icon: BarChart3, permission: "analytics:workspace:read" },
  { to: "/developer", labelKey: "nav.developer", icon: Code2, permission: "api_key:manage" },
  { to: "/settings", labelKey: "nav.settings", icon: Settings },
];

const ADMIN_NAV: readonly AdminNavItem[] = [
  { to: "/admin/users", labelKey: "nav.adminUsers", icon: Users, permission: "admin:user:manage" },
  { to: "/admin/audit", labelKey: "nav.adminAudit", icon: Shield, permission: "admin:audit:read" },
  {
    to: "/admin/settings",
    labelKey: "nav.adminSettings",
    icon: SlidersHorizontal,
    permission: "admin:settings:manage",
  },
];

const FULL_BLEED_AUTH_PATHS = new Set([
  "/login",
  "/register",
  "/forgot-password",
  "/reset-password",
  "/verify-email",
  "/oauth/callback",
]);

export function AppShell({ children }: { children: ReactNode }): ReactNode {
  const { t } = useTranslation("common");
  const { isAuthenticated, user } = useAuth();
  const { can, memberships, activeWorkspaceId, setActiveWorkspaceId } = useCan();
  const { theme, toggleTheme } = useTheme();
  const { activeJobsCount, jobsDrawerOpen, setJobsDrawerOpen } = useRealtime();
  const location = useLocation();
  const navigate = useNavigate();

  const [collapsed, setCollapsed] = useState(false);
  const [mobileNavOpen, setMobileNavOpen] = useState(false);
  const [loggingOut, setLoggingOut] = useState(false);
  const [globalQuery, setGlobalQuery] = useState("");
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  useEffect(() => {
    setMobileNavOpen(false);
  }, [location.pathname, location.search]);

  useEffect(() => {
    if (!isAuthenticated) return;
    function onKeyDown(e: KeyboardEvent): void {
      if ((e.ctrlKey || e.metaKey) && e.key.toLowerCase() === "k") {
        e.preventDefault();
        searchInputRef.current?.focus();
        searchInputRef.current?.select();
      } else if (e.key === "Escape") {
        setMobileNavOpen(false);
      }
    }
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [isAuthenticated]);

  function handleGlobalSearch(e: FormEvent<HTMLFormElement>): void {
    e.preventDefault();
    const trimmed = globalQuery.trim();
    const params = new URLSearchParams();
    if (trimmed) {
      params.set("q", trimmed);
    }
    if (activeWorkspaceId) {
      params.set("workspace_id", activeWorkspaceId);
    }
    const qs = params.toString();
    navigate(qs ? `/documents?${qs}` : "/documents");
  }

  async function handleLogout(): Promise<void> {
    setLoggingOut(true);
    try {
      await logoutUser();
    } finally {
      setLoggingOut(false);
      navigate("/login", { replace: true });
    }
  }

  if (!isAuthenticated) {
    if (FULL_BLEED_AUTH_PATHS.has(location.pathname)) {
      return <>{children}</>;
    }
    return (
      <div className="min-h-screen bg-light-background text-light-on-background transition-colors dark:bg-dark-background dark:text-dark-on-background">
        <a
          href="#main-content"
          className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-light-primary focus:px-3 focus:py-2 focus:font-label focus:text-label-md focus:text-light-on-primary"
        >
          {t("shell.skipToContent")}
        </a>
        <header className="sticky top-0 z-30 border-b border-light-outline-variant bg-light-surface/95 backdrop-blur dark:border-dark-outline-variant dark:bg-dark-surface/95">
          <div className="mx-auto flex h-16 max-w-6xl items-center justify-between px-4 sm:px-6">
            <Link to="/" className="flex items-center gap-2">
              <div className="flex h-8 w-8 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                {t("brand.name")}
              </span>
            </Link>
            <div className="flex items-center gap-2.5">
              <LanguageSwitcher />
              <button
                type="button"
                onClick={toggleTheme}
                aria-label={theme === "dark" ? t("theme.toLight") : t("theme.toDark")}
                className="rounded border border-light-outline-variant p-2 text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
              >
                {theme === "dark" ? (
                  <Sun className="h-4 w-4" aria-hidden="true" />
                ) : (
                  <Moon className="h-4 w-4" aria-hidden="true" />
                )}
              </button>
            </div>
          </div>
        </header>
        <main id="main-content" className="mx-auto w-full max-w-6xl px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>
    );
  }

  const displayLabel = user?.display_name || user?.email || "";
  const initials =
    displayLabel
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "U";

  return (
    <div className="flex min-h-screen bg-light-background text-light-on-background transition-colors dark:bg-dark-background dark:text-dark-on-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-light-primary focus:px-3 focus:py-2 focus:font-label focus:text-label-md focus:text-light-on-primary"
      >
        {t("shell.skipToContent")}
      </a>

      {/* Left Collapsible Sidebar (Stitch S00) */}
      <aside
        aria-label={t("nav.primaryLabel")}
        className={`hidden shrink-0 flex-col justify-between border-r border-light-outline-variant bg-light-surface transition-all md:flex dark:border-dark-outline-variant dark:bg-dark-surface ${
          collapsed ? "w-20" : "w-60"
        }`}
      >
        <div className="flex flex-col">
          <div className="flex h-16 items-center justify-between border-b border-light-outline-variant px-4 dark:border-dark-outline-variant">
            <Link to="/dashboard" className="flex items-center gap-2">
              <div className="flex h-8 w-8 shrink-0 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              {!collapsed && (
                <span className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                  {t("brand.name")}
                </span>
              )}
            </Link>
            <button
              type="button"
              onClick={() => setCollapsed((prev) => !prev)}
              aria-label={collapsed ? t("shell.expandSidebar") : t("shell.collapseSidebar")}
              aria-expanded={!collapsed}
              className="rounded p-1.5 text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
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
            <div className="border-b border-light-outline-variant p-3 dark:border-dark-outline-variant">
              <label
                htmlFor="workspace-switcher"
                className="mb-1 block font-label text-label-sm uppercase tracking-wider text-light-on-surface-variant dark:text-dark-on-surface-variant"
              >
                {t("shell.workspaceLabel")}
              </label>
              <select
                id="workspace-switcher"
                aria-label={t("shell.selectWorkspace")}
                value={activeWorkspaceId ?? ""}
                onChange={(e) => setActiveWorkspaceId(e.target.value || null)}
                className="w-full rounded border border-light-outline-variant bg-light-surface-container-low px-2.5 py-1.5 font-label text-label-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface"
              >
                {memberships.length === 0 ? (
                  <option value="">{t("shell.personalWorkspace")}</option>
                ) : (
                  memberships.map((m) => (
                    <option key={m.workspace_id} value={m.workspace_id}>
                      {m.workspace_name} ({m.is_owner ? t("shell.ownerBadge") : m.role})
                    </option>
                  ))
                )}
              </select>
              <Link
                to={activeWorkspaceId ? `/workspaces/${activeWorkspaceId}` : "/workspaces"}
                className="mt-1.5 inline-block font-label text-label-sm text-light-primary hover:underline dark:text-dark-primary"
              >
                {t("shell.manageWorkspaces")}
              </Link>
            </div>
          )}

          <nav aria-label={t("nav.primaryLabel")} className="flex-1 space-y-1 overflow-y-auto p-3">
            {PRIMARY_NAV.map((item) => {
              if (item.permission && !can(item.permission)) {
                return null;
              }
              const Icon = item.icon;
              const label = t(item.labelKey);
              const active =
                location.pathname === item.to || location.pathname.startsWith(`${item.to}/`);
              return (
                <Link
                  key={item.to}
                  to={item.to}
                  title={collapsed ? label : undefined}
                  aria-current={active ? "page" : undefined}
                  className={`flex items-center gap-2 rounded px-3 py-2 transition-colors ${
                    active
                      ? "bg-light-primary-container font-label text-label-lg text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
                      : "font-body text-body-md text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                  }`}
                >
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                  {!collapsed && <span className="truncate">{label}</span>}
                </Link>
              );
            })}

            <RoleGate permission="admin:analytics:read">
              <div className="mt-3 border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
                {!collapsed && (
                  <p className="px-3 pb-1 font-label text-label-sm uppercase text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("nav.adminSection")}
                  </p>
                )}
                <div className="space-y-1">
                  {ADMIN_NAV.map((item) => {
                    const Icon = item.icon;
                    const label = t(item.labelKey);
                    const active = location.pathname.startsWith(item.to);
                    return (
                      <Link
                        key={item.to}
                        to={item.to}
                        title={collapsed ? label : undefined}
                        aria-current={active ? "page" : undefined}
                        className={`flex items-center gap-2 rounded px-3 py-2 transition-colors ${
                          active
                            ? "bg-light-secondary-container font-label text-label-lg text-light-on-secondary-container dark:bg-dark-secondary-container dark:text-dark-on-secondary-container"
                            : "font-body text-body-md text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                        }`}
                      >
                        <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                        {!collapsed && <span className="truncate">{label}</span>}
                      </Link>
                    );
                  })}
                </div>
              </div>
            </RoleGate>
          </nav>
        </div>

        {!collapsed && (
          <p className="px-5 py-3 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("brand.version")}
          </p>
        )}
      </aside>

      {/* Main Column: Topbar + Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-16 items-center justify-between gap-3 border-b border-light-outline-variant bg-light-surface/95 px-4 backdrop-blur sm:px-6 dark:border-dark-outline-variant dark:bg-dark-surface/95">
          {/* Global Search & Mobile Menu Trigger */}
          <div className="flex flex-1 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileNavOpen(true)}
              aria-label={t("shell.openMenu")}
              aria-expanded={mobileNavOpen}
              className="inline-flex h-9 w-9 items-center justify-center rounded border border-light-outline-variant text-light-on-surface-variant hover:bg-light-surface-container-low md:hidden dark:border-dark-outline-variant dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
            >
              <Menu className="h-4 w-4" aria-hidden="true" />
            </button>
            <Link to="/dashboard" className="flex items-center gap-2 md:hidden">
              <div className="flex h-7 w-7 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
                <ShieldCheck className="h-4 w-4" aria-hidden="true" />
              </div>
              <span className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                {t("brand.name")}
              </span>
            </Link>
            <form
              onSubmit={handleGlobalSearch}
              role="search"
              className="relative hidden w-full max-w-md items-center sm:flex"
            >
              <Search
                className="pointer-events-none absolute left-3 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                aria-hidden="true"
              />
              <input
                ref={searchInputRef}
                type="search"
                value={globalQuery}
                onChange={(e) => setGlobalQuery(e.target.value)}
                aria-label={t("shell.searchAria")}
                placeholder={t("shell.searchPlaceholder")}
                className="w-full rounded border border-light-outline-variant bg-light-surface-container-low py-1.5 pr-16 pl-9 font-body text-body-md text-light-on-surface placeholder:text-light-on-surface-variant focus:border-light-primary focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface dark:placeholder:text-dark-on-surface-variant"
              />
              <kbd className="pointer-events-none absolute right-2 rounded-sm border border-light-outline-variant bg-light-surface px-1.5 py-0.5 font-mono text-mono-sm text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface-variant">
                Ctrl+K
              </kbd>
            </form>
          </div>

          {/* Right Controls: Jobs, Notifications, Language, Theme, Avatar, Logout */}
          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={() => setJobsDrawerOpen(!jobsDrawerOpen)}
              aria-expanded={jobsDrawerOpen}
              aria-label={t("shell.jobsIndicator")}
              title={t("shell.jobsTitle")}
              className="relative inline-flex h-9 w-9 items-center justify-center rounded border border-light-outline-variant text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
            >
              <Activity className="h-4 w-4" aria-hidden="true" />
              {activeJobsCount > 0 ? (
                <span className="absolute -top-1.5 -right-1.5 inline-flex min-w-4 items-center justify-center rounded-full bg-light-primary px-1 font-label text-label-sm leading-4 text-light-on-primary tabular-nums dark:bg-dark-primary dark:text-dark-on-primary">
                  {activeJobsCount > 99 ? "99+" : activeJobsCount}
                </span>
              ) : (
                <span className="sr-only">{t("shell.jobsIdle")}</span>
              )}
            </button>

            <NotificationBellPopover />

            <LanguageSwitcher />

            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? t("theme.toLight") : t("theme.toDark")}
              className="inline-flex h-9 w-9 items-center justify-center rounded border border-light-outline-variant text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            <Link
              to="/settings"
              title={t("shell.profileMenuTitle")}
              className="hidden items-center gap-2 rounded-full border border-light-outline-variant py-1 pr-2.5 pl-1.5 font-label text-label-md text-light-on-surface transition hover:bg-light-surface-container-low sm:inline-flex dark:border-dark-outline-variant dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
            >
              <span className="flex h-6 w-6 items-center justify-center rounded-full bg-light-primary font-label text-label-sm text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
                {initials}
              </span>
              <span className="max-w-32 truncate">{displayLabel}</span>
            </Link>

            <button
              type="button"
              disabled={loggingOut}
              onClick={() => void handleLogout()}
              className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant px-2.5 py-1.5 font-label text-label-md text-light-on-surface transition hover:bg-light-surface-container-low disabled:opacity-60 dark:border-dark-outline-variant dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
            >
              <LogOut className="h-3.5 w-3.5" aria-hidden="true" />
              <span className="hidden sm:inline">{t("shell.logout")}</span>
            </button>
          </div>
        </header>

        <main id="main-content" className="mx-auto w-full max-w-5xl flex-1 px-4 py-6 sm:px-6">
          {children}
        </main>
      </div>

      {/* Mobile Navigation Drawer (< md) */}
      {mobileNavOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <button
            type="button"
            aria-label={t("shell.closeMenu")}
            onClick={() => setMobileNavOpen(false)}
            className="fixed inset-0 bg-slate-950/50 backdrop-blur-xs"
          />
          <aside
            role="dialog"
            aria-modal="true"
            aria-label={t("shell.mobileNavAria")}
            className="relative z-10 flex h-full w-72 max-w-[85vw] flex-col border-r border-light-outline-variant bg-light-surface shadow-2xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <div className="flex h-16 items-center justify-between border-b border-light-outline-variant px-4 dark:border-dark-outline-variant">
              <Link
                to="/dashboard"
                onClick={() => setMobileNavOpen(false)}
                className="flex items-center gap-2"
              >
                <div className="flex h-8 w-8 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                </div>
                <span className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
                  {t("brand.name")}
                </span>
              </Link>
              <button
                type="button"
                onClick={() => setMobileNavOpen(false)}
                aria-label={t("shell.closeMenu")}
                className="rounded p-1.5 text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
              >
                <X className="h-4 w-4" aria-hidden="true" />
              </button>
            </div>

            <div className="space-y-3 border-b border-light-outline-variant p-3 dark:border-dark-outline-variant">
              <form onSubmit={handleGlobalSearch} role="search" className="relative">
                <Search
                  className="pointer-events-none absolute left-3 top-2.5 h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
                  aria-hidden="true"
                />
                <input
                  type="search"
                  value={globalQuery}
                  onChange={(e) => setGlobalQuery(e.target.value)}
                  aria-label={t("shell.searchAria")}
                  placeholder={t("shell.searchPlaceholder")}
                  className="w-full rounded border border-light-outline-variant bg-light-surface-container-low py-1.5 pr-3 pl-9 font-body text-body-md text-light-on-surface focus:border-light-primary focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface"
                />
              </form>

              <div>
                <label
                  htmlFor="mobile-workspace-switcher"
                  className="mb-1 block font-label text-label-sm uppercase tracking-wider text-light-on-surface-variant dark:text-dark-on-surface-variant"
                >
                  {t("shell.workspaceLabel")}
                </label>
                <select
                  id="mobile-workspace-switcher"
                  value={activeWorkspaceId ?? ""}
                  onChange={(e) => setActiveWorkspaceId(e.target.value || null)}
                  className="w-full rounded border border-light-outline-variant bg-light-surface-container-low px-2.5 py-1.5 font-label text-label-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface"
                >
                  {memberships.length === 0 ? (
                    <option value="">{t("shell.personalWorkspace")}</option>
                  ) : (
                    memberships.map((m) => (
                      <option key={m.workspace_id} value={m.workspace_id}>
                        {m.workspace_name} ({m.is_owner ? t("shell.ownerBadge") : m.role})
                      </option>
                    ))
                  )}
                </select>
              </div>
            </div>

            <nav aria-label={t("nav.primaryLabel")} className="flex-1 space-y-1 overflow-y-auto p-3">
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
                    onClick={() => setMobileNavOpen(false)}
                    aria-current={active ? "page" : undefined}
                    className={`flex items-center gap-2.5 rounded px-3 py-2 transition-colors ${
                      active
                        ? "bg-light-primary-container font-label text-label-lg text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
                        : "font-body text-body-md text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                    }`}
                  >
                    <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                    <span className="truncate">{t(item.labelKey)}</span>
                  </Link>
                );
              })}

              <RoleGate permission="admin:analytics:read">
                <div className="mt-3 border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
                  <p className="px-3 pb-1 font-label text-label-sm uppercase text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("nav.adminSection")}
                  </p>
                  <div className="space-y-1">
                    {ADMIN_NAV.map((item) => {
                      const Icon = item.icon;
                      const active = location.pathname.startsWith(item.to);
                      return (
                        <Link
                          key={item.to}
                          to={item.to}
                          onClick={() => setMobileNavOpen(false)}
                          aria-current={active ? "page" : undefined}
                          className={`flex items-center gap-2.5 rounded px-3 py-2 transition-colors ${
                            active
                              ? "bg-light-secondary-container font-label text-label-lg text-light-on-secondary-container dark:bg-dark-secondary-container dark:text-dark-on-secondary-container"
                              : "font-body text-body-md text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                          }`}
                        >
                          <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                          <span className="truncate">{t(item.labelKey)}</span>
                        </Link>
                      );
                    })}
                  </div>
                </div>
              </RoleGate>
            </nav>
          </aside>
        </div>
      )}
      <JobsDrawer />
    </div>
  );
}
