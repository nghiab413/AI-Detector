/**
 * Centralized Keyboard Shortcut Manager (`HotkeyManager`) for Document Library (Phase 7).
 * Safely bypasses shortcuts whenever user focus is inside editable inputs, dialogs,
 * or active text selection so Ctrl+C / Delete / typing never hijack user intent.
 */

import { useEffect, useRef } from "react";

export type DocumentShortcutAction =
  | "copy"
  | "cut"
  | "paste"
  | "selectAll"
  | "undo"
  | "search"
  | "upload"
  | "rename"
  | "trash"
  | "purge"
  | "open"
  | "escape"
  | "prev"
  | "next"
  | "help";

export function isEditableElementTarget(target: EventTarget | null): boolean {
  if (!(target instanceof HTMLElement)) {
    return false;
  }
  const tag = target.tagName.toLowerCase();
  if (tag === "input" || tag === "textarea" || tag === "select") {
    return true;
  }
  if (target.isContentEditable || Boolean(target.closest("[contenteditable='true']"))) {
    return true;
  }
  return false;
}

function hasActiveTextSelection(): boolean {
  if (typeof window === "undefined" || typeof window.getSelection !== "function") {
    return false;
  }
  const sel = window.getSelection();
  return Boolean(sel && sel.toString().trim().length > 0);
}

export function matchDocumentShortcut(
  event: KeyboardEvent,
  options?: { dialogOpen?: boolean },
): DocumentShortcutAction | null {
  const key = event.key;
  const lower = key.toLowerCase();
  const hasMod = event.ctrlKey || event.metaKey;

  if (key === "Escape") {
    return "escape";
  }

  // Never intercept shortcuts inside open dialogs/modals or input elements.
  if (options?.dialogOpen || isEditableElementTarget(event.target)) {
    return null;
  }

  // Also ignore shortcuts inside [role='dialog'] / [role='alertdialog'] just in case.
  if (
    event.target instanceof HTMLElement &&
    Boolean(event.target.closest("[role='dialog'], [role='alertdialog']"))
  ) {
    return null;
  }

  if (hasMod && !event.altKey) {
    if (lower === "c") {
      // Allow normal browser text copy if user highlighted text.
      return hasActiveTextSelection() ? null : "copy";
    }
    if (lower === "x") {
      return hasActiveTextSelection() ? null : "cut";
    }
    if (lower === "v") {
      return "paste";
    }
    if (lower === "a") {
      return "selectAll";
    }
    if (lower === "z" && !event.shiftKey) {
      return "undo";
    }
    if (lower === "f") {
      return "search";
    }
    if (lower === "u") {
      return "upload";
    }
    return null;
  }

  if (event.altKey) {
    return null;
  }

  if (key === "F2") {
    return "rename";
  }
  if (key === "Delete") {
    return event.shiftKey ? "purge" : "trash";
  }
  if (key === "Enter") {
    // Allow buttons/links/menu items to trigger their native click cleanly.
    if (
      event.target instanceof HTMLElement &&
      Boolean(event.target.closest("button, a, [role='menuitem']"))
    ) {
      return null;
    }
    return "open";
  }
  if (key === "ArrowUp") {
    return "prev";
  }
  if (key === "ArrowDown") {
    return "next";
  }
  if (key === "?" || (key === "/" && event.shiftKey)) {
    return "help";
  }

  return null;
}

export type DocumentHotkeyHandlers = Partial<Record<DocumentShortcutAction, () => void>>;

export function useDocumentHotkeys(options: {
  enabled: boolean;
  dialogOpen: boolean;
  handlers: DocumentHotkeyHandlers;
}): void {
  const handlersRef = useRef<DocumentHotkeyHandlers>(options.handlers);
  handlersRef.current = options.handlers;

  useEffect(() => {
    if (!options.enabled) {
      return;
    }
    const handleKeyDown = (event: KeyboardEvent): void => {
      const action = matchDocumentShortcut(event, { dialogOpen: options.dialogOpen });
      if (!action) {
        return;
      }
      const handler = handlersRef.current[action];
      if (!handler) {
        return;
      }
      if (
        action === "selectAll" ||
        action === "search" ||
        action === "upload" ||
        action === "undo" ||
        action === "copy" ||
        action === "cut" ||
        action === "paste" ||
        action === "prev" ||
        action === "next" ||
        action === "help"
      ) {
        event.preventDefault();
      }
      handler();
    };
    window.addEventListener("keydown", handleKeyDown);
    return () => window.removeEventListener("keydown", handleKeyDown);
  }, [options.enabled, options.dialogOpen]);
}
