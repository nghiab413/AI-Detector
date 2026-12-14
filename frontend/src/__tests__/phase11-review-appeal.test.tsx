import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { beforeEach, describe, expect, it, vi } from "vitest";
import { ImageHeatmapViewer } from "../components/ImageHeatmapViewer";
import { AnnotationNotesPanel } from "../components/review/AnnotationNotesPanel";
import { AuthorAppealModal } from "../components/review/AuthorAppealModal";
import { ReviewWorkspacePanel } from "../components/review/ReviewWorkspacePanel";
import { ToastProvider } from "../components/ToastProvider";
import i18n from "../i18n";
import * as apiClient from "../lib/apiClient";
import * as permissions from "../lib/permissions";
import * as reviewApi from "../lib/reviewApi";
import * as uploadClient from "../lib/uploadClient";
import * as useAuthMod from "../lib/useAuth";
import { ReviewQueuePage } from "../pages/ReviewQueuePage";
import type { UserPublic } from "../schemas/api";
import type {
  DocumentReviewSummaryOut,
  ReviewNoteOut,
  ReviewQueueResponse,
} from "../schemas/review";

async function expectNoA11yViolations(container: HTMLElement): Promise<void> {
  const results = await axe.run(container, {
    rules: {
      "color-contrast": { enabled: false },
    },
  });
  expect(results.violations).toEqual([]);
}

function renderWithProviders(ui: React.ReactElement, initialRoute = "/review-queue") {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ToastProvider>
        <MemoryRouter initialEntries={[initialRoute]}>{ui}</MemoryRouter>
      </ToastProvider>
    </QueryClientProvider>,
  );
}

function makeUser(overrides?: Partial<UserPublic>): UserPublic {
  return {
    id: "u-rev-1",
    email: "reviewer@example.com",
    role: "user",
    system_role: "user",
    display_name: "Reviewer One",
    timezone: "Asia/Ho_Chi_Minh",
    locale: "vi",
    week_start: "auto",
    email_verified_at: "2026-12-01T00:00:00Z",
    created_at: "2026-12-01T00:00:00Z",
    memberships: [
      {
        workspace_id: "ws-1",
        workspace_name: "Khoa CNTT",
        workspace_slug: "khoa-cntt",
        role: "reviewer",
        is_owner: true,
      },
    ],
    ...overrides,
  };
}

function makeQueueResponse(): ReviewQueueResponse {
  return {
    counts: {
      flagged: 1,
      appealed: 1,
      pending_review: 2,
      approved: 3,
      rejected: 1,
      total: 8,
    },
    total: 2,
    limit: 20,
    offset: 0,
    items: [
      {
        document_id: "doc-1",
        workspace_id: "ws-1",
        campaign_id: "camp-1",
        campaign_title: "Giữa kỳ CNPM",
        title: "Báo cáo thiết kế hệ thống",
        owner_id: "u-author-1",
        owner_name: "Nguyễn Văn A",
        blind_grading_active: false,
        current_version_id: "ver-1",
        media_kind: "document",
        submission_status: "flagged",
        is_final: false,
        is_late: true,
        has_cross_author_duplicate: false,
        ai_probability: 84.5,
        similarity_score: 38.2,
        assigned_reviewer_id: "u-rev-1",
        assigned_reviewer_name: "Reviewer One",
        review_lock: {
          document_id: "doc-1",
          locked_by: "u-rev-1",
          locked_by_name: "Reviewer One",
          locked_until: "2026-12-08T15:00:00Z",
          is_locked_by_me: true,
          is_active: true,
        },
        open_appeal_id: null,
        notes_count: 2,
        created_at: "2026-12-08T08:00:00Z",
        updated_at: "2026-12-08T09:00:00Z",
      },
      {
        document_id: "doc-2",
        workspace_id: "ws-1",
        campaign_id: "camp-1",
        campaign_title: "Giữa kỳ CNPM",
        title: "Bài tiểu luận sạch",
        owner_id: "u-author-2",
        owner_name: "Trần Thị B",
        blind_grading_active: false,
        current_version_id: "ver-2",
        media_kind: "document",
        submission_status: "pending_review",
        is_final: false,
        is_late: false,
        has_cross_author_duplicate: false,
        ai_probability: 11.0,
        similarity_score: 4.5,
        assigned_reviewer_id: null,
        assigned_reviewer_name: null,
        review_lock: {
          document_id: "doc-2",
          is_locked_by_me: false,
          is_active: false,
        },
        open_appeal_id: null,
        notes_count: 0,
        created_at: "2026-12-08T08:30:00Z",
        updated_at: "2026-12-08T09:10:00Z",
      },
    ],
  };
}

function makeSummary(overrides?: Partial<DocumentReviewSummaryOut>): DocumentReviewSummaryOut {
  return {
    document_id: "doc-1",
    workspace_id: "ws-1",
    campaign_id: "camp-1",
    title: "Báo cáo thiết kế hệ thống",
    submission_status: "flagged",
    is_final: false,
    is_late: false,
    assigned_reviewer_id: "u-rev-1",
    assigned_reviewer_name: "Reviewer One",
    review_lock: {
      document_id: "doc-1",
      is_active: false,
      is_locked_by_me: false,
    },
    can_appeal: false,
    appeal_disabled_reason: null,
    appeal_deadline: null,
    appeal_window_days: 7,
    reviews: [],
    appeals: [],
    ...overrides,
  };
}

const SAMPLE_NOTES: ReviewNoteOut[] = [
  {
    id: "n-1",
    document_id: "doc-1",
    document_version_id: "ver-1",
    workspace_id: "ws-1",
    author_id: "u-rev-1",
    author_name: "Reviewer One",
    author_role: "reviewer",
    visibility: "internal",
    anchor_type: "general",
    anchor_json: null,
    body: "Ghi chú nội bộ chỉ kiểm duyệt viên thấy.",
    is_edited: false,
    edited_at: null,
    deleted_at: null,
    created_at: "2026-12-08T09:00:00Z",
    revisions: [],
  },
  {
    id: "n-2",
    document_id: "doc-1",
    document_version_id: "ver-1",
    workspace_id: "ws-1",
    author_id: "u-rev-1",
    author_name: "Reviewer One",
    author_role: "reviewer",
    visibility: "author_visible",
    anchor_type: "image_bbox",
    anchor_json: { x: 0.1, y: 0.2, w: 0.35, h: 0.3 },
    body: '<script>alert("xss")</script> Vui lòng giải trình vùng ảnh này.',
    is_edited: true,
    edited_at: "2026-12-08T09:05:00Z",
    deleted_at: null,
    created_at: "2026-12-08T09:02:00Z",
    revisions: [
      {
        id: "rev-1",
        note_id: "n-2",
        actor_id: "u-rev-1",
        actor_name: "Reviewer One",
        action: "edited",
        previous_body: "Bản gốc trước khi sửa",
        new_body: '<script>alert("xss")</script> Vui lòng giải trình vùng ảnh này.',
        created_at: "2026-12-08T09:05:00Z",
      },
    ],
  },
];

describe("Phase 11 Stitch S11 Review Queue, Annotations & Appeals", () => {
  beforeEach(async () => {
    vi.restoreAllMocks();
    await i18n.changeLanguage("vi");
    vi.spyOn(useAuthMod, "useAuth").mockReturnValue({
      user: makeUser(),
      accessToken: "fake-token",
      csrfToken: "fake-csrf",
      isAuthenticated: true,
      initialized: true,
    });
    vi.spyOn(permissions, "useCan").mockReturnValue({
      can: () => true,
      isAdmin: false,
      memberships: makeUser().memberships,
      activeWorkspaceId: "ws-1",
      activeMembership: makeUser().memberships[0] ?? null,
      setActiveWorkspaceId: vi.fn(),
    });
    vi.spyOn(apiClient, "listWorkspaceCampaigns").mockResolvedValue({
      items: [],
      total: 0,
      limit: 100,
      offset: 0,
    });
    vi.spyOn(apiClient, "listWorkspaceMembers").mockResolvedValue({
      items: [
        {
          user_id: "u-rev-1",
          email: "reviewer@example.com",
          display_name: "Reviewer One",
          avatar_url: null,
          role: "reviewer",
          is_owner: true,
          joined_at: "2026-12-01T00:00:00Z",
        },
      ],
      total: 1,
      limit: 100,
      offset: 0,
    });
  });

  it("renders ReviewQueuePage with dual isolated AI & Similarity axes, bulk modal, zero inline style & zero axe violations", async () => {
    vi.spyOn(reviewApi, "listReviewQueue").mockResolvedValue(makeQueueResponse());
    const bulkSpy = vi.spyOn(reviewApi, "bulkReviewQueueAction").mockResolvedValue({
      action: "approve_unflagged",
      succeeded_ids: ["doc-2"],
      skipped: [{ document_id: "doc-1", reason_code: "NOT_PENDING_REVIEW" }],
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders(<ReviewQueuePage />);

    expect(await screen.findByText("Báo cáo thiết kế hệ thống")).toBeInTheDocument();
    expect(screen.getByText("84.5%")).toBeInTheDocument();
    expect(screen.getByText("38.2%")).toBeInTheDocument();
    expect(screen.queryByText(/chỉnh sửa/i)).not.toBeInTheDocument();
    expect(container.querySelectorAll("[style]")).toHaveLength(0);

    // Select both rows and execute safe bulk approve via confirmation modal
    await user.click(screen.getByLabelText("Chọn tất cả bài nộp trên trang"));
    await user.click(screen.getByRole("button", { name: "Duyệt nhanh bài chưa gắn cờ" }));
    expect(screen.getByRole("dialog")).toBeInTheDocument();
    await user.click(screen.getByRole("button", { name: "Xác nhận thực hiện" }));

    await waitFor(() => {
      expect(bulkSpy).toHaveBeenCalledWith(
        "ws-1",
        expect.objectContaining({
          action: "approve_unflagged",
          document_ids: ["doc-1", "doc-2"],
        }),
      );
    });

    await expectNoA11yViolations(container);
  });

  it("renders ReviewWorkspacePanel for reviewer + system admin override, and triggers decision & appeal resolution", async () => {
    vi.spyOn(useAuthMod, "useAuth").mockReturnValue({
      user: makeUser({ system_role: "admin" }),
      accessToken: "fake-token",
      csrfToken: "fake-csrf",
      isAuthenticated: true,
      initialized: true,
    });
    vi.spyOn(reviewApi, "getDocumentReviewSummary").mockResolvedValue(
      makeSummary({
        submission_status: "appealed",
        appeals: [
          {
            id: "ap-1",
            document_id: "doc-1",
            workspace_id: "ws-1",
            review_id: "r-1",
            author_id: "u-author-1",
            author_name: "Nguyễn Văn A",
            reason: "Tôi đã đính kèm bản nháp gốc để chứng minh tự viết.",
            status: "open",
            created_at: "2026-12-08T10:00:00Z",
            attachments: [
              {
                id: "att-1",
                appeal_id: "ap-1",
                original_filename: "proof.png",
                mime_type: "image/png",
                size_bytes: 2048,
                upload_status: "validated",
                created_at: "2026-12-08T10:01:00Z",
              },
            ],
          },
        ],
      }),
    );
    vi.spyOn(reviewApi, "listDocumentNotes").mockResolvedValue({ items: SAMPLE_NOTES, total: 2 });
    vi.spyOn(reviewApi, "listReviewTemplates").mockResolvedValue({ items: [] });
    const resolveSpy = vi.spyOn(reviewApi, "resolveAppeal").mockResolvedValue({
      id: "ap-1",
      document_id: "doc-1",
      workspace_id: "ws-1",
      review_id: "r-1",
      author_id: "u-author-1",
      reason: "Tôi đã đính kèm bản nháp gốc để chứng minh tự viết.",
      status: "overturned",
      resolution_note: "Minh chứng hợp lệ, chấp nhận bài nộp.",
      resolved_at: "2026-12-08T11:00:00Z",
      created_at: "2026-12-08T10:00:00Z",
      attachments: [],
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders(
      <ReviewWorkspacePanel documentId="doc-1" workspaceId="ws-1" mediaKind="image" />,
    );

    expect(await screen.findByText("Xử lý yêu cầu khiếu nại đang mở")).toBeInTheDocument();
    expect(screen.getByText("Ghi đè trạng thái quản trị (System Admin)")).toBeInTheDocument();

    await user.type(
      screen.getByLabelText("Kết luận cuối cùng (tối thiểu 10 ký tự)"),
      "Minh chứng hợp lệ, chấp nhận bài nộp.",
    );
    await user.click(screen.getByRole("button", { name: "Chốt kết quả khiếu nại" }));

    await waitFor(() => {
      expect(resolveSpy).toHaveBeenCalledWith("ap-1", {
        decision: "overturned",
        resolution_note: "Minh chứng hợp lệ, chấp nhận bài nộp.",
      });
    });

    expect(container.querySelectorAll("[style]")).toHaveLength(0);
    await expectNoA11yViolations(container);
  });

  it("renders AnnotationNotesPanel with safe XSS text escaping, revision history toggle & SVG bbox overlay without inline styles", async () => {
    vi.spyOn(reviewApi, "listDocumentNotes").mockResolvedValue({ items: SAMPLE_NOTES, total: 2 });
    vi.spyOn(reviewApi, "listReviewTemplates").mockResolvedValue({
      items: [
        {
          id: "tpl-1",
          workspace_id: "ws-1",
          title: "Yêu cầu trích dẫn",
          body: "Vui lòng bổ sung nguồn trích dẫn đầy đủ.",
          default_visibility: "author_visible",
          is_builtin: true,
        },
      ],
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders(
      <div>
        <ImageHeatmapViewer
          originalImageUrl="https://localhost/storage/uploads/sample.png"
          artifacts={[]}
          annotations={SAMPLE_NOTES}
          onDrawBbox={vi.fn()}
        />
        <AnnotationNotesPanel
          documentId="doc-1"
          workspaceId="ws-1"
          mediaKind="image"
          isReviewer={true}
          isWorkspaceOwner={true}
        />
      </div>,
    );

    expect(
      await screen.findByText('<script>alert("xss")</script> Vui lòng giải trình vùng ảnh này.'),
    ).toBeInTheDocument();
    expect(container.querySelectorAll("script")).toHaveLength(0);
    expect(container.querySelectorAll("svg rect").length).toBeGreaterThanOrEqual(1);
    expect(container.querySelectorAll("[style]")).toHaveLength(0);

    // Expand revision history
    await user.click(screen.getByRole("button", { name: "Lịch sử (1)" }));
    expect(screen.getByText("Bản gốc trước khi sửa")).toBeInTheDocument();

    await expectNoA11yViolations(container);
  });

  it("submits author appeal with presigned evidence upload and works in English locale", async () => {
    await i18n.changeLanguage("en");
    const createAppealSpy = vi.spyOn(reviewApi, "createDocumentAppeal").mockResolvedValue({
      id: "ap-new",
      document_id: "doc-1",
      workspace_id: "ws-1",
      review_id: "r-1",
      author_id: "u-author-1",
      reason: "I wrote the full draft myself and attached original timestamped screenshots.",
      status: "open",
      created_at: "2026-12-08T10:00:00Z",
      attachments: [],
    });
    const presignSpy = vi.spyOn(reviewApi, "presignAppealAttachment").mockResolvedValue({
      attachment: {
        id: "att-new",
        appeal_id: "ap-new",
        original_filename: "draft.png",
        mime_type: "image/png",
        size_bytes: 128,
        upload_status: "pending",
        created_at: "2026-12-08T10:00:01Z",
      },
      upload_url: "https://localhost/storage/uploads/workspaces/ws-1/appeals/ap-new/att-new",
      method: "PUT",
      headers: { "Content-Type": "image/png" },
      expires_at: "2026-12-08T10:05:00Z",
    });
    const putSpy = vi.spyOn(uploadClient, "putFileWithProgress").mockResolvedValue(undefined);
    const completeSpy = vi.spyOn(reviewApi, "completeAppealAttachment").mockResolvedValue({
      id: "att-new",
      appeal_id: "ap-new",
      original_filename: "draft.png",
      mime_type: "image/png",
      size_bytes: 128,
      upload_status: "pending",
      created_at: "2026-12-08T10:00:01Z",
    });

    const user = userEvent.setup();
    const onSubmitted = vi.fn();
    const onClose = vi.fn();
    const { container } = renderWithProviders(
      <AuthorAppealModal
        documentId="doc-1"
        open={true}
        onClose={onClose}
        onSubmitted={onSubmitted}
      />,
    );

    expect(screen.getByText("Submit Appeal Against Review Decision")).toBeInTheDocument();
    await user.type(
      screen.getByLabelText("Appeal statement"),
      "I wrote the full draft myself and attached original timestamped screenshots.",
    );

    const pngFile = new File([new Uint8Array(128)], "draft.png", { type: "image/png" });
    const fileInput = container.querySelector('input[type="file"]') as HTMLInputElement;
    await user.upload(fileInput, pngFile);

    await user.click(screen.getByRole("button", { name: "Submit appeal" }));

    await waitFor(() => {
      expect(createAppealSpy).toHaveBeenCalledTimes(1);
      expect(presignSpy).toHaveBeenCalledTimes(1);
      expect(putSpy).toHaveBeenCalledTimes(1);
      expect(completeSpy).toHaveBeenCalledWith("ap-new", "att-new");
      expect(onSubmitted).toHaveBeenCalledTimes(1);
    });

    await expectNoA11yViolations(container);
  });
});
