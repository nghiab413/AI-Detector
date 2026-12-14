/**
 * Positioned & General Review Notes panel with strict Internal vs Author-Visible separation,
 * canned feedback templates, edit/delete revision history, and zero inline styles.
 */

import { useMutation, useQuery, useQueryClient } from "@tanstack/react-query";
import {
  BookmarkPlus,
  Clock,
  Eye,
  Lock,
  MapPin,
  MessageSquare,
  Pencil,
  Trash2,
  X,
} from "lucide-react";
import { type ReactNode, useEffect, useState } from "react";
import { useTranslation } from "react-i18next";
import { formatDateTime, translateErrorCode } from "../../i18n/vi";
import { ApiError } from "../../lib/apiClient";
import {
  createDocumentNote,
  createReviewTemplate,
  deleteReviewNote,
  deleteReviewTemplate,
  listDocumentNotes,
  listReviewTemplates,
  updateReviewNote,
} from "../../lib/reviewApi";
import { useAuth } from "../../lib/useAuth";
import type {
  ImageBboxAnchor,
  NoteAnchorType,
  NoteVisibility,
  ReviewNoteOut,
  TextOffsetAnchor,
} from "../../schemas/review";
import { useToast } from "../ToastProvider";

export interface AnnotationNotesPanelProps {
  documentId: string;
  workspaceId: string;
  versionId?: string | null;
  mediaKind?: "image" | "document" | null;
  isReviewer: boolean;
  isWorkspaceOwner: boolean;
  pendingTextAnchor?: TextOffsetAnchor | null;
  pendingImageAnchor?: ImageBboxAnchor | null;
  selectedNoteId?: string | null;
  onSelectNote?: (note: ReviewNoteOut) => void;
  onClearPendingAnchor?: () => void;
}

export function AnnotationNotesPanel({
  documentId,
  workspaceId,
  versionId,
  mediaKind,
  isReviewer,
  isWorkspaceOwner,
  pendingTextAnchor,
  pendingImageAnchor,
  selectedNoteId,
  onSelectNote,
  onClearPendingAnchor,
}: AnnotationNotesPanelProps): ReactNode {
  const { t } = useTranslation(["review", "errors"]);
  const { user } = useAuth();
  const { pushToast } = useToast();
  const queryClient = useQueryClient();

  const [visibility, setVisibility] = useState<NoteVisibility>(
    isReviewer ? "author_visible" : "author_visible",
  );
  const [anchorType, setAnchorType] = useState<NoteAnchorType>("general");
  const [textStart, setTextStart] = useState<string>("0");
  const [textEnd, setTextEnd] = useState<string>("50");
  const [textQuote, setTextQuote] = useState<string>("");
  const [imageAnchor, setImageAnchor] = useState<ImageBboxAnchor | null>(null);
  const [body, setBody] = useState<string>("");

  const [editingId, setEditingId] = useState<string | null>(null);
  const [editBody, setEditBody] = useState<string>("");
  const [expandedHistoryId, setExpandedHistoryId] = useState<string | null>(null);

  const [showNewTemplate, setShowNewTemplate] = useState(false);
  const [tplTitle, setTplTitle] = useState("");
  const [tplBody, setTplBody] = useState("");

  useEffect(() => {
    if (pendingTextAnchor) {
      setAnchorType("text_offset");
      setTextStart(String(pendingTextAnchor.start));
      setTextEnd(String(pendingTextAnchor.end));
      setTextQuote(pendingTextAnchor.quote ?? "");
      setImageAnchor(null);
    }
  }, [pendingTextAnchor]);

  useEffect(() => {
    if (pendingImageAnchor) {
      setAnchorType("image_bbox");
      setImageAnchor(pendingImageAnchor);
    }
  }, [pendingImageAnchor]);

  const notesQuery = useQuery({
    queryKey: ["document-notes", documentId],
    queryFn: () => listDocumentNotes(documentId),
    enabled: Boolean(documentId),
  });

  const templatesQuery = useQuery({
    queryKey: ["review-templates", workspaceId],
    queryFn: () => listReviewTemplates(workspaceId),
    enabled: Boolean(workspaceId && isReviewer),
  });

  const createNoteMut = useMutation({
    mutationFn: async () => {
      const effectiveVis: NoteVisibility = isReviewer ? visibility : "author_visible";
      const payload: Parameters<typeof createDocumentNote>[1] = {
        document_version_id: versionId ?? null,
        visibility: effectiveVis,
        anchor_type: anchorType,
        body: body.trim(),
      };
      if (anchorType === "text_offset") {
        payload.text_anchor = {
          start: Math.max(0, Number.parseInt(textStart, 10) || 0),
          end: Math.max(1, Number.parseInt(textEnd, 10) || 1),
          quote: textQuote.trim() || null,
        };
      } else if (anchorType === "image_bbox" && imageAnchor) {
        payload.image_anchor = imageAnchor;
      }
      return createDocumentNote(documentId, payload);
    },
    onSuccess: () => {
      setBody("");
      setAnchorType("general");
      setImageAnchor(null);
      onClearPendingAnchor?.();
      pushToast({ variant: "success", title: t("review:notes.created") });
      void queryClient.invalidateQueries({ queryKey: ["document-notes", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
      pushToast({ variant: "error", title: msg });
    },
  });

  const editNoteMut = useMutation({
    mutationFn: ({ noteId, nextBody }: { noteId: string; nextBody: string }) =>
      updateReviewNote(noteId, nextBody),
    onSuccess: () => {
      setEditingId(null);
      setEditBody("");
      pushToast({ variant: "success", title: t("review:notes.updated") });
      void queryClient.invalidateQueries({ queryKey: ["document-notes", documentId] });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
      pushToast({ variant: "error", title: msg });
    },
  });

  const deleteNoteMut = useMutation({
    mutationFn: (noteId: string) => deleteReviewNote(noteId),
    onSuccess: () => {
      pushToast({ variant: "success", title: t("review:notes.deleted") });
      void queryClient.invalidateQueries({ queryKey: ["document-notes", documentId] });
      void queryClient.invalidateQueries({ queryKey: ["review-queue"] });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
      pushToast({ variant: "error", title: msg });
    },
  });

  const createTplMut = useMutation({
    mutationFn: () =>
      createReviewTemplate(workspaceId, {
        title: tplTitle.trim(),
        body: tplBody.trim(),
        default_visibility: visibility,
      }),
    onSuccess: () => {
      setTplTitle("");
      setTplBody("");
      setShowNewTemplate(false);
      pushToast({ variant: "success", title: t("review:notes.templateSaved") });
      void queryClient.invalidateQueries({ queryKey: ["review-templates", workspaceId] });
    },
    onError: (err: unknown) => {
      const msg =
        err instanceof ApiError ? translateErrorCode(err.code, err.message) : t("errors:unknown");
      pushToast({ variant: "error", title: msg });
    },
  });

  const deleteTplMut = useMutation({
    mutationFn: (tplId: string) => deleteReviewTemplate(workspaceId, tplId),
    onSuccess: () => {
      pushToast({ variant: "success", title: t("review:notes.templateDeleted") });
      void queryClient.invalidateQueries({ queryKey: ["review-templates", workspaceId] });
    },
  });

  const notes = notesQuery.data?.items ?? [];
  const templates = templatesQuery.data?.items ?? [];

  const canSubmit =
    body.trim().length > 0 &&
    (anchorType !== "image_bbox" || imageAnchor !== null) &&
    !createNoteMut.isPending;

  return (
    <section
      aria-label={t("review:notes.title", { count: notes.length })}
      className="rounded-2xl border border-slate-200 bg-white p-5 shadow-xs dark:border-slate-800 dark:bg-slate-900"
    >
      <div className="mb-4 flex flex-wrap items-start justify-between gap-2">
        <div>
          <div className="flex items-center gap-2">
            <MessageSquare className="h-5 w-5 text-indigo-600 dark:text-indigo-400" aria-hidden="true" />
            <h3 className="text-base font-semibold text-slate-900 dark:text-white">
              {t("review:notes.title", { count: notes.length })}
            </h3>
          </div>
          <p className="mt-1 text-xs text-slate-600 dark:text-slate-400">
            {t("review:notes.subtitle")}
          </p>
        </div>
      </div>

      {/* Canned Templates Bar (Reviewer only) */}
      {isReviewer && (
        <div className="mb-4 rounded-xl border border-slate-200 bg-slate-50/70 p-3 dark:border-slate-800 dark:bg-slate-950/60">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <label
              htmlFor="canned-template-select"
              className="text-xs font-semibold text-slate-700 dark:text-slate-300"
            >
              {t("review:notes.templatesTitle")}
            </label>
            <button
              type="button"
              onClick={() => setShowNewTemplate((prev) => !prev)}
              className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
            >
              <BookmarkPlus className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("review:notes.createTemplateToggle")}</span>
            </button>
          </div>

          <div className="mt-2 flex flex-wrap items-center gap-2">
            <select
              id="canned-template-select"
              value=""
              onChange={(ev) => {
                const picked = templates.find((tpl) => tpl.id === ev.target.value);
                if (picked) {
                  setBody((prev) => (prev ? `${prev}\n${picked.body}` : picked.body));
                  setVisibility(picked.default_visibility);
                }
              }}
              className="min-w-56 flex-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="">{t("review:notes.templatesSelectPlaceholder")}</option>
              {templates.map((tpl) => (
                <option key={tpl.id} value={tpl.id}>
                  {tpl.title} {tpl.is_builtin ? `(${t("review:notes.builtinBadge")})` : ""}
                </option>
              ))}
            </select>
            {templates
              .filter((tpl) => !tpl.is_builtin)
              .map((tpl) => (
                <span
                  key={tpl.id}
                  className="inline-flex items-center gap-1 rounded-full bg-indigo-50 px-2.5 py-0.5 text-xs text-indigo-800 dark:bg-indigo-950/60 dark:text-indigo-200"
                >
                  <span>{tpl.title}</span>
                  <button
                    type="button"
                    aria-label={t("review:notes.deleteButton")}
                    onClick={() => deleteTplMut.mutate(tpl.id)}
                    className="rounded hover:text-rose-600"
                  >
                    <X className="h-3 w-3" aria-hidden="true" />
                  </button>
                </span>
              ))}
          </div>

          {showNewTemplate && (
            <div className="mt-3 space-y-2 rounded-lg border border-slate-200 bg-white p-3 dark:border-slate-800 dark:bg-slate-900">
              <input
                type="text"
                value={tplTitle}
                onChange={(e) => setTplTitle(e.target.value)}
                placeholder={t("review:notes.templateTitleLabel")}
                aria-label={t("review:notes.templateTitleLabel")}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <textarea
                rows={2}
                value={tplBody}
                onChange={(e) => setTplBody(e.target.value)}
                placeholder={t("review:notes.templateBodyLabel")}
                aria-label={t("review:notes.templateBodyLabel")}
                className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-100"
              />
              <div className="flex justify-end gap-2">
                <button
                  type="button"
                  onClick={() => setShowNewTemplate(false)}
                  className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:text-slate-300"
                >
                  {t("review:notes.cancelEdit")}
                </button>
                <button
                  type="button"
                  disabled={tplTitle.trim().length < 2 || tplBody.trim().length < 5 || createTplMut.isPending}
                  onClick={() => createTplMut.mutate()}
                  className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                >
                  {t("review:notes.templateSave")}
                </button>
              </div>
            </div>
          )}
        </div>
      )}

      {/* Composer */}
      <form
        onSubmit={(e) => {
          e.preventDefault();
          if (canSubmit) createNoteMut.mutate();
        }}
        className="mb-5 space-y-3 rounded-xl border border-slate-200 bg-slate-50/50 p-4 dark:border-slate-800 dark:bg-slate-950/50"
      >
        <div className="grid gap-3 sm:grid-cols-2">
          {isReviewer && (
            <div>
              <label
                htmlFor="note-visibility-select"
                className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
              >
                {t("review:notes.visibilityLabel")}
              </label>
              <select
                id="note-visibility-select"
                value={visibility}
                onChange={(e) => setVisibility(e.target.value as NoteVisibility)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
              >
                <option value="author_visible">{t("review:notes.visibilityAuthor")}</option>
                <option value="internal">{t("review:notes.visibilityInternal")}</option>
              </select>
            </div>
          )}

          <div>
            <label
              htmlFor="note-anchor-select"
              className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
            >
              {t("review:notes.anchorLabel")}
            </label>
            <select
              id="note-anchor-select"
              value={anchorType}
              onChange={(e) => {
                const next = e.target.value as NoteAnchorType;
                setAnchorType(next);
                if (next === "general") {
                  setImageAnchor(null);
                  onClearPendingAnchor?.();
                }
              }}
              className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-xs text-slate-900 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
            >
              <option value="general">{t("review:notes.anchorGeneral")}</option>
              {mediaKind !== "image" && (
                <option value="text_offset">{t("review:notes.anchorText")}</option>
              )}
              {mediaKind === "image" && (
                <option value="image_bbox">{t("review:notes.anchorImage")}</option>
              )}
            </select>
          </div>
        </div>

        {anchorType === "text_offset" && (
          <div className="grid gap-2 sm:grid-cols-3">
            <div>
              <label htmlFor="anchor-text-start" className="block text-xs text-slate-600 dark:text-slate-400">
                {t("review:notes.textStart")}
              </label>
              <input
                id="anchor-text-start"
                type="number"
                min={0}
                value={textStart}
                onChange={(e) => setTextStart(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label htmlFor="anchor-text-end" className="block text-xs text-slate-600 dark:text-slate-400">
                {t("review:notes.textEnd")}
              </label>
              <input
                id="anchor-text-end"
                type="number"
                min={1}
                value={textEnd}
                onChange={(e) => setTextEnd(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
            <div>
              <label htmlFor="anchor-text-quote" className="block text-xs text-slate-600 dark:text-slate-400">
                {t("review:notes.textQuote")}
              </label>
              <input
                id="anchor-text-quote"
                type="text"
                value={textQuote}
                onChange={(e) => setTextQuote(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1 text-xs dark:border-slate-700 dark:bg-slate-900"
              />
            </div>
          </div>
        )}

        {anchorType === "image_bbox" && (
          <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-indigo-200 bg-indigo-50/60 px-3 py-2 text-xs text-indigo-900 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-200">
            <span>
              {imageAnchor
                ? t("review:notes.bboxSummary", {
                    x: Math.round(imageAnchor.x * 100),
                    y: Math.round(imageAnchor.y * 100),
                    w: Math.round(imageAnchor.w * 100),
                    h: Math.round(imageAnchor.h * 100),
                  })
                : t("review:notes.drawBboxHint")}
            </span>
            {imageAnchor && (
              <button
                type="button"
                onClick={() => {
                  setImageAnchor(null);
                  setAnchorType("general");
                  onClearPendingAnchor?.();
                }}
                className="font-semibold underline"
              >
                {t("review:notes.clearAnchor")}
              </button>
            )}
          </div>
        )}

        <div>
          <label
            htmlFor="note-body-textarea"
            className="block text-xs font-semibold text-slate-700 dark:text-slate-300"
          >
            {t("review:notes.bodyLabel")}
          </label>
          <textarea
            id="note-body-textarea"
            rows={3}
            value={body}
            onChange={(e) => setBody(e.target.value)}
            placeholder={t("review:notes.bodyPlaceholder")}
            className="mt-1 w-full rounded-xl border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-900 dark:text-slate-100"
          />
        </div>

        <div className="flex justify-end">
          <button
            type="submit"
            disabled={!canSubmit}
            className="rounded-xl bg-indigo-600 px-4 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
          >
            {t("review:notes.submit")}
          </button>
        </div>
      </form>

      {/* Notes Feed */}
      {notes.length === 0 ? (
        <p className="rounded-xl border border-dashed border-slate-300 p-4 text-center text-xs text-slate-500 dark:border-slate-700 dark:text-slate-400">
          {t("review:notes.empty")}
        </p>
      ) : (
        <ul className="space-y-3">
          {notes.map((note) => {
            const isMine = user?.id === note.author_id;
            const canEdit = isMine || (isWorkspaceOwner && note.visibility === "internal");
            const canDelete = isMine || isWorkspaceOwner;
            const isSelected = selectedNoteId === note.id;
            const isEditing = editingId === note.id;
            const showHist = expandedHistoryId === note.id;

            return (
              <li
                key={note.id}
                className={`rounded-xl border p-3.5 transition ${
                  isSelected
                    ? "border-indigo-500 bg-indigo-50/40 dark:border-indigo-400 dark:bg-indigo-950/30"
                    : note.visibility === "internal"
                      ? "border-amber-200 bg-amber-50/40 dark:border-amber-900/70 dark:bg-amber-950/20"
                      : "border-slate-200 bg-white dark:border-slate-800 dark:bg-slate-950/60"
                }`}
              >
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-xs font-semibold text-slate-900 dark:text-white">
                      {note.author_name || "—"}
                    </span>
                    <span
                      className={`inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                        note.visibility === "internal"
                          ? "bg-amber-100 text-amber-900 dark:bg-amber-950 dark:text-amber-200"
                          : "bg-sky-100 text-sky-900 dark:bg-sky-950 dark:text-sky-200"
                      }`}
                    >
                      {note.visibility === "internal" ? (
                        <Lock className="h-3 w-3" aria-hidden="true" />
                      ) : (
                        <Eye className="h-3 w-3" aria-hidden="true" />
                      )}
                      <span>
                        {note.visibility === "internal"
                          ? t("review:notes.visibilityInternal")
                          : t("review:notes.visibilityAuthor")}
                      </span>
                    </span>
                    {note.anchor_type !== "general" && (
                      <button
                        type="button"
                        onClick={() => onSelectNote?.(note)}
                        className="inline-flex items-center gap-1 rounded-full bg-indigo-100 px-2 py-0.5 text-[11px] font-semibold text-indigo-800 hover:bg-indigo-200 dark:bg-indigo-950 dark:text-indigo-200"
                      >
                        <MapPin className="h-3 w-3" aria-hidden="true" />
                        <span>
                          {note.anchor_type === "image_bbox"
                            ? t("review:notes.anchorImage")
                            : t("review:notes.anchorText")}
                        </span>
                      </button>
                    )}
                    {note.is_edited && (
                      <span className="text-[11px] italic text-slate-500 dark:text-slate-400">
                        ({t("review:notes.editedBadge")})
                      </span>
                    )}
                  </div>
                  <span className="text-[11px] text-slate-500 dark:text-slate-400">
                    {formatDateTime(note.created_at)}
                  </span>
                </div>

                {note.anchor_type === "text_offset" && note.anchor_json && (
                  <p className="mt-1.5 rounded bg-slate-100 px-2 py-1 font-mono text-[11px] text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                    [{String(note.anchor_json.start ?? 0)}–{String(note.anchor_json.end ?? 0)}]
                    {typeof note.anchor_json.quote === "string" && note.anchor_json.quote
                      ? ` “${note.anchor_json.quote}”`
                      : ""}
                  </p>
                )}

                {isEditing ? (
                  <div className="mt-2 space-y-2">
                    <textarea
                      rows={3}
                      value={editBody}
                      onChange={(e) => setEditBody(e.target.value)}
                      aria-label={t("review:notes.bodyLabel")}
                      className="w-full rounded-lg border border-slate-300 bg-white px-2.5 py-1.5 text-sm dark:border-slate-700 dark:bg-slate-900"
                    />
                    <div className="flex justify-end gap-2">
                      <button
                        type="button"
                        onClick={() => setEditingId(null)}
                        className="rounded-lg border border-slate-300 px-3 py-1 text-xs font-medium text-slate-700 dark:border-slate-700 dark:text-slate-300"
                      >
                        {t("review:notes.cancelEdit")}
                      </button>
                      <button
                        type="button"
                        disabled={!editBody.trim() || editNoteMut.isPending}
                        onClick={() =>
                          editNoteMut.mutate({ noteId: note.id, nextBody: editBody.trim() })
                        }
                        className="rounded-lg bg-indigo-600 px-3 py-1 text-xs font-semibold text-white hover:bg-indigo-700"
                      >
                        {t("review:notes.saveEdit")}
                      </button>
                    </div>
                  </div>
                ) : (
                  <p className="mt-2 whitespace-pre-wrap break-words text-sm leading-relaxed text-slate-800 dark:text-slate-200">
                    {note.body}
                  </p>
                )}

                <div className="mt-2.5 flex flex-wrap items-center gap-3 text-xs">
                  {canEdit && !isEditing && (
                    <button
                      type="button"
                      onClick={() => {
                        setEditingId(note.id);
                        setEditBody(note.body);
                      }}
                      className="inline-flex items-center gap-1 text-slate-600 hover:text-indigo-600 dark:text-slate-400 dark:hover:text-indigo-400"
                    >
                      <Pencil className="h-3 w-3" aria-hidden="true" />
                      <span>{t("review:notes.editButton")}</span>
                    </button>
                  )}
                  {canDelete && (
                    <button
                      type="button"
                      disabled={deleteNoteMut.isPending}
                      onClick={() => deleteNoteMut.mutate(note.id)}
                      className="inline-flex items-center gap-1 text-rose-600 hover:text-rose-700 dark:text-rose-400"
                    >
                      <Trash2 className="h-3 w-3" aria-hidden="true" />
                      <span>{t("review:notes.deleteButton")}</span>
                    </button>
                  )}
                  {note.revisions.length > 0 && (
                    <button
                      type="button"
                      onClick={() => setExpandedHistoryId(showHist ? null : note.id)}
                      className="inline-flex items-center gap-1 text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
                    >
                      <Clock className="h-3 w-3" aria-hidden="true" />
                      <span>{t("review:notes.historyToggle", { count: note.revisions.length })}</span>
                    </button>
                  )}
                </div>

                {showHist && note.revisions.length > 0 && (
                  <div className="mt-2.5 space-y-1.5 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs dark:border-slate-800 dark:bg-slate-900">
                    {note.revisions.map((rev) => (
                      <div key={rev.id} className="border-b border-slate-200 pb-1.5 last:border-b-0 last:pb-0 dark:border-slate-800">
                        <div className="flex justify-between text-[11px] text-slate-500 dark:text-slate-400">
                          <span>
                            {rev.actor_name || "—"} ·{" "}
                            {rev.action === "edited"
                              ? t("review:notes.historyActionEdited")
                              : t("review:notes.historyActionDeleted")}
                          </span>
                          <span>{formatDateTime(rev.created_at)}</span>
                        </div>
                        <p className="mt-0.5 line-through text-slate-500 dark:text-slate-400">
                          {rev.previous_body}
                        </p>
                      </div>
                    ))}
                  </div>
                )}
              </li>
            );
          })}
        </ul>
      )}
    </section>
  );
}
