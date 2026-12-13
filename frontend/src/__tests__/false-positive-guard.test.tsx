import "../i18n";
import { render, screen } from "@testing-library/react";
import { describe, expect, it } from "vitest";
import { FalsePositiveGuardCard } from "../components/FalsePositiveGuardCard";

describe("FalsePositiveGuardCard", () => {
  it("renders calm reassurance when risk is low and no factors triggered", () => {
    render(
      <FalsePositiveGuardCard
        guard={{
          risk_level: "low",
          review_recommended: false,
          factors: [],
        }}
      />,
    );
    expect(screen.getByText(/Rủi ro dương tính giả: Thấp|False-positive risk: Low/i)).toBeInTheDocument();
    expect(
      screen.getByText(/Không ghi nhận yếu tố rủi ro dương tính giả|No major false-positive caveats/i),
    ).toBeInTheDocument();
  });

  it("renders high-risk caveats, metrics, and manual review badge", () => {
    render(
      <FalsePositiveGuardCard
        guard={{
          risk_level: "high",
          review_recommended: true,
          factors: [
            { code: "short_text_sample", severity: "high", metric: "55 words" },
            { code: "stripped_image_metadata", severity: "medium", metric: "EXIF: 0" },
          ],
        }}
      />,
    );
    expect(screen.getByText(/Rủi ro dương tính giả: Cao|False-positive risk: High/i)).toBeInTheDocument();
    expect(screen.getByText(/Khuyến nghị kiểm duyệt thủ công|Human review recommended/i)).toBeInTheDocument();
    expect(screen.getByText("55 words")).toBeInTheDocument();
    expect(screen.getByText("EXIF: 0")).toBeInTheDocument();
  });
});
