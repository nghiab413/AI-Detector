import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";

import App from "./App";

describe("App (Phase 1 minimal page)", () => {
  it("renders the Hello AIDetector heading", () => {
    render(<App />);
    expect(screen.getByRole("heading", { name: /Hello — AIDetector/i })).toBeInTheDocument();
  });
});
