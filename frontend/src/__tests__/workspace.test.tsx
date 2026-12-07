import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { setActiveWorkspaceId } from "../lib/permissions";
import { ThemeProvider } from "../lib/theme";
import { ToastProvider } from "../components/ToastProvider";
import i18n from "../i18n";
import type {
  UserPublic,
  WorkspaceInviteOut,
  WorkspaceMemberOut,
  WorkspaceSummary,
} from "../schemas/api";

const OWNER_ID = "11111111-1111-4111-8111-111111111111";
const REVIEWER_ID = "22222222-2222-4222-8222-222222222222";
const AUTHOR_ID = "33333333-3333-4333-8333-333333333333";
const WS_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const INV_CODE_ID = "bbbbbbbb-bbbb-4bbb-8bbb-bbbbbbbbbbbb";

function makeWorkspace(overrides: Partial<WorkspaceSummary> = {}): WorkspaceSummary {
  return {
    id: WS_ID,
    name: "Lớp An toàn Thông tin",
    slug: "lop-an-toan-thong-tin",
    workspace_type: "class",
    description: "Kiểm duyệt đồ án cuối kỳ",
    timezone: "Asia/Ho_Chi_Minh",
    cover_url: null,
    allow_cross_workspace_matching: false,
    default_ai_flag_threshold: 70,
    default_similarity_flag_threshold: 40,
    retention_days: 30,
    my_role: "reviewer",
    my_is_owner: true,
    member_count: 3,
    created_at: "2026-12-06T00:00:00Z",
    updated_at: "2026-12-06T00:00:00Z",
    ...overrides,
  };
}

function makeUser(overrides: Partial<UserPublic> = {}): UserPublic {
  return {
    id: OWNER_ID,
    email: "owner@example.com",
    role: "user",
    system_role: "user",
    display_name: "Giảng viên A",
    timezone: "Asia/Ho_Chi_Minh",
    locale: "vi",
    week_start: "auto",
    email_verified_at: "2026-12-06T00:00:00Z",
    memberships: [
      {
        workspace_id: WS_ID,
        workspace_name: "Lớp An toàn Thông tin",
        workspace_slug: "lop-an-toan-thong-tin",
        role: "reviewer",
        is_owner: true,
      },
    ],
    created_at: "2026-12-06T00:00:00Z",
    ...overrides,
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

function jsonResponse(body: unknown, status = 200): Response {
  return new Response(JSON.stringify(body), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

describe("Phase 5 Workspace directory, members/invites RBAC UI, accept-invite & a11y", () => {
  beforeEach(async () => {
    resetAuthStoreForTests();
    setActiveWorkspaceId(null);
    await i18n.changeLanguage("vi");
  });

  afterEach(() => {
    vi.restoreAllMocks();
  });

  it("blocks unverified workspace creation and lets verified user create workspace + sync switcher", async () => {
    const unverified = makeUser({ email_verified_at: null, memberships: [] });
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: unverified,
    });

    const createdWs = makeWorkspace({ name: "Lớp Học AI 2026", slug: "lop-hoc-ai-2026" });
    let workspacesState: WorkspaceSummary[] = [];

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith("/api/v1/workspaces") && method === "GET") {
        return jsonResponse({ items: workspacesState });
      }
      if (url.endsWith("/api/v1/workspaces") && method === "POST") {
        workspacesState = [createdWs];
        return jsonResponse(createdWs, 201);
      }
      if (url.endsWith("/api/v1/me") && method === "GET") {
        return jsonResponse(
          makeUser({
            memberships: [
              {
                workspace_id: WS_ID,
                workspace_name: createdWs.name,
                workspace_slug: createdWs.slug,
                role: "reviewer",
                is_owner: true,
              },
            ],
          }),
        );
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}`) && method === "GET") {
        return jsonResponse(createdWs);
      }
      if (url.includes("/members")) {
        return jsonResponse({ items: [], total: 0, limit: 20, offset: 0 });
      }
      return jsonResponse({ items: [] });
    });

    const user = userEvent.setup();
    renderWithProviders("/workspaces");

    expect(
      await screen.findByText(/xác minh địa chỉ email trước khi tạo Workspace/i, {}, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.getByRole("button", { name: /Tạo Workspace/i })).toBeDisabled();

    // Switch session to verified user and open create modal
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: makeUser({ memberships: [] }),
    });

    await waitFor(() => {
      expect(screen.getByRole("button", { name: /Tạo Workspace/i })).toBeEnabled();
    });

    await user.click(screen.getByRole("button", { name: /Tạo Workspace/i }));
    const dialog = await screen.findByRole("dialog");
    expect(dialog).toBeInTheDocument();
    await user.type(screen.getByLabelText(/Tên Workspace/i), "Lớp Học AI 2026");
    const submitBtns = screen.getAllByRole("button", { name: /Tạo Workspace/i });
    const modalSubmit = submitBtns[submitBtns.length - 1];
    if (!modalSubmit) {
      throw new Error("Expected modal submit button");
    }
    await user.click(modalSubmit);

    expect(
      await screen.findByRole("heading", { name: "Lớp Học AI 2026" }, { timeout: 4000 }),
    ).toBeInTheDocument();
  });

  it("hides invite/settings/transfer controls for author role and supports full owner controls + axe", async () => {
    const members: WorkspaceMemberOut[] = [
      {
        user_id: OWNER_ID,
        email: "owner@example.com",
        display_name: "Giảng viên A",
        avatar_url: null,
        role: "reviewer",
        is_owner: true,
        joined_at: "2026-12-01T00:00:00Z",
      },
      {
        user_id: REVIEWER_ID,
        email: "reviewer@example.com",
        display_name: "Trợ giảng B",
        avatar_url: null,
        role: "reviewer",
        is_owner: false,
        joined_at: "2026-12-02T00:00:00Z",
      },
      {
        user_id: AUTHOR_ID,
        email: "author@example.com",
        display_name: "Sinh viên C",
        avatar_url: null,
        role: "author",
        is_owner: false,
        joined_at: "2026-12-03T00:00:00Z",
      },
    ];

    let invites: WorkspaceInviteOut[] = [];
    let currentWs = makeWorkspace({ my_role: "author", my_is_owner: false });

    vi.spyOn(globalThis, "fetch").mockImplementation(async (input, init) => {
      const url = typeof input === "string" ? input : input instanceof URL ? input.href : input.url;
      const method = (init?.method ?? "GET").toUpperCase();
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}`) && method === "GET") {
        return jsonResponse(currentWs);
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/members`) && method === "GET") {
        return jsonResponse({ items: members, total: members.length, limit: 20, offset: 0 });
      }
      if (url.includes(`/api/v1/workspaces/${WS_ID}/invites`) && method === "GET") {
        return jsonResponse({ items: invites });
      }
      if (url.endsWith(`/api/v1/workspaces/${WS_ID}/invites`) && method === "POST") {
        const created: WorkspaceInviteOut = {
          id: INV_CODE_ID,
          workspace_id: WS_ID,
          invite_type: "code",
          target_email: null,
          code_hint: "K7M9-••••",
          role: "author",
          max_uses: 10,
          use_count: 0,
          expires_at: "2026-12-13T00:00:00Z",
          revoked_at: null,
          created_at: "2026-12-06T00:00:00Z",
          invite_code: "K7M9P-Q2R4T",
        };
        invites = [created];
        return jsonResponse(created, 201);
      }
      if (url.endsWith(`/invites/${INV_CODE_ID}/rotate`) && method === "POST") {
        const rotated: WorkspaceInviteOut = {
          id: INV_CODE_ID,
          workspace_id: WS_ID,
          invite_type: "code",
          target_email: null,
          code_hint: "X3W5-••••",
          role: "author",
          max_uses: 10,
          use_count: 0,
          expires_at: "2026-12-13T00:00:00Z",
          revoked_at: null,
          created_at: "2026-12-06T00:00:00Z",
          invite_code: "X3W5V-Y8Z2N",
        };
        invites = [rotated];
        return jsonResponse(rotated);
      }
      if (url.endsWith(`/invites/${INV_CODE_ID}`) && method === "DELETE") {
        invites = [];
        return new Response(null, { status: 204 });
      }
      return jsonResponse({ items: [] });
    });

    // 1. Author view: hides Settings tab, Invite forms, Transfer button, Remove button
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: makeUser({
        id: AUTHOR_ID,
        email: "author@example.com",
        memberships: [
          {
            workspace_id: WS_ID,
            workspace_name: "Lớp An toàn Thông tin",
            workspace_slug: "lop-an-toan-thong-tin",
            role: "author",
            is_owner: false,
          },
        ],
      }),
    });

    const user = userEvent.setup();
    const authorView = renderWithProviders(`/workspaces/${WS_ID}`);

    expect(
      await screen.findByRole("heading", { name: "Lớp An toàn Thông tin" }, { timeout: 4000 }),
    ).toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /^Cài đặt$/i })).not.toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Thành viên & Lời mời/i }));
    expect(await screen.findByText(/Sinh viên C/i)).toBeInTheDocument();
    expect(screen.queryByText(/Lời mời & Mã tham gia/i)).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Chuyển Owner/i })).not.toBeInTheDocument();
    expect(screen.queryByRole("button", { name: /Xóa/i })).not.toBeInTheDocument();
    authorView.unmount();

    // 2. Switch to Owner view: shows Invite generator, code reveal, Rotate/Revoke, Transfer Owner on Reviewer only, Settings + Danger zone
    currentWs = makeWorkspace({ my_role: "reviewer", my_is_owner: true });
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: makeUser(),
    });

    const ownerView = renderWithProviders(`/workspaces/${WS_ID}`);
    await user.click(await screen.findByRole("button", { name: /Thành viên & Lời mời/i }, { timeout: 4000 }));
    expect(await screen.findByText(/Lời mời & Mã tham gia/i)).toBeInTheDocument();

    // Transfer Owner button appears ONCE (only for non-owner reviewer Trợ giảng B)
    const transferButtons = screen.getAllByRole("button", { name: /Chuyển Owner/i });
    expect(transferButtons).toHaveLength(1);

    // Generate shareable invite code -> one-time reveal shown -> Rotate -> Revoke
    await user.click(screen.getByRole("button", { name: /Sinh mã mời/i }));
    expect(await screen.findByText("K7M9P-Q2R4T")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Đổi mã/i }));
    expect(await screen.findByText("X3W5V-Y8Z2N")).toBeInTheDocument();

    await user.click(screen.getByRole("button", { name: /Thu hồi/i }));
    await waitFor(() => {
      expect(screen.queryByText(/X3W5-••••/)).not.toBeInTheDocument();
    });

    // Settings tab shows Danger Zone for Owner + strict zero inline style + axe AA
    await user.click(screen.getByRole("button", { name: /^Cài đặt$/i }));
    expect(await screen.findByRole("button", { name: /Lưu trữ Workspace/i })).toBeInTheDocument();
    expect(ownerView.container.querySelector("[style]")).toBeNull();
    const axeResults = await axe.run(ownerView.container, {
      rules: { "color-contrast": { enabled: false } },
    });
    expect(axeResults.violations).toEqual([]);
  });

  it("handles AcceptInvitePage expired token error cleanly and supports vi/en switch", async () => {
    setAuthSession({
      access_token: "mem_tok",
      token_type: "bearer",
      expires_in: 900,
      csrf_token: "csrf_tok",
      user: makeUser({ memberships: [] }),
    });

    vi.spyOn(globalThis, "fetch").mockResolvedValue(
      jsonResponse(
        {
          error: {
            code: "INVITE_EXHAUSTED_OR_EXPIRED",
            message: "Lời mời đã hết hạn, đã thu hồi hoặc hết lượt.",
            request_id: "req_inv_1",
          },
        },
        409,
      ),
    );

    renderWithProviders("/workspaces/accept-invite?token=expired_token_value_123456");
    expect(
      await screen.findByText(/Lời mời đã hết hạn/i, {}, { timeout: 4000 }),
    ).toBeInTheDocument();

    await i18n.changeLanguage("en");
    expect(await screen.findByText(/Unable to accept invitation/i)).toBeInTheDocument();
    expect(screen.getByRole("link", { name: /Back to Workspaces/i })).toBeInTheDocument();
  });
});
