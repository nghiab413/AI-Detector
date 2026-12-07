/**
 * Stitch S06 Left Panel: Library Scope (All / Mine / Trash), Folder Hierarchy Tree & Colored Tags.
 * Zero inline style attributes (strict CSP); depth indented via discrete Tailwind classes.
 */

import {
  Check,
  Edit3,
  Folder,
  FolderOpen,
  FolderPlus,
  Plus,
  Tag as TagIcon,
  Trash2,
  X,
} from "lucide-react";
import { type ReactNode, useMemo, useState } from "react";
import { useTranslation } from "react-i18next";
import { getCampaignColorClasses } from "../../lib/calendarTz";
import type { CampaignColor, FolderOut, TagOut } from "../../schemas/api";

const DEPTH_PADDING_CLASSES = ["pl-2", "pl-5", "pl-8", "pl-11", "pl-14", "pl-16"] as const;

const TAG_COLORS: readonly CampaignColor[] = [
  "indigo",
  "teal",
  "amber",
  "rose",
  "emerald",
  "sky",
  "violet",
  "slate",
];

interface FolderTreeSidebarProps {
  folders: readonly FolderOut[];
  tags: readonly TagOut[];
  selectedFolderId: string; // "" = all folders, "root" = unfiled, or UUID
  selectedTagIds: readonly string[];
  activeView: "all" | "mine" | "trash";
  trashCount: number;
  canManageFolders: boolean;
  canManageTags: boolean;
  onSelectView: (view: "all" | "mine" | "trash") => void;
  onSelectFolder: (folderId: string) => void;
  onToggleTag: (tagId: string) => void;
  onCreateFolder: (name: string, parentId: string | null) => Promise<void>;
  onUpdateFolder: (folderId: string, payload: { name?: string; parent_id?: string | null }) => Promise<void>;
  onDeleteFolder: (folderId: string) => Promise<void>;
  onCreateTag: (name: string, color: CampaignColor) => Promise<void>;
  onDeleteTag: (tagId: string) => Promise<void>;
}

interface TreeFolderNode extends FolderOut {
  children: TreeFolderNode[];
}

function buildFolderTree(folders: readonly FolderOut[]): TreeFolderNode[] {
  const byId = new Map<string, TreeFolderNode>();
  for (const f of folders) {
    byId.set(f.id, { ...f, children: [] });
  }
  const roots: TreeFolderNode[] = [];
  for (const node of byId.values()) {
    if (node.parent_id && byId.has(node.parent_id)) {
      byId.get(node.parent_id)?.children.push(node);
    } else {
      roots.push(node);
    }
  }
  const sortNodes = (list: TreeFolderNode[]): void => {
    list.sort((a, b) => a.name.localeCompare(b.name));
    for (const item of list) {
      sortNodes(item.children);
    }
  };
  sortNodes(roots);
  return roots;
}

export function FolderTreeSidebar({
  folders,
  tags,
  selectedFolderId,
  selectedTagIds,
  activeView,
  trashCount,
  canManageFolders,
  canManageTags,
  onSelectView,
  onSelectFolder,
  onToggleTag,
  onCreateFolder,
  onUpdateFolder,
  onDeleteFolder,
  onCreateTag,
  onDeleteTag,
}: FolderTreeSidebarProps): ReactNode {
  const { t } = useTranslation(["documents", "common"]);
  const [creatingFolder, setCreatingFolder] = useState(false);
  const [newFolderName, setNewFolderName] = useState("");
  const [newFolderParent, setNewFolderParent] = useState<string>("");
  const [editingFolder, setEditingFolder] = useState<FolderOut | null>(null);
  const [editFolderName, setEditFolderName] = useState("");
  const [editFolderParent, setEditFolderParent] = useState<string>("");
  const [confirmDeleteFolder, setConfirmDeleteFolder] = useState<FolderOut | null>(null);

  const [creatingTag, setCreatingTag] = useState(false);
  const [newTagName, setNewTagName] = useState("");
  const [newTagColor, setNewTagColor] = useState<CampaignColor>("indigo");
  const [busy, setBusy] = useState(false);

  const tree = useMemo(() => buildFolderTree(folders), [folders]);

  const handleCreateFolderSubmit = async (): Promise<void> => {
    const trimmed = newFolderName.trim();
    if (!trimmed) return;
    setBusy(true);
    try {
      await onCreateFolder(trimmed, newFolderParent || null);
      setNewFolderName("");
      setNewFolderParent("");
      setCreatingFolder(false);
    } finally {
      setBusy(false);
    }
  };

  const handleEditFolderSubmit = async (): Promise<void> => {
    if (!editingFolder) return;
    const trimmed = editFolderName.trim();
    if (!trimmed) return;
    setBusy(true);
    try {
      await onUpdateFolder(editingFolder.id, {
        name: trimmed,
        parent_id: editFolderParent || null,
      });
      setEditingFolder(null);
    } finally {
      setBusy(false);
    }
  };

  const handleDeleteFolderConfirm = async (): Promise<void> => {
    if (!confirmDeleteFolder) return;
    setBusy(true);
    try {
      await onDeleteFolder(confirmDeleteFolder.id);
      setConfirmDeleteFolder(null);
    } finally {
      setBusy(false);
    }
  };

  const handleCreateTagSubmit = async (): Promise<void> => {
    const trimmed = newTagName.trim();
    if (!trimmed) return;
    setBusy(true);
    try {
      await onCreateTag(trimmed, newTagColor);
      setNewTagName("");
      setCreatingTag(false);
    } finally {
      setBusy(false);
    }
  };

  const renderNode = (node: TreeFolderNode): ReactNode => {
    const padCls = DEPTH_PADDING_CLASSES[Math.min(node.depth, 5)] ?? "pl-2";
    const isSelected = activeView !== "trash" && selectedFolderId === node.id;

    return (
      <div key={node.id} className="space-y-0.5">
        <div
          className={`group flex items-center justify-between gap-1 rounded py-1.5 pr-1.5 ${padCls} ${
            isSelected
              ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
              : "text-light-on-surface hover:bg-light-surface-container-low dark:text-dark-on-surface dark:hover:bg-dark-surface-container-low"
          }`}
        >
          <button
            type="button"
            onClick={() => {
              if (activeView === "trash") onSelectView("all");
              onSelectFolder(node.id);
            }}
            className="flex min-w-0 flex-1 items-center gap-2 text-left font-body text-body-sm"
          >
            {isSelected ? (
              <FolderOpen className="h-4 w-4 shrink-0" aria-hidden="true" />
            ) : (
              <Folder className="h-4 w-4 shrink-0" aria-hidden="true" />
            )}
            <span className="truncate">{node.name}</span>
          </button>

          {canManageFolders && (
            <div className="flex shrink-0 items-center gap-0.5 opacity-80 group-hover:opacity-100">
              <button
                type="button"
                aria-label={`${t("sidebar.editFolderTitle", { ns: "documents" })}: ${node.name}`}
                onClick={() => {
                  setEditingFolder(node);
                  setEditFolderName(node.name);
                  setEditFolderParent(node.parent_id ?? "");
                }}
                className="rounded p-1 hover:bg-black/10 dark:hover:bg-white/10"
              >
                <Edit3 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
              <button
                type="button"
                aria-label={`${t("sidebar.deleteFolderTitle", { ns: "documents" })}: ${node.name}`}
                onClick={() => setConfirmDeleteFolder(node)}
                className="rounded p-1 text-error hover:bg-error-container/50"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
              </button>
            </div>
          )}
        </div>
        {node.children.map((child) => renderNode(child))}
      </div>
    );
  };

  return (
    <aside
      aria-label={t("sidebar.foldersTitle", { ns: "documents" })}
      className="w-full shrink-0 space-y-5 rounded-md border border-light-outline-variant bg-light-surface p-4 dark:border-dark-outline-variant dark:bg-dark-surface lg:w-64"
    >
      {/* View Scope Tabs: All / Mine / Trash */}
      <div className="space-y-1">
        <button
          type="button"
          onClick={() => {
            onSelectView("all");
            onSelectFolder("");
          }}
          className={`flex w-full items-center justify-between rounded px-3 py-2 text-left font-label text-label-md ${
            activeView === "all" && selectedFolderId === ""
              ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          }`}
        >
          <span>{t("tabs.all", { ns: "documents" })}</span>
        </button>
        <button
          type="button"
          onClick={() => {
            onSelectView("mine");
            onSelectFolder("");
          }}
          className={`flex w-full items-center justify-between rounded px-3 py-2 text-left font-label text-label-md ${
            activeView === "mine" && selectedFolderId === ""
              ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          }`}
        >
          <span>{t("tabs.mine", { ns: "documents" })}</span>
        </button>
        <button
          type="button"
          onClick={() => onSelectView("trash")}
          className={`flex w-full items-center justify-between rounded px-3 py-2 text-left font-label text-label-md ${
            activeView === "trash"
              ? "bg-error-container text-on-error-container"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          }`}
        >
          <span className="inline-flex items-center gap-2">
            <Trash2 className="h-4 w-4" aria-hidden="true" />
            <span>{t("tabs.trash", { ns: "documents" })}</span>
          </span>
          {trashCount > 0 && (
            <span className="rounded-full bg-error/15 px-2 py-0.5 font-mono text-mono-sm text-error tabular-nums">
              {trashCount}
            </span>
          )}
        </button>
      </div>

      {/* Folders Section */}
      <div className="space-y-2 border-t border-light-outline-variant pt-4 dark:border-dark-outline-variant">
        <div className="flex items-center justify-between">
          <h2 className="font-label text-label-md uppercase tracking-wide text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("sidebar.foldersTitle", { ns: "documents" })}
          </h2>
          {canManageFolders && (
            <button
              type="button"
              onClick={() => setCreatingFolder((prev) => !prev)}
              aria-label={t("actions.newFolder", { ns: "documents" })}
              className="rounded p-1 text-light-primary hover:bg-light-primary-container/50 dark:text-dark-primary"
            >
              <FolderPlus className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>

        <button
          type="button"
          onClick={() => {
            if (activeView === "trash") onSelectView("all");
            onSelectFolder("root");
          }}
          className={`flex w-full items-center gap-2 rounded px-2 py-1.5 text-left font-body text-body-sm ${
            activeView !== "trash" && selectedFolderId === "root"
              ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
              : "text-light-on-surface-variant hover:bg-light-surface-container-low dark:text-dark-on-surface-variant"
          }`}
        >
          <FolderOpen className="h-4 w-4 shrink-0" aria-hidden="true" />
          <span>{t("sidebar.unfiledFolder", { ns: "documents" })}</span>
        </button>

        {tree.length === 0 ? (
          <p className="px-2 font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("sidebar.emptyFolders", { ns: "documents" })}
          </p>
        ) : (
          <div className="space-y-0.5">{tree.map((node) => renderNode(node))}</div>
        )}

        {creatingFolder && (
          <div className="space-y-2 rounded border border-light-outline-variant bg-light-surface-container-low p-2.5 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <input
              type="text"
              value={newFolderName}
              onChange={(e) => setNewFolderName(e.target.value)}
              placeholder={t("sidebar.folderPrompt", { ns: "documents" })}
              aria-label={t("sidebar.folderPrompt", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
            />
            <select
              value={newFolderParent}
              onChange={(e) => setNewFolderParent(e.target.value)}
              aria-label={t("modals.moveLabel", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-2 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <option value="">{t("sidebar.folderParentRoot", { ns: "documents" })}</option>
              {folders
                .filter((f) => f.depth < 5)
                .map((f) => (
                  <option key={f.id} value={f.id}>
                    {"— ".repeat(f.depth)}
                    {f.name}
                  </option>
                ))}
            </select>
            <div className="flex justify-end gap-1.5">
              <button
                type="button"
                onClick={() => setCreatingFolder(false)}
                className="rounded border border-light-outline-variant px-2 py-1 font-label text-label-sm dark:border-dark-outline-variant"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy || !newFolderName.trim()}
                onClick={() => void handleCreateFolderSubmit()}
                className="rounded bg-light-primary px-2.5 py-1 font-label text-label-sm text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.confirm", { ns: "common" })}
              </button>
            </div>
          </div>
        )}

        {editingFolder && (
          <div className="space-y-2 rounded border border-light-outline-variant bg-light-surface-container-low p-2.5 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <p className="font-label text-label-sm">
              {t("sidebar.editFolderTitle", { ns: "documents" })}
            </p>
            <input
              type="text"
              value={editFolderName}
              onChange={(e) => setEditFolderName(e.target.value)}
              aria-label={t("sidebar.folderRenamePrompt", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
            />
            <select
              value={editFolderParent}
              onChange={(e) => setEditFolderParent(e.target.value)}
              aria-label={t("modals.moveLabel", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-2 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <option value="">{t("sidebar.folderParentRoot", { ns: "documents" })}</option>
              {folders
                .filter((f) => f.id !== editingFolder.id)
                .map((f) => (
                  <option key={f.id} value={f.id}>
                    {"— ".repeat(f.depth)}
                    {f.name}
                  </option>
                ))}
            </select>
            <div className="flex justify-end gap-1.5">
              <button
                type="button"
                onClick={() => setEditingFolder(null)}
                className="rounded border border-light-outline-variant px-2 py-1 font-label text-label-sm dark:border-dark-outline-variant"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy || !editFolderName.trim()}
                onClick={() => void handleEditFolderSubmit()}
                className="rounded bg-light-primary px-2.5 py-1 font-label text-label-sm text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.save", { ns: "common" })}
              </button>
            </div>
          </div>
        )}

        {confirmDeleteFolder && (
          <div
            role="alertdialog"
            aria-label={t("sidebar.deleteFolderTitle", { ns: "documents" })}
            className="space-y-2 rounded border border-error bg-error-container/40 p-2.5"
          >
            <p className="font-body text-body-sm text-on-error-container">
              {t("sidebar.deleteFolderConfirm", { ns: "documents" })}
            </p>
            <div className="flex justify-end gap-1.5">
              <button
                type="button"
                onClick={() => setConfirmDeleteFolder(null)}
                className="rounded border border-light-outline-variant bg-light-surface px-2 py-1 font-label text-label-sm dark:bg-dark-surface"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleDeleteFolderConfirm()}
                className="rounded bg-error px-2.5 py-1 font-label text-label-sm text-on-error disabled:opacity-50"
              >
                {t("actions.delete", { ns: "common" })}
              </button>
            </div>
          </div>
        )}
      </div>

      {/* Tags Section */}
      <div className="space-y-2 border-t border-light-outline-variant pt-4 dark:border-dark-outline-variant">
        <div className="flex items-center justify-between">
          <h2 className="font-label text-label-md uppercase tracking-wide text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("sidebar.tagsTitle", { ns: "documents" })}
          </h2>
          {canManageTags && (
            <button
              type="button"
              onClick={() => setCreatingTag((prev) => !prev)}
              aria-label={t("actions.newTag", { ns: "documents" })}
              className="rounded p-1 text-light-primary hover:bg-light-primary-container/50 dark:text-dark-primary"
            >
              <Plus className="h-4 w-4" aria-hidden="true" />
            </button>
          )}
        </div>

        {tags.length === 0 ? (
          <p className="font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("sidebar.emptyTags", { ns: "documents" })}
          </p>
        ) : (
          <div className="flex flex-wrap gap-1.5">
            {tags.map((tag) => {
              const cls = getCampaignColorClasses(tag.color);
              const active = selectedTagIds.includes(tag.id);
              return (
                <div
                  key={tag.id}
                  className={`inline-flex items-center gap-1 rounded-full border px-2 py-0.5 font-label text-label-sm ${
                    active
                      ? "border-light-primary bg-light-primary text-light-on-primary dark:border-dark-primary dark:bg-dark-primary dark:text-dark-on-primary"
                      : cls.badge
                  }`}
                >
                  <button
                    type="button"
                    onClick={() => onToggleTag(tag.id)}
                    className="inline-flex items-center gap-1"
                  >
                    <TagIcon className="h-3 w-3" aria-hidden="true" />
                    <span>{tag.name}</span>
                  </button>
                  {canManageTags && (
                    <button
                      type="button"
                      aria-label={`${t("actions.delete", { ns: "common" })}: ${tag.name}`}
                      onClick={() => void onDeleteTag(tag.id)}
                      className="rounded-full p-0.5 hover:bg-black/15 dark:hover:bg-white/15"
                    >
                      <X className="h-3 w-3" aria-hidden="true" />
                    </button>
                  )}
                </div>
              );
            })}
          </div>
        )}

        {creatingTag && (
          <div className="space-y-2 rounded border border-light-outline-variant bg-light-surface-container-low p-2.5 dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
            <input
              type="text"
              value={newTagName}
              onChange={(e) => setNewTagName(e.target.value)}
              placeholder={t("sidebar.tagNamePlaceholder", { ns: "documents" })}
              aria-label={t("sidebar.tagNamePlaceholder", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
            />
            <div className="flex flex-wrap gap-1.5" aria-label={t("sidebar.tagColorLabel", { ns: "documents" })}>
              {TAG_COLORS.map((color) => {
                const cls = getCampaignColorClasses(color);
                const selected = newTagColor === color;
                return (
                  <button
                    key={color}
                    type="button"
                    aria-label={color}
                    onClick={() => setNewTagColor(color)}
                    className={`flex h-5 w-5 items-center justify-center rounded-full ${cls.dot} ${
                      selected ? "ring-2 ring-light-primary ring-offset-1 dark:ring-dark-primary" : ""
                    }`}
                  >
                    {selected && <Check className="h-3 w-3 text-white" aria-hidden="true" />}
                  </button>
                );
              })}
            </div>
            <div className="flex justify-end gap-1.5">
              <button
                type="button"
                onClick={() => setCreatingTag(false)}
                className="rounded border border-light-outline-variant px-2 py-1 font-label text-label-sm dark:border-dark-outline-variant"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={busy || !newTagName.trim()}
                onClick={() => void handleCreateTagSubmit()}
                className="rounded bg-light-primary px-2.5 py-1 font-label text-label-sm text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.confirm", { ns: "common" })}
              </button>
            </div>
          </div>
        )}
      </div>
    </aside>
  );
}
