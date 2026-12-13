/** Root application component with lazy-loaded React Router, TanStack Query, RBAC, Toast & Theme. */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { lazy, type ReactNode, Suspense, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import { AppShell } from "./components/AppShell";
import { ErrorBoundary } from "./components/ErrorBoundary";
import { ProtectedRoute } from "./components/ProtectedRoute";
import { RoleGate } from "./components/RoleGate";
import { ToastProvider } from "./components/ToastProvider";
import { RealtimeProvider } from "./components/realtime/RealtimeContext";
import { bootstrapAuthSession } from "./lib/apiClient";
import { ThemeProvider } from "./lib/theme";
import { useAuth } from "./lib/useAuth";
import { ForbiddenPage, NotFoundPage } from "./pages/ErrorPages";
import { LoginPage } from "./pages/LoginPage";
import { RegisterPage } from "./pages/RegisterPage";

const ForgotPasswordPage = lazy(() =>
  import("./pages/ForgotPasswordPage").then((m) => ({ default: m.ForgotPasswordPage })),
);
const ResetPasswordPage = lazy(() =>
  import("./pages/ResetPasswordPage").then((m) => ({ default: m.ResetPasswordPage })),
);
const VerifyEmailPage = lazy(() =>
  import("./pages/VerifyEmailPage").then((m) => ({ default: m.VerifyEmailPage })),
);
const OAuthCallbackPage = lazy(() =>
  import("./pages/OAuthCallbackPage").then((m) => ({ default: m.OAuthCallbackPage })),
);

const DashboardPage = lazy(() =>
  import("./pages/DashboardPage").then((m) => ({ default: m.DashboardPage })),
);
const WorkspacesPage = lazy(() =>
  import("./pages/WorkspacesPage").then((m) => ({ default: m.WorkspacesPage })),
);
const WorkspaceDetailPage = lazy(() =>
  import("./pages/WorkspaceDetailPage").then((m) => ({ default: m.WorkspaceDetailPage })),
);
const AcceptInvitePage = lazy(() =>
  import("./pages/AcceptInvitePage").then((m) => ({ default: m.AcceptInvitePage })),
);
const CampaignsPage = lazy(() =>
  import("./pages/CampaignsPage").then((m) => ({ default: m.CampaignsPage })),
);
const CampaignDetailPage = lazy(() =>
  import("./pages/CampaignDetailPage").then((m) => ({ default: m.CampaignDetailPage })),
);
const CalendarPage = lazy(() =>
  import("./pages/CalendarPage").then((m) => ({ default: m.CalendarPage })),
);
const DocumentsPage = lazy(() =>
  import("./pages/DocumentsPage").then((m) => ({ default: m.DocumentsPage })),
);
const UploadPage = lazy(() =>
  import("./pages/UploadPage").then((m) => ({ default: m.UploadPage })),
);
const AnalysisDetailPage = lazy(() =>
  import("./pages/AnalysisDetailPage").then((m) => ({ default: m.AnalysisDetailPage })),
);
const ReviewQueuePage = lazy(() =>
  import("./pages/ReviewQueuePage").then((m) => ({ default: m.ReviewQueuePage })),
);
const SettingsPage = lazy(() =>
  import("./pages/SettingsPage").then((m) => ({ default: m.SettingsPage })),
);
const NotificationsPage = lazy(() =>
  import("./pages/NotificationsPage").then((m) => ({ default: m.NotificationsPage })),
);
const DeveloperPage = lazy(() =>
  import("./pages/DeveloperPage").then((m) => ({ default: m.DeveloperPage })),
);
const PublicReportPage = lazy(() =>
  import("./pages/PublicReportPage").then((m) => ({ default: m.PublicReportPage })),
);
const VerifyReportPage = lazy(() =>
  import("./pages/VerifyReportPage").then((m) => ({ default: m.VerifyReportPage })),
);
const AnalyticsPage = lazy(() =>
  import("./pages/AnalyticsPage").then((m) => ({ default: m.AnalyticsPage })),
);
const AdminUsersPage = lazy(() =>
  import("./pages/AdminUsersPage").then((m) => ({ default: m.AdminUsersPage })),
);
const AdminAuditPage = lazy(() =>
  import("./pages/AdminAuditPage").then((m) => ({ default: m.AdminAuditPage })),
);
const AdminSettingsPage = lazy(() =>
  import("./pages/AdminSettingsPage").then((m) => ({ default: m.AdminSettingsPage })),
);

function RouteSkeleton(): ReactNode {
  const { t } = useTranslation("common");
  return (
    <div role="status" aria-label={t("shell.loadingPage")} className="space-y-4 py-8">
      <div className="h-8 w-56 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
      <div className="h-40 animate-pulse rounded-xl bg-slate-200/80 dark:bg-slate-800/70" />
    </div>
  );
}

function HomeRedirect(): ReactNode {
  const { t } = useTranslation("common");
  const { isAuthenticated, initialized } = useAuth();
  if (!initialized) {
    return (
      <div role="status" className="py-16 text-center text-sm text-slate-600 dark:text-slate-400">
        {t("shell.initializing")}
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
          <Route path="/forgot-password" element={<ForgotPasswordPage />} />
          <Route path="/reset-password" element={<ResetPasswordPage />} />
          <Route path="/verify-email" element={<VerifyEmailPage />} />
          <Route path="/oauth/callback" element={<OAuthCallbackPage />} />
          <Route path="/r/:token" element={<PublicReportPage />} />
          <Route path="/verify/:code" element={<VerifyReportPage />} />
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
            path="/workspaces"
            element={
              <ProtectedRoute>
                <WorkspacesPage />
              </ProtectedRoute>
            }
          />
          <Route path="/workspaces/accept-invite" element={<AcceptInvitePage />} />
          <Route
            path="/workspaces/:wsId"
            element={
              <ProtectedRoute>
                <WorkspaceDetailPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/workspaces/:wsId/campaigns/:cid"
            element={
              <ProtectedRoute>
                <CampaignDetailPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/campaigns"
            element={
              <ProtectedRoute>
                <CampaignsPage />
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
            path="/documents/:docId/analysis"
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
                  <CalendarPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/documents"
            element={
              <ProtectedRoute>
                <RoleGate permission="document:read" showForbiddenPage>
                  <DocumentsPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/review-queue"
            element={
              <ProtectedRoute>
                <RoleGate permission="review:read" showForbiddenPage>
                  <ReviewQueuePage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/analytics"
            element={
              <ProtectedRoute>
                <RoleGate permission="analytics:workspace:read" showForbiddenPage>
                  <AnalyticsPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/developer"
            element={
              <ProtectedRoute>
                <RoleGate permission="api_key:manage" showForbiddenPage>
                  <DeveloperPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/users"
            element={
              <ProtectedRoute>
                <RoleGate permission="admin:user:manage" showForbiddenPage>
                  <AdminUsersPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/audit"
            element={
              <ProtectedRoute>
                <RoleGate permission="admin:audit:read" showForbiddenPage>
                  <AdminAuditPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/settings"
            element={
              <ProtectedRoute>
                <RoleGate permission="admin:settings:manage" showForbiddenPage>
                  <AdminSettingsPage />
                </RoleGate>
              </ProtectedRoute>
            }
          />
          <Route
            path="/admin/*"
            element={<Navigate to="/admin/users" replace />}
          />
          <Route
            path="/settings"
            element={
              <ProtectedRoute>
                <SettingsPage />
              </ProtectedRoute>
            }
          />
          <Route
            path="/notifications"
            element={
              <ProtectedRoute>
                <RoleGate permission="notification:read" showForbiddenPage>
                  <NotificationsPage />
                </RoleGate>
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
              <RealtimeProvider>
                <AppRoutes />
              </RealtimeProvider>
            </BrowserRouter>
          </ToastProvider>
        </ThemeProvider>
      </QueryClientProvider>
    </ErrorBoundary>
  );
}
