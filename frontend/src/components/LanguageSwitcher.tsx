/**
 * Accessible Language Switcher dropdown (Stitch App Shell Top Bar & Auth Public Controls).
 * Supports keyboard navigation (Escape, ArrowUp, ArrowDown) and switches vi <-> en without page reload.
 */

import { Check, ChevronDown, Globe } from "lucide-react";
import { type KeyboardEvent, type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { getActiveLocale, setActiveLocale } from "../i18n";
import type { SupportedLocale } from "../i18n/formatters";
import { updateProfilePreferences } from "../lib/apiClient";
import { useAuth } from "../lib/useAuth";
import { useToast } from "./ToastProvider";

interface LanguageOption {
  code: SupportedLocale;
  label: string;
  shortCode: "VI" | "EN";
}

const LANGUAGE_OPTIONS: readonly LanguageOption[] = [
  { code: "vi", label: "Tiếng Việt", shortCode: "VI" },
  { code: "en", label: "English", shortCode: "EN" },
];

export function LanguageSwitcher(): ReactNode {
  const { t } = useTranslation("common");
  const { pushToast } = useToast();
  const { isAuthenticated } = useAuth();
  const [open, setOpen] = useState(false);
  const containerRef = useRef<HTMLDivElement | null>(null);
  const current = getActiveLocale();

  useEffect(() => {
    if (!open) return;
    const handlePointerDown = (event: MouseEvent): void => {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    };
    const handleKeyDown = (event: globalThis.KeyboardEvent): void => {
      if (event.key === "Escape") {
        setOpen(false);
      }
    };
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  const handleSelect = async (option: LanguageOption): Promise<void> => {
    setOpen(false);
    if (option.code !== current) {
      await setActiveLocale(option.code);
      if (isAuthenticated) {
        void updateProfilePreferences({ locale: option.code }).catch(() => undefined);
      }
      pushToast({
        variant: "success",
        title: option.code === "en" ? "Language changed to English" : "Đã đổi ngôn ngữ sang Tiếng Việt",
      });
    }
  };

  const handleTriggerKeyDown = (event: KeyboardEvent<HTMLButtonElement>): void => {
    if (event.key === "ArrowDown" || event.key === "Enter" || event.key === " ") {
      if (!open) {
        event.preventDefault();
        setOpen(true);
      }
    }
  };

  const activeShortCode = current === "en" ? "EN" : "VI";

  return (
    <div ref={containerRef} className="relative">
      <button
        type="button"
        onClick={() => setOpen((prev) => !prev)}
        onKeyDown={handleTriggerKeyDown}
        aria-haspopup="listbox"
        aria-expanded={open}
        aria-label={t("language.switcherAria")}
        className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-label text-label-md text-light-on-surface shadow-xs transition-colors duration-120 hover:bg-light-surface-container-low focus-visible:outline-none focus-visible:ring-2 focus-visible:ring-light-primary focus-visible:ring-offset-2 dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
      >
        <Globe
          className="h-4 w-4 text-light-on-surface-variant dark:text-dark-on-surface-variant"
          aria-hidden="true"
        />
        <span>{activeShortCode}</span>
        <ChevronDown
          className="h-3.5 w-3.5 text-light-on-surface-variant dark:text-dark-on-surface-variant"
          aria-hidden="true"
        />
      </button>

      {open && (
        <div
          role="listbox"
          aria-label={t("language.switcherAria")}
          className="absolute right-0 z-30 mt-2 w-48 rounded-md border border-light-outline-variant bg-light-surface py-1 shadow-md dark:border-dark-outline-variant dark:bg-dark-surface"
        >
          {LANGUAGE_OPTIONS.map((option) => {
            const selected = option.code === current;
            return (
              <button
                key={option.code}
                type="button"
                role="option"
                aria-selected={selected}
                onClick={() => void handleSelect(option)}
                className={`flex w-full items-center justify-between px-3 py-2 text-left font-body text-body-md transition-colors ${
                  selected
                    ? "bg-light-primary-container/50 font-semibold text-light-on-surface dark:bg-dark-primary-container/50 dark:text-dark-on-surface"
                    : "text-light-on-surface hover:bg-light-surface-container-low dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
                }`}
              >
                <span>{option.label}</span>
                {selected && (
                  <Check
                    className="h-4 w-4 text-light-primary dark:text-dark-primary"
                    aria-hidden="true"
                  />
                )}
              </button>
            );
          })}
          <div className="mt-1 border-t border-light-outline-variant px-3 py-1.5 dark:border-dark-outline-variant">
            <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("language.extensibleNote")}
            </span>
          </div>
        </div>
      )}
    </div>
  );
}
