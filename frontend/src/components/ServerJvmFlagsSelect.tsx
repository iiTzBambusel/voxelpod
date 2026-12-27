import type { JvmFlagsPreset } from "../types/server";
import {
  getJvmPresetMeta,
  getJvmPresetWarnings,
  getRecommendedJvmPreset,
  JVM_PRESET_OPTIONS,
} from "../utils/jvmPresets";

interface ServerJvmFlagsSelectProps {
  idPrefix: string;
  value: JvmFlagsPreset;
  onChange: (nextPreset: JvmFlagsPreset) => void;
  memoryMb: number;
  image: string;
  mcType?: string;
  hostCpuCores?: number | null;
  hostArch?: string | null;
}

export function ServerJvmFlagsSelect({
  idPrefix,
  value,
  onChange,
  memoryMb,
  image,
  mcType,
  hostCpuCores,
  hostArch,
}: ServerJvmFlagsSelectProps) {
  const selectId = `${idPrefix}-jvm-flags`;
  const recommended = getRecommendedJvmPreset({
    memoryMb,
    image,
    mcType,
    hostCpuCores,
  });
  const selectedMeta = getJvmPresetMeta(value);
  const { hardError, softWarnings } = getJvmPresetWarnings({
    preset: value,
    memoryMb,
    image,
    hostCpuCores,
    hostArch,
  });

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={selectId} className="text-sm font-medium text-vp-text-secondary">
          JVM Performance Flags
        </label>
        {value !== recommended ? (
          <button
            type="button"
            onClick={() => onChange(recommended)}
            className="rounded-md border border-vp-accent/35 bg-vp-accent-soft px-2 py-0.5 text-[11px] font-medium text-vp-accent hover:bg-vp-accent hover:text-white"
          >
            Recommended: {getJvmPresetMeta(recommended).label}
          </button>
        ) : (
          <span className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
            Recommended for current settings
          </span>
        )}
      </div>

      <select
        id={selectId}
        value={value}
        onChange={(e) => onChange(e.target.value as JvmFlagsPreset)}
        aria-invalid={Boolean(hardError)}
        className={`block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
          hardError
            ? "border-rose-500 focus:border-rose-500"
            : "border-vp-border-strong focus:border-vp-accent"
        }`}
      >
        {JVM_PRESET_OPTIONS.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
            {opt.value === recommended ? " (Recommended)" : ""}
          </option>
        ))}
      </select>

      <p className="text-[11px] text-vp-muted">{selectedMeta.summary}</p>

      {hardError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-700 dark:text-rose-200"
        >
          <span className="font-semibold">Incompatible Java Runtime:</span> {hardError}
        </div>
      )}

      {softWarnings.length > 0 && (
        <div className="space-y-1 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-xs text-amber-800 dark:text-amber-200">
          {softWarnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      )}

      <details className="rounded-lg border border-vp-border bg-vp-surface-muted p-2.5 text-xs">
        <summary className="cursor-pointer font-medium text-vp-text-secondary">
          Which preset should I choose?
        </summary>
        <div className="mt-2.5 space-y-2.5 border-t border-vp-border/70 pt-2.5 text-[11px] text-vp-muted">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-vp-border text-vp-text-secondary">
                  <th className="py-1 pr-3 font-medium">Preset</th>
                  <th className="py-1 pr-3 font-medium">GC</th>
                  <th className="py-1 pr-3 font-medium">Java / MC</th>
                  <th className="py-1 font-medium">Best for</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-vp-border/60">
                {JVM_PRESET_OPTIONS.map((opt) => (
                  <tr key={opt.value}>
                    <td className="py-1.5 pr-3 font-medium text-vp-text">{opt.label}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{opt.gcType}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{opt.javaAndMc}</td>
                    <td className="py-1.5">{opt.bestFor}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            <strong className="text-vp-text-secondary">RAM bar behavior:</strong>{" "}
            <span className="font-medium">Default</span> starts with a smaller dynamic heap (
            <code className="font-mono">Xms &lt; Xmx</code>), while{" "}
            <span className="font-medium">Aikar&apos;s / MeowIce / ZGC</span> pre-allocate the
            full heap on startup (<code className="font-mono">Xms = Xmx</code>) — seeing ~95–98%
            in the live RAM bar is expected and not a memory leak.
          </p>
          <p>
            <strong className="text-vp-text-secondary">Performance tip:</strong> JVM flags only
            reduce garbage-collection pauses; if TPS still drops, the bottleneck is usually world
            load, entities, view distance, plugins, or mods (check with a dedicated server profiler
            plugin/mod if needed).
          </p>
        </div>
      </details>
    </div>
  );
}
