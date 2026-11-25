/**
 * Safe Markdown renderer for LLM/chatbot output.
 * NEVER enables raw HTML (no rehype-raw, no dangerouslySetInnerHTML),
 * applies rehype-sanitize and strict URL scheme allowlisting.
 */

import type { ReactNode } from "react";
import Markdown from "react-markdown";
import rehypeSanitize from "rehype-sanitize";

const ALLOWED_PROTOCOLS = new Set(["http:", "https:", "mailto:"]);

export function sanitizeLinkUrl(rawUrl: string): string {
  const trimmed = rawUrl.trim();
  if (!trimmed) return "";
  try {
    const parsed = new URL(trimmed, "https://aidetector.invalid");
    if (!ALLOWED_PROTOCOLS.has(parsed.protocol.toLowerCase())) {
      return "";
    }
    return trimmed;
  } catch {
    return "";
  }
}

export function SafeMarkdown({ content }: { content: string }): ReactNode {
  return (
    <div className="space-y-2 text-sm leading-relaxed text-slate-800 dark:text-slate-100">
      <Markdown
        rehypePlugins={[rehypeSanitize]}
        urlTransform={sanitizeLinkUrl}
        components={{
          a: ({ href, children }) => {
            const safeHref = href ? sanitizeLinkUrl(href) : "";
            if (!safeHref) {
              return <span className="underline decoration-dotted">{children}</span>;
            }
            return (
              <a
                href={safeHref}
                target="_blank"
                rel="noopener noreferrer nofollow"
                className="font-medium text-indigo-700 underline hover:text-indigo-900 dark:text-indigo-300 dark:hover:text-indigo-100"
              >
                {children}
              </a>
            );
          },
          ul: ({ children }) => <ul className="list-disc space-y-1 pl-5">{children}</ul>,
          ol: ({ children }) => <ol className="list-decimal space-y-1 pl-5">{children}</ol>,
          code: ({ children }) => (
            <code className="rounded bg-slate-200/80 px-1 py-0.5 font-mono text-xs dark:bg-slate-800">
              {children}
            </code>
          ),
          pre: ({ children }) => (
            <pre className="overflow-x-auto rounded-lg bg-slate-200/70 p-2.5 font-mono text-xs dark:bg-slate-800">
              {children}
            </pre>
          ),
        }}
      >
        {content}
      </Markdown>
    </div>
  );
}
