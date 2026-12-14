/**
 * Fetch-based SSE client using eventsource-parser + AbortController.
 * Sends Authorization header securely (NEVER puts tokens in URL query strings).
 */

import { createParser } from "eventsource-parser";
import { getActiveLocale } from "../i18n";
import { translateErrorCode } from "../i18n/vi";
import {
  ErrorResponseSchema,
  type SseDoneEvent,
  SseDoneEventSchema,
  type SseErrorEvent,
  SseErrorEventSchema,
  SseTokenEventSchema,
} from "../schemas/api";
import { silentRefresh } from "./apiClient";
import { getAccessToken } from "./authStore";

export interface SseCallbacks {
  onToken: (delta: string) => void;
  onDone: (event: SseDoneEvent) => void;
  onError: (event: SseErrorEvent) => void;
  onHeartbeat?: () => void;
}

/**
 * Consume a ReadableStream<Uint8Array> containing SSE frames.
 * Handles arbitrary chunk splits, multiple events per chunk, heartbeats,
 * explicit server errors, AbortSignal cancellation, and abrupt disconnects.
 */
export async function consumeSseStream(
  reader: ReadableStreamDefaultReader<Uint8Array>,
  callbacks: SseCallbacks,
  signal?: AbortSignal,
): Promise<void> {
  const decoder = new TextDecoder("utf-8");
  let receivedTerminal = false;

  const parser = createParser({
    onEvent(event) {
      const eventName = event.event || "message";
      let rawJson: unknown;
      try {
        rawJson = JSON.parse(event.data);
      } catch {
        return;
      }

      if (eventName === "token") {
        const parsed = SseTokenEventSchema.safeParse(rawJson);
        if (parsed.success) {
          callbacks.onToken(parsed.data.delta);
        }
        return;
      }

      if (eventName === "done") {
        const parsed = SseDoneEventSchema.safeParse(rawJson);
        if (parsed.success) {
          receivedTerminal = true;
          callbacks.onDone(parsed.data);
        }
        return;
      }

      if (eventName === "error") {
        const parsed = SseErrorEventSchema.safeParse(rawJson);
        receivedTerminal = true;
        if (parsed.success) {
          callbacks.onError(parsed.data);
        } else {
          callbacks.onError({
            code: "UPSTREAM_UNAVAILABLE",
            message: translateErrorCode("UPSTREAM_UNAVAILABLE"),
          });
        }
      }
    },
    onComment() {
      callbacks.onHeartbeat?.();
    },
  });

  try {
    while (true) {
      if (signal?.aborted) {
        return;
      }
      const { value, done } = await reader.read();
      if (done) {
        break;
      }
      if (value) {
        parser.feed(decoder.decode(value, { stream: true }));
      }
    }
    const tail = decoder.decode();
    if (tail) {
      parser.feed(tail);
    }
  } catch (err: unknown) {
    if (signal?.aborted || (err instanceof DOMException && err.name === "AbortError")) {
      return;
    }
    receivedTerminal = true;
    callbacks.onError({
      code: "STREAM_INTERRUPTED",
      message: translateErrorCode("STREAM_INTERRUPTED"),
    });
    return;
  } finally {
    try {
      reader.releaseLock();
    } catch {
      // Lock already released.
    }
  }

  if (!receivedTerminal && !signal?.aborted) {
    callbacks.onError({
      code: "STREAM_INTERRUPTED",
      message: translateErrorCode("STREAM_INTERRUPTED"),
    });
  }
}

async function postChatStream(
  sessionId: string,
  content: string,
  signal?: AbortSignal,
): Promise<Response> {
  const token = getAccessToken();
  const headers: Record<string, string> = {
    "Content-Type": "application/json",
    Accept: "text/event-stream",
    "Accept-Language": getActiveLocale(),
  };
  if (token) {
    headers["Authorization"] = `Bearer ${token}`;
  }
  return fetch(`/api/v1/chat/sessions/${encodeURIComponent(sessionId)}/messages`, {
    method: "POST",
    credentials: "include",
    headers,
    body: JSON.stringify({ content }),
    signal,
  });
}

export async function streamChatMessage(params: {
  sessionId: string;
  content: string;
  signal?: AbortSignal;
  callbacks: SseCallbacks;
}): Promise<void> {
  let response: Response;
  try {
    response = await postChatStream(params.sessionId, params.content, params.signal);
    if (response.status === 401) {
      const refreshed = await silentRefresh();
      if (refreshed) {
        response = await postChatStream(params.sessionId, params.content, params.signal);
      }
    }
  } catch (err: unknown) {
    if (params.signal?.aborted || (err instanceof DOMException && err.name === "AbortError")) {
      return;
    }
    params.callbacks.onError({
      code: "STREAM_INTERRUPTED",
      message: translateErrorCode("STREAM_INTERRUPTED"),
    });
    return;
  }

  if (!response.ok) {
    try {
      const raw: unknown = await response.json();
      const parsed = ErrorResponseSchema.safeParse(raw);
      if (parsed.success) {
        params.callbacks.onError({
          code: parsed.data.error.code,
          message: parsed.data.error.message || translateErrorCode(parsed.data.error.code),
        });
        return;
      }
    } catch {
      // Fallback below.
    }
    const fallbackCode =
      response.status === 403
        ? "TOKEN_BUDGET_EXCEEDED"
        : response.status === 429
          ? "RATE_LIMITED"
          : "UPSTREAM_UNAVAILABLE";
    params.callbacks.onError({
      code: fallbackCode,
      message: translateErrorCode(fallbackCode),
    });
    return;
  }

  if (!response.body) {
    params.callbacks.onError({
      code: "STREAM_INTERRUPTED",
      message: translateErrorCode("STREAM_INTERRUPTED"),
    });
    return;
  }

  await consumeSseStream(response.body.getReader(), params.callbacks, params.signal);
}
