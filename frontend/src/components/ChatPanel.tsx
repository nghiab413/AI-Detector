/**
 * Explanation chatbot panel using fetch SSE streaming + AbortController + SafeMarkdown.
 */

import { Bot, RefreshCw, Send, Square, Sparkles, User as UserIcon } from "lucide-react";
import { type FormEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { SUGGESTED_CHAT_QUESTIONS, translateErrorCode } from "../i18n/vi";
import { ApiError, createChatSession } from "../lib/apiClient";
import { streamChatMessage } from "../lib/sseClient";
import { SafeMarkdown } from "./SafeMarkdown";

interface LocalMessage {
  id: string;
  role: "user" | "assistant";
  content: string;
  truncated?: boolean;
  streaming?: boolean;
}

const MAX_MESSAGE_LEN = 2000;

export function ChatPanel({ analysisId }: { analysisId: string }): ReactNode {
  const [sessionId, setSessionId] = useState<string | null>(null);
  const [messages, setMessages] = useState<LocalMessage[]>([]);
  const [input, setInput] = useState("");
  const [isStreaming, setIsStreaming] = useState(false);
  const [errorText, setErrorText] = useState<string | null>(null);
  const [lastPrompt, setLastPrompt] = useState<string | null>(null);
  const abortRef = useRef<AbortController | null>(null);
  const endRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    return () => {
      abortRef.current?.abort();
    };
  }, []);

  useEffect(() => {
    if (typeof endRef.current?.scrollIntoView === "function") {
      endRef.current.scrollIntoView({ behavior: "smooth", block: "nearest" });
    }
  }, [messages]);

  const sendQuestion = async (rawQuestion: string): Promise<void> => {
    const trimmed = rawQuestion.trim();
    if (!trimmed || isStreaming) return;
    if (trimmed.length > MAX_MESSAGE_LEN) {
      setErrorText(`Câu hỏi tối đa ${MAX_MESSAGE_LEN} ký tự.`);
      return;
    }

    setErrorText(null);
    setLastPrompt(trimmed);
    setInput("");
    setIsStreaming(true);

    let activeSessionId = sessionId;
    if (!activeSessionId) {
      try {
        const created = await createChatSession(analysisId, "Giải thích kết quả phân tích");
        activeSessionId = created.id;
        setSessionId(created.id);
      } catch (err: unknown) {
        const msg =
          err instanceof ApiError
            ? err.message
            : translateErrorCode("UPSTREAM_UNAVAILABLE");
        setErrorText(msg);
        setIsStreaming(false);
        return;
      }
    }

    const userMsgId = `u-${Date.now()}`;
    const assistantMsgId = `a-${Date.now()}`;
    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: trimmed },
      { id: assistantMsgId, role: "assistant", content: "", streaming: true },
    ]);

    const controller = new AbortController();
    abortRef.current = controller;

    await streamChatMessage({
      sessionId: activeSessionId,
      content: trimmed,
      signal: controller.signal,
      callbacks: {
        onToken(delta) {
          setMessages((prev) =>
            prev.map((m) => (m.id === assistantMsgId ? { ...m, content: m.content + delta } : m)),
          );
        },
        onDone(ev) {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantMsgId
                ? { ...m, id: ev.message_id, truncated: ev.truncated, streaming: false }
                : m,
            ),
          );
        },
        onError(ev) {
          setErrorText(ev.message || translateErrorCode(ev.code));
          setMessages((prev) =>
            prev
              .map((m) =>
                m.id === assistantMsgId
                  ? { ...m, truncated: m.content.length > 0, streaming: false }
                  : m,
              )
              .filter((m) => !(m.id === assistantMsgId && m.content.length === 0)),
          );
        },
      },
    });

    if (controller.signal.aborted) {
      setMessages((prev) =>
        prev.map((m) =>
          m.id === assistantMsgId
            ? { ...m, truncated: true, streaming: false }
            : m,
        ),
      );
    }

    abortRef.current = null;
    setIsStreaming(false);
  };

  const handleSubmit = (e: FormEvent): void => {
    e.preventDefault();
    void sendQuestion(input);
  };

  const handleStop = (): void => {
    abortRef.current?.abort();
  };

  return (
    <section
      aria-label="Trợ lý giải thích kết quả phân tích"
      className="flex flex-col rounded-2xl border border-slate-200 bg-white shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
        <div className="flex items-center gap-2">
          <Sparkles className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
          <div>
            <h3 className="text-base font-semibold text-slate-900 dark:text-white">
              Hỏi trợ lý giải thích kết quả
            </h3>
            <p className="text-xs text-slate-600 dark:text-slate-400">
              Trả lời dựa trên các tín hiệu kỹ thuật của riêng kết quả phân tích này (ước lượng, không phải bằng chứng pháp lý).
            </p>
          </div>
        </div>
      </div>

      <div
        role="log"
        aria-live="polite"
        aria-relevant="additions text"
        className="max-h-96 min-h-48 space-y-3 overflow-y-auto px-5 py-4"
      >
        {messages.length === 0 ? (
          <div className="space-y-3">
            <p className="text-sm text-slate-600 dark:text-slate-300">
              Chọn một câu hỏi gợi ý bên dưới hoặc đặt câu hỏi của bạn:
            </p>
            <div className="flex flex-wrap gap-2">
              {SUGGESTED_CHAT_QUESTIONS.map((q) => (
                <button
                  key={q}
                  type="button"
                  disabled={isStreaming}
                  onClick={() => {
                    void sendQuestion(q);
                  }}
                  className="rounded-xl border border-indigo-200 bg-indigo-50/70 px-3 py-1.5 text-left text-xs font-medium text-indigo-900 transition hover:bg-indigo-100 disabled:opacity-50 dark:border-indigo-900 dark:bg-indigo-950/60 dark:text-indigo-200 dark:hover:bg-indigo-900/70"
                >
                  {q}
                </button>
              ))}
            </div>
          </div>
        ) : (
          messages.map((msg) => (
            <div
              key={msg.id}
              className={`flex gap-3 ${msg.role === "user" ? "justify-end" : "justify-start"}`}
            >
              {msg.role === "assistant" && (
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-indigo-100 text-indigo-700 dark:bg-indigo-950 dark:text-indigo-300">
                  <Bot className="h-4 w-4" aria-hidden="true" />
                </span>
              )}
              <div
                className={`max-w-[85%] rounded-2xl px-4 py-2.5 ${
                  msg.role === "user"
                    ? "bg-indigo-600 text-sm text-white"
                    : "border border-slate-200 bg-slate-50 dark:border-slate-800 dark:bg-slate-950"
                }`}
              >
                {msg.role === "user" ? (
                  <p className="whitespace-pre-wrap">{msg.content}</p>
                ) : (
                  <>
                    {msg.content ? (
                      <SafeMarkdown content={msg.content} />
                    ) : (
                      <span className="text-xs text-slate-500 dark:text-slate-400">
                        Đang tổng hợp giải thích...
                      </span>
                    )}
                    {msg.streaming && (
                      <span className="mt-1 inline-block text-xs font-medium text-indigo-600 dark:text-indigo-400">
                        Đang trả lời...
                      </span>
                    )}
                    {msg.truncated && !msg.streaming && (
                      <span className="mt-1.5 inline-block rounded bg-amber-100 px-2 py-0.5 text-xs font-medium text-amber-900 dark:bg-amber-950 dark:text-amber-200">
                        Phản hồi đã dừng giữa chừng
                      </span>
                    )}
                  </>
                )}
              </div>
              {msg.role === "user" && (
                <span className="mt-0.5 flex h-7 w-7 shrink-0 items-center justify-center rounded-full bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  <UserIcon className="h-4 w-4" aria-hidden="true" />
                </span>
              )}
            </div>
          ))
        )}
        <div ref={endRef} />
      </div>

      {errorText && (
        <div
          role="alert"
          className="mx-5 mb-3 flex flex-wrap items-center justify-between gap-2 rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs text-rose-900 dark:border-rose-900 dark:bg-rose-950/60 dark:text-rose-200"
        >
          <span>{errorText}</span>
          {lastPrompt && !isStreaming && (
            <button
              type="button"
              onClick={() => {
                void sendQuestion(lastPrompt);
              }}
              className="inline-flex items-center gap-1 rounded-lg bg-rose-700 px-2.5 py-1 font-semibold text-white hover:bg-rose-800"
            >
              <RefreshCw className="h-3.5 w-3.5" aria-hidden="true" />
              <span>Thử lại</span>
            </button>
          )}
        </div>
      )}

      <form
        onSubmit={handleSubmit}
        className="border-t border-slate-200 px-5 py-3.5 dark:border-slate-800"
      >
        <div className="flex items-end gap-2">
          <div className="flex-1">
            <label htmlFor="chat-question-input" className="sr-only">
              Nhập câu hỏi về kết quả phân tích
            </label>
            <textarea
              id="chat-question-input"
              rows={2}
              maxLength={MAX_MESSAGE_LEN}
              value={input}
              disabled={isStreaming}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (e.key === "Enter" && !e.shiftKey) {
                  e.preventDefault();
                  void sendQuestion(input);
                }
              }}
              placeholder="Đặt câu hỏi về các tín hiệu, mức độ tin cậy hoặc cách kiểm chứng..."
              className="w-full resize-none rounded-xl border border-slate-300 bg-white px-3.5 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 disabled:opacity-60 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
            <div className="mt-1 flex justify-between text-xs text-slate-500 dark:text-slate-400">
              <span>Enter để gửi, Shift+Enter xuống dòng</span>
              <span>
                {input.length}/{MAX_MESSAGE_LEN}
              </span>
            </div>
          </div>

          {isStreaming ? (
            <button
              type="button"
              onClick={handleStop}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-rose-600 px-4 text-sm font-semibold text-white transition hover:bg-rose-700"
            >
              <Square className="h-4 w-4" aria-hidden="true" />
              <span>Dừng</span>
            </button>
          ) : (
            <button
              type="submit"
              disabled={!input.trim()}
              className="inline-flex h-10 shrink-0 items-center gap-1.5 rounded-xl bg-indigo-600 px-4 text-sm font-semibold text-white transition hover:bg-indigo-700 disabled:cursor-not-allowed disabled:opacity-50"
            >
              <Send className="h-4 w-4" aria-hidden="true" />
              <span>Gửi</span>
            </button>
          )}
        </div>
      </form>
    </section>
  );
}
