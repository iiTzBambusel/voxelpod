import { useCallback, useEffect, useState } from "react";
import {
  fetchServerMeta,
  getServer,
  restartServer,
  startServer,
  stopServer,
} from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import { BackupsPanel } from "../components/BackupsPanel";
import { ConfigEditorPanel } from "../components/ConfigEditorPanel";
import { ConsolePanel } from "../components/ConsolePanel";
import { CrashDiagnosticsModal } from "../components/CrashDiagnosticsModal";
import { DatapacksPanel } from "../components/DatapacksPanel";
import { DeleteServerModal } from "../components/DeleteServerModal";
import { EditServerModal } from "../components/EditServerModal";
import { FilesPanel } from "../components/FilesPanel";
import { ModsPanel } from "../components/ModsPanel";
import { PlayersPanel } from "../components/PlayersPanel";
import { ResourceStatsBar } from "../components/ResourceStatsBar";
import { SchedulesPanel } from "../components/SchedulesPanel";
import { OperationBadge, RuntimeStateBadge } from "../components/ServerBadges";
import { ServerMotdCard } from "../components/ServerMotdCard";
import { StartOvercommitModal } from "../components/StartOvercommitModal";
import { WebhooksPanel } from "../components/WebhooksPanel";
import type { HostMemorySummary, Server, ServerMetaResponse } from "../types/server";
import { formatServerType, resolveDisplayVersion } from "../utils/format";
import { getJvmPresetMeta } from "../utils/jvmPresets";
import { isServerEligibleForMods } from "../utils/mods";

interface ServerDetailPageProps {
  serverId: string;
  onBack: () => void;
  onOpenAudit?: (serverId: string) => void;
  onOpenDocs?: (path: string) => void;
  onOpenSettings?: () => void;
}

export function ServerDetailPage({
  serverId,
  onBack,
  onOpenAudit,
  onOpenDocs,
  onOpenSettings,
}: ServerDetailPageProps) {
  const { t } = useI18n();
  const [server, setServer] = useState<Server | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const [editOpen, setEditOpen] = useState(false);
  const [deleteOpen, setDeleteOpen] = useState(false);
  const [crashModalOpen, setCrashModalOpen] = useState(false);
  const [hostMemory, setHostMemory] = useState<HostMemorySummary | null>(null);
  const [serverMeta, setServerMeta] = useState<ServerMetaResponse | null>(null);
  const [overcommitPrompt, setOvercommitPrompt] = useState<{
    projectedMb: number;
    hostTotalMb: number;
    projectedPercent: number;
  } | null>(null);
  const [activeTab, setActiveTab] = useState<
    | "console"
    | "players"
    | "files"
    | "mods"
    | "datapacks"
    | "config"
    | "backups"
    | "schedules"
    | "webhooks"
  >("console");
  const [focusConfigKey, setFocusConfigKey] = useState<string | null>(null);
  const [configReturnTab, setConfigReturnTab] = useState<
    | "console"
    | "players"
    | "files"
    | "mods"
    | "datapacks"
    | "backups"
    | "schedules"
    | "webhooks"
    | null
  >(null);

  const RETURN_TAB_LABELS: Record<
    "console" | "players" | "files" | "mods" | "datapacks" | "backups" | "schedules" | "webhooks",
    string
  > = {
    console: t("server.detail.tab_console"),
    players: t("server.detail.tab_players"),
    files: t("server.detail.tab_files"),
    mods: t("server.detail.tab_mods"),
    datapacks: t("server.detail.tab_datapacks"),
    backups: t("server.detail.tab_backups"),
    schedules: t("server.detail.tab_schedules"),
    webhooks: t("server.detail.tab_webhooks"),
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
        setError(translateApiError(err, t, "server.detail.err_load"));
      } finally {
        if (!silent) {
          setLoading(false);
        }
      }
    },
    [serverId, t],
  );

  useEffect(() => {
    void loadServer(false);
  }, [loadServer]);

  const modsEligible = server ? isServerEligibleForMods(server) : false;

  useEffect(() => {
    if (server && !modsEligible && activeTab === "mods") {
      setActiveTab("console");
    }
  }, [server, modsEligible, activeTab]);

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
      const fallbackKey =
        action === "start"
          ? "server.detail.err_action_start"
          : action === "stop"
            ? "server.detail.err_action_stop"
            : "server.detail.err_action_restart";
      setError(translateApiError(err, t, fallbackKey));
    } finally {
      setBusy(false);
    }
  }

  if (loading && !server) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
        {t("server.detail.loading")}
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
          &larr; {t("server.detail.back_to_dashboard")}
        </button>
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-4 text-sm text-rose-700 dark:text-rose-200"
        >
          {error ?? t("server.detail.not_found")}
        </div>
      </div>
    );
  }

  const locked = server.active_operation !== "none" || busy;
  const isRunning = server.runtime_state === "running" || server.runtime_state === "starting";
  const presetBadgeLabel = getJvmPresetMeta(server.jvm_flags_preset, t).badgeLabel;

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div className="flex flex-wrap items-center gap-3">
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            &larr; {t("server.detail.back_to_servers")}
          </button>
          <div>
            <div className="flex flex-wrap items-center gap-2.5">
              <h1 className="text-xl font-semibold text-vp-text">{server.name}</h1>
              <RuntimeStateBadge
                state={server.runtime_state}
                health={server.runtime_health}
                oomKilled={server.last_oom_killed}
                crashCause={server.last_crash_cause}
              />
              <OperationBadge operation={server.active_operation} />
            </div>
            <p className="mt-0.5 font-mono text-xs text-vp-muted">
              {server.id} · {t("server.detail.port_label", { port: server.host_port })} ·{" "}
              {formatServerType(server.mc_type)}
              {server.modpack_platform
                ? ` · ${server.modpack_name ?? server.modpack_project_id} (${server.modpack_version_name ?? t("common.format.latest")})`
                : ` ${resolveDisplayVersion(server.mc_version, server.detected_mc_version, t).primary}`}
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
                {t("server.detail.action_stop")}
              </button>
              <button
                type="button"
                disabled={locked}
                onClick={() => void handleAction("restart")}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
              >
                {t("server.detail.action_restart")}
              </button>
            </>
          ) : (
            <button
              type="button"
              disabled={locked}
              onClick={() => void handleAction("start")}
              className="rounded-lg bg-emerald-600 px-3.5 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
            >
              {t("server.detail.action_start")}
            </button>
          )}
          <button
            type="button"
            disabled={locked}
            onClick={() => setEditOpen(true)}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            {t("server.detail.action_edit")}
          </button>
          {onOpenAudit && (
            <button
              type="button"
              onClick={() => onOpenAudit(server.id)}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
            >
              {t("server.detail.action_audit")}
            </button>
          )}
          <button
            type="button"
            disabled={locked}
            onClick={() => setDeleteOpen(true)}
            className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
          >
            {t("server.detail.action_delete")}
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

      {(server.last_error || server.runtime_state === "crashed") && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          <div className="flex flex-wrap items-start justify-between gap-3">
            <div>
              <span className="font-semibold">
                {server.last_crash_cause
                  ? t(`server.crashes.causes.${server.last_crash_cause}.label`)
                  : server.last_oom_killed
                    ? t("server.detail.oom_title")
                    : t("server.detail.last_error_title")}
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
                      onOpenDocs(
                        "/docs/dashboard-and-servers#troubleshooting-oomkilled-exit-code-137",
                      );
                    }}
                    className="font-medium underline hover:opacity-80"
                  >
                    {t("server.detail.troubleshoot_oom")} &rarr;
                  </a>
                </>
              )}
              {server.pre_upgrade_backup_failed && (
                <span className="mt-1 block text-xs">
                  {renderRichText(t("server.detail.pre_upgrade_failed_hint"), {
                    bold: (content) => <strong>{content}</strong>,
                  })}
                </span>
              )}
            </div>

            {((server.crash_count ?? 0) > 0 || server.runtime_state === "crashed") && (
              <button
                type="button"
                onClick={() => setCrashModalOpen(true)}
                className="shrink-0 rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-semibold text-rose-800 hover:bg-rose-500/25 dark:text-rose-100"
              >
                {t("server.crashes.open_diagnostics")}
              </button>
            )}
          </div>
        </div>
      )}

      <dl className="grid grid-cols-2 gap-3 sm:grid-cols-4">
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {server.modpack_platform
              ? t("server.detail.meta_modpack")
              : t("server.detail.meta_server_type")}
          </dt>
          <dd className="mt-1 text-sm font-medium text-vp-text">
            {server.modpack_platform
              ? `${formatServerType(server.mc_type)} · ${server.modpack_name ?? server.modpack_project_id}`
              : formatServerType(server.mc_type)}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {server.modpack_platform
              ? t("server.detail.meta_modpack_version")
              : t("server.detail.meta_mc_version")}
          </dt>
          <dd className="mt-1 flex items-center gap-2 text-sm font-medium text-vp-text">
            {server.modpack_platform ? (
              <span>{server.modpack_version_name ?? t("common.format.latest")}</span>
            ) : (
              (() => {
                const ver = resolveDisplayVersion(
                  server.mc_version,
                  server.detected_mc_version,
                  t,
                );
                return (
                  <>
                    <span>{ver.primary}</span>
                    {ver.isLatestTag && (
                      <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[11px] font-normal text-vp-muted">
                        {t("server.detail.meta_auto_latest")}
                      </span>
                    )}
                  </>
                );
              })()
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {t("server.detail.meta_memory_limit")}
          </dt>
          <dd className="mt-1 flex flex-wrap items-center gap-2 text-sm font-medium text-vp-text">
            <span>{server.memory_mb} MB</span>
            {presetBadgeLabel && (
              <span className="rounded bg-vp-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-vp-accent">
                {presetBadgeLabel}
              </span>
            )}
          </dd>
        </div>
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <dt className="text-xs font-medium text-vp-muted">
            {t("server.detail.meta_host_port")}
          </dt>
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
        aria-label={t("server.detail.tabs_aria")}
        className="flex items-center gap-1 overflow-x-auto border-b border-vp-border pb-2"
      >
        {(
          [
            { id: "console", labelKey: "server.detail.tab_console" },
            { id: "players", labelKey: "server.detail.tab_players" },
            { id: "files", labelKey: "server.detail.tab_files" },
            ...(modsEligible ? [{ id: "mods" as const, labelKey: "server.detail.tab_mods" }] : []),
            { id: "datapacks", labelKey: "server.detail.tab_datapacks" },
            { id: "config", labelKey: "server.detail.tab_config" },
            { id: "backups", labelKey: "server.detail.tab_backups" },
            { id: "schedules", labelKey: "server.detail.tab_schedules" },
            { id: "webhooks", labelKey: "server.detail.tab_webhooks" },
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
            className={`shrink-0 whitespace-nowrap rounded-lg px-3.5 py-1.5 text-sm font-medium transition-colors ${
              activeTab === tab.id
                ? "bg-vp-accent text-white"
                : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
            }`}
          >
            {t(tab.labelKey)}
          </button>
        ))}
      </div>

      {activeTab === "console" && (
        <div role="tabpanel">
          <ConsolePanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            crashCount={server.crash_count ?? 0}
            onOpenCrashDiagnostics={() => setCrashModalOpen(true)}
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
                      last_crash_cause:
                        payload.last_crash_cause !== undefined
                          ? payload.last_crash_cause
                          : prev.last_crash_cause,
                      last_crash_at:
                        payload.last_crash_at !== undefined
                          ? payload.last_crash_at
                          : prev.last_crash_at,
                    }
                  : prev,
              );
              if (payload.active_operation === "none" || payload.runtime_state === "crashed") {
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

      {activeTab === "mods" && modsEligible && (
        <div role="tabpanel">
          <ModsPanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            onOpenFiles={() => setActiveTab("files")}
            onOpenSettings={() => onOpenSettings?.()}
            onModsChanged={() => void loadServer(true)}
            onOpenDocs={onOpenDocs}
          />
        </div>
      )}

      {activeTab === "datapacks" && (
        <div role="tabpanel">
          <DatapacksPanel
            serverId={server.id}
            runtimeState={server.runtime_state}
            activeOperation={server.active_operation}
            onOpenFiles={() => setActiveTab("files")}
            onOpenSettings={() => onOpenSettings?.()}
            onDatapacksChanged={() => void loadServer(true)}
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

      <CrashDiagnosticsModal
        open={crashModalOpen}
        serverId={server.id}
        serverName={server.name}
        onClose={() => setCrashModalOpen(false)}
        onOpenDocs={onOpenDocs}
        onChanged={() => void loadServer(true)}
      />
    </div>
  );
}
