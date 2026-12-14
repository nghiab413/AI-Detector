import { afterEach, describe, expect, it, vi } from "vitest";
import { listAdminAccounts, setAdminAccountActive } from "../lib/apiClient";
import { setAuthSession } from "../lib/authStore";

describe("admin account API", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("lists accounts with search and updates active state", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = String(input);
      if (url.includes("/admin/accounts?")) {
        return new Response(
          JSON.stringify({
            items: [
              {
                id: "11111111-1111-4111-8111-111111111111",
                email: "user@example.com",
                role: "user",
                is_active: true,
                created_at: "2026-12-01T00:00:00Z",
                analysis_count: 2,
              },
            ],
            total: 1,
            limit: 20,
            offset: 0,
          }),
          { status: 200, headers: { "Content-Type": "application/json" } },
        );
      }
      expect(init?.method).toBe("PATCH");
      return new Response(
        JSON.stringify({
          id: "11111111-1111-4111-8111-111111111111",
          email: "user@example.com",
          role: "user",
          is_active: false,
          created_at: "2026-12-01T00:00:00Z",
          analysis_count: 2,
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      );
    });

    setAuthSession({
      access_token: "test-token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf",
      user: {
        id: "22222222-2222-4222-8222-222222222222",
        email: "admin@example.com",
        role: "admin",
        created_at: "2026-12-01T00:00:00Z",
      },
    });

    const listed = await listAdminAccounts({ search: "user", limit: 20 });
    const updated = await setAdminAccountActive(
      "11111111-1111-4111-8111-111111111111",
      false,
    );

    expect(listed.items[0]?.analysis_count).toBe(2);
    expect(updated.is_active).toBe(false);
    expect(String(fetchMock.mock.calls[0]?.[0])).toContain("search=user");
  });
});
