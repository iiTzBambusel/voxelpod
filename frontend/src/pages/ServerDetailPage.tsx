import { useCallback, useEffect, useState } from "react";
import { ApiError } from "../api/client";
import {
  fetchServerMeta,
  getServer,
  restartServer,
  startServer,
  stopServer,
} from "../api/servers";
import { BackupsPanel } from "../components/BackupsPanel";
import { ConfigEditorPanel } from "../components/ConfigEditorPanel";
import { ConsolePanel } from "../components/ConsolePanel";
import { DeleteServerModal } from "../components/DeleteServerModal";
import { EditServerModal } from "../components/EditServerModal";
import { FilesPanel } from "../components/FilesPanel";
import { PlayersPanel } from "../components/PlayersPanel";
import { ResourceStatsBar } from "../components/ResourceStatsBar";
import { SchedulesPanel } from "../components/SchedulesPanel";
import { OperationBadge, RuntimeStateBadge } from "../components/ServerBadges";
import { ServerMotdCard } from "../components/ServerMotdCard";
import { StartOvercommitModal } from "../components/StartOvercommitModal";
import { WebhooksPanel } from "../components/WebhooksPanel";
import type { HostMemorySummary, Server, ServerMetaResponse } from "../types/server";
import { formatServerType, resolveDisplayVersion } from "../utils/format";
import { getJvmPresetBadgeLabel } from "../utils/jvmPresets";

interface ServerDetailPageProps {
  serverId: string;
  onBack: () => void;
  onOpenAudit?: (serverId: string) => void;
  onOpenDocs?: (path: string) => void;
}

export function ServerDetailPage({
  serverId,
  onBack,
  onOpenAudit,
  onOpenDocs,
}: ServerDetailPageProps) {
  const [server, setServer] = useState<Server | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [hostMemory, setHostMemory] = useState<HostMemorySummary | null>(null);
  const [serverMeta, setServerMeta] = useState<ServerMetaResponse | null>(null);
  const [overcommitPrompt, setOvercommitPrompt] = useState<{
    projectedMb: number;
    hostTotalMb: number;
    projectedPercent: number;
  } | null>(null);
  const [activeTab, setActiveTab] = useState<
    "console" | "players" | "files" | "config" | "backups" | "schedules" | "webhooks"
  >("console");
  const [focusConfigKey, setFocusConfigKey] = useState<string | null>(null);
  const [configReturnTab, setConfigReturnTab] = useState<
    "console" | "players" | "files" | "backups" | "schedules" | "webhooks" | null
  >(null);

  const RETURN_TAB_LABELS: Record<
    "console" | "players" | "files" | "backups" | "schedules" | "webhooks",
    string
  > = {
    console: "Console",
    players: "Players",
    files: "Files",
    backups: "Backups",
    schedules: "Schedules",
    webhooks: "Webhooks",
  };

  const loadServer = useCallback(
    async (silent = false) => {
      if (!silent) {
        setLoading(true);
      }
      try {
        const [res, metaRes] = await Promise.all([
          getServer(serverId),
          fetchServerMeta().catch(() => null),
        ]);
        setServer(res);
        if (metaRes) {
          setServerMeta(metaRes);
          if (metaRes.host_memory) {
            setHostMemory(metaRes.host_memory);
          }
        }
        setError(null);
      } catch (err) {
        if (err instanceof ApiError) {
          setError(err.message);
        } else {
          setError("Failed to load server details.");
        }
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId],
  );

  useEffect(() => {
    void loadServer(false);
  }, [loadServer]);

  useEffect(() => {
    if (!server || server.active_operation === "none") {
      return;
    }
    const timer = window.setInterval(() => {
      void loadServer(true);
    }, 2000);
    return () => window.clearInterval(timer);
  }, [server, loadServer]);

  async function handleAction(action: "start" | "stop" | "restart", skipOvercommitCheck = false) {
    if (!server) {
      return;
    }
    if (
      action === "start" &&
      !skipOvercommitCheck &&
      hostMemory?.host_total_memory_mb &&
      hostMemory.host_total_memory_mb > 0
    ) {
      const projectedMb = hostMemory.allocated_running_memory_mb + server.memory_mb;
      const projectedPct =
        Math.round((projectedMb / hostMemory.host_total_memory_mb) * 1000) / 10;
      if (projectedPct >= hostMemory.confirm_threshold_percent) {
        setOvercommitPrompt({
          projectedMb,
          hostTotalMb: hostMemory.host_total_memory_mb,
          projectedPercent: projectedPct,
        });
        return;
      }
    }
    setBusy(true);
    setError(null);
    try {
      const updated =
        action === "start"
          ? await startServer(server.id)
          : action === "stop"
            ? await stopServer(server.id)
            : await restartServer(server.id);
      setServer(updated);
      setOvercommitPrompt(null);
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError(`Failed to ${action} server.`);
      }
    } finally {
      setBusy(false);
    }
  }

  if (loading && !server) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
        Loading server...
      </div>
    );
  }

  if (!server) {
    return (
      <div className="space-y-4">
        <button
          type="button"
          onClick={onBack}
          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm text-vp-text-secondary hover:bg-vp-elevated"
        >
          &larr; Back to Dashboard
        </button>
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-4 text-sm text-rose-700 dark:text-rose-200"
        >
          {error ?? "Server not found."}
        </div>
      </div>
    );
  }

  const locked = server.active_operation !== "none" || busy;
  const isRunning = server.runtime_state === "running" || server.runtime_state === "starting";

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            &larr; Servers
          </button>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-semibold text-vp-text">{server.name}</h1>
              <RuntimeStateBadge
                state={server.runtime_state}
                health={server.runtime_health}
                oomKilled={server.last_oom_killed}
              />
              <OperationBadge operation={server.active_operation} />
            </div>
            <p className="mt-0.5 font-mono text-xs text-vp-muted">
              {server.id} · Port :{server.host_port} · {formatServerType(server.mc_type)}
              {server.modpack_platform
                ? ` · ${server.modpack_name ?? server.modpack_project_id} (${server.modpack_version_name ?? "Latest"})`
                : ` ${resolveDisplayVersion(server.mc_version, server.detected_mc_version).primary}`}
            </p>
          </div>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {isRunning ? (
            <>
              <button
                type="button"
                disabled={locked}
                onClick={() => void handleAction("stop")}
                className="rounded-lg border border-amber-500/40 bg-amber-500/10 px-3.5 py-2 text-sm font-medium text-amber-800 hover:bg-amber-500/20 disabled:opacity-40 dark:text-amber-200"
              >
                Stop
              </button>
              <button
                type="button"
                disabled={locked}
                onClick={() => void handleAction("restart")}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                Restart
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={locked}
              onClick={() => void handleAction("start")}
              className="rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              Start
            </button>
          )}
          <button
            type="button"
            disabled={locked}
            onClick={() => setEditOpen(true)}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            Edit
          </button>
          {onOpenAudit && (
            <button
              type="button"
              onClick={() => onOpenAudit(server.id)}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
            >
              Audit Log
            </button>
          )}
          <button
            type="button"
            disabled={locked}
            onClick={() => setDeleteOpen(true)}
            className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
          >
            Delete
          </button>
        </div>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {server.last_error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          <span className="font-semibold">
            {server.last_oom_killed ? "Out of Memory (OOMKilled):" : "Last server error:"}
          </span>{" "}
          {server.last_error}
          {server.last_oom_killed && onOpenDocs && (
            <>
              {" "}
              <a
                href="/docs/dashboard-and-servers#troubleshooting-oomkilled-exit-code-137"
                onClick={(e) => {
                  if (e.metaKey || e.ctrlKey || e.shiftKey || e.altKey || e.button !== 0) {
                    return;
                  }
                  e.preventDefault();
                  onOpenDocs("/docs/dashboard-and-servers#troubleshooting-oomkilled-exit-code-137");
                }}
                className="font-medium underline hover:opacity-80"
              >
                Troubleshoot OOMKilled &rarr;
              </a>
            </>
          )}
          {server.pre_upgrade_backup_failed && (
            <span className="mt-1 block text-xs">
              Free up disk space and retry the upgrade, or open <strong>Edit</strong> to upgrade
              without a pre-upgrade backup at your own risk.
            </span>
          )}
        </div>
      )}

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {server.modpack_platform ? "Modpack" : "Server Type"}
          </dt>
          <dd className="mt-1 text-sm font-medium text-vp-text">
            {server.modpack_platform
              ? `${formatServerType(server.mc_type)} · ${server.modpack_name ?? server.modpack_project_id}`
              : formatServerType(server.mc_type)}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {server.modpack_platform ? "Modpack Version" : "Minecraft Version"}
          </dt>
          <dd className="mt-1 flex items-center gap-2 text-sm font-medium text-vp-text">
            {server.modpack_platform ? (
              <span>{server.modpack_version_name ?? "Latest"}</span>
            ) : (
              (() => {
                const ver = resolveDisplayVersion(server.mc_version, server.detected_mc_version);
                return (
                  <>
                    <span>{ver.primary}</span>
                    {ver.isLatestTag && (
                      <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[11px] font-normal text-vp-muted">
                        Auto-Latest
                      </span>
                    )}
                  </>
                );
              })()
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">Memory Limit</dt>
          <dd className="mt-1 flex flex-wrap items-center gap-2 text-sm font-medium text-vp-text">
            <span>{server.memory_mb} MB</span>
            {getJvmPresetBadgeLabel(server.jvm_flags_preset) && (
              <span className="rounded bg-vp-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-vp-accent">
                {getJvmPresetBadgeLabel(server.jvm_flags_preset)}
              </span>
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">Host Port</dt>
          <dd className="mt-1 font-mono text-sm font-medium text-vp-text">:{server.host_port}</dd>
        </div>
      </dl>

      <ServerMotdCard
        motd={server.motd ?? null}
        onEditMotd={() => {
          if (activeTab !== "config") {
            setConfigReturnTab(activeTab);
          }
          setFocusConfigKey("motd");
          setActiveTab("config");
        }}
      />

      <ResourceStatsBar
        serverId={server.id}
        runtimeState={server.runtime_state}
        configuredMemoryMb={server.memory_mb}
        jvmFlagsPreset={server.jvm_flags_preset}
      />

      <div
        role="tablist"
        aria-label="Server sections"
        className="flex items-center gap-1 overflow-x-auto border-b border-vp-border pb-2"
      >
        {(
          [
            { id: "console", label: "Console" },
            { id: "players", label: "Players" },
            { id: "files", label: "Files" },
            { id: "config", label: "Config" },
            { id: "backups", label: "Backups" },
            { id: "schedules", label: "Schedules" },
            { id: "webhooks", label: "Webhooks" },
          ] as const
        ).map((tab) => (
          <button
            key={tab.id}
            type="button"
            role="tab"
            aria-selected={activeTab === tab.id}
            onClick={() => {
              setActiveTab(tab.id);
              if (tab.id !== "config") {
                setConfigReturnTab(null);
              }
            }}
            className={`rounded-lg px-3.5 py-1.5 text-sm font-medium transition-colors ${
              activeTab === tab.id
                ? "bg-vp-accent text-white"
                : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {activeTab === "console" && (
        <div role="tabpanel">
          <ConsolePanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            onStatusPush={(payload) => {
              setServer((prev) =>
                prev
                  ? {
                      ...prev,
                      container_id: payload.container_id,
                      runtime_state: payload.runtime_state,
                      runtime_health: payload.runtime_health,
                      last_exit_code: payload.last_exit_code,
                      last_error: payload.last_error,
                      active_operation: payload.active_operation,
                      detected_mc_version:
                        payload.detected_mc_version ?? prev.detected_mc_version,
                      jvm_flags_preset: payload.jvm_flags_preset ?? prev.jvm_flags_preset,
                      use_aikar_flags: payload.use_aikar_flags ?? prev.use_aikar_flags,
                      pre_upgrade_backup_failed:
                        payload.pre_upgrade_backup_failed ?? prev.pre_upgrade_backup_failed,
                      last_oom_killed: payload.last_oom_killed ?? prev.last_oom_killed,
                    }
                  : prev,
              );
              if (payload.active_operation === "none") {
                void loadServer(true);
              }
            }}
            onServerDeleted={onBack}
          />
        </div>
      )}

      {activeTab === "players" && (
        <div role="tabpanel">
          <PlayersPanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            onNavigateToConfigKey={(propertyKey) => {
              setFocusConfigKey(propertyKey);
              setConfigReturnTab("players");
              setActiveTab("config");
            }}
          />
        </div>
      )}

      {activeTab === "files" && (
        <div role="tabpanel">
          <FilesPanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            onOpenConfigEditor={() => {
              setFocusConfigKey(null);
              setConfigReturnTab("files");
              setActiveTab("config");
            }}
            onOpenDocs={onOpenDocs}
          />
        </div>
      )}

      {activeTab === "config" && (
        <div role="tabpanel">
          <ConfigEditorPanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            onServerRestarted={() => void loadServer(true)}
            onConfigSaved={() => void loadServer(true)}
            focusPropertyKey={focusConfigKey}
            onFocusPropertyHandled={() => setFocusConfigKey(null)}
            returnToLabel={configReturnTab ? RETURN_TAB_LABELS[configReturnTab] : null}
            onReturn={
              configReturnTab
                ? () => {
                    const target = configReturnTab;
                    setConfigReturnTab(null);
                    setActiveTab(target);
                  }
                : undefined
            }
            onOpenDocs={onOpenDocs}
          />
        </div>
      )}

      {activeTab === "backups" && (
        <div role="tabpanel">
          <BackupsPanel
            server={server}
            serverId={server.id}
            activeOperation={server.active_operation}
            onOperationStarted={() => void loadServer(true)}
            onOpenDocs={onOpenDocs}
          />
        </div>
      )}

      {activeTab === "schedules" && (
        <div role="tabpanel">
          <SchedulesPanel serverId={server.id} onOpenDocs={onOpenDocs} />
        </div>
      )}

      {activeTab === "webhooks" && (
        <div role="tabpanel">
          <WebhooksPanel scope="server" serverId={server.id} onOpenDocs={onOpenDocs} />
        </div>
      )}

      <EditServerModal
        open={editOpen}
        server={server}
        hostMemory={hostMemory}
        hostCpuCores={serverMeta?.host_cpu_cores}
        hostArch={serverMeta?.host_arch}
        diskFreeBytes={serverMeta?.disk_free_bytes}
        onOpenBackups={() => setActiveTab("backups")}
        onClose={() => setEditOpen(false)}
        onUpdated={(updated) => setServer(updated)}
      />

      <DeleteServerModal
        open={deleteOpen}
        server={server}
        onClose={() => setDeleteOpen(false)}
        onDeleted={onBack}
      />

      <StartOvercommitModal
        open={overcommitPrompt !== null}
        serverName={server.name}
        projectedMb={overcommitPrompt?.projectedMb ?? 0}
        hostTotalMb={overcommitPrompt?.hostTotalMb ?? 0}
        projectedPercent={overcommitPrompt?.projectedPercent ?? 0}
        busy={busy}
        onCancel={() => setOvercommitPrompt(null)}
        onConfirm={() => void handleAction("start", true)}
      />
    </div>
  );
}
