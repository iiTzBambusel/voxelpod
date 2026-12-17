import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { createBackupConfig, updateBackupConfig } from "../api/backups";
import { ApiError } from "../api/client";
import type { BackupConfig, BackupMode } from "../types/backup";
import { BackupExcludeTree } from "./BackupExcludeTree";

interface BackupConfigModalProps {
  open: boolean;
  serverId: string;
  config: BackupConfig | null;
  onClose: () => void;
  onSaved: () => void;
}

function splitLines(text: string): string[] {
  return text
    .split(/\r?\n/)
    .map((line) => line.trim())
    .filter((line) => line.length > 0);
}

export function BackupConfigModal({
  open,
  serverId,
  config,
  onClose,
  onSaved,
}: BackupConfigModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const nameId = useId();
  const maxBackupsId = useId();
  const beforeId = useId();
  const afterId = useId();

  const [name, setName] = useState("");
  const [mode, setMode] = useState<BackupMode>("live");
  const [maxBackups, setMaxBackups] = useState("10");
  const [excludePaths, setExcludePaths] = useState<string[]>([]);
  const [beforeText, setBeforeText] = useState("");
  const [afterText, setAfterText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      if (config) {
        setName(config.name);
        setMode(config.mode);
        setMaxBackups(String(config.max_backups));
        setExcludePaths(config.exclude_paths);
        setBeforeText(config.before_commands.join("\n"));
        setAfterText(config.after_commands.join("\n"));
      } else {
        setName("");
        setMode("live");
        setMaxBackups("10");
        setExcludePaths([]);
        setBeforeText("");
        setAfterText("");
      }
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, config]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();

    const errors: Record<string, string> = {};
    if (!name.trim()) {
      errors.name = "Please enter a profile name.";
    }
    const parsedMax = Number.parseInt(maxBackups, 10);
    if (!Number.isFinite(parsedMax) || parsedMax < 1 || parsedMax > 100) {
      errors.maxBackups = "Keep last backups must be between 1 and 100.";
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    setError(null);
    const payload = {
      name: name.trim(),
      mode,
      max_backups: parsedMax,
      exclude_paths: excludePaths,
      before_commands: splitLines(beforeText),
      after_commands: splitLines(afterText),
    };

    try {
      if (config) {
        await updateBackupConfig(serverId, config.id, payload);
      } else {
        await createBackupConfig(serverId, payload);
      }
      onSaved();
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to save backup configuration.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-vp-border bg-vp-surface p-4 text-vp-text shadow-2xl sm:w-[90vw] sm:max-w-5xl sm:p-6"
    >
      <div className="flex items-center justify-between gap-4 border-b border-vp-border pb-4">
        <div>
          <h1 id={titleId} className="text-lg font-semibold text-vp-text">
            {config ? "Edit Backup Configuration" : "New Backup Configuration"}
          </h1>
          <p className="mt-1 text-sm text-vp-muted">
            Define a reusable backup profile with its own retention, exclusions, and RCON hooks.
          </p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg px-2.5 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          Close
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <form noValidate onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
        <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor={nameId} className="block text-xs font-medium text-vp-text-secondary">
              Profile Name
            </label>
            <input
              id={nameId}
              type="text"
              autoFocus
              maxLength={100}
              value={name}
              onChange={(e) => {
                setName(e.target.value);
                setFieldErrors((prev) => ({ ...prev, name: "" }));
              }}
              placeholder="e.g. Nightly Cold Backup"
              aria-invalid={Boolean(fieldErrors.name)}
              className={`mt-1 w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:outline-none ${
                fieldErrors.name
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-vp-border-strong focus:border-vp-accent"
              }`}
            />
            {fieldErrors.name && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{fieldErrors.name}</p>
            )}
          </div>
          <div>
            <label htmlFor={maxBackupsId} className="block text-xs font-medium text-vp-text-secondary">
              Keep Last Backups (Retention)
            </label>
            <input
              id={maxBackupsId}
              type="number"
              min={1}
              max={100}
              value={maxBackups}
              onChange={(e) => {
                setMaxBackups(e.target.value);
                setFieldErrors((prev) => ({ ...prev, maxBackups: "" }));
              }}
              aria-invalid={Boolean(fieldErrors.maxBackups)}
              className={`mt-1 w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                fieldErrors.maxBackups
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-vp-border-strong focus:border-vp-accent"
              }`}
            />
            {fieldErrors.maxBackups && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.maxBackups}
              </p>
            )}
          </div>
        </div>

        <fieldset className="space-y-2">
          <legend className="text-xs font-medium text-vp-text-secondary">Backup Mode</legend>
          <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2">
            <label
              className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-sm ${
                mode === "live"
                  ? "border-vp-accent bg-vp-accent-soft text-vp-text"
                  : "border-vp-border bg-vp-surface-muted text-vp-text-secondary"
              }`}
            >
              <input
                type="radio"
                name="backup_mode"
                value="live"
                checked={mode === "live"}
                onChange={() => setMode("live")}
                className="mt-0.5 accent-vp-accent"
              />
              <span>
                <strong className="block font-medium">Live Backup</strong>
                <span className="mt-0.5 block text-xs text-vp-muted">
                  Saves online via RCON (<span className="font-mono">save-off</span> /{" "}
                  <span className="font-mono">save-all flush</span>) without stopping players.
                </span>
              </span>
            </label>

            <label
              className={`flex cursor-pointer items-start gap-2.5 rounded-xl border p-3 text-sm ${
                mode === "cold"
                  ? "border-vp-accent bg-vp-accent-soft text-vp-text"
                  : "border-vp-border bg-vp-surface-muted text-vp-text-secondary"
              }`}
            >
              <input
                type="radio"
                name="backup_mode"
                value="cold"
                checked={mode === "cold"}
                onChange={() => setMode("cold")}
                className="mt-0.5 accent-vp-accent"
              />
              <span>
                <strong className="block font-medium">Cold Backup</strong>
                <span className="mt-0.5 block text-xs text-vp-muted">
                  Cleanly stops the server, archives the world, and restarts automatically.
                </span>
              </span>
            </label>
          </div>

          {mode === "cold" && (
            <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
              <strong className="font-semibold text-amber-900 dark:text-amber-100">
                Built-in Player Countdown Included:
              </strong>{" "}
              When the server is running, VoxelPod automatically sends red in-game chat warnings
              at 5 minutes, 60s, 30s, 15s, 10s, and 5–1s before stopping. You do not need to add
              countdown warnings to <em>Before Commands</em>.
            </div>
          )}
        </fieldset>

        <BackupExcludeTree
          serverId={serverId}
          selectedPaths={excludePaths}
          onChange={setExcludePaths}
        />

        <div className="space-y-4">
          <div>
            <label htmlFor={beforeId} className="block text-xs font-medium text-vp-text-secondary">
              Before Commands (optional, one RCON command per line)
            </label>
            <textarea
              id={beforeId}
              rows={3}
              value={beforeText}
              onChange={(e) => setBeforeText(e.target.value)}
              placeholder="say Starting backup..."
              className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
            />
          </div>
          <div>
            <label htmlFor={afterId} className="block text-xs font-medium text-vp-text-secondary">
              After Commands (optional, one RCON command per line)
            </label>
            <textarea
              id={afterId}
              rows={3}
              value={afterText}
              onChange={(e) => setAfterText(e.target.value)}
              placeholder="say Backup complete!"
              className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
            />
          </div>
        </div>

        <div className="flex flex-col-reverse gap-2 border-t border-vp-border pt-4 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-elevated px-4 py-2 text-sm font-medium text-vp-text hover:bg-vp-surface-muted"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {submitting ? "Saving..." : config ? "Save Changes" : "Create Profile"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
