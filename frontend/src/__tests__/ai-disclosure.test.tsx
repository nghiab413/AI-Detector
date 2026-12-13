import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor } from "@testing-library/react";
import { useState } from "react";
import { describe, expect, it, vi } from "vitest";
import { AiDisclosureCard } from "../components/AiDisclosureCard";
import { AiDisclosureForm, type AiDisclosureValue } from "../components/AiDisclosureForm";
import * as apiClient from "../lib/apiClient";

function FormHarness() {
  const [val, setVal] = useState<AiDisclosureValue>({ level: "none", tools: "", note: "" });
  return <AiDisclosureForm value={val} onChange={setVal} />;
}

describe("AI Disclosure UI", () => {
  it("hides tools input for 'none' and shows it when selecting 'assisted_draft'", () => {
    render(<FormHarness />);
    expect(screen.queryByLabelText(/Công cụ AI đã sử dụng|AI tools used/i)).not.toBeInTheDocument();

    const assistedRadio = screen.getByRole("radio", {
      name: /Hỗ trợ viết nháp|Assisted drafting/i,
    });
    fireEvent.click(assistedRadio);
    expect(screen.getByLabelText(/Công cụ AI đã sử dụng|AI tools used/i)).toBeInTheDocument();
  });

  it("renders mismatch_high comparison and saves inline disclosure update", async () => {
    const spy = vi.spyOn(apiClient, "updateFileDisclosure").mockResolvedValue({
      id: "file-1",
      original_filename: "report.pdf",
      file_category: "pdf",
      detected_mime: "application/pdf",
      actual_size: 4096,
      status: "ready",
      reject_reason: null,
      ai_disclosure_level: "assisted_draft",
      ai_disclosure_tools: "ChatGPT",
      ai_disclosure_note: "Drafted outline",
      ai_disclosed_at: "2026-12-13T10:00:00Z",
      expires_at: "2026-12-20T10:00:00Z",
      created_at: "2026-12-13T09:00:00Z",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    render(
      <QueryClientProvider client={qc}>
        <AiDisclosureCard
          analysisId="ana-1"
          fileId="file-1"
          aiProbability={86.4}
          confidence={84.0}
          disclosure={{
            level: "none",
            tools: null,
            note: "Self-written",
            disclosed_at: "2026-12-13T09:30:00Z",
            alignment_status: "mismatch_high",
          }}
        />
      </QueryClientProvider>,
    );

    expect(screen.getByText(/Chênh lệch cao|High gap/i)).toBeInTheDocument();
    expect(screen.getByText("86.4%")).toBeInTheDocument();

    fireEvent.click(screen.getByRole("button", { name: /Cập nhật khai báo|Update disclosure/i }));
    fireEvent.click(screen.getByRole("radio", { name: /Hỗ trợ viết nháp|Assisted drafting/i }));
    fireEvent.change(screen.getByLabelText(/Công cụ AI đã sử dụng|AI tools used/i), {
      target: { value: "ChatGPT" },
    });
    fireEvent.click(screen.getByRole("button", { name: /Lưu khai báo|Save disclosure/i }));

    await waitFor(() => {
      expect(spy).toHaveBeenCalledWith("file-1", {
        ai_disclosure_level: "assisted_draft",
        ai_disclosure_tools: "ChatGPT",
        ai_disclosure_note: "Self-written",
      });
    });
    spy.mockRestore();
  });
});
