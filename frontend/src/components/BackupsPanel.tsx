import { useCallback, useEffect, useState } from "react";
import {
  createBackup,
  deleteBackup,
  deleteBackupConfig,
  getBackupDownloadUrl,
  listBackupConfigs,
  listBackups,
} from "../api/backups";
import { useI18n, type TranslateFn } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import type { ActiveOperation, Server } from "../types/server";
import type { Backup, BackupConfig } from "../types/backup";
import { formatBytes } from "../utils/format";
import { BackupConfigModal } from "./BackupConfigModal";
import { HelpLink } from "./HelpLink";
import { RestoreBackupModal } from "./RestoreBackupModal";

interface BackupsPanelProps {
  server: Server;
  serverId: string;
  activeOperation: ActiveOperation;
  onOperationStarted: () => void;
  onOpenDocs?: (path: string) => void;
}

function formatModeLabel(mode: string, t: TranslateFn): string {
  if (mode === "cold") {
    return t("backups.panel.mode_cold");
  }
  if (mode === "live") {
    return t("backups.panel.mode_live");
  }
  return t("backups.panel.mode_offline");
}

function formatTriggerLabel(trigger: string, t: TranslateFn): string {
  if (trigger === "pre_rollback") {
    return t("backups.panel.trigger_pre_rollback");
  }
  if (trigger === "pre_upgrade") {
    return t("backups.panel.trigger_pre_upgrade");
  }
  if (trigger === "scheduled") {
    return t("backups.panel.trigger_scheduled");
  }
  return t("backups.panel.trigger_manual");
}

function formatBackupMetadataLabel(bkp: Backup): string | null {
  const meta = bkp.server_metadata;
  if (!meta) return null;
  if (meta.modpack_platform) {
    return `${meta.modpack_name ?? meta.mc_type} · ${meta.modpack_version_name ?? "Latest"}`;
  }
  const ver =
    meta.mc_version.toUpperCase() === "LATEST" && meta.detected_mc_version
      ? `Latest (${meta.detected_mc_version})`
      : meta.mc_version;
  return `${meta.mc_type} ${ver}`;
}

export function BackupsPanel({
  server,
  serverId,
  activeOperation,
  onOperationStarted,
  onOpenDocs,
}: BackupsPanelProps) {
  const { locale, t, formatDateTime, formatNumber } = useI18n();
  const [configs, setConfigs] = useState<BackupConfig[]>([]);
  const [backups, setBackups] = useState<Backup[]>([]);
  const [freeDiskBytes, setFreeDiskBytes] = useState<number>(0);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [note, setNote] = useState("");
  const [busy, setBusy] = useState(false);

  const [configModalOpen, setConfigModalOpen] = useState(false);
  const [editingConfig, setEditingConfig] = useState<BackupConfig | null>(null);
  const [restoreTarget, setRestoreTarget] = useState<Backup | null>(null);

  const loadAll = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const [cfgList, bkpResp] = await Promise.all([
          listBackupConfigs(serverId),
          listBackups(serverId),
        ]);
        setConfigs(cfgList);
        setBackups(bkpResp.items);
        setFreeDiskBytes(bkpResp.free_disk_bytes);
        setError(null);
      } catch (err) {
        setError(translateApiError(err, t, "backups.panel.err_load"));
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId, t],
  );

  useEffect(() => {
    void loadAll(false);
  }, [loadAll]);

  useEffect(() => {
    const hasRunning = backups.some((b) => b.status === "running");
    const opActive = activeOperation === "backing_up" || activeOperation === "restoring";
    if (!hasRunning && !opActive) {
      return;
    }
    const timer = window.setInterval(() => {
      void loadAll(true);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [backups, activeOperation, loadAll]);

  const locked = activeOperation !== "none" || busy;

  async function handleQuickBackup() {
    setBusy(true);
    setError(null);
    try {
      await createBackup(serverId, { note: note.trim() || null });
      setNote("");
      onOperationStarted();
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.panel.err_start"));
    } finally {
      setBusy(false);
    }
  }

  async function handleRunConfig(configId: string, skipCountdown = false) {
    setBusy(true);
    setError(null);
    try {
      await createBackup(serverId, { config_id: configId, skip_countdown: skipCountdown });
      onOperationStarted();
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.panel.err_run_config"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteConfig(config: BackupConfig) {
    setBusy(true);
    setError(null);
    try {
      await deleteBackupConfig(serverId, config.id);
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.panel.err_delete_config"));
    } finally {
      setBusy(false);
    }
  }

  async function handleDeleteBackup(backup: Backup) {
    setBusy(true);
    setError(null);
    try {
      await deleteBackup(serverId, backup.id);
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.panel.err_delete_backup"));
    } finally {
      setBusy(false);
    }
  }

  if (loading && backups.length === 0 && configs.length === 0) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
        {t("backups.panel.loading")}
      </div>
    );
  }

  return (
    <div className="space-y-5">
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {(activeOperation === "backing_up" || activeOperation === "restoring") && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
          {activeOperation === "backing_up"
            ? t("backups.panel.backing_up_notice")
            : t("backups.panel.restoring_notice")}
        </div>
      )}

      <div className="flex flex-col gap-3 rounded-2xl border border-vp-border bg-vp-surface p-4 sm:flex-row sm:flex-wrap sm:items-center sm:justify-between">
        <div className="flex flex-col gap-2.5 sm:flex-row sm:flex-wrap sm:items-center">
          <input
            type="text"
            autoComplete="off"
            maxLength={200}
            value={note}
            onChange={(e) => setNote(e.target.value)}
            placeholder={t("backups.panel.note_placeholder")}
            className="w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:w-64"
          />
          <button
            type="button"
            disabled={locked}
            onClick={() => void handleQuickBackup()}
            className="rounded-lg bg-vp-accent px-3.5 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
          >
            {t("backups.panel.quick_backup")}
          </button>
        </div>
        <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-vp-muted sm:justify-end">
          <span>
            {t("backups.panel.free_disk", { size: formatBytes(freeDiskBytes, locale) })}
          </span>
          <button
            type="button"
            onClick={() => {
              setEditingConfig(null);
              setConfigModalOpen(true);
            }}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-2 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("backups.panel.new_config")}
          </button>
        </div>
      </div>

      <section className="space-y-3">
        <div className="flex items-center justify-between gap-2">
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-vp-text">
              {t("backups.panel.configs_title")}
            </h2>
            <HelpLink
              to="/docs/backups-and-schedules#backup-profiles"
              label={t("backups.panel.configs_help_label")}
              onNavigate={onOpenDocs}
            />
          </div>
          <span className="text-xs text-vp-muted">{t("backups.panel.configs_subtitle")}</span>
        </div>

        {configs.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-5 text-sm text-vp-muted">
            {t("backups.panel.configs_empty")}
          </div>
        ) : (
          <div className="grid gap-3 md:grid-cols-2">
            {configs.map((cfg) => (
              <div
                key={cfg.id}
                className="flex flex-col justify-between gap-3 rounded-2xl border border-vp-border bg-vp-surface p-4"
              >
                <div>
                  <div className="flex items-center justify-between gap-2">
                    <h3 className="font-medium text-vp-text">{cfg.name}</h3>
                    <span
                      className={`rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        cfg.mode === "cold"
                          ? "bg-amber-500/12 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"
                          : "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200"
                      }`}
                    >
                      {t("backups.panel.mode_badge", { mode: formatModeLabel(cfg.mode, t) })}
                    </span>
                  </div>
                  <p className="mt-1.5 text-xs text-vp-muted">
                    {t("backups.panel.config_summary", {
                      max: formatNumber(cfg.max_backups),
                      excludes: formatNumber(cfg.exclude_paths.length),
                      before: formatNumber(cfg.before_commands.length),
                      after: formatNumber(cfg.after_commands.length),
                    })}
                  </p>
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => void handleRunConfig(cfg.id, false)}
                    className="rounded-lg bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text hover:bg-vp-elevated disabled:opacity-40"
                  >
                    {t("backups.panel.run_now")}
                  </button>
                  {cfg.mode === "cold" && (
                    <button
                      type="button"
                      disabled={locked}
                      onClick={() => void handleRunConfig(cfg.id, true)}
                      className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-800 hover:bg-amber-500/20 disabled:opacity-40 dark:text-amber-200"
                    >
                      {t("backups.panel.run_skip_countdown")}
                    </button>
                  )}
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => {
                      setEditingConfig(cfg);
                      setConfigModalOpen(true);
                    }}
                    className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                  >
                    {t("backups.panel.edit")}
                  </button>
                  <button
                    type="button"
                    disabled={locked}
                    onClick={() => void handleDeleteConfig(cfg)}
                    className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
                  >
                    {t("backups.panel.delete")}
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </section>

      <section className="space-y-3">
        <div className="flex items-center gap-2">
          <h2 className="text-sm font-semibold text-vp-text">
            {t("backups.panel.history_title")}
          </h2>
          <HelpLink
            to="/docs/backups-and-schedules#one-click-rollback"
            label={t("backups.panel.history_help_label")}
            onNavigate={onOpenDocs}
          />
        </div>
        {backups.length === 0 ? (
          <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-6 text-center text-sm text-vp-muted">
            {t("backups.panel.history_empty")}
          </div>
        ) : (
          <>
            <div className="hidden overflow-x-auto rounded-2xl border border-vp-border bg-vp-surface md:block">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-vp-border bg-vp-surface-muted text-xs text-vp-muted">
                  <tr>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_created")}</th>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_profile")}</th>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_mode")}</th>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_status")}</th>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_size")}</th>
                    <th className="px-4 py-3 font-medium">{t("backups.panel.col_note")}</th>
                    <th className="px-4 py-3 text-right font-medium">
                      {t("backups.panel.col_actions")}
                    </th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-vp-border text-vp-text-secondary">
                  {backups.map((bkp) => (
                    <tr key={bkp.id} className="hover:bg-vp-surface-muted/60">
                      <td className="whitespace-nowrap px-4 py-3 text-xs text-vp-text-secondary">
                        {formatDateTime(bkp.created_at)}
                      </td>
                      <td className="px-4 py-3 text-xs">
                        <span className="font-medium text-vp-text">
                          {bkp.config_name ?? formatTriggerLabel(bkp.trigger, t)}
                        </span>
                        {bkp.config_name && (
                          <span className="ml-1.5 text-vp-muted">
                            ({formatTriggerLabel(bkp.trigger, t)})
                          </span>
                        )}
                        {formatBackupMetadataLabel(bkp) && (
                          <div className="mt-0.5 text-[11px] text-vp-muted">
                            {formatBackupMetadataLabel(bkp)}
                          </div>
                        )}
                      </td>
                      <td className="px-4 py-3 text-xs text-vp-text-secondary">
                        {formatModeLabel(bkp.mode, t)}
                      </td>
                      <td className="px-4 py-3 text-xs">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 font-medium ${
                            bkp.status === "completed"
                              ? "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200"
                              : bkp.status === "running"
                                ? "bg-amber-500/12 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"
                                : "bg-rose-500/12 text-rose-700 dark:bg-rose-500/15 dark:text-rose-200"
                          }`}
                        >
                          {bkp.status === "completed"
                            ? t("backups.panel.status_completed")
                            : bkp.status === "running"
                              ? t("backups.panel.status_running")
                              : t("backups.panel.status_failed")}
                        </span>
                        {bkp.error_message && (
                          <div className="mt-1 max-w-xs truncate text-[11px] text-rose-600 dark:text-rose-300">
                            {bkp.error_message}
                          </div>
                        )}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 font-mono text-xs text-vp-text-secondary">
                        {bkp.size_bytes !== null ? formatBytes(bkp.size_bytes, locale) : "—"}
                      </td>
                      <td className="max-w-xs truncate px-4 py-3 text-xs text-vp-muted">
                        {bkp.note ?? "—"}
                      </td>
                      <td className="whitespace-nowrap px-4 py-3 text-right">
                        <div className="inline-flex items-center gap-1.5">
                          {bkp.status === "completed" && (
                            <>
                              <button
                                type="button"
                                disabled={locked}
                                onClick={() => setRestoreTarget(bkp)}
                                className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-800 hover:bg-amber-500/20 disabled:opacity-40 dark:text-amber-200"
                              >
                                {t("backups.panel.restore")}
                              </button>
                              <a
                                href={getBackupDownloadUrl(serverId, bkp.id)}
                                download={bkp.filename}
                                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                              >
                                {t("backups.panel.download")}
                              </a>
                            </>
                          )}
                          {bkp.status !== "running" && (
                            <button
                              type="button"
                              disabled={locked}
                              onClick={() => void handleDeleteBackup(bkp)}
                              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
                            >
                              {t("backups.panel.delete")}
                            </button>
                          )}
                        </div>
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>

            <div className="space-y-3 md:hidden">
              {backups.map((bkp) => (
                <div
                  key={bkp.id}
                  className="space-y-2.5 rounded-2xl border border-vp-border bg-vp-surface p-4"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <p className="text-sm font-medium text-vp-text">
                        {bkp.config_name ?? formatTriggerLabel(bkp.trigger, t)}
                      </p>
                      <p className="text-xs text-vp-muted">
                        {formatDateTime(bkp.created_at)} · {formatModeLabel(bkp.mode, t)} ·{" "}
                        {bkp.size_bytes !== null ? formatBytes(bkp.size_bytes, locale) : "—"}
                      </p>
                      {formatBackupMetadataLabel(bkp) && (
                        <p className="mt-0.5 text-[11px] text-vp-muted">
                          {formatBackupMetadataLabel(bkp)}
                        </p>
                      )}
                    </div>
                    <span
                      className={`inline-flex shrink-0 rounded-full px-2 py-0.5 text-xs font-medium ${
                        bkp.status === "completed"
                          ? "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200"
                          : bkp.status === "running"
                            ? "bg-amber-500/12 text-amber-800 dark:bg-amber-500/15 dark:text-amber-200"
                            : "bg-rose-500/12 text-rose-700 dark:bg-rose-500/15 dark:text-rose-200"
                      }`}
                    >
                      {bkp.status === "completed"
                        ? t("backups.panel.status_completed")
                        : bkp.status === "running"
                          ? t("backups.panel.status_running")
                          : t("backups.panel.status_failed")}
                    </span>
                  </div>
                  {bkp.note && <p className="text-xs text-vp-text-secondary">{bkp.note}</p>}
                  {bkp.error_message && (
                    <p className="text-xs text-rose-600 dark:text-rose-300">{bkp.error_message}</p>
                  )}
                  <div className="flex flex-wrap gap-2 pt-1">
                    {bkp.status === "completed" && (
                      <>
                        <button
                          type="button"
                          disabled={locked}
                          onClick={() => setRestoreTarget(bkp)}
                          className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-800 disabled:opacity-40 dark:text-amber-200"
                        >
                          {t("backups.panel.restore")}
                        </button>
                        <a
                          href={getBackupDownloadUrl(serverId, bkp.id)}
                          download={bkp.filename}
                          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary"
                        >
                          {t("backups.panel.download")}
                        </a>
                      </>
                    )}
                    {bkp.status !== "running" && (
                      <button
                        type="button"
                        disabled={locked}
                        onClick={() => void handleDeleteBackup(bkp)}
                        className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 disabled:opacity-40 dark:text-rose-200"
                      >
                        {t("backups.panel.delete")}
                      </button>
                    )}
                  </div>
                </div>
              ))}
            </div>
          </>
        )}
      </section>

      <BackupConfigModal
        open={configModalOpen}
        serverId={serverId}
        config={editingConfig}
        onClose={() => setConfigModalOpen(false)}
        onSaved={() => void loadAll(true)}
      />

      <RestoreBackupModal
        open={restoreTarget !== null}
        server={server}
        serverId={serverId}
        backup={restoreTarget}
        onClose={() => setRestoreTarget(null)}
        onRestored={() => {
          onOperationStarted();
          void loadAll(true);
        }}
      />
    </div>
  );
}
