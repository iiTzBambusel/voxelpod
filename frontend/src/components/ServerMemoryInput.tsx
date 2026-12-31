import { type CSSProperties, useEffect, useMemo, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { HostMemorySummary } from "../types/server";
import { calculateContainerHeadroomMb, calculateContainerLimitMb } from "../utils/jvmPresets";

interface ServerMemoryInputProps {
  idPrefix: string;
  valueMb: number;
  onChangeMb: (nextMb: number) => void;
  hostMemory?: HostMemorySummary | null;
  error?: string;
  onClearError?: () => void;
  minPresetMb?: number;
}

type MemoryUnit = "gb" | "mb";

const MIN_MEMORY_MB = 512;
const MAX_MEMORY_MB = 65536;
const SLIDER_STEP_MB = 512;
const DEFAULT_SLIDER_MAX_MB = 16384;
const SCALE_CANDIDATES_MB = [
  1024, 2048, 4096, 6144, 8192, 12288, 16384, 24576, 32768, 49152, 65536,
];

function formatMbAsGb(mb: number): string {
  if (!Number.isFinite(mb) || mb <= 0) return "0";
  const gb = mb / 1024;
  return Number.isInteger(gb) ? String(gb) : String(Number(gb.toFixed(2)));
}

function formatInputValue(mb: number, unit: MemoryUnit): string {
  if (!Number.isFinite(mb) || mb <= 0) return "";
  return unit === "gb" ? formatMbAsGb(mb) : String(Math.round(mb));
}

function buildScaleTicks(minPresetMb: number, sliderMaxMb: number): number[] {
  const filtered = SCALE_CANDIDATES_MB.filter((v) => v >= minPresetMb && v <= sliderMaxMb);
  if (filtered.length === 0) {
    return [Math.min(minPresetMb, sliderMaxMb)];
  }
  const result = [...filtered];
  const last = result[result.length - 1];
  if (sliderMaxMb - last >= 1024) {
    result.push(sliderMaxMb);
  }
  if (result.length <= 7) {
    return result;
  }
  const sampled: number[] = [result[0]];
  const innerCount = 5;
  for (let i = 1; i <= innerCount; i += 1) {
    const idx = Math.round((i * (result.length - 1)) / (innerCount + 1));
    const candidate = result[idx];
    if (sampled[sampled.length - 1] !== candidate) {
      sampled.push(candidate);
    }
  }
  if (sampled[sampled.length - 1] !== result[result.length - 1]) {
    sampled.push(result[result.length - 1]);
  }
  return sampled;
}

export function ServerMemoryInput({
  idPrefix,
  valueMb,
  onChangeMb,
  hostMemory,
  error,
  onClearError,
  minPresetMb = 1024,
}: ServerMemoryInputProps) {
  const { t } = useI18n();
  const [unit, setUnit] = useState<MemoryUnit>("gb");
  const [rawText, setRawText] = useState(() => formatInputValue(valueMb, "gb"));
  const inputFocusedRef = useRef(false);

  const hostTotalMb = hostMemory?.host_total_memory_mb ?? null;
  const sliderMaxMb = useMemo(() => {
    if (hostTotalMb && hostTotalMb > 0) {
      const raw80 = Math.floor((hostTotalMb * 0.8) / SLIDER_STEP_MB) * SLIDER_STEP_MB;
      return Math.max(1024, Math.min(MAX_MEMORY_MB, raw80));
    }
    return DEFAULT_SLIDER_MAX_MB;
  }, [hostTotalMb]);

  const scaleTicks = useMemo(
    () => buildScaleTicks(minPresetMb, sliderMaxMb),
    [minPresetMb, sliderMaxMb],
  );

  useEffect(() => {
    if (!inputFocusedRef.current) {
      setRawText(formatInputValue(valueMb, unit));
    }
  }, [valueMb, unit]);

  const clampedSliderValue = Math.min(
    sliderMaxMb,
    Math.max(MIN_MEMORY_MB, Number.isFinite(valueMb) ? valueMb : MIN_MEMORY_MB),
  );
  const sliderStyle = {
    "--attr-min": MIN_MEMORY_MB,
    "--attr-max": sliderMaxMb,
    "--control-value": clampedSliderValue,
  } as CSSProperties;

  const sliderId = `${idPrefix}-memory-slider`;
  const inputId = `${idPrefix}-memory-input`;

  function applyMbFromControl(nextMb: number) {
    onChangeMb(nextMb);
    setRawText(formatInputValue(nextMb, unit));
    onClearError?.();
  }

  function handleUnitSwitch(nextUnit: MemoryUnit) {
    if (nextUnit === unit) return;
    setUnit(nextUnit);
    setRawText(formatInputValue(valueMb, nextUnit));
  }

  function handleTextChange(nextText: string) {
    setRawText(nextText);
    onClearError?.();

    const normalized = nextText.trim().replace(",", ".");
    if (!normalized) {
      onChangeMb(0);
      return;
    }

    if (unit === "gb") {
      const parsed = Number.parseFloat(normalized);
      if (Number.isFinite(parsed) && parsed >= 0) {
        onChangeMb(Math.round(parsed * 1024));
      } else {
        onChangeMb(0);
      }
    } else {
      const parsed = Number.parseInt(normalized, 10);
      if (Number.isFinite(parsed) && parsed >= 0) {
        onChangeMb(parsed);
      } else {
        onChangeMb(0);
      }
    }
  }

  const exceedsSliderMax = Number.isFinite(valueMb) && valueMb > sliderMaxMb;

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={sliderId} className="text-sm font-medium text-vp-text-secondary">
          {t("server.memory.label")}
        </label>

        <div className="flex items-center gap-2">
          <div className="flex items-center">
            <input
              id={inputId}
              aria-label={t("server.memory.input_aria", { unit: unit.toUpperCase() })}
              type="number"
              autoComplete="off"
              min={unit === "gb" ? 0.5 : MIN_MEMORY_MB}
              max={unit === "gb" ? 64 : MAX_MEMORY_MB}
              step={unit === "gb" ? 0.5 : 256}
              value={rawText}
              onFocus={() => {
                inputFocusedRef.current = true;
              }}
              onBlur={() => {
                inputFocusedRef.current = false;
                setRawText(formatInputValue(valueMb, unit));
              }}
              onChange={(e) => handleTextChange(e.target.value)}
              aria-invalid={Boolean(error)}
              className={`w-24 rounded-lg border bg-vp-input px-2.5 py-1.5 font-mono text-xs text-vp-text focus:outline-none ${
                error
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-vp-border-strong focus:border-vp-accent"
              }`}
            />
          </div>

          <div
            role="group"
            aria-label={t("server.memory.unit_aria")}
            className="inline-flex rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5 text-xs"
          >
            <button
              type="button"
              aria-pressed={unit === "gb"}
              onClick={() => handleUnitSwitch("gb")}
              className={`rounded-md px-2 py-1 font-medium transition ${
                unit === "gb"
                  ? "bg-vp-accent text-white shadow-sm"
                  : "text-vp-muted hover:text-vp-text"
              }`}
            >
              GB
            </button>
            <button
              type="button"
              aria-pressed={unit === "mb"}
              onClick={() => handleUnitSwitch("mb")}
              className={`rounded-md px-2 py-1 font-medium transition ${
                unit === "mb"
                  ? "bg-vp-accent text-white shadow-sm"
                  : "text-vp-muted hover:text-vp-text"
              }`}
            >
              MB
            </button>
          </div>
        </div>
      </div>

      <input
        id={sliderId}
        type="range"
        min={MIN_MEMORY_MB}
        max={sliderMaxMb}
        step={SLIDER_STEP_MB}
        value={clampedSliderValue}
        aria-valuetext={`${formatMbAsGb(valueMb)} GB (${valueMb} MB)`}
        style={sliderStyle}
        onChange={(e) => applyMbFromControl(Number.parseInt(e.target.value, 10) || MIN_MEMORY_MB)}
        className="vp-range-slider"
      />

      <div className="flex flex-wrap items-center justify-between gap-1.5 text-[11px]">
        <div className="flex flex-wrap items-center gap-1.5">
          {scaleTicks.map((tickMb) => {
            const active = Math.abs(valueMb - tickMb) < 1;
            return (
              <button
                key={tickMb}
                type="button"
                onClick={() => applyMbFromControl(tickMb)}
                className={`rounded px-1.5 py-0.5 font-mono transition ${
                  active
                    ? "bg-vp-accent-soft font-semibold text-vp-accent"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                {formatMbAsGb(tickMb)} GB
              </button>
            );
          })}
        </div>

        <span className="font-mono text-vp-subtle">
          {Number.isFinite(valueMb) && valueMb > 0 ? `${valueMb} MB` : "—"}
        </span>
      </div>

      {Number.isFinite(valueMb) && valueMb > 0 && (
        <p className="text-[11px] text-vp-subtle">
          {renderRichText(
            t("server.memory.limit_hint", {
              limitGb: formatMbAsGb(calculateContainerLimitMb(valueMb)),
              limitMb: calculateContainerLimitMb(valueMb),
              headroomMb: calculateContainerHeadroomMb(valueMb),
            }),
            {
              highlight: (content) => (
                <span className="font-mono font-medium text-vp-text-secondary">{content}</span>
              ),
            },
          )}
        </p>
      )}

      {hostTotalMb && hostTotalMb > 0 && (
        <p className="text-[11px] text-vp-muted">
          {exceedsSliderMax
            ? t("server.memory.slider_exceeds", {
                valueGb: formatMbAsGb(valueMb),
                maxGb: formatMbAsGb(sliderMaxMb),
              })
            : t("server.memory.slider_max", { maxGb: formatMbAsGb(sliderMaxMb) })}
        </p>
      )}

      {error && <p className="text-xs text-rose-600 dark:text-rose-400">{error}</p>}
    </div>
  );
}
