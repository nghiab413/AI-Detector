/**
 * S04 4-Step Campaign Creation / Edit Wizard Modal (`react-hook-form` + `zod`).
 * Supports pre-filled calendar quick-create dates and full live configuration summary.
 */

import { zodResolver } from "@hookform/resolvers/zod";
import { CalendarClock, Check, CheckCircle2, FileSliders, Info, ShieldAlert, X } from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useForm, useWatch } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { useToast } from "../ToastProvider";
import {
  ApiError,
  createWorkspaceCampaign,
  updateWorkspaceCampaign,
} from "../../lib/apiClient";
import {
  addCalendarDays,
  getCampaignColorClasses,
  toZonedDateKey,
  toZonedDateTimeLocalInput,
  zonedDateTimeLocalToIso,
} from "../../lib/calendarTz";
import type { CampaignColor, CampaignOut } from "../../schemas/api";

const MIME_OPTIONS = [
  { value: "application/pdf", labelKey: "wizard.mimes.pdf" },
  {
    value: "application/vnd.openxmlformats-officedocument.wordprocessingml.document",
    labelKey: "wizard.mimes.docx",
  },
  { value: "image/jpeg", labelKey: "wizard.mimes.jpg" },
  { value: "image/png", labelKey: "wizard.mimes.png" },
  { value: "image/webp", labelKey: "wizard.mimes.webp" },
] as const;

const COLOR_OPTIONS: ReadonlyArray<{ value: CampaignColor; labelKey: `colors.${CampaignColor}` }> = [
  { value: "indigo", labelKey: "colors.indigo" },
  { value: "teal", labelKey: "colors.teal" },
  { value: "amber", labelKey: "colors.amber" },
  { value: "rose", labelKey: "colors.rose" },
  { value: "emerald", labelKey: "colors.emerald" },
  { value: "sky", labelKey: "colors.sky" },
  { value: "violet", labelKey: "colors.violet" },
  { value: "slate", labelKey: "colors.slate" },
];

const wizardFormSchema = z
  .object({
    title: z.string().trim().min(2).max(160),
    description: z.string().max(4000),
    color: z.enum(["indigo", "teal", "amber", "rose", "emerald", "sky", "violet", "slate"]),
    startLocal: z.string().min(10),
    deadlineLocal: z.string().min(10),
    endLocal: z.string().min(10),
    allow_late_submission: z.boolean(),
    max_file_size_mb: z.number().int().min(1).max(100),
    max_files_per_submission: z.number().int().min(1).max(20),
    allowed_mime_types: z.array(z.string()).min(1),
    allow_resubmission: z.boolean(),
    max_resubmissions: z.number().int().min(0).max(50),
    auto_scan: z.boolean(),
    require_ai_disclosure: z.boolean(),
    blind_grading: z.boolean(),
    ai_flag_threshold: z.number().int().min(0).max(100),
    similarity_flag_threshold: z.number().int().min(0).max(100),
    similarity_exclude_quotes: z.boolean(),
    similarity_exclude_references: z.boolean(),
    similarity_author_visible: z.boolean(),
    appeal_window_days: z.union([z.literal(0), z.literal(7), z.literal(14)]),
  })
  .refine(
    (v) => v.startLocal <= v.deadlineLocal && v.deadlineLocal <= v.endLocal,
    { path: ["endLocal"], message: "dateOrder" },
  );

type WizardFormValues = z.infer<typeof wizardFormSchema>;

export interface CampaignWizardModalProps {
  open: boolean;
  workspaceId: string;
  workspaceTimezone?: string;
  defaultAiThreshold?: number;
  defaultSimilarityThreshold?: number;
  existingCampaign?: CampaignOut | null;
  initialDateKey?: string | null;
  onClose: () => void;
  onSaved: (campaign: CampaignOut) => Promise<void> | void;
}

export function CampaignWizardModal({
  open,
  workspaceId,
  workspaceTimezone = "Asia/Ho_Chi_Minh",
  defaultAiThreshold = 70,
  defaultSimilarityThreshold = 40,
  existingCampaign = null,
  initialDateKey = null,
  onClose,
  onSaved,
}: CampaignWizardModalProps): ReactNode {
  const { t } = useTranslation(["campaign", "common", "errors"]);
  const { pushToast } = useToast();
  const [step, setStep] = useState<1 | 2 | 3 | 4>(1);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);
  const isEdit = Boolean(existingCampaign);

  const computeDefaults = (): WizardFormValues => {
    if (existingCampaign) {
      return {
        title: existingCampaign.title,
        description: existingCampaign.description ?? "",
        color: existingCampaign.color,
        startLocal: toZonedDateTimeLocalInput(existingCampaign.start_at, workspaceTimezone),
        deadlineLocal: toZonedDateTimeLocalInput(existingCampaign.deadline, workspaceTimezone),
        endLocal: toZonedDateTimeLocalInput(existingCampaign.end_at, workspaceTimezone),
        allow_late_submission: existingCampaign.allow_late_submission,
        max_file_size_mb: existingCampaign.max_file_size_mb,
        max_files_per_submission: existingCampaign.max_files_per_submission,
        allowed_mime_types: existingCampaign.allowed_mime_types,
        allow_resubmission: existingCampaign.allow_resubmission,
        max_resubmissions: existingCampaign.max_resubmissions,
        auto_scan: existingCampaign.auto_scan,
        require_ai_disclosure: existingCampaign.require_ai_disclosure ?? false,
        blind_grading: existingCampaign.blind_grading ?? false,
        ai_flag_threshold: existingCampaign.ai_flag_threshold,
        similarity_flag_threshold: existingCampaign.similarity_flag_threshold,
        similarity_exclude_quotes: existingCampaign.similarity_exclude_quotes,
        similarity_exclude_references: existingCampaign.similarity_exclude_references,
        similarity_author_visible: existingCampaign.similarity_author_visible,
        appeal_window_days:
          existingCampaign.appeal_window_days === 0 || existingCampaign.appeal_window_days === 14
            ? existingCampaign.appeal_window_days
            : 7,
      };
    }
    const baseKey = initialDateKey || toZonedDateKey(new Date(), workspaceTimezone);
    const dlKey = addCalendarDays(baseKey, 7);
    const endKey = addCalendarDays(baseKey, 9);
    return {
      title: "",
      description: "",
      color: "indigo",
      startLocal: `${baseKey}T08:00`,
      deadlineLocal: `${dlKey}T23:59`,
      endLocal: `${endKey}T23:59`,
      allow_late_submission: true,
      max_file_size_mb: 20,
      max_files_per_submission: 5,
      allowed_mime_types: MIME_OPTIONS.map((m) => m.value),
      allow_resubmission: true,
      max_resubmissions: 3,
      auto_scan: true,
      require_ai_disclosure: false,
      blind_grading: false,
      ai_flag_threshold: defaultAiThreshold,
      similarity_flag_threshold: defaultSimilarityThreshold,
      similarity_exclude_quotes: false,
      similarity_exclude_references: false,
      similarity_author_visible: true,
      appeal_window_days: 7,
    };
  };

  const form = useForm<WizardFormValues>({
    resolver: zodResolver(wizardFormSchema),
    defaultValues: computeDefaults(),
    mode: "onChange",
  });

  useEffect(() => {
    if (open) {
      setStep(1);
      setSubmitError(null);
      form.reset(computeDefaults());
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, existingCampaign?.id, initialDateKey]);

  const values = useWatch({ control: form.control });

  if (!open) return null;

  const datesValid = Boolean(
    values.startLocal &&
      values.deadlineLocal &&
      values.endLocal &&
      values.startLocal <= values.deadlineLocal &&
      values.deadlineLocal <= values.endLocal,
  );

  const toggleMime = (mime: string): void => {
    const current = form.getValues("allowed_mime_types");
    if (current.includes(mime)) {
      if (current.length > 1) {
        form.setValue(
          "allowed_mime_types",
          current.filter((item) => item !== mime),
          { shouldValidate: true },
        );
      }
    } else {
      form.setValue("allowed_mime_types", [...current, mime], { shouldValidate: true });
    }
  };

  const handleNext = async (): Promise<void> => {
    setSubmitError(null);
    if (step === 1) {
      const ok = await form.trigger(["title", "description", "color"]);
      if (ok) setStep(2);
    } else if (step === 2) {
      const ok = await form.trigger(["startLocal", "deadlineLocal", "endLocal"]);
      if (ok && datesValid) setStep(3);
    } else if (step === 3) {
      const ok = await form.trigger([
        "max_file_size_mb",
        "max_files_per_submission",
        "allowed_mime_types",
        "max_resubmissions",
      ]);
      if (ok) setStep(4);
    }
  };

  const submitForm = async (publishStatus: "draft" | "open"): Promise<void> => {
    setSubmitError(null);
    const ok = await form.trigger();
    if (!ok) {
      return;
    }
    const v = form.getValues();
    setSubmitting(true);
    try {
      const startIso = zonedDateTimeLocalToIso(v.startLocal, workspaceTimezone);
      const deadlineIso = zonedDateTimeLocalToIso(v.deadlineLocal, workspaceTimezone);
      const endIso = zonedDateTimeLocalToIso(v.endLocal, workspaceTimezone);
      const appealDays = (v.appeal_window_days === 0 || v.appeal_window_days === 14
        ? v.appeal_window_days
        : 7) as 0 | 7 | 14;

      let result: CampaignOut;
      if (existingCampaign) {
        result = await updateWorkspaceCampaign(workspaceId, existingCampaign.id, {
          title: v.title.trim(),
          description: v.description?.trim() || null,
          color: v.color,
          start_at: startIso,
          deadline: deadlineIso,
          end_at: endIso,
          allow_late_submission: v.allow_late_submission,
          allowed_mime_types: v.allowed_mime_types,
          max_file_size_mb: v.max_file_size_mb,
          max_files_per_submission: v.max_files_per_submission,
          allow_resubmission: v.allow_resubmission,
          max_resubmissions: v.allow_resubmission ? v.max_resubmissions : 0,
          auto_scan: v.auto_scan,
          require_ai_disclosure: v.require_ai_disclosure,
          blind_grading: v.blind_grading,
          ai_flag_threshold: v.ai_flag_threshold,
          similarity_flag_threshold: v.similarity_flag_threshold,
          similarity_exclude_quotes: v.similarity_exclude_quotes,
          similarity_exclude_references: v.similarity_exclude_references,
          similarity_author_visible: v.similarity_author_visible,
          appeal_window_days: appealDays,
        });
        pushToast({ variant: "success", title: t("wizard.updatedToast", { ns: "campaign" }) });
      } else {
        result = await createWorkspaceCampaign(workspaceId, {
          title: v.title.trim(),
          description: v.description?.trim() || null,
          status: publishStatus,
          color: v.color,
          start_at: startIso,
          deadline: deadlineIso,
          end_at: endIso,
          allow_late_submission: v.allow_late_submission,
          allowed_mime_types: v.allowed_mime_types,
          max_file_size_mb: v.max_file_size_mb,
          max_files_per_submission: v.max_files_per_submission,
          allow_resubmission: v.allow_resubmission,
          max_resubmissions: v.allow_resubmission ? v.max_resubmissions : 0,
          auto_scan: v.auto_scan,
          require_ai_disclosure: v.require_ai_disclosure,
          blind_grading: v.blind_grading,
          ai_flag_threshold: v.ai_flag_threshold,
          similarity_flag_threshold: v.similarity_flag_threshold,
          similarity_exclude_quotes: v.similarity_exclude_quotes,
          similarity_exclude_references: v.similarity_exclude_references,
          similarity_author_visible: v.similarity_author_visible,
          appeal_window_days: appealDays,
        });
        pushToast({ variant: "success", title: t("wizard.createdToast", { ns: "campaign" }) });
      }
      await onSaved(result);
      onClose();
    } catch (err: unknown) {
      setSubmitError(err instanceof ApiError ? err.message : t("unknown", { ns: "errors" }));
    } finally {
      setSubmitting(false);
    }
  };

  const stepItems = [
    { id: 1 as const, label: t("wizard.steps.info", { ns: "campaign" }), icon: Info },
    { id: 2 as const, label: t("wizard.steps.timing", { ns: "campaign" }), icon: CalendarClock },
    { id: 3 as const, label: t("wizard.steps.files", { ns: "campaign" }), icon: FileSliders },
    { id: 4 as const, label: t("wizard.steps.thresholds", { ns: "campaign" }), icon: ShieldAlert },
  ];

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="campaign-wizard-heading"
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
    >
      <div className="flex max-h-[92vh] w-full max-w-4xl flex-col overflow-hidden rounded-lg border border-light-outline-variant bg-light-surface shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface">
        {/* Header */}
        <div className="flex items-center justify-between border-b border-light-outline-variant px-6 py-4 dark:border-dark-outline-variant">
          <div>
            <p className="font-label text-label-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("wizard.stepProgress", { ns: "campaign", step })}
            </p>
            <h2
              id="campaign-wizard-heading"
              className="font-headline text-headline-md text-light-on-surface dark:text-dark-on-surface"
            >
              {isEdit
                ? t("wizard.editTitle", { ns: "campaign" })
                : t("wizard.createTitle", { ns: "campaign" })}
            </h2>
          </div>
          <button
            type="button"
            aria-label={t("actions.close", { ns: "common" })}
            onClick={onClose}
            className="rounded p-2 text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        {/* Stepper bar */}
        <div className="grid grid-cols-2 gap-2 border-b border-light-outline-variant bg-light-surface-container-low px-6 py-3 sm:grid-cols-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
          {stepItems.map((item) => {
            const Icon = item.icon;
            const active = step === item.id;
            const completed = step > item.id;
            return (
              <button
                key={item.id}
                type="button"
                onClick={() => setStep(item.id)}
                className={`flex items-center gap-2 rounded px-3 py-2 text-left font-label text-label-md transition ${
                  active
                    ? "bg-light-primary text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    : completed
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-950/50 dark:text-emerald-300"
                      : "text-light-on-surface-variant hover:bg-light-surface dark:text-dark-on-surface-variant"
                }`}
              >
                {completed ? (
                  <Check className="h-4 w-4 shrink-0" aria-hidden="true" />
                ) : (
                  <Icon className="h-4 w-4 shrink-0" aria-hidden="true" />
                )}
                <span className="truncate">{item.label}</span>
              </button>
            );
          })}
        </div>

        {/* Body + Sticky Summary */}
        <div className="grid flex-1 grid-cols-1 gap-6 overflow-y-auto p-6 lg:grid-cols-3">
          <div className="space-y-4 lg:col-span-2">
            {submitError && (
              <div
                role="alert"
                className="rounded border border-error/25 bg-error-container px-4 py-3 font-body text-body-md text-on-error-container"
              >
                {submitError}
              </div>
            )}

            {step === 1 && (
              <div className="space-y-4">
                <div>
                  <label
                    htmlFor="wizard-title"
                    className="mb-1.5 block font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                  >
                    {t("wizard.fields.title", { ns: "campaign" })} *
                  </label>
                  <input
                    id="wizard-title"
                    type="text"
                    {...form.register("title")}
                    placeholder={t("wizard.fields.titlePlaceholder", { ns: "campaign" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface px-3.5 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                  />
                  {form.formState.errors.title && (
                    <p className="mt-1 font-body text-xs text-rose-600">
                      {t("wizard.validation.titleMin", { ns: "campaign" })}
                    </p>
                  )}
                </div>

                <div>
                  <label
                    htmlFor="wizard-desc"
                    className="mb-1.5 block font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
                  >
                    {t("wizard.fields.description", { ns: "campaign" })}
                  </label>
                  <textarea
                    id="wizard-desc"
                    rows={4}
                    {...form.register("description")}
                    placeholder={t("wizard.fields.descriptionPlaceholder", { ns: "campaign" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface px-3.5 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
                  />
                </div>

                <div>
                  <span className="mb-2 block font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
                    {t("wizard.fields.color", { ns: "campaign" })}
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {COLOR_OPTIONS.map((opt) => {
                      const cls = getCampaignColorClasses(opt.value);
                      const selected = values.color === opt.value;
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          onClick={() => form.setValue("color", opt.value, { shouldDirty: true })}
                          className={`inline-flex items-center gap-2 rounded-full border px-3 py-1.5 font-label text-label-sm ${
                            selected
                              ? "border-light-primary bg-light-primary/10 text-light-primary dark:border-dark-primary dark:text-dark-primary"
                              : "border-light-outline-variant text-light-on-surface-variant dark:border-dark-outline-variant dark:text-dark-on-surface-variant"
                          }`}
                        >
                          <span className={`h-2.5 w-2.5 rounded-full ${cls.dot}`} />
                          <span>{t(opt.labelKey, { ns: "campaign" })}</span>
                        </button>
                      );
                    })}
                  </div>
                </div>
              </div>
            )}

            {step === 2 && (
              <div className="space-y-4">
                <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                  {t("wizard.fields.timezoneNote", { ns: "campaign", tz: workspaceTimezone })}
                </p>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-3">
                  <div>
                    <label
                      htmlFor="wizard-start"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.startAt", { ns: "campaign" })}
                    </label>
                    <input
                      id="wizard-start"
                      type="datetime-local"
                      {...form.register("startLocal")}
                      className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="wizard-deadline"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.deadline", { ns: "campaign" })}
                    </label>
                    <input
                      id="wizard-deadline"
                      type="datetime-local"
                      {...form.register("deadlineLocal")}
                      className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="wizard-end"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.endAt", { ns: "campaign" })}
                    </label>
                    <input
                      id="wizard-end"
                      type="datetime-local"
                      {...form.register("endLocal")}
                      className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                </div>

                <div
                  className={`flex items-center gap-2 rounded border px-3.5 py-2.5 font-label text-label-md ${
                    datesValid
                      ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-800 dark:bg-emerald-950/40 dark:text-emerald-200"
                      : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-200"
                  }`}
                >
                  <CheckCircle2 className="h-4 w-4 shrink-0" aria-hidden="true" />
                  <span>
                    {datesValid
                      ? t("wizard.fields.orderValid", { ns: "campaign" })
                      : t("wizard.fields.orderInvalid", { ns: "campaign" })}
                  </span>
                </div>

                <label className="flex items-center gap-3 rounded border border-light-outline-variant p-3 dark:border-dark-outline-variant">
                  <input
                    type="checkbox"
                    {...form.register("allow_late_submission")}
                    className="h-4 w-4 accent-light-primary"
                  />
                  <span className="font-body text-body-md">
                    {t("wizard.fields.allowLate", { ns: "campaign" })}
                  </span>
                </label>
              </div>
            )}

            {step === 3 && (
              <div className="space-y-4">
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="wizard-max-mb"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.maxFileSizeMb", { ns: "campaign" })}
                    </label>
                    <input
                      id="wizard-max-mb"
                      type="number"
                      min={1}
                      max={100}
                      {...form.register("max_file_size_mb", { valueAsNumber: true })}
                      className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="wizard-max-files"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.maxFiles", { ns: "campaign" })}
                    </label>
                    <input
                      id="wizard-max-files"
                      type="number"
                      min={1}
                      max={20}
                      {...form.register("max_files_per_submission", { valueAsNumber: true })}
                      className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                    />
                  </div>
                </div>

                <div className="space-y-2 rounded-md border border-light-outline-variant bg-light-surface-container-low p-3 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_exclude_quotes")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.excludeQuotes", { ns: "campaign" })}
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_exclude_references")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.excludeReferences", { ns: "campaign" })}
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_author_visible")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.authorSimilarityVisible", { ns: "campaign" })}
                    </span>
                  </label>
                </div>

                <div>
                  <span className="mb-2 block font-label text-label-md">
                    {t("wizard.fields.allowedMimes", { ns: "campaign" })}
                  </span>
                  <div className="grid grid-cols-1 gap-2 sm:grid-cols-2">
                    {MIME_OPTIONS.map((opt) => {
                      const checked = (values.allowed_mime_types ?? []).includes(opt.value);
                      return (
                        <button
                          key={opt.value}
                          type="button"
                          aria-pressed={checked}
                          onClick={() => toggleMime(opt.value)}
                          className={`flex items-center justify-between rounded border px-3 py-2 font-body text-body-md ${
                            checked
                              ? "border-light-primary bg-light-primary/10 text-light-primary dark:border-dark-primary dark:text-dark-primary"
                              : "border-light-outline-variant text-light-on-surface-variant dark:border-dark-outline-variant"
                          }`}
                        >
                          <span>{t(opt.labelKey, { ns: "campaign" })}</span>
                          {checked && <Check className="h-4 w-4" aria-hidden="true" />}
                        </button>
                      );
                    })}
                  </div>
                </div>

                <div className="space-y-3 rounded border border-light-outline-variant p-3.5 dark:border-dark-outline-variant">
                  <label className="flex items-center gap-3">
                    <input
                      type="checkbox"
                      {...form.register("allow_resubmission")}
                      className="h-4 w-4 accent-light-primary"
                    />
                    <span className="font-body text-body-md">
                      {t("wizard.fields.allowResubmission", { ns: "campaign" })}
                    </span>
                  </label>
                  {values.allow_resubmission && (
                    <div className="pl-7">
                      <label
                        htmlFor="wizard-max-resub"
                        className="mb-1 block font-label text-label-sm"
                      >
                        {t("wizard.fields.maxResubmissions", { ns: "campaign" })}
                      </label>
                      <input
                        id="wizard-max-resub"
                        type="number"
                        min={0}
                        max={50}
                        {...form.register("max_resubmissions", { valueAsNumber: true })}
                        className="w-32 rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
                      />
                    </div>
                  )}
                </div>
              </div>
            )}

            {step === 4 && (
              <div className="space-y-4">
                <label className="flex items-center gap-3 rounded border border-light-outline-variant p-3.5 dark:border-dark-outline-variant">
                  <input
                    type="checkbox"
                    {...form.register("auto_scan")}
                    className="h-4 w-4 accent-light-primary"
                  />
                  <span className="font-body text-body-md">
                    {t("wizard.fields.autoScan", { ns: "campaign" })}
                  </span>
                </label>

                <label className="flex items-center gap-3 rounded border border-light-outline-variant p-3.5 dark:border-dark-outline-variant">
                  <input
                    type="checkbox"
                    {...form.register("require_ai_disclosure")}
                    className="h-4 w-4 accent-light-primary"
                  />
                  <span className="font-body text-body-md">
                    {t("wizard.fields.requireAiDisclosure", { ns: "campaign" })}
                  </span>
                </label>

                <label className="flex items-center gap-3 rounded border border-light-outline-variant p-3.5 dark:border-dark-outline-variant">
                  <input
                    type="checkbox"
                    {...form.register("blind_grading")}
                    className="h-4 w-4 accent-light-primary"
                  />
                  <span className="font-body text-body-md">
                    {t("wizard.fields.blindGrading", { ns: "campaign" })}
                  </span>
                </label>

                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                  <div>
                    <label
                      htmlFor="wizard-ai-thresh"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.aiThreshold", { ns: "campaign" })}:{" "}
                      {values.ai_flag_threshold ?? 70}%
                    </label>
                    <input
                      id="wizard-ai-thresh"
                      type="range"
                      min={0}
                      max={100}
                      {...form.register("ai_flag_threshold", { valueAsNumber: true })}
                      className="w-full accent-light-primary"
                    />
                  </div>
                  <div>
                    <label
                      htmlFor="wizard-sim-thresh"
                      className="mb-1 block font-label text-label-md"
                    >
                      {t("wizard.fields.similarityThreshold", { ns: "campaign" })}:{" "}
                      {values.similarity_flag_threshold ?? 40}%
                    </label>
                    <input
                      id="wizard-sim-thresh"
                      type="range"
                      min={0}
                      max={100}
                      {...form.register("similarity_flag_threshold", { valueAsNumber: true })}
                      className="w-full accent-light-primary"
                    />
                  </div>
                </div>

                <div className="space-y-2 rounded-md border border-light-outline-variant bg-light-surface-container-low p-3 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_exclude_quotes")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.excludeQuotes", { ns: "campaign" })}
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_exclude_references")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.excludeReferences", { ns: "campaign" })}
                    </span>
                  </label>
                  <label className="flex items-start gap-2.5">
                    <input
                      type="checkbox"
                      {...form.register("similarity_author_visible")}
                      className="mt-0.5 h-4 w-4 rounded"
                    />
                    <span className="font-body text-body-sm">
                      {t("wizard.fields.authorSimilarityVisible", { ns: "campaign" })}
                    </span>
                  </label>
                </div>

                <div>
                  <span className="mb-2 block font-label text-label-md">
                    {t("wizard.fields.appealWindow", { ns: "campaign" })}
                  </span>
                  <div className="flex flex-wrap gap-2">
                    {[
                      { days: 7 as const, label: t("wizard.fields.appealDays7", { ns: "campaign" }) },
                      { days: 14 as const, label: t("wizard.fields.appealDays14", { ns: "campaign" }) },
                      { days: 0 as const, label: t("wizard.fields.appealDays0", { ns: "campaign" }) },
                    ].map((opt) => (
                      <button
                        key={opt.days}
                        type="button"
                        onClick={() => form.setValue("appeal_window_days", opt.days)}
                        className={`rounded border px-3.5 py-2 font-label text-label-md ${
                          Number(values.appeal_window_days) === opt.days
                            ? "border-light-primary bg-light-primary text-light-on-primary dark:border-dark-primary dark:bg-dark-primary dark:text-dark-on-primary"
                            : "border-light-outline-variant text-light-on-surface-variant dark:border-dark-outline-variant"
                        }`}
                      >
                        {opt.label}
                      </button>
                    ))}
                  </div>
                </div>
              </div>
            )}
          </div>

          {/* Sticky Live Config Summary Card (Stitch S04 right pane) */}
          <aside className="space-y-3 rounded-md border border-light-outline-variant bg-light-surface-container-low p-4 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <h3 className="font-label text-label-lg text-light-on-surface dark:text-dark-on-surface">
              {t("wizard.summaryTitle", { ns: "campaign" })}
            </h3>
            <div className="space-y-2 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              <p className="font-semibold text-light-on-surface dark:text-dark-on-surface">
                {values.title?.trim() || "—"}
              </p>
              <p>
                {t("wizard.fields.startAt", { ns: "campaign" })}:{" "}
                <span className="font-medium text-light-on-surface dark:text-dark-on-surface">
                  {values.startLocal?.replace("T", " ")}
                </span>
              </p>
              <p>
                {t("wizard.fields.deadline", { ns: "campaign" })}:{" "}
                <span className="font-medium text-light-on-surface dark:text-dark-on-surface">
                  {values.deadlineLocal?.replace("T", " ")}
                </span>
              </p>
              <p>
                {t("wizard.fields.endAt", { ns: "campaign" })}:{" "}
                <span className="font-medium text-light-on-surface dark:text-dark-on-surface">
                  {values.endLocal?.replace("T", " ")}
                </span>
              </p>
              <hr className="border-light-outline-variant dark:border-dark-outline-variant" />
              <p>
                {t("table.maxMb", {
                  ns: "campaign",
                  mb: values.max_file_size_mb ?? 20,
                })}{" "}
                ·{" "}
                {t("table.maxFiles", {
                  ns: "campaign",
                  count: values.max_files_per_submission ?? 5,
                })}
              </p>
              <p>
                {t("table.thresholds", {
                  ns: "campaign",
                  ai: values.ai_flag_threshold ?? 70,
                  sim: values.similarity_flag_threshold ?? 40,
                })}
              </p>
            </div>
          </aside>
        </div>

        {/* Footer actions */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-t border-light-outline-variant px-6 py-4 dark:border-dark-outline-variant">
          <div>
            {step > 1 && (
              <button
                type="button"
                onClick={() => setStep((s) => (s > 1 ? ((s - 1) as 1 | 2 | 3 | 4) : s))}
                className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant"
              >
                {t("wizard.prevStep", { ns: "campaign" })}
              </button>
            )}
          </div>
          <div className="flex flex-wrap items-center gap-2">
            {step < 4 ? (
              <button
                type="button"
                onClick={() => void handleNext()}
                className="rounded bg-light-primary px-5 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("wizard.nextStep", { ns: "campaign" })}
              </button>
            ) : isEdit ? (
              <button
                type="button"
                disabled={submitting}
                onClick={() => void submitForm("open")}
                className="rounded bg-light-primary px-5 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {submitting
                  ? t("actions.saving", { ns: "common" })
                  : t("wizard.saveUpdate", { ns: "campaign" })}
              </button>
            ) : (
              <>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitForm("draft")}
                  className="rounded border border-light-outline-variant px-4 py-2 font-label text-label-md hover:bg-light-surface-container-low disabled:opacity-50 dark:border-dark-outline-variant"
                >
                  {t("wizard.saveDraft", { ns: "campaign" })}
                </button>
                <button
                  type="button"
                  disabled={submitting}
                  onClick={() => void submitForm("open")}
                  className="rounded bg-light-primary px-5 py-2 font-label text-label-md text-light-on-primary hover:opacity-90 disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
                >
                  {submitting
                    ? t("actions.saving", { ns: "common" })
                    : t("wizard.publishOpen", { ns: "campaign" })}
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    </div>
  );
}
