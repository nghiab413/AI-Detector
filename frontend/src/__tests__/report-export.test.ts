import { afterEach, describe, expect, it, vi } from "vitest";
import { downloadAnalysisReport } from "../lib/apiClient";
import { setAuthSession } from "../lib/authStore";

describe("analysis PDF export API", () => {
  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("downloads the report PDF as a blob", async () => {
    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      new Response(new Uint8Array([37, 80, 68, 70]), {
        status: 200,
        headers: { "Content-Type": "application/pdf" },
      }),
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

    const blob = await downloadAnalysisReport("analysis-id");
    expect(blob.type).toBe("application/pdf");
    expect(blob.size).toBeGreaterThan(0);
  });
});
