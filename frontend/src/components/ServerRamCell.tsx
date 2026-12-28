import { useI18n } from "../i18n/I18nContext";
import type { JvmFlagsPreset, RuntimeState, ServerOverviewMetrics } from "../types/server";
import { isPreAllocatedJvmPreset } from "../utils/jvmPresets";

interface ServerRamCellProps {
  runtimeState: RuntimeState;
  configuredMemoryMb: number;
  jvmFlagsPreset: JvmFlagsPreset;
  metrics?: ServerOverviewMetrics | null;
}

function ramBarColor(percent: number, preAllocated: boolean): string {
  if (preAllocated) {
    if (percent >= 98) return "bg-rose-500";
    if (percent >= 95) return "bg-amber-500";
    return "bg-sky-500";
  }
  if (percent >= 96) return "bg-rose-500";
  if (percent >= 92) return "bg-amber-500";
  return "bg-emerald-500";
}

function formatCompactMb(mb: number): string {
  if (mb <= 0) return "0";
  if (mb >= 1024) {
    const gb = mb / 1024;
    return Number.isInteger(gb) ? `${gb} GB` : `${gb.toFixed(1)} GB`;
  }
  return `${mb} MB`;
}

function formatCompactUsageOverLimit(usedBytes: number, limitBytes: number): string {
  const usedMb = Math.max(0, Math.round(usedBytes / (1024 * 1024)));
  const limitMb = Math.max(1, Math.round(limitBytes / (1024 * 1024)));
  if (limitMb >= 1024) {
    const usedGb = (usedBytes / (1024 * 1024 * 1024)).toFixed(1);
    const limitGb = (limitBytes / (1024 * 1024 * 1024)).toFixed(1);
    return `${usedGb} / ${limitGb} GB`;
  }
  return `${usedMb} / ${limitMb} MB`;
}

export function ServerRamCell({
  runtimeState,
  configuredMemoryMb,
  jvmFlagsPreset,
  metrics,
}: ServerRamCellProps) {
  const { t } = useI18n();
  const preAllocated = isPreAllocatedJvmPreset(jvmFlagsPreset);
  const isRunning = runtimeState === "running" || runtimeState === "starting";

  const limitBytes =
    isRunning && metrics && metrics.memory_limit_bytes > 0
      ? metrics.memory_limit_bytes
      : configuredMemoryMb * 1024 * 1024;
  const usageBytes = isRunning && metrics ? Math.max(0, metrics.memory_usage_bytes) : 0;
  const percent =
    isRunning && metrics
      ? Math.min(100, Math.max(0, metrics.memory_percent))
      : 0;

  const limitMb = Math.round(limitBytes / (1024 * 1024));
  const heapMarkerPct =
    isRunning && limitMb > 0
      ? Math.min(100, Math.max(0, (configuredMemoryMb / limitMb) * 100))
      : null;

  const valueLabel = isRunning
    ? formatCompactUsageOverLimit(usageBytes, limitBytes)
    : `0 / ${formatCompactMb(configuredMemoryMb)}`;

  return (
    <div className="flex items-center gap-2 whitespace-nowrap text-xs">
      <span className="w-8 text-right font-mono font-semibold text-vp-text">
        {Math.round(percent)}%
      </span>
      <div
        role="progressbar"
        aria-label={t("dashboard.ram_cell.aria")}
        aria-valuenow={Math.round(percent)}
        aria-valuemin={0}
        aria-valuemax={100}
        className="relative h-2 w-16 shrink-0 overflow-hidden rounded-full bg-vp-elevated sm:w-20"
      >
        <div
          className={`h-full transition-all duration-300 ${ramBarColor(percent, preAllocated)}`}
          style={{ width: `${percent}%` }}
        />
        {heapMarkerPct !== null && heapMarkerPct > 0 && heapMarkerPct < 100 && (
          <div
            aria-hidden="true"
            className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-vp-text/75"
            style={{ left: `${heapMarkerPct}%` }}
          />
        )}
      </div>
      <span className="font-mono text-vp-muted">{valueLabel}</span>
    </div>
  );
}
