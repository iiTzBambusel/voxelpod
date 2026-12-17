import type { HostMemorySummary } from "../types/server";

interface RamOvercommitNoticeProps {
  hostMemory?: HostMemorySummary | null;
  additionalMemoryMb: number;
}

export function RamOvercommitNotice({
  hostMemory,
  additionalMemoryMb,
}: RamOvercommitNoticeProps) {
  if (!hostMemory?.host_total_memory_mb || hostMemory.host_total_memory_mb <= 0) {
    return null;
  }

  const projectedMb = Math.max(0, hostMemory.allocated_running_memory_mb + additionalMemoryMb);
  const projectedPct = Math.round((projectedMb / hostMemory.host_total_memory_mb) * 1000) / 10;
  if (projectedPct < hostMemory.warning_threshold_percent) {
    return null;
  }

  const isCritical = projectedPct >= hostMemory.confirm_threshold_percent;

  return (
    <div
      role="status"
      className={`rounded-xl border p-3 text-xs ${
        isCritical
          ? "border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-200"
          : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
      }`}
    >
      <span className="font-semibold">
        {isCritical ? "High RAM Overcommit Warning:" : "RAM Allocation Warning:"}
      </span>{" "}
      Projected running Minecraft RAM is{" "}
      <span className="font-mono font-semibold">
        {projectedMb} MB / {hostMemory.host_total_memory_mb} MB ({projectedPct}%)
      </span>
      . Exceeding available host memory can cause out-of-memory (OOM) container crashes.
    </div>
  );
}
