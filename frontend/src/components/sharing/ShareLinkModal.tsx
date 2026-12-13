/** Modal for creating, copying (once), listing, and revoking secure `/r/{token}` share links. */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import { Check, Copy, Link2, Lock, ShieldCheck, Trash2, X } from "lucide-react";
import { type FormEvent, type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { createShareLink, listShareLinks, revokeShareLink } from "../../lib/sharingApi";
import type { ShareLinkCreateResponse } from "../../schemas/sharing";

interface ShareLinkModalProps {
  documentId: string;
  documentVersionId?: string | null;
  onClose: () => void;
}

export function ShareLinkModal({
  documentId,
  documentVersionId,
  onClose,
}: ShareLinkModalProps): ReactNode {
  const { t } = useTranslation("developer");
  const qc = useQueryClient();

  const [expiresInDays, setExpiresInDays] = useState(7);
  const [maxViewsRaw, setMaxViewsRaw] = useState("");
  const [password, setPassword] = useState("");
  const [anonymizeAuthor, setAnonymizeAuthor] = useState(true);
  const [includeSimilarity, setIncludeSimilarity] = useState(true);
  const [createdLink, setCreatedLink] = useState<ShareLinkCreateResponse | null>(null);
  const [copied, setCopied] = useState(false);

  const linksQuery = useQuery({
    queryKey: ["share-links", documentId],
    queryFn: () => listShareLinks(documentId),
  });

  const createMutation = useMutation({
    mutationFn: () =>
      createShareLink(documentId, {
        document_version_id: documentVersionId ?? null,
        expires_in_days: expiresInDays,
        max_views: maxViewsRaw.trim() ? Number(maxViewsRaw.trim()) : null,
        password: password.trim() ? password.trim() : null,
        anonymize_author: anonymizeAuthor,
        include_similarity: includeSimilarity,
      }),
    onSuccess: (res) => {
      setCreatedLink(res);
      setPassword("");
      void qc.invalidateQueries({ queryKey: ["share-links", documentId] });
    },
  });

  const revokeMutation = useMutation({
    mutationFn: (shareId: string) => revokeShareLink(documentId, shareId),
    onSuccess: () => {
      void qc.invalidateQueries({ queryKey: ["share-links", documentId] });
    },
  });

  const handleSubmit = (e: FormEvent): void => {
    e.preventDefault();
    createMutation.mutate();
  };

  const handleCopy = async (text: string): Promise<void> => {
    try {
      await navigator.clipboard.writeText(text);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      // Clipboard API unavailable in restricted context
    }
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="share-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
    >
      <div className="max-h-[90vh] w-full max-w-xl overflow-y-auto rounded-2xl border border-slate-200 bg-white p-6 shadow-2xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-start justify-between gap-4">
          <div className="flex items-center gap-2.5">
            <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-blue-50 text-blue-600 dark:bg-blue-950/50 dark:text-blue-400">
              <Link2 className="h-5 w-5" aria-hidden="true" />
            </div>
            <div>
              <h2
                id="share-modal-title"
                className="text-lg font-semibold text-slate-900 dark:text-white"
              >
                {t("shareModal.title")}
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                {t("shareModal.subtitle")}
              </p>
            </div>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("shareModal.close")}
            className="rounded-lg p-1.5 text-slate-400 hover:bg-slate-100 hover:text-slate-700 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {createdLink && (
          <div className="mt-4 rounded-xl border border-emerald-200 bg-emerald-50 p-4 dark:border-emerald-900/60 dark:bg-emerald-950/30">
            <p className="text-xs font-semibold text-emerald-800 dark:text-emerald-300">
              {t("shareModal.createdTitle")}
            </p>
            <div className="mt-2 flex items-center gap-2">
              <code className="flex-1 truncate rounded-lg border border-emerald-200 bg-white px-3 py-2 text-xs text-slate-800 dark:border-emerald-900 dark:bg-slate-950 dark:text-slate-200">
                {createdLink.share_url}
              </code>
              <button
                type="button"
                onClick={() => void handleCopy(createdLink.share_url)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-2 text-xs font-medium text-white hover:bg-emerald-700"
              >
                {copied ? (
                  <Check className="h-3.5 w-3.5" aria-hidden="true" />
                ) : (
                  <Copy className="h-3.5 w-3.5" aria-hidden="true" />
                )}
                {copied ? t("apiKeys.copied") : t("apiKeys.copyButton")}
              </button>
            </div>
          </div>
        )}

        <form onSubmit={handleSubmit} className="mt-5 space-y-4">
          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor="share-expires"
                className="block text-xs font-medium text-slate-700 dark:text-slate-300"
              >
                {t("shareModal.expiresLabel")}
              </label>
              <input
                id="share-expires"
                type="number"
                min={1}
                max={90}
                value={expiresInDays}
                onChange={(e) => setExpiresInDays(Number(e.target.value) || 7)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
            <div>
              <label
                htmlFor="share-max-views"
                className="block text-xs font-medium text-slate-700 dark:text-slate-300"
              >
                {t("shareModal.maxViewsLabel")}
              </label>
              <input
                id="share-max-views"
                type="number"
                min={1}
                max={10000}
                value={maxViewsRaw}
                onChange={(e) => setMaxViewsRaw(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
          </div>

          <div>
            <label
              htmlFor="share-password"
              className="block text-xs font-medium text-slate-700 dark:text-slate-300"
            >
              {t("shareModal.passwordLabel")}
            </label>
            <input
              id="share-password"
              type="password"
              minLength={6}
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
          </div>

          <div className="space-y-2">
            <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={anonymizeAuthor}
                onChange={(e) => setAnonymizeAuthor(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              {t("shareModal.anonymizeLabel")}
            </label>
            <label className="flex items-center gap-2 text-sm text-slate-700 dark:text-slate-300">
              <input
                type="checkbox"
                checked={includeSimilarity}
                onChange={(e) => setIncludeSimilarity(e.target.checked)}
                className="h-4 w-4 rounded border-slate-300 text-blue-600"
              />
              {t("shareModal.includeSimilarityLabel")}
            </label>
          </div>

          <button
            type="submit"
            disabled={createMutation.isPending}
            className="w-full rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-700 disabled:opacity-60"
          >
            {t("shareModal.createButton")}
          </button>
        </form>

        <div className="mt-6 border-t border-slate-200 pt-4 dark:border-slate-800">
          <h3 className="text-xs font-semibold uppercase tracking-wider text-slate-500 dark:text-slate-400">
            {t("shareModal.activeLinksTitle")}
          </h3>
          {!linksQuery.data?.items.length ? (
            <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
              {t("shareModal.empty")}
            </p>
          ) : (
            <ul className="mt-3 space-y-2">
              {linksQuery.data.items.map((item) => (
                <li
                  key={item.id}
                  className="flex items-center justify-between gap-3 rounded-xl border border-slate-200 px-3 py-2.5 text-xs dark:border-slate-800"
                >
                  <div className="space-y-1">
                    <div className="flex flex-wrap items-center gap-1.5">
                      <span className="font-medium text-slate-800 dark:text-slate-200">
                        {item.max_views
                          ? t("shareModal.viewsLimit", {
                              count: item.view_count,
                              max: item.max_views,
                            })
                          : t("shareModal.viewsCount", { count: item.view_count })}
                      </span>
                      {item.has_password && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-medium text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                          <Lock className="h-3 w-3" aria-hidden="true" />
                          {t("shareModal.passwordProtected")}
                        </span>
                      )}
                      {item.anonymize_author && (
                        <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2 py-0.5 text-[11px] font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                          <ShieldCheck className="h-3 w-3" aria-hidden="true" />
                          {t("shareModal.anonymized")}
                        </span>
                      )}
                    </div>
                    <p className="text-[11px] text-slate-500 dark:text-slate-400">
                      {new Date(item.expires_at).toLocaleString()}
                    </p>
                  </div>

                  {item.revoked_at ? (
                    <span className="rounded-full bg-rose-100 px-2 py-0.5 text-[11px] font-medium text-rose-700 dark:bg-rose-950/60 dark:text-rose-300">
                      {t("shareModal.revoked")}
                    </span>
                  ) : (
                    <button
                      type="button"
                      onClick={() => revokeMutation.mutate(item.id)}
                      disabled={revokeMutation.isPending}
                      className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2.5 py-1 text-xs font-medium text-rose-600 hover:bg-rose-50 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                      {t("shareModal.revoke")}
                    </button>
                  )}
                </li>
              ))}
            </ul>
          )}
        </div>
      </div>
    </div>
  );
}
