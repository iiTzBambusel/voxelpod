import type { ActiveOperation, RuntimeState } from "../types/server";

const STATE_STYLES: Record<RuntimeState, { label: string; classes: string }> = {
  running: {
    label: "Running",
    classes:
      "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
  },
  starting: {
    label: "Starting",
    classes:
      "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
  },
  stopping: {
    label: "Stopping",
    classes:
      "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
  },
  stopped: {
    label: "Stopped",
    classes:
      "bg-vp-elevated text-vp-text-secondary ring-1 ring-vp-border-strong",
  },
  not_created: {
    label: "Not created",
    classes:
      "bg-vp-surface-muted text-vp-muted ring-1 ring-vp-border-strong",
  },
  crashed: {
    label: "Crashed",
    classes:
      "bg-rose-500/12 text-rose-700 ring-1 ring-rose-500/35 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
  },
  error: {
    label: "Error",
    classes:
      "bg-rose-500/15 text-rose-700 ring-1 ring-rose-500/40 dark:bg-rose-500/20 dark:text-rose-200 dark:ring-rose-500/40",
  },
};

const OPERATION_LABELS: Record<ActiveOperation, string> = {
  none: "",
  creating: "Creating...",
  recreating: "Recreating...",
  backing_up: "Backing up...",
  restoring: "Restoring...",
  deleting: "Deleting...",
};

export function RuntimeStateBadge({
  state,
  health,
  oomKilled,
}: {
  state: RuntimeState;
  health?: string | null;
  oomKilled?: boolean;
}) {
  const style = STATE_STYLES[state] ?? STATE_STYLES.error;
  const suffix =
    state === "starting" && health === "starting"
      ? " (healthcheck)"
      : state === "crashed" && oomKilled
        ? " (OOMKilled)"
        : "";
  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${style.classes}`}
    >
      <span
        className={`h-1.5 w-1.5 rounded-full ${
          state === "running"
            ? "bg-emerald-400"
            : state === "starting" || state === "stopping"
              ? "animate-pulse bg-amber-400"
              : state === "crashed" || state === "error"
                ? "bg-rose-400"
                : "bg-slate-400"
        }`}
      />
      {style.label}
      {suffix}
    </span>
  );
}

export function OperationBadge({ operation }: { operation: ActiveOperation }) {
  if (operation === "none") {
    return null;
  }
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-vp-accent-soft px-2.5 py-0.5 text-xs font-medium text-vp-accent ring-1 ring-vp-accent/35">
      <span className="h-1.5 w-1.5 animate-ping rounded-full bg-vp-accent" />
      {OPERATION_LABELS[operation] ?? operation}
    </span>
  );
}
