import { useEffect, useId, useRef, useState } from "react";
import { deleteServer } from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { Server } from "../types/server";

interface DeleteServerModalProps {
  open: boolean;
  server: Server;
  onClose: () => void;
  onDeleted: () => void;
}

export function DeleteServerModal({
  open,
  server,
  onClose,
  onDeleted,
}: DeleteServerModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const checkboxId = useId();

  const [deleteData, setDeleteData] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setDeleteData(false);
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  async function handleDelete() {
    setSubmitting(true);
    setError(null);
    try {
      await deleteServer(server.id, deleteData);
      onDeleted();
      onClose();
    } catch (err) {
      setError(translateApiError(err, t, "server.delete_modal.err_failed"));
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-vp-border bg-vp-surface p-4 text-vp-text shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl sm:p-6"
    >
      <h1 id={titleId} className="text-lg font-semibold text-vp-text">
        {t("server.delete_modal.title", { name: server.name })}
      </h1>
      <p className="mt-2 text-sm text-vp-text-secondary">
        {renderRichText(t("server.delete_modal.description", { id: server.id }), {
          code: (content) => <span className="font-mono text-xs text-vp-muted">{content}</span>,
        })}
      </p>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="mt-5 rounded-xl border-2 border-rose-500/70 bg-rose-500/10 p-4 dark:bg-rose-950/50">
        <div className="flex items-center gap-2 text-xs font-bold uppercase tracking-wider text-rose-700 dark:text-rose-300">
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            fill="currentColor"
            className="h-4 w-4 shrink-0 text-rose-600 dark:text-rose-400"
          >
            <path
              fillRule="evenodd"
              d="M8.485 2.495c.673-1.167 2.357-1.167 3.03 0l6.28 10.875c.673 1.167-.17 2.625-1.516 2.625H3.72c-1.347 0-2.189-1.458-1.515-2.625L8.485 2.495zM10 5a.75.75 0 01.75.75v3.5a.75.75 0 01-1.5 0v-3.5A.75.75 0 0110 5zm0 9a1 1 0 100-2 1 1 0 000 2z"
              clipRule="evenodd"
            />
          </svg>
          {t("server.delete_modal.danger_title")}
        </div>

        <label
          htmlFor={checkboxId}
          className="mt-2.5 flex cursor-pointer items-start gap-3 text-sm text-rose-900 dark:text-rose-100"
        >
          <input
            id={checkboxId}
            type="checkbox"
            checked={deleteData}
            onChange={(e) => setDeleteData(e.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded accent-rose-600"
          />
          <span>
            <strong className="font-semibold text-rose-950 dark:text-white">
              {t("server.delete_modal.delete_data_title")}
            </strong>
            <span className="mt-1 block text-xs text-rose-800 dark:text-rose-200/90">
              {renderRichText(t("server.delete_modal.delete_data_hint", { id: server.id }), {
                code: (content) => <span className="font-mono">{content}</span>,
              })}
            </span>
          </span>
        </label>
      </div>

      <div className="mt-6 flex justify-end gap-2.5">
        <button
          type="button"
          autoFocus
          onClick={onClose}
          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
        >
          {t("common.actions.cancel")}
        </button>
        <button
          type="button"
          disabled={submitting}
          onClick={() => void handleDelete()}
          className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
        >
          {submitting
            ? t("server.delete_modal.deleting")
            : deleteData
              ? t("server.delete_modal.confirm_with_data")
              : t("server.delete_modal.confirm_keep_data")}
        </button>
      </div>
    </dialog>
  );
}
