import {
  type CSSProperties,
  useCallback,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { useI18n } from "../i18n/I18nContext";
import type { RuntimeState, ServerOverviewMetrics } from "../types/server";

interface ServerPlayersCellProps {
  runtimeState: RuntimeState;
  metrics?: ServerOverviewMetrics | null;
}

const MAX_TOOLTIP_NAMES = 20;

function detectPopoverHintMode(): "hint" | "auto" {
  if (typeof document === "undefined") return "auto";
  const probe = document.createElement("div");
  try {
    probe.setAttribute("popover", "hint");
    return (probe as HTMLElement & { popover?: string }).popover === "hint"
      ? "hint"
      : "auto";
  } catch {
    return "auto";
  }
}

const POPOVER_MODE = detectPopoverHintMode();

export function ServerPlayersCell({ runtimeState, metrics }: ServerPlayersCellProps) {
  const { t } = useI18n();
  const reactId = useId();
  const safeId = reactId.replace(/[^a-zA-Z0-9_-]/g, "");
  const tooltipId = `player-tooltip-${safeId}`;
  const anchorName = `--vp-player-tooltip-${safeId}`;

  const triggerRef = useRef<HTMLButtonElement>(null);
  const tooltipRef = useRef<HTMLDivElement>(null);
  const closeTimerRef = useRef<number | null>(null);
  const [open, setOpen] = useState(false);

  const supportsPopover =
    typeof HTMLElement !== "undefined" && Object.hasOwn(HTMLElement.prototype, "popover");

  const isRunning = runtimeState === "running";
  const online = isRunning ? (metrics?.players_online ?? null) : null;
  const max = isRunning ? (metrics?.players_max ?? null) : null;
  const names = isRunning ? (metrics?.online_players ?? []) : [];
  const hasTooltip = isRunning && online !== null && names.length > 0;

  const clearCloseTimer = useCallback(() => {
    if (closeTimerRef.current !== null) {
      window.clearTimeout(closeTimerRef.current);
      closeTimerRef.current = null;
    }
  }, []);

  const positionFallback = useCallback(() => {
    const trigger = triggerRef.current;
    const tip = tooltipRef.current;
    if (!trigger || !tip) return;
    if (typeof CSS !== "undefined" && CSS.supports("position-area: block-start")) {
      return;
    }
    const rect = trigger.getBoundingClientRect();
    const tipWidth = tip.offsetWidth || 160;
    const tipHeight = tip.offsetHeight || 64;
    const gap = 8;

    const centeredLeft = rect.left + rect.width / 2 - tipWidth / 2;
    const left = Math.max(8, Math.min(window.innerWidth - tipWidth - 8, centeredLeft));

    let top = rect.top - tipHeight - gap;
    if (top < 8) {
      top = Math.min(window.innerHeight - tipHeight - 8, rect.bottom + gap);
    }

    tip.style.left = `${left}px`;
    tip.style.top = `${top}px`;
  }, []);

  const showTip = useCallback(() => {
    clearCloseTimer();
    if (!hasTooltip) return;
    const tip = tooltipRef.current;
    if (supportsPopover && tip) {
      try {
        if (!tip.matches(":popover-open")) {
          tip.showPopover();
        }
      } catch {
        setOpen(true);
      }
    } else {
      setOpen(true);
    }
    requestAnimationFrame(positionFallback);
  }, [clearCloseTimer, hasTooltip, positionFallback, supportsPopover]);

  const scheduleClose = useCallback(() => {
    clearCloseTimer();
    closeTimerRef.current = window.setTimeout(() => {
      const tip = tooltipRef.current;
      if (supportsPopover && tip) {
        try {
          if (tip.matches(":popover-open")) {
            tip.hidePopover();
          }
        } catch {
          // Ignore if popover API unavailable
        }
      }
      setOpen(false);
    }, 150);
  }, [clearCloseTimer, supportsPopover]);

  useEffect(() => {
    const tip = tooltipRef.current;
    if (!hasTooltip || !tip || !supportsPopover) return;
    const onToggle = (e: Event) => {
      const te = e as ToggleEvent;
      const isNowOpen = te.newState === "open";
      setOpen(isNowOpen);
      if (isNowOpen) {
        requestAnimationFrame(positionFallback);
      }
    };
    tip.addEventListener("toggle", onToggle);
    return () => {
      tip.removeEventListener("toggle", onToggle);
      clearCloseTimer();
    };
  }, [hasTooltip, supportsPopover, positionFallback, clearCloseTimer]);

  useEffect(() => {
    if (!open) return;

    const handleReposition = () => positionFallback();
    window.addEventListener("resize", handleReposition);
    window.addEventListener("scroll", handleReposition, true);

    if (supportsPopover) {
      return () => {
        window.removeEventListener("resize", handleReposition);
        window.removeEventListener("scroll", handleReposition, true);
      };
    }

    const handleOutsidePointer = (event: PointerEvent) => {
      const target = event.target as Node | null;
      if (
        target &&
        !tooltipRef.current?.contains(target) &&
        !triggerRef.current?.contains(target)
      ) {
        setOpen(false);
      }
    };

    const handleEscape = (event: KeyboardEvent) => {
      if (event.key === "Escape") {
        setOpen(false);
        triggerRef.current?.focus();
      }
    };

    document.addEventListener("pointerdown", handleOutsidePointer);
    document.addEventListener("keydown", handleEscape);
    return () => {
      window.removeEventListener("resize", handleReposition);
      window.removeEventListener("scroll", handleReposition, true);
      document.removeEventListener("pointerdown", handleOutsidePointer);
      document.removeEventListener("keydown", handleEscape);
    };
  }, [open, supportsPopover, positionFallback]);

  if (!isRunning || online === null) {
    return <span className="font-mono text-xs text-vp-subtle">–</span>;
  }

  const label = `${online} / ${max ?? "—"}`;
  if (names.length === 0) {
    return <span className="font-mono text-xs text-vp-text-secondary">{label}</span>;
  }

  const visibleNames = names.slice(0, MAX_TOOLTIP_NAMES);
  const remaining = names.length - visibleNames.length;
  const triggerStyle = { anchorName } as CSSProperties;
  const tooltipStyle = {
    positionAnchor: anchorName,
    ...(supportsPopover ? {} : { display: open ? "block" : "none" }),
  } as CSSProperties;

  return (
    <span className="relative inline-flex items-center">
      <button
        ref={triggerRef}
        type="button"
        style={triggerStyle}
        popoverTarget={tooltipId}
        popoverTargetAction="show"
        aria-expanded={open}
        onClick={(e) => {
          e.stopPropagation();
          showTip();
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
        style={tooltipStyle}
        {...({ popover: POPOVER_MODE } as Record<string, string>)}
        onMouseEnter={clearCloseTimer}
        onMouseLeave={scheduleClose}
        onClick={(e) => e.stopPropagation()}
        className="vp-player-tooltip z-50 max-w-xs rounded-xl border border-vp-border-strong bg-vp-surface px-3 py-2 text-xs text-vp-text shadow-xl"
      >
        <p className="mb-1 text-[11px] font-semibold text-vp-muted">
          {t("dashboard.players_cell.online_title", { count: online })}
        </p>
        <ul className="space-y-0.5 font-mono text-xs text-vp-text-secondary">
          {visibleNames.map((playerName) => (
            <li key={playerName}>{playerName}</li>
          ))}
          {remaining > 0 && (
            <li className="text-vp-muted">
              {t("dashboard.players_cell.more", { count: remaining })}
            </li>
          )}
        </ul>
      </div>
    </span>
  );
}
