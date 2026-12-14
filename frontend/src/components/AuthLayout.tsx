/**
 * Stitch S01 Split Auth Layout:
 * - Left panel (lg:col-span-5): brand mark, local SVG academic illustration, value proposition, disclaimer footer.
 * - Right panel (lg:col-span-7): top-right Language Switcher + Dark/Light toggle, centered auth card.
 */

import { FileSearch, Moon, ShieldCheck, Sparkles, Sun } from "lucide-react";
import type { ReactNode } from "react";
import { useTranslation } from "react-i18next";
import { Link } from "react-router-dom";
import { useTheme } from "../lib/theme";
import { LanguageSwitcher } from "./LanguageSwitcher";

interface AuthLayoutProps {
  headline: string;
  description: string;
  footerText?: string;
  showFeatureCards?: boolean;
  children: ReactNode;
}

function AcademicIllustration({ ariaLabel }: { ariaLabel: string }): ReactNode {
  return (
    <div className="overflow-hidden rounded-md border border-light-outline-variant bg-light-surface shadow-sm dark:border-dark-outline-variant dark:bg-dark-surface">
      <svg
        viewBox="0 0 480 240"
        className="h-56 w-full bg-light-primary-container/40 dark:bg-dark-surface-container-lowest"
        role="img"
        aria-label={ariaLabel}
      >
        <defs>
          <linearGradient id="authBgGrad" x1="0" y1="0" x2="1" y2="1">
            <stop offset="0%" stopColor="#4F46E5" stopOpacity="0.14" />
            <stop offset="100%" stopColor="#0D9488" stopOpacity="0.14" />
          </linearGradient>
        </defs>
        <rect width="480" height="240" fill="url(#authBgGrad)" />
        {/* Document card */}
        <rect
          x="52"
          y="34"
          width="210"
          height="172"
          rx="12"
          className="fill-light-surface stroke-light-outline-variant dark:fill-dark-surface dark:stroke-dark-outline-variant"
          strokeWidth="1.5"
        />
        <rect x="74" y="56" width="90" height="10" rx="5" fill="#4F46E5" fillOpacity="0.85" />
        <rect x="74" y="80" width="164" height="8" rx="4" fill="#94A3B8" fillOpacity="0.45" />
        <rect x="74" y="98" width="142" height="8" rx="4" fill="#94A3B8" fillOpacity="0.45" />
        <rect x="74" y="116" width="156" height="8" rx="4" fill="#0D9488" fillOpacity="0.4" />
        <rect x="74" y="134" width="128" height="8" rx="4" fill="#94A3B8" fillOpacity="0.45" />
        <rect x="74" y="162" width="76" height="22" rx="6" fill="#EEF2FF" />
        <rect x="84" y="170" width="56" height="6" rx="3" fill="#4F46E5" />

        {/* Probability Gauge Card */}
        <rect
          x="238"
          y="58"
          width="190"
          height="148"
          rx="12"
          className="fill-light-surface stroke-light-outline-variant dark:fill-dark-surface dark:stroke-dark-outline-variant"
          strokeWidth="1.5"
        />
        <circle
          cx="333"
          cy="118"
          r="34"
          fill="none"
          stroke="#E2E8F0"
          strokeWidth="9"
        />
        <circle
          cx="333"
          cy="118"
          r="34"
          fill="none"
          stroke="#0D9488"
          strokeWidth="9"
          strokeDasharray="152 214"
          strokeLinecap="round"
          transform="rotate(-90 333 118)"
        />
        <rect x="313" y="112" width="40" height="12" rx="4" fill="#0F172A" fillOpacity="0.75" />
        <rect x="268" y="172" width="130" height="10" rx="5" fill="#4F46E5" fillOpacity="0.25" />
      </svg>
    </div>
  );
}

export function AuthLayout({
  headline,
  description,
  footerText,
  showFeatureCards = false,
  children,
}: AuthLayoutProps): ReactNode {
  const { t } = useTranslation(["common", "auth"]);
  const { theme, toggleTheme } = useTheme();

  return (
    <div className="grid min-h-screen grid-cols-1 bg-light-background text-light-on-background lg:grid-cols-12 dark:bg-dark-background dark:text-dark-on-background">
      <a
        href="#main-content"
        className="sr-only focus:not-sr-only focus:fixed focus:top-2 focus:left-2 focus:z-50 focus:rounded focus:bg-light-primary focus:px-3 focus:py-2 focus:font-label focus:text-label-md focus:text-light-on-primary"
      >
        {t("shell.skipToContent", { ns: "common" })}
      </a>

      {/* Left Brand / Illustration Panel */}
      <aside className="hidden flex-col justify-between border-r border-light-outline-variant bg-light-surface-container-low p-gutter-xl lg:col-span-5 lg:flex dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
        <div className="flex items-center justify-between">
          <Link to="/" className="flex items-center gap-gutter-sm">
            <div className="flex h-9 w-9 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
              <ShieldCheck className="h-5 w-5" aria-hidden="true" />
            </div>
            <span className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface">
              {t("brand.name", { ns: "common" })}
            </span>
          </Link>
          <span className="font-label text-label-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("brand.subtitle", { ns: "common" })}
          </span>
        </div>

        <div className="my-auto flex flex-col gap-gutter-lg py-gutter-xl">
          <AcademicIllustration ariaLabel={t("brandPanel.illustrationAria", { ns: "auth" })} />

          <div className="flex flex-col gap-gutter-sm">
            <p className="font-headline text-headline-lg text-balance text-light-on-surface dark:text-dark-on-surface">
              {headline}
            </p>
            <p className="max-w-prose font-body text-body-md text-pretty text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {description}
            </p>
          </div>

          {showFeatureCards && (
            <div className="grid grid-cols-2 gap-gutter-md pt-2">
              <div className="flex items-start gap-gutter-sm rounded border border-light-outline-variant bg-light-surface p-3 dark:border-dark-outline-variant dark:bg-dark-surface">
                <Sparkles
                  className="h-5 w-5 shrink-0 text-light-primary dark:text-dark-primary"
                  aria-hidden="true"
                />
                <div className="flex flex-col gap-0.5">
                  <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                    {t("brandPanel.login.cardAiTitle", { ns: "auth" })}
                  </span>
                  <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("brandPanel.login.cardAiDesc", { ns: "auth" })}
                  </span>
                </div>
              </div>

              <div className="flex items-start gap-gutter-sm rounded border border-light-outline-variant bg-light-surface p-3 dark:border-dark-outline-variant dark:bg-dark-surface">
                <FileSearch className="h-5 w-5 shrink-0 text-accent" aria-hidden="true" />
                <div className="flex flex-col gap-0.5">
                  <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                    {t("brandPanel.login.cardSimTitle", { ns: "auth" })}
                  </span>
                  <span className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("brandPanel.login.cardSimDesc", { ns: "auth" })}
                  </span>
                </div>
              </div>
            </div>
          )}
        </div>

        <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {footerText ?? t("brand.disclaimerShort", { ns: "common" })}
        </p>
      </aside>

      {/* Right Form Area */}
      <main
        id="main-content"
        className="relative flex flex-col items-center justify-center p-gutter-lg sm:p-gutter-xl lg:col-span-7"
      >
        {/* Top Controls (mobile brand + language + theme) */}
        <div className="mb-6 flex w-full max-w-md items-center justify-between lg:mb-0 lg:w-auto lg:max-w-none lg:justify-end">
          <Link to="/" className="flex items-center gap-2 lg:hidden">
            <div className="flex h-8 w-8 items-center justify-center rounded bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary">
              <ShieldCheck className="h-4 w-4" aria-hidden="true" />
            </div>
            <span className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
              {t("brand.name", { ns: "common" })}
            </span>
          </Link>

          <div className="flex items-center gap-2.5 lg:absolute lg:top-6 lg:right-6 lg:z-20">
            <LanguageSwitcher />
            <button
              type="button"
              onClick={toggleTheme}
              aria-label={
                theme === "dark"
                  ? t("theme.toLight", { ns: "common" })
                  : t("theme.toDark", { ns: "common" })
              }
              className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-label text-label-md text-light-on-surface-variant shadow-xs transition-colors duration-120 hover:bg-light-surface-container-low hover:text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container-low dark:hover:text-dark-on-surface"
            >
              {theme === "dark" ? (
                <Sun className="h-4 w-4" aria-hidden="true" />
              ) : (
                <Moon className="h-4 w-4" aria-hidden="true" />
              )}
              <span className="hidden sm:inline">{t("theme.label", { ns: "common" })}</span>
            </button>
          </div>
        </div>

        <div className="flex w-full max-w-md flex-col gap-gutter-md">{children}</div>
      </main>
    </div>
  );
}
