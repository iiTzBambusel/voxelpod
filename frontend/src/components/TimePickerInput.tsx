import { useEffect, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";

interface TimePickerInputProps {
  id: string;
  value: string;
  onChange: (value: string) => void;
  hasError?: boolean;
}

const HOURS = Array.from({ length: 24 }, (_, idx) => String(idx).padStart(2, "0"));
const MINUTES = Array.from({ length: 60 }, (_, idx) => String(idx).padStart(2, "0"));

export function TimePickerInput({
  id,
  value,
  onChange,
  hasError = false,
}: TimePickerInputProps) {
  const { t } = useI18n();
  const containerRef = useRef<HTMLDivElement>(null);
  const [open, setOpen] = useState(false);

  const match = /^([01]\d|2[0-3]):([0-5]\d)$/.exec(value.trim());
  const selectedHour = match ? match[1] : "04";
  const selectedMinute = match ? match[2] : "00";

  useEffect(() => {
    if (!open) {
      return;
    }
    function handlePointerDown(event: MouseEvent) {
      if (containerRef.current && !containerRef.current.contains(event.target as Node)) {
        setOpen(false);
      }
    }
    function handleKeyDown(event: KeyboardEvent) {
      if (event.key === "Escape") {
        setOpen(false);
      }
    }
    document.addEventListener("mousedown", handlePointerDown);
    document.addEventListener("keydown", handleKeyDown);
    return () => {
      document.removeEventListener("mousedown", handlePointerDown);
      document.removeEventListener("keydown", handleKeyDown);
    };
  }, [open]);

  function handleSelect(hour: string, minute: string) {
    onChange(`${hour}:${minute}`);
  }

  return (
    <div ref={containerRef} className="relative">
      <div className="relative flex items-center">
        <input
          id={id}
          type="text"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          inputMode="numeric"
          maxLength={5}
          placeholder="HH:MM"
          value={value}
          onChange={(e) => onChange(e.target.value)}
          aria-invalid={hasError}
          className={`w-full rounded-lg border bg-vp-input py-2 pl-3 pr-10 font-mono text-sm text-vp-text placeholder-vp-subtle focus:outline-none ${
            hasError
              ? "border-rose-500 focus:border-rose-500"
              : "border-vp-border-strong focus:border-vp-accent"
          }`}
        />
        <button
          type="button"
          aria-label={t("backups.time_picker.toggle_aria")}
          aria-expanded={open}
          onClick={() => setOpen((prev) => !prev)}
          className="absolute right-2 rounded p-1 text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            fill="currentColor"
            className="h-4 w-4"
          >
            <path
              fillRule="evenodd"
              d="M10 18a8 8 0 100-16 8 8 0 000 16zm.75-13a.75.75 0 00-1.5 0v5c0 .414.336.75.75.75h4a.75.75 0 000-1.5h-3.25V5z"
              clipRule="evenodd"
            />
          </svg>
        </button>
      </div>

      {open && (
        <div
          role="dialog"
          aria-label={t("backups.time_picker.dialog_aria")}
          className="absolute right-0 z-30 mt-1.5 w-48 rounded-xl border border-vp-border-strong bg-vp-surface p-2.5 shadow-2xl"
        >
          <div className="mb-1.5 flex items-center justify-between px-1 text-[11px] font-medium text-vp-muted">
            <span>{t("backups.time_picker.hour")}</span>
            <span>{t("backups.time_picker.minute")}</span>
          </div>
          <div className="grid grid-cols-2 gap-2">
            <div className="max-h-44 space-y-0.5 overflow-y-auto pr-1">
              {HOURS.map((hour) => (
                <button
                  key={hour}
                  type="button"
                  onClick={() => handleSelect(hour, selectedMinute)}
                  className={`block w-full rounded px-2 py-1 text-center font-mono text-xs ${
                    selectedHour === hour
                      ? "bg-vp-accent font-semibold text-white"
                      : "text-vp-text-secondary hover:bg-vp-elevated"
                  }`}
                >
                  {hour}
                </button>
              ))}
            </div>
            <div className="max-h-44 space-y-0.5 overflow-y-auto pr-1">
              {MINUTES.map((minute) => (
                <button
                  key={minute}
                  type="button"
                  onClick={() => {
                    handleSelect(selectedHour, minute);
                    setOpen(false);
                  }}
                  className={`block w-full rounded px-2 py-1 text-center font-mono text-xs ${
                    selectedMinute === minute
                      ? "bg-vp-accent font-semibold text-white"
                      : "text-vp-text-secondary hover:bg-vp-elevated"
                  }`}
                >
                  {minute}
                </button>
              ))}
            </div>
          </div>
        </div>
      )}
    </div>
  );
}
