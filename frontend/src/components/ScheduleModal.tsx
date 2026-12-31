import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { createSchedule, updateSchedule } from "../api/schedules";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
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

const WEEKDAY_VALUES = [0, 1, 2, 3, 4, 5, 6];

const TIME_RE = /^([01]\d|2[0-3]):([0-5]\d)$/;

export function ScheduleModal({
  open,
  serverId,
  schedule,
  backupConfigs,
  onClose,
  onSaved,
}: ScheduleModalProps) {
  const { t } = useI18n();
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
      errors.name = t("backups.schedule_modal.err_name_required");
    }
    if (action === "backup_server" && !backupConfigId) {
      errors.backupConfigId = t("backups.schedule_modal.err_config_required");
    }
    if (action === "custom_command" && !customCommand.trim()) {
      errors.customCommand = t("backups.schedule_modal.err_command_required");
    }

    const parsedInterval = Number.parseInt(intervalValue, 10);
    const parsedEveryDays = Number.parseInt(everyXDays, 10);

    if (scheduleType === "interval") {
      if (!Number.isFinite(parsedInterval) || parsedInterval < 1 || parsedInterval > 10080) {
        errors.intervalValue = t("backups.schedule_modal.err_interval_range");
      }
    }
    if (scheduleType === "every_x_days") {
      if (!Number.isFinite(parsedEveryDays) || parsedEveryDays < 1 || parsedEveryDays > 365) {
        errors.everyXDays = t("backups.schedule_modal.err_days_range");
      }
    }
    if (
      (scheduleType === "daily" ||
        scheduleType === "every_x_days" ||
        scheduleType === "weekly") &&
      !TIME_RE.test(timeOfDay.trim())
    ) {
      errors.timeOfDay = t("backups.schedule_modal.err_time_invalid");
    }
    if (scheduleType === "weekly" && daysOfWeek.length === 0) {
      errors.daysOfWeek = t("backups.schedule_modal.err_weekdays_required");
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
      setError(translateApiError(err, t, "backups.schedule_modal.err_save"));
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
            {schedule
              ? t("backups.schedule_modal.title_edit")
              : t("backups.schedule_modal.title_new")}
          </h1>
          <p className="mt-1 text-sm text-vp-muted">{t("backups.schedule_modal.subtitle")}</p>
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg px-2.5 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          {t("backups.schedule_modal.close")}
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

      <form noValidate autoComplete="off" onSubmit={(e) => void handleSubmit(e)} className="mt-4 space-y-4">
        <div>
          <label htmlFor={nameId} className="block text-xs font-medium text-vp-text-secondary">
            {t("backups.schedule_modal.name_label")}
          </label>
          <input
            id={nameId}
            type="text"
            autoComplete="off"
            autoFocus
            maxLength={100}
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((prev) => ({ ...prev, name: "" }));
            }}
            placeholder={t("backups.schedule_modal.name_placeholder")}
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
            {t("backups.schedule_modal.action_label")}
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
            <option value="backup_server">{t("backups.schedules.action_backup")}</option>
            <option value="restart_server">{t("backups.schedules.action_restart")}</option>
            <option value="start_server">{t("backups.schedules.action_start")}</option>
            <option value="shutdown_server">{t("backups.schedules.action_shutdown")}</option>
            <option value="custom_command">{t("backups.schedules.action_command")}</option>
          </select>
        </div>

        {action === "backup_server" && (
          <div>
            <label
              htmlFor={configSelectId}
              className="block text-xs font-medium text-vp-text-secondary"
            >
              {t("backups.schedule_modal.config_label")}
            </label>
            {backupConfigs.length === 0 ? (
              <p className="mt-1 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-xs text-amber-800 dark:text-amber-200">
                {t("backups.schedule_modal.no_configs_hint")}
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
                    {cfg.name} (
                    {cfg.mode === "cold"
                      ? t("backups.panel.mode_cold")
                      : t("backups.panel.mode_live")}
                    )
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
              {t("backups.schedule_modal.rcon_label")}
            </label>
            <input
              id={cmdId}
              type="text"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              maxLength={500}
              value={customCommand}
              onChange={(e) => {
                setCustomCommand(e.target.value);
                setFieldErrors((prev) => ({ ...prev, customCommand: "" }));
              }}
              placeholder={t("backups.schedule_modal.rcon_placeholder")}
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
              {t("backups.schedule_modal.frequency_label")}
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
              <option value="daily">{t("backups.schedule_modal.freq_daily")}</option>
              <option value="every_x_days">{t("backups.schedule_modal.freq_every_x_days")}</option>
              <option value="weekly">{t("backups.schedule_modal.freq_weekly")}</option>
              <option value="interval">{t("backups.schedule_modal.freq_interval")}</option>
            </select>
          </div>

          {scheduleType === "interval" ? (
            <div className="grid grid-cols-2 gap-2">
              <div>
                <label
                  htmlFor={intervalValId}
                  className="block text-xs font-medium text-vp-text-secondary"
                >
                  {t("backups.schedule_modal.every_label")}
                </label>
                <input
                  id={intervalValId}
                  type="number"
                  autoComplete="off"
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
                  {t("backups.schedule_modal.unit_label")}
                </label>
                <select
                  id={intervalUnitId}
                  value={intervalUnit}
                  onChange={(e) => setIntervalUnit(e.target.value as IntervalUnit)}
                  className="mt-1 w-full rounded-lg border border-vp-border-strong bg-vp-input px-2.5 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                >
                  <option value="minutes">{t("backups.schedule_modal.unit_minutes")}</option>
                  <option value="hours">{t("backups.schedule_modal.unit_hours")}</option>
                  <option value="days">{t("backups.schedule_modal.unit_days")}</option>
                </select>
              </div>
            </div>
          ) : (
            <div>
              <label htmlFor={timeId} className="block text-xs font-medium text-vp-text-secondary">
                {t("backups.schedule_modal.time_label")}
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
              {t("backups.schedule_modal.repeat_days_label")}
            </label>
            <div className="mt-1 flex items-center gap-2">
              <input
                id={everyDaysId}
                type="number"
                autoComplete="off"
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
              <span className="text-xs text-vp-muted">
                {t("backups.schedule_modal.days_suffix")}
              </span>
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
            <span className="block text-xs font-medium text-vp-text-secondary">
              {t("backups.schedule_modal.weekdays_label")}
            </span>
            <div className="mt-1.5 flex flex-wrap gap-1.5">
              {WEEKDAY_VALUES.map((dayVal) => {
                const selected = daysOfWeek.includes(dayVal);
                return (
                  <button
                    key={dayVal}
                    type="button"
                    aria-pressed={selected}
                    onClick={() => toggleWeekday(dayVal)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                      selected
                        ? "bg-vp-accent text-white"
                        : "border border-vp-border-strong bg-vp-input text-vp-text-secondary hover:bg-vp-elevated"
                    }`}
                  >
                    {t(`backups.schedules.weekdays.${dayVal}`)}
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
            <span className="text-vp-text-secondary">
              {t("backups.schedule_modal.enabled_label")}
            </span>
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
            <span className="text-vp-text-secondary">
              {t("backups.schedule_modal.delete_after_label")}
            </span>
          </label>
        </div>

        <div className="flex flex-col-reverse gap-2 border-t border-vp-border pt-4 sm:flex-row sm:justify-end">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-elevated px-4 py-2 text-sm font-medium text-vp-text hover:bg-vp-surface-muted"
          >
            {t("backups.schedule_modal.cancel")}
          </button>
          <button
            type="submit"
            disabled={submitting || (action === "backup_server" && backupConfigs.length === 0)}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {submitting
              ? t("backups.schedule_modal.saving")
              : schedule
                ? t("backups.schedule_modal.save_changes")
                : t("backups.schedule_modal.create_btn")}
          </button>
        </div>
      </form>
    </dialog>
  );
}
