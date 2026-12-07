/**
 * Stitch S07 - Notifications Inbox & Email Preferences Page (`/notifications`).
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { Bell, Check, CheckCheck, ExternalLink } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useNavigate } from "react-router-dom";
import { NotificationPrefsPanel } from "../components/notifications/NotificationPrefsPanel";
import { useRealtime } from "../components/realtime/RealtimeContext";
import { getActiveLocale } from "../i18n";
import { listNotifications } from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";

const PAGE_LIMIT = 20;

export function NotificationsPage(): ReactNode {
  const { t } = useTranslation(["notifications", "common"]);
  const locale = getActiveLocale();
  const navigate = useNavigate();
  const { isAuthenticated } = useAuth();
  const queryClient = useQueryClient();
  const { markRead, markAllRead } = useRealtime();

  const [unreadOnly, setUnreadOnly] = useState(false);
  const [page, setPage] = useState(0);

  const inboxQuery = useQuery({
    queryKey: ["notifications", "inbox", { unreadOnly, page }],
    queryFn: () =>
      listNotifications({
        unread_only: unreadOnly,
        limit: PAGE_LIMIT,
        offset: page * PAGE_LIMIT,
      }),
    enabled: isAuthenticated,
    retry: false,
  });

  const items = inboxQuery.data?.items ?? [];
  const total = inboxQuery.data?.total ?? 0;
  const unreadCount = inboxQuery.data?.unread_count ?? 0;
  const totalPages = Math.max(1, Math.ceil(total / PAGE_LIMIT));

  const formatDate = (iso: string): string => {
    try {
      return new Intl.DateTimeFormat(locale === "vi" ? "vi-VN" : "en-US", {
        dateStyle: "medium",
        timeStyle: "short",
      }).format(new Date(iso));
    } catch {
      return iso;
    }
  };

  const handleMarkSingle = async (id: string): Promise<void> => {
    await markRead(id);
    await queryClient.invalidateQueries({ queryKey: ["notifications", "inbox"] });
  };

  const handleMarkAll = async (): Promise<void> => {
    await markAllRead();
    await queryClient.invalidateQueries({ queryKey: ["notifications", "inbox"] });
  };

  return (
    <div className="mx-auto flex max-w-6xl flex-col gap-gutter-lg pb-12">
      <header className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <Bell className="h-5 w-5 text-light-primary dark:text-dark-primary" aria-hidden="true" />
            <h1 className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface">
              {t("inbox.title", { ns: "notifications" })}
            </h1>
          </div>
          <p className="mt-1 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("inbox.subtitle", { ns: "notifications" })}
          </p>
        </div>

        <button
          type="button"
          disabled={unreadCount === 0}
          onClick={() => void handleMarkAll()}
          className="inline-flex items-center gap-2 rounded border border-light-outline-variant bg-light-surface px-3.5 py-2 font-label text-label-md text-light-on-surface transition hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
        >
          <CheckCheck className="h-4 w-4" aria-hidden="true" />
          <span>{t("inbox.markAllRead", { ns: "notifications" })}</span>
        </button>
      </header>

      <div className="grid gap-gutter-lg lg:grid-cols-[1.35fr_1fr]">
        {/* Left: Notification Inbox */}
        <section className="flex flex-col gap-4 rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
          <div className="flex flex-wrap items-center justify-between gap-3 border-b border-light-outline-variant pb-3 dark:border-dark-outline-variant">
            <div className="flex items-center gap-2">
              <button
                type="button"
                onClick={() => {
                  setUnreadOnly(false);
                  setPage(0);
                }}
                className={`rounded px-3 py-1.5 font-label text-label-md transition ${
                  !unreadOnly
                    ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                }`}
              >
                {t("inbox.filterAll", { ns: "notifications" })}
              </button>
              <button
                type="button"
                onClick={() => {
                  setUnreadOnly(true);
                  setPage(0);
                }}
                className={`rounded px-3 py-1.5 font-label text-label-md transition ${
                  unreadOnly
                    ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
                }`}
              >
                {t("inbox.filterUnread", { ns: "notifications" })} ({unreadCount})
              </button>
            </div>
            <span className="font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("inbox.unreadBadge", { ns: "notifications", count: unreadCount })}
            </span>
          </div>

          {items.length === 0 ? (
            <p className="py-12 text-center font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("inbox.empty", { ns: "notifications" })}
            </p>
          ) : (
            <ul className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
              {items.map((item) => {
                const isUnread = !item.read_at;
                return (
                  <li
                    key={item.id}
                    className={`flex items-start justify-between gap-3 py-3.5 ${
                      isUnread
                        ? "rounded-sm bg-light-primary-container/10 px-3 dark:bg-dark-primary-container/10"
                        : "px-1"
                    }`}
                  >
                    <div className="min-w-0 flex-1 space-y-1">
                      <div className="flex items-center gap-2">
                        {isUnread && (
                          <span
                            title={t("inbox.unreadDot", { ns: "notifications" })}
                            className="h-2 w-2 shrink-0 rounded-full bg-light-primary dark:bg-dark-primary"
                          />
                        )}
                        <h2 className="font-title text-title-sm text-light-on-surface dark:text-dark-on-surface">
                          {item.title}
                        </h2>
                      </div>
                      <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                        {item.body}
                      </p>
                      <p className="font-mono text-mono-sm text-light-on-surface-variant/80 dark:text-dark-on-surface-variant/80">
                        {formatDate(item.created_at)}
                      </p>
                    </div>

                    <div className="flex shrink-0 items-center gap-1.5">
                      {isUnread && (
                        <button
                          type="button"
                          onClick={() => void handleMarkSingle(item.id)}
                          aria-label={t("inbox.markReadAria", { ns: "notifications" })}
                          className="rounded border border-light-outline-variant p-1.5 text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface-variant"
                        >
                          <Check className="h-3.5 w-3.5" aria-hidden="true" />
                        </button>
                      )}
                      {item.link_path?.startsWith("/") && (
                        <button
                          type="button"
                          onClick={() => {
                            if (isUnread) void handleMarkSingle(item.id);
                            navigate(item.link_path as string);
                          }}
                          aria-label={t("actions.view", { ns: "common" })}
                          className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm text-light-primary transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-primary"
                        >
                          <span>{t("actions.view", { ns: "common" })}</span>
                          <ExternalLink className="h-3 w-3" aria-hidden="true" />
                        </button>
                      )}
                    </div>
                  </li>
                );
              })}
            </ul>
          )}

          {total > PAGE_LIMIT && (
            <div className="flex items-center justify-between border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
              <button
                type="button"
                disabled={page === 0}
                onClick={() => setPage((p) => Math.max(0, p - 1))}
                className="rounded border border-light-outline-variant px-3 py-1 font-label text-label-sm disabled:opacity-40 dark:border-dark-outline-variant"
              >
                {t("actions.prev", { ns: "common" })}
              </button>
              <span className="font-mono text-mono-sm tabular-nums text-light-on-surface-variant">
                {page + 1} / {totalPages}
              </span>
              <button
                type="button"
                disabled={page + 1 >= totalPages}
                onClick={() => setPage((p) => p + 1)}
                className="rounded border border-light-outline-variant px-3 py-1 font-label text-label-sm disabled:opacity-40 dark:border-dark-outline-variant"
              >
                {t("actions.next", { ns: "common" })}
              </button>
            </div>
          )}
        </section>

        {/* Right: Email & Digest Preferences */}
        <NotificationPrefsPanel />
      </div>
    </div>
  );
}
