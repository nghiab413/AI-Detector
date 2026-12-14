import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { fetchCurrentUser } from "../lib/apiClient";
import { getAccessToken, resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { ThemeProvider } from "../lib/theme";

const FAKE_JWT = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1MSJ9.sig_test_only";
const FAKE_JWT_REFRESHED = "eyJhbGciOiJIUzI1NiIsInR5cCI6IkpXVCJ9.eyJzdWIiOiJ1MSIsInIiOjF9.sig2";

function renderAt(initialPath: string): void {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <MemoryRouter initialEntries={[initialPath]}>
          <AppRoutes />
        </MemoryRouter>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

describe("Auth forms, in-memory token security, and 401 silent refresh", () => {
  beforeEach(() => {
    resetAuthStoreForTests();
    window.localStorage.clear();
    window.sessionStorage.clear();
    document.cookie = "csrf_token=; Max-Age=0; path=/";
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("validates login inputs and shows generic error without leaking account existence", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          error: {
            code: "AUTH_INVALID_CREDENTIALS",
            message: "Email hoặc mật khẩu không đúng.",
            request_id: "req_test1234",
          },
        }),
        { status: 401, headers: { "Content-Type": "application/json" } },
      ),
    );

    const user = userEvent.setup();
    renderAt("/login");

    await user.click(await screen.findByRole("button", { name: /Đăng nhập/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/email hợp lệ/i);
    expect(fetchMock).not.toHaveBeenCalled();

    await user.type(screen.getByLabelText(/^Email$/i), "user@example.com");
    await user.type(screen.getByLabelText(/^Mật khẩu$/i), "WrongPassword123!");
    await user.click(screen.getByRole("button", { name: /Đăng nhập/i }));

    expect(await screen.findByRole("alert")).toHaveTextContent("Email hoặc mật khẩu không đúng.");
  });

  it("keeps access token strictly in JS memory after login (never localStorage/sessionStorage/cookie)", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/auth/login")) {
        return new Response(
          JSON.stringify({
            access_token: FAKE_JWT,
            token_type: "bearer",
            expires_in: 900,
            csrf_token: "csrf-token-value",
            user: {
              id: "11111111-1111-4111-8111-111111111111",
              email: "alice@example.com",
              role: "user",
              created_at: "2026-11-25T10:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      return new Response(
        JSON.stringify({ items: [], total: 0, limit: 10, offset: 0 }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    const user = userEvent.setup();
    renderAt("/login");

    await user.type(await screen.findByLabelText(/^Email$/i), "alice@example.com");
    await user.type(screen.getByLabelText(/^Mật khẩu$/i), "StrongPassword!2026");
    await user.click(screen.getByRole("button", { name: /Đăng nhập/i }));

    expect(await screen.findByRole("heading", { name: /Lịch sử phân tích/i })).toBeInTheDocument();
    expect(getAccessToken()).toBe(FAKE_JWT);

    // Verify token is NOT persisted in localStorage, sessionStorage, or readable cookies
    expect(window.localStorage.length).toBe(0);
    expect(window.sessionStorage.length).toBe(0);
    expect(document.cookie).not.toContain(FAKE_JWT);
    expect(document.cookie).not.toContain("eyJhbGci");
  });

  it("validates register password rules and displays uniform anti-enumeration notice", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          status: "accepted",
          message: "Nếu email hợp lệ, yêu cầu đăng ký đã được tiếp nhận.",
        }),
        { status: 202, headers: { "Content-Type": "application/json" } },
      ),
    );

    const user = userEvent.setup();
    renderAt("/register");

    await user.type(await screen.findByLabelText(/^Email$/i), "newuser@example.com");
    await user.type(screen.getByLabelText(/Mật khẩu \(tối thiểu 12 ký tự\)/i), "short");
    await user.type(screen.getByLabelText(/Xác nhận mật khẩu/i), "short");
    await user.click(screen.getByRole("button", { name: /Đăng ký tài khoản/i }));
    expect(await screen.findByRole("alert")).toHaveTextContent(/12 đến 128 ký tự/i);

    await user.clear(screen.getByLabelText(/Mật khẩu \(tối thiểu 12 ký tự\)/i));
    await user.clear(screen.getByLabelText(/Xác nhận mật khẩu/i));
    await user.type(screen.getByLabelText(/Mật khẩu \(tối thiểu 12 ký tự\)/i), "StrongPass!202699");
    await user.type(screen.getByLabelText(/Xác nhận mật khẩu/i), "StrongPass!202699");
    await user.click(screen.getByRole("button", { name: /Đăng ký tài khoản/i }));

    expect(await screen.findByRole("status")).toHaveTextContent(
      "Nếu email hợp lệ, yêu cầu đăng ký đã được tiếp nhận.",
    );
  });

  it("refreshes access token once on 401 and retries protected API call", async () => {
    setAuthSession({
      access_token: FAKE_JWT,
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf-abc",
      user: {
        id: "11111111-1111-4111-8111-111111111111",
        email: "alice@example.com",
        role: "user",
        system_role: "user",
        timezone: "Asia/Ho_Chi_Minh",
        locale: "vi",
        week_start: "auto",
        memberships: [],
        created_at: "2026-11-25T10:00:00Z",
      },
    });

    let meCalls = 0;
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/auth/me")) {
        meCalls += 1;
        if (meCalls === 1) {
          return new Response(
            JSON.stringify({
              error: {
                code: "AUTH_TOKEN_EXPIRED",
                message: "Expired",
                request_id: "req_1",
              },
            }),
            { status: 401, headers: { "Content-Type": "application/json" } },
          );
        }
        const headers = new Headers(init?.headers);
        expect(headers.get("Authorization")).toBe(`Bearer ${FAKE_JWT_REFRESHED}`);
        return new Response(
          JSON.stringify({
            id: "11111111-1111-4111-8111-111111111111",
            email: "alice@example.com",
            role: "user",
            created_at: "2026-11-25T10:00:00Z",
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      if (url.endsWith("/api/v1/auth/refresh")) {
        const headers = new Headers(init?.headers);
        expect(headers.get("X-CSRF-Token")).toBe("csrf-abc");
        return new Response(
          JSON.stringify({
            access_token: FAKE_JWT_REFRESHED,
            token_type: "bearer",
            expires_in: 900,
            csrf_token: "csrf-xyz",
            user: {
              id: "11111111-1111-4111-8111-111111111111",
              email: "alice@example.com",
              role: "user",
              created_at: "2026-11-25T10:00:00Z",
            },
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      throw new Error(`Unexpected fetch URL: ${url}`);
    });

    const user = await fetchCurrentUser();
    await waitFor(() => {
      expect(user.email).toBe("alice@example.com");
      expect(getAccessToken()).toBe(FAKE_JWT_REFRESHED);
      expect(fetchMock).toHaveBeenCalledTimes(3);
    });
  });
});
