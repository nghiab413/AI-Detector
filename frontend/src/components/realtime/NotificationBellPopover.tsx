/**
 * Stitch S07 - Notification Bell Button & Popover Dropdown inside Topbar.
 * Displays live unread counter, latest alerts, mark-as-read & mark-all-read actions.
 */

import { Bell, CheckCheck } from "lucide-react";
import { type ReactNode, useEffect, useRef } from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate } from "react-router-dom";
import { getActiveLocale } from "../../i18n";
import { useRealtime } from "./RealtimeContext";

export function NotificationBellPopover(): ReactNode {
  const { t } = useTranslation(["notifications", "common"]);
  const locale = getActiveLocale();
  const navigate = useNavigate();
  const { notifications, unreadCount, bellOpen, setBellOpen, markRead, markAllRead } =
    useRealtime();
  const containerRef = useRef<HTMLDivElement | null>(null);

  useEffect(() => {
    if (!bellOpen) return;
    const handleOutside = (event: MouseEvent): void => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setBellOpen(false);
      }
    };
    const handleEsc = (event: KeyboardEvent): void => {
      if (event.key === "Escape") setBellOpen(false);
    };
    document.addEventListener("mousedown", handleOutside);
    window.addEventListener("keydown", handleEsc);
    return () => {
      document.removeEventListener("mousedown", handleOutside);
      window.removeEventListener("keydown", handleEsc);
    };
  }, [bellOpen, setBellOpen]);

  const formatTime = (iso: string): string => {
    try {
      return new Intl.DateTimeFormat(locale === "vi" ? "vi-VN" : "en-US", {
        month: "short",
        day: "numeric",
        hour: "2-digit",
        minute: "2-digit",
      }).format(new Date(iso));
    } catch {
      return iso;
    }
  };

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setBellOpen(!bellOpen)}
        aria-expanded={bellOpen}
        aria-haspopup="true"
        aria-label={t("shell.notificationsAria", { ns: "common" })}
        title={t("shell.notificationsTitle", { ns: "common" })}
        className="relative inline-flex h-9 w-9 items-center justify-center rounded border border-light-outline-variant text-light-on-surface-variant transition hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low"
      >
        <Bell className="h-4 w-4" aria-hidden="true" />
        {unreadCount > 0 ? (
          <span
            aria-label={t("inbox.unreadBadge", { ns: "notifications", count: unreadCount })}
            className="absolute -top-1.5 -right-1.5 inline-flex min-w-4 items-center justify-center rounded-full bg-error px-1 font-label text-label-sm leading-4 text-white tabular-nums"
          >
            {unreadCount > 99 ? "99+" : unreadCount}
          </span>
        ) : (
          <span className="sr-only">{t("shell.noNewNotifications", { ns: "common" })}</span>
        )}
      </button>

      {bellOpen && (
        <section
          aria-label={t("inbox.dropdownTitle", { ns: "notifications" })}
          className="absolute right-0 z-50 mt-2 w-80 overflow-hidden rounded-md border border-light-outline-variant bg-light-surface shadow-xl sm:w-96 dark:border-dark-outline-variant dark:bg-dark-surface"
        >
          <div className="flex items-center justify-between border-b border-light-outline-variant px-4 py-3 dark:border-dark-outline-variant">
            <div className="flex items-center gap-2">
              <h3 className="font-title text-title-sm text-light-on-surface dark:text-dark-on-surface">
                {t("inbox.dropdownTitle", { ns: "notifications" })}
              </h3>
              {unreadCount > 0 && (
                <span className="rounded-full bg-light-primary-container px-2 py-0.5 font-label text-label-sm text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container">
                  {unreadCount}
                </span>
              )}
            </div>
            <button
              type="button"
              onClick={() => void markAllRead()}
              disabled={unreadCount === 0}
              className="inline-flex items-center gap-1 font-label text-label-sm text-light-primary transition hover:underline disabled:opacity-40 dark:text-dark-primary"
            >
              <CheckCheck className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("inbox.markAllRead", { ns: "notifications" })}</span>
            </button>
          </div>

          <div className="max-h-80 overflow-y-auto">
            {notifications.length === 0 ? (
              <p className="px-4 py-8 text-center font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                {t("inbox.empty", { ns: "notifications" })}
              </p>
            ) : (
              <ul className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
                {notifications.slice(0, 8).map((item) => {
                  const isUnread = !item.read_at;
                  return (
                    <li
                      key={item.id}
                      className={
                        isUnread
                          ? "bg-light-primary-container/15 dark:bg-dark-primary-container/10"
                          : undefined
                      }
                    >
                      <button
                        type="button"
                        onClick={() => {
                          if (isUnread) void markRead(item.id);
                          setBellOpen(false);
                          if (item.link_path?.startsWith("/")) {
                            navigate(item.link_path);
                          }
                        }}
                        className="flex w-full items-start gap-2.5 px-4 py-3 text-left transition hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
                      >
                        <span
                          className={`mt-1.5 h-2 w-2 shrink-0 rounded-full ${
                            isUnread ? "bg-light-primary dark:bg-dark-primary" : "bg-transparent"
                          }`}
                          aria-hidden="true"
                        />
                        <div className="min-w-0 flex-1">
                          <p className="truncate font-title text-title-sm text-light-on-surface dark:text-dark-on-surface">
                            {item.title}
                          </p>
                          <p className="mt-0.5 line-clamp-2 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                            {item.body}
                          </p>
                          <p className="mt-1 font-mono text-mono-sm text-light-on-surface-variant/80 dark:text-dark-on-surface-variant/80">
                            {formatTime(item.created_at)}
                          </p>
                        </div>
                      </button>
                    </li>
                  );
                })}
              </ul>
            )}
          </div>

          <div className="border-t border-light-outline-variant bg-light-surface-container-low px-4 py-2.5 text-center dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <Link
              to="/notifications"
              onClick={() => setBellOpen(false)}
              className="font-label text-label-md text-light-primary hover:underline dark:text-dark-primary"
            >
              {t("inbox.viewAll", { ns: "notifications" })}
            </Link>
          </div>
        </section>
      )}
    </div>
  );
}
