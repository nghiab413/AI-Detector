import { afterEach, describe, expect, it, vi } from "vitest";
import { changePassword } from "../lib/apiClient";
import {
  getAccessToken,
  resetAuthStoreForTests,
  setAuthSession,
} from "../lib/authStore";

describe("change password API", () => {
  afterEach(() => {
    vi.restoreAllMocks();
    resetAuthStoreForTests();
  });

  it("posts current/new passwords, sends CSRF, and clears auth session", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(null, { status: 204 }),
    );
    setAuthSession({
      access_token: "test-access-token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "test-csrf",
      user: {
        id: "11111111-1111-4111-8111-111111111111",
        email: "user@example.com",
        role: "user",
        created_at: "2026-12-01T00:00:00Z",
      },
    });

    await changePassword("OldStrongPassword!123", "NewStrongPassword!456");

    const [url, init] = fetchMock.mock.calls[0] ?? [];
    expect(String(url)).toContain("/api/v1/auth/change-password");
    expect(init?.method).toBe("POST");
    expect(init?.headers).toMatchObject({
      Authorization: "Bearer test-access-token",
      "X-CSRF-Token": "test-csrf",
    });
    expect(JSON.parse(String(init?.body))).toEqual({
      current_password: "OldStrongPassword!123",
      new_password: "NewStrongPassword!456",
    });
    expect(getAccessToken()).toBeNull();
  });
});
