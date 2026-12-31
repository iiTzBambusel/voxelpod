import {
  useCallback,
  useEffect,
  useRef,
  useState,
  type KeyboardEvent as ReactKeyboardEvent,
  type PointerEvent as ReactPointerEvent,
} from "react";
import {
  fetchHostResources,
  fetchServerMeta,
  fetchServerMetrics,
  listServers,
  reorderServers,
  restartServer,
  startServer,
  stopServer,
} from "../api/servers";
import { CreateServerModal } from "../components/CreateServerModal";
import { HostResourcesBar } from "../components/HostResourcesBar";
import { ImportServerModal } from "../components/ImportServerModal";
import { OperationBadge, RuntimeStateBadge } from "../components/ServerBadges";
import { ServerPlayersCell } from "../components/ServerPlayersCell";
import { ServerRamCell } from "../components/ServerRamCell";
import { StartOvercommitModal } from "../components/StartOvercommitModal";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type {
  HostResourcesResponse,
  ListServersParams,
  Server,
  ServerListResponse,
  ServerMetaResponse,
  ServerOverviewMetrics,
} from "../types/server";
import { formatBytes, formatServerType, resolveDisplayVersion } from "../utils/format";

interface DashboardPageProps {
  onOpenServer: (serverId: string) => void;
  onOpenSettings: () => void;
}

const STATUS_FILTERS: Array<{
  key: string;
  labelKey:
    | "dashboard.filters.all"
    | "dashboard.filters.running"
    | "dashboard.filters.starting"
    | "dashboard.filters.stopped"
    | "dashboard.filters.crashed"
    | "dashboard.filters.error";
}> = [
  { key: "", labelKey: "dashboard.filters.all" },
  { key: "running", labelKey: "dashboard.filters.running" },
  { key: "starting", labelKey: "dashboard.filters.starting" },
  { key: "stopped", labelKey: "dashboard.filters.stopped" },
  { key: "crashed", labelKey: "dashboard.filters.crashed" },
  { key: "error", labelKey: "dashboard.filters.error" },
];

function arrayMove<T>(items: T[], fromIndex: number, toIndex: number): T[] {
  const copy = [...items];
  const [moved] = copy.splice(fromIndex, 1);
  if (moved === undefined) return copy;
  copy.splice(toIndex, 0, moved);
  return copy;
}

export function DashboardPage({ onOpenServer, onOpenSettings }: DashboardPageProps) {
  const { locale, t, formatNumber } = useI18n();
  const [data, setData] = useState<ServerListResponse | null>(null);
  const [metricsByServer, setMetricsByServer] = useState<Record<string, ServerOverviewMetrics>>({});
  const [meta, setMeta] = useState<ServerMetaResponse | null>(null);
  const [hostResources, setHostResources] = useState<HostResourcesResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [actionBusyId, setActionBusyId] = useState<string | null>(null);
  const [overcommitPrompt, setOvercommitPrompt] = useState<{
    server: Server;
    projectedMb: number;
    hostTotalMb: number;
    projectedPercent: number;
  } | null>(null);

  const [search, setSearch] = useState("");
  const [statusFilter, setStatusFilter] = useState("");
  const [typeFilter, setTypeFilter] = useState("");
  const [sort, setSort] = useState<NonNullable<ListServersParams["sort"]>>("custom");
  const [order, setOrder] = useState<NonNullable<ListServersParams["order"]>>("asc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

  // Drag & Drop / Keyboard reorder state
  const [draggingId, setDraggingId] = useState<string | null>(null);
  const [dropIndicatorRect, setDropIndicatorRect] = useState<{
    left: number;
    top: number;
    width: number;
  } | null>(null);
  const [keyboardGrabbedId, setKeyboardGrabbedId] = useState<string | null>(null);
  const [liveAnnouncement, setLiveAnnouncement] = useState("");

  const isDraggingRef = useRef(false);
  const rowRefs = useRef<Record<string, HTMLTableRowElement | null>>({});
  const handleRefs = useRef<Record<string, HTMLButtonElement | null>>({});
  const dragSessionRef = useRef<{
    serverId: string;
    pointerId: number;
    handleEl: HTMLButtonElement;
    sourceIndex: number;
    targetIndex: number;
  } | null>(null);
  const keyboardOriginalOrderRef = useRef<Server[] | null>(null);

  const loadServers = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const res = await listServers({
          search,
          status: statusFilter || undefined,
          mc_type: typeFilter || undefined,
          sort,
          order,
          page: sort === "custom" ? 1 : page,
          page_size: sort === "custom" ? 500 : pageSize,
        });
        setData(res);
        setError(null);
      } catch (err) {
        setError(translateApiError(err, t, "dashboard.errors.load_servers"));
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [search, statusFilter, typeFilter, sort, order, page, pageSize, t],
  );

  const loadMetrics = useCallback(async () => {
    try {
      const res = await fetchServerMetrics();
      setMetricsByServer(res.items);
    } catch {
      // Non-fatal; cells fall back cleanly to configured limits/dashes.
    }
  }, []);

  const loadMeta = useCallback(async () => {
    try {
      const m = await fetchServerMeta();
      setMeta(m);
    } catch {
      // Non-fatal; CreateServerModal has safe defaults.
    }
  }, []);

  const loadHostResources = useCallback(async () => {
    try {
      const res = await fetchHostResources();
      setHostResources(res);
    } catch {
      // Non-fatal; host resources bar hides cleanly if unavailable.
    }
  }, []);

  useEffect(() => {
    void loadServers(false);
  }, [loadServers]);

  useEffect(() => {
    void loadMeta();
    void loadHostResources();
    void loadMetrics();
  }, [loadMeta, loadHostResources, loadMetrics]);

  useEffect(() => {
    const interval = window.setInterval(() => {
      if (!document.hidden && !isDraggingRef.current) {
        void loadServers(true);
        void loadHostResources();
        void loadMetrics();
      }
    }, 5000);
    return () => window.clearInterval(interval);
  }, [loadServers, loadHostResources, loadMetrics]);

  const commitOrder = useCallback(
    async (nextItems: Server[], previousItems: Server[]) => {
      setData((prev) => (prev ? { ...prev, items: nextItems } : prev));
      try {
        await reorderServers(nextItems.map((srv) => srv.id));
        setError(null);
      } catch (err) {
        setData((prev) => (prev ? { ...prev, items: previousItems } : prev));
        setError(translateApiError(err, t, "dashboard.errors.save_order"));
      }
    },
    [t],
  );

  const cleanupPointerDrag = useCallback(() => {
    const session = dragSessionRef.current;
    if (session) {
      try {
        if (session.handleEl.hasPointerCapture(session.pointerId)) {
          session.handleEl.releasePointerCapture(session.pointerId);
        }
      } catch {
        // Ignore if pointer capture already ended
      }
    }
    dragSessionRef.current = null;
    isDraggingRef.current = false;
    setDraggingId(null);
    setDropIndicatorRect(null);
    document.documentElement.classList.remove("vp-dragging");
  }, []);

  useEffect(() => {
    return () => {
      document.documentElement.classList.remove("vp-dragging");
    };
  }, []);

  const canReorder =
    sort === "custom" &&
    !search.trim() &&
    !statusFilter &&
    !typeFilter &&
    (data?.items.length ?? 0) > 1;

  function computeDropSpot(clientY: number, items: Server[], sourceIndex: number): {
    targetIndex: number;
    rect: { left: number; top: number; width: number } | null;
  } {
    let insertBefore = items.length;
    for (let i = 0; i < items.length; i++) {
      const row = rowRefs.current[items[i].id];
      if (!row) continue;
      const box = row.getBoundingClientRect();
      const midpoint = box.top + box.height / 2;
      if (clientY < midpoint) {
        insertBefore = i;
        break;
      }
    }

    const targetIndex = insertBefore > sourceIndex ? insertBefore - 1 : insertBefore;
    if (targetIndex === sourceIndex) {
      return { targetIndex, rect: null };
    }

    if (insertBefore < items.length) {
      const refRow = rowRefs.current[items[insertBefore].id];
      if (refRow) {
        const box = refRow.getBoundingClientRect();
        return { targetIndex, rect: { left: box.left, top: box.top, width: box.width } };
      }
    }
    const lastRow = rowRefs.current[items[items.length - 1].id];
    if (lastRow) {
      const box = lastRow.getBoundingClientRect();
      return { targetIndex, rect: { left: box.left, top: box.bottom, width: box.width } };
    }
    return { targetIndex, rect: null };
  }

  function handleDragPointerDown(
    event: ReactPointerEvent<HTMLButtonElement>,
    serverId: string,
    index: number,
  ) {
    if (!canReorder || event.button !== 0 || !data) return;
    event.preventDefault();
    event.stopPropagation();

    const handleEl = event.currentTarget;
    try {
      handleEl.setPointerCapture(event.pointerId);
    } catch {
      // Ignore on unsupported synthetic events
    }

    dragSessionRef.current = {
      serverId,
      pointerId: event.pointerId,
      handleEl,
      sourceIndex: index,
      targetIndex: index,
    };
    isDraggingRef.current = true;
    setDraggingId(serverId);
    setKeyboardGrabbedId(null);
    document.documentElement.classList.add("vp-dragging");
  }

  function handleDragPointerMove(event: ReactPointerEvent<HTMLButtonElement>) {
    const session = dragSessionRef.current;
    if (!session || event.pointerId !== session.pointerId || !data) return;
    const { targetIndex, rect } = computeDropSpot(event.clientY, data.items, session.sourceIndex);
    session.targetIndex = targetIndex;
    setDropIndicatorRect(rect);
  }

  function handleDragPointerUp(event: ReactPointerEvent<HTMLButtonElement>) {
    const session = dragSessionRef.current;
    if (!session || event.pointerId !== session.pointerId || !data) return;
    const { sourceIndex, targetIndex, serverId } = session;
    cleanupPointerDrag();
    if (targetIndex !== sourceIndex) {
      const prevItems = data.items;
      const nextItems = arrayMove(prevItems, sourceIndex, targetIndex);
      const movedSrv = prevItems[sourceIndex];
      setLiveAnnouncement(
        t("dashboard.reorder.moved", {
          name: movedSrv?.name ?? serverId,
          pos: targetIndex + 1,
          total: nextItems.length,
        }),
      );
      void commitOrder(nextItems, prevItems);
    }
  }

  function handleDragPointerCancel(event: ReactPointerEvent<HTMLButtonElement>) {
    const session = dragSessionRef.current;
    if (!session || event.pointerId !== session.pointerId) return;
    cleanupPointerDrag();
  }

  useEffect(() => {
    if (!draggingId) return;
    const onKeyDown = (e: KeyboardEvent) => {
      if (e.key === "Escape") {
        e.preventDefault();
        cleanupPointerDrag();
        setLiveAnnouncement(t("dashboard.reorder.cancelled"));
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [draggingId, cleanupPointerDrag, t]);

  function handleHandleKeyDown(
    event: ReactKeyboardEvent<HTMLButtonElement>,
    server: Server,
    index: number,
  ) {
    if (!canReorder || !data) return;

    if (event.key === " " || event.key === "Enter") {
      event.preventDefault();
      event.stopPropagation();
      if (keyboardGrabbedId === server.id) {
        const original = keyboardOriginalOrderRef.current;
        setKeyboardGrabbedId(null);
        keyboardOriginalOrderRef.current = null;
        if (original && original.map((s) => s.id).join(",") !== data.items.map((s) => s.id).join(",")) {
          setLiveAnnouncement(
            t("dashboard.reorder.dropped", {
              name: server.name,
              pos: index + 1,
              total: data.items.length,
            }),
          );
          void commitOrder(data.items, original);
        } else {
          setLiveAnnouncement(
            t("dashboard.reorder.dropped_short", {
              name: server.name,
              pos: index + 1,
            }),
          );
        }
      } else {
        keyboardOriginalOrderRef.current = [...data.items];
        setKeyboardGrabbedId(server.id);
        setLiveAnnouncement(
          t("dashboard.reorder.grabbed", {
            name: server.name,
            pos: index + 1,
            total: data.items.length,
          }),
        );
      }
      return;
    }

    if (keyboardGrabbedId !== server.id) return;

    if (event.key === "Escape") {
      event.preventDefault();
      event.stopPropagation();
      const original = keyboardOriginalOrderRef.current;
      setKeyboardGrabbedId(null);
      keyboardOriginalOrderRef.current = null;
      if (original) {
        setData((prev) => (prev ? { ...prev, items: original } : prev));
      }
      setLiveAnnouncement(
        t("dashboard.reorder.cancelled_server", { name: server.name }),
      );
      return;
    }

    if (event.key === "ArrowUp" || event.key === "ArrowDown") {
      event.preventDefault();
      event.stopPropagation();
      const delta = event.key === "ArrowUp" ? -1 : 1;
      const targetIndex = index + delta;
      if (targetIndex < 0 || targetIndex >= data.items.length) return;
      const nextItems = arrayMove(data.items, index, targetIndex);
      setData((prev) => (prev ? { ...prev, items: nextItems } : prev));
      setLiveAnnouncement(
        t("dashboard.reorder.moved", {
          name: server.name,
          pos: targetIndex + 1,
          total: nextItems.length,
        }),
      );
      window.requestAnimationFrame(() => {
        handleRefs.current[server.id]?.focus({ preventScroll: true });
      });
    }
  }

  function handleMobileMove(index: number, delta: -1 | 1) {
    if (!canReorder || !data) return;
    const targetIndex = index + delta;
    if (targetIndex < 0 || targetIndex >= data.items.length) return;
    const prevItems = data.items;
    const nextItems = arrayMove(prevItems, index, targetIndex);
    const movedSrv = prevItems[index];
    setLiveAnnouncement(
      t("dashboard.reorder.moved", {
        name: movedSrv?.name ?? "server",
        pos: targetIndex + 1,
        total: nextItems.length,
      }),
    );
    void commitOrder(nextItems, prevItems);
  }

  async function handleQuickAction(
    server: Server,
    action: "start" | "stop" | "restart",
    skipOvercommitCheck = false,
  ) {
    if (
      action === "start" &&
      !skipOvercommitCheck &&
      hostResources?.memory_total_mb &&
      hostResources.memory_total_mb > 0
    ) {
      const projectedMb = hostResources.allocated_running_memory_mb + server.memory_mb;
      const projectedPct =
        Math.round((projectedMb / hostResources.memory_total_mb) * 1000) / 10;
      if (projectedPct >= hostResources.confirm_threshold_percent) {
        setOvercommitPrompt({
          server,
          projectedMb,
          hostTotalMb: hostResources.memory_total_mb,
          projectedPercent: projectedPct,
        });
        return;
      }
    }
    setActionBusyId(server.id);
    setError(null);
    try {
      if (action === "start") {
        await startServer(server.id);
      } else if (action === "stop") {
        await stopServer(server.id);
      } else {
        await restartServer(server.id);
      }
      setOvercommitPrompt(null);
      await Promise.all([loadServers(true), loadHostResources(), loadMetrics()]);
    } catch (err) {
      const fallbackKey =
        action === "start"
          ? "dashboard.errors.action_start"
          : action === "stop"
            ? "dashboard.errors.action_stop"
            : "dashboard.errors.action_restart";
      setError(translateApiError(err, t, fallbackKey));
    } finally {
      setActionBusyId(null);
    }
  }

  const totalAll = Object.values(data?.counts_by_state ?? {}).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-5">
      <div className="sr-only" aria-live="polite">
        {liveAnnouncement}
      </div>

      {dropIndicatorRect && (
        <div
          aria-hidden="true"
          className="pointer-events-none fixed z-50 h-0.5 bg-vp-accent shadow-[0_0_8px_var(--vp-accent)]"
          style={{
            left: `${dropIndicatorRect.left}px`,
            top: `${dropIndicatorRect.top}px`,
            width: `${dropIndicatorRect.width}px`,
          }}
        />
      )}

      {/* Host System Resources */}
      <HostResourcesBar resources={hostResources} />

      <div>
        <h1 className="text-xl font-semibold text-vp-text">{t("dashboard.page.title")}</h1>
        <p className="text-sm text-vp-muted">
          {t("dashboard.page.subtitle", { count: formatNumber(totalAll) })}
        </p>
      </div>

      {/* Status filter pills & server actions */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap gap-2">
          {STATUS_FILTERS.map((flt) => {
            const count =
              flt.key === "" ? totalAll : (data?.counts_by_state[flt.key] ?? 0);
            const active = statusFilter === flt.key;
            return (
              <button
                key={flt.key || "all"}
                type="button"
                onClick={() => {
                  setStatusFilter(flt.key);
                  setPage(1);
                }}
                className={`inline-flex items-center gap-2 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-vp-accent text-white"
                    : "border border-vp-border bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                <span>{t(flt.labelKey)}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[11px] ${
                    active ? "bg-vp-accent-dark text-white" : "bg-vp-surface-muted text-vp-muted"
                  }`}
                >
                  {formatNumber(count)}
                </span>
              </button>
            );
          })}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            onClick={() => {
              void loadMeta();
              setImportOpen(true);
            }}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-semibold text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("dashboard.actions.import_server")}
          </button>
          <button
            type="button"
            onClick={() => {
              void loadMeta();
              setCreateOpen(true);
            }}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white shadow hover:bg-vp-accent-hover"
          >
            {t("dashboard.actions.new_server")}
          </button>
        </div>
      </div>

      {/* Search, type filter & sort bar */}
      <div className="flex flex-col gap-2.5 rounded-xl border border-vp-border bg-vp-surface p-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-3">
        <input
          type="search"
          autoComplete="off"
          autoCorrect="off"
          autoCapitalize="none"
          spellCheck={false}
          aria-label={t("dashboard.search.aria")}
          placeholder={t("dashboard.search.placeholder")}
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="w-full min-w-0 flex-1 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:min-w-52"
        />

        <div className="grid grid-cols-2 gap-2.5 sm:flex sm:items-center sm:gap-3">
          <select
            aria-label={t("dashboard.type_filter.aria")}
            value={typeFilter}
            onChange={(e) => {
              setTypeFilter(e.target.value);
              setPage(1);
            }}
            className="w-full min-w-0 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text-secondary focus:border-vp-accent focus:outline-none sm:w-auto"
          >
            <option value="">{t("dashboard.type_filter.all")}</option>
            {[
              ...(meta?.supported_types ?? ["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"]),
              "MODRINTH",
              "AUTO_CURSEFORGE",
              "FTBA",
            ].map((mcType) => (
              <option key={mcType} value={mcType}>
                {formatServerType(mcType)}
              </option>
            ))}
          </select>

          <select
            aria-label={t("dashboard.sort.aria")}
            value={`${sort}:${order}`}
            onChange={(e) => {
              const [s, o] = e.target.value.split(":") as [
                NonNullable<ListServersParams["sort"]>,
                NonNullable<ListServersParams["order"]>,
              ];
              setSort(s);
              setOrder(o);
              setPage(1);
            }}
            className="w-full min-w-0 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text-secondary focus:border-vp-accent focus:outline-none sm:w-auto"
          >
            <option value="custom:asc">{t("dashboard.sort.custom")}</option>
            <option value="created_at:desc">{t("dashboard.sort.newest")}</option>
            <option value="name:asc">{t("dashboard.sort.name_asc")}</option>
            <option value="runtime_state:asc">{t("dashboard.sort.status")}</option>
            <option value="memory_mb:desc">{t("dashboard.sort.ram_desc")}</option>
          </select>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {loading && !data ? (
        <div className="rounded-2xl border border-vp-border bg-vp-surface p-10 text-center text-sm text-vp-muted">
          {t("dashboard.loading")}
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-10 text-center">
          <p className="text-sm font-medium text-vp-text-secondary">{t("dashboard.empty.title")}</p>
          <p className="mt-1 text-xs text-vp-subtle">{t("dashboard.empty.subtitle")}</p>
        </div>
      ) : (
        <>
          {/* Desktop responsive table */}
          <div
            tabIndex={0}
            role="region"
            aria-label={t("dashboard.table.aria")}
            className="hidden overflow-x-auto rounded-2xl border border-vp-border bg-vp-surface md:block"
          >
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-vp-border bg-vp-surface-muted text-xs text-vp-muted">
                <tr>
                  {sort === "custom" && (
                    <th className="w-9 px-2 py-3 text-center font-medium">
                      <span className="sr-only">{t("dashboard.table.order_sr")}</span>
                    </th>
                  )}
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_server")}</th>
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_type_version")}</th>
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_ram")}</th>
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_players")}</th>
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_size")}</th>
                  <th className="px-4 py-3 font-medium">{t("dashboard.table.col_status")}</th>
                  <th className="px-4 py-3 text-right font-medium">{t("dashboard.table.col_actions")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-vp-border">
                {data.items.map((srv, index) => {
                  const locked = srv.active_operation !== "none" || actionBusyId === srv.id;
                  const isRunning =
                    srv.runtime_state === "running" || srv.runtime_state === "starting";
                  const srvMetric = metricsByServer[srv.id] ?? null;
                  const isGrabbed =
                    draggingId === srv.id || keyboardGrabbedId === srv.id;

                  return (
                    <tr
                      key={srv.id}
                      ref={(el) => {
                        rowRefs.current[srv.id] = el;
                      }}
                      onClick={() => onOpenServer(srv.id)}
                      className={`cursor-pointer transition-colors hover:bg-vp-surface-muted/70 ${
                        isGrabbed ? "bg-vp-accent-soft/60 ring-1 ring-inset ring-vp-accent/50" : ""
                      }`}
                    >
                      {sort === "custom" && (
                        <td
                          className="px-2 py-3.5 text-center"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            ref={(el) => {
                              handleRefs.current[srv.id] = el;
                            }}
                            type="button"
                            disabled={!canReorder}
                            aria-label={t("dashboard.reorder.aria", { name: srv.name })}
                            aria-pressed={keyboardGrabbedId === srv.id}
                            title={
                              canReorder
                                ? t("dashboard.reorder.title_enabled")
                                : t("dashboard.reorder.title_disabled")
                            }
                            onPointerDown={(e) => handleDragPointerDown(e, srv.id, index)}
                            onPointerMove={handleDragPointerMove}
                            onPointerUp={handleDragPointerUp}
                            onPointerCancel={handleDragPointerCancel}
                            onKeyDown={(e) => handleHandleKeyDown(e, srv, index)}
                            onBlur={() => {
                              if (keyboardGrabbedId === srv.id) {
                                const original = keyboardOriginalOrderRef.current;
                                setKeyboardGrabbedId(null);
                                keyboardOriginalOrderRef.current = null;
                                if (
                                  original &&
                                  original.map((s) => s.id).join(",") !==
                                    data.items.map((s) => s.id).join(",")
                                ) {
                                  void commitOrder(data.items, original);
                                }
                              }
                            }}
                            className={`vp-drag-handle inline-flex h-7 w-7 items-center justify-center rounded-md text-vp-subtle transition hover:bg-vp-elevated hover:text-vp-text focus:outline-none focus-visible:ring-2 focus-visible:ring-vp-accent disabled:cursor-not-allowed disabled:opacity-30 ${
                              keyboardGrabbedId === srv.id
                                ? "bg-vp-accent text-white"
                                : ""
                            }`}
                          >
                            <svg
                              aria-hidden="true"
                              viewBox="0 0 16 16"
                              fill="currentColor"
                              className="h-4 w-4"
                            >
                              <circle cx="5.5" cy="3.5" r="1.2" />
                              <circle cx="10.5" cy="3.5" r="1.2" />
                              <circle cx="5.5" cy="8" r="1.2" />
                              <circle cx="10.5" cy="8" r="1.2" />
                              <circle cx="5.5" cy="12.5" r="1.2" />
                              <circle cx="10.5" cy="12.5" r="1.2" />
                            </svg>
                          </button>
                        </td>
                      )}

                      <th scope="row" className="px-4 py-3.5 font-normal">
                        <button
                          type="button"
                          onClick={(e) => {
                            e.stopPropagation();
                            onOpenServer(srv.id);
                          }}
                          className="text-left font-medium text-vp-text hover:text-vp-accent"
                        >
                          {srv.name}
                        </button>
                        <div className="font-mono text-xs text-vp-subtle">{srv.id}</div>
                      </th>
                      <td className="px-4 py-3.5 text-vp-text-secondary">
                        {srv.modpack_platform ? (
                          <div>
                            <div className="flex flex-wrap items-center gap-1.5">
                              <span className="font-medium text-vp-text">
                                {formatServerType(srv.mc_type)}
                              </span>
                              <span className="text-xs text-vp-text-secondary">
                                {srv.modpack_name ?? srv.modpack_project_id}
                              </span>
                            </div>
                            <div className="text-[11px] text-vp-muted">
                              {srv.modpack_version_name ?? t("common.format.latest")}
                            </div>
                          </div>
                        ) : (
                          (() => {
                            const ver = resolveDisplayVersion(
                              srv.mc_version,
                              srv.detected_mc_version,
                              t,
                            );
                            return (
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-medium text-vp-text">
                                  {formatServerType(srv.mc_type)}
                                </span>
                                <span className="text-xs text-vp-text-secondary">{ver.primary}</span>
                                {ver.isLatestTag && (
                                  <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[10px] text-vp-muted">
                                    {t("common.format.latest")}
                                  </span>
                                )}
                              </div>
                            );
                          })()
                        )}
                      </td>
                      <td className="px-4 py-3.5">
                        <ServerRamCell
                          runtimeState={srv.runtime_state}
                          configuredMemoryMb={srv.memory_mb}
                          jvmFlagsPreset={srv.jvm_flags_preset}
                          metrics={srvMetric}
                        />
                      </td>
                      <td className="px-4 py-3.5">
                        <ServerPlayersCell
                          runtimeState={srv.runtime_state}
                          metrics={srvMetric}
                        />
                      </td>
                      <td className="px-4 py-3.5 whitespace-nowrap font-mono text-xs text-vp-text-secondary">
                        {formatBytes(srvMetric?.disk_usage_bytes ?? null, locale)}
                      </td>
                      <td className="px-4 py-3.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <RuntimeStateBadge
                            state={srv.runtime_state}
                            health={srv.runtime_health}
                            oomKilled={srv.last_oom_killed}
                            crashCause={srv.last_crash_cause}
                          />
                          <OperationBadge operation={srv.active_operation} />
                        </div>
                      </td>
                      <td className="px-4 py-3.5 text-right">
                        <div
                          className="inline-flex items-center gap-1.5"
                          onClick={(e) => e.stopPropagation()}
                        >
                          {isRunning ? (
                            <>
                              <button
                                type="button"
                                disabled={locked}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleQuickAction(srv, "stop");
                                }}
                                className="cursor-pointer rounded-lg border border-amber-500/40 bg-amber-500/10 px-2.5 py-1 text-xs font-medium text-amber-800 hover:bg-amber-500/20 disabled:cursor-not-allowed disabled:opacity-40 dark:text-amber-200"
                              >
                                {t("dashboard.actions.stop")}
                              </button>
                              <button
                                type="button"
                                disabled={locked}
                                onClick={(e) => {
                                  e.stopPropagation();
                                  void handleQuickAction(srv, "restart");
                                }}
                                className="cursor-pointer rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:cursor-not-allowed disabled:opacity-40"
                              >
                                {t("dashboard.actions.restart")}
                              </button>
                            </>
                          ) : (
                            <button
                              type="button"
                              disabled={locked}
                              onClick={(e) => {
                                e.stopPropagation();
                                void handleQuickAction(srv, "start");
                              }}
                              className="cursor-pointer rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-2.5 py-1 text-xs font-medium text-emerald-700 hover:bg-emerald-500/20 disabled:cursor-not-allowed disabled:opacity-40 dark:text-emerald-200"
                            >
                              {t("dashboard.actions.start")}
                            </button>
                          )}
                          <button
                            type="button"
                            onClick={(e) => {
                              e.stopPropagation();
                              onOpenServer(srv.id);
                            }}
                            className="cursor-pointer rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                          >
                            {t("dashboard.actions.console")}
                          </button>
                        </div>
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>

          {/* Mobile cards */}
          <div className="space-y-3 md:hidden">
            {data.items.map((srv, index) => {
              const locked = srv.active_operation !== "none" || actionBusyId === srv.id;
              const isRunning =
                srv.runtime_state === "running" || srv.runtime_state === "starting";
              const srvMetric = metricsByServer[srv.id] ?? null;

              return (
                <div
                  key={srv.id}
                  onClick={() => onOpenServer(srv.id)}
                  className="cursor-pointer rounded-xl border border-vp-border bg-vp-surface p-4 transition-colors hover:bg-vp-surface-muted/70"
                >
                  <div className="flex items-start justify-between gap-2">
                    <div className="min-w-0">
                      <button
                        type="button"
                        onClick={(e) => {
                          e.stopPropagation();
                          onOpenServer(srv.id);
                        }}
                        className="text-left text-base font-semibold text-vp-text hover:text-vp-accent"
                      >
                        {srv.name}
                      </button>
                      <p className="font-mono text-xs text-vp-subtle">{srv.id}</p>
                    </div>
                    <div className="flex items-center gap-1.5">
                      {canReorder && (
                        <div
                          className="inline-flex items-center gap-1"
                          onClick={(e) => e.stopPropagation()}
                        >
                          <button
                            type="button"
                            disabled={index === 0}
                            aria-label={t("dashboard.reorder.move_up", { name: srv.name })}
                            onClick={(e) => {
                              e.stopPropagation();
                              handleMobileMove(index, -1);
                            }}
                            className="rounded-md border border-vp-border-strong bg-vp-surface-muted px-2 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-30"
                          >
                            &uarr;
                          </button>
                          <button
                            type="button"
                            disabled={index === data.items.length - 1}
                            aria-label={t("dashboard.reorder.move_down", { name: srv.name })}
                            onClick={(e) => {
                              e.stopPropagation();
                              handleMobileMove(index, 1);
                            }}
                            className="rounded-md border border-vp-border-strong bg-vp-surface-muted px-2 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-30"
                          >
                            &darr;
                          </button>
                        </div>
                      )}
                      <RuntimeStateBadge
                        state={srv.runtime_state}
                        health={srv.runtime_health}
                        oomKilled={srv.last_oom_killed}
                        crashCause={srv.last_crash_cause}
                      />
                    </div>
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-vp-muted">
                    <span>
                      {srv.modpack_platform
                        ? `${formatServerType(srv.mc_type)} · ${srv.modpack_name ?? srv.modpack_project_id} (${srv.modpack_version_name ?? t("common.format.latest")})`
                        : `${formatServerType(srv.mc_type)} ${resolveDisplayVersion(srv.mc_version, srv.detected_mc_version, t).primary}`}
                    </span>
                    <OperationBadge operation={srv.active_operation} />
                  </div>

                  <div className="mt-2.5 flex flex-wrap items-center justify-between gap-2 border-t border-vp-border/70 pt-2.5 text-xs">
                    <ServerRamCell
                      runtimeState={srv.runtime_state}
                      configuredMemoryMb={srv.memory_mb}
                      jvmFlagsPreset={srv.jvm_flags_preset}
                      metrics={srvMetric}
                    />
                    <div className="flex items-center gap-3">
                      <span className="inline-flex items-center gap-1 text-vp-muted">
                        <span>{t("dashboard.mobile.players_label")}</span>
                        <ServerPlayersCell
                          runtimeState={srv.runtime_state}
                          metrics={srvMetric}
                        />
                      </span>
                      <span className="font-mono text-vp-muted">
                        {formatBytes(srvMetric?.disk_usage_bytes ?? null, locale)}
                      </span>
                    </div>
                  </div>

                  <div
                    className="mt-3 flex flex-wrap gap-2"
                    onClick={(e) => e.stopPropagation()}
                  >
                    {isRunning ? (
                      <button
                        type="button"
                        disabled={locked}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleQuickAction(srv, "stop");
                        }}
                        className="cursor-pointer rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-1.5 text-xs font-medium text-amber-800 disabled:cursor-not-allowed disabled:opacity-40 dark:text-amber-200"
                      >
                        {t("dashboard.actions.stop")}
                      </button>
                    ) : (
                      <button
                        type="button"
                        disabled={locked}
                        onClick={(e) => {
                          e.stopPropagation();
                          void handleQuickAction(srv, "start");
                        }}
                        className="cursor-pointer rounded-lg border border-emerald-500/40 bg-emerald-500/10 px-3 py-1.5 text-xs font-medium text-emerald-700 disabled:cursor-not-allowed disabled:opacity-40 dark:text-emerald-200"
                      >
                        {t("dashboard.actions.start")}
                      </button>
                    )}
                    <button
                      type="button"
                      onClick={(e) => {
                        e.stopPropagation();
                        onOpenServer(srv.id);
                      }}
                      className="cursor-pointer rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary"
                    >
                      {t("dashboard.actions.open_console")}
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Pagination (hidden in Custom Order mode) */}
          {sort !== "custom" && (
            <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-vp-muted">
              <div className="flex items-center gap-2">
                <span>
                  {t("dashboard.pagination.summary", {
                    page: data.page,
                    totalPages: data.total_pages,
                    total: formatNumber(data.total),
                  })}
                </span>
                <select
                  aria-label={t("dashboard.pagination.per_page_aria")}
                  value={pageSize}
                  onChange={(e) => {
                    setPageSize(Number.parseInt(e.target.value, 10));
                    setPage(1);
                  }}
                  className="rounded border border-vp-border-strong bg-vp-surface px-2 py-1 text-vp-text-secondary"
                >
                  <option value={10}>{t("dashboard.pagination.per_page_option", { count: 10 })}</option>
                  <option value={20}>{t("dashboard.pagination.per_page_option", { count: 20 })}</option>
                  <option value={50}>{t("dashboard.pagination.per_page_option", { count: 50 })}</option>
                </select>
              </div>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={data.page <= 1}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1 text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {t("dashboard.pagination.previous")}
                </button>
                <button
                  type="button"
                  disabled={data.page >= data.total_pages}
                  onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1 text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {t("dashboard.pagination.next")}
                </button>
              </div>
            </div>
          )}
        </>
      )}

      <CreateServerModal
        open={createOpen}
        meta={meta}
        onClose={() => setCreateOpen(false)}
        onOpenSettings={onOpenSettings}
        onCreated={() => {
          void loadServers(true);
          void loadMeta();
          void loadHostResources();
          void loadMetrics();
        }}
      />

      <ImportServerModal
        open={importOpen}
        meta={meta}
        onClose={() => setImportOpen(false)}
        onOpenSettings={onOpenSettings}
        onImported={() => {
          void loadServers(true);
          void loadMeta();
          void loadHostResources();
          void loadMetrics();
        }}
      />

      <StartOvercommitModal
        open={overcommitPrompt !== null}
        serverName={overcommitPrompt?.server.name ?? ""}
        projectedMb={overcommitPrompt?.projectedMb ?? 0}
        hostTotalMb={overcommitPrompt?.hostTotalMb ?? 0}
        projectedPercent={overcommitPrompt?.projectedPercent ?? 0}
        busy={overcommitPrompt ? actionBusyId === overcommitPrompt.server.id : false}
        onCancel={() => setOvercommitPrompt(null)}
        onConfirm={() => {
          if (overcommitPrompt) {
            void handleQuickAction(overcommitPrompt.server, "start", true);
          }
        }}
      />
    </div>
  );
}
