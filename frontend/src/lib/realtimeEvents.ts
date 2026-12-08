/**
 * Authenticated Realtime SSE client for GET /api/v1/events/stream.
 * Security: sends JWT strictly via Authorization: Bearer header + Last-Event-ID
 * (NEVER puts tokens in URL query parameters).
 */

import { createParser } from "eventsource-parser";
import { z } from "zod";
import { getActiveLocale } from "../i18n";
import { translateErrorCode } from "../i18n/vi";
import {
  ErrorResponseSchema,
  type JobOut,
  JobOutSchema,
  type NotificationOut,
  NotificationOutSchema,
  type SseErrorEvent,
  SseErrorEventSchema,
} from "../schemas/api";
import { ApiError, silentRefresh } from "./apiClient";
import { getAccessToken } from "./authStore";

const DocumentUpdatedSseSchema = z.object({
  document_id: z.string().min(1),
  workspace_id: z.string().nullable().optional(),
  submission_status: z.string().optional(),
  version_id: z.string().nullable().optional(),
  is_final: z.boolean().optional(),
});

export type DocumentUpdatedSseEvent = z.infer<typeof DocumentUpdatedSseSchema>;

export interface EventsSseCallbacks {
  onConnected?: (eventId?: string) => void;
  onJobUpdated?: (job: JobOut, eventId?: string) => void;
  onNotificationCreated?: (notification: NotificationOut, eventId?: string) => void;
  onDocumentUpdated?: (docEvent: DocumentUpdatedSseEvent, eventId?: string) => void;
  onReviewUpdated?: (eventName: string, payload: Record<string, unknown>, eventId?: string) => void;
  onServerError?: (error: SseErrorEvent) => void;
  onHeartbeat?: () => void;
  onEventId?: (eventId: string) => void;
}

const STREAM_URL = "/api/v1/events/stream";

async function openAuthenticatedStream(
  lastEventId: string | undefined,
  signal: AbortSignal,
  canRefresh: boolean,
): Promise<Response> {
  const token = getAccessToken();
  const headers: Record<string, string> = {
    Accept: "text/event-stream",
    "X-Locale": getActiveLocale(),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  if (lastEventId) {
    headers["Last-Event-ID"] = lastEventId;
  }

  const response = await fetch(STREAM_URL, {
    method: "GET",
    headers,
    credentials: "include",
    signal,
  });

  if (response.status === 401 && canRefresh && !signal.aborted) {
    const refreshed = await silentRefresh();
    if (refreshed) {
      return openAuthenticatedStream(lastEventId, signal, false);
    }
  }

  return response;
}

/**
 * Connect and consume `/api/v1/events/stream` until server closes or `signal` aborts.
 * Throws `ApiError` on non-2xx HTTP response or unreadable body.
 */
export async function connectEventsSseStream(
  callbacks: EventsSseCallbacks,
  options: {
    lastEventId?: string;
    signal: AbortSignal;
  },
): Promise<{ authExpired: boolean }> {
  const response = await openAuthenticatedStream(options.lastEventId, options.signal, true);

  if (!response.ok) {
    let code = "HTTP_ERROR";
    let message = response.statusText || translateErrorCode("UPSTREAM_UNAVAILABLE");
    try {
      const payload: unknown = await response.json();
      const parsed = ErrorResponseSchema.safeParse(payload);
      if (parsed.success) {
        code = parsed.data.error.code;
        message = parsed.data.error.message;
      }
    } catch {
      // Ignore malformed error body
    }
    throw new ApiError({ status: response.status, code, message });
  }

  const body = response.body;
  if (!body) {
    throw new ApiError({
      status: 502,
      code: "SSE_EMPTY_BODY",
      message: translateErrorCode("UPSTREAM_UNAVAILABLE"),
    });
  }

  let authExpired = false;
  const decoder = new TextDecoder("utf-8");
  const reader = body.getReader();

  const parser = createParser({
    onEvent(event) {
      const evId = event.id ? event.id : undefined;
      if (evId) {
        callbacks.onEventId?.(evId);
      }

      const eventName = event.event || "message";
      let rawJson: unknown;
      try {
        rawJson = JSON.parse(event.data);
      } catch {
        return;
      }

      if (eventName === "connected") {
        callbacks.onConnected?.(evId);
        return;
      }
      if (eventName === "job.updated") {
        const parsed = JobOutSchema.safeParse(rawJson);
        if (parsed.success) {
          callbacks.onJobUpdated?.(parsed.data, evId);
        }
        return;
      }
      if (eventName === "notification.created") {
        const parsed = NotificationOutSchema.safeParse(rawJson);
        if (parsed.success) {
          callbacks.onNotificationCreated?.(parsed.data, evId);
        }
        return;
      }
      if (eventName === "document.updated") {
        const parsed = DocumentUpdatedSseSchema.safeParse(rawJson);
        if (parsed.success) {
          callbacks.onDocumentUpdated?.(parsed.data, evId);
        }
        return;
      }
      if (eventName.startsWith("review.") || eventName.startsWith("appeal.")) {
        if (rawJson && typeof rawJson === "object" && !Array.isArray(rawJson)) {
          callbacks.onReviewUpdated?.(eventName, rawJson as Record<string, unknown>, evId);
        }
        return;
      }
      if (eventName === "error") {
        const parsed = SseErrorEventSchema.safeParse(rawJson);
        const errPayload: SseErrorEvent = parsed.success
          ? parsed.data
          : {
              code: "UPSTREAM_UNAVAILABLE",
              message: translateErrorCode("UPSTREAM_UNAVAILABLE"),
            };
        if (errPayload.code === "AUTH_TOKEN_EXPIRED") {
          authExpired = true;
        }
        callbacks.onServerError?.(errPayload);
      }
    },
    onComment() {
      callbacks.onHeartbeat?.();
    },
  });

  try {
    while (!options.signal.aborted) {
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      if (value) {
        parser.feed(decoder.decode(value, { stream: true }));
      }
    }
    const tail = decoder.decode();
    if (tail && !options.signal.aborted) {
      parser.feed(tail);
    }
  } finally {
    try {
      await reader.cancel();
    } catch {
      // Stream already closed
    }
  }

  return { authExpired };
}
