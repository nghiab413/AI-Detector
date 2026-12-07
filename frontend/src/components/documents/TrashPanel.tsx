/**
 * Stitch S06 Trash & Permanent Purge Confirmation View (`role="alertdialog"`).
 * Shows retention countdown (`purge_after`) and handles Restore & Purge actions safely.
 */

import { AlertTriangle, RotateCcw, Trash2 } from "lucide-react";
import { type ReactNode, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatBytes } from "../../i18n/vi";
import type { DocumentOut } from "../../schemas/api";

interface TrashPanelProps {
  items: readonly DocumentOut[];
  retentionDays: number;
  loading: boolean;
  canRestore: (doc: DocumentOut) => boolean;
  canPurge: boolean;
  onRestore: (docId: string) => Promise<void>;
  onPurge: (docId: string) => Promise<void>;
  onPurgeAll: () => Promise<void>;
}

function calcDaysRemaining(purgeAfterIso: string | null): number {
  if (!purgeAfterIso) return 0;
  const diffMs = Date.parse(purgeAfterIso) - Date.now();
  return Math.max(0, Math.ceil(diffMs / 86_400_000));
}

export function TrashPanel({
  items,
  retentionDays,
  loading,
  canRestore,
  canPurge,
  onRestore,
  onPurge,
  onPurgeAll,
}: TrashPanelProps): ReactNode {
  const { t } = useTranslation(["documents", "common"]);
  const [confirmDoc, setConfirmDoc] = useState<DocumentOut | null>(null);
  const [confirmAll, setConfirmAll] = useState(false);
  const [busy, setBusy] = useState(false);

  const handleConfirmSinglePurge = async (): Promise<void> => {
    if (!confirmDoc) return;
    setBusy(true);
    try {
      await onPurge(confirmDoc.id);
      setConfirmDoc(null);
    } finally {
      setBusy(false);
    }
  };

  const handleConfirmEmptyTrash = async (): Promise<void> => {
    setBusy(true);
    try {
      await onPurgeAll();
      setConfirmAll(false);
    } finally {
      setBusy(false);
    }
  };

  return (
    <div className="space-y-4">
      <div
        role="status"
        className="flex flex-wrap items-center justify-between gap-3 rounded-md bg-warning-container px-4 py-3 text-on-warning-container"
      >
        <div className="flex items-center gap-2 font-body text-body-md">
          <AlertTriangle className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t("trash.retentionBanner", { ns: "documents", days: retentionDays })}</span>
        </div>
        {canPurge && items.length > 0 && (
          <button
            type="button"
            disabled={busy}
            onClick={() => setConfirmAll(true)}
            className="rounded bg-error px-3.5 py-1.5 font-label text-label-md text-on-error disabled:opacity-50"
          >
            {t("actions.purgeEmptyTrash", { ns: "documents" })}
          </button>
        )}
      </div>

      {loading ? (
        <div className="rounded-md border border-light-outline-variant bg-light-surface p-8 text-center font-body text-body-md text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface">
          {t("versions.loading", { ns: "documents" })}
        </div>
      ) : items.length === 0 ? (
        <div className="flex flex-col items-center gap-2 rounded-md border border-light-outline-variant bg-light-surface p-10 text-center dark:border-dark-outline-variant dark:bg-dark-surface">
          <Trash2
            className="h-10 w-10 text-light-on-surface-variant dark:text-dark-on-surface-variant"
            aria-hidden="true"
          />
          <h3 className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface">
            {t("trash.emptyTitle", { ns: "documents" })}
          </h3>
          <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("trash.emptyDescription", { ns: "documents" })}
          </p>
        </div>
      ) : (
        <div className="divide-y divide-light-outline-variant rounded-md border border-light-outline-variant bg-light-surface dark:divide-dark-outline-variant dark:border-dark-outline-variant dark:bg-dark-surface">
          {items.map((doc) => {
            const daysLeft = calcDaysRemaining(doc.purge_after);
            const sizeLabel = doc.current_version
              ? formatBytes(doc.current_version.size_bytes)
              : "—";
            return (
              <div
                key={doc.id}
                className="flex flex-wrap items-center justify-between gap-3 p-4"
              >
                <div className="min-w-0 space-y-1">
                  <p className="truncate font-body text-body-md font-medium text-light-on-surface dark:text-dark-on-surface">
                    {doc.title}
                  </p>
                  <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                    {sizeLabel} ·{" "}
                    {t("trash.deletedBy", {
                      ns: "documents",
                      name: doc.owner_name ?? doc.owner_id,
                    })}{" "}
                    ·{" "}
                    <span className="font-label text-error">
                      {daysLeft > 0
                        ? t("trash.daysRemaining", { ns: "documents", days: daysLeft })
                        : t("trash.expiredSoon", { ns: "documents" })}
                    </span>
                  </p>
                </div>

                <div className="flex items-center gap-2">
                  {canRestore(doc) && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void onRestore(doc.id)}
                      className="inline-flex items-center gap-1 rounded border border-light-outline-variant px-3 py-1.5 font-label text-label-sm hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
                    >
                      <RotateCcw className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{t("actions.restore", { ns: "documents" })}</span>
                    </button>
                  )}
                  {canPurge && (
                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => setConfirmDoc(doc)}
                      className="rounded bg-error-container px-3 py-1.5 font-label text-label-sm text-on-error-container hover:opacity-90 disabled:opacity-50"
                    >
                      {t("actions.purge", { ns: "documents" })}
                    </button>
                  )}
                </div>
              </div>
            );
          })}
        </div>
      )}

      {/* Permanent Delete Single Confirm AlertDialog */}
      {confirmDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="purge-single-title"
            className="w-full max-w-md space-y-3 rounded-md border-2 border-error bg-light-surface p-5 shadow-xl dark:bg-dark-surface"
          >
            <div className="flex items-center gap-2 text-error">
              <Trash2 className="h-5 w-5" aria-hidden="true" />
              <h3
                id="purge-single-title"
                className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("trash.confirmPurgeTitle", { ns: "documents" })}
              </h3>
            </div>
            <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("trash.confirmPurgeBody", { ns: "documents", title: confirmDoc.title })}
            </p>
            <div className="flex justify-end gap-2 border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmDoc(null)}
                className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md dark:border-dark-outline-variant"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmSinglePurge()}
                className="rounded bg-error px-3.5 py-1.5 font-label text-label-md text-on-error disabled:opacity-50"
              >
                {t("actions.purge", { ns: "documents" })}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Empty All Visible Trash AlertDialog */}
      {confirmAll && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="alertdialog"
            aria-modal="true"
            aria-labelledby="purge-all-title"
            className="w-full max-w-md space-y-3 rounded-md border-2 border-error bg-light-surface p-5 shadow-xl dark:bg-dark-surface"
          >
            <div className="flex items-center gap-2 text-error">
              <Trash2 className="h-5 w-5" aria-hidden="true" />
              <h3
                id="purge-all-title"
                className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("trash.confirmPurgeAllTitle", { ns: "documents" })}
              </h3>
            </div>
            <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("trash.confirmPurgeAllBody", { ns: "documents", count: items.length })}
            </p>
            <div className="flex justify-end gap-2 border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmAll(false)}
                className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md dark:border-dark-outline-variant"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirmEmptyTrash()}
                className="rounded bg-error px-3.5 py-1.5 font-label text-label-md text-on-error disabled:opacity-50"
              >
                {t("actions.purgeEmptyTrash", { ns: "documents" })}
              </button>
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
