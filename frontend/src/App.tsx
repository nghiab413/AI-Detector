/** Root application component with lazy-loaded React Router, TanStack Query, RBAC, Toast & Theme. */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, type ReactNode, Suspense, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { RoleGate } from "./components/RoleGate";
import { ToastProvider } from "./components/ToastProvider";
import { bootstrapAuthSession } from "./lib/apiClient";
import { ThemeProvider } from "./lib/theme";
import { useAuth } from "./lib/useAuth";
import { ForbiddenPage, NotFoundPage } from "./pages/ErrorPages";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";

const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const UploadPage = lazy(() =>
  import("./pages/UploadPage").then((m) => ({ default: m.UploadPage })),
);
const AnalysisDetailPage = lazy(() =>
  import("./pages/AnalysisDetailPage").then((m) => ({ default: m.AnalysisDetailPage })),
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);

function RouteSkeleton(): ReactNode {
  return (
    <div role="status" aria-label="Đang tải trang" className="space-y-4 py-8">
      <div className="h-8 w-56 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
      <div className="h-40 animate-pulse rounded-xl bg-slate-200/80 dark:bg-slate-800/70" />
    </div>
  );
}

function PhasePlaceholder({ title, phaseHint }: { title: string; phaseHint: string }): ReactNode {
  return (
    <section className="rounded-xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
      <h1 className="text-xl font-bold text-slate-900 dark:text-white">{title}</h1>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
        Tính năng này đang được chuẩn bị hoàn thiện ở {phaseHint}. Khung điều hướng và phân quyền RBAC đã sẵn sàng.
      </p>
    </section>
  );
}

function HomeRedirect(): ReactNode {
  const { isAuthenticated, initialized } = useAuth();
  if (!initialized) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600 dark:text-slate-400">
        Đang khởi tạo...
      </div>
    );
  }
  return <Navigate to={isAuthenticated ? "/dashboard" : "/login"} replace />;
}

export function AppRoutes(): ReactNode {
  useEffect(() => {
    void bootstrapAuthSession();
  }, []);

  return (
    <AppShell>
      <Suspense fallback={<RouteSkeleton />}>
        <Routes>
          <Route path="/" element={<HomeRedirect />} />
          <Route path="/login" element={<LoginPage />} />
          <Route path="/register" element={<RegisterPage />} />
          <Route path="/forbidden" element={<ForbiddenPage />} />
          <Route
            path="/dashboard"
            element={
              <ProtectedRoute>
                <DashboardPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/upload"
            element={
              <ProtectedRoute>
                <RoleGate permission="document:create" showForbiddenPage>
                  <UploadPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/analyses/:analysisId"
            element={
              <ProtectedRoute>
                <RoleGate permission="analysis:read" showForbiddenPage>
                  <AnalysisDetailPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/calendar"
            element={
              <ProtectedRoute>
                <RoleGate permission="calendar:read" showForbiddenPage>
                  <PhasePlaceholder title="Lịch đợt nộp" phaseHint="Phase 6" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/documents"
            element={
              <ProtectedRoute>
                <RoleGate permission="document:read" showForbiddenPage>
                  <PhasePlaceholder title="Quản lý tài liệu" phaseHint="Phase 7" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/review-queue"
            element={
              <ProtectedRoute>
                <RoleGate permission="review:read" showForbiddenPage>
                  <PhasePlaceholder title="Hàng đợi kiểm duyệt" phaseHint="Phase 11" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/analytics"
            element={
              <ProtectedRoute>
                <RoleGate permission="analytics:workspace:read" showForbiddenPage>
                  <PhasePlaceholder title="Thống kê Workspace" phaseHint="Phase 13" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/developer"
            element={
              <ProtectedRoute>
                <RoleGate permission="api_key:manage" showForbiddenPage>
                  <PhasePlaceholder title="Nhà phát triển (API Keys & Webhooks)" phaseHint="Phase 12" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/*"
            element={
              <ProtectedRoute>
                <RoleGate permission="admin:analytics:read" showForbiddenPage>
                  <PhasePlaceholder title="Quản trị hệ thống" phaseHint="Phase 13" />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/settings"
            element={
              <ProtectedRoute>
                <SettingsPage />
              </ProtectedRoute>
            }
          />
          <Route path="*" element={<NotFoundPage />} />
        </Routes>
      </Suspense>
    </AppShell>
  );
}

export default function App(): ReactNode {
  const [queryClient] = useState(
    () =>
      new QueryClient({
        defaultOptions: {
          queries: {
            retry: 1,
            refetchOnWindowFocus: false,
          },
        },
      }),
  );

  return (
    <ErrorBoundary>
      <QueryClientProvider client={queryClient}>
        <ThemeProvider>
          <ToastProvider>
            <BrowserRouter>
              <AppRoutes />
            </BrowserRouter>
          </ToastProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
