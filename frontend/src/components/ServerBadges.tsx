import { useI18n } from "../i18n/I18nContext";
import type { ActiveOperation, CrashCauseCode, RuntimeState } from "../types/server";

const STATE_STYLES: Record<
  RuntimeState,
  {
    labelKey:
      | "common.states.running"
      | "common.states.starting"
      | "common.states.stopping"
      | "common.states.stopped"
      | "common.states.not_created"
      | "common.states.crashed"
      | "common.states.error";
    classes: string;
  }
> = {
  running: {
    labelKey: "common.states.running",
    classes:
      "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30",
  },
  starting: {
    labelKey: "common.states.starting",
    classes:
      "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
  },
  stopping: {
    labelKey: "common.states.stopping",
    classes:
      "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30",
  },
  stopped: {
    labelKey: "common.states.stopped",
    classes:
      "bg-vp-elevated text-vp-text-secondary ring-1 ring-vp-border-strong",
  },
  not_created: {
    labelKey: "common.states.not_created",
    classes:
      "bg-vp-surface-muted text-vp-muted ring-1 ring-vp-border-strong",
  },
  crashed: {
    labelKey: "common.states.crashed",
    classes:
      "bg-rose-500/12 text-rose-700 ring-1 ring-rose-500/35 dark:bg-rose-500/15 dark:text-rose-300 dark:ring-rose-500/30",
  },
  error: {
    labelKey: "common.states.error",
    classes:
      "bg-rose-500/15 text-rose-700 ring-1 ring-rose-500/40 dark:bg-rose-500/20 dark:text-rose-200 dark:ring-rose-500/40",
  },
};

const OPERATION_LABEL_KEYS: Record<Exclude<ActiveOperation, "none">, string> = {
  creating: "common.operations.creating",
  recreating: "common.operations.recreating",
  backing_up: "common.operations.backing_up",
  restoring: "common.operations.restoring",
  deleting: "common.operations.deleting",
  managing_mods: "common.operations.managing_mods",
  managing_datapacks: "common.operations.managing_datapacks",
};

export function RuntimeStateBadge({
  state,
  health,
  oomKilled,
  crashCause,
}: {
  state: RuntimeState;
  health?: string | null;
  oomKilled?: boolean;
  crashCause?: CrashCauseCode | null;
}) {
  const { t } = useI18n();
  const style = STATE_STYLES[state] ?? STATE_STYLES.error;
  let suffix = "";
  if (state === "starting" && health === "starting") {
    suffix = t("common.states.healthcheck_suffix");
  } else if (state === "crashed") {
    if (crashCause && crashCause !== "unknown") {
      suffix = ` (${t(`common.states.crash_causes.${crashCause}`)})`;
    } else if (oomKilled) {
      suffix = t("common.states.oom_killed_suffix");
    }
  }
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
      {t(style.labelKey)}
      {suffix}
    </span>
  );
}

export function OperationBadge({ operation }: { operation: ActiveOperation }) {
  const { t } = useI18n();
  if (operation === "none") {
    return null;
  }
  const labelKey = OPERATION_LABEL_KEYS[operation];
  return (
    <span className="inline-flex items-center gap-1.5 rounded-full bg-vp-accent-soft px-2.5 py-0.5 text-xs font-medium text-vp-accent ring-1 ring-vp-accent/35">
      <span className="h-1.5 w-1.5 animate-ping rounded-full bg-vp-accent" />
      {labelKey ? t(labelKey) : operation}
    </span>
  );
}
