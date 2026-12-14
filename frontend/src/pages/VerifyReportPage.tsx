/** Public PDF QR Verification page (`/verify/:code`, Stitch S12). */

import { useQuery } from "@tanstack/react-query";
import { AlertTriangle, CheckCircle2, Clock, QrCode } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { useParams } from "react-router-dom";
import { verifyPublicPdfCode } from "../lib/sharingApi";

export function VerifyReportPage(): ReactNode {
  const { code = "" } = useParams();
  const { t } = useTranslation("developer");

  const verifyQuery = useQuery({
    queryKey: ["public-verify", code],
    queryFn: () => verifyPublicPdfCode(code),
    enabled: Boolean(code),
    retry: false,
  });

  if (verifyQuery.isLoading) {
    return (
      <main className="mx-auto max-w-xl px-4 py-16">
        <div role="status" className="h-56 animate-pulse rounded-2xl bg-slate-200 dark:bg-slate-800" />
      </main>
    );
  }

  const data = verifyQuery.data;
  const status = data?.status ?? "invalid";

  return (
    <main className="mx-auto max-w-xl px-4 py-12">
      <div className="rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="inline-flex items-center gap-1.5 rounded-full bg-slate-100 px-3 py-1 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
          <QrCode className="h-3.5 w-3.5" aria-hidden="true" />
          {t("verifyPage.badge")}
        </div>

        <div className="mt-5 flex items-start gap-3">
          {status === "valid" && (
            <CheckCircle2 className="h-8 w-8 shrink-0 text-emerald-600" aria-hidden="true" />
          )}
          {status === "expired" && (
            <Clock className="h-8 w-8 shrink-0 text-amber-500" aria-hidden="true" />
          )}
          {status === "invalid" && (
            <AlertTriangle className="h-8 w-8 shrink-0 text-rose-600" aria-hidden="true" />
          )}
          <div>
            <h1 className="text-xl font-bold text-slate-900 dark:text-white">
              {status === "valid"
                ? t("verifyPage.validTitle")
                : status === "expired"
                  ? t("verifyPage.expiredTitle")
                  : t("verifyPage.invalidTitle")}
            </h1>
            <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
              {status === "valid"
                ? t("verifyPage.validDesc")
                : status === "expired"
                  ? t("verifyPage.expiredDesc")
                  : t("verifyPage.invalidDesc")}
            </p>
          </div>
        </div>

        {data && status !== "invalid" && (
          <dl className="mt-6 space-y-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-sm dark:border-slate-800 dark:bg-slate-950/60">
            <div className="flex justify-between gap-2">
              <dt className="text-slate-500 dark:text-slate-400">{t("verifyPage.docRef")}</dt>
              <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                {data.document_ref_short}
              </dd>
            </div>
            {data.exported_at && (
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500 dark:text-slate-400">{t("verifyPage.exportedAt")}</dt>
                <dd className="text-slate-900 dark:text-white">
                  {new Date(data.exported_at).toLocaleString()}
                </dd>
              </div>
            )}
            {data.ai_probability !== null && (
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500 dark:text-slate-400">{t("verifyPage.aiScore")}</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  {data.ai_probability.toFixed(1)}%
                </dd>
              </div>
            )}
            {data.similarity_score !== null && (
              <div className="flex justify-between gap-2">
                <dt className="text-slate-500 dark:text-slate-400">
                  {t("verifyPage.similarityScore")}
                </dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  {data.similarity_score.toFixed(1)}%
                </dd>
              </div>
            )}
            {data.pdf_sha256 && (
              <div className="pt-2 border-t border-slate-200 dark:border-slate-800">
                <dt className="text-xs text-slate-500 dark:text-slate-400">
                  {t("verifyPage.sha256Label")}
                </dt>
                <dd className="mt-1 break-all font-mono text-xs text-slate-800 dark:text-slate-200">
                  {data.pdf_sha256}
                </dd>
              </div>
            )}
          </dl>
        )}
      </div>
    </main>
  );
}
