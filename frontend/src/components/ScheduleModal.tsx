import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { createSchedule, updateSchedule } from "../api/schedules";
import type {
  BackupConfig,
  IntervalUnit,
  ScheduleAction,
  ScheduleType,
  ServerSchedule,
} from "../types/backup";

interface ScheduleModalProps {
  open: boolean;
  serverId: string;
  schedule: ServerSchedule | null;
  backupConfigs: BackupConfig[];
  onClose: () => void;
  onSaved: () => void;
}

const WEEKDAYS = [
  { value: 0, label: "Monday" },
  { value: 1, label: "Tuesday" },
  { value: 2, label: "Wednesday" },
  { value: 3, label: "Thursday" },
  { value: 4, label: "Friday" },
  { value: 5, label: "Saturday" },
  { value: 6, label: "Sunday" },
];

export function ScheduleModal({
  open,
  serverId,
  schedule,
  backupConfigs,
  onClose,
  onSaved,
}: ScheduleModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const nameId = useId();
  const actionId = useId();
  const configSelectId = useId();
  const cmdId = useId();
  const typeId = useId();
  const intervalValId = useId();
  const intervalUnitId = useId();
  const timeId = useId();
  const dayId = useId();
  const enabledId = useId();
  const deleteAfterId = useId();

  const [name, setName] = useState("");
  const [action, setAction] = useState<ScheduleAction>("backup_server");
  const [backupConfigId, setBackupConfigId] = useState("");
  const [customCommand, setCustomCommand] = useState("");
  const [scheduleType, setScheduleType] = useState<ScheduleType>("daily");
  const [intervalValue, setIntervalValue] = useState("6");
  const [intervalUnit, setIntervalUnit] = useState<IntervalUnit>("hours");
  const [timeOfDay, setTimeOfDay] = useState("04:00");
  const [dayOfWeek, setDayOfWeek] = useState("0");
  const [enabled, setEnabled] = useState(true);
  const [deleteAfter, setDeleteAfter] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      if (schedule) {
        setName(schedule.name);
        setAction(schedule.action);
        setBackupConfigId(schedule.backup_config_id ?? backupConfigs[0]?.id ?? "");
        setCustomCommand(schedule.custom_command ?? "");
        setScheduleType(schedule.schedule_type);
        setIntervalValue(String(schedule.interval_value ?? 6));
        setIntervalUnit(schedule.interval_unit ?? "hours");
        setTimeOfDay(schedule.time_of_day ?? "04:00");
        setDayOfWeek(String(schedule.day_of_week ?? 0));
        setEnabled(schedule.enabled);
        setDeleteAfter(schedule.delete_after_execution);
      } else {
        setName("");
        setAction(backupConfigs.length > 0 ? "backup_server" : "restart_server");
        setBackupConfigId(backupConfigs[0]?.id ?? "");
        setCustomCommand("");
        setScheduleType("daily");
        setIntervalValue("6");
        setIntervalUnit("hours");
        setTimeOfDay("04:00");
        setDayOfWeek("0");
        setEnabled(true);
        setDeleteAfter(false);
      }
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, schedule, backupConfigs]);

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();
    setSubmitting(true);
    setError(null);

    if (action === "backup_server" && !backupConfigId) {
      setError("Please select a backup configuration first.");
      setSubmitting(false);
      return;
    }

    const parsedInterval = Number.parseInt(intervalValue, 10);
    const payload = {
      name: name.trim(),
      action,
      backup_config_id: action === "backup_server" ? backupConfigId : null,
      custom_command: action === "custom_command" ? customCommand.trim() : null,
      schedule_type: scheduleType,
      interval_value: scheduleType === "interval" ? parsedInterval : null,
      interval_unit: scheduleType === "interval" ? intervalUnit : null,
      time_of_day: scheduleType === "daily" || scheduleType === "weekly" ? timeOfDay : null,
      day_of_week: scheduleType === "weekly" ? Number.parseInt(dayOfWeek, 10) : null,
      enabled,
      delete_after_execution: deleteAfter,
    };

    try {
      if (schedule) {
        await updateSchedule(serverId, schedule.id, payload);
      } else {
        await createSchedule(serverId, payload);
      }
      onSaved();
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to save schedule.");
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
      className="m-auto w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 p-6 text-slate-100 shadow-2xl"
    >
      <h1 id={titleId} className="text-lg font-semibold text-white">
        {schedule ? "Edit Schedule" : "New Server Schedule"}
      </h1>
      <p className="mt-1 text-sm text-slate-400">
        Automate server starts, restarts, shutdowns, backups, or console commands (UTC).
      </p>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
        <div>
          <label htmlFor={nameId} className="block text-xs font-medium text-slate-300">
            Schedule Name
          </label>
          <input
            id={nameId}
            type="text"
            autoFocus
            required
            maxLength={100}
            value={name}
            onChange={(e) => setName(e.target.value)}
            placeholder="e.g. Nightly Backup"
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
          />
        </div>

        <div>
          <label htmlFor={actionId} className="block text-xs font-medium text-slate-300">
            Action
          </label>
          <select
            id={actionId}
            value={action}
            onChange={(e) => setAction(e.target.value as ScheduleAction)}
            className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
          >
            <option value="backup_server">Backup Server</option>
            <option value="restart_server">Restart Server</option>
            <option value="start_server">Start Server</option>
            <option value="shutdown_server">Shutdown Server</option>
            <option value="custom_command">Custom Command</option>
          </select>
        </div>

        {action === "backup_server" && (
          <div>
            <label htmlFor={configSelectId} className="block text-xs font-medium text-slate-300">
              Backup Configuration
            </label>
            {backupConfigs.length === 0 ? (
              <p className="mt-1 rounded-lg border border-amber-500/30 bg-amber-500/10 p-2.5 text-xs text-amber-200">
                Create a Backup Configuration in the Backups tab first.
              </p>
            ) : (
              <select
                id={configSelectId}
                value={backupConfigId}
                onChange={(e) => setBackupConfigId(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              >
                {backupConfigs.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name} ({cfg.mode === "cold" ? "Cold" : "Live"})
                  </option>
                ))}
              </select>
            )}
          </div>
        )}

        {action === "custom_command" && (
          <div>
            <label htmlFor={cmdId} className="block text-xs font-medium text-slate-300">
              RCON Command
            </label>
            <input
              id={cmdId}
              type="text"
              required
              maxLength={500}
              value={customCommand}
              onChange={(e) => setCustomCommand(e.target.value)}
              placeholder="e.g. say Server maintenance in 10 minutes"
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 font-mono text-xs text-white placeholder-slate-500 focus:border-indigo-500 focus:outline-none"
            />
          </div>
        )}

        <div className="grid gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={typeId} className="block text-xs font-medium text-slate-300">
              Frequency
            </label>
            <select
              id={typeId}
              value={scheduleType}
              onChange={(e) => setScheduleType(e.target.value as ScheduleType)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
            >
              <option value="interval">Repeating Interval</option>
              <option value="daily">Daily</option>
              <option value="weekly">Weekly</option>
            </select>
          </div>

          {scheduleType === "interval" ? (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label htmlFor={intervalValId} className="block text-xs font-medium text-slate-300">
                  Every
                </label>
                <input
                  id={intervalValId}
                  type="number"
                  min={1}
                  max={10080}
                  required
                  value={intervalValue}
                  onChange={(e) => setIntervalValue(e.target.value)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
                />
              </div>
              <div>
                <label
                  htmlFor={intervalUnitId}
                  className="block text-xs font-medium text-slate-300"
                >
                  Unit
                </label>
                <select
                  id={intervalUnitId}
                  value={intervalUnit}
                  onChange={(e) => setIntervalUnit(e.target.value as IntervalUnit)}
                  className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
                >
                  <option value="minutes">Minutes</option>
                  <option value="hours">Hours</option>
                  <option value="days">Days</option>
                </select>
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor={timeId} className="block text-xs font-medium text-slate-300">
                Time (UTC)
              </label>
              <input
                id={timeId}
                type="time"
                required
                value={timeOfDay}
                onChange={(e) => setTimeOfDay(e.target.value)}
                className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
              />
            </div>
          )}
        </div>

        {scheduleType === "weekly" && (
          <div>
            <label htmlFor={dayId} className="block text-xs font-medium text-slate-300">
              Day of Week
            </label>
            <select
              id={dayId}
              value={dayOfWeek}
              onChange={(e) => setDayOfWeek(e.target.value)}
              className="mt-1 w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-indigo-500 focus:outline-none"
            >
              {WEEKDAYS.map((day) => (
                <option key={day.value} value={day.value}>
                  {day.label}
                </option>
              ))}
            </select>
          </div>
        )}

        <div className="space-y-2 pt-1">
          <label htmlFor={enabledId} className="flex cursor-pointer items-center gap-2.5 text-sm">
            <input
              id={enabledId}
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded accent-indigo-500"
            />
            <span className="text-slate-200">Schedule enabled</span>
          </label>
          <label
            htmlFor={deleteAfterId}
            className="flex cursor-pointer items-center gap-2.5 text-sm"
          >
            <input
              id={deleteAfterId}
              type="checkbox"
              checked={deleteAfter}
              onChange={(e) => setDeleteAfter(e.target.checked)}
              className="h-4 w-4 rounded accent-indigo-500"
            />
            <span className="text-slate-200">Delete schedule after one execution</span>
          </label>
        </div>

        <div className="flex justify-end gap-2.5 pt-2">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || (action === "backup_server" && backupConfigs.length === 0)}
            className="rounded-lg bg-indigo-600 px-4 py-2 text-sm font-semibold text-white hover:bg-indigo-500 disabled:opacity-50"
          >
            {submitting ? "Saving..." : schedule ? "Save Changes" : "Create Schedule"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
