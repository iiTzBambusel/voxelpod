import { useCallback, useEffect, useState } from "react";
import { fetchServerStats } from "../api/servers";
import type { RuntimeState, ServerStatsResponse } from "../types/server";

interface ResourceStatsBarProps {
  serverId: string;
  runtimeState: RuntimeState;
  configuredMemoryMb: number;
  useAikarFlags: boolean;
}

function formatBytesMb(bytes: number): string {
  return `${Math.round(bytes / (1024 * 1024))} MB`;
}

function cpuBarColor(percent: number): string {
  if (percent >= 90) {
    return "bg-rose-500";
  }
  if (percent >= 75) {
    return "bg-amber-500";
  }
  return "bg-emerald-500";
}

function ramBarColor(percent: number, useAikarFlags: boolean): string {
  if (useAikarFlags) {
    if (percent >= 98) {
      return "bg-rose-500";
    }
    if (percent >= 95) {
      return "bg-amber-500";
    }
    return "bg-sky-500";
  }
  if (percent >= 90) {
    return "bg-rose-500";
  }
  if (percent >= 75) {
    return "bg-amber-500";
  }
  return "bg-emerald-500";
}

export function ResourceStatsBar({
  serverId,
  runtimeState,
  configuredMemoryMb,
  useAikarFlags,
}: ResourceStatsBarProps) {
  const [stats, setStats] = useState<ServerStatsResponse | null>(null);
  const isRunning = runtimeState === "running" || runtimeState === "starting";

  const loadStats = useCallback(async () => {
    try {
      const res = await fetchServerStats(serverId);
      setStats(res);
    } catch {
      // Non-fatal: keep previous stats if transient poll fails.
    }
  }, [serverId]);

  useEffect(() => {
    if (!isRunning) {
      setStats(null);
      return;
    }
    void loadStats();
    const timer = window.setInterval(() => {
      if (!document.hidden) {
        void loadStats();
      }
    }, 4000);
    return () => window.clearInterval(timer);
  }, [isRunning, loadStats]);

  if (!isRunning || !stats?.available) {
    return (
      <div className="rounded-xl border border-vp-border bg-vp-surface px-4 py-3 text-xs text-vp-muted">
        {isRunning
          ? "Collecting live CPU & RAM metrics..."
          : `Server is ${runtimeState.replace("_", " ")} — no live CPU/RAM usage (limit ${configuredMemoryMb} MB).`}
      </div>
    );
  }

  const cpuPct = Math.min(100, Math.max(0, stats.cpu_percent));
  const coresUsed = (cpuPct / 100) * stats.online_cpus;
  const memPct = Math.min(100, Math.max(0, stats.memory_percent));
  const limitMb = Math.round(stats.memory_limit_bytes / (1024 * 1024));
  const headroomMb = Math.max(0, limitMb - configuredMemoryMb);
  const heapMarkerPct =
    limitMb > 0 ? Math.min(100, Math.max(0, (configuredMemoryMb / limitMb) * 100)) : null;

  return (
    <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
      <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-vp-muted">Live CPU Usage</span>
          <span className="font-mono font-semibold text-vp-text">
            {cpuPct.toFixed(1)}%
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="Server CPU usage"
          aria-valuenow={Math.round(cpuPct)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
        >
          <div
            className={`h-full transition-all duration-300 ${cpuBarColor(cpuPct)}`}
            style={{ width: `${cpuPct}%` }}
          />
        </div>
        <p className="mt-1.5 text-[11px] text-vp-subtle">
          {coresUsed.toFixed(2)} / {stats.online_cpus} CPU{" "}
          {stats.online_cpus === 1 ? "core" : "cores"} used
        </p>
      </div>

      <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
        <div className="flex items-center justify-between text-xs">
          <span className="font-medium text-vp-muted">
            {useAikarFlags ? "Live RAM (Aikar Pre-Allocated)" : "Live RAM Usage"}
          </span>
          <span className="font-mono font-semibold text-vp-text">
            {formatBytesMb(stats.memory_usage_bytes)} / {formatBytesMb(stats.memory_limit_bytes)} (
            {memPct.toFixed(1)}%)
          </span>
        </div>
        <div
          role="progressbar"
          aria-label="Server RAM usage"
          aria-valuenow={Math.round(memPct)}
          aria-valuemin={0}
          aria-valuemax={100}
          className="relative mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
        >
          <div
            className={`h-full transition-all duration-300 ${ramBarColor(memPct, useAikarFlags)}`}
            style={{ width: `${memPct}%` }}
          />
          {useAikarFlags &&
            heapMarkerPct !== null &&
            heapMarkerPct > 0 &&
            heapMarkerPct < 100 && (
              <div
                aria-hidden="true"
                title={`JVM heap limit (${configuredMemoryMb} MB)`}
                className="pointer-events-none absolute top-0 bottom-0 w-0.5 bg-vp-text/75"
                style={{ left: `${heapMarkerPct}%` }}
              />
            )}
        </div>
        <p className="mt-1.5 text-[11px] text-vp-subtle">
          {useAikarFlags
            ? `Pre-allocated by Aikar's Flags (${configuredMemoryMb} MB fixed heap + ${headroomMb} MB headroom). High OS usage is normal.`
            : `Configured heap: ${configuredMemoryMb} MB (+${headroomMb} MB container headroom)`}
        </p>
      </div>
    </div>
  );
}
