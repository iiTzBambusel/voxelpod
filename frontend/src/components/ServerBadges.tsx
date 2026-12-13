import type { ActiveOperation, RuntimeState } from "../types/server";

const STATE_STYLES: Record<RuntimeState, { label: string; classes: string }> = {
  running: {
    label: "Running",
    classes: "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30",
  },
  starting: {
    label: "Starting",
    classes: "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30",
  },
  stopping: {
    label: "Stopping",
    classes: "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30",
  },
  stopped: {
    label: "Stopped",
    classes: "bg-slate-700/60 text-slate-300 ring-1 ring-slate-600/60",
  },
  not_created: {
    label: "Not created",
    classes: "bg-slate-800 text-slate-400 ring-1 ring-slate-700",
  },
  crashed: {
    label: "Crashed",
    classes: "bg-rose-500/15 text-rose-300 ring-1 ring-rose-500/30",
  },
  error: {
    label: "Error",
    classes: "bg-rose-500/20 text-rose-200 ring-1 ring-rose-500/40",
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
}: {
  state: RuntimeState;
  health?: string | null;
}) {
  const style = STATE_STYLES[state] ?? STATE_STYLES.error;
  const suffix = state === "starting" && health === "starting" ? " (healthcheck)" : "";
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
    <span className="inline-flex items-center gap-1.5 rounded-full bg-sky-500/15 px-2.5 py-0.5 text-xs font-medium text-sky-300 ring-1 ring-sky-500/30">
      <span className="h-1.5 w-1.5 animate-ping rounded-full bg-sky-400" />
      {OPERATION_LABELS[operation] ?? operation}
    </span>
  );
}
