import { afterEach, describe, expect, it, vi } from "vitest";
import { listAnalyses } from "../lib/apiClient";
import { setAuthSession } from "../lib/authStore";

describe("history API filters", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("sends filename, date and confidence filters to the existing analyses API", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(
        JSON.stringify({ items: [], total: 0, limit: 10, offset: 0 }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );
    setAuthSession({
      access_token: "test-token",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf",
      user: {
        id: "11111111-1111-4111-8111-111111111111",
        email: "user@example.com",
        role: "user",
        created_at: "2026-12-01T00:00:00Z",
      },
    });

    await listAnalyses({
      search: "photo",
      date_from: "2026-12-01",
      date_to: "2026-12-02",
      confidence_min: 50,
      confidence_max: 90,
      limit: 10,
      offset: 0,
    });

    const url = String(fetchMock.mock.calls[0]?.[0]);
    expect(url).toContain("search=photo");
    expect(url).toContain("date_from=2026-12-01");
    expect(url).toContain("confidence_min=50");
    expect(url).toContain("confidence_max=90");
  });
});
