/**
 * Stitch S06 Keyboard Shortcuts Help Dialog (`?`).
 * Zero inline styles (CSP safe), WCAG accessible dialog.
 */

import { Keyboard, X } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";

interface ShortcutsHelpModalProps {
  open: boolean;
  onClose: () => void;
}

interface ShortcutRow {
  labelKey:
    | "shortcutsList.copy"
    | "shortcutsList.cut"
    | "shortcutsList.paste"
    | "shortcutsList.selectAll"
    | "shortcutsList.undo"
    | "shortcutsList.search"
    | "shortcutsList.upload"
    | "shortcutsList.rename"
    | "shortcutsList.trash"
    | "shortcutsList.purge"
    | "shortcutsList.open"
    | "shortcutsList.escape"
    | "shortcutsList.navigate";
  combo: string;
}

const SHORTCUT_ROWS: readonly ShortcutRow[] = [
  { labelKey: "shortcutsList.copy", combo: "Ctrl+C" },
  { labelKey: "shortcutsList.cut", combo: "Ctrl+X" },
  { labelKey: "shortcutsList.paste", combo: "Ctrl+V" },
  { labelKey: "shortcutsList.selectAll", combo: "Ctrl+A" },
  { labelKey: "shortcutsList.undo", combo: "Ctrl+Z" },
  { labelKey: "shortcutsList.search", combo: "Ctrl+F" },
  { labelKey: "shortcutsList.upload", combo: "Ctrl+U" },
  { labelKey: "shortcutsList.rename", combo: "F2" },
  { labelKey: "shortcutsList.trash", combo: "Delete" },
  { labelKey: "shortcutsList.purge", combo: "Shift+Delete" },
  { labelKey: "shortcutsList.open", combo: "Enter" },
  { labelKey: "shortcutsList.escape", combo: "Esc" },
  { labelKey: "shortcutsList.navigate", combo: "↑ / ↓" },
];

export function ShortcutsHelpModal({ open, onClose }: ShortcutsHelpModalProps): ReactNode {
  const { t } = useTranslation(["documents", "common"]);
  if (!open) {
    return null;
  }

  return (
    <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
      <div
        role="dialog"
        aria-modal="true"
        aria-labelledby="doc-shortcuts-title"
        className="w-full max-w-lg rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
      >
        <div className="flex items-center justify-between border-b border-light-outline-variant pb-3 dark:border-dark-outline-variant">
          <div className="flex items-center gap-2">
            <Keyboard
              className="h-5 w-5 text-light-primary dark:text-dark-primary"
              aria-hidden="true"
            />
            <h2
              id="doc-shortcuts-title"
              className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface"
            >
              {t("modals.shortcutsTitle", { ns: "documents" })}
            </h2>
          </div>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("actions.close", { ns: "common" })}
            className="rounded p-1 text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          >
            <X className="h-4 w-4" aria-hidden="true" />
          </button>
        </div>

        <div className="mt-4 grid grid-cols-1 gap-x-6 gap-y-2.5 sm:grid-cols-2">
          {SHORTCUT_ROWS.map((row) => (
            <div
              key={row.combo}
              className="flex items-center justify-between font-body text-body-sm"
            >
              <span className="text-light-on-surface dark:text-dark-on-surface">
                {t(row.labelKey, { ns: "documents" })}
              </span>
              <kbd className="rounded border border-light-outline-variant bg-light-surface-container-low px-2 py-0.5 font-mono text-mono-sm text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface">
                {row.combo}
              </kbd>
            </div>
          ))}
        </div>

        <div className="mt-5 flex justify-end border-t border-light-outline-variant pt-3 dark:border-dark-outline-variant">
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant"
          >
            {t("actions.close", { ns: "common" })}
          </button>
        </div>
      </div>
    </div>
  );
}
