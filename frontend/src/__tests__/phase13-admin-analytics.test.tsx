/** Phase 13 frontend tests: AnalyticsPage, AdminUsersPage, AdminAuditPage, AdminSettingsPage + axe-core + zero [style]. */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { setActiveLocale } from "../i18n";
import { AdminAuditPage } from "../pages/AdminAuditPage";
import { AdminSettingsPage } from "../pages/AdminSettingsPage";
import { AdminUsersPage } from "../pages/AdminUsersPage";
import { AnalyticsPage } from "../pages/AnalyticsPage";

vi.mock("../lib/useAuth", () => ({
  useAuth: () => ({
    user: {
      id: "11111111-1111-1111-1111-111111111111",
      email: "admin@example.com",
      display_name: "Sys Admin",
      system_role: "admin",
      is_active: true,
      locale: "vi",
      memberships: [],
    },
    isAuthenticated: true,
    initialized: true,
  }),
}));

vi.mock("../lib/apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/apiClient")>();
  return {
    ...actual,
    listWorkspaces: vi.fn().mockResolvedValue({
      items: [
        {
          id: "22222222-2222-2222-2222-222222222222",
          name: "Khoa CNTT",
          slug: "khoa-cntt",
          type: "class",
          owner_id: "11111111-1111-1111-1111-111111111111",
          my_role: "reviewer",
          is_owner: true,
          member_count: 10,
          created_at: "2026-12-01T00:00:00Z",
        },
      ],
    }),
  };
});

vi.mock("../lib/adminApi", () => ({
  fetchWorkspaceAnalytics: vi.fn().mockResolvedValue({
    scope: "workspace",
    workspace_id: "22222222-2222-2222-2222-222222222222",
    timezone: "Asia/Ho_Chi_Minh",
    date_from: "2026-12-01",
    date_to: "2026-12-13",
    total_documents: 12,
    storage_bytes: 204800,
    ai_classification: { clean: 7, suspicious: 3, flagged: 2, unscored: 0 },
    avg_ai_probability: 38.5,
    avg_similarity_score: 14.0,
    late_rate_pct: 8.3,
    approved_count: 6,
    rejected_count: 1,
    appealed_count: 0,
    avg_review_sla_hours: 4.5,
    daily_series: [{ date: "2026-12-13", total: 5, clean: 3, suspicious: 1, flagged: 1 }],
    top_campaigns: [
      {
        id: "33333333-3333-3333-3333-333333333333",
        label: "Đợt nộp Luận văn",
        submissions_count: 12,
        flagged_count: 2,
      },
    ],
    top_users: [
      {
        id: "44444444-4444-4444-4444-444444444444",
        label: "Nguyễn Văn A",
        submissions_count: 4,
        flagged_count: 1,
      },
    ],
  }),
  fetchAdminOverviewAnalytics: vi.fn().mockResolvedValue({
    timezone: "Asia/Ho_Chi_Minh",
    date_from: "2026-12-01",
    date_to: "2026-12-13",
    total_users: 25,
    active_users: 24,
    total_workspaces: 4,
    total_campaigns: 8,
    total_documents: 40,
    storage_bytes: 4096000,
    ai_classification: { clean: 28, suspicious: 7, flagged: 5, unscored: 0 },
    daily_series: [{ date: "2026-12-13", total: 10, clean: 7, suspicious: 2, flagged: 1 }],
    queues: [
      {
        queue_name: "analysis",
        queued: 0,
        running: 1,
        completed: 50,
        failed: 1,
        failure_rate_pct: 1.96,
        avg_duration_seconds: 3.2,
      },
      {
        queue_name: "default",
        queued: 0,
        running: 0,
        completed: 30,
        failed: 0,
        failure_rate_pct: 0,
        avg_duration_seconds: 0.4,
      },
    ],
    top_workspaces: [
      {
        id: "22222222-2222-2222-2222-222222222222",
        label: "Khoa CNTT",
        submissions_count: 40,
        flagged_count: 5,
      },
    ],
    top_users: [],
  }),
  fetchAdminUsers: vi.fn().mockResolvedValue({
    items: [
      {
        id: "44444444-4444-4444-4444-444444444444",
        email: "author@example.com",
        display_name: "Nguyễn Văn A",
        system_role: "user",
        is_active: true,
        email_verified_at: "2026-12-01T00:00:00Z",
        locale: "vi",
        workspace_count: 2,
        created_at: "2026-12-01T00:00:00Z",
        last_login_at: "2026-12-13T08:00:00Z",
      },
    ],
    total: 1,
    limit: 50,
    offset: 0,
  }),
  fetchAdminUserActivity: vi.fn().mockResolvedValue({
    user_id: "44444444-4444-4444-4444-444444444444",
    active_sessions_count: 1,
    active_api_keys_count: 0,
    recent_logins: [],
  }),
  updateAdminUserStatus: vi.fn(),
  updateAdminUserRole: vi.fn(),
  forceLogoutAdminUser: vi.fn(),
  fetchAdminAuditLogs: vi.fn().mockResolvedValue({
    items: [
      {
        id: "55555555-5555-5555-5555-555555555555",
        actor_user_id: "11111111-1111-1111-1111-111111111111",
        workspace_id: null,
        event_type: "admin.setting_updated",
        resource_type: "system_setting",
        resource_id: null,
        outcome: "success",
        request_id: "req_1",
        ip_hash: "abc",
        event_metadata: { key: "max_upload_size_mb" },
        before_json: { max_upload_size_mb: 20 },
        after_json: { max_upload_size_mb: 15 },
        prev_hash: "0".repeat(64),
        entry_hash: "a".repeat(64),
        created_at: "2026-12-13T10:00:00Z",
      },
    ],
    total: 1,
    limit: 50,
    offset: 0,
  }),
  verifyAdminAuditChain: vi.fn().mockResolvedValue({
    valid: true,
    checked_count: 15,
    first_broken_id: null,
    reason: null,
  }),
  fetchSystemSettings: vi.fn().mockResolvedValue({
    nginx_max_body_mb: 50,
    items: [
      {
        key: "registration_enabled",
        value: true,
        default_value: true,
        value_type: "bool",
        category: "registration_upload",
        updated_by: null,
        updated_at: null,
      },
      {
        key: "max_upload_size_mb",
        value: 20,
        default_value: 20,
        value_type: "int",
        category: "registration_upload",
        updated_by: null,
        updated_at: null,
      },
    ],
  }),
  updateSystemSetting: vi.fn().mockResolvedValue({
    key: "registration_enabled",
    value: false,
    default_value: true,
    value_type: "bool",
    category: "registration_upload",
    updated_by: "11111111-1111-1111-1111-111111111111",
    updated_at: "2026-12-13T10:00:00Z",
  }),
}));

function renderPage(ui: React.ReactNode) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Phase 13 Stitch S14 Admin, Analytics & Audit UI", () => {
  beforeEach(async () => {
    await setActiveLocale("vi");
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("renders AnalyticsPage with system/workspace views, zero [style], and passes axe-core", async () => {
    const { container } = renderPage(<AnalyticsPage />);
    expect(await screen.findByText("Thống kê & Phân tích")).toBeInTheDocument();
    expect(await screen.findByText("40")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);
    const axeRes = await axe.run(container);
    expect(axeRes.violations).toHaveLength(0);
  });

  it("renders AdminUsersPage directory, opens activity, and passes axe-core", async () => {
    const user = userEvent.setup();
    const { container } = renderPage(<AdminUsersPage />);
    expect(await screen.findByText("author@example.com")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Hoạt động" }));
    expect(await screen.findByText("Hoạt động đăng nhập & Phiên")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);
    const axeRes = await axe.run(container);
    expect(axeRes.violations).toHaveLength(0);
  });

  it("renders AdminAuditPage with diff viewer & hash-chain verify and passes axe-core", async () => {
    const user = userEvent.setup();
    const { container } = renderPage(<AdminAuditPage />);
    expect(await screen.findByText("admin.setting_updated")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Xem Diff" }));
    expect(screen.getAllByText(/max_upload_size_mb/).length).toBe(2);
    await user.click(screen.getByRole("button", { name: "Kiểm tra chuỗi băm" }));
    expect(await screen.findByText(/15 bản ghi đã xác minh/)).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);
    const axeRes = await axe.run(container);
    expect(axeRes.violations).toHaveLength(0);
  });

  it("renders AdminSettingsPage and prompts confirmation for dangerous keys", async () => {
    const user = userEvent.setup();
    const { container } = renderPage(<AdminSettingsPage />);
    expect(await screen.findByText("registration_enabled")).toBeInTheDocument();
    const saveButtons = screen.getAllByRole("button", { name: "Lưu thay đổi" });
    const firstSave = saveButtons[0];
    if (!firstSave) throw new Error("Missing save button");
    await user.click(firstSave);
    expect(await screen.findByText("Xác nhận thay đổi cấu hình quan trọng")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);
    const axeRes = await axe.run(container);
    await waitFor(() => expect(axeRes.violations).toHaveLength(0));
  });
});
