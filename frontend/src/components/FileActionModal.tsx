import { type FormEvent, useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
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
  const { t, formatNumber } = useI18n();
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
      return t("files.modal.err_name_required");
    }
    if (trimmed === "." || trimmed === "..") {
      return t("files.modal.err_name_dots");
    }
    if (trimmed.includes("\0") || /[/\\:]/.test(trimmed)) {
      return t("files.modal.err_name_chars");
    }
    if (trimmed.startsWith(".voxelpod-")) {
      return t("files.modal.err_name_reserved");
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
  let submitLabel = t("files.modal.confirm");
  let danger = false;

  if (state.kind === "mkdir") {
    title = t("files.modal.title_mkdir");
    submitLabel = t("files.modal.submit_mkdir");
  } else if (state.kind === "rename") {
    title = state.entry.is_dir
      ? t("files.modal.title_rename_dir")
      : t("files.modal.title_rename_file");
    submitLabel = t("files.modal.submit_rename");
  } else if (state.kind === "delete") {
    title = state.entry.is_dir
      ? t("files.modal.title_delete_dir")
      : t("files.modal.title_delete_file");
    submitLabel = t("files.modal.submit_delete");
    danger = true;
  } else if (state.kind === "bulk-delete") {
    const count = formatNumber(state.entries.length);
    title = t(
      state.entries.length === 1
        ? "files.modal.title_bulk_delete_one"
        : "files.modal.title_bulk_delete_other",
      { count },
    );
    submitLabel = t(
      state.entries.length === 1
        ? "files.modal.submit_bulk_delete_one"
        : "files.modal.submit_bulk_delete_other",
      { count },
    );
    danger = true;
  } else {
    title = t("files.modal.title_discard");
    submitLabel = t("files.modal.submit_discard");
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
      <form noValidate autoComplete="off" onSubmit={(e) => void handleSubmit(e)} className="flex min-h-0 flex-1 flex-col">
        <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
          <h2 className="text-base font-semibold text-vp-text">{title}</h2>
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            aria-label={t("files.modal.close_aria")}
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
              {renderRichText(t("files.modal.world_warning"), {
                label: (children) => <span className="font-semibold">{children}</span>,
              })}
            </div>
          )}

          {(state.kind === "mkdir" || state.kind === "rename") && (
            <div className="space-y-1.5">
              <label htmlFor="file-action-name" className="block text-sm font-medium text-vp-text-secondary">
                {state.kind === "mkdir"
                  ? t("files.modal.folder_name_label")
                  : t("files.modal.new_name_label")}
              </label>
              <input
                id="file-action-name"
                type="text"
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                autoFocus
                value={nameInput}
                onChange={(e) => setNameInput(e.target.value)}
                placeholder={
                  state.kind === "mkdir"
                    ? t("files.modal.folder_name_placeholder")
                    : state.entry.name
                }
                className="w-full rounded-xl border border-vp-border-strong bg-vp-bg px-3.5 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none"
              />
            </div>
          )}

          {state.kind === "delete" && (
            <p className="text-sm text-vp-text-secondary">
              {renderRichText(
                t(
                  state.entry.is_dir
                    ? "files.modal.delete_confirm_dir"
                    : "files.modal.delete_confirm_file",
                  { path: state.entry.path },
                ),
                {
                  target: (children) => (
                    <span className="font-mono font-semibold text-vp-text">{children}</span>
                  ),
                },
              )}
            </p>
          )}

          {state.kind === "bulk-delete" && (
            <div className="space-y-3">
              <p className="text-sm text-vp-text-secondary">
                {t(
                  state.entries.length === 1
                    ? "files.modal.bulk_delete_one"
                    : "files.modal.bulk_delete_other",
                  { count: formatNumber(state.entries.length) },
                )}
              </p>
              {state.skippedProtectedCount > 0 && (
                <p className="rounded-lg border border-vp-border bg-vp-surface-muted px-3 py-2 text-xs text-vp-muted">
                  {renderRichText(t("files.modal.bulk_protected_note"), {
                    prop: (children) => <span className="font-mono">{children}</span>,
                  })}
                </p>
              )}
              <ul className="max-h-48 space-y-1 overflow-y-auto rounded-xl border border-vp-border bg-vp-bg p-3 font-mono text-xs text-vp-text-secondary">
                {state.entries.map((item) => (
                  <li key={item.path} className="truncate">
                    {item.is_dir ? t("files.modal.dir_prefix") : ""}
                    {item.path}
                  </li>
                ))}
              </ul>
            </div>
          )}

          {state.kind === "discard-changes" && (
            <p className="text-sm text-vp-text-secondary">{t("files.modal.discard_prompt")}</p>
          )}
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
          <button
            type="button"
            disabled={busy}
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            {t("files.modal.cancel")}
          </button>
          <button
            type="submit"
            disabled={busy}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-40 ${
              danger ? "bg-rose-600 hover:bg-rose-500" : "bg-vp-accent hover:bg-vp-accent-hover"
            }`}
          >
            {busy ? t("files.modal.working") : submitLabel}
          </button>
        </div>
      </form>
    </dialog>
  );
}
