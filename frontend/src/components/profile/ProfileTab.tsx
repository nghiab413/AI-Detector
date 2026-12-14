/**
 * Stitch S02 - Personal Profile Tab wired to /api/v1/me/profile, /api/v1/me/avatar,
 * and /api/v1/auth/verify-email/request.
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import { BadgeCheck, Camera, Edit3, Trash2 } from "lucide-react";
import { type ReactNode, useEffect, useRef, useState } from "react";
import { useTranslation } from "react-i18next";
import { setActiveLocale } from "../../i18n";
import { formatDateTime } from "../../i18n/vi";
import {
  ApiError,
  deleteMyAvatar,
  getMyProfile,
  requestEmailVerification,
  updateProfilePreferences,
} from "../../lib/apiClient";
import type { UserPublic } from "../../schemas/api";
import { useToast } from "../ToastProvider";
import { AvatarCropModal } from "./AvatarCropModal";

interface ProfileTabProps {
  user: UserPublic | null;
}

export function ProfileTab({ user }: ProfileTabProps): ReactNode {
  const { t } = useTranslation(["profile", "common"]);
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const profileQuery = useQuery({
    queryKey: ["me", "profile"],
    queryFn: getMyProfile,
    enabled: Boolean(user),
  });
  const profile = profileQuery.data;

  const initialName = profile?.display_name ?? user?.display_name ?? "";
  const initialTz = profile?.timezone ?? user?.timezone ?? "Asia/Ho_Chi_Minh";
  const initialLocale = (profile?.locale ?? user?.locale) === "en" ? "en" : "vi";
  const initialBio = profile?.bio ?? "";
  const effectiveVerifiedAt = profile?.email_verified_at ?? user?.email_verified_at;
  const effectiveAvatarUrl = profile?.avatar_url ?? null;

  const [displayName, setDisplayName] = useState(initialName);
  const [timezone, setTimezone] = useState(initialTz);
  const [locale, setLocale] = useState<"vi" | "en">(initialLocale);
  const [bio, setBio] = useState(initialBio);
  const [avatarModalOpen, setAvatarModalOpen] = useState(false);
  const [saving, setSaving] = useState(false);
  const [deletingAvatar, setDeletingAvatar] = useState(false);
  const [sendingVerify, setSendingVerify] = useState(false);
  const refreshTimerRef = useRef<number | null>(null);
  const hasUserEditedRef = useRef(false);

  useEffect(() => {
    if (!profile || hasUserEditedRef.current) return;
    setDisplayName(profile.display_name ?? "");
    setTimezone(profile.timezone ?? "Asia/Ho_Chi_Minh");
    setLocale(profile.locale === "en" ? "en" : "vi");
    setBio(profile.bio ?? "");
  }, [profile]);

  useEffect(() => {
    return () => {
      if (refreshTimerRef.current !== null) {
        window.clearTimeout(refreshTimerRef.current);
      }
    };
  }, []);

  const isDirty =
    displayName !== initialName ||
    timezone !== initialTz ||
    locale !== initialLocale ||
    bio !== initialBio;

  const displayTitle = displayName.trim() || profile?.email || user?.email || "—";
  const initials =
    displayTitle
      .split(/\s+/)
      .filter(Boolean)
      .slice(0, 2)
      .map((part) => part[0]?.toUpperCase() ?? "")
      .join("") || "U";

  const handleDiscard = (): void => {
    hasUserEditedRef.current = false;
    setDisplayName(initialName);
    setTimezone(initialTz);
    setLocale(initialLocale);
    setBio(initialBio);
  };

  const handleSave = async (): Promise<void> => {
    if (saving) return;
    setSaving(true);
    try {
      const updated = await updateProfilePreferences({
        display_name: displayName.trim(),
        bio: bio.trim(),
        timezone,
        locale,
      });
      hasUserEditedRef.current = false;
      setDisplayName(updated.display_name ?? "");
      setBio(updated.bio ?? "");
      setTimezone(updated.timezone ?? "Asia/Ho_Chi_Minh");
      setLocale(updated.locale === "en" ? "en" : "vi");
      if (locale !== initialLocale) {
        await setActiveLocale(locale);
      }
      await queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
      pushToast({
        variant: "success",
        title: t("profile.savedToast", { ns: "profile" }),
      });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title:
          err instanceof ApiError
            ? err.details[0]?.message || err.message
            : t("profile.saveError", { ns: "profile" }),
      });
    } finally {
      setSaving(false);
    }
  };

  const handleDeleteAvatar = async (): Promise<void> => {
    if (deletingAvatar) return;
    setDeletingAvatar(true);
    try {
      await deleteMyAvatar();
      await queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
      pushToast({
        variant: "success",
        title: t("profile.avatarRemovedToast", { ns: "profile" }),
      });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title: err instanceof ApiError ? err.message : t("profile.saveError", { ns: "profile" }),
      });
    } finally {
      setDeletingAvatar(false);
    }
  };

  const handleResendVerify = async (): Promise<void> => {
    if (sendingVerify) return;
    setSendingVerify(true);
    try {
      await requestEmailVerification();
      pushToast({
        variant: "success",
        title: t("profile.verifyEmailSentToast", { ns: "profile" }),
      });
    } catch (err: unknown) {
      pushToast({
        variant: "error",
        title: err instanceof ApiError ? err.message : t("profile.saveError", { ns: "profile" }),
      });
    } finally {
      setSendingVerify(false);
    }
  };

  const handleAvatarUploaded = (): void => {
    void queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
    if (refreshTimerRef.current !== null) {
      window.clearTimeout(refreshTimerRef.current);
    }
    refreshTimerRef.current = window.setTimeout(() => {
      void queryClient.invalidateQueries({ queryKey: ["me", "profile"] });
    }, 1500);
  };

  return (
    <div className="flex flex-col gap-gutter-lg">
      {/* Avatar Card */}
      <section className="flex flex-wrap items-center justify-between gap-6 rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex items-center gap-5">
          {effectiveAvatarUrl ? (
            <img
              src={effectiveAvatarUrl}
              alt={displayTitle}
              className="h-20 w-20 rounded-full border-2 border-light-primary-container object-cover dark:border-dark-primary-container"
            />
          ) : (
            <div className="flex h-20 w-20 items-center justify-center rounded-full border-2 border-light-primary-container bg-light-primary font-headline text-headline-lg text-light-on-primary dark:border-dark-primary-container dark:bg-dark-primary dark:text-dark-on-primary">
              {initials}
            </div>
          )}
          <div className="flex flex-col gap-1">
            <h2 className="font-title text-title-lg text-light-on-surface dark:text-dark-on-surface">
              {displayTitle}
            </h2>
            <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
              {t("profile.avatarHint", { ns: "profile" })}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {effectiveAvatarUrl && (
            <button
              type="button"
              disabled={deletingAvatar}
              onClick={() => void handleDeleteAvatar()}
              className="inline-flex items-center gap-1.5 rounded border border-error px-3 py-2 font-label text-label-md text-error hover:bg-error-container disabled:opacity-50"
            >
              <Trash2 className="h-4 w-4" aria-hidden="true" />
              <span>{t("profile.removeAvatar", { ns: "profile" })}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setAvatarModalOpen(true)}
            className="inline-flex items-center gap-gutter-sm rounded border border-light-outline-variant bg-light-surface px-4 py-2 font-label text-label-lg text-light-on-surface shadow-xs hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          >
            <Camera className="h-4 w-4" aria-hidden="true" />
            <span>{t("profile.changeAvatar", { ns: "profile" })}</span>
          </button>
        </div>
      </section>

      {/* Profile Form Card */}
      <section className="flex flex-col gap-gutter-lg rounded-md border border-light-outline-variant bg-light-surface p-6 shadow-xs dark:border-dark-outline-variant dark:bg-dark-surface">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <h2 className="font-title text-title-md text-light-on-surface dark:text-dark-on-surface">
            {t("profile.infoTitle", { ns: "profile" })}
          </h2>
          <span className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
            {t("profile.createdAt", { ns: "profile" })}: {formatDateTime(user?.created_at)}
          </span>
        </div>

        <div className="grid grid-cols-1 gap-gutter-md md:grid-cols-2">
          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("profile.displayName", { ns: "profile" })}
            </span>
            <input
              type="text"
              value={displayName}
              onChange={(e) => {
                hasUserEditedRef.current = true;
                setDisplayName(e.target.value);
              }}
              placeholder={t("profile.displayNamePlaceholder", { ns: "profile" })}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            />
          </label>

          <div className="flex flex-col gap-gutter-xs">
            <div className="flex items-center justify-between">
              <label
                htmlFor="profile-email-readonly"
                className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface"
              >
                {t("profile.email", { ns: "profile" })}
              </label>
              <div className="flex items-center gap-2">
                <span
                  className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 font-label text-label-sm ${
                    effectiveVerifiedAt
                      ? "bg-success-container text-on-success-container"
                      : "bg-warning-container text-on-warning-container"
                  }`}
                >
                  <BadgeCheck className="h-3.5 w-3.5" aria-hidden="true" />
                  <span>
                    {effectiveVerifiedAt
                      ? t("profile.verified", { ns: "profile" })
                      : t("profile.unverified", { ns: "profile" })}
                  </span>
                </span>
                {!effectiveVerifiedAt && (
                  <button
                    type="button"
                    disabled={sendingVerify}
                    onClick={() => void handleResendVerify()}
                    className="font-label text-label-sm text-light-primary hover:underline disabled:opacity-50 dark:text-dark-primary"
                  >
                    {t("profile.resendVerify", { ns: "profile" })}
                  </button>
                )}
              </div>
            </div>
            <input
              id="profile-email-readonly"
              type="email"
              value={user?.email ?? "—"}
              readOnly
              className="rounded border border-light-outline-variant bg-light-surface-container-low px-3 py-2.5 font-body text-body-md text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low dark:text-dark-on-surface-variant"
            />
          </div>

          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("profile.timezone", { ns: "profile" })}
            </span>
            <select
              value={timezone}
              onChange={(e) => {
                hasUserEditedRef.current = true;
                setTimezone(e.target.value);
              }}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            >
              <option value="Asia/Ho_Chi_Minh">(UTC+07:00) Asia/Ho_Chi_Minh</option>
              <option value="UTC">(UTC+00:00) UTC</option>
              <option value="America/Los_Angeles">(UTC-08:00) America/Los_Angeles</option>
            </select>
          </label>

          <label className="flex flex-col gap-gutter-xs">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("profile.language", { ns: "profile" })}
            </span>
            <select
              value={locale}
              onChange={(e) => {
                hasUserEditedRef.current = true;
                setLocale(e.target.value === "en" ? "en" : "vi");
              }}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            >
              <option value="vi">Tiếng Việt</option>
              <option value="en">English</option>
            </select>
          </label>

          <label className="flex flex-col gap-gutter-xs md:col-span-2">
            <span className="font-label text-label-md text-light-on-surface dark:text-dark-on-surface">
              {t("profile.bio", { ns: "profile" })}
            </span>
            <textarea
              rows={3}
              value={bio}
              onChange={(e) => {
                hasUserEditedRef.current = true;
                setBio(e.target.value);
              }}
              placeholder={t("profile.bioPlaceholder", { ns: "profile" })}
              className="rounded border border-light-outline-variant bg-light-surface px-3 py-2.5 font-body text-body-md text-light-on-surface focus:border-light-primary focus:ring-2 focus:ring-light-primary-container focus:outline-none dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            />
          </label>
        </div>
      </section>

      {/* Sticky Unsaved Changes Bar */}
      {isDirty && (
        <footer className="sticky bottom-0 z-20 flex flex-wrap items-center justify-between gap-4 rounded-md border border-light-outline-variant bg-light-surface px-6 py-3 shadow-md dark:border-dark-outline-variant dark:bg-dark-surface">
          <div className="flex items-center gap-2 text-warning">
            <Edit3 className="h-4 w-4" aria-hidden="true" />
            <span className="font-label text-label-md">
              {t("profile.unsavedChanges", { ns: "profile" })}
            </span>
          </div>
          <div className="flex items-center gap-3">
            <button
              type="button"
              onClick={handleDiscard}
              className="rounded border border-light-outline-variant bg-light-surface px-4 py-2 font-label text-label-lg text-light-on-surface dark:border-dark-outline-variant dark:bg-dark-surface dark:text-dark-on-surface"
            >
              {t("actions.cancel", { ns: "common" })}
            </button>
            <button
              type="button"
              disabled={saving}
              onClick={() => void handleSave()}
              className="rounded bg-light-primary px-4 py-2 font-label text-label-lg text-light-on-primary shadow-sm disabled:opacity-60 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              {t("actions.save", { ns: "common" })}
            </button>
          </div>
        </footer>
      )}

      <AvatarCropModal
        open={avatarModalOpen}
        initials={initials}
        onClose={() => setAvatarModalOpen(false)}
        onUploaded={handleAvatarUploaded}
      />
    </div>
  );
}
