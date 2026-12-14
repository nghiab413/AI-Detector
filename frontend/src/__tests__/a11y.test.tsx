import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render } from "@testing-library/react";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ChatPanel } from "../components/ChatPanel";
import { ProbabilityGauge } from "../components/ProbabilityGauge";
import { SignalList } from "../components/SignalList";
import { ThemeProvider } from "../lib/theme";
import { LoginPage } from "../pages/LoginPage";
import { RegisterPage } from "../pages/RegisterPage";

async function expectNoA11yViolations(container: HTMLElement): Promise<void> {
  const results = await axe.run(container, {
    rules: {
      // jsdom does not compute layout contrast reliably; checked in Playwright browser E2E.
      "color-contrast": { enabled: false },
    },
  });
  expect(results.violations).toEqual([]);
}

describe("Accessibility (axe-core WCAG AA)", () => {
  it("LoginPage has zero axe violations", async () => {
    const qc = new QueryClient();
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <MemoryRouter initialEntries={["/login"]}>
            <LoginPage />
          </MemoryRouter>
        </ThemeProvider>
      </QueryClientProvider>,
    );
    await expectNoA11yViolations(container);
  });

  it("RegisterPage has zero axe violations", async () => {
    const qc = new QueryClient();
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <MemoryRouter initialEntries={["/register"]}>
            <RegisterPage />
          </MemoryRouter>
        </ThemeProvider>
      </QueryClientProvider>,
    );
    await expectNoA11yViolations(container);
  });

  it("Result components (ProbabilityGauge, SignalList, ChatPanel) have zero axe violations", async () => {
    const { container } = render(
      <div>
        <ProbabilityGauge label="Khả năng do AI tạo sinh" value={62} />
        <SignalList
          signals={[
            {
              signal_name: "img_ela",
              display_name: "Mức lỗi nén phục vụ ước lượng AI (ELA)",
              target_axis: "ai",
              value: 0.72,
              weight: 0.2,
              effective_weight: 0.4,
              status: "ok",
              evidence: "Mức lỗi nén hỗ trợ ước lượng AI.",
              details: { p98_zscore: 4.1 },
            },
          ]}
        />
        <ChatPanel analysisId="11111111-1111-4111-8111-111111111111" />
      </div>,
    );
    await expectNoA11yViolations(container);
  });
});
