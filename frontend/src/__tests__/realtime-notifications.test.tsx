import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, render, screen, waitFor } from "@testing-library/react";
import userEvent from "@testing-library/user-event";
import axe from "axe-core";
import { MemoryRouter } from "react-router-dom";
import { afterEach, beforeAll, beforeEach, describe, expect, it, vi } from "vitest";
import { AppRoutes } from "../App";
import { ToastProvider } from "../components/ToastProvider";
import { RealtimeProvider } from "../components/realtime/RealtimeContext";
import i18n from "../i18n";
import { resetAuthStoreForTests, setAuthSession } from "../lib/authStore";
import { ThemeProvider } from "../lib/theme";
import type {
  JobOut,
  NotificationOut,
  NotificationPrefsOut,
  UserPublic,
} from "../schemas/api";

const USER_ID = "11111111-1111-4111-8111-111111111111";
const WS_ID = "aaaaaaaa-aaaa-4aaa-8aaa-aaaaaaaaaaaa";
const JOB_ACTIVE_ID = "22222222-2222-4222-8222-222222222222";
const JOB_FAILED_ID = "33333333-3333-4333-8333-333333333333";
const NOTIF_1_ID = "44444444-4444-4444-8444-444444444444";
const NOTIF_2_ID = "55555555-5555-4555-8555-555555555555";

function makeUser(): UserPublic {
  return {
    id: USER_ID,
    email: "reviewer@example.com",
    role: "user",
    system_role: "user",
    display_name: "Giảng viên A",
    timezone: "Asia/Ho_Chi_Minh",
    locale: "vi",
    week_start: "auto",
    email_verified_at: "2026-12-01T00:00:00Z",
    memberships: [
      {
        workspace_id: WS_ID,
        workspace_name: "Khoa CNTT K68",
        workspace_slug: "khoa-cntt-k68",
        role: "reviewer",
        is_owner: true,
      },
    ],
    created_at: "2026-12-01T00:00:00Z",
  };
}

function makeJob(overrides: Partial<JobOut> = {}): JobOut {
  return {
    id: JOB_ACTIVE_ID,
    queue_name: "analysis",
    job_type: "scan",
    workspace_id: WS_ID,
    created_by: USER_ID,
    resource_type: "document_version",
    resource_id: "ver-1",
    status: "running",
    progress: 50,
    attempts: 1,
    max_attempts: 3,
    dead_lettered: false,
    cancel_requested: false,
    error_code: null,
    error_message: null,
    payload_json: { title: "LuanVan_AI.pdf" },
    result_json: null,
    next_retry_at: null,
    started_at: "2026-12-07T08:00:00Z",
    finished_at: null,
    created_at: "2026-12-07T08:00:00Z",
    updated_at: "2026-12-07T08:00:05Z",
    ...overrides,
  };
}

function makeNotification(overrides: Partial<NotificationOut> = {}): NotificationOut {
  return {
    id: NOTIF_1_ID,
    user_id: USER_ID,
    workspace_id: WS_ID,
    event_type: "analysis.completed",
    title: "Đã quét xong: LuanVan_AI.pdf",
    body: "Tài liệu đã sẵn sàng kiểm duyệt.",
    link_path: `/documents?workspace_id=${WS_ID}`,
    metadata_json: {},
    read_at: null,
    created_at: "2026-12-07T08:01:00Z",
    ...overrides,
  };
}

function jsonResponse(data: unknown, status = 200): Response {
  return new Response(JSON.stringify(data), {
    status,
    headers: { "Content-Type": "application/json" },
  });
}

function sseStreamResponse(frames: string[], holdOpenMs = 15000): Response {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const f of frames) {
        controller.enqueue(encoder.encode(f));
      }
      const timer = setTimeout(() => {
        try {
          controller.close();
        } catch {
          // Already closed/aborted
        }
      }, holdOpenMs);
      if (typeof timer === "object" && "unref" in timer) {
        (timer as { unref: () => void }).unref();
      }
    },
  });
  return new Response(stream, {
    status: 200,
    headers: { "Content-Type": "text/event-stream; charset=utf-8" },
  });
}

function renderWithRealtime(initialPath = "/notifications"): ReturnType<typeof render> {
  const client = new QueryClient({
    defaultOptions: { queries: { retry: false }, mutations: { retry: false } },
  });
  return render(
    <QueryClientProvider client={client}>
      <ThemeProvider>
        <ToastProvider>
          <MemoryRouter initialEntries={[initialPath]}>
            <RealtimeProvider>
              <AppRoutes />
            </RealtimeProvider>
          </MemoryRouter>
        </ToastProvider>
      </ThemeProvider>
    </QueryClientProvider>,
  );
}

beforeAll(async () => {
  await i18n.changeLanguage("vi");
});

beforeEach(() => {
  resetAuthStoreForTests();
  setAuthSession({
    access_token: "access-jwt-initial",
    token_type: "bearer",
    expires_in: 900,
    csrf_token: "csrf-initial",
    user: makeUser(),
  });
});

afterEach(async () => {
  vi.restoreAllMocks();
  await i18n.changeLanguage("vi");
});

describe("Phase 8 Realtime SSE, JobsDrawer & Notifications", () => {
  it("opens SSE via Bearer header (never URL query), replays Last-Event-ID on AUTH_TOKEN_EXPIRED & deduplicates frames", async () => {
    const user = userEvent.setup();
    let streamCalls = 0;
    const seenStreamUrls: string[] = [];
    const seenAuthHeaders: Array<string | null> = [];
    const seenLastEventIds: Array<string | null> = [];

    const jobsList: JobOut[] = [
      makeJob(),
      makeJob({
        id: JOB_FAILED_ID,
        status: "failed",
        progress: 25,
        error_message: "Temporary timeout",
        payload_json: { title: "BaiTap2.docx" },
      }),
    ];
    let notifList: NotificationOut[] = [makeNotification()];
    const prefs: NotificationPrefsOut = {
      email_mode: "immediate",
      analysis_completed: true,
      review_decided: true,
      submission_flagged: true,
      campaign_schedule: true,
      invites: true,
      large_document: true,
      security_alerts: true,
    };

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL, init?: RequestInit): Promise<Response> => {
        const url = typeof input === "string" ? input : input.toString();
        const method = (init?.method ?? "GET").toUpperCase();
        const hdrs = new Headers(init?.headers);

        if (url.startsWith("/api/v1/events/stream")) {
          streamCalls += 1;
          seenStreamUrls.push(url);
          seenAuthHeaders.push(hdrs.get("Authorization"));
          seenLastEventIds.push(hdrs.get("Last-Event-ID"));

          if (streamCalls === 1) {
            const newNotif = makeNotification({
              id: NOTIF_2_ID,
              title: "Hoàn tất đọc tệp lớn: BaoCaoLon.pdf",
              body: "Tệp vượt ngưỡng đã xử lý.",
            });
            if (!notifList.some((n) => n.id === NOTIF_2_ID)) {
              notifList = [newNotif, ...notifList];
            }
            return sseStreamResponse(
              [
                "id: 100-0\nevent: connected\ndata: {}\n\n",
                `id: 101-0\nevent: notification.created\ndata: ${JSON.stringify(newNotif)}\n\n`,
                'event: error\ndata: {"code":"AUTH_TOKEN_EXPIRED","message":"Expired"}\n\n',
              ],
              30,
            );
          }

          // Replay contains duplicate 101-0 which must be deduplicated cleanly
          const dupNotif = makeNotification({
            id: NOTIF_2_ID,
            title: "Hoàn tất đọc tệp lớn: BaoCaoLon.pdf",
            body: "Tệp vượt ngưỡng đã xử lý.",
          });
          const completedJob = makeJob({ status: "completed", progress: 100 });
          return sseStreamResponse([
            "id: 101-1\nevent: connected\ndata: {}\n\n",
            `id: 101-0\nevent: notification.created\ndata: ${JSON.stringify(dupNotif)}\n\n`,
            `id: 102-0\nevent: job.updated\ndata: ${JSON.stringify(completedJob)}\n\n`,
          ]);
        }

        if (url === "/api/v1/auth/refresh" && method === "POST") {
          return jsonResponse({
            access_token: "access-jwt-refreshed",
            token_type: "bearer",
            expires_in: 900,
            csrf_token: "csrf-refreshed",
            user: makeUser(),
          });
        }
        if (url.startsWith("/api/v1/jobs/") && url.endsWith("/retry") && method === "POST") {
          const retried = makeJob({ id: JOB_FAILED_ID, status: "queued", progress: 0 });
          return jsonResponse({ job: retried, message: "Retried" });
        }
        if (url.startsWith("/api/v1/jobs") && method === "GET") {
          return jsonResponse({ items: jobsList, total: jobsList.length, limit: 50, offset: 0 });
        }
        if (url === `/api/v1/notifications/${NOTIF_1_ID}/read` && method === "PATCH") {
          notifList = notifList.map((n) =>
            n.id === NOTIF_1_ID ? { ...n, read_at: "2026-12-07T08:05:00Z" } : n,
          );
          return jsonResponse({
            notification: notifList[0],
            unread_count: notifList.filter((n) => !n.read_at).length,
          });
        }
        if (url === "/api/v1/notifications/read-all" && method === "POST") {
          notifList = notifList.map((n) => ({ ...n, read_at: n.read_at ?? "2026-12-07T08:05:00Z" }));
          return jsonResponse({ updated_count: 1, unread_count: 0 });
        }
        if (url.startsWith("/api/v1/notifications") && method === "GET") {
          return jsonResponse({
            items: notifList,
            total: notifList.length,
            unread_count: notifList.filter((n) => !n.read_at).length,
            limit: 20,
            offset: 0,
          });
        }
        if (url === "/api/v1/me/notifications/prefs" && method === "GET") {
          return jsonResponse(prefs);
        }
        if (url === "/api/v1/me/notifications/prefs" && method === "PATCH") {
          const body = JSON.parse(String(init?.body ?? "{}")) as Partial<NotificationPrefsOut>;
          const updated = { ...prefs, ...body, security_alerts: true as const };
          Object.assign(prefs, updated);
          return jsonResponse(updated);
        }
        if (url === "/api/v1/workspaces") {
          return jsonResponse({ items: [], total: 0 });
        }
        return jsonResponse({ error: { code: "NOT_FOUND", message: "Not found", request_id: "t" } }, 404);
      }),
    );

    const { container } = renderWithRealtime("/notifications");

    // Verify NotificationsPage inbox loads cleanly & zero inline style attributes
    expect(await screen.findByText("Đã quét xong: LuanVan_AI.pdf")).toBeInTheDocument();
    expect(container.querySelectorAll("[style]")).toHaveLength(0);

    // Wait for initial SSE + AUTH_TOKEN_EXPIRED reconnect with refreshed Bearer + Last-Event-ID
    await waitFor(() => expect(streamCalls).toBeGreaterThanOrEqual(2), { timeout: 3000 });
    expect(seenStreamUrls[0]).toBe("/api/v1/events/stream");
    expect(seenStreamUrls.every((u) => !u.includes("token="))).toBe(true);
    expect(seenAuthHeaders[0]).toBe("Bearer access-jwt-initial");
    expect(seenAuthHeaders[1]).toBe("Bearer access-jwt-refreshed");
    expect(seenLastEventIds[1]).toBe("101-0");

    // Verify bell badge deduplicated (1 existing + 1 new SSE notification = 2, NOT 3)
    const bellBtn = screen.getByRole("button", { name: "Thông báo" });
    await waitFor(() => expect(bellBtn).toHaveTextContent("2"));

    // Toggle Daily Digest & verify Security Alerts checkbox stays checked + disabled
    const digestRadio = screen.getByRole("radio", { name: /Daily Digest/i });
    await user.click(digestRadio);
    await waitFor(() => expect(digestRadio).toBeChecked());

    const checkboxes = screen.getAllByRole("checkbox");
    const lockedSecurity = checkboxes.find((cb) => (cb as HTMLInputElement).disabled);
    expect(lockedSecurity).toBeDefined();
    expect(lockedSecurity).toBeChecked();

    // Open Jobs Drawer & retry failed job cleanly
    const jobsBtn = screen.getByRole("button", { name: "Tiến độ tác vụ nền" });
    await user.click(jobsBtn);
    const drawer = await screen.findByRole("dialog");
    expect(drawer).toHaveTextContent("Realtime SSE đang hoạt động");
    expect(drawer).toHaveTextContent("LuanVan_AI.pdf");
    const retryButtons = screen.getAllByRole("button", { name: "Thử lại" });
    await user.click(retryButtons[0] as HTMLElement);
    await waitFor(() => expect(drawer).toHaveTextContent("Đang chờ"));

    // Mark all read on NotificationsPage -> bell unread badge disappears
    await user.click(screen.getByRole("button", { name: "Đóng" }));
    await user.click(screen.getByRole("button", { name: "Đánh dấu tất cả đã đọc" }));
    await waitFor(() => expect(bellBtn).not.toHaveTextContent("2"));

    // Switch locale vi -> en & assert English strings render cleanly
    await act(async () => {
      await i18n.changeLanguage("en");
    });
    expect(screen.getByText("Notifications & Email Settings")).toBeInTheDocument();

    // Axe accessibility check on rendered NotificationsPage + Shell
    const results = await axe.run(container);
    expect(results.violations).toEqual([]);
  });

  it("falls back to polling indicator after 3 SSE failures & wires Settings NotificationsTab", async () => {
    vi.useFakeTimers({ shouldAdvanceTime: true });
    const user = userEvent.setup({ advanceTimers: vi.advanceTimersByTime });

    vi.stubGlobal(
      "fetch",
      vi.fn(async (input: RequestInfo | URL): Promise<Response> => {
        const url = typeof input === "string" ? input : input.toString();
        if (url.startsWith("/api/v1/events/stream")) {
          return new Response(JSON.stringify({ error: { code: "UPSTREAM_UNAVAILABLE", message: "Down" } }), {
            status: 503,
            headers: { "Content-Type": "application/json" },
          });
        }
        if (url.startsWith("/api/v1/jobs")) {
          return jsonResponse({ items: [], total: 0, limit: 50, offset: 0 });
        }
        if (url.startsWith("/api/v1/notifications")) {
          return jsonResponse({ items: [], total: 0, unread_count: 0, limit: 15, offset: 0 });
        }
        if (url === "/api/v1/me/notifications/prefs") {
          return jsonResponse({
            email_mode: "off",
            analysis_completed: true,
            review_decided: true,
            submission_flagged: true,
            campaign_schedule: true,
            invites: true,
            large_document: true,
            security_alerts: true,
          });
        }
        return jsonResponse({ items: [], total: 0 });
      }),
    );

    renderWithRealtime("/settings?tab=notifications");
    expect(await screen.findByText("Tùy chọn Email & Daily Digest")).toBeInTheDocument();

    // Advance exponential backoff timers so 3 SSE failures occur cleanly
    await act(async () => {
      await vi.advanceTimersByTimeAsync(1100);
      await vi.advanceTimersByTimeAsync(2100);
    });

    await user.click(screen.getByRole("button", { name: "Tiến độ tác vụ nền" }));
    const drawer = await screen.findByRole("dialog");
    await waitFor(() =>
      expect(drawer).toHaveTextContent("Đang đồng bộ dự phòng (Polling)"),
    );

    vi.useRealTimers();
  });
});
