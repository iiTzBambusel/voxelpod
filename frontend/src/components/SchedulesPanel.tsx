import { useCallback, useEffect, useState } from "react";
import { listBackupConfigs } from "../api/backups";
import { deleteSchedule, listSchedules, updateSchedule } from "../api/schedules";
import { useI18n, type TranslateFn } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import type { BackupConfig, ServerSchedule } from "../types/backup";
import { HelpLink } from "./HelpLink";
import { ScheduleModal } from "./ScheduleModal";

interface SchedulesPanelProps {
  serverId: string;
  onOpenDocs?: (path: string) => void;
}

function formatAction(schedule: ServerSchedule, t: TranslateFn): string {
  switch (schedule.action) {
    case "start_server":
      return t("backups.schedules.action_start");
    case "restart_server":
      return t("backups.schedules.action_restart");
    case "shutdown_server":
      return t("backups.schedules.action_shutdown");
    case "backup_server":
      return schedule.backup_config_name
        ? t("backups.schedules.action_backup_named", { name: schedule.backup_config_name })
        : t("backups.schedules.action_backup");
    case "custom_command":
      return schedule.custom_command
        ? t("backups.schedules.action_command_value", { command: schedule.custom_command })
        : t("backups.schedules.action_command");
  }
}

function formatTiming(schedule: ServerSchedule, t: TranslateFn): string {
  if (schedule.schedule_type === "interval") {
    const unitKey = `backups.schedules.unit_${schedule.interval_unit ?? "hours"}`;
    return t("backups.schedules.timing_interval", {
      value: schedule.interval_value ?? 1,
      unit: t(unitKey),
    });
  }
  if (schedule.schedule_type === "every_x_days") {
    const count = schedule.interval_value ?? 1;
    return t(
      count === 1
        ? "backups.schedules.timing_every_days_one"
        : "backups.schedules.timing_every_days_other",
      {
        count,
        time: schedule.time_of_day ?? "00:00",
      },
    );
  }
  if (schedule.schedule_type === "weekly") {
    const days =
      schedule.days_of_week && schedule.days_of_week.length > 0
        ? schedule.days_of_week
        : [schedule.day_of_week ?? 0];
    const labels = days.map((d) => t(`backups.schedules.weekdays.${d}`)).join(", ");
    return t("backups.schedules.timing_weekly", {
      days: labels,
      time: schedule.time_of_day ?? "00:00",
    });
  }
  return t("backups.schedules.timing_daily", {
    time: schedule.time_of_day ?? "00:00",
  });
}

export function SchedulesPanel({ serverId, onOpenDocs }: SchedulesPanelProps) {
  const { t, formatDateTime } = useI18n();
  const [schedules, setSchedules] = useState<ServerSchedule[]>([]);
  const [backupConfigs, setBackupConfigs] = useState<BackupConfig[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busyId, setBusyId] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editingSchedule, setEditingSchedule] = useState<ServerSchedule | null>(null);

  const loadAll = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const [schList, cfgList] = await Promise.all([
          listSchedules(serverId),
          listBackupConfigs(serverId),
        ]);
        setSchedules(schList);
        setBackupConfigs(cfgList);
        setError(null);
      } catch (err) {
        setError(translateApiError(err, t, "backups.schedules.err_load"));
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

  async function handleToggle(schedule: ServerSchedule) {
    setBusyId(schedule.id);
    setError(null);
    try {
      await updateSchedule(serverId, schedule.id, { enabled: !schedule.enabled });
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.schedules.err_update"));
    } finally {
      setBusyId(null);
    }
  }

  async function handleDelete(schedule: ServerSchedule) {
    setBusyId(schedule.id);
    setError(null);
    try {
      await deleteSchedule(serverId, schedule.id);
      await loadAll(true);
    } catch (err) {
      setError(translateApiError(err, t, "backups.schedules.err_delete"));
    } finally {
      setBusyId(null);
    }
  }

  if (loading && schedules.length === 0) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
        {t("backups.schedules.loading")}
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-vp-border bg-vp-surface p-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-vp-text">
              {t("backups.schedules.title")}
            </h2>
            <HelpLink
              to="/docs/backups-and-schedules#schedules"
              label={t("backups.schedules.help_label")}
              onNavigate={onOpenDocs}
            />
          </div>
          <p className="text-xs text-vp-muted">{t("backups.schedules.subtitle")}</p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditingSchedule(null);
            setModalOpen(true);
          }}
          className="rounded-lg bg-vp-accent px-3.5 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover"
        >
          {t("backups.schedules.new_btn")}
        </button>
      </div>

      {schedules.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-6 text-center text-sm text-vp-muted">
          {t("backups.schedules.empty")}
        </div>
      ) : (
        <div className="space-y-3">
          {schedules.map((sch) => (
            <div
              key={sch.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-vp-border bg-vp-surface p-4"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-medium text-vp-text">{sch.name}</h3>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      sch.enabled
                        ? "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-200"
                        : "bg-vp-surface-muted text-vp-muted"
                    }`}
                  >
                    {sch.enabled
                      ? t("backups.schedules.enabled")
                      : t("backups.schedules.disabled")}
                  </span>
                  {sch.delete_after_execution && (
                    <span className="rounded-full bg-vp-accent-soft px-2 py-0.5 text-xs font-medium text-vp-accent">
                      {t("backups.schedules.one_time")}
                    </span>
                  )}
                </div>
                <p className="text-xs text-vp-text-secondary">
                  {formatAction(sch, t)} · {formatTiming(sch, t)}
                </p>
                <p className="text-xs text-vp-muted">
                  {t("backups.schedules.next_run", {
                    date: sch.next_run_at
                      ? formatDateTime(sch.next_run_at)
                      : t("backups.schedules.not_scheduled"),
                  })}
                  {sch.last_status
                    ? t("backups.schedules.last_status", { status: sch.last_status })
                    : ""}
                  {sch.last_error ? ` (${sch.last_error})` : ""}
                </p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => void handleToggle(sch)}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {sch.enabled ? t("backups.schedules.disable") : t("backups.schedules.enable")}
                </button>
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => {
                    setEditingSchedule(sch);
                    setModalOpen(true);
                  }}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {t("backups.schedules.edit")}
                </button>
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => void handleDelete(sch)}
                  className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
                >
                  {t("backups.schedules.delete")}
                </button>
              </div>
            </div>
          ))}
        </div>
      )}

      <ScheduleModal
        open={modalOpen}
        serverId={serverId}
        schedule={editingSchedule}
        backupConfigs={backupConfigs}
        onClose={() => setModalOpen(false)}
        onSaved={() => void loadAll(true)}
      />
    </div>
  );
}
