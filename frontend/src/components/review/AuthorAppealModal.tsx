/**
 * Author Appeal Modal with React Hook Form + Zod validation and multi-file presigned RustFS evidence upload.
 * Enforces max 5 files (JPEG/PNG/WebP/PDF/DOCX, <= 20 MB each) and zero inline styles.
 */

import { zodResolver } from "@hookform/resolvers/zod";
import { FileUp, Paperclip, Trash2, X } from "lucide-react";
import { type ChangeEvent, type ReactNode, useEffect, useId, useState } from "react";
import { useForm } from "react-hook-form";
import { useTranslation } from "react-i18next";
import { z } from "zod";
import { translateErrorCode } from "../../i18n/vi";
import { ApiError } from "../../lib/apiClient";
import {
  completeAppealAttachment,
  createDocumentAppeal,
  presignAppealAttachment,
} from "../../lib/reviewApi";
import {
  type AllowedMimeType,
  MAX_IMAGE_BYTES,
  detectAllowedMime,
  putFileWithProgress,
} from "../../lib/uploadClient";
import { useToast } from "../ToastProvider";

const MAX_ATTACHMENTS = 5;
const MAX_APPEAL_FILE_BYTES = MAX_IMAGE_BYTES; // 20 MB per spec 14-review-appeal.md §4.2

interface SelectedEvidenceFile {
  id: string;
  file: File;
  contentType: AllowedMimeType;
}

export interface AuthorAppealModalProps {
  documentId: string;
  open: boolean;
  onClose: () => void;
  onSubmitted: () => void;
}

export function AuthorAppealModal({
  documentId,
  open,
  onClose,
  onSubmitted,
}: AuthorAppealModalProps): ReactNode {
  const { t } = useTranslation(["review", "errors"]);
  const { pushToast } = useToast();
  const titleId = useId();
  const fileInputId = useId();

  const [files, setFiles] = useState<SelectedEvidenceFile[]>([]);
  const [fileError, setFileError] = useState<string | null>(null);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [isSubmitting, setIsSubmitting] = useState(false);

  const schema = z.object({
    reason: z
      .string()
      .trim()
      .min(20, t("review:appeal.modalSubtitle"))
      .max(4000),
  });

  const {
    register,
    handleSubmit,
    reset,
    formState: { errors },
  } = useForm<{ reason: string }>({
    resolver: zodResolver(schema),
    defaultValues: { reason: "" },
  });

  useEffect(() => {
    if (!open) return;
    const onKey = (ev: KeyboardEvent): void => {
      if (ev.key === "Escape" && !isSubmitting) {
        onClose();
      }
    };
    window.addEventListener("keydown", onKey);
    return () => window.removeEventListener("keydown", onKey);
  }, [open, isSubmitting, onClose]);

  if (!open) return null;

  const handleFilePick = (ev: ChangeEvent<HTMLInputElement>): void => {
    setFileError(null);
    const list = ev.target.files ? Array.from(ev.target.files) : [];
    ev.target.value = "";
    if (list.length === 0) return;

    const next = [...files];
    for (const rawFile of list) {
      if (next.length >= MAX_ATTACHMENTS) {
        setFileError(t("review:appeal.maxFilesHint", { max: MAX_ATTACHMENTS }));
        break;
      }
      const mime = detectAllowedMime(rawFile);
      if (!mime) {
        setFileError(t("errors:upload.unsupportedType"));
        continue;
      }
      if (rawFile.size < 16) {
        setFileError(t("errors:upload.tooSmall"));
        continue;
      }
      if (rawFile.size > MAX_APPEAL_FILE_BYTES) {
        setFileError(t("errors:codes.FILE_TOO_LARGE"));
        continue;
      }
      next.push({
        id: `${rawFile.name}-${rawFile.size}-${Date.now()}-${Math.random()}`,
        file: rawFile,
        contentType: mime,
      });
    }
    setFiles(next);
  };

  const onFormSubmit = handleSubmit(async (values) => {
    setSubmitError(null);
    setIsSubmitting(true);
    try {
      const appeal = await createDocumentAppeal(documentId, values.reason);
      for (const item of files) {
        const presigned = await presignAppealAttachment(appeal.id, {
          filename: item.file.name,
          content_type: item.contentType,
          size_bytes: item.file.size,
        });
        await putFileWithProgress({
          uploadUrl: presigned.upload_url,
          headers: presigned.headers,
          file: item.file,
          onProgress: () => undefined,
        });
        await completeAppealAttachment(appeal.id, presigned.attachment.id);
      }
      pushToast({ variant: "success", title: t("review:appeal.submitted") });
      reset();
      setFiles([]);
      onSubmitted();
      onClose();
    } catch (err: unknown) {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("errors:unknown");
      setSubmitError(msg);
    } finally {
      setIsSubmitting(false);
    }
  });

  return (
    <div
      className="fixed inset-0 z-50 flex items-center justify-center bg-slate-950/60 p-4 backdrop-blur-xs"
      role="dialog"
      aria-modal="true"
      aria-labelledby={titleId}
    >
      <div className="w-full max-w-xl rounded-2xl border border-slate-200 bg-white p-6 shadow-xl dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-start justify-between gap-3">
          <div>
            <h2 id={titleId} className="text-lg font-bold text-slate-900 dark:text-white">
              {t("review:appeal.modalTitle")}
            </h2>
            <p className="mt-1 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
              {t("review:appeal.modalSubtitle")}
            </p>
          </div>
          <button
            type="button"
            disabled={isSubmitting}
            onClick={onClose}
            aria-label={t("review:appeal.cancel")}
            className="rounded-lg p-1.5 text-slate-500 hover:bg-slate-100 hover:text-slate-800 dark:hover:bg-slate-800 dark:hover:text-slate-200"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <form onSubmit={(e) => void onFormSubmit(e)} className="mt-4 space-y-4">
          {submitError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-200 bg-rose-50 px-3.5 py-2.5 text-xs font-medium text-rose-900 dark:border-rose-900 dark:bg-rose-950/70 dark:text-rose-200"
            >
              {submitError}
            </div>
          )}

          <div>
            <label
              htmlFor="appeal-reason-input"
              className="block text-xs font-semibold text-slate-800 dark:text-slate-200"
            >
              {t("review:appeal.reasonLabel")}
            </label>
            <textarea
              id="appeal-reason-input"
              rows={5}
              disabled={isSubmitting}
              placeholder={t("review:appeal.reasonPlaceholder")}
              {...register("reason")}
              className="mt-1.5 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
            />
            {errors.reason && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {errors.reason.message}
              </p>
            )}
          </div>

          <div className="rounded-xl border border-dashed border-slate-300 bg-slate-50/70 p-3.5 dark:border-slate-700 dark:bg-slate-950/60">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <span className="inline-flex items-center gap-1.5 text-xs font-semibold text-slate-700 dark:text-slate-200">
                <Paperclip className="h-4 w-4 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
                {t("review:appeal.attachmentsLabel")}
              </span>
              <label
                htmlFor={fileInputId}
                className="inline-flex cursor-pointer items-center gap-1.5 rounded-lg border border-indigo-200 bg-white px-2.5 py-1 text-xs font-semibold text-indigo-700 hover:bg-indigo-50 dark:border-indigo-800 dark:bg-slate-900 dark:text-indigo-300 dark:hover:bg-indigo-950/50"
              >
                <FileUp className="h-3.5 w-3.5" aria-hidden="true" />
                <span>{t("review:appeal.addFileButton")}</span>
              </label>
              <input
                id={fileInputId}
                type="file"
                multiple
                disabled={isSubmitting || files.length >= MAX_ATTACHMENTS}
                accept=".jpg,.jpeg,.png,.webp,.pdf,.docx"
                onChange={handleFilePick}
                className="sr-only"
              />
            </div>

            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {t("review:appeal.maxFilesHint", { max: MAX_ATTACHMENTS })}
            </p>
            {fileError && (
              <p role="alert" className="mt-1.5 text-xs font-medium text-rose-600 dark:text-rose-400">
                {fileError}
              </p>
            )}

            {files.length > 0 && (
              <ul className="mt-3 space-y-1.5">
                {files.map((item) => (
                  <li
                    key={item.id}
                    className="flex items-center justify-between gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs dark:border-slate-800 dark:bg-slate-900"
                  >
                    <span className="truncate font-medium text-slate-800 dark:text-slate-200">
                      {item.file.name} ({(item.file.size / 1024).toFixed(1)} KB)
                    </span>
                    <button
                      type="button"
                      disabled={isSubmitting}
                      aria-label={t("review:appeal.removeFile")}
                      onClick={() => setFiles((prev) => prev.filter((f) => f.id !== item.id))}
                      className="rounded p-1 text-rose-600 hover:bg-rose-50 dark:text-rose-400 dark:hover:bg-rose-950/40"
                    >
                      <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
                    </button>
                  </li>
                ))}
              </ul>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 pt-2">
            <button
              type="button"
              disabled={isSubmitting}
              onClick={onClose}
              className="rounded-xl border border-slate-300 bg-white px-4 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              {t("review:appeal.cancel")}
            </button>
            <button
              type="submit"
              disabled={isSubmitting}
              className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
            >
              {isSubmitting ? t("review:appeal.submitting") : t("review:appeal.submit")}
            </button>
          </div>
        </form>
      </div>
    </div>
  );
}
