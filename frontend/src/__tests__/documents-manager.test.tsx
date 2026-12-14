import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { fireEvent, render, screen, waitFor, within } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { ToastProvider } from "../components/ToastProvider";
import i18n from "../i18n";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { setActiveWorkspaceId } from "../lib/permissions";
import { ThemeProvider } from "../lib/theme";
import type {
  CampaignOut,
  DocumentOut,
  DocumentVersionOut,
  FolderOut,
  TagOut,
  UserPublic,
  WorkspaceRole,
  WorkspaceSummary,
} from "../schemas/api";

const REVIEWER_ID = "11111111-1111-4111-8111-111111111111";
const AUTHOR_ID = "33333333-3333-4333-8333-333333333333";
const MEMBER_ID = "44444444-4444-4444-8444-444444444444";
const WS_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const CAMP_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";
const FOLDER_ID = "ffffffff-ffff-4fff-8fff-ffffffffffff";
const TAG_ID = "77777777-7777-4777-8777-777777777777";
const DOC1_ID = "dddddddd-dddd-4ddd-8ddd-111111111111";
const DOC2_ID = "dddddddd-dddd-4ddd-8ddd-222222222222";

function makeWorkspace(role: WorkspaceRole = "reviewer"): WorkspaceSummary {
  return {
    id: WS_ID,
    name: "Khoa CNTT K68",
    slug: "khoa-cntt-k68",
    workspace_type: "department",
    description: "Quản lý tài liệu Phase 7",
    timezone: "Asia/Ho_Chi_Minh",
    cover_url: null,
    allow_cross_workspace_matching: false,
    default_ai_flag_threshold: 70,
    default_similarity_flag_threshold: 40,
    retention_days: 30,
    my_role: role,
    my_is_owner: role === "reviewer",
    member_count: 4,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  };
}

function makeUser(role: WorkspaceRole = "reviewer"): UserPublic {
  const uid = role === "reviewer" ? REVIEWER_ID : role === "author" ? AUTHOR_ID : MEMBER_ID;
  return {
    id: uid,
    email: `${role}@example.com`,
    role: "user",
    system_role: "user",
    display_name: role === "reviewer" ? "Giảng viên Kiểm duyệt" : "Sinh viên Author",
    timezone: "Asia/Ho_Chi_Minh",
    locale: "vi",
    week_start: "auto",
    email_verified_at: "2026-12-01T00:00:00Z",
    memberships: [
      {
        workspace_id: WS_ID,
        workspace_name: "Khoa CNTT K68",
        workspace_slug: "khoa-cntt-k68",
        role,
        is_owner: role === "reviewer",
      },
    ],
    created_at: "2026-12-01T00:00:00Z",
  };
}

function makeVersion(docId: string, no = 1, sha = "a".repeat(64)): DocumentVersionOut {
  return {
    id: `${docId.slice(0, 34)}${String(no).padStart(2, "0")}`,
    document_id: docId,
    version_no: no,
    original_filename: `BaoCao_v${no}.pdf`,
    mime_type: "application/pdf",
    media_kind: "document",
    size_bytes: 120_000,
    sha256: sha,
    word_count: 1450,
    image_phash: null,
    image_dhash: null,
    upload_status: "validated",
    validation_error: null,
    created_by: AUTHOR_ID,
    created_at: "2026-12-02T10:00:00Z",
  };
}

function makeDoc(overrides: Partial<DocumentOut> = {}): DocumentOut {
  const id = overrides.id ?? DOC1_ID;
  const ver = makeVersion(id, 1);
  return {
    id,
    workspace_id: WS_ID,
    campaign_id: CAMP_ID,
    folder_id: null,
    owner_id: AUTHOR_ID,
    owner_name: "Nguyễn Minh Anh",
    title: "LuanVan_TotNghiep_2026.pdf",
    current_version_id: ver.id,
    current_version: ver,
    submission_status: "pending_review",
    is_final: false,
    is_late: false,
    has_cross_author_duplicate: null,
    tags: [],
    deleted_at: null,
    purge_after: null,
    created_at: "2026-12-02T10:00:00Z",
    updated_at: "2026-12-02T10:00:00Z",
    ...overrides,
  };
}

function makeFolder(): FolderOut {
  return {
    id: FOLDER_ID,
    workspace_id: WS_ID,
    parent_id: null,
    name: "Đề tài NLP",
    depth: 0,
    created_by: REVIEWER_ID,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  };
}

function makeTag(): TagOut {
  return {
    id: TAG_ID,
    workspace_id: WS_ID,
    name: "Cần chú ý",
    color: "amber",
    created_by: REVIEWER_ID,
    created_at: "2026-12-01T00:00:00Z",
  };
}

function makeCampaign(): CampaignOut {
  return {
    id: CAMP_ID,
    workspace_id: WS_ID,
    title: "Tiểu luận NLP 2026",
    description: null,
    status: "open",
    start_at: "2026-12-01T00:00:00Z",
    deadline: "2026-12-20T00:00:00Z",
    end_at: "2026-12-22T00:00:00Z",
    allow_late_submission: true,
    allowed_mime_types: ["application/pdf", "image/jpeg", "image/png"],
    max_file_size_mb: 20,
    max_files_per_submission: 5,
    allow_resubmission: true,
    max_resubmissions: 3,
    auto_scan: true,
    ai_flag_threshold: 70,
    similarity_flag_threshold: 40,
    similarity_exclude_quotes: false,
    similarity_exclude_references: false,
    similarity_author_visible: true,
    require_ai_disclosure: false,
    blind_grading: false,
    appeal_window_days: 7,
    color: "indigo",
    version: 1,
    etag: `W/"campaign-${CAMP_ID}-v1"`,
    created_by: REVIEWER_ID,
    created_at: "2026-12-01T00:00:00Z",
    updated_at: "2026-12-01T00:00:00Z",
  };
}

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function renderDocsRoute(initialPath = "/documents"): ReturnType<typeof render> {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <AppRoutes />
          </MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

describe("Phase 7 Document Library UI, Multi-Upload, Versions, Trash, Hotkeys & A11y", () => {
  beforeAll(async () => {
    await import("../pages/DocumentsPage");
  });

  beforeEach(async () => {
    resetAuthStoreForTests();
    setActiveWorkspaceId(WS_ID);
    await i18n.changeLanguage("vi");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("renders Stitch S06 docs, switches view & URL filters, and passes axe + zero [style]", async () => {
    const reviewer = makeUser("reviewer");
    setAuthSession({
      access_token: "tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf",
      user: reviewer,
    });

    const recordedQueries: string[] = [];
    const doc1 = makeDoc({
      id: DOC1_ID,
      title: "BaoCao_AI_Reviewer.pdf",
      has_cross_author_duplicate: true,
      tags: [makeTag()],
    });
    const doc2 = makeDoc({
      id: DOC2_ID,
      title: "HinhAnh_DuAn.jpg",
      submission_status: "approved",
      is_final: true,
      current_version: {
        ...makeVersion(DOC2_ID, 1),
        media_kind: "image",
        mime_type: "image/jpeg",
        image_phash: "0123456789abcdef",
      },
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/workspaces")) return jsonResponse({ items: [makeWorkspace("reviewer")] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/folders`)) return jsonResponse({ items: [makeFolder()] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/tags`)) return jsonResponse({ items: [makeTag()] });
      if (url.includes(`/api/v1/workspaces/${WS_ID}/campaigns`)) {
        return jsonResponse({ items: [makeCampaign()], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/trash`)) {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0, retention_days: 30 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/documents`)) {
        recordedQueries.push(url);
        return jsonResponse({ items: [doc1, doc2], total: 2, limit: 20, offset: 0 });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    const { container } = renderDocsRoute("/documents?media_kind=document");

    await waitFor(
      () => {
        expect(screen.getByText("BaoCao_AI_Reviewer.pdf")).toBeInTheDocument();
      },
      { timeout: 6000 },
    );

    // URL query param hydrated API query
    expect(recordedQueries.some((u) => u.includes("media_kind=document"))).toBe(true);

    // Reviewer sees cross-author duplicate badge & checkbox filter
    expect(screen.getByText("Trùng tệp với tác giả khác")).toBeInTheDocument();
    expect(screen.getByText("Chỉ trùng SHA-256 khác tác giả")).toBeInTheDocument();

    // Switch to List View
    await user.click(screen.getByRole("button", { name: "Chế độ Danh sách" }));
    expect(screen.getByRole("table")).toBeInTheDocument();

    // Strict zero inline [style] & WCAG AA via axe
    expect(container.querySelectorAll("[style]")).toHaveLength(0);
    const results = await axe.run(container);
    expect(results.violations).toHaveLength(0);

    // Language switch vi <-> en updates UI headings symmetrically
    await i18n.changeLanguage("en");
    expect(await screen.findByRole("heading", { name: "Document Library" })).toBeInTheDocument();
  });

  it("hides cross-author duplicate badge & upload controls for unauthorized roles", async () => {
    const member = makeUser("member");
    setAuthSession({
      access_token: "tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf",
      user: member,
    });

    const hiddenDupDoc = makeDoc({
      id: DOC1_ID,
      title: "BaiNop_ThanhVien.pdf",
      has_cross_author_duplicate: null,
    });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.endsWith("/api/v1/workspaces")) return jsonResponse({ items: [makeWorkspace("member")] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/folders`)) return jsonResponse({ items: [] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/tags`)) return jsonResponse({ items: [] });
      if (url.includes(`/api/v1/workspaces/${WS_ID}/campaigns`)) {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/trash`)) {
        return jsonResponse({ items: [], total: 0, limit: 100, offset: 0, retention_days: 30 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/documents`)) {
        return jsonResponse({ items: [hiddenDupDoc], total: 1, limit: 20, offset: 0 });
      }
      return jsonResponse({}, 404);
    });

    renderDocsRoute("/documents");

    await waitFor(
      () => {
        expect(screen.getByText("BaiNop_ThanhVien.pdf")).toBeInTheDocument();
      },
      { timeout: 6000 },
    );

    expect(screen.queryByRole("button", { name: "Tải lên" })).not.toBeInTheDocument();
    expect(screen.queryByText("Chỉ trùng SHA-256 khác tác giả")).not.toBeInTheDocument();
    expect(screen.queryByText("Trùng tệp với tác giả khác")).not.toBeInTheDocument();
  });

  it("handles upload queue validation, Trash -> Undo -> Restore -> Purge confirm, and HotkeyManager safety", async () => {
    const author = makeUser("author");
    setAuthSession({
      access_token: "tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf",
      user: author,
    });

    let docsState: DocumentOut[] = [
      makeDoc({ id: DOC1_ID, title: "TaiLieu_Mot.pdf", owner_id: AUTHOR_ID }),
      makeDoc({ id: DOC2_ID, title: "TaiLieu_Hai.pdf", owner_id: AUTHOR_ID }),
    ];
    let trashState: DocumentOut[] = [];
    const actionsLog: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();

      if (url.endsWith("/api/v1/workspaces")) return jsonResponse({ items: [makeWorkspace("author")] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/folders`)) return jsonResponse({ items: [makeFolder()] });
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/tags`)) return jsonResponse({ items: [] });
      if (url.includes(`/api/v1/workspaces/${WS_ID}/campaigns`)) {
        return jsonResponse({ items: [makeCampaign()], total: 1, limit: 100, offset: 0 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/trash`) && method === "GET") {
        return jsonResponse({
          items: trashState,
          total: trashState.length,
          limit: 100,
          offset: 0,
          retention_days: 30,
        });
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/documents/clipboard`) && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { action: string; document_ids: string[] };
        actionsLog.push(`clipboard:${body.action}:${body.document_ids.length}`);
        return jsonResponse({
          action: body.action,
          affected_count: body.document_ids.length,
          items: [],
          snapshots: [],
        });
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/documents/${DOC1_ID}`) && method === "DELETE") {
        actionsLog.push("trash:doc1");
        const removed = docsState.find((d) => d.id === DOC1_ID);
        docsState = docsState.filter((d) => d.id !== DOC1_ID);
        if (removed) {
          const trashed = {
            ...removed,
            deleted_at: new Date().toISOString(),
            purge_after: new Date(Date.now() + 20 * 86_400_000).toISOString(),
          };
          trashState = [trashed];
          return jsonResponse(trashed);
        }
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/trash/${DOC1_ID}/restore`) && method === "POST") {
        actionsLog.push("restore:doc1");
        const item = trashState[0];
        trashState = [];
        if (item) {
          const restored = { ...item, deleted_at: null, purge_after: null };
          docsState = [restored, ...docsState];
          return jsonResponse(restored);
        }
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/trash/${DOC1_ID}/purge`) && method === "DELETE") {
        actionsLog.push("purge:doc1");
        trashState = [];
        return new Response(null, { status: 204 });
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/documents/${DOC1_ID}/versions`) && method === "GET") {
        return jsonResponse({ items: [makeVersion(DOC1_ID, 1)] });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/documents`) && method === "GET") {
        return jsonResponse({ items: docsState, total: docsState.length, limit: 20, offset: 0 });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    renderDocsRoute("/documents");

    await waitFor(
      () => {
        expect(screen.getByText("TaiLieu_Mot.pdf")).toBeInTheDocument();
      },
      { timeout: 6000 },
    );

    // Hotkey safety: typing Delete inside search input must NOT trigger trash shortcut!
    const searchInput = screen.getByRole("searchbox", { name: "Tìm kiếm tài liệu" });
    searchInput.focus();
    fireEvent.keyDown(searchInput, { key: "Delete" });
    expect(actionsLog).not.toContain("trash:doc1");

    // Ctrl+A outside input selects all 2 docs; Ctrl+C copies; clicking folder + Paste invokes clipboard
    (document.activeElement as HTMLElement | null)?.blur?.();
    fireEvent.keyDown(window, { key: "a", ctrlKey: true });
    expect(screen.getByText("Đã chọn 2 mục")).toBeInTheDocument();

    fireEvent.keyDown(window, { key: "c", ctrlKey: true });
    await user.click(screen.getByRole("button", { name: "Dán vào thư mục hiện tại" }));
    expect(actionsLog).toContain("clipboard:copy:2");

    // ? opens Shortcuts help modal cleanly, Esc closes it
    fireEvent.keyDown(window, { key: "?" });
    expect(screen.getByRole("dialog", { name: "Phím tắt quản lý tài liệu (?)" })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });
    expect(screen.queryByRole("dialog", { name: "Phím tắt quản lý tài liệu (?)" })).not.toBeInTheDocument();

    // Open upload modal and add invalid .exe + valid .pdf -> invalid blocked inline, valid queued
    await user.click(screen.getByRole("button", { name: "Tải lên" }));
    const fileInput = screen.getByLabelText("Chọn tệp");
    const badFile = new File(["MZ"], "malware.exe", { type: "application/x-msdownload" });
    const goodFile = new File(["%PDF-1.4 ".padEnd(300, "x")], "BaiNop.pdf", {
      type: "application/pdf",
    });
    await user.upload(fileInput, [badFile, goodFile]);
    expect(screen.getByText("malware.exe")).toBeInTheDocument();
    expect(screen.getByText("BaiNop.pdf")).toBeInTheDocument();
    expect(screen.getByText("Sẵn sàng")).toBeInTheDocument();
    const uploadDialog = screen.getByRole("dialog", { name: "Tải lên nhiều tài liệu" });
    const closeBtns = within(uploadDialog).getAllByRole("button", { name: "Đóng" });
    const footerCloseBtn = closeBtns[closeBtns.length - 1];
    if (footerCloseBtn) {
      await user.click(footerCloseBtn);
    }

    // Open Versions drawer via context menu -> verify SHA-256 copy & upload new version button
    await user.click(screen.getByRole("button", { name: /Thao tác tài liệu: TaiLieu_Mot\.pdf/ }));
    const menu = screen.getByRole("menu");
    await user.click(within(menu).getByRole("menuitem", { name: "Phiên bản" }));
    expect(await screen.findByText(/SHA-256: aaaa/)).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Nộp phiên bản mới \(v2\)/ })).toBeInTheDocument();
    fireEvent.keyDown(window, { key: "Escape" });

    // Trash doc 1 via Context Menu -> Undo -> Re-trash -> Trash Panel -> Purge confirm dialog
    await user.click(screen.getByRole("button", { name: /Thao tác tài liệu: TaiLieu_Mot\.pdf/ }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Chuyển vào thùng rác" }));
    await waitFor(() => expect(actionsLog).toContain("trash:doc1"));

    // Undo restores via POST /trash/{id}/restore
    await user.click(screen.getByRole("button", { name: "Hoàn tác" }));
    await waitFor(() => expect(actionsLog).toContain("restore:doc1"));

    // Trash again and verify Trash panel + AlertDialog purge
    await user.click(screen.getByRole("button", { name: /Thao tác tài liệu: TaiLieu_Mot\.pdf/ }));
    await user.click(within(screen.getByRole("menu")).getByRole("menuitem", { name: "Chuyển vào thùng rác" }));
    await user.click(screen.getByRole("button", { name: /Thùng rác/ }));
    expect(await screen.findByText(/còn \d+ ngày/)).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: "Xóa vĩnh viễn" }));
    const alertDialog = screen.getByRole("alertdialog", { name: "Xóa vĩnh viễn tài liệu?" });
    await user.click(within(alertDialog).getByRole("button", { name: "Xóa vĩnh viễn" }));
    await waitFor(() => expect(actionsLog).toContain("purge:doc1"));
  });
});
