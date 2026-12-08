/**
 * Stitch S06 Accessible Document Row/Card Context Menu (`role="menu"`).
 * Positioned relatively inside each card/row (zero inline style top/left attributes).
 */

import {
  Copy,
  Download,
  Edit3,
  FolderInput,
  History,
  ScanSearch,
  Scissors,
  Sparkles,
  Tag,
  Trash2,
} from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { DocumentOut } from "../../schemas/api";

interface DocumentContextMenuProps {
  document: DocumentOut;
  canUpdate: boolean;
  canDelete: boolean;
  canScan?: boolean;
  onClose: () => void;
  onOpenVersions: (doc: DocumentOut) => void;
  onViewAnalysis?: (doc: DocumentOut) => void;
  onDownloadCurrent: (doc: DocumentOut) => void;
  onScanNow?: (doc: DocumentOut) => void;
  onCopy: (doc: DocumentOut) => void;
  onCut: (doc: DocumentOut) => void;
  onRename: (doc: DocumentOut) => void;
  onMove: (doc: DocumentOut) => void;
  onManageTags: (doc: DocumentOut) => void;
  onTrash: (doc: DocumentOut) => void;
}

export function DocumentContextMenu({
  document,
  canUpdate,
  canDelete,
  canScan = false,
  onClose,
  onOpenVersions,
  onViewAnalysis,
  onDownloadCurrent,
  onScanNow,
  onCopy,
  onCut,
  onRename,
  onMove,
  onManageTags,
  onTrash,
}: DocumentContextMenuProps): ReactNode {
  const { t } = useTranslation(["documents", "notifications"]);

  const runAndClose = (fn: () => void): void => {
    onClose();
    fn();
  };

  return (
    <div
      role="menu"
      aria-label={t("modals.contextMenuAria", { ns: "documents" })}
      className="absolute right-2 top-10 z-30 w-52 rounded-md border border-light-outline-variant bg-light-surface py-1.5 shadow-lg dark:border-dark-outline-variant dark:bg-dark-surface"
    >
      <button
        type="button"
        role="menuitem"
        onClick={() => runAndClose(() => onOpenVersions(document))}
        className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
      >
        <History className="h-4 w-4" aria-hidden="true" />
        <span>{t("actions.versions", { ns: "documents" })}</span>
      </button>

      {onViewAnalysis && document.current_version_id && (
        <button
          type="button"
          role="menuitem"
          onClick={() => runAndClose(() => onViewAnalysis(document))}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
        >
          <Sparkles className="h-4 w-4 text-light-primary dark:text-dark-primary" aria-hidden="true" />
          <span>{t("actions.viewAnalysis", { ns: "documents" })}</span>
        </button>
      )}

      {document.current_version && (
        <button
          type="button"
          role="menuitem"
          onClick={() => runAndClose(() => onDownloadCurrent(document))}
          className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
        >
          <Download className="h-4 w-4" aria-hidden="true" />
          <span>{t("actions.download", { ns: "documents" })}</span>
        </button>
      )}

      {canScan &&
        onScanNow &&
        !document.is_final &&
        document.current_version?.upload_status === "validated" &&
        document.submission_status === "pending_review" && (
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onScanNow(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm text-light-primary hover:bg-light-surface-container-low dark:text-dark-primary dark:hover:bg-dark-surface-container-low"
          >
            <ScanSearch className="h-4 w-4" aria-hidden="true" />
            <span>{t("jobs.actions.scanNow", { ns: "notifications" })}</span>
          </button>
        )}

      {canUpdate && (
        <>
          <div className="my-1 border-t border-light-outline-variant dark:border-dark-outline-variant" />
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onCopy(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <Copy className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.copy", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onCut(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <Scissors className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.cut", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onRename(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <Edit3 className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.rename", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onMove(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <FolderInput className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.move", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onManageTags(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
          >
            <Tag className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.tag", { ns: "documents" })}</span>
          </button>
        </>
      )}

      {canDelete && !document.is_final && (
        <>
          <div className="my-1 border-t border-light-outline-variant dark:border-dark-outline-variant" />
          <button
            type="button"
            role="menuitem"
            onClick={() => runAndClose(() => onTrash(document))}
            className="flex w-full items-center gap-2 px-3 py-1.5 text-left font-body text-body-sm text-error hover:bg-error-container/40"
          >
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.moveToTrash", { ns: "documents" })}</span>
          </button>
        </>
      )}
    </div>
  );
}
