/**
 * S06 Documents Library Page (`/documents`):
 * - Responsive Stitch layout: Left FolderTree & Tags Sidebar + Top Filter Toolbar + Grid/List + Trash
 * - Multi-select (Click / Ctrl+Click / Shift+Range), Context Menu, Versions Drawer, Multi-file Upload Queue
 * - Server-side Clipboard Copy/Cut/Paste, Undo stack (move/trash), HotkeyManager, URL query sync
 * - Zero inline `style` attributes (CSP safe) and role-gated Reviewer duplicate badges
 */

import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertTriangle,
  CheckSquare,
  ClipboardPaste,
  Copy,
  FileDown,
  FileText,
  FolderInput,
  FolderOpen,
  Image as ImageIcon,
  Keyboard,
  LayoutGrid,
  List as ListIcon,
  MoreVertical,
  RotateCcw,
  Scissors,
  Search,
  Tag as TagIcon,
  Trash2,
  Upload,
} from "lucide-react";
import {
  type DragEvent,
  type MouseEvent,
  type ReactNode,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import { useTranslation } from "react-i18next";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { useToast } from "../components/ToastProvider";
import { useRealtime } from "../components/realtime/RealtimeContext";
import { DocumentContextMenu } from "../components/documents/DocumentContextMenu";
import { DocumentUploadQueueModal } from "../components/documents/DocumentUploadQueueModal";
import { ExportReportModal } from "../components/sharing/ExportReportModal";
import { DocumentVersionsDrawer } from "../components/documents/DocumentVersionsDrawer";
import { FolderTreeSidebar } from "../components/documents/FolderTreeSidebar";
import { ShortcutsHelpModal } from "../components/documents/ShortcutsHelpModal";
import { TrashPanel } from "../components/documents/TrashPanel";
import { formatBytes, formatDateTime, translateErrorCode } from "../i18n/vi";
import {
  ApiError,
  createWorkspaceFolder,
  createWorkspaceTag,
  deleteWorkspaceFolder,
  deleteWorkspaceTag,
  executeDocumentsClipboard,
  getDocumentVersionDownloadUrl,
  listWorkspaceCampaigns,
  listWorkspaceDocuments,
  listWorkspaceFolders,
  listWorkspaceTags,
  listWorkspaceTrash,
  purgeWorkspaceDocument,
  restoreWorkspaceDocument,
  trashWorkspaceDocument,
  triggerDocumentManualScan,
  updateWorkspaceDocument,
  updateWorkspaceFolder,
} from "../lib/apiClient";
import { getCampaignColorClasses } from "../lib/calendarTz";
import { useDocumentHotkeys } from "../lib/hotkeyManager";
import { useCan } from "../lib/permissions";
import { assertSafePresignedUrl } from "../lib/uploadClient";
import { useAuth } from "../lib/useAuth";
import type {
  CampaignColor,
  ClipboardAction,
  DocumentOut,
  DocumentSort,
  MediaKind,
  SubmissionStatus,
} from "../schemas/api";

const PAGE_LIMIT = 20;

interface ClipboardState {
  action: ClipboardAction;
  documentIds: string[];
}

type UndoAction =
  | {
      type: "trash";
      docIds: string[];
    }
  | {
      type: "move";
      items: Array<{ documentId: string; previousFolderId: string | null }>;
    };

function statusBadgeClass(status: SubmissionStatus): string {
  switch (status) {
    case "approved":
      return "bg-success-container text-on-success-container";
    case "flagged":
    case "rejected":
      return "bg-error-container text-on-error-container";
    case "scanning":
      return "bg-info-container text-on-info-container";
    case "appealed":
      return "bg-warning-container text-on-warning-container";
    default:
      return "bg-neutral-container text-on-neutral-container";
  }
}

export function DocumentsPage(): ReactNode {
  const { t } = useTranslation(["documents", "common", "errors", "notifications"]);
  const { isAuthenticated, user } = useAuth();
  const { can, memberships, activeWorkspaceId, setActiveWorkspaceId } = useCan();
  const { pushToast } = useToast();
  const { isRealtimeLive } = useRealtime();
  const queryClient = useQueryClient();
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const searchInputRef = useRef<HTMLInputElement | null>(null);

  const paramWsId = searchParams.get("workspace_id");
  useEffect(() => {
    if (paramWsId && memberships.some((m) => m.workspace_id === paramWsId)) {
      setActiveWorkspaceId(paramWsId);
    }
  }, [paramWsId, memberships, setActiveWorkspaceId]);

  const readableMemberships = useMemo(
    () => memberships.filter((m) => can("document:read", m.workspace_id)),
    [memberships, can],
  );
  const wsId =
    (activeWorkspaceId && can("document:read", activeWorkspaceId) ? activeWorkspaceId : null) ??
    readableMemberships[0]?.workspace_id ??
    "";

  const canCreateDoc = Boolean(wsId && can("document:create", wsId));
  const canManageFolders = Boolean(wsId && can("folder:manage", wsId));
  const canManageTags = Boolean(wsId && can("tag:manage", wsId));
  const canPurgeTrash = Boolean(wsId && can("document:purge", wsId));
  const canExportTabular = Boolean(wsId && can("export:create", wsId));
  const [exportTabularOpen, setExportTabularOpen] = useState(false);
  const isReviewerOrAdmin = Boolean(
    wsId && (can("review:read", wsId) || user?.system_role === "admin"),
  );

  // URL-synced filters
  const activeView = (searchParams.get("scope") as "all" | "mine" | "trash" | null) ?? "all";
  const selectedFolderId = searchParams.get("folder_id") ?? "";
  const urlQuery = searchParams.get("q") ?? "";
  const campaignFilter = searchParams.get("campaign_id") ?? "";
  const mediaFilter = (searchParams.get("media_kind") as MediaKind | "" | null) ?? "";
  const statusFilter = (searchParams.get("status") as SubmissionStatus | "" | null) ?? "";
  const sortBy = (searchParams.get("sort") as DocumentSort | null) ?? "created_at_desc";
  const duplicateOnly = searchParams.get("has_duplicate") === "true";
  const viewMode = searchParams.get("view") === "list" ? "list" : "grid";
  const page = Math.max(0, Number.parseInt(searchParams.get("page") ?? "0", 10) || 0);
  const selectedTagIds = useMemo(() => {
    const raw = searchParams.get("tag_ids");
    if (!raw) return [];
    return raw.split(",").filter(Boolean);
  }, [searchParams]);

  const [searchDraft, setSearchDraft] = useState(urlQuery);
  useEffect(() => {
    setSearchDraft(urlQuery);
  }, [urlQuery]);

  const patchParams = useCallback(
    (updates: Record<string, string | null>, resetPage = false): void => {
      setSearchParams((prev) => {
        const next = new URLSearchParams(prev);
        for (const [k, v] of Object.entries(updates)) {
          if (v === null || v === "") {
            next.delete(k);
          } else {
            next.set(k, v);
          }
        }
        if (resetPage) {
          next.delete("page");
        }
        return next;
      });
    },
    [setSearchParams],
  );

  useEffect(() => {
    const timer = setTimeout(() => {
      if (searchDraft !== urlQuery) {
        patchParams({ q: searchDraft || null }, true);
      }
    }, 250);
    return () => clearTimeout(timer);
  }, [searchDraft, urlQuery, patchParams]);

  const [selectedIds, setSelectedIds] = useState<string[]>([]);
  const [anchorId, setAnchorId] = useState<string | null>(null);
  const [openMenuDocId, setOpenMenuDocId] = useState<string | null>(null);
  const [clipboard, setClipboard] = useState<ClipboardState | null>(null);
  const [undoStack, setUndoStack] = useState<UndoAction[]>([]);
  const [uploadOpen, setUploadOpen] = useState(false);
  const [droppedFiles, setDroppedFiles] = useState<File[] | undefined>(undefined);
  const [pageDragActive, setPageDragActive] = useState(false);
  const [versionsDoc, setVersionsDoc] = useState<DocumentOut | null>(null);
  const [shortcutsOpen, setShortcutsOpen] = useState(false);
  const [renameTarget, setRenameTarget] = useState<DocumentOut | null>(null);
  const [renameValue, setRenameValue] = useState("");
  const [moveTargets, setMoveTargets] = useState<string[] | null>(null);
  const [moveFolderChoice, setMoveFolderChoice] = useState("");
  const [tagTargetDoc, setTagTargetDoc] = useState<DocumentOut | null>(null);
  const [tagChoiceIds, setTagChoiceIds] = useState<string[]>([]);

  const foldersQuery = useQuery({
    queryKey: ["folders", wsId],
    queryFn: () => listWorkspaceFolders(wsId),
    enabled: isAuthenticated && Boolean(wsId),
  });

  const tagsQuery = useQuery({
    queryKey: ["tags", wsId],
    queryFn: () => listWorkspaceTags(wsId),
    enabled: isAuthenticated && Boolean(wsId),
  });

  const campaignsQuery = useQuery({
    queryKey: ["campaigns", "for-docs", wsId],
    queryFn: () => listWorkspaceCampaigns(wsId, { limit: 100 }),
    enabled: isAuthenticated && Boolean(wsId),
  });

  const documentsQuery = useQuery({
    queryKey: [
      "documents",
      wsId,
      {
        activeView,
        selectedFolderId,
        urlQuery,
        campaignFilter,
        mediaFilter,
        statusFilter,
        sortBy,
        duplicateOnly,
        selectedTagIds,
        page,
      },
    ],
    queryFn: () =>
      listWorkspaceDocuments(wsId, {
        q: urlQuery || undefined,
        campaign_id: campaignFilter || undefined,
        folder_id: selectedFolderId || undefined,
        tag_ids: selectedTagIds.length > 0 ? selectedTagIds : undefined,
        status: statusFilter || undefined,
        media_kind: mediaFilter || undefined,
        owner_id: activeView === "mine" ? user?.id : undefined,
        has_duplicate: isReviewerOrAdmin && duplicateOnly ? true : undefined,
        sort: sortBy,
        limit: PAGE_LIMIT,
        offset: page * PAGE_LIMIT,
      }),
    enabled: isAuthenticated && Boolean(wsId) && activeView !== "trash",
    refetchInterval: (q) => {
      if (isRealtimeLive) return false;
      const list = q.state.data?.items ?? [];
      const inFlight = list.some(
        (d) =>
          d.current_version?.upload_status === "pending" ||
          d.current_version?.upload_status === "uploaded" ||
          d.submission_status === "scanning",
      );
      return inFlight ? 2500 : false;
    },
  });

  const trashQuery = useQuery({
    queryKey: ["documents", "trash", wsId],
    queryFn: () => listWorkspaceTrash(wsId, { limit: 100 }),
    enabled: isAuthenticated && Boolean(wsId),
  });

  const invalidateDocsAndFolders = useCallback(async (): Promise<void> => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["documents"] }),
      queryClient.invalidateQueries({ queryKey: ["folders", wsId] }),
      queryClient.invalidateQueries({ queryKey: ["tags", wsId] }),
      queryClient.invalidateQueries({ queryKey: ["campaigns"] }),
    ]);
  }, [queryClient, wsId]);

  const showError = useCallback(
    (err: unknown): void => {
      const msg =
        err instanceof ApiError
          ? translateErrorCode(err.code, err.message)
          : err instanceof Error
            ? err.message
            : t("unknown", { ns: "errors" });
      pushToast({ variant: "error", title: msg });
    },
    [pushToast, t],
  );

  const folders = foldersQuery.data?.items ?? [];
  const tags = tagsQuery.data?.items ?? [];
  const campaigns = campaignsQuery.data?.items ?? [];
  const docs = useMemo(() => documentsQuery.data?.items ?? [], [documentsQuery.data]);
  const totalDocs = documentsQuery.data?.total ?? 0;
  const trashItems = trashQuery.data?.items ?? [];
  const trashTotal = trashQuery.data?.total ?? 0;
  const retentionDays = trashQuery.data?.retention_days ?? 30;

  const canModifyDoc = useCallback(
    (doc: DocumentOut): boolean => {
      if (!wsId) return false;
      if (can("document:update", wsId)) {
        if (doc.owner_id === user?.id) return true;
        return isReviewerOrAdmin;
      }
      return false;
    },
    [wsId, can, user?.id, isReviewerOrAdmin],
  );

  const canTrashDoc = useCallback(
    (doc: DocumentOut): boolean => {
      if (!wsId || doc.is_final) return false;
      if (can("document:delete", wsId)) {
        if (doc.owner_id === user?.id) return true;
        return isReviewerOrAdmin;
      }
      return false;
    },
    [wsId, can, user?.id, isReviewerOrAdmin],
  );

  const handleSelectItem = (docId: string, event?: MouseEvent): void => {
    setOpenMenuDocId(null);
    if (event?.shiftKey && anchorId) {
      const anchorIdx = docs.findIndex((d) => d.id === anchorId);
      const clickIdx = docs.findIndex((d) => d.id === docId);
      if (anchorIdx >= 0 && clickIdx >= 0) {
        const start = Math.min(anchorIdx, clickIdx);
        const end = Math.max(anchorIdx, clickIdx);
        const rangeIds = docs.slice(start, end + 1).map((d) => d.id);
        setSelectedIds(rangeIds);
        return;
      }
    }
    if (event?.ctrlKey || event?.metaKey) {
      setSelectedIds((prev) =>
        prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
      );
      setAnchorId(docId);
      return;
    }
    setSelectedIds((prev) =>
      prev.length === 1 && prev[0] === docId ? [] : [docId],
    );
    setAnchorId(docId);
  };

  const toggleCheckbox = (docId: string): void => {
    setSelectedIds((prev) =>
      prev.includes(docId) ? prev.filter((id) => id !== docId) : [...prev, docId],
    );
    setAnchorId(docId);
  };

  const handleDownloadCurrent = async (doc: DocumentOut): Promise<void> => {
    if (!doc.current_version) return;
    try {
      const res = await getDocumentVersionDownloadUrl(wsId, doc.id, doc.current_version.id);
      const safe = assertSafePresignedUrl(res.download_url);
      window.open(safe.toString(), "_blank", "noopener,noreferrer");
    } catch (err) {
      showError(err);
    }
  };

  const handleTrashSelected = async (targetIds: string[]): Promise<void> => {
    const allowedDocs = docs.filter((d) => targetIds.includes(d.id) && canTrashDoc(d));
    if (allowedDocs.length === 0) return;
    try {
      await Promise.all(allowedDocs.map((d) => trashWorkspaceDocument(wsId, d.id)));
      setUndoStack((prev) => [...prev, { type: "trash", docIds: allowedDocs.map((d) => d.id) }]);
      setSelectedIds([]);
      await invalidateDocsAndFolders();
      pushToast({ variant: "success", title: t("toasts.movedToTrash", { ns: "documents" }) });
    } catch (err) {
      showError(err);
    }
  };

  const handleCopy = (ids: string[]): void => {
    if (ids.length === 0) return;
    setClipboard({ action: "copy", documentIds: ids });
    pushToast({
      variant: "info",
      title: t("toasts.clipboardCopied", { ns: "documents", count: ids.length }),
    });
  };

  const handleCut = (ids: string[]): void => {
    if (ids.length === 0) return;
    setClipboard({ action: "move", documentIds: ids });
    pushToast({
      variant: "info",
      title: t("toasts.clipboardCut", { ns: "documents", count: ids.length }),
    });
  };

  const handlePaste = async (): Promise<void> => {
    if (!clipboard || clipboard.documentIds.length === 0 || !wsId) return;
    const targetFolderId =
      selectedFolderId === "" || selectedFolderId === "root" ? null : selectedFolderId;
    try {
      const res = await executeDocumentsClipboard(wsId, {
        action: clipboard.action,
        document_ids: clipboard.documentIds,
        target_folder_id: targetFolderId,
      });
      if (clipboard.action === "move" && res.snapshots.length > 0) {
        setUndoStack((prev) => [
          ...prev,
          {
            type: "move",
            items: res.snapshots.map((s) => ({
              documentId: s.document_id,
              previousFolderId: s.previous_folder_id,
            })),
          },
        ]);
        setClipboard(null);
      }
      await invalidateDocsAndFolders();
      pushToast({
        variant: "success",
        title: t("toasts.clipboardPasted", { ns: "documents", count: res.affected_count }),
      });
    } catch (err) {
      showError(err);
    }
  };

  const handleUndo = async (): Promise<void> => {
    const last = undoStack[undoStack.length - 1];
    if (!last || !wsId) return;
    try {
      if (last.type === "trash") {
        await Promise.all(last.docIds.map((id) => restoreWorkspaceDocument(wsId, id)));
      } else {
        await Promise.all(
          last.items.map((item) =>
            updateWorkspaceDocument(wsId, item.documentId, { folder_id: item.previousFolderId }),
          ),
        );
      }
      setUndoStack((prev) => prev.slice(0, -1));
      await invalidateDocsAndFolders();
      pushToast({ variant: "info", title: t("toasts.undone", { ns: "documents" }) });
    } catch (err) {
      showError(err);
    }
  };

  const handleRenameConfirm = async (): Promise<void> => {
    if (!renameTarget || !renameValue.trim()) return;
    try {
      await updateWorkspaceDocument(wsId, renameTarget.id, { title: renameValue.trim() });
      setRenameTarget(null);
      await invalidateDocsAndFolders();
      pushToast({ variant: "success", title: t("toasts.renamed", { ns: "documents" }) });
    } catch (err) {
      showError(err);
    }
  };

  const canManualScan = Boolean(wsId && can("analysis:create", wsId));

  const handleManualScan = async (doc: DocumentOut): Promise<void> => {
    try {
      await triggerDocumentManualScan(wsId, doc.id);
      await Promise.all([
        invalidateDocsAndFolders(),
        queryClient.invalidateQueries({ queryKey: ["jobs"] }),
      ]);
      pushToast({ variant: "info", title: t("jobs.toasts.scanQueued", { ns: "notifications" }) });
    } catch (err) {
      showError(err);
    }
  };

  const handleMoveConfirm = async (): Promise<void> => {
    if (!moveTargets || moveTargets.length === 0) return;
    const targetFolder = moveFolderChoice || null;
    try {
      const res = await executeDocumentsClipboard(wsId, {
        action: "move",
        document_ids: moveTargets,
        target_folder_id: targetFolder,
      });
      if (res.snapshots.length > 0) {
        setUndoStack((prev) => [
          ...prev,
          {
            type: "move",
            items: res.snapshots.map((s) => ({
              documentId: s.document_id,
              previousFolderId: s.previous_folder_id,
            })),
          },
        ]);
      }
      setMoveTargets(null);
      await invalidateDocsAndFolders();
      pushToast({
        variant: "success",
        title: t("toasts.clipboardPasted", { ns: "documents", count: res.affected_count }),
      });
    } catch (err) {
      showError(err);
    }
  };

  const handleSaveDocTags = async (): Promise<void> => {
    if (!tagTargetDoc) return;
    try {
      await updateWorkspaceDocument(wsId, tagTargetDoc.id, { tag_ids: tagChoiceIds });
      setTagTargetDoc(null);
      await invalidateDocsAndFolders();
      pushToast({ variant: "success", title: t("toasts.tagsUpdated", { ns: "documents" }) });
    } catch (err) {
      showError(err);
    }
  };

  const anyDialogOpen = Boolean(
    uploadOpen ||
      versionsDoc ||
      shortcutsOpen ||
      renameTarget ||
      moveTargets ||
      tagTargetDoc,
  );

  useDocumentHotkeys({
    enabled: Boolean(wsId),
    dialogOpen: anyDialogOpen,
    handlers: {
      copy: () => handleCopy(selectedIds),
      cut: () => handleCut(selectedIds),
      paste: () => void handlePaste(),
      selectAll: () => {
        if (activeView !== "trash") {
          setSelectedIds(docs.map((d) => d.id));
        }
      },
      undo: () => void handleUndo(),
      search: () => searchInputRef.current?.focus(),
      upload: () => {
        if (canCreateDoc) {
          setDroppedFiles(undefined);
          setUploadOpen(true);
        }
      },
      rename: () => {
        const firstId = selectedIds[0];
        const target = firstId ? docs.find((d) => d.id === firstId) : undefined;
        if (target && canModifyDoc(target)) {
          setRenameTarget(target);
          setRenameValue(target.title);
        }
      },
      trash: () => {
        if (selectedIds.length > 0 && activeView !== "trash") {
          void handleTrashSelected(selectedIds);
        }
      },
      open: () => {
        const firstId = selectedIds[0];
        const target = firstId ? docs.find((d) => d.id === firstId) : undefined;
        if (target) setVersionsDoc(target);
      },
      prev: () => {
        if (docs.length === 0) return;
        const idx = selectedIds[0] ? docs.findIndex((d) => d.id === selectedIds[0]) : 0;
        const nextIdx = Math.max(0, idx - 1);
        const item = docs[nextIdx];
        if (item) {
          setSelectedIds([item.id]);
          setAnchorId(item.id);
        }
      },
      next: () => {
        if (docs.length === 0) return;
        const idx = selectedIds[0] ? docs.findIndex((d) => d.id === selectedIds[0]) : -1;
        const nextIdx = Math.min(docs.length - 1, idx + 1);
        const item = docs[nextIdx];
        if (item) {
          setSelectedIds([item.id]);
          setAnchorId(item.id);
        }
      },
      help: () => setShortcutsOpen(true),
      escape: () => {
        if (openMenuDocId) {
          setOpenMenuDocId(null);
        } else if (shortcutsOpen) {
          setShortcutsOpen(false);
        } else if (renameTarget) {
          setRenameTarget(null);
        } else if (moveTargets) {
          setMoveTargets(null);
        } else if (tagTargetDoc) {
          setTagTargetDoc(null);
        } else if (versionsDoc) {
          setVersionsDoc(null);
        } else if (uploadOpen) {
          setUploadOpen(false);
        } else {
          setSelectedIds([]);
        }
      },
    },
  });

  if (!wsId) {
    return (
      <section className="mx-auto max-w-xl rounded-md border border-light-outline-variant bg-light-surface p-8 text-center shadow-sm dark:border-dark-outline-variant dark:bg-dark-surface">
        <FolderOpen
          className="mx-auto h-10 w-10 text-light-on-surface-variant dark:text-dark-on-surface-variant"
          aria-hidden="true"
        />
        <h1 className="mt-3 font-headline text-headline-md">{t("noWorkspaceTitle", { ns: "documents" })}</h1>
        <p className="mt-2 font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
          {t("noWorkspaceBody", { ns: "documents" })}
        </p>
        <Link
          to="/workspaces"
          className="mt-4 inline-flex items-center rounded bg-light-primary px-4 py-2 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
        >
          {t("goToWorkspaces", { ns: "documents" })}
        </Link>
      </section>
    );
  }

  const handlePageDrop = (event: DragEvent<HTMLElement>): void => {
    event.preventDefault();
    setPageDragActive(false);
    if (!canCreateDoc) return;
    const files = Array.from(event.dataTransfer.files);
    if (files.length > 0) {
      setDroppedFiles(files);
      setUploadOpen(true);
    }
  };

  const docsForbidden =
    documentsQuery.error instanceof ApiError && documentsQuery.error.status === 403;

  const fromIdx = totalDocs === 0 ? 0 : page * PAGE_LIMIT + 1;
  const toIdx = Math.min(totalDocs, (page + 1) * PAGE_LIMIT);
  const hasPrevPage = page > 0;
  const hasNextPage = (page + 1) * PAGE_LIMIT < totalDocs;

  return (
    <section
      onDragOver={(e) => {
        if (canCreateDoc && e.dataTransfer.types.includes("Files")) {
          e.preventDefault();
          setPageDragActive(true);
        }
      }}
      onDragLeave={() => setPageDragActive(false)}
      onDrop={handlePageDrop}
      className="relative space-y-5 pb-20"
    >
      {pageDragActive && (
        <div className="pointer-events-none fixed inset-0 z-40 flex items-center justify-center bg-light-primary-container/80 backdrop-blur-xs">
          <div className="rounded-md border-2 border-dashed border-light-primary bg-light-surface px-8 py-6 text-center shadow-lg dark:bg-dark-surface">
            <Upload className="mx-auto h-10 w-10 text-light-primary" aria-hidden="true" />
            <p className="mt-2 font-title text-title-md">{t("upload.dropTitle", { ns: "documents" })}</p>
          </div>
        </div>
      )}

      {/* Page Header */}
      <header className="flex flex-wrap items-center justify-between gap-3">
        <div>
          <h1 className="font-headline text-headline-lg text-light-on-surface dark:text-dark-on-surface">
            {t("title", { ns: "documents" })}
          </h1>
          <p className="font-body text-body-md text-light-on-surface-variant dark:text-dark-on-surface-variant">
            {t("subtitle", { ns: "documents" })}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {undoStack.length > 0 && (
            <button
              type="button"
              onClick={() => void handleUndo()}
              className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <RotateCcw className="h-4 w-4" aria-hidden="true" />
              <span>{t("actions.undo", { ns: "documents" })}</span>
            </button>
          )}
          {canExportTabular && (
            <button
              type="button"
              onClick={() => setExportTabularOpen(true)}
              className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <FileDown className="h-4 w-4" aria-hidden="true" />
              <span>{t("exportModal.title", { ns: "developer" })}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => setShortcutsOpen(true)}
            className="inline-flex items-center gap-1.5 rounded border border-light-outline-variant bg-light-surface px-3 py-1.5 font-label text-label-md hover:bg-light-surface-container-low dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <Keyboard className="h-4 w-4" aria-hidden="true" />
            <span>{t("actions.shortcuts", { ns: "documents" })}</span>
          </button>
          {canCreateDoc && (
            <button
              type="button"
              onClick={() => {
                setDroppedFiles(undefined);
                setUploadOpen(true);
              }}
              className="inline-flex items-center gap-1.5 rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary hover:opacity-95 dark:bg-dark-primary dark:text-dark-on-primary"
            >
              <Upload className="h-4 w-4" aria-hidden="true" />
              <span>{t("actions.upload", { ns: "documents" })}</span>
            </button>
          )}
        </div>
      </header>

      <div className="flex flex-col gap-5 lg:flex-row lg:items-start">
        <FolderTreeSidebar
          folders={folders}
          tags={tags}
          selectedFolderId={selectedFolderId}
          selectedTagIds={selectedTagIds}
          activeView={activeView}
          trashCount={trashTotal}
          canManageFolders={canManageFolders}
          canManageTags={canManageTags}
          onSelectView={(nextView) => patchParams({ scope: nextView === "all" ? null : nextView }, true)}
          onSelectFolder={(fid) => patchParams({ folder_id: fid || null }, true)}
          onToggleTag={(tid) => {
            const exists = selectedTagIds.includes(tid);
            const next = exists ? selectedTagIds.filter((x) => x !== tid) : [...selectedTagIds, tid];
            patchParams({ tag_ids: next.length > 0 ? next.join(",") : null }, true);
          }}
          onCreateFolder={async (name, parentId) => {
            try {
              await createWorkspaceFolder(wsId, { name, parent_id: parentId });
              await invalidateDocsAndFolders();
              pushToast({ variant: "success", title: t("toasts.folderCreated", { ns: "documents" }) });
            } catch (err) {
              showError(err);
              throw err;
            }
          }}
          onUpdateFolder={async (fid, payload) => {
            try {
              await updateWorkspaceFolder(wsId, fid, payload);
              await invalidateDocsAndFolders();
              pushToast({ variant: "success", title: t("toasts.folderUpdated", { ns: "documents" }) });
            } catch (err) {
              showError(err);
              throw err;
            }
          }}
          onDeleteFolder={async (fid) => {
            try {
              await deleteWorkspaceFolder(wsId, fid);
              if (selectedFolderId === fid) patchParams({ folder_id: null }, true);
              await invalidateDocsAndFolders();
              pushToast({ variant: "success", title: t("toasts.folderDeleted", { ns: "documents" }) });
            } catch (err) {
              showError(err);
              throw err;
            }
          }}
          onCreateTag={async (name, color: CampaignColor) => {
            try {
              await createWorkspaceTag(wsId, { name, color });
              await invalidateDocsAndFolders();
              pushToast({ variant: "success", title: t("toasts.tagCreated", { ns: "documents" }) });
            } catch (err) {
              showError(err);
              throw err;
            }
          }}
          onDeleteTag={async (tid) => {
            try {
              await deleteWorkspaceTag(wsId, tid);
              if (selectedTagIds.includes(tid)) {
                const rest = selectedTagIds.filter((x) => x !== tid);
                patchParams({ tag_ids: rest.length > 0 ? rest.join(",") : null }, true);
              }
              await invalidateDocsAndFolders();
              pushToast({ variant: "success", title: t("toasts.tagDeleted", { ns: "documents" }) });
            } catch (err) {
              showError(err);
            }
          }}
        />

        {/* Right Content Area */}
        <div className="min-w-0 flex-1 space-y-4">
          {activeView === "trash" ? (
            <TrashPanel
              items={trashItems}
              retentionDays={retentionDays}
              loading={trashQuery.isLoading}
              canRestore={(doc) => canModifyDoc(doc) || can("document:delete", wsId)}
              canPurge={canPurgeTrash}
              onRestore={async (docId) => {
                try {
                  await restoreWorkspaceDocument(wsId, docId);
                  await invalidateDocsAndFolders();
                  pushToast({ variant: "success", title: t("toasts.restored", { ns: "documents" }) });
                } catch (err) {
                  showError(err);
                }
              }}
              onPurge={async (docId) => {
                try {
                  await purgeWorkspaceDocument(wsId, docId);
                  await invalidateDocsAndFolders();
                  pushToast({ variant: "success", title: t("toasts.purged", { ns: "documents" }) });
                } catch (err) {
                  showError(err);
                }
              }}
              onPurgeAll={async () => {
                try {
                  await Promise.all(trashItems.map((d) => purgeWorkspaceDocument(wsId, d.id)));
                  await invalidateDocsAndFolders();
                  pushToast({ variant: "success", title: t("toasts.purged", { ns: "documents" }) });
                } catch (err) {
                  showError(err);
                }
              }}
            />
          ) : (
            <>
              {/* Filter & View Bar */}
              <div className="flex flex-wrap items-center gap-2 rounded-md border border-light-outline-variant bg-light-surface p-3 dark:border-dark-outline-variant dark:bg-dark-surface">
                <div className="relative min-w-48 flex-1">
                  <Search
                    className="pointer-events-none absolute left-2.5 top-2.5 h-4 w-4 text-light-on-surface-variant"
                    aria-hidden="true"
                  />
                  <input
                    ref={searchInputRef}
                    type="search"
                    value={searchDraft}
                    onChange={(e) => setSearchDraft(e.target.value)}
                    placeholder={t("filters.searchPlaceholder", { ns: "documents" })}
                    aria-label={t("filters.searchLabel", { ns: "documents" })}
                    className="w-full rounded border border-light-outline-variant bg-light-surface py-1.5 pl-8 pr-3 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                  />
                </div>

                <select
                  aria-label={t("filters.campaignLabel", { ns: "documents" })}
                  value={campaignFilter}
                  onChange={(e) => patchParams({ campaign_id: e.target.value || null }, true)}
                  className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="">{t("filters.allCampaigns", { ns: "documents" })}</option>
                  {campaigns.map((c) => (
                    <option key={c.id} value={c.id}>
                      {c.title}
                    </option>
                  ))}
                </select>

                <select
                  aria-label={t("filters.mediaLabel", { ns: "documents" })}
                  value={mediaFilter}
                  onChange={(e) => patchParams({ media_kind: e.target.value || null }, true)}
                  className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="">{t("filters.allMedia", { ns: "documents" })}</option>
                  <option value="image">{t("filters.mediaImage", { ns: "documents" })}</option>
                  <option value="document">{t("filters.mediaDocument", { ns: "documents" })}</option>
                </select>

                <select
                  aria-label={t("filters.statusLabel", { ns: "documents" })}
                  value={statusFilter}
                  onChange={(e) => patchParams({ status: e.target.value || null }, true)}
                  className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  <option value="">{t("filters.allStatuses", { ns: "documents" })}</option>
                  {(
                    [
                      "submitted",
                      "scanning",
                      "pending_review",
                      "flagged",
                      "approved",
                      "rejected",
                      "appealed",
                    ] as const
                  ).map((st) => (
                    <option key={st} value={st}>
                      {t(`status.${st}`, { ns: "documents" })}
                    </option>
                  ))}
                </select>

                <select
                  aria-label={t("filters.sortLabel", { ns: "documents" })}
                  value={sortBy}
                  onChange={(e) => patchParams({ sort: e.target.value }, true)}
                  className="rounded border border-light-outline-variant bg-light-surface px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant dark:bg-dark-surface"
                >
                  {(
                    [
                      "created_at_desc",
                      "created_at_asc",
                      "updated_at_desc",
                      "title_asc",
                      "title_desc",
                      "size_desc",
                      "size_asc",
                    ] as const
                  ).map((sk) => (
                    <option key={sk} value={sk}>
                      {t(`sort.${sk}`, { ns: "documents" })}
                    </option>
                  ))}
                </select>

                {isReviewerOrAdmin && (
                  <label className="inline-flex cursor-pointer items-center gap-1.5 rounded border border-light-outline-variant px-2.5 py-1.5 font-body text-body-sm dark:border-dark-outline-variant">
                    <input
                      type="checkbox"
                      checked={duplicateOnly}
                      onChange={(e) =>
                        patchParams({ has_duplicate: e.target.checked ? "true" : null }, true)
                      }
                    />
                    <span>{t("filters.duplicateOnly", { ns: "documents" })}</span>
                  </label>
                )}

                <div className="ml-auto inline-flex rounded border border-light-outline-variant dark:border-dark-outline-variant">
                  <button
                    type="button"
                    aria-label={t("actions.gridView", { ns: "documents" })}
                    aria-pressed={viewMode === "grid"}
                    onClick={() => patchParams({ view: null })}
                    className={`p-1.5 ${
                      viewMode === "grid"
                        ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
                        : "text-light-on-surface-variant"
                    }`}
                  >
                    <LayoutGrid className="h-4 w-4" aria-hidden="true" />
                  </button>
                  <button
                    type="button"
                    aria-label={t("actions.listView", { ns: "documents" })}
                    aria-pressed={viewMode === "list"}
                    onClick={() => patchParams({ view: "list" })}
                    className={`p-1.5 ${
                      viewMode === "list"
                        ? "bg-light-primary-container text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
                        : "text-light-on-surface-variant"
                    }`}
                  >
                    <ListIcon className="h-4 w-4" aria-hidden="true" />
                  </button>
                </div>
              </div>

              {/* Clipboard Ready Banner (even when selection empty) */}
              {clipboard && (
                <div className="flex flex-wrap items-center justify-between gap-2 rounded-md border border-light-primary/40 bg-light-primary-container/40 px-4 py-2 dark:border-dark-primary/40 dark:bg-dark-primary-container/30">
                  <span className="font-body text-body-sm">
                    {t("selectionBar.clipboardReady", {
                      ns: "documents",
                      count: clipboard.documentIds.length,
                      action: t(`actions.${clipboard.action === "copy" ? "copy" : "cut"}`, {
                        ns: "documents",
                      }),
                    })}
                  </span>
                  <div className="flex items-center gap-2">
                    <button
                      type="button"
                      onClick={() => void handlePaste()}
                      className="inline-flex items-center gap-1 rounded bg-light-primary px-3 py-1 font-label text-label-sm text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                    >
                      <ClipboardPaste className="h-3.5 w-3.5" aria-hidden="true" />
                      <span>{t("actions.paste", { ns: "documents" })}</span>
                    </button>
                    <button
                      type="button"
                      onClick={() => setClipboard(null)}
                      className="rounded border border-light-outline-variant px-2.5 py-1 font-label text-label-sm dark:border-dark-outline-variant"
                    >
                      {t("actions.cancel", { ns: "common" })}
                    </button>
                  </div>
                </div>
              )}

              {/* Content Body */}
              {docsForbidden ? (
                <div className="flex flex-col items-center gap-3 rounded-md border border-light-outline-variant bg-light-surface p-10 text-center dark:border-dark-outline-variant dark:bg-dark-surface">
                  <AlertTriangle className="h-8 w-8 text-error" aria-hidden="true" />
                  <h2 className="font-title text-title-lg">
                    {t("empty.deniedTitle", { ns: "documents" })}
                  </h2>
                  <p className="max-w-md font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("empty.deniedDescription", { ns: "documents" })}
                  </p>
                  <button
                    type="button"
                    onClick={() => patchParams({ folder_id: null, scope: null }, true)}
                    className="rounded border border-light-outline-variant px-4 py-1.5 font-label text-label-md"
                  >
                    {t("empty.backToRoot", { ns: "documents" })}
                  </button>
                </div>
              ) : documentsQuery.isLoading ? (
                <div className="rounded-md border border-light-outline-variant bg-light-surface p-8 text-center font-body text-body-md text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface">
                  {t("versions.loading", { ns: "documents" })}
                </div>
              ) : docs.length === 0 ? (
                <div className="flex flex-col items-center gap-3 rounded-md border border-light-outline-variant bg-light-surface p-10 text-center dark:border-dark-outline-variant dark:bg-dark-surface">
                  <FolderOpen
                    className="h-10 w-10 text-light-primary dark:text-dark-primary"
                    aria-hidden="true"
                  />
                  <h2 className="font-title text-title-lg">{t("empty.title", { ns: "documents" })}</h2>
                  <p className="max-w-md font-body text-body-sm text-light-on-surface-variant dark:text-dark-on-surface-variant">
                    {t("empty.description", { ns: "documents" })}
                  </p>
                  <div className="flex flex-wrap items-center gap-2">
                    {(urlQuery ||
                      campaignFilter ||
                      mediaFilter ||
                      statusFilter ||
                      selectedFolderId ||
                      selectedTagIds.length > 0) && (
                      <button
                        type="button"
                        onClick={() =>
                          patchParams(
                            {
                              q: null,
                              campaign_id: null,
                              folder_id: null,
                              tag_ids: null,
                              media_kind: null,
                              status: null,
                              has_duplicate: null,
                            },
                            true,
                          )
                        }
                        className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md"
                      >
                        {t("actions.resetFilters", { ns: "documents" })}
                      </button>
                    )}
                    {canCreateDoc && (
                      <button
                        type="button"
                        onClick={() => {
                          setDroppedFiles(undefined);
                          setUploadOpen(true);
                        }}
                        className="rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
                      >
                        {t("actions.uploadFirst", { ns: "documents" })}
                      </button>
                    )}
                  </div>
                </div>
              ) : viewMode === "grid" ? (
                <div className="grid grid-cols-1 gap-4 sm:grid-cols-2 xl:grid-cols-3">
                  {docs.map((doc) => {
                    const selected = selectedIds.includes(doc.id);
                    const ver = doc.current_version;
                    const isImage = ver?.media_kind === "image";
                    return (
                      <article
                        key={doc.id}
                        onClick={(e) => handleSelectItem(doc.id, e)}
                        onContextMenu={(e) => {
                          e.preventDefault();
                          setOpenMenuDocId(doc.id);
                        }}
                        className={`relative flex cursor-pointer flex-col justify-between gap-3 rounded-md border p-4 transition-colors ${
                          selected
                            ? "border-light-primary bg-light-primary-container/25 ring-1 ring-light-primary dark:border-dark-primary dark:bg-dark-primary-container/20"
                            : "border-light-outline-variant bg-light-surface hover:border-light-primary/60 dark:border-dark-outline-variant dark:bg-dark-surface"
                        }`}
                      >
                        <div className="flex items-start justify-between gap-2">
                          <div className="flex items-center gap-2">
                            <input
                              type="checkbox"
                              checked={selected}
                              onClick={(e) => e.stopPropagation()}
                              onChange={() => toggleCheckbox(doc.id)}
                              aria-label={`${t("actions.selectAll", { ns: "documents" })}: ${doc.title}`}
                            />
                            <div className="flex h-8 w-8 items-center justify-center rounded bg-light-surface-container text-light-primary dark:bg-dark-surface-container dark:text-dark-primary">
                              {isImage ? (
                                <ImageIcon className="h-4 w-4" aria-hidden="true" />
                              ) : (
                                <FileText className="h-4 w-4" aria-hidden="true" />
                              )}
                            </div>
                          </div>

                          <div className="flex items-center gap-1.5">
                            {ver && (
                              <span className="rounded bg-light-primary-container px-2 py-0.5 font-mono text-mono-sm text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container">
                                {t("badges.version", { ns: "documents", no: ver.version_no })}
                              </span>
                            )}
                            <button
                              type="button"
                              aria-label={`${t("modals.contextMenuAria", { ns: "documents" })}: ${doc.title}`}
                              onClick={(e) => {
                                e.stopPropagation();
                                setOpenMenuDocId((cur) => (cur === doc.id ? null : doc.id));
                              }}
                              className="rounded p-1 hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
                            >
                              <MoreVertical className="h-4 w-4" aria-hidden="true" />
                            </button>
                          </div>
                        </div>

                        <div className="space-y-1">
                          <h3 className="truncate font-body text-body-md font-medium text-light-on-surface dark:text-dark-on-surface">
                            {doc.title}
                          </h3>
                          <p className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                            {doc.owner_name ?? doc.owner_id} ·{" "}
                            {ver ? formatBytes(ver.size_bytes) : "—"}
                          </p>
                        </div>

                        <div className="flex flex-wrap items-center gap-1.5">
                          <span
                            className={`rounded-full px-2 py-0.5 font-label text-label-sm ${statusBadgeClass(doc.submission_status)}`}
                          >
                            {t(`status.${doc.submission_status}`, { ns: "documents" })}
                          </span>
                          {ver && ver.upload_status !== "validated" && (
                            <span
                              className={`rounded-full px-2 py-0.5 font-label text-label-sm ${
                                ver.upload_status === "failed"
                                  ? "bg-error-container text-on-error-container"
                                  : "bg-info-container text-on-info-container"
                              }`}
                            >
                              {t(`uploadStatus.${ver.upload_status}`, { ns: "documents" })}
                            </span>
                          )}
                          {doc.is_late && (
                            <span className="rounded-full bg-warning-container px-2 py-0.5 font-label text-label-sm text-on-warning-container">
                              {t("badges.late", { ns: "documents" })}
                            </span>
                          )}
                          {doc.is_final && (
                            <span className="rounded-full bg-neutral-container px-2 py-0.5 font-label text-label-sm text-on-neutral-container">
                              {t("badges.final", { ns: "documents" })}
                            </span>
                          )}
                          {isReviewerOrAdmin && doc.has_cross_author_duplicate === true && (
                            <span className="rounded-full bg-error-container px-2 py-0.5 font-label text-label-sm text-on-error-container">
                              {t("badges.crossDuplicate", { ns: "documents" })}
                            </span>
                          )}
                          {doc.tags.map((tag) => {
                            const cls = getCampaignColorClasses(tag.color);
                            return (
                              <span
                                key={tag.id}
                                className={`rounded-full border px-2 py-0.5 font-label text-label-sm ${cls.badge}`}
                              >
                                {tag.name}
                              </span>
                            );
                          })}
                        </div>

                        <div className="flex items-center justify-between border-t border-light-outline-variant pt-2 font-body text-body-sm text-light-on-surface-variant dark:border-dark-outline-variant dark:text-dark-on-surface-variant">
                          <span>{formatDateTime(doc.updated_at)}</span>
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              setVersionsDoc(doc);
                            }}
                            className="font-label text-label-sm text-light-primary hover:underline dark:text-dark-primary"
                          >
                            {t("actions.versions", { ns: "documents" })}
                          </button>
                        </div>

                        {openMenuDocId === doc.id && (
                          <DocumentContextMenu
                            document={doc}
                            canUpdate={canModifyDoc(doc)}
                            canDelete={canTrashDoc(doc)}
                            canScan={canManualScan}
                            onClose={() => setOpenMenuDocId(null)}
                            onOpenVersions={(d) => setVersionsDoc(d)}
                            onViewAnalysis={(d) =>
                              navigate(
                                `/documents/${encodeURIComponent(d.id)}/analysis?workspaceId=${encodeURIComponent(wsId)}${d.current_version_id ? `&versionId=${encodeURIComponent(d.current_version_id)}` : ""}`,
                              )
                            }
                            onDownloadCurrent={(d) => void handleDownloadCurrent(d)}
                            onScanNow={(d) => void handleManualScan(d)}
                            onCopy={(d) => handleCopy([d.id])}
                            onCut={(d) => handleCut([d.id])}
                            onRename={(d) => {
                              setRenameTarget(d);
                              setRenameValue(d.title);
                            }}
                            onMove={(d) => {
                              setMoveTargets([d.id]);
                              setMoveFolderChoice(d.folder_id ?? "");
                            }}
                            onManageTags={(d) => {
                              setTagTargetDoc(d);
                              setTagChoiceIds(d.tags.map((tg) => tg.id));
                            }}
                            onTrash={(d) => void handleTrashSelected([d.id])}
                          />
                        )}
                      </article>
                    );
                  })}
                </div>
              ) : (
                <div className="overflow-x-auto rounded-md border border-light-outline-variant bg-light-surface dark:border-dark-outline-variant dark:bg-dark-surface">
                  <table className="w-full text-left font-body text-body-sm">
                    <thead className="border-b border-light-outline-variant bg-light-surface-container-low font-label text-label-sm text-light-on-surface-variant dark:border-dark-outline-variant dark:bg-dark-surface-container-low">
                      <tr>
                        <th className="p-3">
                          <input
                            type="checkbox"
                            aria-label={t("actions.selectAll", { ns: "documents" })}
                            checked={docs.length > 0 && selectedIds.length === docs.length}
                            onChange={(e) =>
                              setSelectedIds(e.target.checked ? docs.map((d) => d.id) : [])
                            }
                          />
                        </th>
                        <th className="p-3">{t("modals.renameLabel", { ns: "documents" })}</th>
                        <th className="p-3">{t("filters.statusLabel", { ns: "documents" })}</th>
                        <th className="p-3">{t("actions.versions", { ns: "documents" })}</th>
                        <th className="p-3 text-right">{t("modals.contextMenuAria", { ns: "documents" })}</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-light-outline-variant dark:divide-dark-outline-variant">
                      {docs.map((doc) => {
                        const selected = selectedIds.includes(doc.id);
                        const ver = doc.current_version;
                        return (
                          <tr
                            key={doc.id}
                            onClick={(e) => handleSelectItem(doc.id, e)}
                            onContextMenu={(e) => {
                              e.preventDefault();
                              setOpenMenuDocId(doc.id);
                            }}
                            className={`relative cursor-pointer ${
                              selected
                                ? "bg-light-primary-container/25 dark:bg-dark-primary-container/20"
                                : "hover:bg-light-surface-container-low dark:hover:bg-dark-surface-container-low"
                            }`}
                          >
                            <td className="p-3">
                              <input
                                type="checkbox"
                                checked={selected}
                                onClick={(e) => e.stopPropagation()}
                                onChange={() => toggleCheckbox(doc.id)}
                                aria-label={doc.title}
                              />
                            </td>
                            <td className="p-3">
                              <div className="font-medium text-light-on-surface dark:text-dark-on-surface">
                                {doc.title}
                              </div>
                              <div className="text-light-on-surface-variant dark:text-dark-on-surface-variant">
                                {doc.owner_name ?? doc.owner_id} ·{" "}
                                {ver ? formatBytes(ver.size_bytes) : "—"}
                              </div>
                            </td>
                            <td className="p-3">
                              <div className="flex flex-wrap gap-1">
                                <span
                                  className={`rounded-full px-2 py-0.5 font-label text-label-sm ${statusBadgeClass(doc.submission_status)}`}
                                >
                                  {t(`status.${doc.submission_status}`, { ns: "documents" })}
                                </span>
                                {isReviewerOrAdmin && doc.has_cross_author_duplicate === true && (
                                  <span className="rounded-full bg-error-container px-2 py-0.5 font-label text-label-sm text-on-error-container">
                                    {t("badges.crossDuplicate", { ns: "documents" })}
                                  </span>
                                )}
                              </div>
                            </td>
                            <td className="p-3">
                              <button
                                type="button"
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setVersionsDoc(doc);
                                }}
                                className="rounded bg-light-primary-container px-2 py-0.5 font-mono text-mono-sm text-light-on-primary-container dark:bg-dark-primary-container dark:text-dark-on-primary-container"
                              >
                                {t("badges.version", {
                                  ns: "documents",
                                  no: ver?.version_no ?? 1,
                                })}
                              </button>
                            </td>
                            <td className="relative p-3 text-right">
                              <button
                                type="button"
                                aria-label={`${t("modals.contextMenuAria", { ns: "documents" })}: ${doc.title}`}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  setOpenMenuDocId((cur) => (cur === doc.id ? null : doc.id));
                                }}
                                className="rounded p-1 hover:bg-light-surface-container-low"
                              >
                                <MoreVertical className="h-4 w-4" aria-hidden="true" />
                              </button>
                              {openMenuDocId === doc.id && (
                                <DocumentContextMenu
                                  document={doc}
                                  canUpdate={canModifyDoc(doc)}
                                  canDelete={canTrashDoc(doc)}
                                  canScan={canManualScan}
                                  onClose={() => setOpenMenuDocId(null)}
                                  onOpenVersions={(d) => setVersionsDoc(d)}
                                  onViewAnalysis={(d) =>
                                    navigate(
                                      `/documents/${encodeURIComponent(d.id)}/analysis?workspaceId=${encodeURIComponent(wsId)}${d.current_version_id ? `&versionId=${encodeURIComponent(d.current_version_id)}` : ""}`,
                                    )
                                  }
                                  onDownloadCurrent={(d) => void handleDownloadCurrent(d)}
                                  onScanNow={(d) => void handleManualScan(d)}
                                  onCopy={(d) => handleCopy([d.id])}
                                  onCut={(d) => handleCut([d.id])}
                                  onRename={(d) => {
                                    setRenameTarget(d);
                                    setRenameValue(d.title);
                                  }}
                                  onMove={(d) => {
                                    setMoveTargets([d.id]);
                                    setMoveFolderChoice(d.folder_id ?? "");
                                  }}
                                  onManageTags={(d) => {
                                    setTagTargetDoc(d);
                                    setTagChoiceIds(d.tags.map((tg) => tg.id));
                                  }}
                                  onTrash={(d) => void handleTrashSelected([d.id])}
                                />
                              )}
                            </td>
                          </tr>
                        );
                      })}
                    </tbody>
                  </table>
                </div>
              )}

              {/* Pagination */}
              {!docsForbidden && (
                <footer className="flex flex-wrap items-center justify-between gap-3 pt-2">
                  <span className="font-body text-body-sm text-light-on-surface-variant tabular-nums dark:text-dark-on-surface-variant">
                    {totalDocs === 0
                      ? t("pagination.emptySummary", { ns: "documents" })
                      : t("pagination.summary", {
                          ns: "documents",
                          from: fromIdx,
                          to: toIdx,
                          total: totalDocs,
                        })}
                  </span>
                  <div className="inline-flex items-center gap-2">
                    <button
                      type="button"
                      disabled={!hasPrevPage}
                      onClick={() => patchParams({ page: page - 1 > 0 ? String(page - 1) : null })}
                      className="rounded border border-light-outline-variant bg-light-surface px-3 py-1 font-label text-label-sm disabled:opacity-40 dark:border-dark-outline-variant dark:bg-dark-surface"
                    >
                      {t("actions.prev", { ns: "common" })}
                    </button>
                    <button
                      type="button"
                      disabled={!hasNextPage}
                      onClick={() => patchParams({ page: String(page + 1) })}
                      className="rounded border border-light-outline-variant bg-light-surface px-3 py-1 font-label text-label-sm disabled:opacity-40 dark:border-dark-outline-variant dark:bg-dark-surface"
                    >
                      {t("actions.next", { ns: "common" })}
                    </button>
                  </div>
                </footer>
              )}
            </>
          )}
        </div>
      </div>

      {/* Stitch S06 Floating Multi-Select Action Bar */}
      {selectedIds.length > 0 && activeView !== "trash" && (
        <div
          role="region"
          aria-label={t("selectionBar.count", { ns: "documents", count: selectedIds.length })}
          className="fixed bottom-6 left-1/2 z-30 flex -translate-x-1/2 flex-wrap items-center gap-3 rounded-md bg-light-inverse-surface px-4 py-2.5 text-light-inverse-on-surface shadow-lg"
        >
          <span className="inline-flex items-center gap-1.5 font-label text-label-md tabular-nums">
            <CheckSquare className="h-4 w-4" aria-hidden="true" />
            <span>{t("selectionBar.count", { ns: "documents", count: selectedIds.length })}</span>
          </span>
          <div className="h-4 w-px bg-light-outline-variant/40" aria-hidden="true" />
          <button
            type="button"
            onClick={() => handleCopy(selectedIds)}
            className="inline-flex items-center gap-1 font-label text-label-sm hover:underline"
          >
            <Copy className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("actions.copy", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            onClick={() => handleCut(selectedIds)}
            className="inline-flex items-center gap-1 font-label text-label-sm hover:underline"
          >
            <Scissors className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("actions.cut", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            onClick={() => {
              setMoveTargets(selectedIds);
              setMoveFolderChoice(selectedFolderId && selectedFolderId !== "root" ? selectedFolderId : "");
            }}
            className="inline-flex items-center gap-1 font-label text-label-sm hover:underline"
          >
            <FolderInput className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("actions.move", { ns: "documents" })}</span>
          </button>
          {selectedIds.length === 1 && (
            <button
              type="button"
              onClick={() => {
                const target = docs.find((d) => d.id === selectedIds[0]);
                if (target) {
                  setTagTargetDoc(target);
                  setTagChoiceIds(target.tags.map((tg) => tg.id));
                }
              }}
              className="inline-flex items-center gap-1 font-label text-label-sm hover:underline"
            >
              <TagIcon className="h-3.5 w-3.5" aria-hidden="true" />
              <span>{t("actions.tag", { ns: "documents" })}</span>
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleTrashSelected(selectedIds)}
            className="inline-flex items-center gap-1 font-label text-label-sm text-rose-300 hover:underline"
          >
            <Trash2 className="h-3.5 w-3.5" aria-hidden="true" />
            <span>{t("actions.moveToTrash", { ns: "documents" })}</span>
          </button>
          <button
            type="button"
            onClick={() => setSelectedIds([])}
            className="font-label text-label-sm opacity-80 hover:underline"
          >
            {t("actions.clearSelection", { ns: "documents" })}
          </button>
        </div>
      )}

      {/* Modals & Drawers */}
      <DocumentUploadQueueModal
        open={uploadOpen}
        workspaceId={wsId}
        folders={folders}
        campaigns={campaigns}
        defaultFolderId={
          selectedFolderId && selectedFolderId !== "root" ? selectedFolderId : null
        }
        defaultCampaignId={campaignFilter || null}
        initialFiles={droppedFiles}
        onClose={() => {
          setUploadOpen(false);
          setDroppedFiles(undefined);
        }}
        onUploaded={async (count) => {
          await invalidateDocsAndFolders();
          pushToast({
            variant: "success",
            title: t("toasts.uploadedCount", { ns: "documents", count }),
          });
        }}
      />

      <DocumentVersionsDrawer
        workspaceId={wsId}
        document={versionsDoc}
        canUploadVersion={Boolean(versionsDoc && canModifyDoc(versionsDoc))}
        onClose={() => setVersionsDoc(null)}
        onVersionAdded={async () => {
          await invalidateDocsAndFolders();
        }}
      />

      <ShortcutsHelpModal open={shortcutsOpen} onClose={() => setShortcutsOpen(false)} />

      {/* Rename Modal */}
      {renameTarget && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="doc-rename-title"
            className="w-full max-w-md space-y-3 rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <h2 id="doc-rename-title" className="font-title text-title-md">
              {t("modals.renameTitle", { ns: "documents" })}
            </h2>
            <input
              type="text"
              value={renameValue}
              onChange={(e) => setRenameValue(e.target.value)}
              aria-label={t("modals.renameLabel", { ns: "documents" })}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
            />
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setRenameTarget(null)}
                className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                disabled={!renameValue.trim()}
                onClick={() => void handleRenameConfirm()}
                className="rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary disabled:opacity-50 dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.save", { ns: "common" })}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Move Modal */}
      {moveTargets && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="doc-move-title"
            className="w-full max-w-md space-y-3 rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <h2 id="doc-move-title" className="font-title text-title-md">
              {t("modals.moveTitle", { ns: "documents" })}
            </h2>
            <select
              aria-label={t("modals.moveLabel", { ns: "documents" })}
              value={moveFolderChoice}
              onChange={(e) => setMoveFolderChoice(e.target.value)}
              className="w-full rounded border border-light-outline-variant bg-light-surface px-3 py-2 font-body text-body-md dark:border-dark-outline-variant dark:bg-dark-surface"
            >
              <option value="">{t("sidebar.folderParentRoot", { ns: "documents" })}</option>
              {folders.map((f) => (
                <option key={f.id} value={f.id}>
                  {"— ".repeat(f.depth)}
                  {f.name}
                </option>
              ))}
            </select>
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setMoveTargets(null)}
                className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                onClick={() => void handleMoveConfirm()}
                className="rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.confirm", { ns: "common" })}
              </button>
            </div>
          </div>
        </div>
      )}

      {/* Assign Tags Modal */}
      {tagTargetDoc && (
        <div className="fixed inset-0 z-50 flex items-center justify-center bg-black/50 p-4">
          <div
            role="dialog"
            aria-modal="true"
            aria-labelledby="doc-tags-title"
            className="w-full max-w-md space-y-3 rounded-md border border-light-outline-variant bg-light-surface p-5 shadow-xl dark:border-dark-outline-variant dark:bg-dark-surface"
          >
            <h2 id="doc-tags-title" className="font-title text-title-md">
              {t("modals.tagsTitle", { ns: "documents" })}
            </h2>
            {tags.length === 0 ? (
              <p className="font-body text-body-sm text-light-on-surface-variant">
                {t("sidebar.emptyTags", { ns: "documents" })}
              </p>
            ) : (
              <div className="flex flex-wrap gap-2">
                {tags.map((tg) => {
                  const checked = tagChoiceIds.includes(tg.id);
                  const cls = getCampaignColorClasses(tg.color);
                  return (
                    <label
                      key={tg.id}
                      className={`inline-flex cursor-pointer items-center gap-1.5 rounded-full border px-2.5 py-1 font-label text-label-sm ${
                        checked
                          ? "border-light-primary bg-light-primary text-light-on-primary"
                          : cls.badge
                      }`}
                    >
                      <input
                        type="checkbox"
                        checked={checked}
                        onChange={(e) =>
                          setTagChoiceIds((prev) =>
                            e.target.checked
                              ? [...prev, tg.id]
                              : prev.filter((id) => id !== tg.id),
                          )
                        }
                        className="sr-only"
                      />
                      <span>{tg.name}</span>
                    </label>
                  );
                })}
              </div>
            )}
            <div className="flex justify-end gap-2">
              <button
                type="button"
                onClick={() => setTagTargetDoc(null)}
                className="rounded border border-light-outline-variant px-3.5 py-1.5 font-label text-label-md"
              >
                {t("actions.cancel", { ns: "common" })}
              </button>
              <button
                type="button"
                onClick={() => void handleSaveDocTags()}
                className="rounded bg-light-primary px-4 py-1.5 font-label text-label-md text-light-on-primary dark:bg-dark-primary dark:text-dark-on-primary"
              >
                {t("actions.save", { ns: "common" })}
              </button>
            </div>
          </div>
        </div>
      )}
      {exportTabularOpen && wsId && (
        <ExportReportModal
          mode="tabular"
          workspaceId={wsId}
          campaignId={campaignFilter || null}
          onClose={() => setExportTabularOpen(false)}
        />
      )}
    </section>
  );
}
