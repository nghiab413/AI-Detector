import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { SafeMarkdown, sanitizeLinkUrl } from "../components/SafeMarkdown";

describe("SafeMarkdown XSS sanitization", () => {
  it("blocks <script>, onerror, onload, javascript: and data: XSS payloads", () => {
    const malicious = [
      "**Kết quả ước lượng:**",
      "<script>window.__xss = 1; alert(1)</script>",
      '<img src="x" onerror="alert(1)" />',
      '<svg onload="alert(1)"></svg>',
      "[Bấm vào đây](javascript:alert(1))",
      "[Tệp độc hại](data:text/html,<script>alert(1)</script>)",
      "[Tài liệu hợp lệ](https://example.com/guide)",
    ].join("\n\n");

    const { container } = render(<SafeMarkdown content={malicious} />);

    expect(container.querySelector("script")).toBeNull();
    expect(container.querySelector("svg")).toBeNull();
    expect(container.querySelector("img")).toBeNull();
    expect(container.innerHTML).not.toContain("onerror=");
    expect(container.innerHTML).not.toContain("onload=");
    expect(container.innerHTML).not.toContain("javascript:");

    // Safe HTTPS link preserved with safe rel/target
    const safeLink = screen.getByRole("link", { name: "Tài liệu hợp lệ" });
    expect(safeLink).toHaveAttribute("href", "https://example.com/guide");
    expect(safeLink).toHaveAttribute("rel", "noopener noreferrer nofollow");
  });

  it("sanitizes dangerous URL schemes directly", () => {
    expect(sanitizeLinkUrl("javascript:alert(1)")).toBe("");
    expect(sanitizeLinkUrl("  JAVASCRIPT:alert(1)")).toBe("");
    expect(sanitizeLinkUrl("data:text/html,<h1>x</h1>")).toBe("");
    expect(sanitizeLinkUrl("vbscript:msgbox(1)")).toBe("");
    expect(sanitizeLinkUrl("https://example.org/docs")).toBe("https://example.org/docs");
  });
});
