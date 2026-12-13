/** Phase 12 frontend tests: PublicReportPage, VerifyReportPage, ShareLinkModal, ExportReportModal, DeveloperPage + axe-core + zero inline styles. */

import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import { MemoryRouter, Route, Routes } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import axe from "axe-core";
import { ExportReportModal } from "../components/sharing/ExportReportModal";
import { ShareLinkModal } from "../components/sharing/ShareLinkModal";
import { setActiveLocale } from "../i18n";
import { DeveloperPage } from "../pages/DeveloperPage";
import { PublicReportPage } from "../pages/PublicReportPage";
import { VerifyReportPage } from "../pages/VerifyReportPage";

vi.mock("../lib/apiClient", async (importOriginal) => {
  const actual = await importOriginal<typeof import("../lib/apiClient")>();
  return {
    ...actual,
    listWorkspaces: vi.fn().mockResolvedValue({
      items: [
        {
          id: "11111111-1111-1111-1111-111111111111",
          name: "Khoa CNTT",
          slug: "khoa-cntt",
          type: "class",
          owner_id: "22222222-2222-2222-2222-222222222222",
          my_role: "reviewer",
          is_owner: true,
          member_count: 5,
          created_at: "2026-12-01T00:00:00Z",
        },
      ],
    }),
  };
});

vi.mock("../lib/sharingApi", () => ({
  fetchPublicReport: vi.fn().mockResolvedValue({
    password_required: true,
    expires_at: "2026-12-17T00:00:00Z",
    remaining_views: 5,
    report: null,
  }),
  unlockPublicReport: vi.fn().mockResolvedValue({
    password_required: false,
    expires_at: "2026-12-17T00:00:00Z",
    remaining_views: 4,
    report: {
      document_ref: "DOC-ABCDEF12",
      title: "Báo cáo nghiên cứu AI",
      author_display: null,
      anonymized: true,
      submission_status: "flagged",
      ai_probability: 76.5,
      ai_confidence: 91,
      ai_verdict_level: "high",
      ai_explanation: "Phát hiện nhiều đoạn văn có cấu trúc đồng đều.",
      similarity_score: 14.2,
      similarity_included: true,
      signals: [{ code: "llm_perplexity_uniformity", label: "llm_perplexity_uniformity", severity: "high", score: 0.88 }],
      exported_at: "2026-12-10T00:00:00Z",
      disclaimer: "Ước lượng xác suất, không phải bằng chứng pháp lý.",
    },
  }),
  verifyPublicPdfCode: vi.fn().mockResolvedValue({
    valid: true,
    status: "valid",
    verify_code: "vrf_test123",
    document_ref_short: "DOC-ABCDEF12",
    exported_at: "2026-12-10T08:00:00Z",
    expires_at: "2026-12-17T08:00:00Z",
    ai_probability: 76.5,
    similarity_score: 14.2,
    pdf_sha256: "a".repeat(64),
  }),
  listShareLinks: vi.fn().mockResolvedValue({ items: [] }),
  createShareLink: vi.fn().mockResolvedValue({
    share_link: {
      id: "33333333-3333-3333-3333-333333333333",
      workspace_id: "11111111-1111-1111-1111-111111111111",
      document_id: "44444444-4444-4444-4444-444444444444",
      document_version_id: null,
      created_by: "22222222-2222-2222-2222-222222222222",
      has_password: false,
      anonymize_author: true,
      include_similarity: true,
      max_views: 10,
      view_count: 0,
      expires_at: "2026-12-17T00:00:00Z",
      revoked_at: null,
      created_at: "2026-12-10T00:00:00Z",
    },
    token: "sample-share-token-demo",
    share_url: "https://localhost/r/sample-share-token-demo",
  }),
  revokeShareLink: vi.fn().mockResolvedValue(undefined),
  requestPdfExport: vi.fn().mockResolvedValue({
    id: "55555555-5555-5555-5555-555555555555",
    workspace_id: "11111111-1111-1111-1111-111111111111",
    created_by: "22222222-2222-2222-2222-222222222222",
    job_id: "66666666-6666-6666-6666-666666666666",
    export_type: "pdf_report",
    resource_id: "44444444-4444-4444-4444-444444444444",
    status: "completed",
    filename: "report.pdf",
    size_bytes: 4096,
    sha256: "b".repeat(64),
    verify_code: "vrf_test123",
    verify_url: "https://localhost/verify/vrf_test123",
    error_code: null,
    expires_at: "2026-12-17T00:00:00Z",
    created_at: "2026-12-10T00:00:00Z",
  }),
  requestTabularExport: vi.fn(),
  getExportStatus: vi.fn(),
  getExportDownloadUrl: vi.fn().mockResolvedValue({
    export_id: "55555555-5555-5555-5555-555555555555",
    filename: "report.pdf",
    download_url: "https://localhost/storage/uploads/report.pdf",
    expires_at: "2026-12-10T08:05:00Z",
  }),
  listApiKeys: vi.fn().mockResolvedValue({
    items: [
      {
        id: "77777777-7777-7777-7777-777777777777",
        name: "LMS Sync",
        key_prefix: "ak_12345678",
        scopes: ["documents:read"],
        expires_at: null,
        last_used_at: null,
        revoked_at: null,
        created_at: "2026-12-10T00:00:00Z",
      },
    ],
  }),
  createApiKey: vi.fn().mockResolvedValue({
    api_key: {
      id: "88888888-8888-8888-8888-888888888888",
      name: "New Key",
      key_prefix: "ak_abcdef12",
      scopes: ["documents:read"],
      expires_at: null,
      last_used_at: null,
      revoked_at: null,
      created_at: "2026-12-10T00:00:00Z",
    },
    raw_key: "ak_abcdef12_secretvalue1234567890",
  }),
  revokeApiKey: vi.fn().mockResolvedValue(undefined),
  listWebhooks: vi.fn().mockResolvedValue({ items: [] }),
  createWebhook: vi.fn(),
  updateWebhook: vi.fn(),
  deleteWebhook: vi.fn(),
  testWebhook: vi.fn(),
  listWebhookDeliveries: vi.fn().mockResolvedValue({ items: [] }),
  replayWebhookDelivery: vi.fn(),
}));

function renderWithQuery(ui: React.ReactNode, initialEntries = ["/"]) {
  const qc = new QueryClient({ defaultOptions: { queries: { retry: false } } });
  return render(
    <QueryClientProvider client={qc}>
      <MemoryRouter initialEntries={initialEntries}>{ui}</MemoryRouter>
    </QueryClientProvider>,
  );
}

describe("Phase 12 Sharing, Export & Developer Portal", () => {
  beforeEach(async () => {
    await setActiveLocale("vi");
  });

  afterEach(() => {
    vi.clearAllMocks();
  });

  it("unlocks password-protected PublicReportPage and has zero inline styles or axe violations", async () => {
    const user = userEvent.setup();
    const { container } = renderWithQuery(
      <Routes>
        <Route path="/r/:token" element={<PublicReportPage />} />
      </Routes>,
      ["/r/testtoken12345678"],
    );

    const pwInput = await screen.findByLabelText("Mật khẩu");
    await user.type(pwInput, "ShareSecret!99");
    await user.click(screen.getByRole("button", { name: "Mở báo cáo" }));

    expect(await screen.findByText("Báo cáo nghiên cứu AI")).toBeInTheDocument();
    expect(screen.getByText("76.5%")).toBeInTheDocument();
    expect(screen.getByText("14.2%")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);

    const axeResults = await axe.run(container);
    expect(axeResults.violations).toHaveLength(0);
  });

  it("renders VerifyReportPage with valid HMAC & SHA-256 details and passes axe-core", async () => {
    const { container } = renderWithQuery(
      <Routes>
        <Route path="/verify/:code" element={<VerifyReportPage />} />
      </Routes>,
      ["/verify/vrf_test123"],
    );

    expect(await screen.findByText("Báo cáo PDF hợp lệ & nguyên vẹn")).toBeInTheDocument();
    expect(screen.getByText("DOC-ABCDEF12")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);

    const axeResults = await axe.run(container);
    expect(axeResults.violations).toHaveLength(0);
  });

  it("creates ShareLinkModal URL once and renders ExportReportModal PDF+QR flow", async () => {
    const user = userEvent.setup();
    const onClose = vi.fn();

    const { container } = renderWithQuery(
      <ShareLinkModal
        documentId="44444444-4444-4444-4444-444444444444"
        onClose={onClose}
      />,
    );
    await user.click(screen.getByRole("button", { name: "Tạo liên kết chia sẻ" }));
    expect(
      await screen.findByText("https://localhost/r/sample-share-token-demo"),
    ).toBeInTheDocument();
    expect(container.querySelectorAll("[style]").length).toBe(0);

    const exportView = renderWithQuery(
      <ExportReportModal
        mode="pdf"
        documentId="44444444-4444-4444-4444-444444444444"
        onClose={onClose}
      />,
    );
    await user.click(exportView.getByRole("button", { name: "Tạo PDF + QR" }));
    expect(await exportView.findByText("Báo cáo đã sẵn sàng tải xuống")).toBeInTheDocument();
    expect(exportView.container.querySelectorAll("[style]").length).toBe(0);
  });

  it("renders DeveloperPage API Keys, switches to Webhooks & Docs tabs, and passes axe-core", async () => {
    const user = userEvent.setup();
    const { container } = renderWithQuery(<DeveloperPage />);

    expect(await screen.findByText("LMS Sync")).toBeInTheDocument();
    await user.type(screen.getByLabelText("Tên gợi nhớ"), "New Key");
    await user.click(screen.getByRole("button", { name: "Tạo API Key" }));
    expect(
      await screen.findByText("ak_abcdef12_secretvalue1234567890"),
    ).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Webhooks Workspace" }));
    expect(await screen.findByLabelText("URL đích (HTTPS:443 công khai)")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Tài liệu tích hợp" }));
    expect(await screen.findByText("Tải OpenAPI 3.1 JSON")).toBeInTheDocument();

    expect(container.querySelectorAll("[style]").length).toBe(0);
    const axeResults = await axe.run(container);
    await waitFor(() => expect(axeResults.violations).toHaveLength(0));
  });
});
