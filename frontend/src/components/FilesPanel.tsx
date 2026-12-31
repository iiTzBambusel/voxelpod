import {
  type DragEvent,
  type MouseEvent,
  useCallback,
  useEffect,
  useMemo,
  useRef,
  useState,
} from "react";
import {
  bulkDeleteServerFiles,
  createServerDirectory,
  deleteServerFile,
  downloadSelectedFilesZip,
  getServerFileContent,
  getServerFileDownloadUrl,
  listServerFiles,
  renameServerFile,
  saveServerFileContent,
  uploadServerFile,
} from "../api/files";
import { ApiError } from "../api/client";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import type { FileContentResponse, FileEntry, FileListResponse } from "../types/files";
import type { ActiveOperation, RuntimeState } from "../types/server";
import { formatBytes } from "../utils/format";
import { FileActionModal, type FileActionModalState } from "./FileActionModal";
import { FileEditorView } from "./FileEditorView";
import { HelpLink } from "./HelpLink";

interface FilesPanelProps {
  serverId: string;
  runtimeState: RuntimeState;
  activeOperation: ActiveOperation;
  onOpenConfigEditor: () => void;
  onOpenDocs?: (path: string) => void;
}

interface UploadQueueItem {
  id: string;
  file: File;
  relativePath?: string;
  targetPath: string;
  progress: number;
  status: "queued" | "uploading" | "done" | "conflict" | "error" | "cancelled";
  error?: string;
  abort?: () => void;
}

interface ContextMenuState {
  entry: FileEntry;
  x: number;
  y: number;
}

interface DroppedEntryInput {
  file: File;
  relativePath?: string;
}

interface WebkitEntryLike {
  isFile: boolean;
  isDirectory: boolean;
  name: string;
  file?: (success: (file: File) => void, error?: (err: unknown) => void) => void;
  createReader?: () => {
    readEntries: (
      success: (entries: WebkitEntryLike[]) => void,
      error?: (err: unknown) => void,
    ) => void;
  };
}

interface DroppedPayload {
  files: DroppedEntryInput[];
  emptyDirs: string[];
}

function collectDroppedEntry(
  entry: WebkitEntryLike,
  prefix: string,
): Promise<DroppedPayload> {
  if (entry.isFile && entry.file) {
    return new Promise((resolve) => {
      entry.file?.(
        (file) => {
          const rel = prefix ? `${prefix}/${file.name}` : file.name;
          resolve({
            files: [{ file, relativePath: prefix ? rel : undefined }],
            emptyDirs: [],
          });
        },
        () => resolve({ files: [], emptyDirs: [] }),
      );
    });
  }
  if (entry.isDirectory && entry.createReader) {
    const reader = entry.createReader();
    const dirPrefix = prefix ? `${prefix}/${entry.name}` : entry.name;
    return new Promise((resolve) => {
      const collected: WebkitEntryLike[] = [];
      function readBatch() {
        reader.readEntries(
          (batch) => {
            if (batch.length === 0) {
              if (collected.length === 0) {
                resolve({ files: [], emptyDirs: [dirPrefix] });
                return;
              }
              Promise.all(collected.map((child) => collectDroppedEntry(child, dirPrefix))).then(
                (nested) => {
                  const files = nested.flatMap((item) => item.files);
                  const emptyDirs = nested.flatMap((item) => item.emptyDirs);
                  if (files.length === 0 && emptyDirs.length === 0) {
                    resolve({ files: [], emptyDirs: [dirPrefix] });
                  } else {
                    resolve({ files, emptyDirs });
                  }
                },
              );
              return;
            }
            collected.push(...batch);
            readBatch();
          },
          () => resolve({ files: [], emptyDirs: [] }),
        );
      }
      readBatch();
    });
  }
  return Promise.resolve({ files: [], emptyDirs: [] });
}

async function extractDroppedPayload(dataTransfer: DataTransfer): Promise<DroppedPayload> {
  const items = Array.from(dataTransfer.items ?? []);
  const entries = items
    .map((item) => (item.webkitGetAsEntry?.() as unknown as WebkitEntryLike | null) ?? null)
    .filter((entry): entry is WebkitEntryLike => entry !== null);

  if (entries.length > 0) {
    const nested = await Promise.all(entries.map((entry) => collectDroppedEntry(entry, "")));
    const files = nested.flatMap((item) => item.files);
    const emptyDirs = nested.flatMap((item) => item.emptyDirs);
    if (files.length > 0 || emptyDirs.length > 0) {
      return { files, emptyDirs };
    }
  }
  return {
    files: Array.from(dataTransfer.files).map((file) => ({ file })),
    emptyDirs: [],
  };
}

export function FilesPanel({
  serverId,
  runtimeState,
  activeOperation,
  onOpenConfigEditor,
  onOpenDocs,
}: FilesPanelProps) {
  const { locale, t, formatDateTime, formatNumber } = useI18n();
  const [currentPath, setCurrentPath] = useState("");
  const [listing, setListing] = useState<FileListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<string | null>(null);
  const [search, setSearch] = useState("");

  const [selectedPaths, setSelectedPaths] = useState<Set<string>>(new Set());
  const selectAllRef = useRef<HTMLInputElement | null>(null);
  const fileInputRef = useRef<HTMLInputElement | null>(null);

  const [modalState, setModalState] = useState<FileActionModalState | null>(null);
  const [modalBusy, setModalBusy] = useState(false);
  const [modalError, setModalError] = useState<string | null>(null);

  const [openFile, setOpenFile] = useState<FileContentResponse | null>(null);
  const [editorDraft, setEditorDraft] = useState("");
  const [editorSaving, setEditorSaving] = useState(false);
  const [editorError, setEditorError] = useState<string | null>(null);
  const [editorNotice, setEditorNotice] = useState<string | null>(null);

  const [dragActive, setDragActive] = useState(false);
  const [dropTargetFolder, setDropTargetFolder] = useState<string | null>(null);
  const dragCounterRef = useRef(0);
  const [uploadQueue, setUploadQueue] = useState<UploadQueueItem[]>([]);
  const [bulkConflictBusy, setBulkConflictBusy] = useState(false);
  const [zipBusy, setZipBusy] = useState(false);

  const [contextMenu, setContextMenu] = useState<ContextMenuState | null>(null);

  const canWrite =
    (runtimeState === "stopped" || runtimeState === "crashed") && activeOperation === "none";

  const loadDirectory = useCallback(
    async (targetPath: string, silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const res = await listServerFiles(serverId, targetPath);
        setListing(res);
        setCurrentPath(res.current_path);
        setSelectedPaths(new Set());
        setError(null);
      } catch (err) {
        setError(translateApiError(err, t, "files.panel.err_load_dir"));
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId, t],
  );

  useEffect(() => {
    setOpenFile(null);
    setEditorDraft("");
    setSearch("");
    void loadDirectory("", false);
  }, [loadDirectory]);

  // Refresh listing when server transitions between running and stopped while viewing folder.
  useEffect(() => {
    if (!openFile) {
      void loadDirectory(currentPath, true);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [runtimeState, activeOperation]);

  useEffect(() => {
    if (!contextMenu) return;
    function closeMenu() {
      setContextMenu(null);
    }
    function handleKey(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setContextMenu(null);
      }
    }
    window.addEventListener("click", closeMenu);
    window.addEventListener("scroll", closeMenu, true);
    window.addEventListener("keydown", handleKey);
    return () => {
      window.removeEventListener("click", closeMenu);
      window.removeEventListener("scroll", closeMenu, true);
      window.removeEventListener("keydown", handleKey);
    };
  }, [contextMenu]);

  const filteredEntries = useMemo(() => {
    const entries = listing?.entries ?? [];
    const term = search.trim().toLowerCase();
    if (!term) return entries;
    return entries.filter((entry) => entry.name.toLowerCase().includes(term));
  }, [listing, search]);

  const allFilteredSelected =
    filteredEntries.length > 0 && filteredEntries.every((entry) => selectedPaths.has(entry.path));
  const someFilteredSelected =
    filteredEntries.some((entry) => selectedPaths.has(entry.path)) && !allFilteredSelected;

  useEffect(() => {
    if (selectAllRef.current) {
      selectAllRef.current.indeterminate = someFilteredSelected;
    }
  }, [someFilteredSelected]);

  const selectedEntries = useMemo(() => {
    const entries = listing?.entries ?? [];
    return entries.filter((entry) => selectedPaths.has(entry.path));
  }, [listing, selectedPaths]);

  const deletableSelected = useMemo(
    () => selectedEntries.filter((entry) => !entry.read_only),
    [selectedEntries],
  );

  const conflictItems = useMemo(
    () => uploadQueue.filter((item) => item.status === "conflict"),
    [uploadQueue],
  );

  function navigateToFolder(targetPath: string) {
    if (openFile && editorDraft !== openFile.content && openFile.writable) {
      setModalError(null);
      setModalState({ kind: "discard-changes", targetPath });
      return;
    }
    setOpenFile(null);
    setEditorDraft("");
    setEditorError(null);
    setEditorNotice(null);
    setSearch("");
    void loadDirectory(targetPath, false);
  }

  async function handleOpenFile(entry: FileEntry) {
    setError(null);
    setFeedback(null);
    setEditorError(null);
    setEditorNotice(null);
    try {
      const content = await getServerFileContent(serverId, entry.path);
      setOpenFile(content);
      setEditorDraft(content.content);
    } catch (err) {
      if (err instanceof ApiError && (err.status === 415 || err.status === 413)) {
        setError(
          t("files.panel.err_open_use_download", {
            message: translateApiError(err, t, "files.panel.err_open"),
          }),
        );
      } else {
        setError(translateApiError(err, t, "files.panel.err_open"));
      }
    }
  }

  async function handleSaveEditor() {
    if (!openFile || !openFile.writable) return;
    setEditorSaving(true);
    setEditorError(null);
    setEditorNotice(null);
    try {
      const updatedEntry = await saveServerFileContent(serverId, openFile.path, editorDraft);
      setOpenFile({
        ...openFile,
        content: editorDraft,
        size_bytes: updatedEntry.size_bytes ?? new Blob([editorDraft]).size,
        modified_at: updatedEntry.modified_at,
      });
      setEditorNotice(t("files.panel.saved_notice", { name: openFile.name }));
    } catch (err) {
      setEditorError(translateApiError(err, t, "files.panel.err_save"));
    } finally {
      setEditorSaving(false);
    }
  }

  function triggerDownload(path: string) {
    const url = getServerFileDownloadUrl(serverId, path);
    const link = document.createElement("a");
    link.href = url;
    link.rel = "noopener";
    document.body.appendChild(link);
    link.click();
    link.remove();
  }

  async function handleBulkZipDownload() {
    if (selectedPaths.size === 0) return;
    setZipBusy(true);
    setError(null);
    try {
      await downloadSelectedFilesZip(serverId, Array.from(selectedPaths));
    } catch (err) {
      setError(translateApiError(err, t, "files.panel.err_zip"));
    } finally {
      setZipBusy(false);
    }
  }

  async function runSingleUpload(item: UploadQueueItem, overwrite: boolean) {
    setUploadQueue((prev) =>
      prev.map((q) =>
        q.id === item.id ? { ...q, status: "uploading", progress: 0, error: undefined } : q,
      ),
    );
    const handle = uploadServerFile(serverId, {
      path: item.targetPath,
      file: item.file,
      relativePath: item.relativePath,
      overwrite,
      onProgress: (loaded, total) => {
        const pct = total > 0 ? Math.min(100, Math.round((loaded / total) * 100)) : 0;
        setUploadQueue((prev) =>
          prev.map((q) => (q.id === item.id ? { ...q, progress: pct } : q)),
        );
      },
    });
    setUploadQueue((prev) =>
      prev.map((q) => (q.id === item.id ? { ...q, abort: handle.abort } : q)),
    );

    try {
      await handle.promise;
      setUploadQueue((prev) =>
        prev.map((q) =>
          q.id === item.id ? { ...q, status: "done", progress: 100, abort: undefined } : q,
        ),
      );
      void loadDirectory(currentPath, true);
    } catch (err) {
      if (err instanceof ApiError && err.status === 409) {
        setUploadQueue((prev) =>
          prev.map((q) =>
            q.id === item.id
              ? {
                  ...q,
                  status: "conflict",
                  error: translateApiError(err, t, "files.panel.err_upload"),
                  abort: undefined,
                }
              : q,
          ),
        );
        return;
      }
      if (err instanceof ApiError && err.message === "Upload cancelled.") {
        setUploadQueue((prev) =>
          prev.map((q) =>
            q.id === item.id ? { ...q, status: "cancelled", abort: undefined } : q,
          ),
        );
        return;
      }
      setUploadQueue((prev) =>
        prev.map((q) =>
          q.id === item.id
            ? {
                ...q,
                status: "error",
                error: translateApiError(err, t, "files.panel.err_upload"),
                abort: undefined,
              }
            : q,
        ),
      );
    }
  }

  async function enqueueUploads(
    inputs: DroppedEntryInput[],
    targetPath = currentPath,
    emptyDirs: string[] = [],
  ) {
    if (!canWrite || (inputs.length === 0 && emptyDirs.length === 0)) return;
    setError(null);

    for (const relDir of emptyDirs) {
      const parts = relDir.split("/").filter(Boolean);
      let parentAcc = targetPath;
      for (const segment of parts) {
        try {
          await createServerDirectory(serverId, parentAcc, segment);
        } catch (err) {
          if (!(err instanceof ApiError && err.status === 409)) {
            setError(translateApiError(err, t, "files.panel.err_create_dropped_dir"));
            break;
          }
        }
        parentAcc = parentAcc ? `${parentAcc}/${segment}` : segment;
      }
    }
    if (emptyDirs.length > 0 && inputs.length === 0) {
      void loadDirectory(currentPath, true);
      return;
    }

    const maxBytes = listing?.max_upload_bytes ?? 1024 * 1024 * 1024;
    const newItems: UploadQueueItem[] = inputs.map((input, idx) => {
      const id = `${Date.now()}-${idx}-${Math.random().toString(36).slice(2, 7)}`;
      if (input.file.size > maxBytes) {
        return {
          id,
          file: input.file,
          relativePath: input.relativePath,
          targetPath,
          progress: 0,
          status: "error",
          error: t("files.panel.err_file_too_large", { max: formatBytes(maxBytes, locale) }),
        };
      }
      return {
        id,
        file: input.file,
        relativePath: input.relativePath,
        targetPath,
        progress: 0,
        status: "queued",
      };
    });

    setUploadQueue((prev) => [...newItems, ...prev].slice(0, 50));
    for (const item of newItems) {
      if (item.status === "queued") {
        await runSingleUpload(item, false);
      }
    }
  }

  async function handleOverwriteAllConflicts() {
    if (conflictItems.length === 0 || bulkConflictBusy) return;
    setBulkConflictBusy(true);
    try {
      for (const item of conflictItems) {
        await runSingleUpload(item, true);
      }
    } finally {
      setBulkConflictBusy(false);
    }
  }

  function handleSkipAllConflicts() {
    if (bulkConflictBusy) return;
    setUploadQueue((prev) => prev.filter((item) => item.status !== "conflict"));
  }

  function handleDragEnter(event: DragEvent<HTMLDivElement>) {
    if (!canWrite || openFile) return;
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current += 1;
    setDragActive(true);
  }

  function handleDragOver(event: DragEvent<HTMLDivElement>) {
    if (!canWrite || openFile) return;
    event.preventDefault();
    event.stopPropagation();
  }

  function handleDragLeave(event: DragEvent<HTMLDivElement>) {
    if (!canWrite || openFile) return;
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current = Math.max(0, dragCounterRef.current - 1);
    if (dragCounterRef.current === 0) {
      setDragActive(false);
      setDropTargetFolder(null);
    }
  }

  async function handleDropPayload(dataTransfer: DataTransfer, targetFolder: string) {
    const payload = await extractDroppedPayload(dataTransfer);
    await enqueueUploads(payload.files, targetFolder, payload.emptyDirs);
  }

  async function handleDrop(event: DragEvent<HTMLDivElement>) {
    if (!canWrite || openFile) return;
    event.preventDefault();
    event.stopPropagation();
    dragCounterRef.current = 0;
    setDragActive(false);
    const target = dropTargetFolder ?? currentPath;
    setDropTargetFolder(null);
    await handleDropPayload(event.dataTransfer, target);
  }

  function openContextMenuAt(entry: FileEntry, clientX: number, clientY: number) {
    const menuWidth = 220;
    const menuHeight = 230;
    const x = Math.max(8, Math.min(clientX, window.innerWidth - menuWidth - 8));
    const y = Math.max(8, Math.min(clientY, window.innerHeight - menuHeight - 8));
    setContextMenu({ entry, x, y });
  }

  function handleRowContextMenu(event: MouseEvent<HTMLElement>, entry: FileEntry) {
    event.preventDefault();
    event.stopPropagation();
    openContextMenuAt(entry, event.clientX, event.clientY);
  }

  function toggleSelect(path: string) {
    setSelectedPaths((prev) => {
      const next = new Set(prev);
      if (next.has(path)) {
        next.delete(path);
      } else {
        next.add(path);
      }
      return next;
    });
  }

  function toggleSelectAll() {
    if (allFilteredSelected) {
      setSelectedPaths(new Set());
      return;
    }
    setSelectedPaths(new Set(filteredEntries.map((entry) => entry.path)));
  }

  async function handleCreateFolder(name: string) {
    setModalBusy(true);
    setModalError(null);
    try {
      await createServerDirectory(serverId, currentPath, name);
      setModalState(null);
      setFeedback(t("files.panel.created_folder", { name }));
      await loadDirectory(currentPath, true);
    } catch (err) {
      setModalError(translateApiError(err, t, "files.panel.err_create_folder"));
    } finally {
      setModalBusy(false);
    }
  }

  async function handleRename(entry: FileEntry, newName: string) {
    setModalBusy(true);
    setModalError(null);
    try {
      await renameServerFile(serverId, entry.path, newName);
      setModalState(null);
      setFeedback(t("files.panel.renamed_entry", { from: entry.name, to: newName }));
      await loadDirectory(currentPath, true);
    } catch (err) {
      setModalError(translateApiError(err, t, "files.panel.err_rename"));
    } finally {
      setModalBusy(false);
    }
  }

  async function handleDelete(entry: FileEntry) {
    setModalBusy(true);
    setModalError(null);
    try {
      await deleteServerFile(serverId, entry.path);
      setModalState(null);
      setFeedback(t("files.panel.deleted_entry", { name: entry.name }));
      await loadDirectory(currentPath, true);
    } catch (err) {
      setModalError(translateApiError(err, t, "files.panel.err_delete"));
    } finally {
      setModalBusy(false);
    }
  }

  async function handleBulkDelete(entries: FileEntry[]) {
    setModalBusy(true);
    setModalError(null);
    try {
      const res = await bulkDeleteServerFiles(
        serverId,
        entries.map((entry) => entry.path),
      );
      setModalState(null);
      setFeedback(
        t(
          res.deleted_count === 1
            ? "files.panel.deleted_bulk_one"
            : "files.panel.deleted_bulk_other",
          { count: formatNumber(res.deleted_count) },
        ),
      );
      await loadDirectory(currentPath, true);
    } catch (err) {
      setModalError(translateApiError(err, t, "files.panel.err_bulk_delete"));
    } finally {
      setModalBusy(false);
    }
  }

  const parentPath = currentPath.includes("/")
    ? currentPath.slice(0, currentPath.lastIndexOf("/"))
    : "";

  return (
    <div
      onDragEnter={handleDragEnter}
      onDragOver={handleDragOver}
      onDragLeave={handleDragLeave}
      onDrop={(e) => void handleDrop(e)}
      className={`relative space-y-4 ${!openFile && selectedPaths.size > 0 ? "pb-36" : ""}`}
    >
      {dragActive && canWrite && !openFile && (
        <div className="pointer-events-none fixed bottom-5 left-1/2 z-40 -translate-x-1/2 rounded-xl border border-vp-accent bg-vp-surface/95 px-4 py-2 text-center shadow-2xl backdrop-blur-md">
          <p className="text-xs font-semibold text-vp-text">
            {dropTargetFolder
              ? t("files.panel.drop_into_folder", { folder: dropTargetFolder })
              : t("files.panel.drop_into_root", {
                  target: currentPath ? `/${currentPath}` : t("files.panel.server_root"),
                })}
          </p>
        </div>
      )}

      {!canWrite && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/12 px-4 py-2.5 text-sm text-amber-800 dark:text-amber-200">
          {activeOperation !== "none"
            ? t("files.panel.busy_ro", { operation: activeOperation })
            : t("files.panel.running_ro")}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/12 px-4 py-2.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {feedback && (
        <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/12 px-4 py-2.5 text-sm text-emerald-700 dark:text-emerald-200">
          {feedback}
        </div>
      )}

      {openFile ? (
        <FileEditorView
          file={openFile}
          draft={editorDraft}
          saving={editorSaving}
          error={editorError}
          savedNotice={editorNotice}
          onChangeDraft={setEditorDraft}
          onSave={() => void handleSaveEditor()}
          onRevert={() => {
            setEditorDraft(openFile.content);
            setEditorNotice(null);
            setEditorError(null);
          }}
          onBack={() => navigateToFolder(currentPath)}
          onDownload={() => triggerDownload(openFile.path)}
          onOpenConfigEditor={onOpenConfigEditor}
        />
      ) : (
        <>
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-vp-border bg-vp-surface p-3.5">
            <nav aria-label={t("files.panel.breadcrumbs_aria")} className="flex min-w-0 flex-wrap items-center gap-1.5 text-sm">
              {(listing?.breadcrumbs ?? [{ name: t("files.panel.server_root"), path: "" }]).map(
                (crumb, idx, arr) => (
                  <div key={crumb.path || "root"} className="flex items-center gap-1.5">
                    {idx > 0 && <span className="text-vp-muted">/</span>}
                    <button
                      type="button"
                      onClick={() => navigateToFolder(crumb.path)}
                      className={`rounded px-1.5 py-0.5 text-sm ${
                        idx === arr.length - 1
                          ? "font-semibold text-vp-text"
                          : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                      }`}
                    >
                      {crumb.path === "" ? t("files.panel.server_root") : crumb.name}
                    </button>
                  </div>
                ),
              )}
            </nav>

            <div className="flex flex-wrap items-center gap-2">
              <HelpLink
                to="/docs/files-and-config#file-explorer"
                label={t("files.panel.help_label")}
                onNavigate={onOpenDocs}
              />
              {currentPath && (
                <button
                  type="button"
                  onClick={() => navigateToFolder(parentPath)}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {t("files.panel.up_btn")}
                </button>
              )}
              <input
                type="search"
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-label={t("files.panel.filter_aria")}
                value={search}
                onChange={(e) => setSearch(e.target.value)}
                placeholder={t("files.panel.filter_placeholder")}
                className="w-40 rounded-lg border border-vp-border-strong bg-vp-bg px-2.5 py-1.5 text-xs text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none sm:w-48"
              />
              <input
                ref={fileInputRef}
                type="file"
                multiple
                className="hidden"
                onChange={(e) => {
                  const files = Array.from(e.target.files ?? []).map((file) => ({ file }));
                  e.target.value = "";
                  void enqueueUploads(files);
                }}
              />
              <button
                type="button"
                disabled={!canWrite}
                onClick={() => fileInputRef.current?.click()}
                className="rounded-lg bg-vp-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
              >
                {t("files.panel.upload_files")}
              </button>
              <button
                type="button"
                disabled={!canWrite}
                onClick={() => {
                  setModalError(null);
                  setModalState({ kind: "mkdir" });
                }}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                {t("files.panel.new_folder")}
              </button>
              <button
                type="button"
                disabled={!listing?.exists}
                onClick={() => triggerDownload(currentPath)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                {t("files.panel.download_folder_zip")}
              </button>
              <button
                type="button"
                onClick={() => void loadDirectory(currentPath, false)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("files.panel.refresh")}
              </button>
            </div>
          </div>

          <div className="flex flex-wrap items-center justify-between gap-2 px-1 text-xs text-vp-muted">
            <span>
              {canWrite
                ? t("files.panel.drag_hint", {
                    max: formatBytes(listing?.max_upload_bytes ?? 1024 * 1024 * 1024, locale),
                  })
                : t("files.panel.ro_browsing")}
            </span>
            <span>
              {t("files.panel.free_disk_tip", {
                size: formatBytes(listing?.free_disk_bytes ?? null, locale),
              })}
            </span>
          </div>

          {uploadQueue.length > 0 && (
            <div className="space-y-2 rounded-xl border border-vp-border bg-vp-surface p-3.5">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <span className="text-xs font-semibold text-vp-text">
                  {t("files.panel.uploads_title")}
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  {conflictItems.length > 0 && (
                    <>
                      <button
                        type="button"
                        disabled={bulkConflictBusy}
                        onClick={() => void handleOverwriteAllConflicts()}
                        className="rounded bg-amber-600 px-2.5 py-1 text-xs font-medium text-white hover:bg-amber-500 disabled:opacity-40"
                      >
                        {t("files.panel.overwrite_all", {
                          count: formatNumber(conflictItems.length),
                        })}
                      </button>
                      <button
                        type="button"
                        disabled={bulkConflictBusy}
                        onClick={handleSkipAllConflicts}
                        className="rounded border border-vp-border-strong px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                      >
                        {t("files.panel.skip_all", {
                          count: formatNumber(conflictItems.length),
                        })}
                      </button>
                    </>
                  )}
                  <button
                    type="button"
                    onClick={() =>
                      setUploadQueue((prev) =>
                        prev.filter((item) => item.status === "uploading" || item.status === "queued"),
                      )
                    }
                    className="text-xs text-vp-muted hover:text-vp-text"
                  >
                    {t("files.panel.clear_finished")}
                  </button>
                </div>
              </div>
              <div className="space-y-2">
                {uploadQueue.map((item) => {
                  const displayTarget =
                    item.targetPath && item.targetPath !== currentPath
                      ? `${item.targetPath}/${item.relativePath ?? item.file.name}`
                      : (item.relativePath ?? item.file.name);
                  return (
                    <div
                      key={item.id}
                      className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-vp-border bg-vp-bg px-3 py-2 text-xs"
                    >
                      <div className="min-w-0 flex-1">
                        <p className="truncate font-mono text-vp-text">{displayTarget}</p>
                        {item.status === "uploading" && (
                          <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-vp-surface-muted">
                            <div
                              className="h-full bg-vp-accent transition-all"
                              style={{ width: `${item.progress}%` }}
                            />
                          </div>
                        )}
                        {item.error && (
                          <p className="mt-1 text-rose-700 dark:text-rose-300">{item.error}</p>
                        )}
                      </div>
                      <div className="flex items-center gap-2">
                        {item.status === "uploading" && (
                          <>
                            <span className="text-vp-muted">{item.progress}%</span>
                            <button
                              type="button"
                              onClick={() => item.abort?.()}
                              className="rounded border border-vp-border-strong px-2 py-0.5 text-vp-text-secondary hover:bg-vp-elevated"
                            >
                              {t("files.panel.cancel")}
                            </button>
                          </>
                        )}
                        {item.status === "done" && (
                          <span className="text-emerald-700 dark:text-emerald-300">
                            {t("files.panel.uploaded")}
                          </span>
                        )}
                        {item.status === "cancelled" && (
                          <span className="text-vp-muted">{t("files.panel.cancelled")}</span>
                        )}
                        {item.status === "conflict" && (
                          <>
                            <button
                              type="button"
                              disabled={bulkConflictBusy}
                              onClick={() => void runSingleUpload(item, true)}
                              className="rounded bg-amber-600 px-2 py-0.5 font-medium text-white hover:bg-amber-500 disabled:opacity-40"
                            >
                              {t("files.panel.overwrite")}
                            </button>
                            <button
                              type="button"
                              disabled={bulkConflictBusy}
                              onClick={() =>
                                setUploadQueue((prev) => prev.filter((q) => q.id !== item.id))
                              }
                              className="rounded border border-vp-border-strong px-2 py-0.5 text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                            >
                              {t("files.panel.skip")}
                            </button>
                          </>
                        )}
                      </div>
                    </div>
                  );
                })}
              </div>
            </div>
          )}

          {loading ? (
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
              {t("files.panel.loading")}
            </div>
          ) : !listing?.exists ? (
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
              {t("files.panel.no_data_dir")}
            </div>
          ) : filteredEntries.length === 0 ? (
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
              {search.trim() ? t("files.panel.empty_filtered") : t("files.panel.empty_folder")}
            </div>
          ) : (
            <div
              className={`overflow-hidden rounded-2xl border bg-vp-surface transition-shadow ${
                dragActive && canWrite
                  ? "border-dashed border-vp-accent ring-2 ring-vp-accent/40"
                  : "border-vp-border"
              }`}
            >
              {/* Desktop table */}
              <div className="hidden sm:block">
                <table className="w-full border-collapse text-left text-sm">
                  <thead>
                    <tr className="border-b border-vp-border bg-vp-surface-muted text-xs font-medium text-vp-muted">
                      <th className="w-10 px-3 py-2.5">
                        <input
                          ref={selectAllRef}
                          type="checkbox"
                          aria-label={t("files.panel.select_all_aria")}
                          checked={allFilteredSelected}
                          onChange={toggleSelectAll}
                          className="h-4 w-4 rounded border-vp-border-strong accent-vp-accent"
                        />
                      </th>
                      <th className="px-3 py-2.5">{t("files.panel.col_name")}</th>
                      <th className="w-28 px-3 py-2.5">{t("files.panel.col_size")}</th>
                      <th className="w-40 px-3 py-2.5">{t("files.panel.col_modified")}</th>
                      <th className="w-14 px-3 py-2.5 text-right">{t("files.panel.col_actions")}</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-vp-border">
                    {filteredEntries.map((entry) => {
                      const checked = selectedPaths.has(entry.path);
                      const isDropHover = dragActive && canWrite && entry.is_dir && dropTargetFolder === entry.path;
                      return (
                        <tr
                          key={entry.path}
                          onClick={() => {
                            if (entry.is_dir) {
                              navigateToFolder(entry.path);
                            } else {
                              void handleOpenFile(entry);
                            }
                          }}
                          onContextMenu={(e) => handleRowContextMenu(e, entry)}
                          onDragOver={(e) => {
                            if (!canWrite) return;
                            e.preventDefault();
                            e.stopPropagation();
                            setDragActive(true);
                            setDropTargetFolder(entry.is_dir ? entry.path : null);
                          }}
                          onDragLeave={(e) => {
                            if (!canWrite || !entry.is_dir) return;
                            if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                              setDropTargetFolder((prev) => (prev === entry.path ? null : prev));
                            }
                          }}
                          onDrop={(e) => {
                            if (!canWrite || !entry.is_dir) return;
                            e.preventDefault();
                            e.stopPropagation();
                            dragCounterRef.current = 0;
                            setDragActive(false);
                            setDropTargetFolder(null);
                            void handleDropPayload(e.dataTransfer, entry.path);
                          }}
                          className={`cursor-pointer transition-colors hover:bg-vp-elevated/60 ${
                            isDropHover
                              ? "bg-vp-accent-soft ring-2 ring-inset ring-vp-accent"
                              : checked
                                ? "bg-vp-accent-soft/50"
                                : ""
                          }`}
                        >
                          <td className="px-3 py-2.5" onClick={(e) => e.stopPropagation()}>
                            <input
                              type="checkbox"
                              aria-label={t("files.panel.select_entry_aria", { name: entry.name })}
                              checked={checked}
                              onChange={() => toggleSelect(entry.path)}
                              className="h-4 w-4 rounded border-vp-border-strong accent-vp-accent"
                            />
                          </td>
                          <td className="px-3 py-2.5">
                            <div className="flex items-center gap-2">
                              <span
                                aria-hidden="true"
                                className="inline-flex h-6 w-9 shrink-0 items-center justify-center rounded bg-vp-surface-muted font-mono text-[11px] font-semibold text-vp-muted"
                              >
                                {entry.is_dir
                                  ? t("files.panel.badge_dir")
                                  : t("files.panel.badge_file")}
                              </span>
                              <span className="truncate font-medium text-vp-text">{entry.name}</span>
                              {isDropHover && (
                                <span className="rounded bg-vp-accent px-1.5 py-0.5 text-[11px] font-semibold text-white">
                                  {t("files.panel.drop_here")}
                                </span>
                              )}
                              {entry.managed_hint === "config_editor" && (
                                <span className="rounded bg-vp-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-vp-accent">
                                  {t("files.panel.managed_ro")}
                                </span>
                              )}
                              {entry.is_world_path && (
                                <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:text-amber-200">
                                  {t("files.panel.world_badge")}
                                </span>
                              )}
                            </div>
                          </td>
                          <td className="px-3 py-2.5 font-mono text-xs text-vp-muted">
                            {entry.is_dir ? "—" : formatBytes(entry.size_bytes, locale)}
                          </td>
                          <td className="px-3 py-2.5 text-xs text-vp-muted">
                            {entry.modified_at ? formatDateTime(entry.modified_at) : "—"}
                          </td>
                          <td className="px-3 py-2.5 text-right" onClick={(e) => e.stopPropagation()}>
                            <button
                              type="button"
                              aria-label={t("files.panel.actions_aria", { name: entry.name })}
                              onClick={(e) => {
                                const rect = e.currentTarget.getBoundingClientRect();
                                openContextMenuAt(entry, rect.right - 220, rect.bottom + 4);
                              }}
                              className="rounded-lg px-2 py-1 text-sm font-semibold text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                            >
                              &#8942;
                            </button>
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>

              {/* Mobile card list */}
              <div className="divide-y divide-vp-border sm:hidden">
                <div className="flex items-center justify-between bg-vp-surface-muted px-3.5 py-2 text-xs text-vp-muted">
                  <label className="flex items-center gap-2">
                    <input
                      type="checkbox"
                      checked={allFilteredSelected}
                      onChange={toggleSelectAll}
                      className="h-4 w-4 rounded border-vp-border-strong accent-vp-accent"
                    />
                    <span>{t("files.panel.select_all")}</span>
                  </label>
                  <span>
                    {t(
                      filteredEntries.length === 1
                        ? "files.panel.items_count_one"
                        : "files.panel.items_count_other",
                      { count: formatNumber(filteredEntries.length) },
                    )}
                  </span>
                </div>
                {filteredEntries.map((entry) => {
                  const checked = selectedPaths.has(entry.path);
                  const isDropHover = dragActive && canWrite && entry.is_dir && dropTargetFolder === entry.path;
                  return (
                    <div
                      key={entry.path}
                      onClick={() => {
                        if (entry.is_dir) {
                          navigateToFolder(entry.path);
                        } else {
                          void handleOpenFile(entry);
                        }
                      }}
                      onDragOver={(e) => {
                        if (!canWrite) return;
                        e.preventDefault();
                        e.stopPropagation();
                        setDragActive(true);
                        setDropTargetFolder(entry.is_dir ? entry.path : null);
                      }}
                      onDragLeave={(e) => {
                        if (!canWrite || !entry.is_dir) return;
                        if (!e.currentTarget.contains(e.relatedTarget as Node | null)) {
                          setDropTargetFolder((prev) => (prev === entry.path ? null : prev));
                        }
                      }}
                      onDrop={(e) => {
                        if (!canWrite || !entry.is_dir) return;
                        e.preventDefault();
                        e.stopPropagation();
                        dragCounterRef.current = 0;
                        setDragActive(false);
                        setDropTargetFolder(null);
                        void handleDropPayload(e.dataTransfer, entry.path);
                      }}
                      className={`flex items-center justify-between gap-2 px-3.5 py-3 ${
                        isDropHover
                          ? "bg-vp-accent-soft ring-2 ring-inset ring-vp-accent"
                          : checked
                            ? "bg-vp-accent-soft/50"
                            : ""
                      }`}
                    >
                      <div className="flex min-w-0 items-center gap-2.5">
                        <input
                          type="checkbox"
                          aria-label={t("files.panel.select_entry_aria", { name: entry.name })}
                          checked={checked}
                          onClick={(e) => e.stopPropagation()}
                          onChange={() => toggleSelect(entry.path)}
                          className="h-4 w-4 shrink-0 rounded border-vp-border-strong accent-vp-accent"
                        />
                        <div className="min-w-0">
                          <p className="truncate text-sm font-medium text-vp-text">
                            {entry.is_dir
                              ? `${t("files.panel.mobile_dir_prefix")}${entry.name}`
                              : entry.name}
                          </p>
                          <p className="text-xs text-vp-muted">
                            {entry.is_dir
                              ? t("files.panel.mobile_folder")
                              : formatBytes(entry.size_bytes, locale)}{" "}
                            · {entry.modified_at ? formatDateTime(entry.modified_at) : "—"}
                          </p>
                        </div>
                      </div>
                      <button
                        type="button"
                        aria-label={t("files.panel.actions_aria", { name: entry.name })}
                        onClick={(e) => {
                          e.stopPropagation();
                          const rect = e.currentTarget.getBoundingClientRect();
                          openContextMenuAt(entry, rect.right - 220, rect.bottom + 4);
                        }}
                        className="rounded-lg px-2.5 py-1.5 text-sm font-semibold text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                      >
                        &#8942;
                      </button>
                    </div>
                  );
                })}
              </div>

              {listing.truncated && (
                <div className="border-t border-vp-border bg-vp-surface-muted px-4 py-2 text-xs text-vp-muted">
                  {t("files.panel.truncated")}
                </div>
              )}
            </div>
          )}
        </>
      )}

      {!openFile && selectedPaths.size > 0 && (
        <aside
          aria-label={t("files.panel.selected_aria")}
          className="fixed right-4 bottom-4 left-4 z-40 rounded-2xl border border-vp-accent/45 bg-vp-surface/95 p-3.5 shadow-2xl backdrop-blur-md sm:left-auto sm:right-5 sm:w-96"
        >
          <div className="flex items-center justify-between gap-2">
            <span className="text-xs font-semibold text-vp-text">
              {t(
                selectedPaths.size === 1
                  ? "files.panel.selected_one"
                  : "files.panel.selected_other",
                { count: formatNumber(selectedPaths.size) },
              )}
            </span>
            <button
              type="button"
              onClick={() => setSelectedPaths(new Set())}
              className="rounded-md px-2 py-0.5 text-xs font-medium text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
            >
              {t("files.panel.clear")}
            </button>
          </div>
          <ul className="mt-2 space-y-1 text-xs text-vp-text-secondary">
            {selectedEntries.slice(0, 4).map((entry) => (
              <li key={entry.path} title={entry.path} className="truncate font-mono">
                {entry.is_dir ? t("files.panel.mobile_dir_prefix") : ""}
                {entry.name}
              </li>
            ))}
            {selectedEntries.length > 4 && (
              <li className="text-[11px] text-vp-muted">
                {t("files.panel.more_items", { count: formatNumber(selectedEntries.length - 4) })}
              </li>
            )}
          </ul>
          <div className="mt-3 flex flex-wrap items-center gap-2">
            <button
              type="button"
              disabled={zipBusy}
              onClick={() => void handleBulkZipDownload()}
              className="flex-1 rounded-lg bg-vp-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
            >
              {zipBusy ? t("files.panel.preparing_zip") : t("files.panel.download_zip")}
            </button>
            <button
              type="button"
              disabled={!canWrite || deletableSelected.length === 0}
              onClick={() => {
                setModalError(null);
                setModalState({
                  kind: "bulk-delete",
                  entries: deletableSelected,
                  skippedProtectedCount: selectedEntries.length - deletableSelected.length,
                });
              }}
              className="rounded-lg border border-rose-500/40 bg-rose-500/12 px-3 py-1.5 text-xs font-semibold text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
            >
              {t("files.panel.delete_count", { count: formatNumber(deletableSelected.length) })}
            </button>
          </div>
        </aside>
      )}

      {contextMenu && (
        <div
          role="menu"
          onClick={(e) => e.stopPropagation()}
          style={{ left: contextMenu.x, top: contextMenu.y }}
          className="fixed z-50 w-55 rounded-xl border border-vp-border bg-vp-surface p-1.5 text-sm shadow-2xl"
        >
          {contextMenu.entry.is_dir ? (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                const target = contextMenu.entry;
                setContextMenu(null);
                navigateToFolder(target.path);
              }}
              className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-vp-text hover:bg-vp-elevated"
            >
              {t("files.panel.menu_open_folder")}
            </button>
          ) : (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                const target = contextMenu.entry;
                setContextMenu(null);
                void handleOpenFile(target);
              }}
              className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-vp-text hover:bg-vp-elevated"
            >
              {contextMenu.entry.editable && canWrite
                ? t("files.panel.menu_open_edit")
                : t("files.panel.menu_view")}
            </button>
          )}

          {contextMenu.entry.managed_hint === "config_editor" && (
            <button
              type="button"
              role="menuitem"
              onClick={() => {
                setContextMenu(null);
                onOpenConfigEditor();
              }}
              className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-vp-accent hover:bg-vp-elevated"
            >
              {t("files.panel.menu_open_config")}
            </button>
          )}

          <button
            type="button"
            role="menuitem"
            onClick={() => {
              const target = contextMenu.entry;
              setContextMenu(null);
              triggerDownload(target.path);
            }}
            className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-vp-text hover:bg-vp-elevated"
          >
            {contextMenu.entry.is_dir
              ? t("files.panel.menu_download_zip")
              : t("files.panel.menu_download")}
          </button>

          {canWrite && contextMenu.entry.managed_hint !== "config_editor" && (
            <>
              <div className="my-1 border-t border-vp-border" />
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  const target = contextMenu.entry;
                  setContextMenu(null);
                  setModalError(null);
                  setModalState({ kind: "rename", entry: target });
                }}
                className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-vp-text hover:bg-vp-elevated"
              >
                {t("files.panel.menu_rename")}
              </button>
              <button
                type="button"
                role="menuitem"
                onClick={() => {
                  const target = contextMenu.entry;
                  setContextMenu(null);
                  setModalError(null);
                  setModalState({ kind: "delete", entry: target });
                }}
                className="flex w-full items-center rounded-lg px-3 py-1.5 text-left text-rose-700 hover:bg-rose-500/12 dark:text-rose-300"
              >
                {t("files.panel.menu_delete")}
              </button>
            </>
          )}
        </div>
      )}

      <FileActionModal
        state={modalState}
        busy={modalBusy}
        error={modalError}
        onClose={() => {
          if (!modalBusy) {
            setModalState(null);
            setModalError(null);
          }
        }}
        onCreateFolder={handleCreateFolder}
        onRename={handleRename}
        onDelete={handleDelete}
        onBulkDelete={handleBulkDelete}
        onConfirmDiscard={(targetPath) => {
          setModalState(null);
          setOpenFile(null);
          setEditorDraft("");
          setEditorError(null);
          setEditorNotice(null);
          if (targetPath !== null) {
            void loadDirectory(targetPath, false);
          }
        }}
      />
    </div>
  );
}
