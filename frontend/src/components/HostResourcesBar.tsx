import type { HostResourcesResponse } from "../types/server";

interface HostResourcesBarProps {
  resources: HostResourcesResponse | null;
}

function formatGb(mb: number | null): string {
  if (mb === null || !Number.isFinite(mb)) {
    return "N/A";
  }
  return `${(mb / 1024).toFixed(1)} GB`;
}

function barColor(percent: number, warnAt = 80, critAt = 95): string {
  if (percent >= critAt) {
    return "bg-rose-500";
  }
  if (percent >= warnAt) {
    return "bg-amber-500";
  }
  return "bg-emerald-500";
}

export function HostResourcesBar({ resources }: HostResourcesBarProps) {
  if (!resources || !resources.available) {
    return null;
  }

  const cpuPct = Math.min(100, Math.max(0, resources.cpu_percent));
  const memPct = Math.min(100, Math.max(0, resources.memory_percent));
  const allocPct = Math.max(0, resources.running_allocated_percent ?? 0);

  return (
    <section aria-label="Host System Resources" className="space-y-2.5">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">Host CPU (All Processes)</span>
            <span className="font-mono font-semibold text-vp-text">{cpuPct.toFixed(1)}%</span>
          </div>
          <div
            role="progressbar"
            aria-label="Host CPU utilization"
            aria-valuenow={Math.round(cpuPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(cpuPct, 80, 95)}`}
              style={{ width: `${cpuPct}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            {resources.cpu_cores} CPU {resources.cpu_cores === 1 ? "core" : "cores"} available
          </p>
        </div>

        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">Host RAM (All Processes)</span>
            <span className="font-mono font-semibold text-vp-text">
              {formatGb(resources.memory_used_mb)} / {formatGb(resources.memory_total_mb)} (
              {memPct.toFixed(1)}%)
            </span>
          </div>
          <div
            role="progressbar"
            aria-label="Host RAM utilization"
            aria-valuenow={Math.round(memPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(memPct, 80, 95)}`}
              style={{ width: `${memPct}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            {formatGb(resources.memory_available_mb)} available on host
          </p>
        </div>

        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">MC Allocated RAM (Running)</span>
            <span className="font-mono font-semibold text-vp-text">
              {formatGb(resources.allocated_running_memory_mb)} /{" "}
              {formatGb(resources.memory_total_mb)}
              {resources.running_allocated_percent !== null
                ? ` (${resources.running_allocated_percent.toFixed(1)}%)`
                : ""}
            </span>
          </div>
          <div
            role="progressbar"
            aria-label="Running Minecraft RAM allocation"
            aria-valuenow={Math.min(100, Math.round(allocPct))}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(
                allocPct,
                resources.warning_threshold_percent,
                resources.confirm_threshold_percent,
              )}`}
              style={{ width: `${Math.min(100, allocPct)}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            Total configured across all servers: {formatGb(resources.allocated_total_memory_mb)}
          </p>
        </div>
      </div>

      {resources.overcommit_warning && (
        <div
          role="status"
          className={`rounded-xl border px-3.5 py-2.5 text-xs ${
            allocPct >= resources.confirm_threshold_percent
              ? "border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-200"
              : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
          }`}
        >
          <span className="font-semibold">RAM Overcommit Warning:</span> Running Minecraft servers
          are allocated{" "}
          <span className="font-mono font-semibold">
            {resources.allocated_running_memory_mb} MB ({allocPct.toFixed(1)}%)
          </span>{" "}
          of {resources.memory_total_mb} MB host RAM (threshold{" "}
          {resources.warning_threshold_percent}%).
        </div>
      )}
    </section>
  );
}
