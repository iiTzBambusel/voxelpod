import { useEffect, useId, useRef, useState } from "react";
import type { RuntimeState, ServerOverviewMetrics } from "../types/server";

interface ServerPlayersCellProps {
  runtimeState: RuntimeState;
  metrics?: ServerOverviewMetrics | null;
}

const MAX_TOOLTIP_NAMES = 20;

export function ServerPlayersCell({ runtimeState, metrics }: ServerPlayersCellProps) {
  const tooltipId = useId();
  const triggerRef = useRef<HTMLButtonElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [open, setOpen] = useState(false);

  const isRunning = runtimeState === "running";
  const online = isRunning ? metrics?.players_online ?? null : null;
  const max = isRunning ? metrics?.players_max ?? null : null;
  const names = isRunning ? (metrics?.online_players ?? []) : [];

  const clearCloseTimer = () => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  };

  const positionFallback = () => {
    const trigger = triggerRef.current;
    const tip = tooltipRef.current;
    if (!trigger || !tip) return;
    if (typeof CSS !== "undefined" && CSS.supports?.("position-area", "block-start")) {
      return;
    }
    const rect = trigger.getBoundingClientRect();
    tip.style.left = `${Math.max(8, Math.min(window.innerWidth - 220, rect.left))}px`;
    tip.style.top = `${Math.max(8, rect.top - 8)}px`;
    tip.style.transform = "translateY(-100%)";
  };

  const showTip = () => {
    clearCloseTimer();
    const tip = tooltipRef.current;
    if (!tip || names.length === 0) return;
    positionFallback();
    try {
      if (!tip.matches(":popover-open")) {
        tip.showPopover();
      }
      setOpen(true);
    } catch {
      setOpen(true);
    }
  };

  const scheduleClose = () => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      const tip = tooltipRef.current;
      if (!tip) return;
      try {
        if (tip.matches(":popover-open")) {
          tip.hidePopover();
        }
      } catch {
        // Ignore if popover API unavailable
      }
      setOpen(false);
    }, 120);
  };

  useEffect(() => {
    const tip = tooltipRef.current;
    if (!tip) return;
    const onToggle = (e: Event) => {
      const te = e as ToggleEvent;
      setOpen(te.newState === "open");
    };
    tip.addEventListener("toggle", onToggle);
    return () => {
      tip.removeEventListener("toggle", onToggle);
      clearCloseTimer();
    };
  }, []);

  if (!isRunning || online === null) {
    return <span className="font-mono text-xs text-vp-subtle">–</span>;
  }

  const label = `${online} / ${max ?? "—"}`;
  if (names.length === 0) {
    return <span className="font-mono text-xs text-vp-text-secondary">{label}</span>;
  }

  const visibleNames = names.slice(0, MAX_TOOLTIP_NAMES);
  const remaining = names.length - visibleNames.length;

  return (
    <span className="relative inline-flex items-center">
      <button
        ref={triggerRef}
        type="button"
        popoverTarget={tooltipId}
        popoverTargetAction="show"
        aria-describedby={tooltipId}
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          if (open) {
            scheduleClose();
          } else {
            showTip();
          }
        }}
        onMouseEnter={showTip}
        onMouseLeave={scheduleClose}
        onFocus={showTip}
        onBlur={scheduleClose}
        className="cursor-pointer rounded px-1 py-0.5 font-mono text-xs font-medium text-vp-text underline decoration-vp-border-strong decoration-dotted underline-offset-4 hover:text-vp-accent focus:outline-none focus-visible:ring-2 focus-visible:ring-vp-accent"
      >
        {label}
      </button>

      <div
        ref={tooltipRef}
        id={tooltipId}
        role="tooltip"
        {...({ popover: "hint" } as Record<string, string>)}
        onMouseEnter={clearCloseTimer}
        onMouseLeave={scheduleClose}
        onClick={(e) => e.stopPropagation()}
        className="vp-player-tooltip z-50 max-w-xs rounded-xl border border-vp-border-strong bg-vp-surface px-3 py-2 text-xs text-vp-text shadow-xl"
      >
        <p className="mb-1 text-[11px] font-semibold text-vp-muted">
          Online Players ({online})
        </p>
        <ul className="space-y-0.5 font-mono text-xs text-vp-text-secondary">
          {visibleNames.map((playerName) => (
            <li key={playerName}>{playerName}</li>
          ))}
          {remaining > 0 && <li className="text-vp-muted">+{remaining} more</li>}
        </ul>
      </div>
    </span>
  );
}
