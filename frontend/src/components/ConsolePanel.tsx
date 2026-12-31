import {
  useCallback,
  useEffect,
  useLayoutEffect,
  useRef,
  useState,
  type FormEvent,
  type KeyboardEvent,
  type TouchEvent,
  type WheelEvent,
} from "react";
import { buildConsoleWsUrl, sendServerCommand } from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type { ActiveOperation, CrashCauseCode, JvmFlagsPreset, RuntimeState } from "../types/server";
import { parseConsoleLine } from "../utils/ansi";

interface ConsoleEntry {
  id: number;
  kind: "log" | "command" | "rcon" | "info";
  text: string;
}

interface StatusEventPayload {
  type: "status";
  server_id: string;
  container_id: string | null;
  runtime_state: RuntimeState;
  runtime_health: string | null;
  last_exit_code: number | null;
  last_error: string | null;
  active_operation: ActiveOperation;
  detected_mc_version: string | null;
  jvm_flags_preset?: JvmFlagsPreset;
  use_aikar_flags?: boolean;
  pre_upgrade_backup_failed?: boolean;
  last_oom_killed?: boolean;
  last_crash_cause?: CrashCauseCode | null;
  last_crash_at?: string | null;
}

interface ConsolePanelProps {
  serverId: string;
  runtimeState: RuntimeState;
  activeOperation: ActiveOperation;
  crashCount?: number;
  onOpenCrashDiagnostics?: () => void;
  onStatusPush?: (payload: StatusEventPayload) => void;
  onServerDeleted?: () => void;
}

const MAX_LINES = 2000;
const TERMINAL_WS_CLOSE_CODES = new Set([1008, 4401, 4404]);

export function ConsolePanel({
  serverId,
  runtimeState,
  activeOperation,
  crashCount = 0,
  onOpenCrashDiagnostics,
  onStatusPush,
  onServerDeleted,
}: ConsolePanelProps) {
  const { t } = useI18n();
  const [entries, setEntries] = useState<ConsoleEntry[]>([]);
  const [wsState, setWsState] = useState<"connecting" | "connected" | "disconnected">(
    "connecting",
  );
  const [autoScroll, setAutoScroll] = useState(true);
  const [command, setCommand] = useState("");
  const [sending, setSending] = useState(false);
  const [commandError, setCommandError] = useState<string | null>(null);

  const nextIdRef = useRef(1);
  const logContainerRef = useRef<HTMLDivElement>(null);
  const autoScrollRef = useRef(true);
  const programmaticScrollRef = useRef(false);
  const programmaticRafRef = useRef<number | null>(null);
  const lastScrollTopRef = useRef(0);
  const lastTouchYRef = useRef<number | null>(null);
  const historyRef = useRef<string[]>([]);
  const historyIndexRef = useRef(-1);

  const onStatusPushRef = useRef(onStatusPush);
  const onServerDeletedRef = useRef(onServerDeleted);
  const tRef = useRef(t);
  onStatusPushRef.current = onStatusPush;
  onServerDeletedRef.current = onServerDeleted;
  tRef.current = t;

  const setAutoScrollState = useCallback((next: boolean) => {
    autoScrollRef.current = next;
    setAutoScroll(next);
  }, []);

  const scrollToBottomProgrammatically = useCallback(() => {
    const container = logContainerRef.current;
    if (!container) {
      return;
    }
    programmaticScrollRef.current = true;
    container.scrollTop = container.scrollHeight;
    lastScrollTopRef.current = container.scrollTop;
    if (programmaticRafRef.current !== null) {
      window.cancelAnimationFrame(programmaticRafRef.current);
    }
    programmaticRafRef.current = window.requestAnimationFrame(() => {
      programmaticScrollRef.current = false;
      programmaticRafRef.current = null;
    });
  }, []);

  useEffect(() => {
    return () => {
      if (programmaticRafRef.current !== null) {
        window.cancelAnimationFrame(programmaticRafRef.current);
      }
    };
  }, []);

  function appendEntry(kind: ConsoleEntry["kind"], text: string) {
    setEntries((prev) => {
      const next = [...prev, { id: nextIdRef.current++, kind, text }];
      return next.length > MAX_LINES ? next.slice(next.length - MAX_LINES) : next;
    });
  }

  useEffect(() => {
    let closedByEffect = false;
    let socket: WebSocket | null = null;
    let reconnectTimer: number | null = null;
    let attempt = 0;

    setEntries([]);
    setWsState("connecting");
    setAutoScrollState(true);

    function connect() {
      if (closedByEffect) {
        return;
      }
      setWsState("connecting");
      const ws = new WebSocket(buildConsoleWsUrl(serverId));
      socket = ws;

      ws.onopen = () => {
        attempt = 0;
        setWsState("connected");
      };

      ws.onmessage = (event: MessageEvent<string>) => {
        try {
          const payload = JSON.parse(event.data) as Record<string, unknown>;
          const msgType = payload.type;
          if (msgType === "log" && typeof payload.line === "string") {
            appendEntry("log", payload.line);
          } else if (msgType === "info" && typeof payload.message === "string") {
            appendEntry("info", payload.message);
          } else if (msgType === "status") {
            onStatusPushRef.current?.(payload as unknown as StatusEventPayload);
          } else if (msgType === "deleted") {
            onServerDeletedRef.current?.();
          }
        } catch {
          // Ignore malformed frames.
        }
      };

      ws.onclose = (closeEvent) => {
        if (closedByEffect) {
          return;
        }
        setWsState("disconnected");
        if (TERMINAL_WS_CLOSE_CODES.has(closeEvent.code)) {
          if (closeEvent.code === 4401) {
            appendEntry("info", tRef.current("server.console.ws_closed_4401"));
          } else if (closeEvent.code === 4404) {
            appendEntry("info", tRef.current("server.console.ws_closed_4404"));
          } else if (closeEvent.code === 1008) {
            appendEntry("info", tRef.current("server.console.ws_closed_1008"));
          }
          return;
        }
        const delayMs = Math.min(1000 * 2 ** attempt, 15000);
        attempt += 1;
        reconnectTimer = window.setTimeout(connect, delayMs);
      };
    }

    connect();

    return () => {
      closedByEffect = true;
      if (reconnectTimer !== null) {
        window.clearTimeout(reconnectTimer);
      }
      if (socket && socket.readyState <= WebSocket.OPEN) {
        socket.close();
      }
    };
  }, [serverId, setAutoScrollState]);

  useLayoutEffect(() => {
    if (autoScrollRef.current) {
      scrollToBottomProgrammatically();
    }
  }, [entries, autoScroll, scrollToBottomProgrammatically]);

  function handleScroll() {
    const container = logContainerRef.current;
    if (!container) {
      return;
    }
    const currentTop = container.scrollTop;
    const distanceFromBottom =
      container.scrollHeight - currentTop - container.clientHeight;

    if (programmaticScrollRef.current) {
      lastScrollTopRef.current = currentTop;
      return;
    }

    if (autoScrollRef.current) {
      if (currentTop < lastScrollTopRef.current - 2 && distanceFromBottom > 20) {
        setAutoScrollState(false);
      }
    } else if (distanceFromBottom <= 16) {
      setAutoScrollState(true);
    }

    lastScrollTopRef.current = currentTop;
  }

  function handleWheel(event: WheelEvent<HTMLDivElement>) {
    const container = logContainerRef.current;
    if (
      event.deltaY < 0 &&
      autoScrollRef.current &&
      container &&
      container.scrollHeight > container.clientHeight
    ) {
      setAutoScrollState(false);
    }
  }

  function handleTouchStart(event: TouchEvent<HTMLDivElement>) {
    lastTouchYRef.current = event.touches[0]?.clientY ?? null;
  }

  function handleTouchMove(event: TouchEvent<HTMLDivElement>) {
    const container = logContainerRef.current;
    const currentY = event.touches[0]?.clientY;
    if (
      currentY !== undefined &&
      lastTouchYRef.current !== null &&
      currentY > lastTouchYRef.current + 6 &&
      autoScrollRef.current &&
      container &&
      container.scrollHeight > container.clientHeight
    ) {
      setAutoScrollState(false);
    }
    if (currentY !== undefined) {
      lastTouchYRef.current = currentY;
    }
  }

  function jumpToBottom() {
    setAutoScrollState(true);
    scrollToBottomProgrammatically();
  }

  const canSendRcon =
    activeOperation === "none" &&
    (runtimeState === "running" || runtimeState === "starting");

  async function handleCommandSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const trimmed = command.trim();
    if (!trimmed || !canSendRcon) {
      return;
    }

    setSending(true);
    setCommandError(null);
    appendEntry("command", `> ${trimmed}`);
    historyRef.current = [trimmed, ...historyRef.current.slice(0, 49)];
    historyIndexRef.current = -1;
    setCommand("");

    try {
      const result = await sendServerCommand(serverId, trimmed);
      const reply = result.output.trim() || t("server.console.no_output");
      for (const line of reply.split(/\r?\n/)) {
        appendEntry("rcon", line);
      }
    } catch (err) {
      setCommandError(translateApiError(err, t, "server.console.rcon_error"));
    } finally {
      setSending(false);
    }
  }

  function handleKeyDown(event: KeyboardEvent<HTMLInputElement>) {
    const history = historyRef.current;
    if (history.length === 0) {
      return;
    }
    if (event.key === "ArrowUp") {
      event.preventDefault();
      const nextIndex = Math.min(historyIndexRef.current + 1, history.length - 1);
      historyIndexRef.current = nextIndex;
      setCommand(history[nextIndex]);
    } else if (event.key === "ArrowDown") {
      event.preventDefault();
      const nextIndex = historyIndexRef.current - 1;
      if (nextIndex < 0) {
        historyIndexRef.current = -1;
        setCommand("");
      } else {
        historyIndexRef.current = nextIndex;
        setCommand(history[nextIndex]);
      }
    }
  }

  return (
    <section className="rounded-2xl border border-vp-border bg-vp-surface p-4 shadow-xl">
      <div className="flex flex-wrap items-center justify-between gap-3 pb-3">
        <div className="flex items-center gap-3">
          <h2 className="text-sm font-semibold text-vp-text">{t("server.console.title")}</h2>
          <span
            className={`inline-flex items-center gap-1.5 rounded-full px-2 py-0.5 text-xs font-medium ${
              wsState === "connected"
                ? "bg-emerald-500/12 text-emerald-700 dark:bg-emerald-500/15 dark:text-emerald-300"
                : wsState === "connecting"
                  ? "bg-amber-500/12 text-amber-800 dark:bg-amber-500/15 dark:text-amber-300"
                  : "bg-vp-elevated text-vp-text-secondary"
            }`}
          >
            <span
              className={`h-1.5 w-1.5 rounded-full ${
                wsState === "connected"
                  ? "bg-emerald-500 dark:bg-emerald-400"
                  : wsState === "connecting"
                    ? "animate-pulse bg-amber-500 dark:bg-amber-400"
                    : "bg-slate-400"
              }`}
            />
            {wsState === "connected"
              ? t("server.console.ws_connected")
              : wsState === "connecting"
                ? t("server.console.ws_connecting")
                : t("server.console.ws_disconnected")}
          </span>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {onOpenCrashDiagnostics && (crashCount > 0 || runtimeState === "crashed") && (
            <button
              type="button"
              onClick={onOpenCrashDiagnostics}
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-500/20 dark:text-rose-200"
            >
              {t("server.console.crash_reports_button", { count: crashCount })}
            </button>
          )}
          {autoScroll ? (
            <button
              type="button"
              onClick={() => setAutoScrollState(false)}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
            >
              {t("server.console.autoscroll_on")}
            </button>
          ) : (
            <button
              type="button"
              onClick={jumpToBottom}
              className="rounded-lg border border-vp-accent/40 bg-vp-accent-soft px-2.5 py-1 text-xs font-medium text-vp-accent hover:bg-vp-accent/25"
            >
              {t("server.console.autoscroll_off")}
            </button>
          )}
          <button
            type="button"
            onClick={() => setEntries([])}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("server.console.clear")}
          </button>
        </div>
      </div>

      {/* Terminal viewport intentionally stays dark in both Light and Dark themes for Minecraft log legibility */}
      <div
        ref={logContainerRef}
        onScroll={handleScroll}
        onWheel={handleWheel}
        onTouchStart={handleTouchStart}
        onTouchMove={handleTouchMove}
        className="vp-terminal-scroll h-96 overflow-y-auto rounded-xl border border-slate-800 bg-[#0B0F19] p-3 font-mono text-xs leading-5 text-slate-100"
      >
        {entries.length === 0 ? (
          <p className="text-slate-400">{t("server.console.waiting")}</p>
        ) : (
          entries.map((entry) => (
            <div
              key={entry.id}
              className={`whitespace-pre-wrap break-words ${
                entry.kind === "command"
                  ? "text-sky-300"
                  : entry.kind === "rcon"
                    ? "text-emerald-300"
                    : entry.kind === "info"
                      ? "text-amber-300"
                      : ""
              }`}
            >
              {entry.kind === "log"
                ? parseConsoleLine(entry.text).map((seg, idx) => (
                    <span
                      key={idx}
                      className={`${seg.colorClass}${seg.bold ? " font-bold" : ""}${
                        seg.italic ? " italic" : ""
                      }${seg.underline ? " underline" : ""}`}
                    >
                      {seg.text}
                    </span>
                  ))
                : entry.text}
            </div>
          ))
        )}
      </div>

      {commandError && (
        <div
          role="alert"
          className="mt-3 rounded-lg border border-rose-500/35 bg-rose-500/10 px-3 py-2 text-xs text-rose-700 dark:text-rose-200"
        >
          {commandError}
        </div>
      )}

      <form autoComplete="off" onSubmit={(e) => void handleCommandSubmit(e)} className="mt-3 flex gap-2">
        <input
          type="text"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-label={t("server.console.input_aria")}
          value={command}
          disabled={!canSendRcon || sending}
          onKeyDown={handleKeyDown}
          onChange={(e) => setCommand(e.target.value)}
          placeholder={
            canSendRcon
              ? t("server.console.input_placeholder_ready")
              : t("server.console.input_placeholder_stopped")
          }
          className="flex-1 rounded-lg border border-slate-700 bg-[#0B0F19] px-3 py-2 font-mono text-sm text-slate-100 placeholder-slate-500 focus:border-vp-accent focus:outline-none disabled:opacity-50"
        />
        <button
          type="submit"
          disabled={!canSendRcon || sending || !command.trim()}
          className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
        >
          {sending ? t("server.console.sending") : t("server.console.send")}
        </button>
      </form>
    </section>
  );
}
