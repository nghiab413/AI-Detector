/**
 * Realtime SSE + Fallback Polling + Notifications + Jobs Drawer Provider (Phase 8).
 * - Connects to `/api/v1/events/stream` cleanly via Bearer header.
 * - Automatically retries with exponential backoff (1s -> 2s -> 4s -> 8s -> 15s).
 * - Falls back to 5s TanStack Query polling after 3 consecutive SSE failures,
 *   while periodically retrying SSE restoration.
 * - Returns safe NOOP context when mounted outside App (for isolated unit tests).
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  createContext,
  type ReactNode,
  useCallback,
  useContext,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { translateErrorCode } from "../../i18n/vi";
import {
  ApiError,
  cancelJob,
  listJobs,
  listNotifications,
  markAllNotificationsRead,
  markNotificationRead,
  retryJob,
  silentRefresh,
} from "../../lib/apiClient";
import { connectEventsSseStream } from "../../lib/realtimeEvents";
import { useAuth } from "../../lib/useAuth";
import type { JobOut, JobStatus, NotificationOut } from "../../schemas/api";
import { useToast } from "../ToastProvider";

export type ConnectionMode = "sse" | "reconnecting" | "polling" | "idle";

export interface RealtimeContextValue {
  connectionMode: ConnectionMode;
  isRealtimeLive: boolean;
  jobs: JobOut[];
  activeJobsCount: number;
  notifications: NotificationOut[];
  unreadCount: number;
  jobsDrawerOpen: boolean;
  setJobsDrawerOpen: (open: boolean) => void;
  bellOpen: boolean;
  setBellOpen: (open: boolean) => void;
  cancelJobById: (jobId: string) => Promise<void>;
  retryJobById: (jobId: string) => Promise<void>;
  markRead: (notifId: string) => Promise<void>;
  markAllRead: (workspaceId?: string) => Promise<void>;
  refreshAll: () => Promise<void>;
}

const BACKOFF_SCHEDULE_MS = [1000, 2000, 4000, 8000, 15000] as const;
const MAX_SSE_FAILURES_BEFORE_POLLING = 3;
const FALLBACK_POLL_INTERVAL_MS = 5000;
const SSE_PROBE_FROM_POLLING_MS = 30000;
const MAX_SEEN_EVENT_IDS = 500;

const RealtimeContext = createContext<RealtimeContextValue | null>(null);

function mergeJobIntoList(prev: JobOut[], incoming: JobOut): JobOut[] {
  const idx = prev.findIndex((item) => item.id === incoming.id);
  if (idx === -1) {
    return [incoming, ...prev].slice(0, 100);
  }
  const next = [...prev];
  next[idx] = incoming;
  return next;
}

export function RealtimeProvider({ children }: { children: ReactNode }): ReactNode {
  const { t } = useTranslation(["notifications", "errors"]);
  const { isAuthenticated } = useAuth();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const [connectionMode, setConnectionMode] = useState<ConnectionMode>("idle");
  const [jobsDrawerOpen, setJobsDrawerOpen] = useState(false);
  const [bellOpen, setBellOpen] = useState(false);

  const lastEventIdRef = useRef<string | undefined>(undefined);
  const seenEventIdsRef = useRef<Set<string>>(new Set());
  const seenJobStatesRef = useRef<Map<string, JobStatus>>(new Map());
  const bufferedSseJobsRef = useRef<JobOut[]>([]);
  const bufferedSseNotifsRef = useRef<NotificationOut[]>([]);
  const failureCountRef = useRef<number>(0);

  const jobsQuery = useQuery({
    queryKey: ["jobs", "drawer"],
    queryFn: async () => {
      const res = await listJobs({ limit: 50, offset: 0 });
      if (bufferedSseJobsRef.current.length === 0) return res;
      let merged = [...res.items];
      for (const b of bufferedSseJobsRef.current) {
        const idx = merged.findIndex((item) => item.id === b.id);
        if (idx === -1) {
          merged = [b, ...merged];
        } else {
          const existing = merged[idx];
          if (existing && new Date(b.updated_at).getTime() >= new Date(existing.updated_at).getTime()) {
            merged[idx] = b;
          }
        }
      }
      return { ...res, items: merged.slice(0, 50), total: Math.max(res.total, merged.length) };
    },
    enabled: isAuthenticated,
    retry: false,
    refetchInterval: connectionMode === "polling" ? FALLBACK_POLL_INTERVAL_MS : false,
  });

  const notificationsQuery = useQuery({
    queryKey: ["notifications", "summary"],
    queryFn: async () => {
      const res = await listNotifications({ limit: 15, offset: 0 });
      const missing = bufferedSseNotifsRef.current.filter(
        (b) => !res.items.some((item) => item.id === b.id),
      );
      if (missing.length === 0) return res;
      return {
        ...res,
        items: [...missing, ...res.items].slice(0, 15),
        total: res.total + missing.length,
        unread_count: res.unread_count + missing.filter((m) => !m.read_at).length,
      };
    },
    enabled: isAuthenticated,
    retry: false,
    refetchInterval: connectionMode === "polling" ? FALLBACK_POLL_INTERVAL_MS : false,
  });

  const jobs = useMemo(() => jobsQuery.data?.items ?? [], [jobsQuery.data]);
  const notifications = useMemo(
    () => notificationsQuery.data?.items ?? [],
    [notificationsQuery.data],
  );
  const unreadCount = notificationsQuery.data?.unread_count ?? 0;

  // Keep baseline status map synced so initial fetch does not replay historical terminal toasts.
  useEffect(() => {
    for (const item of jobs) {
      if (!seenJobStatesRef.current.has(item.id)) {
        seenJobStatesRef.current.set(item.id, item.status);
      }
    }
  }, [jobs]);

  const activeJobsCount = useMemo(
    () => jobs.filter((job) => job.status === "queued" || job.status === "running").length,
    [jobs],
  );

  const trackEventId = useCallback((evId: string | undefined): boolean => {
    if (!evId) return true;
    const seen = seenEventIdsRef.current;
    if (seen.has(evId)) return false;
    seen.add(evId);
    if (seen.size > MAX_SEEN_EVENT_IDS) {
      const oldest = seen.values().next().value;
      if (oldest) seen.delete(oldest);
    }
    lastEventIdRef.current = evId;
    return true;
  }, []);

  const handleIncomingJob = useCallback(
    (incoming: JobOut, evId?: string) => {
      if (!trackEventId(evId)) return;
      const previousStatus = seenJobStatesRef.current.get(incoming.id);
      seenJobStatesRef.current.set(incoming.id, incoming.status);
      bufferedSseJobsRef.current = mergeJobIntoList(bufferedSseJobsRef.current, incoming).slice(
        0,
        25,
      );

      queryClient.setQueryData(
        ["jobs", "drawer"],
        (old: Awaited<ReturnType<typeof listJobs>> | undefined) => {
          if (!old) {
            return { items: [incoming], total: 1, limit: 50, offset: 0 };
          }
          const updated = mergeJobIntoList(old.items, incoming);
          return { ...old, items: updated, total: Math.max(old.total, updated.length) };
        },
      );

      if (previousStatus && previousStatus !== incoming.status) {
        const label = String(incoming.payload_json.title ?? incoming.job_type);
        if (incoming.status === "completed") {
          pushToast({
            variant: "success",
            title: t("jobs.toasts.completed", { ns: "notifications", label }),
          });
        } else if (incoming.status === "failed") {
          pushToast({
            variant: "error",
            title: t("jobs.toasts.failed", { ns: "notifications", label }),
            description: incoming.error_message ?? undefined,
          });
        }
      }

      if (
        incoming.status === "completed" ||
        incoming.status === "failed" ||
        incoming.status === "cancelled"
      ) {
        void queryClient.invalidateQueries({ queryKey: ["documents"] });
        void queryClient.invalidateQueries({ queryKey: ["campaigns"] });
        void queryClient.invalidateQueries({ queryKey: ["calendar"] });
      }
    },
    [trackEventId, queryClient, pushToast, t],
  );

  const handleIncomingNotification = useCallback(
    (incoming: NotificationOut, evId?: string) => {
      if (!trackEventId(evId)) return;
      if (!bufferedSseNotifsRef.current.some((n) => n.id === incoming.id)) {
        bufferedSseNotifsRef.current = [incoming, ...bufferedSseNotifsRef.current].slice(0, 20);
      }
      let wasAdded = false;
      queryClient.setQueryData(
        ["notifications", "summary"],
        (old: Awaited<ReturnType<typeof listNotifications>> | undefined) => {
          if (!old) {
            wasAdded = true;
            return {
              items: [incoming],
              total: 1,
              unread_count: incoming.read_at ? 0 : 1,
              limit: 15,
              offset: 0,
            };
          }
          if (old.items.some((n) => n.id === incoming.id)) {
            return old;
          }
          wasAdded = true;
          return {
            ...old,
            items: [incoming, ...old.items].slice(0, 15),
            total: old.total + 1,
            unread_count: old.unread_count + (incoming.read_at ? 0 : 1),
          };
        },
      );
      void queryClient.invalidateQueries({ queryKey: ["notifications", "inbox"] });
      if (wasAdded && !incoming.read_at) {
        pushToast({
          variant: "info",
          title: incoming.title,
          description: incoming.body,
        });
      }
    },
    [trackEventId, queryClient, pushToast],
  );

  useEffect(() => {
    if (!isAuthenticated) {
      setConnectionMode("idle");
      lastEventIdRef.current = undefined;
      seenEventIdsRef.current.clear();
      seenJobStatesRef.current.clear();
      bufferedSseJobsRef.current = [];
      bufferedSseNotifsRef.current = [];
      failureCountRef.current = 0;
      return;
    }

    let cancelled = false;
    let activeController: AbortController | null = null;
    let retryTimer: number | null = null;

    const scheduleReconnect = (delayMs: number): void => {
      if (cancelled) return;
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
      }
      retryTimer = window.setTimeout(() => {
        retryTimer = null;
        void runLoop();
      }, delayMs);
    };

    const runLoop = async (): Promise<void> => {
      if (cancelled) return;
      const controller = new AbortController();
      activeController = controller;

      try {
        const result = await connectEventsSseStream(
          {
            onEventId: (id) => {
              lastEventIdRef.current = id;
            },
            onConnected: () => {
              failureCountRef.current = 0;
              setConnectionMode("sse");
            },
            onHeartbeat: () => {
              failureCountRef.current = 0;
              setConnectionMode("sse");
            },
            onJobUpdated: handleIncomingJob,
            onNotificationCreated: handleIncomingNotification,
            onDocumentUpdated: (_ev, evId) => {
              if (!trackEventId(evId)) return;
              void queryClient.invalidateQueries({ queryKey: ["documents"] });
              void queryClient.invalidateQueries({ queryKey: ["campaigns"] });
              void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
            },
            onReviewUpdated: (_evName, _payload, evId) => {
              if (!trackEventId(evId)) return;
              void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
              void queryClient.invalidateQueries({ queryKey: ["document-reviews"] });
              void queryClient.invalidateQueries({ queryKey: ["document-notes"] });
              void queryClient.invalidateQueries({ queryKey: ["workspace-document"] });
              void queryClient.invalidateQueries({ queryKey: ["documents"] });
            },
          },
          {
            lastEventId: lastEventIdRef.current,
            signal: controller.signal,
          },
        );

        if (cancelled) return;
        if (result.authExpired) {
          setConnectionMode("reconnecting");
          const ok = await silentRefresh();
          if (!cancelled && ok) {
            failureCountRef.current = 0;
            scheduleReconnect(200);
            return;
          }
        }
      } catch (err) {
        if (cancelled) return;
        if (err instanceof ApiError && err.status === 429) {
          failureCountRef.current = MAX_SSE_FAILURES_BEFORE_POLLING;
          setConnectionMode("polling");
          scheduleReconnect(SSE_PROBE_FROM_POLLING_MS);
          return;
        }
      }

      if (cancelled) return;
      failureCountRef.current += 1;
      if (failureCountRef.current >= MAX_SSE_FAILURES_BEFORE_POLLING) {
        setConnectionMode("polling");
        scheduleReconnect(SSE_PROBE_FROM_POLLING_MS);
      } else {
        setConnectionMode("reconnecting");
        const idx = Math.min(failureCountRef.current - 1, BACKOFF_SCHEDULE_MS.length - 1);
        const delayMs = BACKOFF_SCHEDULE_MS[idx] ?? 1000;
        scheduleReconnect(delayMs);
      }
    };

    setConnectionMode("reconnecting");
    void runLoop();

    return () => {
      cancelled = true;
      if (retryTimer !== null) {
        window.clearTimeout(retryTimer);
      }
      activeController?.abort();
    };
  }, [isAuthenticated, handleIncomingJob, handleIncomingNotification, trackEventId, queryClient]);

  const showError = useCallback(
    (err: unknown): void => {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("unknown", { ns: "errors" });
      pushToast({ variant: "error", title: msg });
    },
    [pushToast, t],
  );

  const refreshAll = useCallback(async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["jobs"] }),
      queryClient.invalidateQueries({ queryKey: ["notifications"] }),
    ]);
  }, [queryClient]);

  const cancelJobById = useCallback(
    async (jobId: string) => {
      try {
        const res = await cancelJob(jobId);
        handleIncomingJob(res.job);
        pushToast({ variant: "info", title: t("jobs.toasts.cancelled", { ns: "notifications" }) });
      } catch (err) {
        showError(err);
      }
    },
    [handleIncomingJob, pushToast, showError, t],
  );

  const retryJobById = useCallback(
    async (jobId: string) => {
      try {
        const res = await retryJob(jobId);
        handleIncomingJob(res.job);
        pushToast({ variant: "success", title: t("jobs.toasts.retried", { ns: "notifications" }) });
      } catch (err) {
        showError(err);
      }
    },
    [handleIncomingJob, pushToast, showError, t],
  );

  const markRead = useCallback(
    async (notifId: string) => {
      try {
        const res = await markNotificationRead(notifId);
        bufferedSseNotifsRef.current = bufferedSseNotifsRef.current.map((n) =>
          n.id === notifId ? res.notification : n,
        );
        queryClient.setQueryData(
          ["notifications", "summary"],
          (old: Awaited<ReturnType<typeof listNotifications>> | undefined) => {
            if (!old) return old;
            return {
              ...old,
              unread_count: res.unread_count,
              items: old.items.map((n) => (n.id === notifId ? res.notification : n)),
            };
          },
        );
        void queryClient.invalidateQueries({ queryKey: ["notifications", "inbox"] });
      } catch (err) {
        showError(err);
      }
    },
    [queryClient, showError],
  );

  const markAllRead = useCallback(
    async (workspaceId?: string) => {
      try {
        const res = await markAllNotificationsRead(workspaceId);
        const nowIso = new Date().toISOString();
        bufferedSseNotifsRef.current = bufferedSseNotifsRef.current.map((n) => ({
          ...n,
          read_at: n.read_at ?? nowIso,
        }));
        queryClient.setQueryData(
          ["notifications", "summary"],
          (old: Awaited<ReturnType<typeof listNotifications>> | undefined) => {
            if (!old) return old;
            return {
              ...old,
              unread_count: res.unread_count,
              items: old.items.map((n) => ({ ...n, read_at: n.read_at ?? nowIso })),
            };
          },
        );
        void queryClient.invalidateQueries({ queryKey: ["notifications"] });
        pushToast({
          variant: "success",
          title: t("inbox.allMarkedToast", { ns: "notifications" }),
        });
      } catch (err) {
        showError(err);
      }
    },
    [queryClient, pushToast, showError, t],
  );

  const value = useMemo<RealtimeContextValue>(
    () => ({
      connectionMode,
      isRealtimeLive: connectionMode === "sse",
      jobs,
      activeJobsCount,
      notifications,
      unreadCount,
      jobsDrawerOpen,
      setJobsDrawerOpen,
      bellOpen,
      setBellOpen,
      cancelJobById,
      retryJobById,
      markRead,
      markAllRead,
      refreshAll,
    }),
    [
      connectionMode,
      jobs,
      activeJobsCount,
      notifications,
      unreadCount,
      jobsDrawerOpen,
      bellOpen,
      cancelJobById,
      retryJobById,
      markRead,
      markAllRead,
      refreshAll,
    ],
  );

  return <RealtimeContext.Provider value={value}>{children}</RealtimeContext.Provider>;
}

const NOOP_REALTIME: RealtimeContextValue = {
  connectionMode: "idle",
  isRealtimeLive: false,
  jobs: [],
  activeJobsCount: 0,
  notifications: [],
  unreadCount: 0,
  jobsDrawerOpen: false,
  setJobsDrawerOpen: () => undefined,
  bellOpen: false,
  setBellOpen: () => undefined,
  cancelJobById: async () => undefined,
  retryJobById: async () => undefined,
  markRead: async () => undefined,
  markAllRead: async () => undefined,
  refreshAll: async () => undefined,
};

export function useRealtime(): RealtimeContextValue {
  const ctx = useContext(RealtimeContext);
  return ctx ?? NOOP_REALTIME;
}
