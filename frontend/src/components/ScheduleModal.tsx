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
import { TimePickerInput } from "./TimePickerInput";

interface ScheduleModalProps {
  open: boolean;
  serverId: string;
  schedule: ServerSchedule | null;
  backupConfigs: BackupConfig[];
  onClose: () => void;
  onSaved: () => void;
}

const WEEKDAYS = [
  { value: 0, short: "Mon" },
  { value: 1, short: "Tue" },
  { value: 2, short: "Wed" },
  { value: 3, short: "Thu" },
  { value: 4, short: "Fri" },
  { value: 5, short: "Sat" },
  { value: 6, short: "Sun" },
];

const TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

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
  const everyDaysId = useId();
  const timeId = useId();
  const enabledId = useId();
  const deleteAfterId = useId();

  const [name, setName] = useState("");
  const [action, setAction] = useState<ScheduleAction>("backup_server");
  const [backupConfigId, setBackupConfigId] = useState("");
  const [customCommand, setCustomCommand] = useState("");
  const [scheduleType, setScheduleType] = useState<ScheduleType>("daily");
  const [intervalValue, setIntervalValue] = useState("6");
  const [intervalUnit, setIntervalUnit] = useState<IntervalUnit>("hours");
  const [everyXDays, setEveryXDays] = useState("2");
  const [timeOfDay, setTimeOfDay] = useState("04:00");
  const [daysOfWeek, setDaysOfWeek] = useState<number[]>([0]);
  const [enabled, setEnabled] = useState(true);
  const [deleteAfter, setDeleteAfter] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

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
        setIntervalValue(
          schedule.schedule_type === "interval" ? String(schedule.interval_value ?? 6) : "6",
        );
        setIntervalUnit(schedule.interval_unit ?? "hours");
        setEveryXDays(
          schedule.schedule_type === "every_x_days" ? String(schedule.interval_value ?? 2) : "2",
        );
        setTimeOfDay(schedule.time_of_day ?? "04:00");
        setDaysOfWeek(
          schedule.days_of_week && schedule.days_of_week.length > 0
            ? schedule.days_of_week
            : schedule.day_of_week !== null
              ? [schedule.day_of_week]
              : [0],
        );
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
        setEveryXDays("2");
        setTimeOfDay("04:00");
        setDaysOfWeek([0]);
        setEnabled(true);
        setDeleteAfter(false);
      }
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, schedule, backupConfigs]);

  function toggleWeekday(day: number) {
    setDaysOfWeek((prev) =>
      prev.includes(day) ? prev.filter((d) => d !== day) : [...prev, day].sort((a, b) => a - b),
    );
    setFieldErrors((prev) => ({ ...prev, daysOfWeek: "" }));
  }

  async function handleSubmit(event: FormEvent) {
    event.preventDefault();

    const errors: Record<string, string> = {};
    if (!name.trim()) {
      errors.name = "Please enter a schedule name.";
    }
    if (action === "backup_server" && !backupConfigId) {
      errors.backupConfigId = "Please select a backup configuration.";
    }
    if (action === "custom_command" && !customCommand.trim()) {
      errors.customCommand = "Please enter an RCON command.";
    }

    const parsedInterval = Number.parseInt(intervalValue, 10);
    const parsedEveryDays = Number.parseInt(everyXDays, 10);

    if (scheduleType === "interval") {
      if (!Number.isFinite(parsedInterval) || parsedInterval < 1 || parsedInterval > 10080) {
        errors.intervalValue = "Interval must be between 1 and 10080.";
      }
    }
    if (scheduleType === "every_x_days") {
      if (!Number.isFinite(parsedEveryDays) || parsedEveryDays < 1 || parsedEveryDays > 365) {
        errors.everyXDays = "Day interval must be between 1 and 365.";
      }
    }
    if (
      (scheduleType === "daily" ||
        scheduleType === "every_x_days" ||
        scheduleType === "weekly") &&
      !TIME_RE.test(timeOfDay.trim())
    ) {
      errors.timeOfDay = "Please enter a valid 24-hour time (HH:MM).";
    }
    if (scheduleType === "weekly" && daysOfWeek.length === 0) {
      errors.daysOfWeek = "Select at least one day of the week.";
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    setError(null);

    const payload = {
      name: name.trim(),
      action,
      backup_config_id: action === "backup_server" ? backupConfigId : null,
      custom_command: action === "custom_command" ? customCommand.trim() : null,
      schedule_type: scheduleType,
      interval_value:
        scheduleType === "interval"
          ? parsedInterval
          : scheduleType === "every_x_days"
            ? parsedEveryDays
            : null,
      interval_unit: scheduleType === "interval" ? intervalUnit : null,
      time_of_day:
        scheduleType === "daily" || scheduleType === "every_x_days" || scheduleType === "weekly"
          ? timeOfDay.trim()
          : null,
      day_of_week: scheduleType === "weekly" ? daysOfWeek[0] : null,
      days_of_week: scheduleType === "weekly" ? daysOfWeek : null,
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
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-vp-border bg-vp-surface p-4 text-vp-text shadow-2xl sm:w-[90vw] sm:max-w-5xl sm:p-6"
    >
      <div className="flex items-center justify-between gap-4 border-b border-vp-border pb-4">
        <div>
          <h1 id={titleId} className="text-lg font-semibold text-vp-text">
            {schedule ? "Edit Schedule" : "New Server Schedule"}
          </h1>
          <p className="mt-1 text-sm text-vp-muted">
            Automate server starts, restarts, shutdowns, backups, or console commands (UTC).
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
        <div>
          <label htmlFor={nameId} className="block text-xs font-medium text-vp-text-secondary">
            Schedule Name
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
            placeholder="e.g. Nightly Backup"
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
          <label htmlFor={actionId} className="block text-xs font-medium text-vp-text-secondary">
            Action
          </label>
          <select
            id={actionId}
            value={action}
            onChange={(e) => {
              setAction(e.target.value as ScheduleAction);
              setFieldErrors((prev) => ({
                ...prev,
                backupConfigId: "",
                customCommand: "",
              }));
            }}
            className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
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
            <label
              htmlFor={configSelectId}
              className="block text-xs font-medium text-vp-text-secondary"
            >
              Backup Configuration
            </label>
            {backupConfigs.length === 0 ? (
              <p className="mt-1 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-xs text-amber-800 dark:text-amber-200">
                Create a Backup Configuration in the Backups tab first.
              </p>
            ) : (
              <select
                id={configSelectId}
                value={backupConfigId}
                onChange={(e) => {
                  setBackupConfigId(e.target.value);
                  setFieldErrors((prev) => ({ ...prev, backupConfigId: "" }));
                }}
                className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
              >
                {backupConfigs.map((cfg) => (
                  <option key={cfg.id} value={cfg.id}>
                    {cfg.name} ({cfg.mode === "cold" ? "Cold" : "Live"})
                  </option>
                ))}
              </select>
            )}
            {fieldErrors.backupConfigId && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.backupConfigId}
              </p>
            )}
          </div>
        )}

        {action === "custom_command" && (
          <div>
            <label htmlFor={cmdId} className="block text-xs font-medium text-vp-text-secondary">
              RCON Command
            </label>
            <input
              id={cmdId}
              type="text"
              maxLength={500}
              value={customCommand}
              onChange={(e) => {
                setCustomCommand(e.target.value);
                setFieldErrors((prev) => ({ ...prev, customCommand: "" }));
              }}
              placeholder="e.g. say Server maintenance in 10 minutes"
              aria-invalid={Boolean(fieldErrors.customCommand)}
              className={`mt-1 w-full rounded-lg border bg-vp-input px-3 py-2 font-mono text-xs text-vp-text placeholder-vp-subtle focus:outline-none ${
                fieldErrors.customCommand
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-vp-border-strong focus:border-vp-accent"
              }`}
            />
            {fieldErrors.customCommand && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.customCommand}
              </p>
            )}
          </div>
        )}

        <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
          <div>
            <label htmlFor={typeId} className="block text-xs font-medium text-vp-text-secondary">
              Frequency
            </label>
            <select
              id={typeId}
              value={scheduleType}
              onChange={(e) => {
                setScheduleType(e.target.value as ScheduleType);
                setFieldErrors((prev) => ({
                  ...prev,
                  intervalValue: "",
                  everyXDays: "",
                  timeOfDay: "",
                  daysOfWeek: "",
                }));
              }}
              className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
            >
              <option value="daily">Daily</option>
              <option value="every_x_days">Every X Days</option>
              <option value="weekly">Weekly</option>
              <option value="interval">Repeating Interval</option>
            </select>
          </div>

          {scheduleType === "interval" ? (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label
                  htmlFor={intervalValId}
                  className="block text-xs font-medium text-vp-text-secondary"
                >
                  Every
                </label>
                <input
                  id={intervalValId}
                  type="number"
                  min={1}
                  max={10080}
                  value={intervalValue}
                  onChange={(e) => {
                    setIntervalValue(e.target.value);
                    setFieldErrors((prev) => ({ ...prev, intervalValue: "" }));
                  }}
                  className={`mt-1 w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                    fieldErrors.intervalValue
                      ? "border-rose-500 focus:border-rose-500"
                      : "border-vp-border-strong focus:border-vp-accent"
                  }`}
                />
                {fieldErrors.intervalValue && (
                  <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                    {fieldErrors.intervalValue}
                  </p>
                )}
              </div>
              <div>
                <label
                  htmlFor={intervalUnitId}
                  className="block text-xs font-medium text-vp-text-secondary"
                >
                  Unit
                </label>
                <select
                  id={intervalUnitId}
                  value={intervalUnit}
                  onChange={(e) => setIntervalUnit(e.target.value as IntervalUnit)}
                  className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-2.5 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                >
                  <option value="minutes">Minutes</option>
                  <option value="hours">Hours</option>
                  <option value="days">Days</option>
                </select>
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor={timeId} className="block text-xs font-medium text-vp-text-secondary">
                Time (UTC)
              </label>
              <div className="mt-1">
                <TimePickerInput
                  id={timeId}
                  value={timeOfDay}
                  hasError={Boolean(fieldErrors.timeOfDay)}
                  onChange={(val) => {
                    setTimeOfDay(val);
                    setFieldErrors((prev) => ({ ...prev, timeOfDay: "" }));
                  }}
                />
              </div>
              {fieldErrors.timeOfDay && (
                <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                  {fieldErrors.timeOfDay}
                </p>
              )}
            </div>
          )}
        </div>

        {scheduleType === "every_x_days" && (
          <div>
            <label
              htmlFor={everyDaysId}
              className="block text-xs font-medium text-vp-text-secondary"
            >
              Repeat Every (Days)
            </label>
            <div className="mt-1 flex items-center gap-2">
              <input
                id={everyDaysId}
                type="number"
                min={1}
                max={365}
                value={everyXDays}
                onChange={(e) => {
                  setEveryXDays(e.target.value);
                  setFieldErrors((prev) => ({ ...prev, everyXDays: "" }));
                }}
                className={`w-28 rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                  fieldErrors.everyXDays
                    ? "border-rose-500 focus:border-rose-500"
                    : "border-vp-border-strong focus:border-vp-accent"
                }`}
              />
              <span className="text-xs text-vp-muted">days</span>
            </div>
            {fieldErrors.everyXDays && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.everyXDays}
              </p>
            )}
          </div>
        )}

        {scheduleType === "weekly" && (
          <div>
            <span className="block text-xs font-medium text-vp-text-secondary">Days of Week</span>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {WEEKDAYS.map((day) => {
                const selected = daysOfWeek.includes(day.value);
                return (
                  <button
                    key={day.value}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleWeekday(day.value)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                      selected
                        ? "bg-vp-accent text-white"
                        : "border border-vp-border-strong bg-vp-input text-vp-text-secondary hover:bg-vp-elevated"
                    }`}
                  >
                    {day.short}
                  </button>
                );
              })}
            </div>
            {fieldErrors.daysOfWeek && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.daysOfWeek}
              </p>
            )}
          </div>
        )}

        <div className="space-y-2 pt-1">
          <label htmlFor={enabledId} className="flex cursor-pointer items-center gap-2.5 text-sm">
            <input
              id={enabledId}
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded accent-vp-accent"
            />
            <span className="text-vp-text-secondary">Schedule enabled</span>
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
              className="h-4 w-4 rounded accent-vp-accent"
            />
            <span className="text-vp-text-secondary">Delete schedule after one execution</span>
          </label>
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
            disabled={submitting || (action === "backup_server" && backupConfigs.length === 0)}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {submitting ? "Saving..." : schedule ? "Save Changes" : "Create Schedule"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
