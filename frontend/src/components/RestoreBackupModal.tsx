import { useEffect, useId, useRef, useState } from "react";
import { restoreBackup } from "../api/backups";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import type { Backup } from "../types/backup";
import type { Server } from "../types/server";
import { formatServerType } from "../utils/format";

interface RestoreBackupModalProps {
  open: boolean;
  server: Server;
  serverId: string;
  backup: Backup | null;
  onClose: () => void;
  onRestored: () => void;
}

export function RestoreBackupModal({
  open,
  server,
  serverId,
  backup,
  onClose,
  onRestored,
}: RestoreBackupModalProps) {
  const { t, formatDateTime } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const preBackupId = useId();
  const restartId = useId();

  const [createPreBackup, setCreatePreBackup] = useState(true);
  const [restartAfter, setRestartAfter] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setCreatePreBackup(true);
      setRestartAfter(true);
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  async function handleRestore() {
    if (!backup) {
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      await restoreBackup(serverId, backup.id, {
        create_pre_rollback_backup: createPreBackup,
        restart_after_restore: restartAfter,
      });
      onRestored();
      onClose();
    } catch (err) {
      setError(translateApiError(err, t, "backups.restore_modal.err_start"));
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
        {t("backups.restore_modal.title")}
      </h1>
      <p className="mt-2 text-sm text-vp-text-secondary">
        {t("backups.restore_modal.description")}
      </p>

      {backup && (
        <div className="mt-3 rounded-xl border border-vp-border bg-vp-surface-muted p-3 text-xs text-vp-text-secondary">
          <div className="font-mono text-vp-text">{backup.filename}</div>
          <div className="mt-1 text-vp-muted">
            {t("backups.restore_modal.created", { date: formatDateTime(backup.created_at) })}
            {backup.note ? ` · ${backup.note}` : ""}
          </div>
        </div>
      )}

      {backup?.server_metadata &&
        (backup.server_metadata.mc_type !== server.mc_type ||
          backup.server_metadata.mc_version !== server.mc_version ||
          backup.server_metadata.image !== server.image ||
          backup.server_metadata.modpack_version_id !== server.modpack_version_id) && (
          <div className="mt-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-900 dark:text-amber-100">
            <p className="font-semibold">{t("backups.restore_modal.recreate_title")}</p>
            <p className="mt-1">
              {server.modpack_platform
                ? t("backups.restore_modal.recreate_modpack", {
                    from: server.modpack_version_name ?? server.modpack_version_id ?? "Latest",
                    to:
                      backup.server_metadata.modpack_version_name ??
                      backup.server_metadata.modpack_version_id ??
                      "Latest",
                  })
                : `${formatServerType(server.mc_type)} ${server.mc_version} → ${formatServerType(backup.server_metadata.mc_type)} ${backup.server_metadata.mc_version}`}
            </p>
            <p className="mt-1 text-[11px] opacity-90">
              {t("backups.restore_modal.recreate_note")}
            </p>
          </div>
        )}

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="mt-4 space-y-3">
        <label
          htmlFor={preBackupId}
          className="flex cursor-pointer items-start gap-3 rounded-xl border border-vp-border bg-vp-surface-muted p-3 text-sm text-vp-text-secondary"
        >
          <input
            id={preBackupId}
            type="checkbox"
            checked={createPreBackup}
            onChange={(e) => setCreatePreBackup(e.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded accent-vp-accent"
          />
          <span>
            <strong className="font-medium text-vp-text">
              {t("backups.restore_modal.pre_backup_title")}
            </strong>
            <span className="mt-0.5 block text-xs text-vp-muted">
              {t("backups.restore_modal.pre_backup_desc")}
            </span>
          </span>
        </label>

        <label
          htmlFor={restartId}
          className="flex cursor-pointer items-start gap-3 rounded-xl border border-vp-border bg-vp-surface-muted p-3 text-sm text-vp-text-secondary"
        >
          <input
            id={restartId}
            type="checkbox"
            checked={restartAfter}
            onChange={(e) => setRestartAfter(e.target.checked)}
            className="mt-0.5 h-4 w-4 shrink-0 rounded accent-vp-accent"
          />
          <span>
            <strong className="font-medium text-vp-text">
              {t("backups.restore_modal.restart_title")}
            </strong>
            <span className="mt-0.5 block text-xs text-vp-muted">
              {t("backups.restore_modal.restart_desc")}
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
          {t("backups.restore_modal.cancel")}
        </button>
        <button
          type="button"
          disabled={submitting || !backup}
          onClick={() => void handleRestore()}
          className="rounded-lg bg-amber-600 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
        >
          {submitting
            ? t("backups.restore_modal.submitting")
            : t("backups.restore_modal.submit")}
        </button>
      </div>
    </dialog>
  );
}
