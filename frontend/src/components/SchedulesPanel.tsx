import { useCallback, useEffect, useState } from "react";
import { listBackupConfigs } from "../api/backups";
import { ApiError } from "../api/client";
import { deleteSchedule, listSchedules, updateSchedule } from "../api/schedules";
import type { BackupConfig, ServerSchedule } from "../types/backup";
import { ScheduleModal } from "./ScheduleModal";

interface SchedulesPanelProps {
  serverId: string;
}

const WEEKDAY_NAMES = ["Mon", "Tue", "Wed", "Thu", "Fri", "Sat", "Sun"];

function formatAction(schedule: ServerSchedule): string {
  switch (schedule.action) {
    case "start_server":
      return "Start Server";
    case "restart_server":
      return "Restart Server";
    case "shutdown_server":
      return "Shutdown Server";
    case "backup_server":
      return schedule.backup_config_name
        ? `Backup (${schedule.backup_config_name})`
        : "Backup Server";
    case "custom_command":
      return schedule.custom_command ? `Command: ${schedule.custom_command}` : "Custom Command";
  }
}

function formatTiming(schedule: ServerSchedule): string {
  if (schedule.schedule_type === "interval") {
    return `Every ${schedule.interval_value ?? 1} ${schedule.interval_unit ?? "hours"}`;
  }
  if (schedule.schedule_type === "every_x_days") {
    const count = schedule.interval_value ?? 1;
    const unit = count === 1 ? "day" : "days";
    return `Every ${count} ${unit} at ${schedule.time_of_day ?? "00:00"} UTC`;
  }
  if (schedule.schedule_type === "weekly") {
    const days =
      schedule.days_of_week && schedule.days_of_week.length > 0
        ? schedule.days_of_week
        : [schedule.day_of_week ?? 0];
    const labels = days.map((d) => WEEKDAY_NAMES[d] ?? "Mon").join(", ");
    return `Weekly on ${labels} at ${schedule.time_of_day ?? "00:00"} UTC`;
  }
  return `Daily at ${schedule.time_of_day ?? "00:00"} UTC`;
}

export function SchedulesPanel({ serverId }: SchedulesPanelProps) {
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
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError("Failed to load schedules.");
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId],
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
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to update schedule.");
      }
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
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to delete schedule.");
      }
    } finally {
      setBusyId(null);
    }
  }

  if (loading && schedules.length === 0) {
    return (
      <div className="rounded-2xl border border-slate-800 bg-slate-900/60 p-8 text-center text-sm text-slate-400">
        Loading schedules...
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-slate-800 bg-slate-900/60 p-4">
        <div>
          <h2 className="text-sm font-semibold text-white">Server Schedules</h2>
          <p className="text-xs text-slate-400">
            Schedule automated backups, restarts, starts, shutdowns, or RCON commands.
          </p>
        </div>
        <button
          type="button"
          onClick={() => {
            setEditingSchedule(null);
            setModalOpen(true);
          }}
          className="rounded-lg bg-indigo-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-indigo-500"
        >
          + New Schedule
        </button>
      </div>

      {schedules.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-slate-800 bg-slate-900/40 p-6 text-center text-sm text-slate-400">
          No schedules configured for this server yet.
        </div>
      ) : (
        <div className="space-y-3">
          {schedules.map((sch) => (
            <div
              key={sch.id}
              className="flex flex-wrap items-center justify-between gap-4 rounded-2xl border border-slate-800 bg-slate-900/60 p-4"
            >
              <div className="space-y-1">
                <div className="flex flex-wrap items-center gap-2">
                  <h3 className="font-medium text-white">{sch.name}</h3>
                  <span
                    className={`rounded-full px-2 py-0.5 text-xs font-medium ${
                      sch.enabled
                        ? "bg-emerald-500/15 text-emerald-200"
                        : "bg-slate-800 text-slate-400"
                    }`}
                  >
                    {sch.enabled ? "Enabled" : "Disabled"}
                  </span>
                  {sch.delete_after_execution && (
                    <span className="rounded-full bg-indigo-500/15 px-2 py-0.5 text-xs font-medium text-indigo-200">
                      One-time
                    </span>
                  )}
                </div>
                <p className="text-xs text-slate-300">
                  {formatAction(sch)} · {formatTiming(sch)}
                </p>
                <p className="text-xs text-slate-400">
                  Next run:{" "}
                  {sch.next_run_at ? new Date(sch.next_run_at).toLocaleString() : "Not scheduled"}
                  {sch.last_status ? ` · Last status: ${sch.last_status}` : ""}
                  {sch.last_error ? ` (${sch.last_error})` : ""}
                </p>
              </div>

              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => void handleToggle(sch)}
                  className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                >
                  {sch.enabled ? "Disable" : "Enable"}
                </button>
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => {
                    setEditingSchedule(sch);
                    setModalOpen(true);
                  }}
                  className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-40"
                >
                  Edit
                </button>
                <button
                  type="button"
                  disabled={busyId === sch.id}
                  onClick={() => void handleDelete(sch)}
                  className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-40"
                >
                  Delete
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
