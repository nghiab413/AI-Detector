/** Responsive accessible shell layout with dark/light toggle and navigation. */

import {
  LayoutDashboard,
  LogOut,
  Moon,
  Settings,
  ShieldCheck,
  Sun,
  Upload,
} from "lucide-react";
import type { ReactNode } from "react";
import { Link, NavLink, useNavigate } from "react-router-dom";
import { useQueryClient } from "@tanstack/react-query";
import { logoutUser } from "../lib/apiClient";
import { useTheme } from "../lib/theme";
import { useAuth } from "../lib/useAuth";

function navLinkClass({ isActive }: { isActive: boolean }): string {
  return [
    "inline-flex items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium transition-colors",
    isActive
      ? "bg-indigo-600 text-white dark:bg-indigo-500"
      : "text-slate-700 hover:bg-slate-200/70 dark:text-slate-200 dark:hover:bg-slate-800",
  ].join(" ");
}

export function Layout({ children }: { children: ReactNode }): ReactNode {
  const { user, isAuthenticated } = useAuth();
  const { theme, toggleTheme } = useTheme();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const handleLogout = async (): Promise<void> => {
    try {
      await logoutUser();
    } catch {
      // Auth store is always cleared in finally.
    }
    queryClient.clear();
    navigate("/login", { replace: true });
  };

  return (
    <div className="flex min-h-screen flex-col bg-slate-50 text-slate-900 dark:bg-slate-950 dark:text-slate-100">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:left-4 focus:top-4 focus:z-50 focus:rounded-lg focus:bg-indigo-600 focus:px-4 focus:py-2 focus:text-sm focus:font-semibold focus:text-white"
      >
        Chuyển tới nội dung chính
      </a>

      <header className="sticky top-0 z-30 border-b border-slate-200 bg-white/95 backdrop-blur dark:border-slate-800 dark:bg-slate-900/95">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <Link
            to={isAuthenticated ? "/dashboard" : "/login"}
            className="inline-flex items-center gap-2.5 text-lg font-bold tracking-tight text-slate-900 dark:text-white"
          >
            <span className="flex h-9 w-9 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-sm">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </span>
            <span>AIDetector</span>
          </Link>

          {isAuthenticated && (
            <nav aria-label="Điều hướng chính" className="flex flex-wrap items-center gap-1.5">
              <NavLink to="/dashboard" className={navLinkClass}>
                <LayoutDashboard className="h-4 w-4" aria-hidden="true" />
                <span>Tổng quan</span>
              </NavLink>
              <NavLink to="/upload" className={navLinkClass}>
                <Upload className="h-4 w-4" aria-hidden="true" />
                <span>Phân tích mới</span>
              </NavLink>
              <NavLink to="/settings" className={navLinkClass}>
                <Settings className="h-4 w-4" aria-hidden="true" />
                <span>Tài khoản</span>
              </NavLink>
              {user?.role === "admin" && (
                <NavLink to="/admin" className={navLinkClass}>
                  <ShieldCheck className="h-4 w-4" aria-hidden="true" />
                  <span>Quản trị</span>
                </NavLink>
              )}
            </nav>
          )}

          <div className="flex items-center gap-2">
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={theme === "dark" ? "Chuyển sang giao diện sáng" : "Chuyển sang giao diện tối"}
              className="inline-flex h-9 w-9 items-center justify-center rounded-lg border border-slate-200 bg-white text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
            </button>

            {isAuthenticated && user && (
              <div className="flex items-center gap-2">
                <span className="hidden max-w-44 truncate text-xs font-medium text-slate-600 sm:inline dark:text-slate-300">
                  {user.email}
                </span>
                <button
                  type="button"
                  onClick={() => {
                    void handleLogout();
                  }}
                  className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-sm font-medium text-slate-700 transition hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
                >
                  <LogOut className="h-4 w-4" aria-hidden="true" />
                  <span>Đăng xuất</span>
                </button>
              </div>
            )}
          </div>
        </div>
      </header>

      <main id="main-content" className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
        {children}
      </main>

      <footer className="border-t border-slate-200 bg-white py-4 text-center text-xs text-slate-600 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-400">
        <div className="mx-auto max-w-6xl px-4">
          AIDetector — Mọi kết quả phân tích chỉ mang tính ước lượng xác suất, không phải bằng chứng pháp lý.
        </div>
      </footer>
    </div>
  );
}
