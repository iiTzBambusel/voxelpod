import { type FormEvent, useEffect, useRef, useState } from "react";
import type { FileEntry } from "../types/files";

export type FileActionModalState =
  | { kind: "mkdir" }
  | { kind: "rename"; entry: FileEntry }
  | { kind: "delete"; entry: FileEntry }
  | { kind: "bulk-delete"; entries: FileEntry[]; skippedProtectedCount: number }
  | { kind: "discard-changes"; targetPath: string | null };

interface FileActionModalProps {
  state: FileActionModalState | null;
  busy: boolean;
  error: string | null;
  onClose: () => void;
  onCreateFolder: (name: string) => Promise<void>;
  onRename: (entry: FileEntry, newName: string) => Promise<void>;
  onDelete: (entry: FileEntry) => Promise<void>;
  onBulkDelete: (entries: FileEntry[]) => Promise<void>;
  onConfirmDiscard: (targetPath: string | null) => void;
}

export function FileActionModal({
  state,
  busy,
  error,
  onClose,
  onCreateFolder,
  onRename,
  onDelete,
  onBulkDelete,
  onConfirmDiscard,
}: FileActionModalProps) {
  const dialogRef = useRef<HTMLDialogElement | null>(null);
  const [nameInput, setNameInput] = useState("");
  const [localError, setLocalError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (state) {
      if (state.kind === "mkdir") {
        setNameInput("");
      } else if (state.kind === "rename") {
        setNameInput(state.entry.name);
      }
      setLocalError(null);
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [state]);

  if (!state) {
    return (
      <dialog
        ref={dialogRef}
        className="m-auto w-full max-w-[95vw] rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl max-h-[90vh]"
      />
    );
  }

  function validateName(raw: string): string | null {
    const trimmed = raw.trim();
    if (!trimmed) {
      return "Please enter a name.";
    }
    if (trimmed === "." || trimmed === "..") {
      return "Name cannot be '.' or '..'.";
    }
    if (trimmed.includes("\0") || /[/\\:]/.test(trimmed)) {
      return "Name cannot contain '/', '\\', ':', or null characters.";
    }
    if (trimmed.startsWith(".voxelpod-")) {
      return "Names starting with '.voxelpod-' are reserved.";
    }
    return null;
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    if (!state) return;

    if (state.kind === "mkdir") {
      const validation = validateName(nameInput);
      if (validation) {
        setLocalError(validation);
        return;
      }
      setLocalError(null);
      await onCreateFolder(nameInput.trim());
      return;
    }

    if (state.kind === "rename") {
      const validation = validateName(nameInput);
      if (validation) {
        setLocalError(validation);
        return;
      }
      setLocalError(null);
      await onRename(state.entry, nameInput.trim());
      return;
    }

    if (state.kind === "delete") {
      await onDelete(state.entry);
      return;
    }

    if (state.kind === "bulk-delete") {
      await onBulkDelete(state.entries);
      return;
    }

    onConfirmDiscard(state.targetPath);
  }

  const displayError = localError ?? error;
  const hasWorldWarning =
    (state.kind === "delete" && state.entry.is_world_path) ||
    (state.kind === "rename" && state.entry.is_world_path) ||
    (state.kind === "bulk-delete" && state.entries.some((item) => item.is_world_path));

  let title = "";
  let submitLabel = "Confirm";
  let danger = false;

  if (state.kind === "mkdir") {
    title = "Create Folder";
    submitLabel = "Create Folder";
  } else if (state.kind === "rename") {
    title = `Rename ${state.entry.is_dir ? "Folder" : "File"}`;
    submitLabel = "Rename";
  } else if (state.kind === "delete") {
    title = `Delete ${state.entry.is_dir ? "Folder" : "File"}`;
    submitLabel = "Delete Permanently";
    danger = true;
  } else if (state.kind === "bulk-delete") {
    title = `Delete ${state.entries.length} Selected Item${state.entries.length === 1 ? "" : "s"}`;
    submitLabel = `Delete ${state.entries.length} Item${state.entries.length === 1 ? "" : "s"}`;
    danger = true;
  } else {
    title = "Unsaved Changes";
    submitLabel = "Discard Changes";
    danger = true;
  }

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !busy) {
          onClose();
        }
      }}
      className="m-auto w-full max-w-[95vw] rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl max-h-[90vh]"
    >
      <form noValidate onSubmit={(e) => void handleSubmit(e)} className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
          <h2 className="text-base font-semibold text-vp-text">{title}</h2>
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            aria-label="Close dialog"
            className="rounded-lg px-2 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
          >
            &times;
          </button>
        </div>

        <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4">
          {displayError && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/35 bg-rose-500/12 px-3.5 py-2.5 text-sm text-rose-700 dark:text-rose-200"
            >
              {displayError}
            </div>
          )}

          {hasWorldWarning && (
            <div
              role="alert"
              className="rounded-xl border border-amber-500/40 bg-amber-500/12 px-3.5 py-2.5 text-sm text-amber-800 dark:text-amber-200"
            >
              <span className="font-semibold">World data warning:</span> This action affects active
              world files. Create a backup first if you might need to roll back later.
            </div>
          )}

          {(state.kind === "mkdir" || state.kind === "rename") && (
            <div className="space-y-1.5">
              <label htmlFor="file-action-name" className="block text-sm font-medium text-vp-text-secondary">
                {state.kind === "mkdir" ? "Folder Name" : "New Name"}
              </label>
              <input
                id="file-action-name"
                type="text"
                autoFocus
                value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                placeholder={state.kind === "mkdir" ? "e.g. datapacks" : state.entry.name}
                className="w-full rounded-xl border border-vp-border-strong bg-vp-bg px-3.5 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none"
              />
            </div>
          )}

          {state.kind === "delete" && (
            <p className="text-sm text-vp-text-secondary">
              Are you sure you want to permanently delete{" "}
              <span className="font-mono font-semibold text-vp-text">{state.entry.path}</span>
              {state.entry.is_dir ? " and everything inside it" : ""}? This cannot be undone.
            </p>
          )}

          {state.kind === "bulk-delete" && (
            <div className="space-y-3">
              <p className="text-sm text-vp-text-secondary">
                The following {state.entries.length} item{state.entries.length === 1 ? "" : "s"} will
                be permanently deleted:
              </p>
              {state.skippedProtectedCount > 0 && (
                <p className="rounded-lg border border-vp-border bg-vp-surface-muted px-3 py-2 text-xs text-vp-muted">
                  Protected items (such as <span className="font-mono">server.properties</span>) were
                  automatically excluded from deletion.
                </p>
              )}
              <ul className="max-h-48 space-y-1 overflow-y-auto rounded-xl border border-vp-border bg-vp-bg p-3 font-mono text-xs text-vp-text-secondary">
                {state.entries.map((item) => (
                  <li key={item.path} className="truncate">
                    {item.is_dir ? "[dir] " : ""}
                    {item.path}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {state.kind === "discard-changes" && (
            <p className="text-sm text-vp-text-secondary">
              You have unsaved edits in the file editor. Do you want to discard them and return to the
              folder view?
            </p>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={busy}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-40 ${
              danger ? "bg-rose-600 hover:bg-rose-500" : "bg-vp-accent hover:bg-vp-accent-hover"
            }`}
          >
            {busy ? "Working..." : submitLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}
