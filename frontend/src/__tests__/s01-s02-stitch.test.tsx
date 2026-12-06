import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen } from "@testing-library/react";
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

  it("renders S01 ForgotPassword, ResetPassword, VerifyEmail, and OAuthCallback states cleanly and passes axe", async () => {
    const user = userEvent.setup();

    const forgot = wrapWithProviders(<ForgotPasswordPage />, "/forgot-password");
    await user.type(screen.getByLabelText(/^Email$/i), "lecturer@university.edu");
    await user.click(screen.getByRole("button", { name: /Gửi hướng dẫn đặt lại/i }));
    expect(await screen.findByRole("status")).toHaveTextContent(/Nếu email tồn tại/i);
    expect((await axe.run(forgot.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    forgot.unmount();

    const resetExpired = wrapWithProviders(<ResetPasswordPage />, "/reset-password");
    expect(screen.getByRole("heading", { name: /Liên kết đã hết hạn/i })).toBeInTheDocument();
    expect((await axe.run(resetExpired.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    resetExpired.unmount();

    const resetForm = wrapWithProviders(<ResetPasswordPage />, "/reset-password?token=sample_token_123");
    expect(screen.getByRole("heading", { name: /Đặt lại mật khẩu/i })).toBeInTheDocument();
    resetForm.unmount();

    const verify = wrapWithProviders(<VerifyEmailPage />, "/verify-email?email=test@example.com");
    expect(screen.getByRole("heading", { name: /Kiểm tra hộp thư của bạn/i })).toBeInTheDocument();
    expect((await axe.run(verify.container, { rules: { "color-contrast": { enabled: false } } })).violations).toEqual([]);
    verify.unmount();

    const oauth = wrapWithProviders(<OAuthCallbackPage />, "/oauth/callback?error=access_denied");
    expect(screen.getByRole("heading", { name: /Không thể đăng nhập/i })).toBeInTheDocument();
    oauth.unmount();
  });

  it("renders S02 Settings tabs, Avatar modal, Delete modal, and wires logout-all", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(null, { status: 204 }),
    );
    setAuthSession({
      access_token: "mem_token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_token",
      user: {
        id: "11111111-1111-4111-8111-111111111111",
        email: "lecturer@example.com",
        role: "user",
        system_role: "user",
        display_name: "TS. Minh Anh",
        timezone: "Asia/Ho_Chi_Minh",
        locale: "vi",
        week_start: "auto",
        email_verified_at: null,
        memberships: [],
        created_at: "2026-12-06T00:00:00Z",
      },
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

    // Security tab + live logout-all call
    await user.click(screen.getByRole("button", { name: /^Bảo mật$/i }));
    expect(screen.getByText(/Thống kê đăng nhập \(30 ngày qua\)/i)).toBeInTheDocument();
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
});
