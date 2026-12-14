import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { DocumentSpansViewer } from "../components/DocumentSpansViewer";
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { ProbabilityGauge } from "../components/ProbabilityGauge";
import { SignalList } from "../components/SignalList";
import { ToastProvider } from "../components/ToastProvider";
import i18n, { getActiveLocale, normalizeLocale, setActiveLocale } from "../i18n";
import {
  formatBytes,
  formatDateOnly,
  formatDateTime,
  formatNumber,
  formatPercent,
  formatRelativeTime,
} from "../i18n/formatters";
import { ThemeProvider } from "../lib/theme";
import { DashboardPage } from "../pages/DashboardPage";
import { ForbiddenPage, NotFoundPage, ServerErrorPage } from "../pages/ErrorPages";
import { UploadPage } from "../pages/UploadPage";

function wrapWithProviders(ui: React.ReactNode): React.ReactElement {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return (
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter>{ui}</MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>
  );
}

describe("Phase 2.1 i18n (`vi` <-> `en`, Intl formatters, pluralization, security & a11y)", () => {
  beforeEach(async () => {
    window.localStorage.clear();
    await setActiveLocale("vi");
  });

  afterEach(async () => {
    vi.restoreAllMocks();
    window.localStorage.clear();
    await setActiveLocale("vi");
  });

  it("whitelists locales and neutralizes invalid/malicious locale values", () => {
    expect(normalizeLocale("en-US")).toBe("en");
    expect(normalizeLocale("vi_VN")).toBe("vi");
    expect(normalizeLocale("../../../etc/passwd")).toBeNull();
    expect(normalizeLocale("<script>alert(1)</script>")).toBeNull();
    expect(normalizeLocale("fr")).toBeNull();
  });

  it("formats numbers, percentages, bytes, dates, and relative time via Intl APIs", () => {
    expect(formatPercent(78.4, "vi")).toContain("78,4");
    expect(formatPercent(78.4, "en")).toContain("78.4");
    expect(formatNumber(12345, "en")).toBe("12,345");
    expect(formatBytes(2048, { locale: "en" })).toContain("2");
    expect(formatDateOnly("2026-12-06T12:00:00Z", { locale: "en", timeZone: "UTC" })).toContain("2026");
    expect(formatDateTime("2026-12-06T12:00:00Z", { locale: "en", timeZone: "UTC" })).toContain("26");
    expect(
      formatRelativeTime("2026-12-06T11:55:00Z", {
        locale: "en",
        now: new Date("2026-12-06T12:00:00Z"),
      }),
    ).toMatch(/minute/i);
  });

  it("switches UI between Vietnamese and English and syncs <html lang>", async () => {
    const user = userEvent.setup();
    render(
      wrapWithProviders(
        <div>
          <LanguageSwitcher />
          <ForbiddenPage />
          <NotFoundPage />
          <ServerErrorPage onRetry={() => undefined} />
          <ProbabilityGauge label="AI Likelihood" value={75} />
          <UploadPage />
        </div>,
      ),
    );

    expect(document.documentElement.lang).toBe("vi");
    expect(screen.getByText("Bạn không có quyền xem trang này")).toBeInTheDocument();
    expect(screen.getByText("Tải tệp lên để phân tích")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Chuyển ngôn ngữ/i }));
    await user.click(screen.getByRole("option", { name: /English/i }));

    await waitFor(() => {
      expect(getActiveLocale()).toBe("en");
      expect(document.documentElement.lang).toBe("en");
      expect(screen.getByText("You do not have permission to view this page")).toBeInTheDocument();
      expect(screen.getByText("Upload File for Analysis")).toBeInTheDocument();
      expect(screen.getByText("High level")).toBeInTheDocument();
    });
  });

  it("handles English singular/plural forms on DashboardPage and escapes XSS in filenames", async () => {
    const fetchMock = vi.spyOn(globalThis, "fetch").mockResolvedValueOnce(
      new Response(
        JSON.stringify({
          total: 1,
          limit: 10,
          offset: 0,
          items: [
            {
              id: "11111111-1111-4111-8111-111111111111",
              file_id: "22222222-2222-4222-8222-222222222222",
              file_category: "pdf",
              original_filename: "<script>alert(1)</script>.pdf",
              status: "done",
              progress: 100,
              algorithm_version: "2.0",
              ai_probability: 42.5,
              confidence: 70.0,
              verdict_level: "medium",
              error_code: null,
              created_at: "2026-12-06T10:00:00Z",
              completed_at: "2026-12-06T10:01:00Z",
            },
          ],
        }),
        { status: 200, headers: { "Content-Type": "application/json" } },
      ),
    );

    await setActiveLocale("en");
    const { container } = render(wrapWithProviders(<DashboardPage />));

    await waitFor(() => {
      expect(screen.getByText("Your Analysis History")).toBeInTheDocument();
      expect(screen.getByText(/Total 1 analysis/)).toBeInTheDocument();
      expect(screen.getByText("<script>alert(1)</script>.pdf")).toBeInTheDocument();
    });
    expect(container.querySelector("script")).toBeNull();
    expect(fetchMock).toHaveBeenCalled();

    const lastCallHeaders = new Headers(fetchMock.mock.calls[0]?.[1]?.headers);
    expect(lastCallHeaders.get("Accept-Language")).toBe("en");
    expect(i18n.t("pagination.count", { ns: "dashboard", count: 2 })).toBe("Total 2 analyses");
  });

  it("renders English components with zero axe accessibility violations", async () => {
    await setActiveLocale("en");
    const { container } = render(
      wrapWithProviders(
        <main>
          <UploadPage />
          <h2>Signals</h2>
          <h3>Breakdown</h3>
          <SignalList
            signals={[
              {
                signal_name: "img_ela",
                display_name: "Error Level Analysis for AI Evidence (ELA)",
                target_axis: "ai",
                value: 0.65,
                weight: 0.2,
                effective_weight: 0.4,
                status: "ok",
                evidence: "Moderate localized variance observed.",
                details: {},
              },
            ]}
          />
          <DocumentSpansViewer spans={[]} />
        </main>,
      ),
    );

    expect(screen.getByText("Weight: 40%")).toBeInTheDocument();
    const results = await axe.run(container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(results.violations).toEqual([]);
  });
});
