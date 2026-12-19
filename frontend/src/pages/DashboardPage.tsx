import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import {
  fetchHostResources,
  fetchServerMeta,
  listServers,
  restartServer,
  startServer,
  stopServer,
} from "../api/servers";
import { CreateServerModal } from "../components/CreateServerModal";
import { HostResourcesBar } from "../components/HostResourcesBar";
import { ImportServerModal } from "../components/ImportServerModal";
import { OperationBadge, RuntimeStateBadge } from "../components/ServerBadges";
import { StartOvercommitModal } from "../components/StartOvercommitModal";
import type {
  HostResourcesResponse,
  ListServersParams,
  Server,
  ServerListResponse,
  ServerMetaResponse,
} from "../types/server";
import { formatServerType, resolveDisplayVersion } from "../utils/format";

interface DashboardPageProps {
  onOpenServer: (serverId: string) => void;
  onOpenSettings: () => void;
}

const STATUS_FILTERS: Array<{ key: string; label: string }> = [
  { key: "", label: "All" },
  { key: "running", label: "Running" },
  { key: "starting", label: "Starting" },
  { key: "stopped", label: "Stopped" },
  { key: "crashed", label: "Crashed" },
  { key: "error", label: "Error" },
];

export function DashboardPage({ onOpenServer, onOpenSettings }: DashboardPageProps) {
  const [data, setData] = useState<ServerListResponse | null>(null);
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
  const [sort, setSort] = useState<NonNullable<ListServersParams["sort"]>>("created_at");
  const [order, setOrder] = useState<NonNullable<ListServersParams["order"]>>("desc");
  const [page, setPage] = useState(1);
  const [pageSize, setPageSize] = useState(20);

  const [createOpen, setCreateOpen] = useState(false);
  const [importOpen, setImportOpen] = useState(false);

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
          page,
          page_size: pageSize,
        });
        setData(res);
        setError(null);
      } catch (err) {
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError("Failed to load servers.");
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [search, statusFilter, typeFilter, sort, order, page, pageSize],
  );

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
  }, [loadMeta, loadHostResources]);

  useEffect(() => {
    const interval = window.setInterval(() => {
      if (!document.hidden) {
        void loadServers(true);
        void loadHostResources();
      }
    }, 5000);
    return () => window.clearInterval(interval);
  }, [loadServers, loadHostResources]);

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
      await Promise.all([loadServers(true), loadHostResources()]);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError(`Failed to ${action} server.`);
      }
    } finally {
      setActionBusyId(null);
    }
  }

  const totalAll = Object.values(data?.counts_by_state ?? {}).reduce((a, b) => a + b, 0);

  return (
    <div className="space-y-5">
      {/* Host System Resources */}
      <HostResourcesBar resources={hostResources} />

      <div>
        <h1 className="text-xl font-semibold text-vp-text">Minecraft Servers</h1>
        <p className="text-sm text-vp-muted">
          Manage containers, ports, and live consoles ({totalAll} total).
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
                <span>{flt.label}</span>
                <span
                  className={`rounded-full px-1.5 py-0.5 text-[11px] ${
                    active ? "bg-vp-accent-dark text-white" : "bg-vp-surface-muted text-vp-muted"
                  }`}
                >
                  {count}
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
            Import Server
          </button>
          <button
            type="button"
            onClick={() => {
              void loadMeta();
              setCreateOpen(true);
            }}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white shadow hover:bg-vp-accent-hover"
          >
            + New Server
          </button>
        </div>
      </div>

      {/* Search, type filter & sort bar */}
      <div className="flex flex-col gap-2.5 rounded-xl border border-vp-border bg-vp-surface p-3 sm:flex-row sm:flex-wrap sm:items-center sm:gap-3">
        <input
          type="search"
          aria-label="Search servers"
          placeholder="Search by name or ID..."
          value={search}
          onChange={(e) => {
            setSearch(e.target.value);
            setPage(1);
          }}
          className="w-full min-w-0 flex-1 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:min-w-52"
        />

        <div className="grid grid-cols-2 gap-2.5 sm:flex sm:items-center sm:gap-3">
          <select
            aria-label="Filter by server type"
            value={typeFilter}
            onChange={(e) => {
              setTypeFilter(e.target.value);
              setPage(1);
            }}
            className="w-full min-w-0 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text-secondary focus:border-vp-accent focus:outline-none sm:w-auto"
          >
            <option value="">All Types</option>
            {[
              ...(meta?.supported_types ?? ["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"]),
              "MODRINTH",
              "AUTO_CURSEFORGE",
              "FTBA",
            ].map((t) => (
              <option key={t} value={t}>
                {formatServerType(t)}
              </option>
            ))}
          </select>

          <select
            aria-label="Sort servers"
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
            <option value="created_at:desc">Newest first</option>
            <option value="name:asc">Name (A-Z)</option>
            <option value="host_port:asc">Port (Low-High)</option>
            <option value="runtime_state:asc">Status</option>
            <option value="memory_mb:desc">RAM (High-Low)</option>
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
          Loading servers...
        </div>
      ) : !data || data.items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-10 text-center">
          <p className="text-sm font-medium text-vp-text-secondary">No matching servers found.</p>
          <p className="mt-1 text-xs text-vp-subtle">
            Create your first Minecraft server or adjust your search filters.
          </p>
        </div>
      ) : (
        <>
          {/* Desktop responsive table */}
          <div
            tabIndex={0}
            role="region"
            aria-label="Minecraft servers table"
            className="hidden overflow-x-auto rounded-2xl border border-vp-border bg-vp-surface md:block"
          >
            <table className="w-full border-collapse text-left text-sm">
              <thead className="border-b border-vp-border bg-vp-surface-muted text-xs text-vp-muted">
                <tr>
                  <th className="px-4 py-3 font-medium">Server</th>
                  <th className="px-4 py-3 font-medium">Type &amp; Version</th>
                  <th className="px-4 py-3 font-medium">Port</th>
                  <th className="px-4 py-3 font-medium">RAM</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Actions</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-vp-border">
                {data.items.map((srv) => {
                  const locked = srv.active_operation !== "none" || actionBusyId === srv.id;
                  const isRunning =
                    srv.runtime_state === "running" || srv.runtime_state === "starting";
                  return (
                    <tr
                      key={srv.id}
                      onClick={() => onOpenServer(srv.id)}
                      className="cursor-pointer transition-colors hover:bg-vp-surface-muted/70"
                    >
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
                              {srv.modpack_version_name ?? "Latest"}
                            </div>
                          </div>
                        ) : (
                          (() => {
                            const ver = resolveDisplayVersion(
                              srv.mc_version,
                              srv.detected_mc_version,
                            );
                            return (
                              <div className="flex flex-wrap items-center gap-1.5">
                                <span className="font-medium text-vp-text">
                                  {formatServerType(srv.mc_type)}
                                </span>
                                <span className="text-xs text-vp-text-secondary">{ver.primary}</span>
                                {ver.isLatestTag && (
                                  <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[10px] text-vp-muted">
                                    Latest
                                  </span>
                                )}
                              </div>
                            );
                          })()
                        )}
                      </td>
                      <td className="px-4 py-3.5 font-mono text-xs text-vp-text-secondary">
                        :{srv.host_port}
                      </td>
                      <td className="px-4 py-3.5 text-xs text-vp-text-secondary">{srv.memory_mb} MB</td>
                      <td className="px-4 py-3.5">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <RuntimeStateBadge
                            state={srv.runtime_state}
                            health={srv.runtime_health}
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
                                Stop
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
                                Restart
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
                              Start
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
                            Console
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
            {data.items.map((srv) => {
              const locked = srv.active_operation !== "none" || actionBusyId === srv.id;
              const isRunning =
                srv.runtime_state === "running" || srv.runtime_state === "starting";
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
                      <p className="font-mono text-xs text-vp-subtle">
                        {srv.id} · :{srv.host_port}
                      </p>
                    </div>
                    <RuntimeStateBadge state={srv.runtime_state} health={srv.runtime_health} />
                  </div>
                  <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-vp-muted">
                    <span>
                      {srv.modpack_platform
                        ? `${formatServerType(srv.mc_type)} · ${srv.modpack_name ?? srv.modpack_project_id} (${srv.modpack_version_name ?? "Latest"})`
                        : `${formatServerType(srv.mc_type)} ${resolveDisplayVersion(srv.mc_version, srv.detected_mc_version).primary}`}
                    </span>
                    <span>·</span>
                    <span>{srv.memory_mb} MB</span>
                    <OperationBadge operation={srv.active_operation} />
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
                        Stop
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
                        Start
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
                      Open Console
                    </button>
                  </div>
                </div>
              );
            })}
          </div>

          {/* Pagination */}
          <div className="flex flex-wrap items-center justify-between gap-3 text-xs text-vp-muted">
            <div className="flex items-center gap-2">
              <span>
                Page {data.page} of {data.total_pages} ({data.total} servers)
              </span>
              <select
                aria-label="Items per page"
                value={pageSize}
                onChange={(e) => {
                  setPageSize(Number.parseInt(e.target.value, 10));
                  setPage(1);
                }}
                className="rounded border border-vp-border-strong bg-vp-surface px-2 py-1 text-vp-text-secondary"
              >
                <option value={10}>10 / page</option>
                <option value={20}>20 / page</option>
                <option value={50}>50 / page</option>
              </select>
            </div>
            <div className="flex items-center gap-2">
              <button
                type="button"
                disabled={data.page <= 1}
                onClick={() => setPage((p) => Math.max(1, p - 1))}
                className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1 text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                Previous
              </button>
              <button
                type="button"
                disabled={data.page >= data.total_pages}
                onClick={() => setPage((p) => Math.min(data.total_pages, p + 1))}
                className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1 text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                Next
              </button>
            </div>
          </div>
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
