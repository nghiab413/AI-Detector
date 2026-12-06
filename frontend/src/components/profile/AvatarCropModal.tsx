/**
 * Stitch S02 - Avatar Crop & Upload Modal (JPG/PNG/WebP <= 2MB).
 * Backend upload & EXIF-strip worker (/me/avatar) is scheduled for Phase 3.
 */

import { Upload, X } from "lucide-react";
import { type ChangeEvent, type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { useToast } from "../ToastProvider";

interface AvatarCropModalProps {
  open: boolean;
  initials: string;
  onClose: () => void;
}

const MAX_AVATAR_BYTES = 2 * 1024 * 1024;
const ALLOWED_TYPES = new Set(["image/jpeg", "image/png", "image/webp"]);

export function AvatarCropModal({ open, initials, onClose }: AvatarCropModalProps): ReactNode {
  const { t } = useTranslation(["profile", "common"]);
  const { pushToast } = useToast();
  const [zoom, setZoom] = useState(115);
  const [previewUrl, setPreviewUrl] = useState<string | null>(null);
  const [fileError, setFileError] = useState<string | null>(null);

  useEffect(() => {
    if (!open) return;
    const handleKey = (e: KeyboardEvent): void => {
      if (e.key === "Escape") onClose();
    };
    document.addEventListener("keydown", handleKey);
    return () => document.removeEventListener("keydown", handleKey);
  }, [open, onClose]);

  useEffect(() => {
    return () => {
      if (previewUrl) URL.revokeObjectURL(previewUrl);
    };
  }, [previewUrl]);

  if (!open) return null;

  const handleFileChange = (e: ChangeEvent<HTMLInputElement>): void => {
    const file = e.target.files?.[0];
    if (!file) return;
    if (!ALLOWED_TYPES.has(file.type) || file.size > MAX_AVATAR_BYTES) {
      setFileError(t("profile.avatarHint", { ns: "profile" }));
      return;
    }
    setFileError(null);
    if (previewUrl) URL.revokeObjectURL(previewUrl);
    setPreviewUrl(URL.createObjectURL(file));
  };

  const handleSave = (): void => {
    pushToast({
      variant: "info",
      title: t("profile.avatarModal.phaseNotice", { ns: "profile" }),
    });
    onClose();
  };

  return (
    <div
      role="dialog"
      aria-modal="true"
      aria-labelledby="avatar-modal-title"
      className="fixed inset-0 z-50 flex items-center justify-center bg-light-inverse-surface/50 p-4"
    >
      <div className="flex w-full max-w-md flex-col gap-gutter-md rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-md dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex items-center justify-between">
          <h3
            id="avatar-modal-title"
            className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface"
          >
            {t("profile.avatarModal.title", { ns: "profile" })}
          </h3>
          <button
            type="button"
            onClick={onClose}
            aria-label={t("actions.close", { ns: "common" })}
            className="flex h-8 w-8 items-center justify-center rounded text-light-on-surface-variant hover:bg-light-surface-container dark:text-dark-on-surface-variant dark:hover:bg-dark-surface-container"
          >
            <X className="h-5 w-5" aria-hidden="true" />
          </button>
        </div>

        <div className="flex flex-col items-center gap-3 rounded-md border-2 border-dashed border-light-outline-variant bg-light-surface-container-low p-6 text-center dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
          {previewUrl ? (
            <img
              src={previewUrl}
              alt={t("profile.avatarTitle", { ns: "profile" })}
              className="h-28 w-28 rounded-full object-cover ring-4 ring-light-primary-container dark:ring-dark-primary-container"
            />
          ) : (
            <div className="flex h-28 w-28 items-center justify-center rounded-full bg-light-primary font-headline text-headline-lg text-light-on-primary ring-4 ring-light-primary-container dark:bg-dark-primary dark:text-dark-on-primary dark:ring-dark-primary-container">
              {initials}
            </div>
          )}
          <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("profile.avatarModal.dropHint", { ns: "profile" })}
          </p>
          <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-label text-label-md text-light-on-surface hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface">
            <Upload className="h-4 w-4" aria-hidden="true" />
            <span>{t("profile.avatarModal.selectFile", { ns: "profile" })}</span>
            <input
              type="file"
              accept="image/jpeg,image/png,image/webp"
              onChange={handleFileChange}
              className="sr-only"
            />
          </label>
          {fileError && (
            <p role="alert" className="font-body text-body-sm text-error">
              {fileError}
            </p>
          )}
        </div>

        <label className="flex flex-col gap-1">
          <div className="flex items-center justify-between">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("profile.avatarModal.zoom", { ns: "profile" })}
            </span>
            <span className="font-mono text-mono-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
              {zoom}%
            </span>
          </div>
          <input
            type="range"
            min={100}
            max={200}
            value={zoom}
            onChange={(e) => setZoom(Number(e.target.value))}
            className="w-full accent-light-primary dark:accent-dark-primary"
          />
        </label>

        <div className="flex items-center justify-end gap-3 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded border border-light-outline-variant bg-light-surface px-4 py-2 font-label text-label-lg text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
          >
            {t("actions.cancel", { ns: "common" })}
          </button>
          <button
            type="button"
            onClick={handleSave}
            className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary shadow-sm dark:bg-dark-primary dark:text-dark-on-primary"
          >
            {t("profile.avatarModal.save", { ns: "profile" })}
          </button>
        </div>
      </div>
    </div>
  );
}
