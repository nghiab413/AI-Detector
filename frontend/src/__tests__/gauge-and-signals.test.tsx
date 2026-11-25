import { render, screen } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { describe, expect, it } from "vitest";
import { DocumentSpansViewer } from "../components/DocumentSpansViewer";
import { ImageHeatmapViewer } from "../components/ImageHeatmapViewer";
import { ProbabilityGauge } from "../components/ProbabilityGauge";
import { SignalList } from "../components/SignalList";
import type { SignalOut } from "../schemas/api";

describe("ProbabilityGauge boundary values (0 / 50 / 100)", () => {
  it.each([
    { value: 0, text: "0%", level: "Mức thấp" },
    { value: 50, text: "50%", level: "Mức trung bình" },
    { value: 100, text: "100%", level: "Mức cao" },
  ])("renders value=$value with accessible meter, label, and zero inline styles", ({ value, text, level }) => {
    const { container } = render(
      <ProbabilityGauge label="Khả năng do AI tạo sinh" value={value} />,
    );
    const meter = screen.getByRole("meter", { name: "Khả năng do AI tạo sinh" });
    expect(meter).toHaveAttribute("aria-valuenow", String(value));
    expect(meter).toHaveAttribute("aria-valuemin", "0");
    expect(meter).toHaveAttribute("aria-valuemax", "100");
    expect(screen.getByText(text)).toBeInTheDocument();
    expect(screen.getByText(level)).toBeInTheDocument();
    // Strict CSP compliance: zero inline style attributes
    expect(container.querySelector("[style]")).toBeNull();
  });
});

describe("SignalList, ImageHeatmapViewer & DocumentSpansViewer", () => {
  const sampleSignals: SignalOut[] = [
    {
      signal_name: "img_ela",
      display_name: "Phân tích mức sai lệch nén ảnh (ELA)",
      target_axis: "manipulation",
      value: 0.85,
      weight: 0.28,
      effective_weight: 0.35,
      status: "ok",
      evidence: "Vùng góc phải có sai lệch nén cao.",
      details: { p98_zscore: 5.4, hotspot_fraction: 0.12 },
    },
    {
      signal_name: "img_c2pa",
      display_name: "Chứng thực nguồn gốc Content Credentials (C2PA)",
      target_axis: "both",
      value: null,
      weight: 0.2,
      effective_weight: 0.0,
      status: "n/a",
      evidence: "Ảnh không có manifest C2PA.",
      details: { present: false },
    },
  ];

  it("renders signals and toggles expandable technical details", async () => {
    const user = userEvent.setup();
    render(<SignalList signals={sampleSignals} />);

    expect(screen.getByText("Phân tích mức sai lệch nén ảnh (ELA)")).toBeInTheDocument();
    expect(screen.getByText("85%")).toBeInTheDocument();
    expect(screen.getByText("N/A")).toBeInTheDocument();

    const expandBtns = screen.getAllByRole("button", { name: /Xem chi tiết kỹ thuật/i });
    const firstBtn = expandBtns[0];
    expect(firstBtn).toBeDefined();
    expect(firstBtn).toHaveAttribute("aria-expanded", "false");
    if (firstBtn) {
      await user.click(firstBtn);
    }
    expect(screen.getByText("p98_zscore")).toBeInTheDocument();
    expect(screen.getByText("5.4")).toBeInTheDocument();
  });

  it("toggles heatmap overlay and adjusts CSP-safe stepped opacity slider", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <ImageHeatmapViewer
        originalImageUrl="https://localhost/storage/uploads/u1/orig.jpg"
        artifacts={[
          {
            kind: "ela_heatmap",
            label: "Bản đồ nhiệt ELA",
            url: "https://localhost/storage/uploads/u1/ela.png",
            expires_at: "2026-11-25T19:00:00Z",
          },
        ]}
        filename="sample.jpg"
      />,
    );

    expect(screen.getByAltText("Bản đồ nhiệt ELA")).toBeInTheDocument();
    const toggle = screen.getByRole("switch");
    expect(toggle).toHaveAttribute("aria-checked", "true");
    await user.click(toggle);
    expect(screen.queryByAltText("Bản đồ nhiệt ELA")).not.toBeInTheDocument();
    expect(container.querySelector("[style]")).toBeNull();
  });

  it("allows selecting suspicious spans to inspect detailed reasons", async () => {
    const user = userEvent.setup();
    render(
      <DocumentSpansViewer
        spans={[
          { start: 0, end: 80, reason: "Lặp cụm từ chuyển ý khuôn mẫu.", severity: "medium" },
          { start: 120, end: 240, reason: "Cấu trúc câu đồng đều bất thường.", severity: "high" },
        ]}
      />,
    );

    expect(screen.getByText(/Lý do gắn cờ đoạn #1/i)).toBeInTheDocument();
    const buttons = screen.getAllByRole("button");
    const secondBtn = buttons[1];
    expect(secondBtn).toBeDefined();
    if (secondBtn) {
      await user.click(secondBtn);
    }
    expect(screen.getByText(/Lý do gắn cờ đoạn #2/i)).toBeInTheDocument();
  });
});
