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
  CalendarEventOut,
  CampaignOut,
  UserPublic,
  WorkspaceRole,
  WorkspaceSummary,
} from "../schemas/api";

const OWNER_ID = "11111111-1111-4111-8111-111111111111";
const AUTHOR_ID = "33333333-3333-4333-8333-333333333333";
const WS_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const CAMP_ID = "cccccccc-cccc-4ccc-8ccc-cccccccccccc";

function makeWorkspace(role: WorkspaceRole = "reviewer"): WorkspaceSummary {
  return {
    id: WS_ID,
    name: "Khoa CNTT K68",
    slug: "khoa-cntt-k68",
    workspace_type: "department",
    description: "Quản lý đợt thu nhận Phase 6",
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
  return {
    id: role === "reviewer" ? OWNER_ID : AUTHOR_ID,
    email: role === "reviewer" ? "reviewer@example.com" : "author@example.com",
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

function makeCampaign(overrides: Partial<CampaignOut> = {}): CampaignOut {
  const now = new Date();
  const y = now.getUTCFullYear();
  const m = String(now.getUTCMonth() + 1).padStart(2, "0");
  return {
    id: CAMP_ID,
    workspace_id: WS_ID,
    title: "Tiểu luận Học máy ứng dụng",
    description: "Nộp PDF trước 23:59",
    status: "open",
    start_at: `${y}-${m}-05T01:00:00.000Z`,
    deadline: `${y}-${m}-12T16:59:00.000Z`,
    end_at: `${y}-${m}-14T16:59:00.000Z`,
    allow_late_submission: true,
    allowed_mime_types: ["application/pdf"],
    max_file_size_mb: 20,
    max_files_per_submission: 5,
    allow_resubmission: true,
    max_resubmissions: 3,
    auto_scan: true,
    require_ai_disclosure: false,
    blind_grading: false,
    ai_flag_threshold: 70,
    similarity_flag_threshold: 40,
    similarity_exclude_quotes: false,
    similarity_exclude_references: false,
    similarity_author_visible: true,
    appeal_window_days: 7,
    color: "indigo",
    version: 1,
    etag: `W/"campaign-${CAMP_ID}-v1"`,
    created_by: OWNER_ID,
    created_at: `${y}-${m}-01T00:00:00.000Z`,
    updated_at: `${y}-${m}-01T00:00:00.000Z`,
    ...overrides,
  };
}

function toCalEvent(c: CampaignOut, canEdit: boolean): CalendarEventOut {
  return {
    id: c.id,
    workspace_id: c.workspace_id,
    workspace_name: "Khoa CNTT K68",
    title: c.title,
    status: c.status,
    color: c.color,
    start_at: c.start_at,
    deadline: c.deadline,
    end_at: c.end_at,
    allow_late_submission: c.allow_late_submission,
    version: c.version,
    etag: c.etag,
    can_edit_schedule: canEdit,
    stats: {
      total_documents: 0,
      submitted_count: 0,
      flagged_count: 0,
      reviewed_count: 0,
    },
  };
}

function renderWithProviders(initialPath: string): ReturnType<typeof render> {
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

function jsonResponse(body: unknown, status = 200, headers: Record<string, string> = {}): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json", ...headers },
  });
}

describe("Phase 6 Campaigns Wizard, Calendar 4 Views, Optimistic ETag & A11y", () => {
  beforeAll(async () => {
    await Promise.all([
      import("../pages/CampaignsPage"),
      import("../pages/CampaignDetailPage"),
      import("../pages/CalendarPage"),
    ]);
  });

  beforeEach(async () => {
    resetAuthStoreForTests();
    setActiveWorkspaceId(WS_ID);
    await i18n.changeLanguage("vi");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("completes 4-step Campaign Wizard creation, renders detail, and has zero a11y/CSP issues", async () => {
    const reviewer = makeUser("reviewer");
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: reviewer,
    });

    const listState: CampaignOut[] = [];
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/workspaces") && method === "GET") {
        return jsonResponse({ items: [makeWorkspace("reviewer")] });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/campaigns`) && method === "GET") {
        return jsonResponse({ items: listState, total: listState.length, limit: 100, offset: 0 });
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/campaigns`) && method === "POST") {
        const body = JSON.parse(String(init?.body ?? "{}")) as { title: string; status: "open" };
        const created = makeCampaign({ title: body.title, status: body.status });
        listState.push(created);
        return jsonResponse(created, 201, { ETag: created.etag });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders("/campaigns");

    await waitFor(
      () => {
        expect(screen.getByRole("button", { name: /Tạo đợt thu nhận/i })).toBeInTheDocument();
      },
      { timeout: 6000 },
    );

    // Zero inline style attributes for strict CSP
    expect(container.querySelectorAll("[style]")).toHaveLength(0);

    await user.click(screen.getByRole("button", { name: /Tạo đợt thu nhận/i }));
    await waitFor(() => {
      expect(screen.getByRole("dialog")).toBeInTheDocument();
    });

    // Step 1: validate empty title blocked -> enter valid title -> Step 2 -> 3 -> 4 -> Publish
    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));
    await waitFor(() => {
      expect(screen.getByText(/Tiêu đề phải có ít nhất 2 ký tự/i)).toBeInTheDocument();
    });

    await user.type(screen.getByLabelText(/Tiêu đề đợt thu nhận/i), "Đợt thu nhận Phase 6 Mới");
    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));
    await waitFor(() => {
      expect(screen.getByText(/Hợp lệ: Bắt đầu/i)).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));
    await waitFor(() => {
      expect(screen.getByLabelText(/Dung lượng tối đa mỗi tệp/i)).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Tiếp theo/i }));
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Xuất bản/i })).toBeInTheDocument();
    });

    await user.click(screen.getByRole("button", { name: /Xuất bản/i }));
    await waitFor(() => {
      expect(screen.getByText("Đợt thu nhận Phase 6 Mới")).toBeInTheDocument();
    });

    const a11yResults = await axe.run(container);
    expect(a11yResults.violations).toHaveLength(0);
  });

  it("handles Calendar 4 views, keyboard shortcuts safe from inputs, If-Match update, Undo, and 409 conflict sync", async () => {
    const reviewer = makeUser("reviewer");
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: reviewer,
    });

    let currentCamp = makeCampaign();
    let patchCount = 0;
    const sentIfMatches: string[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.includes("/api/v1/calendar/events") && method === "GET") {
        return jsonResponse({
          items: [toCalEvent(currentCamp, true)],
          start: currentCamp.start_at,
          end: currentCamp.end_at,
          timezone: "Asia/Ho_Chi_Minh",
          total: 1,
        });
      }
      if (url.endsWith(`/api/v1/campaigns/${CAMP_ID}/schedule`) && method === "PATCH") {
        const hdrs = (init?.headers ?? {}) as Record<string, string>;
        sentIfMatches.push(hdrs["If-Match"] ?? hdrs["if-match"] ?? "");
        patchCount += 1;
        if (patchCount === 1) {
          const body = JSON.parse(String(init?.body ?? "{}")) as {
            start_at: string;
            deadline: string;
            end_at: string;
          };
          currentCamp = makeCampaign({
            ...body,
            version: 2,
            etag: `W/"campaign-${CAMP_ID}-v2"`,
          });
          return jsonResponse(currentCamp, 200, { ETag: currentCamp.etag });
        }
        // 2nd request simulates 409 SCHEDULE_CONFLICT from another reviewer
        const latestEtag = `W/"campaign-${CAMP_ID}-v3"`;
        currentCamp = makeCampaign({ version: 3, etag: latestEtag });
        return jsonResponse(
          {
            error: {
              code: "SCHEDULE_CONFLICT",
              message: "Conflict",
              request_id: "req-409",
              details: [
                { field: "etag", message: latestEtag },
                { field: "version", message: "3" },
                { field: "start_at", message: currentCamp.start_at },
                { field: "deadline", message: currentCamp.deadline },
                { field: "end_at", message: currentCamp.end_at },
                { field: "status", message: "open" },
              ],
            },
          },
          409,
          { ETag: latestEtag },
        );
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    const { container } = renderWithProviders("/calendar");

    await waitFor(
      () => {
        expect(screen.getAllByText(currentCamp.title).length).toBeGreaterThan(0);
      },
      { timeout: 6000 },
    );
    expect(container.querySelectorAll('[style]:not([id^="Dnd"])')).toHaveLength(0);

    // Shortcut M/W/D/A switching works when focus is outside input
    fireEvent.keyDown(window, { key: "w" });
    await waitFor(() => {
      expect(screen.getByText(/Cả ngày/i)).toBeInTheDocument();
    });
    fireEvent.keyDown(window, { key: "a" });
    await waitFor(() => {
      expect(screen.getByText(/Hạn chót nộp bài/i)).toBeInTheDocument();
    });

    // Pressing 'm' inside a select must NOT trigger view switch shortcut
    const wsSelect = screen.getByLabelText(/Tất cả workspace/i);
    fireEvent.keyDown(wsSelect, { key: "m" });
    expect(screen.getByText(/Hạn chót nộp bài/i)).toBeInTheDocument();

    // Open event detail popover -> shift deadline +1 day (sends If-Match v1 -> succeeds v2 + shows Undo)
    const agendaButtons = within(screen.getByRole("main")).getAllByRole("button", {
      name: new RegExp(currentCamp.title),
    });
    const firstChip = agendaButtons.at(0);
    expect(firstChip).toBeDefined();
    if (firstChip) {
      await user.click(firstChip);
    }
    await waitFor(() => {
      expect(screen.getByRole("button", { name: /\+1 ngày/i })).toBeInTheDocument();
    });
    await user.click(screen.getByRole("button", { name: /\+1 ngày/i }));

    await waitFor(() => {
      expect(sentIfMatches[0]).toBe(`W/"campaign-${CAMP_ID}-v1"`);
      expect(screen.getByRole("button", { name: /Hoàn tác/i })).toBeInTheDocument();
    });

    // Click Undo -> server returns 409 SCHEDULE_CONFLICT -> conflict banner displays cleanly!
    await user.click(screen.getByRole("button", { name: /Hoàn tác/i }));
    await waitFor(() => {
      expect(sentIfMatches[1]).toBe(`W/"campaign-${CAMP_ID}-v2"`);
      expect(screen.getByText(/vừa được người khác cập nhật/i)).toBeInTheDocument();
    });

    // Switch language vi -> en cleanly updates Calendar headings
    await i18n.changeLanguage("en");
    await waitFor(() => {
      expect(screen.getByRole("heading", { name: "Submission Calendar" })).toBeInTheDocument();
    });
  });

  it("enforces read-only schedule popover for Author role", async () => {
    const author = makeUser("author");
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: author,
    });

    const camp = makeCampaign();
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      if (url.includes("/api/v1/calendar/events")) {
        return jsonResponse({
          items: [toCalEvent(camp, false)],
          start: camp.start_at,
          end: camp.end_at,
          timezone: "Asia/Ho_Chi_Minh",
          total: 1,
        });
      }
      return jsonResponse({}, 404);
    });

    const user = userEvent.setup();
    renderWithProviders("/calendar");

    await waitFor(
      () => {
        expect(screen.getAllByText(camp.title).length).toBeGreaterThan(0);
      },
      { timeout: 6000 },
    );

    expect(screen.queryByRole("button", { name: /Tạo campaign/i })).not.toBeInTheDocument();
    const authorMain = screen.getByRole("main");
    const authorChip = within(authorMain).getAllByRole("button", { name: camp.title }).at(0);
    expect(authorChip).toBeDefined();
    if (authorChip) {
      await user.click(authorChip);
    }

    await waitFor(() => {
      expect(screen.getByText(/Chế độ chỉ xem/i)).toBeInTheDocument();
    });
    expect(screen.queryByRole("button", { name: /Cập nhật lịch/i })).not.toBeInTheDocument();
  });
});
