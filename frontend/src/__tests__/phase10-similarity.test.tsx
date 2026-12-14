import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { SimilarityTab } from "../components/analysis/SimilarityTab";
import { VersionCompareTab } from "../components/analysis/VersionCompareTab";
import { CampaignWizardModal } from "../components/campaigns/CampaignWizardModal";
import { ToastProvider } from "../components/ToastProvider";
import { ReferenceLibraryTab } from "../components/workspaces/ReferenceLibraryTab";
import i18n from "../i18n";
import * as apiClient from "../lib/apiClient";
import * as permissions from "../lib/permissions";
import * as uploadClient from "../lib/uploadClient";
import type { SimilarityResultOut } from "../schemas/api";

async function expectNoA11yViolations(container: HTMLElement): Promise<void> {
  const results = await axe.run(container, {
    rules: {
      "color-contrast": { enabled: false },
    },
  });
  expect(results.violations).toEqual([]);
}

function makeSimData(overrides?: Partial<SimilarityResultOut>) {
  return {
    id: "sim-1",
    document_id: "doc-1",
    document_version_id: "ver-1",
    workspace_id: "ws-1",
    run_no: 1,
    status: "completed" as const,
    similarity_score: 42.5,
    effective_similarity_score: 42.5,
    matched_word_count: 85,
    total_word_count: 200,
    campaign_similarity_flag_threshold: 40,
    flagged_by_similarity: true,
    cross_workspace_included: true,
    exclude_quotes: true,
    exclude_references: true,
    author_visibility_restricted: false,
    self_version_count: 1,
    algorithm_version: "2.0",
    disclaimer: "Kết quả đối chiếu kỹ thuật, cần người kiểm duyệt xác minh trích dẫn hợp lệ.",
    limitations: ["Chỉ đo lường trùng khớp văn bản/ảnh, không tự kết luận đạo văn."],
    document_text_preview: "Đoạn mở đầu của bài nộp chứa kiến trúc xử lý song song và kiểm thử tự động.",
    runs: [
      {
        id: "sim-1",
        run_no: 1,
        status: "completed" as const,
        similarity_score: 42.5,
        effective_similarity_score: 42.5,
        created_at: "2026-12-08T08:00:00Z",
        completed_at: "2026-12-08T08:00:02Z",
      },
    ],
    matches: [
      {
        id: "m-ref-1",
        matched_source_type: "reference" as const,
        matched_source_id: "ref-1",
        matched_document_id: null,
        is_masked: false,
        match_type: "text_winnowing" as const,
        similarity_percent: 31.0,
        hamming_distance: null,
        matched_word_count: 62,
        display_label: "Giáo trình Kiểm thử 2025",
        shared_tags: ["CS101"],
        metadata_overlap: ["author"],
        same_campaign: false,
        matched_spans: [
          {
            source_start: 27,
            source_end: 65,
            target_start: 5,
            target_end: 43,
            snippet: "kiến trúc xử lý song song và kiểm thử",
            target_snippet: "kiến trúc xử lý song song và kiểm thử",
            word_count: 9,
          },
        ],
        accepted_citation: false,
        citation_note: null,
        reviewed_at: null,
      },
      {
        id: "m-cross-1",
        matched_source_type: "cross_workspace" as const,
        matched_source_id: null,
        matched_document_id: null,
        is_masked: true,
        match_type: "text_winnowing" as const,
        similarity_percent: 16.5,
        hamming_distance: null,
        matched_word_count: 33,
        display_label: "Nguồn nội bộ từ một workspace đối tác",
        shared_tags: [],
        metadata_overlap: [],
        same_campaign: false,
        matched_spans: [
          {
            source_start: 0,
            source_end: 26,
            target_start: null,
            target_end: null,
            snippet: "Đoạn mở đầu của bài nộp",
            target_snippet: null,
            word_count: 6,
          },
        ],
        accepted_citation: false,
        citation_note: null,
        reviewed_at: null,
      },
    ],
    error_code: null,
    started_at: "2026-12-08T08:00:00Z",
    completed_at: "2026-12-08T08:00:02Z",
    created_at: "2026-12-08T08:00:00Z",
    ...overrides,
  };
}

describe("Phase 10 Stitch S10 Similarity, Reference Library & Compare Delta", () => {
  beforeEach(async () => {
    vi.restoreAllMocks();
    await i18n.changeLanguage("vi");
  });

  it("Reviewer inspects matches, opens side-by-side viewer, filters, accepts citation, and switches vi<->en cleanly", async () => {
    const user = userEvent.setup();
    vi.spyOn(permissions, "useCan").mockReturnValue({
      can: () => true,
      isAdmin: false,
      memberships: [],
      activeWorkspaceId: "ws-1",
      setActiveWorkspaceId: vi.fn(),
      activeMembership: null,
    });
    vi.spyOn(apiClient, "getVersionSimilarity").mockResolvedValue(makeSimData());
    vi.spyOn(apiClient, "getSimilaritySourcePreview").mockResolvedValue({
      match_id: "m-ref-1",
      matched_source_type: "reference",
      title: "Giáo trình Kiểm thử 2025",
      source_label: "NXB ĐHQG",
      source_text: "Đoạn mở đầu của bài nộp chứa kiến trúc xử lý song song và kiểm thử tự động.",
      target_text: "Tài liệu gốc: kiến trúc xử lý song song và kiểm thử tiêu chuẩn.",
      matched_spans: [
        {
          source_start: 27,
          source_end: 65,
          target_start: 14,
          target_end: 52,
          snippet: "kiến trúc xử lý song song và kiểm thử",
          target_snippet: "kiến trúc xử lý song song và kiểm thử",
          word_count: 9,
        },
      ],
    });
    const citeSpy = vi.spyOn(apiClient, "updateCitationDecision").mockResolvedValue({
      match_id: "m-ref-1",
      similarity_result_id: "sim-1",
      accepted_citation: true,
      citation_note: null,
      effective_similarity_score: 16.5,
      reviewed_at: "2026-12-08T08:05:00Z",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <SimilarityTab documentId="doc-1" versionId="ver-1" workspaceId="ws-1" />
        </ToastProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("42.5%")).toBeInTheDocument());
    expect(screen.getByText("Trùng khớp ≠ đạo văn")).toBeInTheDocument();
    expect(screen.getByText("Giáo trình Kiểm thử 2025")).toBeInTheDocument();
    expect(screen.getByText("Nguồn nội bộ từ một workspace đối tác")).toBeInTheDocument();

    // Open side-by-side preview
    const previewBtns = screen.getAllByRole("button", { name: /Xem song song/i });
    const firstPreviewBtn = previewBtns[0];
    expect(firstPreviewBtn).toBeDefined();
    if (firstPreviewBtn) await user.click(firstPreviewBtn);
    await waitFor(() =>
      expect(screen.getByTestId("similarity-right-pane")).toHaveTextContent(/Tài liệu gốc:/i),
    );
    expect(screen.getByTestId("similarity-left-pane")).toBeInTheDocument();
    expect(screen.getByTestId("similarity-right-pane")).toBeInTheDocument();

    // Toggle sync scroll & close
    const syncCheckbox = screen.getByRole("checkbox", { name: /Đồng bộ cuộn/i });
    expect(syncCheckbox).toBeChecked();
    await user.click(syncCheckbox);
    expect(syncCheckbox).not.toBeChecked();

    // Accept citation button
    const acceptBtns = screen.getAllByRole("button", { name: /Chấp nhận trích dẫn hợp lệ/i });
    const firstAcceptBtn = acceptBtns[0];
    expect(firstAcceptBtn).toBeDefined();
    if (firstAcceptBtn) await user.click(firstAcceptBtn);
    await waitFor(() => expect(citeSpy).toHaveBeenCalledTimes(1));

    // Switch language to EN cleanly
    await i18n.changeLanguage("en");
    await waitFor(() => expect(screen.getByText("Overlap ≠ Plagiarism")).toBeInTheDocument());

    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);
  });

  it("Author sees masked privacy shield notice and campaign visibility restriction cleanly", async () => {
    const user = userEvent.setup();
    vi.spyOn(permissions, "useCan").mockReturnValue({
      can: (perm: string) => perm === "similarity:read" || perm === "similarity:rerun",
      isAdmin: false,
      memberships: [],
      activeWorkspaceId: "ws-1",
      setActiveWorkspaceId: vi.fn(),
      activeMembership: null,
    });
    vi.spyOn(apiClient, "getVersionSimilarity").mockResolvedValueOnce(
      makeSimData({
        matches: [
          {
            id: "m-sub-masked",
            matched_source_type: "submission",
            matched_source_id: null,
            matched_document_id: null,
            is_masked: true,
            match_type: "text_winnowing",
            similarity_percent: 25.0,
            hamming_distance: null,
            matched_word_count: 50,
            display_label: "Một bài nộp khác trong workspace",
            shared_tags: [],
            metadata_overlap: [],
            same_campaign: true,
            matched_spans: [
              {
                source_start: 0,
                source_end: 20,
                target_start: null,
                target_end: null,
                snippet: "Đoạn mở đầu của",
                target_snippet: null,
                word_count: 4,
              },
            ],
            accepted_citation: false,
            citation_note: null,
            reviewed_at: null,
          },
        ],
      }),
    );

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { rerender, container } = render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <SimilarityTab documentId="doc-1" versionId="ver-1" workspaceId="ws-1" />
        </ToastProvider>
      </QueryClientProvider>,
    );

    await waitFor(() =>
      expect(screen.getByText("Một bài nộp khác trong workspace")).toBeInTheDocument(),
    );
    await user.click(screen.getByRole("button", { name: /Xem song song/i }));
    expect(screen.getByText(/bị che để tuân thủ phân quyền Author/i)).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Chấp nhận trích dẫn hợp lệ/i })).toBeNull();
    expect(container.querySelector("[style]")).toBeNull();

    // Restricted author campaign policy
    vi.spyOn(apiClient, "getVersionSimilarity").mockResolvedValueOnce(
      makeSimData({
        author_visibility_restricted: true,
        similarity_score: null,
        effective_similarity_score: null,
        matches: [],
      }),
    );
    const qc2 = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    rerender(
      <QueryClientProvider client={qc2}>
        <ToastProvider>
          <SimilarityTab documentId="doc-1" versionId="ver-2" workspaceId="ws-1" />
        </ToastProvider>
      </QueryClientProvider>,
    );
    await waitFor(() =>
      expect(screen.getByText(/Độ chi tiết tương đồng được ẩn theo chính sách/i)).toBeInTheDocument(),
    );
  });

  it("ReferenceLibraryTab uploads, lists, searches & deletes references via confirmation modal without inline styles", async () => {
    const user = userEvent.setup();
    vi.spyOn(permissions, "useCan").mockReturnValue({
      can: () => true,
      isAdmin: false,
      memberships: [],
      activeWorkspaceId: "ws-1",
      setActiveWorkspaceId: vi.fn(),
      activeMembership: null,
    });
    vi.spyOn(apiClient, "listWorkspaceReferences").mockResolvedValue({
      items: [
        {
          id: "ref-1",
          workspace_id: "ws-1",
          title: "Kỷ yếu Hội nghị 2025",
          source_label: "IEEE",
          is_template_exclusion: false,
          original_filename: "proceedings.pdf",
          mime_type: "application/pdf",
          media_kind: "document",
          size_bytes: 2048,
          sha256: "a".repeat(64),
          word_count: 540,
          status: "indexed",
          error_code: null,
          uploaded_by: "u1",
          created_at: "2026-12-08T08:00:00Z",
        },
      ],
      total: 1,
      limit: 50,
      offset: 0,
    });
    const initSpy = vi.spyOn(apiClient, "initReferenceUpload").mockResolvedValue({
      reference_id: "ref-new",
      workspace_id: "ws-1",
      upload_url: "https://localhost/storage/ref-new",
      headers: { "Content-Type": "application/pdf" },
      expires_in: 300,
      status: "pending",
    });
    const putSpy = vi.spyOn(uploadClient, "putFileWithProgress").mockResolvedValue();
    const completeSpy = vi.spyOn(apiClient, "completeReferenceUpload").mockResolvedValue({
      id: "ref-new",
      workspace_id: "ws-1",
      title: "Mẫu tham chiếu mới",
      source_label: "ĐHQG",
      is_template_exclusion: false,
      original_filename: "sample.pdf",
      mime_type: "application/pdf",
      media_kind: "document",
      size_bytes: 120,
      sha256: null,
      word_count: null,
      status: "pending",
      error_code: null,
      uploaded_by: "u1",
      created_at: "2026-12-08T08:02:00Z",
    });
    const delSpy = vi.spyOn(apiClient, "deleteWorkspaceReference").mockResolvedValue();

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <ToastProvider>
          <ReferenceLibraryTab workspaceId="ws-1" />
        </ToastProvider>
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("Kỷ yếu Hội nghị 2025")).toBeInTheDocument());

    await user.type(screen.getByLabelText(/Tên tài liệu tham chiếu/i), "Mẫu tham chiếu mới");
    await user.type(screen.getByLabelText(/Nguồn \/ Tác giả/i), "ĐHQG");
    const fileInput = screen.getByLabelText(/Chọn tệp/i) as HTMLInputElement;
    const pdfFile = new File(["%PDF-1.4\n"], "sample.pdf", { type: "application/pdf" });
    await user.upload(fileInput, pdfFile);
    await user.click(screen.getByRole("button", { name: /Tải lên & Lập chỉ mục/i }));

    await waitFor(() => expect(initSpy).toHaveBeenCalledTimes(1));
    expect(putSpy).toHaveBeenCalledTimes(1);
    expect(completeSpy).toHaveBeenCalledWith("ws-1", "ref-new");

    await user.click(screen.getByRole("button", { name: /Xóa tài liệu mẫu/i }));
    const dialog = screen.getByRole("alertdialog");
    expect(dialog).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: /Xóa vĩnh viễn/i }));
    await waitFor(() => expect(delSpy).toHaveBeenCalledWith("ws-1", "ref-1"));

    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);
  });

  it("VersionCompareTab renders Similarity delta card when Phase 10 metrics exist", async () => {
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
          word_count: 200,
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
      similarity_v1: 38.0,
      similarity_v2: 14.5,
      delta_similarity: -23.5,
      suspicious_spans_v1: 2,
      suspicious_spans_v2: 0,
      delta_spans: -2,
      resolved_quotes: [],
      new_quotes: [],
      signals_diff: [],
      diff_lines: [],
      disclaimer: "Ước lượng xác suất.",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <QueryClientProvider client={qc}>
        <VersionCompareTab documentId="doc-1" workspaceId="ws-1" currentVersionId="ver-2" />
      </QueryClientProvider>,
    );

    await waitFor(() => expect(screen.getByText("-23.5%")).toBeInTheDocument());
    expect(screen.getByText("Tương đồng: 38.0% → 14.5%")).toBeInTheDocument();
    expect(container.querySelector("[style]")).toBeNull();
    await expectNoA11yViolations(container);
  });

  it("CampaignWizardModal submits Phase 10 similarity exclusion toggles cleanly", async () => {
    const user = userEvent.setup();
    const createSpy = vi.spyOn(apiClient, "createWorkspaceCampaign").mockResolvedValue({
      id: "cmp-1",
      workspace_id: "ws-1",
      title: "Đợt Kiểm tra Tương đồng",
      description: null,
      status: "open",
      color: "indigo",
      start_at: "2026-12-08T08:00:00Z",
      deadline: "2026-12-15T23:59:00Z",
      end_at: "2026-12-17T23:59:00Z",
      allow_late_submission: true,
      allowed_mime_types: ["application/pdf"],
      max_file_size_mb: 20,
      max_files_per_submission: 5,
      allow_resubmission: true,
      max_resubmissions: 3,
      auto_scan: true,
      ai_flag_threshold: 70,
      similarity_flag_threshold: 40,
      similarity_exclude_quotes: true,
      similarity_exclude_references: true,
      similarity_author_visible: false,
      require_ai_disclosure: false,
      blind_grading: false,
      appeal_window_days: 7,
      version: 1,
      etag: 'W/"campaign-cmp-1-v1"',
      created_by: "u1",
      created_at: "2026-12-08T08:00:00Z",
      updated_at: "2026-12-08T08:00:00Z",
    });

    const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
    const { container } = render(
      <MemoryRouter>
        <QueryClientProvider client={qc}>
          <ToastProvider>
            <CampaignWizardModal
              open
              workspaceId="ws-1"
              onClose={vi.fn()}
              onSaved={vi.fn()}
            />
          </ToastProvider>
        </QueryClientProvider>
      </MemoryRouter>,
    );

    await user.type(screen.getByLabelText(/Tiêu đề đợt thu nhận/i), "Đợt Kiểm tra Tương đồng");
    const nextBtn = screen.getByRole("button", { name: /Tiếp theo/i });
    await user.click(nextBtn);
    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));
    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));

    await user.click(screen.getByRole("checkbox", { name: /Loại trừ trích dẫn trong ngoặc kép/i }));
    await user.click(screen.getByRole("checkbox", { name: /Loại trừ mục Tài liệu tham khảo/i }));
    await user.click(screen.getByRole("checkbox", { name: /Cho phép Author xem tỷ lệ tương đồng/i }));

    await user.click(screen.getByRole("button", { name: /Xuất bản/i }));
    await waitFor(() => expect(createSpy).toHaveBeenCalledTimes(1));
    expect(createSpy.mock.calls[0]?.[1]).toMatchObject({
      similarity_exclude_quotes: true,
      similarity_exclude_references: true,
      similarity_author_visible: false,
    });
    expect(container.querySelector("[style]")).toBeNull();
  });
});
