/** Localized 403 Forbidden, 404 Not Found, and 500 Unexpected Error pages (S00). */

import { AlertOctagon, FileQuestion, ShieldAlert } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";

export function ForbiddenPage(): ReactNode {
  const { t } = useTranslation("errors");
  return (
    <section
      aria-labelledby="err-403-title"
      className="mx-auto my-12 max-w-md rounded-xl border border-slate-200 bg-white p-8 text-center shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-amber-100 text-amber-700 dark:bg-amber-950 dark:text-amber-300">
        <ShieldAlert className="h-6 w-6" aria-hidden="true" />
      </div>
      <p className="mt-4 text-xs font-semibold uppercase tracking-wider text-amber-700 dark:text-amber-400">
        {t("pages.forbiddenBadge")}
      </p>
      <h1 id="err-403-title" className="mt-1 text-xl font-bold text-slate-900 dark:text-white">
        {t("pages.forbiddenTitle")}
      </h1>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
        {t("pages.forbiddenDescription")}
      </p>
      <Link
        to="/dashboard"
        className="mt-6 inline-flex items-center justify-center rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700"
      >
        {t("pages.backToDashboard")}
      </Link>
    </section>
  );
}

export function NotFoundPage(): ReactNode {
  const { t } = useTranslation("errors");
  return (
    <section
      aria-labelledby="err-404-title"
      className="mx-auto my-12 max-w-md rounded-xl border border-slate-200 bg-white p-8 text-center shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-slate-100 text-slate-700 dark:bg-slate-800 dark:text-slate-300">
        <FileQuestion className="h-6 w-6" aria-hidden="true" />
      </div>
      <p className="mt-4 text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
        {t("pages.notFoundBadge")}
      </p>
      <h1 id="err-404-title" className="mt-1 text-xl font-bold text-slate-900 dark:text-white">
        {t("pages.notFoundTitle")}
      </h1>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
        {t("pages.notFoundDescription")}
      </p>
      <Link
        to="/"
        className="mt-6 inline-flex items-center justify-center rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white transition hover:bg-indigo-700"
      >
        {t("pages.backToHome")}
      </Link>
    </section>
  );
}

export function ServerErrorPage({ onRetry }: { onRetry?: () => void }): ReactNode {
  const { t } = useTranslation("errors");
  const { t: tc } = useTranslation("common");
  return (
    <section
      role="alert"
      aria-labelledby="err-500-title"
      className="mx-auto my-12 max-w-md rounded-xl border border-rose-200 bg-white p-8 text-center shadow-xs dark:border-rose-900 dark:bg-slate-900"
    >
      <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-full bg-rose-100 text-rose-700 dark:bg-rose-950 dark:text-rose-300">
        <AlertOctagon className="h-6 w-6" aria-hidden="true" />
      </div>
      <p className="mt-4 text-xs font-semibold uppercase tracking-wider text-rose-700 dark:text-rose-400">
        {t("pages.serverBadge")}
      </p>
      <h1 id="err-500-title" className="mt-1 text-xl font-bold text-slate-900 dark:text-white">
        {t("pages.serverTitle")}
      </h1>
      <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
        {t("pages.serverDescription")}
      </p>
      <div className="mt-6 flex items-center justify-center gap-3">
        {onRetry && (
          <button
            type="button"
            onClick={onRetry}
            className="rounded-xl border border-slate-300 px-4 py-2 text-sm font-semibold text-slate-800 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
          >
            {tc("actions.retry")}
          </button>
        )}
        <Link
          to="/dashboard"
          className="rounded-xl bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-700"
        >
          {t("pages.serverDashboardBtn")}
        </Link>
      </div>
    </section>
  );
}
