import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { describe, expect, it, vi } from "vitest";
import { ExifXmpTreeViewer } from "../components/analysis/ExifXmpTreeViewer";
import { RevisionAdvisorTab } from "../components/analysis/RevisionAdvisorTab";
import { VersionCompareTab } from "../components/analysis/VersionCompareTab";
import { DocumentSpansViewer } from "../components/DocumentSpansViewer";
import { ImageHeatmapViewer } from "../components/ImageHeatmapViewer";
import { ToastProvider } from "../components/ToastProvider";
import i18n from "../i18n";
import * as apiClient from "../lib/apiClient";
import * as permissions from "../lib/permissions";
import { ThemeProvider } from "../lib/theme";
import { AnalysisDetailPage } from "../pages/AnalysisDetailPage";

async function expectNoA11yViolations(container: HTMLElement): Promise<void> {
  const results = await axe.run(container, {
    rules: {
      "color-contrast": { enabled: false },
    },
  });
  expect(results.violations).toEqual([]);
}

describe("Phase 9 Stitch S08 & S09 AI Core Components", () => {
  it("ImageHeatmapViewer toggles Overlay vs Side-by-Side and synchronized Zoom without inline styles", async () => {
    const user = userEvent.setup();
    const { container } = render(
      <ImageHeatmapViewer
        originalImageUrl="https://localhost/storage/orig.jpg"
        artifacts={[
          {
            kind: "ela",
            label: "Bản đồ nhiệt ELA",
            url: "https://localhost/storage/ela.png",
            expires_at: "2026-12-08T12:00:00Z",
          },
        ]}
        filename="photo.jpg"
      />,
    );

    const sideBtn = screen.getByRole("button", { name: /So sánh song song|Side by side/i });
    await user.click(sideBtn);
    expect(sideBtn).toHaveAttribute("aria-pressed", "true");
    expect(screen.getByText(/^(Ảnh gốc|Original Image)$/i)).toBeInTheDocument();
    expect(screen.getByText(/^Lớp phủ ELA|^ELA Overlay/i)).toBeInTheDocument();

    const zoomSelect = screen.getByRole("combobox");
    await user.selectOptions(zoomSelect, "200");
    expect((zoomSelect as HTMLSelectElement).value).toBe("200");
    expect(container.querySelector("[style]")).toBeNull();
  });

  it("ExifXmpTreeViewer renders 6 branches, Author sensitive redaction, and Reviewer GPS coords", () => {
    const { container, rerender } = render(
      <ExifXmpTreeViewer
        exifTree={{
          camera: { Make: "Canon", Model: "EOS R5" },
          lens: { LensModel: "RF 50mm" },
          timestamps: { DateTimeOriginal: "2026:10:01 12:00:00" },
          software_and_ai: { CreatorTool: "Lightroom" },
          color_and_image: { Dimensions: "1200x800" },
          sensitive: {},
          sensitive_redacted: true,
          has_exif: true,
          has_xmp: true,
        }}
      />,
    );
    expect(screen.getByText("Canon")).toBeInTheDocument();
    expect(screen.getAllByText(/Author/i).length).toBeGreaterThanOrEqual(1);
    expect(container.querySelector("[style]")).toBeNull();

    rerender(
      <ExifXmpTreeViewer
        exifTree={{
          camera: { Make: "Canon" },
          lens: {},
          timestamps: {},
          software_and_ai: {},
          color_and_image: {},
          sensitive: { GPSLatitude: "10.762622", BodySerialNumber: "SN-42" },
          sensitive_redacted: false,
          has_exif: true,
          has_xmp: false,
        }}
      />,
    );
    expect(screen.getByText("10.762622")).toBeInTheDocument();
    expect(screen.getByText("SN-42")).toBeInTheDocument();
  });

  it("DocumentSpansViewer displays quote excerpts even without full documentText", () => {
    render(
      <DocumentSpansViewer
        spans={[
          {
            start: 0,
            end: 85,
            quote: "In conclusion, artificial intelligence plays a crucial role.",
            score: 0.88,
            reason: "Uniform rhetorical phrasing",
            severity: "high",
          },
        ]}
      />,
    );
    expect(
      screen.getByText(/In conclusion, artificial intelligence plays a crucial role\./),
    ).toBeInTheDocument();
  });

  it("RevisionAdvisorTab displays ethical banner, checkable steps & zero violations", async () => {
    const user = userEvent.setup();
    vi.spyOn(apiClient, "getRevisionSuggestions").mockResolvedValueOnce({
      analysis_id: "ana-1",
      disclaimer: "Ước lượng xác suất.",
      ethical_notice:
        "Gợi ý chỉ nhằm nâng cao tính nguyên bản, trích dẫn và minh bạch học thuật.",
      items: [
        {
          id: "rev-1",
          analysis_id: "ana-1",
          span_index: 0,
          span_start: 0,
          span_end: 60,
          span_quote: "Trong bối cảnh hiện nay...",
          explanation: "Nên bổ sung nguồn thực nghiệm.",
          suggestions: [
            "Bổ sung số liệu tự đo đạc tại phòng thí nghiệm.",
            "Trích dẫn nguồn tài liệu gốc.",
            "Diễn đạt lại mạch lập luận cá nhân.",
          ],
          self_check_questions: ["Bạn có dữ liệu gốc không?", "Bạn đã đọc nguồn gốc chưa?"],
          is_fallback: false,
          created_at: "2026-12-08T03:00:00Z",
        },
      ],
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <RevisionAdvisorTab analysisId="ana-1" />
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(screen.getByText(/Nên bổ sung nguồn thực nghiệm/)).toBeInTheDocument(),
    );
    const firstCheckbox = screen.getAllByRole("checkbox")[0];
    expect(firstCheckbox).toBeDefined();
    expect(firstCheckbox).toHaveAttribute("aria-checked", "false");
    if (firstCheckbox) {
      await user.click(firstCheckbox);
      expect(firstCheckbox).toHaveAttribute("aria-checked", "true");
    }
    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);
  });

  it("VersionCompareTab renders delta cards, signal diffs & line-by-line diff cleanly", async () => {
    vi.spyOn(apiClient, "listDocumentVersions").mockResolvedValueOnce({
      items: [
        {
          id: "ver-1",
          document_id: "doc-1",
          version_no: 1,
          original_filename: "draft-v1.pdf",
          mime_type: "application/pdf",
          media_kind: "document",
          size_bytes: 1200,
          sha256: "a".repeat(64),
          word_count: 150,
          image_phash: null,
          image_dhash: null,
          upload_status: "validated",
          validation_error: null,
          created_by: "u1",
          created_at: "2026-12-08T01:00:00Z",
        },
        {
          id: "ver-2",
          document_id: "doc-1",
          version_no: 2,
          original_filename: "final-v2.pdf",
          mime_type: "application/pdf",
          media_kind: "document",
          size_bytes: 1450,
          sha256: "b".repeat(64),
          word_count: 210,
          image_phash: null,
          image_dhash: null,
          upload_status: "validated",
          validation_error: null,
          created_by: "u1",
          created_at: "2026-12-08T02:00:00Z",
        },
      ],
    });
    vi.spyOn(apiClient, "compareDocumentVersions").mockResolvedValueOnce({
      document_id: "doc-1",
      document_title: "Report.pdf",
      v1: {
        version_id: "ver-1",
        version_no: 1,
        analysis_id: "a1",
        run_no: 1,
        ai_probability: 76.0,
        confidence: 80.0,
        verdict_level: "high",
        suspicious_spans_count: 2,
        completed_at: "2026-12-08T01:05:00Z",
      },
      v2: {
        version_id: "ver-2",
        version_no: 2,
        analysis_id: "a2",
        run_no: 1,
        ai_probability: 29.5,
        confidence: 81.0,
        verdict_level: "low",
        suspicious_spans_count: 0,
        completed_at: "2026-12-08T02:05:00Z",
      },
      delta_ai: -46.5,
      similarity_v1: null,
      similarity_v2: null,
      delta_similarity: null,
      suspicious_spans_v1: 2,
      suspicious_spans_v2: 0,
      delta_spans: -2,
      resolved_quotes: ["Old templated sentence."],
      new_quotes: [],
      signals_diff: [
        {
          signal_name: "txt_burstiness",
          display_name: "Burstiness",
          status_v1: "ok",
          score_v1: 0.85,
          status_v2: "ok",
          score_v2: 0.25,
          delta: -0.6,
        },
      ],
      diff_lines: [
        { kind: "remove", text: "Old AI intro" },
        { kind: "add", text: "Empirical lab observations from trial #4" },
      ],
      disclaimer: "Ước lượng xác suất.",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <VersionCompareTab documentId="doc-1" workspaceId="ws-1" currentVersionId="ver-2" />
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("-46.5%")).toBeInTheDocument());
    expect(screen.getByText("Empirical lab observations from trial #4")).toBeInTheDocument();
    expect(screen.getByText("Old templated sentence.", { exact: false })).toBeInTheDocument();
    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);
  });

  it("AnalysisDetailPage switches Run History, triggers Re-run and switches vi <-> en cleanly", async () => {
    const user = userEvent.setup();
    vi.spyOn(permissions, "useCan").mockReturnValue({
      can: (perm: string) => perm === "analysis:read" || perm === "analysis:rerun",
      isAdmin: false,
      memberships: [],
      activeWorkspaceId: "ws-1",
      setActiveWorkspaceId: vi.fn(),
      activeMembership: null,
    });

    vi.spyOn(apiClient, "getAnalysis").mockResolvedValue({
      id: "ana-2",
      file_id: null,
      document_id: "doc-1",
      document_version_id: "ver-2",
      workspace_id: "ws-1",
      campaign_id: "cmp-1",
      campaign_title: "Midterm Essay",
      ai_flag_threshold: 70,
      media_kind: "document",
      original_filename: "essay.pdf",
      run_no: 2,
      status: "done",
      progress: 100,
      algorithm_version: "2.0",
      model_used: "deepseek-chat",
      ai_probability: 42.5,
      confidence: 84.0,
      verdict_level: "medium",
      disclaimer: "Probabilistic estimate only.",
      signals: [],
      explanation: "Balanced local signals.",
      remediation: [],
      limitations: [],
      suspicious_spans: [],
      artifacts: [],
      exif_tree: null,
      extracted_doc_meta: { page_count: 3, author: "Student A" },
      error_code: null,
      created_at: "2026-12-08T02:00:00Z",
      completed_at: "2026-12-08T02:01:00Z",
    });

    vi.spyOn(apiClient, "listVersionAnalyses").mockResolvedValue({
      document_id: "doc-1",
      document_version_id: "ver-2",
      total: 2,
      items: [
        {
          id: "ana-2",
          file_id: null,
          document_id: "doc-1",
          document_version_id: "ver-2",
          workspace_id: "ws-1",
          campaign_id: "cmp-1",
          campaign_title: "Midterm Essay",
          ai_flag_threshold: 70,
          media_kind: "document",
          original_filename: "essay.pdf",
          run_no: 2,
          status: "done",
          progress: 100,
          algorithm_version: "2.0",
          model_used: "deepseek-chat",
          ai_probability: 42.5,
          confidence: 84.0,
          verdict_level: "medium",
          disclaimer: "Probabilistic estimate only.",
          signals: [],
          explanation: "Balanced local signals.",
          remediation: [],
          limitations: [],
          suspicious_spans: [],
          artifacts: [],
          exif_tree: null,
          extracted_doc_meta: { page_count: 3 },
          error_code: null,
          created_at: "2026-12-08T02:00:00Z",
          completed_at: "2026-12-08T02:01:00Z",
        },
        {
          id: "ana-1",
          file_id: null,
          document_id: "doc-1",
          document_version_id: "ver-2",
          workspace_id: "ws-1",
          campaign_id: "cmp-1",
          campaign_title: "Midterm Essay",
          ai_flag_threshold: 70,
          media_kind: "document",
          original_filename: "essay.pdf",
          run_no: 1,
          status: "done",
          progress: 100,
          algorithm_version: "2.0",
          model_used: "deepseek-chat",
          ai_probability: 75.0,
          confidence: 80.0,
          verdict_level: "high",
          disclaimer: "Probabilistic estimate only.",
          signals: [],
          explanation: "First run.",
          remediation: [],
          limitations: [],
          suspicious_spans: [],
          artifacts: [],
          exif_tree: null,
          extracted_doc_meta: {},
          error_code: null,
          created_at: "2026-12-08T01:00:00Z",
          completed_at: "2026-12-08T01:01:00Z",
        },
      ],
    });

    const rerunSpy = vi.spyOn(apiClient, "rerunVersionAnalysis").mockResolvedValueOnce({
      analysis_id: "ana-3",
      job_id: "job-3",
      run_no: 3,
      status: "queued",
      document_id: "doc-1",
      document_version_id: "ver-2",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ThemeProvider>
          <ToastProvider>
            <MemoryRouter initialEntries={["/analyses/ana-2"]}>
              <Routes>
                <Route path="/analyses/:analysisId" element={<AnalysisDetailPage />} />
              </Routes>
            </MemoryRouter>
          </ToastProvider>
        </ThemeProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("essay.pdf")).toBeInTheDocument());
    expect(screen.getByText(/Midterm Essay/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /#1/ })).toBeInTheDocument();

    await i18n.changeLanguage("en");
    await waitFor(() =>
      expect(screen.getByRole("button", { name: "Re-run AI Scan" })).toBeInTheDocument(),
    );

    await user.click(screen.getByRole("button", { name: "Re-run AI Scan" }));
    expect(rerunSpy).toHaveBeenCalledWith("doc-1", "ver-2", "en");
    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);

    await i18n.changeLanguage("vi");
  });
});
