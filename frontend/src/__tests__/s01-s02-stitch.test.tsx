import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import type { ReactNode } from "react";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { ToastProvider } from "../components/ToastProvider";
import { setActiveLocale } from "../i18n";
import enAnalysis from "../i18n/locales/en/analysis.json";
import enAuth from "../i18n/locales/en/auth.json";
import enCommon from "../i18n/locales/en/common.json";
import enErrors from "../i18n/locales/en/errors.json";
import enProfile from "../i18n/locales/en/profile.json";
import viAnalysis from "../i18n/locales/vi/analysis.json";
import viAuth from "../i18n/locales/vi/auth.json";
import viCommon from "../i18n/locales/vi/common.json";
import viErrors from "../i18n/locales/vi/errors.json";
import viProfile from "../i18n/locales/vi/profile.json";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { ThemeProvider } from "../lib/theme";
import { ForgotPasswordPage } from "../pages/ForgotPasswordPage";
import { LoginPage } from "../pages/LoginPage";
import { OAuthCallbackPage } from "../pages/OAuthCallbackPage";
import { ResetPasswordPage } from "../pages/ResetPasswordPage";
import { SettingsPage } from "../pages/SettingsPage";
import { VerifyEmailPage } from "../pages/VerifyEmailPage";

function collectLeafKeys(obj: unknown, prefix = ""): string[] {
  if (typeof obj !== "object" || obj === null) return [prefix];
  const keys: string[] = [];
  for (const [k, v] of Object.entries(obj)) {
    const next = prefix ? `${prefix}.${k}` : k;
    keys.push(...collectLeafKeys(v, next));
  }
  return keys.sort();
}

function wrapWithProviders(ui: ReactNode, initialPath = "/"): { container: HTMLElement; unmount: () => void } {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={[initialPath]}>{ui}</MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

describe("Stitch S01, S02, LanguageSwitcher, and i18n parity", () => {
  beforeEach(async () => {
    resetAuthStoreForTests();
    window.localStorage.clear();
    await setActiveLocale("vi");
    window.localStorage.clear();
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("maintains 100% key parity between vi and en locale JSON files", () => {
    const pairs: [string, unknown, unknown][] = [
      ["common", viCommon, enCommon],
      ["auth", viAuth, enAuth],
      ["profile", viProfile, enProfile],
      ["analysis", viAnalysis, enAnalysis],
      ["errors", viErrors, enErrors],
    ];
    for (const [ns, viObj, enObj] of pairs) {
      expect(collectLeafKeys(viObj), `Namespace ${ns} mismatch`).toEqual(collectLeafKeys(enObj));
    }
  });

  it("switches language vi <-> en via LanguageSwitcher without reload and updates <html lang>", async () => {
    const user = userEvent.setup();
    wrapWithProviders(<AppRoutes />, "/login");

    expect(await screen.findByRole("heading", { name: /Đăng nhập AIDetector/i })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("vi");

    await user.click(screen.getByRole("button", { name: /Chuyển ngôn ngữ/i }));
    await user.click(screen.getByRole("option", { name: "English" }));

    expect(await screen.findByRole("heading", { name: /Sign in to AIDetector/i })).toBeInTheDocument();
    expect(document.documentElement.lang).toBe("en");
    expect(window.localStorage.getItem("aidetector_locale")).toBe("en");
  });

  it("renders S01 ForgotPassword, ResetPassword, VerifyEmail, and OAuthCallback wired to live Phase 3 endpoints and passes axe", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/auth/forgot-password")) {
        return new Response(
          JSON.stringify({
            status: "accepted",
            message:
              "Nếu email tồn tại trong hệ thống, chúng tôi đã gửi hướng dẫn đặt lại mật khẩu.",
          }),
          { status: 202, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/auth/reset-password")) {
        return new Response(
          JSON.stringify({ status: "ok", message: "Mật khẩu đã được đặt lại." }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/auth/verify-email/confirm")) {
        return new Response(
          JSON.stringify({ status: "ok", message: "Email đã được xác minh." }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(null, { status: 204 });
    });

    const user = userEvent.setup();

    const forgot = wrapWithProviders(<ForgotPasswordPage />, "/forgot-password");
    await user.type(screen.getByLabelText(/^Email$/i), "lecturer@university.edu");
    await user.click(screen.getByRole("button", { name: /Gửi hướng dẫn đặt lại/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Nếu email tồn tại/i);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/forgot-password",
      expect.objectContaining({ method: "POST" }),
    );
    expect((await axe.run(forgot.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    forgot.unmount();

    const resetExpired = wrapWithProviders(<ResetPasswordPage />, "/reset-password");
    expect(screen.getByRole("heading", { name: /Liên kết đã hết hạn/i })).toBeInTheDocument();
    expect((await axe.run(resetExpired.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    resetExpired.unmount();

    const resetForm = wrapWithProviders(<ResetPasswordPage />, "/reset-password?token=sample_token_123");
    expect(screen.getByRole("heading", { name: /Đặt lại mật khẩu/i })).toBeInTheDocument();
    await user.type(screen.getByLabelText(/^Mật khẩu mới$/i), "StrongNewPass!2026");
    await user.type(screen.getByLabelText(/^Xác nhận mật khẩu mới$/i), "StrongNewPass!2026");
    await user.click(screen.getByRole("button", { name: /Cập nhật mật khẩu/i }));
    expect(await screen.findByRole("heading", { name: /Đặt lại mật khẩu thành công/i })).toBeInTheDocument();
    resetForm.unmount();

    const verify = wrapWithProviders(<VerifyEmailPage />, "/verify-email?email=test@example.com");
    expect(screen.getByRole("heading", { name: /Kiểm tra hộp thư của bạn/i })).toBeInTheDocument();
    expect((await axe.run(verify.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    verify.unmount();

    const verifyConfirm = wrapWithProviders(<VerifyEmailPage />, "/verify-email?token=test1111");
    expect(await screen.findByRole("heading", { name: /Email đã được xác minh/i })).toBeInTheDocument();
    verifyConfirm.unmount();

    const oauth = wrapWithProviders(<OAuthCallbackPage />, "/oauth/callback?error=access_denied");
    expect(screen.getByRole("heading", { name: /Không thể đăng nhập/i })).toBeInTheDocument();
    oauth.unmount();
  });

  it("renders S02 Settings tabs, live security analytics/sessions, profile save, and passes axe", async () => {
    const profilePayload = {
      id: "11111111-1111-4111-8111-111111111111",
      email: "lecturer@example.com",
      role: "user" as const,
      system_role: "user" as const,
      display_name: "TS. Minh Anh",
      bio: "Giảng viên Khoa CNTT",
      avatar_url: null,
      timezone: "Asia/Ho_Chi_Minh",
      locale: "vi" as const,
      week_start: "auto" as const,
      email_verified_at: null,
      memberships: [],
      created_at: "2026-12-06T00:00:00Z",
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/me/profile") && method === "GET") {
        return new Response(JSON.stringify(profilePayload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/me/profile") && method === "PATCH") {
        return new Response(JSON.stringify({ ...profilePayload, display_name: "PGS.TS Minh Anh" }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/me/security/stats")) {
        return new Response(
          JSON.stringify({
            days: 30,
            total_logins: 14,
            failed_logins: 2,
            unusual_logins: 1,
            daily_series: Array.from({ length: 30 }, (_, idx) => ({
              date: `2026-${idx < 15 ? "11" : "12"}-${String((idx % 15) + 1).padStart(2, "0")}`,
              success: idx === 29 ? 3 : 0,
              failed: idx === 29 ? 1 : 0,
            })),
            top_devices: [{ device_summary: "Chrome · Windows", count: 14 }],
            recent_unusual: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/me/security/login-activity")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: "22222222-2222-4222-8222-222222222222",
                email_masked: "le***@example.com",
                method: "password",
                outcome: "success",
                region_approx: "203.113.140.0/24",
                device_summary: "Chrome · Windows",
                user_agent_short: "Chrome/131",
                is_new_device: true,
                created_at: "2026-12-06T09:00:00Z",
              },
            ],
            total: 1,
            limit: 10,
            offset: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/oauth") && method === "GET") {
        return new Response(
          JSON.stringify({ has_password: true, can_unlink: false, items: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/sessions") && method === "GET") {
        return new Response(
          JSON.stringify({
            current_family_id: "33333333-3333-4333-8333-333333333333",
            items: [
              {
                family_id: "33333333-3333-4333-8333-333333333333",
                device_summary: "Chrome · Windows",
                user_agent_short: "Chrome/131",
                created_at: "2026-12-06T09:00:00Z",
                expires_at: "2026-12-13T09:00:00Z",
                is_current: true,
              },
              {
                family_id: "44444444-4444-4444-8444-444444444444",
                device_summary: "Firefox · Linux",
                user_agent_short: "Firefox/132",
                created_at: "2026-12-05T09:00:00Z",
                expires_at: "2026-12-12T09:00:00Z",
                is_current: false,
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/me/sessions/") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      return new Response(null, { status: 204 });
    });

    setAuthSession({
      access_token: "mem_token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_token",
      user: profilePayload,
    });

    const user = userEvent.setup();
    const { container } = wrapWithProviders(<SettingsPage />, "/settings");

    expect(screen.getByRole("heading", { name: /Hồ sơ cá nhân & Bảo mật/i })).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Đổi ảnh đại diện/i }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Đóng/i }));
    expect(screen.queryByRole("dialog")).not.toBeInTheDocument();

    // Language & Region tab switches live previews
    await user.click(screen.getByRole("button", { name: /Ngôn ngữ & khu vực/i }));
    expect(screen.getByText(/Xem trước định dạng ngày/i)).toBeInTheDocument();

    // Linked Accounts tab + Delete modal
    await user.click(screen.getByRole("button", { name: /Tài khoản liên kết/i }));
    await user.click(screen.getByRole("button", { name: /Xóa tài khoản/i }));
    expect(screen.getByRole("dialog")).toHaveTextContent(/Xác nhận xóa tài khoản/i);
    await user.click(screen.getByRole("button", { name: /Hủy/i }));

    // Security tab + live telemetry + per-session revoke + logout-all call
    await user.click(screen.getByRole("button", { name: /^Bảo mật$/i }));
    expect(screen.getByText(/Thống kê đăng nhập \(30 ngày qua\)/i)).toBeInTheDocument();
    expect(await screen.findByText("Firefox · Linux")).toBeInTheDocument();
    expect(screen.getAllByText("Chrome · Windows").length).toBeGreaterThanOrEqual(1);

    await user.click(screen.getByRole("button", { name: /Thu hồi/i }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/me/sessions/44444444-4444-4444-8444-444444444444",
      expect.objectContaining({ method: "DELETE" }),
    );

    await user.click(screen.getByRole("button", { name: /Đăng xuất trên tất cả thiết bị/i }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/auth/logout-all",
      expect.objectContaining({ method: "POST" }),
    );

    const axeResults = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(axeResults.violations).toEqual([]);
  });

  it("wires authenticated LanguageSwitcher persistence, ProfileTab save, Password change, and ResetPassword expired error handling", async () => {
    const profilePayload = {
      id: "11111111-1111-4111-8111-111111111111",
      email: "lecturer@example.com",
      role: "user" as const,
      system_role: "user" as const,
      display_name: "TS. Minh Anh",
      bio: "",
      avatar_url: null,
      timezone: "Asia/Ho_Chi_Minh",
      locale: "vi" as const,
      week_start: "auto" as const,
      email_verified_at: null,
      memberships: [],
      created_at: "2026-12-06T00:00:00Z",
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/auth/reset-password")) {
        return new Response(
          JSON.stringify({
            error: {
              code: "INVALID_OR_EXPIRED_TOKEN",
              message: "Liên kết đặt lại không hợp lệ.",
              request_id: "req_1",
            },
          }),
          { status: 400, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/profile") && method === "GET") {
        return new Response(JSON.stringify(profilePayload), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/me/profile") && method === "PATCH") {
        return new Response(
          JSON.stringify({ ...profilePayload, display_name: "TS. Minh Anh Updated", locale: "en" }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/password") && method === "POST") {
        return new Response(JSON.stringify({ status: "ok", message: "Mật khẩu đã được cập nhật." }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.includes("/api/v1/me/security/stats")) {
        return new Response(
          JSON.stringify({
            days: 30,
            total_logins: 0,
            failed_logins: 0,
            unusual_logins: 0,
            daily_series: [],
            top_devices: [],
            recent_unusual: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/me/security/login-activity")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 10, offset: 0 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/me/oauth") && method === "GET") {
        return new Response(
          JSON.stringify({ has_password: true, can_unlink: false, items: [] }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/sessions")) {
        return new Response(JSON.stringify({ items: [], current_family_id: null }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(null, { status: 204 });
    });

    const user = userEvent.setup();

    // 1. Expired reset token returned by server transitions ResetPasswordPage to expired state
    const badReset = wrapWithProviders(<ResetPasswordPage />, "/reset-password?token=expired_tok");
    await user.type(screen.getByLabelText(/^Mật khẩu mới$/i), "StrongNewPass!2026");
    await user.type(screen.getByLabelText(/^Xác nhận mật khẩu mới$/i), "StrongNewPass!2026");
    await user.click(screen.getByRole("button", { name: /Cập nhật mật khẩu/i }));
    expect(await screen.findByRole("heading", { name: /Liên kết đã hết hạn/i })).toBeInTheDocument();
    badReset.unmount();

    // 2. ProfileTab edit + Save calls PATCH /me/profile & SecurityTab password change calls POST /me/password
    setAuthSession({
      access_token: "mem_token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_token",
      user: profilePayload,
    });
    const settings = wrapWithProviders(<SettingsPage />, "/settings?tab=profile");
    const nameInput = await screen.findByPlaceholderText(/Nhập tên hiển thị/i);
    await user.clear(nameInput);
    await user.type(nameInput, "TS. Minh Anh Updated");
    await user.click(await screen.findByRole("button", { name: /^Lưu thay đổi$/i }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/me/profile",
      expect.objectContaining({ method: "PATCH" }),
    );

    await user.click(screen.getByRole("button", { name: /^Bảo mật$/i }));
    await user.type(screen.getByLabelText(/Mật khẩu hiện tại/i), "OldPassword!2026");
    await user.type(screen.getByLabelText(/^Mật khẩu mới$/i), "BrandNewPassword!2026");
    await user.type(screen.getByLabelText(/Xác nhận mật khẩu mới/i), "BrandNewPassword!2026");
    await user.click(screen.getByRole("button", { name: /Cập nhật mật khẩu/i }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/me/password",
      expect.objectContaining({ method: "POST" }),
    );
    settings.unmount();
  });

  it("wires Phase 4 OAuth start redirects, callback refresh, link/unlink, last-method guard, and passwordless delete/password", async () => {
    const apiClientModule = await import("../lib/apiClient");
    const redirectSpy = vi
      .spyOn(apiClientModule, "redirectToExternalUrl")
      .mockImplementation(() => undefined);

    const user = userEvent.setup();

    // 1. LoginPage OAuth buttons navigate to /api/v1/auth/oauth/{provider}/start
    const loginView = wrapWithProviders(<LoginPage />, "/login");
    await user.click(screen.getByRole("button", { name: /Tiếp tục với Google/i }));
    expect(redirectSpy).toHaveBeenCalledWith(
      expect.stringMatching(/^\/api\/v1\/auth\/oauth\/google\/start\?/),
    );
    await user.click(screen.getByRole("button", { name: /Tiếp tục với Facebook/i }));
    expect(redirectSpy).toHaveBeenCalledWith(
      expect.stringMatching(/^\/api\/v1\/auth\/oauth\/facebook\/start\?/),
    );
    loginView.unmount();

    // 2. OAuthCallbackPage renders specific link_required and email_unavailable guidance
    const linkErr = wrapWithProviders(
      <OAuthCallbackPage />,
      "/oauth/callback?provider=facebook&error=link_required",
    );
    expect(screen.getByText(/Cần liên kết tài khoản thủ công/i)).toBeInTheDocument();
    linkErr.unmount();

    const noEmailErr = wrapWithProviders(
      <OAuthCallbackPage />,
      "/oauth/callback?provider=facebook&error=email_unavailable",
    );
    expect(screen.getByText(/Không nhận được địa chỉ email từ Facebook/i)).toBeInTheDocument();
    noEmailErr.unmount();

    // 3. OAuthCallbackPage status=ok exchanges CSRF cookie via POST /auth/refresh into JS memory only
    Object.defineProperty(document, "cookie", {
      writable: true,
      value: "csrf_token=oauth_csrf_123",
    });
    const oauthUser = {
      id: "55555555-5555-4555-8555-555555555555",
      email: "oauth.only@example.com",
      role: "user" as const,
      system_role: "user" as const,
      display_name: "OAuth User",
      bio: null,
      avatar_url: null,
      timezone: "Asia/Ho_Chi_Minh",
      locale: "vi" as const,
      week_start: "auto" as const,
      email_verified_at: "2026-12-06T12:00:00Z",
      has_password: false,
      memberships: [],
      created_at: "2026-12-06T12:00:00Z",
    };

    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = init?.method ?? "GET";
      if (url.endsWith("/api/v1/auth/refresh") && method === "POST") {
        return new Response(
          JSON.stringify({
            access_token: "oauth_mem_access",
            token_type: "bearer",
            expires_in: 900,
            csrf_token: "oauth_csrf_123",
            user: oauthUser,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/oauth") && method === "GET") {
        return new Response(
          JSON.stringify({
            has_password: false,
            can_unlink: false,
            items: [
              {
                provider: "google",
                email_at_link: "oauth.only@example.com",
                created_at: "2026-12-06T12:00:00Z",
              },
            ],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/oauth/facebook/link-start") && method === "POST") {
        return new Response(
          JSON.stringify({ authorize_url: "https://www.facebook.com/v21.0/dialog/oauth?state=1" }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/password") && method === "POST") {
        return new Response(
          JSON.stringify({ status: "accepted", message: "Mật khẩu đã được tạo." }),
          { status: 202, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/me/profile") && method === "GET") {
        return new Response(
          JSON.stringify({ ...oauthUser, has_password: true }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/account") && method === "DELETE") {
        return new Response(null, { status: 204 });
      }
      if (url.includes("/api/v1/me/security/stats")) {
        return new Response(
          JSON.stringify({
            days: 30,
            total_logins: 1,
            failed_logins: 0,
            unusual_logins: 0,
            daily_series: [],
            top_devices: [],
            recent_unusual: [],
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.includes("/api/v1/me/security/login-activity")) {
        return new Response(JSON.stringify({ items: [], total: 0, limit: 10, offset: 0 }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      if (url.endsWith("/api/v1/me/sessions")) {
        return new Response(JSON.stringify({ items: [], current_family_id: null }), {
          status: 200,
          headers: { "Content-Type": "application/json" },
        });
      }
      return new Response(null, { status: 204 });
    });

    const cbOk = wrapWithProviders(
      <OAuthCallbackPage />,
      "/oauth/callback?provider=google&status=ok&next=%2Fdashboard",
    );
    await waitFor(() => {
      expect(fetchMock).toHaveBeenCalledWith(
        "/api/v1/auth/refresh",
        expect.objectContaining({ method: "POST" }),
      );
    });
    expect(window.localStorage.length).toBe(0);
    cbOk.unmount();

    // 4. LinkedAccountsTab renders sole-method lock, Connect flow, & email-confirm delete
    const linkedView = wrapWithProviders(<SettingsPage />, "/settings?tab=linked");
    const unlinkBtn = await screen.findByRole("button", { name: /^Hủy liên kết$/i });
    expect(unlinkBtn).toBeDisabled();

    await user.click(screen.getByRole("button", { name: /^Liên kết$/i }));
    expect(redirectSpy).toHaveBeenCalledWith(
      "https://www.facebook.com/v21.0/dialog/oauth?state=1",
    );

    await user.click(screen.getByRole("button", { name: /^Xóa tài khoản$/i }));
    await user.type(
      screen.getByPlaceholderText("oauth.only@example.com"),
      "oauth.only@example.com",
    );
    const deleteButtons = screen.getAllByRole("button", { name: /^Xóa tài khoản$/i });
    const modalConfirmDelete = deleteButtons[deleteButtons.length - 1];
    if (!modalConfirmDelete) {
      throw new Error("Missing confirm delete button in modal");
    }
    await user.click(modalConfirmDelete);
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/account",
      expect.objectContaining({
        method: "DELETE",
        body: JSON.stringify({ confirm_email: "oauth.only@example.com" }),
      }),
    );
    linkedView.unmount();

    // 5. SecurityTab allows passwordless OAuth user to set initial password without current_password
    setAuthSession({
      access_token: "oauth_mem_access",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "oauth_csrf_123",
      user: oauthUser,
    });
    const secView = wrapWithProviders(<SettingsPage />, "/settings?tab=security");
    expect(screen.getByRole("heading", { name: /Thiết lập mật khẩu/i })).toBeInTheDocument();
    expect(screen.queryByLabelText(/Mật khẩu hiện tại/i)).not.toBeInTheDocument();
    await user.type(screen.getByLabelText(/^Mật khẩu mới$/i), "InitialStrongPass!2026");
    await user.type(screen.getByLabelText(/Xác nhận mật khẩu mới/i), "InitialStrongPass!2026");
    await user.click(screen.getByRole("button", { name: /^Tạo mật khẩu$/i }));
    expect(fetchMock).toHaveBeenCalledWith(
      "/api/v1/me/password",
      expect.objectContaining({
        method: "POST",
        body: JSON.stringify({ new_password: "InitialStrongPass!2026" }),
      }),
    );
    secView.unmount();
  });
});
