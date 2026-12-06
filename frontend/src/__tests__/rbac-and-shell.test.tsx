import type { ReactNode } from "react";
import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it } from "vitest";
import { AppShell } from "../components/AppShell";
import { RoleGate } from "../components/RoleGate";
import { ToastProvider, useToast } from "../components/ToastProvider";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { hasPermission, setActiveWorkspaceId } from "../lib/permissions";
import { ThemeProvider } from "../lib/theme";
import { ForbiddenPage, NotFoundPage } from "../pages/ErrorPages";
import type { UserPublic } from "../schemas/api";

const WS_A = "11111111-1111-4111-8111-111111111111";
const WS_B = "22222222-2222-4222-8222-222222222222";

function makeUser(overrides: Partial<UserPublic> = {}): UserPublic {
  return {
    id: "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa",
    email: "giangvien@example.com",
    role: "user",
    system_role: "user",
    display_name: "Nguyễn Minh",
    timezone: "Asia/Ho_Chi_Minh",
    locale: "vi",
    week_start: "auto",
    email_verified_at: null,
    memberships: [
      {
        workspace_id: WS_A,
        workspace_name: "Lớp An toàn thông tin",
        workspace_slug: "lop-attt",
        role: "reviewer",
        is_owner: true,
      },
      {
        workspace_id: WS_B,
        workspace_name: "Nhóm Khách mời",
        workspace_slug: "nhom-guest",
        role: "guest",
        is_owner: false,
      },
    ],
    created_at: "2026-12-06T00:00:00Z",
    ...overrides,
  };
}

function ToastTrigger(): ReactNode {
  const { pushToast } = useToast();
  return (
    <button
      type="button"
      onClick={() => pushToast({ variant: "success", title: "Đã lưu thay đổi" })}
    >
      Gửi thông báo
    </button>
  );
}

describe("Frontend RBAC permissions, RoleGate, Toast, and AppShell", () => {
  beforeEach(() => {
    resetAuthStoreForTests();
    setActiveWorkspaceId(null);
  });

  it("evaluates hasPermission() accurately across roles and system_role", () => {
    const user = makeUser();
    expect(hasPermission(user, "review:decide", WS_A)).toBe(true);
    expect(hasPermission(user, "workspace:delete", WS_A)).toBe(true);
    expect(hasPermission(user, "review:decide", WS_B)).toBe(false);
    expect(hasPermission(user, "document:create", WS_B)).toBe(false);
    expect(hasPermission(user, "document:read", WS_B)).toBe(true);
    expect(hasPermission(user, "admin:audit:read")).toBe(false);

    const admin = makeUser({ role: "admin", system_role: "admin" });
    expect(hasPermission(admin, "admin:audit:read")).toBe(true);
    expect(hasPermission(admin, "admin:settings:manage")).toBe(true);
  });

  it("RoleGate hides unauthorized elements and renders 403 page for guarded routes", () => {
    const guestOnly = makeUser({
      memberships: [
        {
          workspace_id: WS_B,
          workspace_name: "Khách",
          workspace_slug: "khach",
          role: "guest",
          is_owner: false,
        },
      ],
    });
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: guestOnly,
    });

    render(
      <MemoryRouter>
        <RoleGate permission="review:decide">
          <button type="button">Duyệt bài</button>
        </RoleGate>
        <RoleGate permission="admin:user:manage" showForbiddenPage>
          <div>Khu vực quản trị</div>
        </RoleGate>
      </MemoryRouter>,
    );

    expect(screen.queryByRole("button", { name: "Duyệt bài" })).not.toBeInTheDocument();
    expect(screen.queryByText("Khu vực quản trị")).not.toBeInTheDocument();
    expect(screen.getByText(/Lỗi 403/i)).toBeInTheDocument();
  });

  it("AppShell updates visible nav on workspace switch, shows admin nav only to admin, and passes axe", async () => {
    const user = userEvent.setup();
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: makeUser(),
    });

    const { container } = render(
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={["/dashboard"]}>
            <AppShell>
              <div>
                <h1>Trang Tổng quan</h1>
                <ToastTrigger />
              </div>
            </AppShell>
          </MemoryRouter>
        </ToastProvider>
      </ThemeProvider>,
    );

    // WS_A is reviewer -> Hàng đợi duyệt visible; Quản trị hệ thống hidden
    expect(screen.getByRole("link", { name: /Hàng đợi duyệt/i })).toBeInTheDocument();
    expect(screen.queryByText(/Quản trị hệ thống/i)).not.toBeInTheDocument();

    // Switch to WS_B (guest) -> Hàng đợi duyệt disappears immediately
    const switcher = screen.getByLabelText("Chọn workspace");
    await user.selectOptions(switcher, WS_B);
    expect(screen.queryByRole("link", { name: /Hàng đợi duyệt/i })).not.toBeInTheDocument();

    // Trigger toast notification
    await user.click(screen.getByRole("button", { name: "Gửi thông báo" }));
    expect(screen.getByText("Đã lưu thay đổi")).toBeInTheDocument();

    // Strict CSP check: zero inline style attributes
    expect(container.querySelector("[style]")).toBeNull();

    // Basic Axe WCAG AA check on AppShell
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(results.violations).toEqual([]);
  });

  it("Error pages (403 and 404) render accessible landmarks with zero axe violations", async () => {
    const { container } = render(
      <MemoryRouter>
        <ForbiddenPage />
        <NotFoundPage />
      </MemoryRouter>,
    );
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(results.violations).toEqual([]);
  });
});
