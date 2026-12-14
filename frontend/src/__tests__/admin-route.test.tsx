import { render, screen } from "@testing-library/react";
import { MemoryRouter } from "react-router-dom";
import { describe, expect, it } from "vitest";
import { ProtectedRoute } from "../components/ProtectedRoute";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";

describe("admin route guard", () => {
  it("returns a 403-style page for a regular user", () => {
    resetAuthStoreForTests();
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

    render(
      <MemoryRouter>
        <ProtectedRoute requiredRole="admin">
          <div>Admin content</div>
        </ProtectedRoute>
      </MemoryRouter>,
    );

    expect(screen.getByRole("alert")).toHaveTextContent(/không có quyền/i);
  });
});
