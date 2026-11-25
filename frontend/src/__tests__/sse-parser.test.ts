import { describe, expect, it, vi } from "vitest";
import { consumeSseStream } from "../lib/sseClient";

function makeChunkedReader(chunks: string[]): ReadableStreamDefaultReader<Uint8Array> {
  const encoder = new TextEncoder();
  const stream = new ReadableStream<Uint8Array>({
    start(controller) {
      for (const chunk of chunks) {
        controller.enqueue(encoder.encode(chunk));
      }
      controller.close();
    },
  });
  return stream.getReader();
}

describe("SSE parser (consumeSseStream)", () => {
  it("handles chunks split mid-line/mid-JSON, multiple events in one chunk, and heartbeats", async () => {
    const tokens: string[] = [];
    const onDone = vi.fn();
    const onError = vi.fn();
    const onHeartbeat = vi.fn();

    const reader = makeChunkedReader([
      ": heartbeat\n\n",
      'event: tok',
      'en\ndata: {"del',
      'ta":"Xin chào "}\n\nevent: token\ndata: {"delta":"thế giới!"}\n\nevent: done\ndata: {"message_id":"m1","truncated":false,"token_count":12}\n\n',
    ]);

    await consumeSseStream(reader, {
      onToken: (d) => tokens.push(d),
      onDone,
      onError,
      onHeartbeat,
    });

    expect(onHeartbeat).toHaveBeenCalledTimes(1);
    expect(tokens.join("")).toBe("Xin chào thế giới!");
    expect(onDone).toHaveBeenCalledWith({
      message_id: "m1",
      truncated: false,
      token_count: 12,
    });
    expect(onError).not.toHaveBeenCalled();
  });

  it("propagates explicit server event: error frames cleanly", async () => {
    const onToken = vi.fn();
    const onDone = vi.fn();
    const onError = vi.fn();

    const reader = makeChunkedReader([
      'event: token\ndata: {"delta":"Một phần "}\n\n',
      'event: error\ndata: {"code":"UPSTREAM_UNAVAILABLE","message":"Trợ lý tạm bận."}\n\n',
    ]);

    await consumeSseStream(reader, { onToken, onDone, onError });

    expect(onToken).toHaveBeenCalledWith("Một phần ");
    expect(onError).toHaveBeenCalledWith({
      code: "UPSTREAM_UNAVAILABLE",
      message: "Trợ lý tạm bận.",
    });
    expect(onDone).not.toHaveBeenCalled();
  });

  it("reports STREAM_INTERRUPTED when stream closes abruptly before done/error", async () => {
    const onError = vi.fn();
    const reader = makeChunkedReader(['event: token\ndata: {"delta":"Đứt giữa chừng"}\n\n']);

    await consumeSseStream(reader, {
      onToken: vi.fn(),
      onDone: vi.fn(),
      onError,
    });

    expect(onError).toHaveBeenCalledWith(
      expect.objectContaining({ code: "STREAM_INTERRUPTED" }),
    );
  });

  it("stops cleanly on AbortController abort without reporting false error", async () => {
    const controller = new AbortController();
    const onError = vi.fn();
    const tokens: string[] = [];

    const encoder = new TextEncoder();
    const stream = new ReadableStream<Uint8Array>({
      start(ctrl) {
        ctrl.enqueue(encoder.encode('event: token\ndata: {"delta":"Đoạn 1"}\n\n'));
        ctrl.enqueue(encoder.encode('event: token\ndata: {"delta":"Đoạn 2"}\n\n'));
      },
    });

    await consumeSseStream(
      stream.getReader(),
      {
        onToken: (d) => {
          tokens.push(d);
          controller.abort();
        },
        onDone: vi.fn(),
        onError,
      },
      controller.signal,
    );

    expect(tokens).toEqual(["Đoạn 1"]);
    expect(onError).not.toHaveBeenCalled();
  });
});
