/** Public read-only Secure Shared Report page (`/r/:token`, Stitch S12). */

import { useMutation, useQuery } from "@tanstack/react-query";
import { AlertTriangle, Lock, ShieldCheck } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";
import { fetchPublicReport, unlockPublicReport } from "../lib/sharingApi";
import type { PublicReportData } from "../schemas/sharing";

export function PublicReportPage(): ReactNode {
  const { token = "" } = useParams();
  const { t } = useTranslation(["developer", "errors"]);

  const [password, setPassword] = useState("");
  const [unlockedReport, setUnlockedReport] = useState<PublicReportData | null>(null);
  const [passwordError, setPasswordError] = useState<string | null>(null);

  const reportQuery = useQuery({
    queryKey: ["public-report", token],
    queryFn: () => fetchPublicReport(token),
    enabled: Boolean(token),
    retry: false,
  });

  const unlockMutation = useMutation({
    mutationFn: () => unlockPublicReport(token, password),
    onSuccess: (res) => {
      setPasswordError(null);
      setUnlockedReport(res.report);
    },
    onError: () => {
      setPasswordError(t("codes.SHARE_PASSWORD_INVALID", { ns: "errors" }));
    },
  });

  const handleUnlock = (e: FormEvent): void => {
    e.preventDefault();
    unlockMutation.mutate();
  };

  const report = unlockedReport ?? reportQuery.data?.report ?? null;

  if (reportQuery.isLoading) {
    return (
      <main className="mx-auto max-w-3xl px-4 py-12">
        <div role="status" className="h-48 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
      </main>
    );
  }

  if (reportQuery.isError) {
    return (
      <main className="mx-auto max-w-xl px-4 py-16 text-center">
        <div className="rounded-2xl border border-slate-200 bg-white p-8 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <AlertTriangle className="mx-auto h-10 w-10 text-amber-500" aria-hidden="true" />
          <h1 className="mt-4 text-xl font-bold text-slate-900 dark:text-white">
            {t("publicReport.unavailableTitle")}
          </h1>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            {t("publicReport.unavailableDesc")}
          </p>
        </div>
      </main>
    );
  }

  if (reportQuery.data?.password_required && !report) {
    return (
      <main className="mx-auto max-w-md px-4 py-16">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex h-11 w-11 items-center justify-center rounded-xl bg-amber-50 text-amber-600 dark:bg-amber-950/50 dark:text-amber-400">
            <Lock className="h-5 w-5" aria-hidden="true" />
          </div>
          <h1 className="mt-4 text-lg font-bold text-slate-900 dark:text-white">
            {t("publicReport.passwordHeading")}
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            {t("publicReport.passwordDesc")}
          </p>
          <form onSubmit={handleUnlock} className="mt-5 space-y-4">
            <div>
              <label
                htmlFor="public-report-password"
                className="block text-xs font-medium text-slate-700 dark:text-slate-300"
              >
                {t("publicReport.passwordLabel")}
              </label>
              <input
                id="public-report-password"
                type="password"
                required
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            {passwordError && (
              <p role="alert" className="text-xs font-medium text-rose-600 dark:text-rose-400">
                {passwordError}
              </p>
            )}
            <button
              type="submit"
              disabled={unlockMutation.isPending}
              className="w-full rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
            >
              {t("publicReport.unlockButton")}
            </button>
          </form>
        </div>
      </main>
    );
  }

  if (!report) {
    return null;
  }

  return (
    <main className="mx-auto max-w-4xl space-y-6 px-4 py-8">
      <header className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <div className="inline-flex items-center gap-1.5 rounded-full bg-blue-50 px-3 py-1 text-xs font-semibold text-blue-700 dark:bg-blue-950/60 dark:text-blue-300">
          <ShieldCheck className="h-3.5 w-3.5" aria-hidden="true" />
          {t("publicReport.badge")}
        </div>
        <h1 className="mt-3 text-2xl font-bold text-slate-900 dark:text-white">{report.title}</h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          {report.document_ref} ·{" "}
          {report.author_display ?? t("publicReport.authorHidden")}
        </p>
      </header>

      <section className="grid grid-cols-1 gap-4 md:grid-cols-2">
        <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {t("publicReport.aiAxisTitle")}
          </h2>
          <p className="mt-2 text-4xl font-extrabold text-slate-900 dark:text-white">
            {report.ai_probability !== null && report.ai_probability !== undefined
              ? `${report.ai_probability.toFixed(1)}%`
              : t("publicReport.noData")}
          </p>
          {report.ai_confidence !== null && report.ai_confidence !== undefined && (
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t("publicReport.confidence", { value: report.ai_confidence.toFixed(0) })}
            </p>
          )}
        </div>

        {report.similarity_included && (
          <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
            <h2 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
              {t("publicReport.similarityAxisTitle")}
            </h2>
            <p className="mt-2 text-4xl font-extrabold text-slate-900 dark:text-white">
              {report.similarity_score !== null && report.similarity_score !== undefined
                ? `${report.similarity_score.toFixed(1)}%`
                : t("publicReport.noData")}
            </p>
          </div>
        )}
      </section>

      {report.ai_explanation && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            {t("publicReport.summaryTitle")}
          </h2>
          <p className="mt-2 text-sm leading-relaxed text-slate-700 dark:text-slate-300">
            {report.ai_explanation}
          </p>
        </section>
      )}

      {report.signals.length > 0 && (
        <section className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs dark:border-slate-800 dark:bg-slate-900">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            {t("publicReport.signalsTitle")}
          </h2>
          <ul className="mt-3 divide-y divide-slate-100 dark:divide-slate-800">
            {report.signals.map((sig) => (
              <li key={sig.code} className="flex items-center justify-between py-2 text-sm">
                <span className="font-mono text-xs text-slate-700 dark:text-slate-300">
                  {sig.label}
                </span>
                <span className="text-xs font-semibold text-slate-900 dark:text-white">
                  {sig.severity}
                  {sig.score !== null && sig.score !== undefined ? ` · ${sig.score.toFixed(2)}` : ""}
                </span>
              </li>
            ))}
          </ul>
        </section>
      )}

      <footer className="rounded-xl border border-amber-200 bg-amber-50 p-4 text-xs text-amber-900 dark:border-amber-900/60 dark:bg-amber-950/30 dark:text-amber-200">
        {report.disclaimer}
      </footer>
    </main>
  );
}
