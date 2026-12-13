/**
 * Reusable AI Disclosure form allowing authors to transparently declare AI tool usage.
 */

import { ShieldCheck } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import type { AiDisclosureLevel } from "../schemas/api";

export const AI_DISCLOSURE_LEVELS: readonly AiDisclosureLevel[] = [
  "none",
  "grammar_only",
  "outline_brainstorm",
  "assisted_draft",
  "co_authored",
];

export interface AiDisclosureValue {
  level: AiDisclosureLevel | null;
  tools: string;
  note: string;
}

interface AiDisclosureFormProps {
  value: AiDisclosureValue;
  onChange: (next: AiDisclosureValue) => void;
  disabled?: boolean;
  compact?: boolean;
}

export function AiDisclosureForm({
  value,
  onChange,
  disabled = false,
  compact = false,
}: AiDisclosureFormProps): ReactNode {
  const { t } = useTranslation("upload");
  const showToolsInput = value.level !== null && value.level !== "none";

  return (
    <fieldset
      disabled={disabled}
      className={`rounded-2xl border border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-900 ${
        compact ? "p-4" : "p-5"
      }`}
    >
      <legend className="flex items-center gap-2 px-1 text-sm font-semibold text-slate-900 dark:text-white">
        <ShieldCheck className="h-4 w-4 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
        <span>{t("disclosure.title")}</span>
      </legend>
      <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
        {t("disclosure.subtitle")}
      </p>

      <div
        role="radiogroup"
        aria-label={t("disclosure.levelGroupAria")}
        className="mt-3 grid gap-2 sm:grid-cols-2"
      >
        {AI_DISCLOSURE_LEVELS.map((lvl) => {
          const selected = value.level === lvl;
          return (
            <label
              key={lvl}
              className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 transition ${
                selected
                  ? "border-indigo-600 bg-indigo-50/70 dark:border-indigo-400 dark:bg-indigo-950/40"
                  : "border-slate-200 bg-slate-50/50 hover:bg-slate-100/70 dark:border-slate-800 dark:bg-slate-950/40 dark:hover:bg-slate-800/60"
              } ${disabled ? "cursor-not-allowed opacity-60" : ""}`}
            >
              <input
                type="radio"
                name="ai_disclosure_level"
                value={lvl}
                checked={selected}
                onChange={() =>
                  onChange({
                    ...value,
                    level: lvl,
                    tools: lvl === "none" ? "" : value.tools,
                  })
                }
                className="mt-0.5 h-4 w-4 shrink-0 border-slate-300 text-indigo-600 focus:ring-indigo-500"
              />
              <span className="min-w-0">
                <span className="block text-xs font-semibold text-slate-900 dark:text-white">
                  {t(`disclosure.levels.${lvl}.label`)}
                </span>
                <span className="mt-0.5 block text-xs text-slate-600 dark:text-slate-400">
                  {t(`disclosure.levels.${lvl}.desc`)}
                </span>
              </span>
            </label>
          );
        })}
      </div>

      {value.level !== null && (
        <div className="mt-4 space-y-3 border-t border-slate-200 pt-3 dark:border-slate-800">
          {showToolsInput && (
            <div>
              <label
                htmlFor="ai-disclosure-tools"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("disclosure.toolsLabel")}
              </label>
              <input
                id="ai-disclosure-tools"
                type="text"
                maxLength={200}
                value={value.tools}
                onChange={(e) => onChange({ ...value, tools: e.target.value })}
                placeholder={t("disclosure.toolsPlaceholder")}
                className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>
          )}

          <div>
            <label
              htmlFor="ai-disclosure-note"
              className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
            >
              {t("disclosure.noteLabel")}
            </label>
            <textarea
              id="ai-disclosure-note"
              rows={2}
              maxLength={1000}
              value={value.note}
              onChange={(e) => onChange({ ...value, note: e.target.value })}
              placeholder={t("disclosure.notePlaceholder")}
              className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
          </div>
        </div>
      )}
    </fieldset>
  );
}
