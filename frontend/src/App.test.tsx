import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import App from "./App";
import { resetAuthStoreForTests } from "./lib/authStore";

describe("App smoke", () => {
  it("renders AIDetector login shell when unauthenticated", async () => {
    resetAuthStoreForTests();
    render(<App />);
    expect(
      await screen.findByRole("heading", { name: /Đăng nhập AIDetector/i }),
    ).toBeInTheDocument();
  });
});
