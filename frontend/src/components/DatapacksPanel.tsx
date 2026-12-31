import { useCallback, useEffect, useMemo, useState } from "react";
import {
  checkServerDatapackUpdates,
  listServerDatapacks,
  toggleServerDatapack,
} from "../api/datapacks";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type {
  DatapackUpdateCandidate,
  InstalledDatapack,
  ServerDatapacksListResponse,
} from "../types/datapacks";
import {
  countAvailableDatapackUpdates,
  filterInstalledDatapacks,
  formatDatapackPlatformLabel,
  type DatapacksFilterKind,
} from "../utils/datapacks";
import { formatBytes } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";
import { DatapackActionModal, type DatapackActionState } from "./DatapackActionModal";
import { DatapackBrowseModal } from "./DatapackBrowseModal";
import { HelpLink } from "./HelpLink";

interface DatapacksPanelProps {
  serverId: string;
  runtimeState: string;
  activeOperation: string;
  onOpenFiles: () => void;
  onOpenSettings: () => void;
  onDatapacksChanged?: () => void;
  onOpenDocs?: (docPath: string) => void;
}

export function DatapacksPanel({
  serverId,
  runtimeState,
  activeOperation,
  onOpenFiles,
  onOpenSettings,
  onDatapacksChanged,
  onOpenDocs,
}: DatapacksPanelProps) {
  const { t } = useI18n();
  const [data, setData] = useState<ServerDatapacksListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<DatapacksFilterKind>("all");
  const [browseOpen, setBrowseOpen] = useState(false);
  const [actionState, setActionState] = useState<DatapackActionState | null>(null);
  const [togglingKey, setTogglingKey] = useState<string | null>(null);

  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updatesMap, setUpdatesMap] = useState<Map<string, DatapackUpdateCandidate>>(new Map());
  const [updateSummary, setUpdateSummary] = useState<{
    checkedCount: number;
    updatesCount: number;
  } | null>(null);

  const loadDatapacks = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listServerDatapacks(serverId);
      setData(res);
      setError(null);
    } catch (err) {
      setError(translateApiError(err, t, "datapacks.errors.load"));
    } finally {
      setLoading(false);
    }
  }, [serverId, t]);

  useEffect(() => {
    void loadDatapacks();
  }, [loadDatapacks]);

  useEffect(() => {
    if (activeOperation === "none") {
      void loadDatapacks();
    }
  }, [runtimeState, activeOperation, loadDatapacks]);

  const datapacks = useMemo(() => data?.datapacks ?? [], [data]);
  const readOnly =
    Boolean(data?.read_only) ||
    activeOperation !== "none" ||
    (runtimeState !== "stopped" && runtimeState !== "crashed");

  const readOnlyReason =
    activeOperation !== "none"
      ? "server_busy"
      : runtimeState !== "stopped" && runtimeState !== "crashed"
        ? "server_running"
        : data?.read_only_reason ?? null;

  const updateCount = useMemo(
    () => countAvailableDatapackUpdates(datapacks, updatesMap),
    [datapacks, updatesMap],
  );
  const managedCount = useMemo(
    () => datapacks.filter((d) => d.kind === "managed").length,
    [datapacks],
  );
  const unmanagedCount = useMemo(
    () => datapacks.filter((d) => d.kind === "unmanaged").length,
    [datapacks],
  );
  const disabledCount = useMemo(
    () => datapacks.filter((d) => !d.enabled).length,
    [datapacks],
  );

  const filteredDatapacks = useMemo(
    () => filterInstalledDatapacks(datapacks, { query, filter, updatesById: updatesMap }),
    [datapacks, query, filter, updatesMap],
  );

  async function handleCheckUpdates() {
    setCheckingUpdates(true);
    setError(null);
    try {
      const res = await checkServerDatapackUpdates(serverId);
      const next = new Map<string, DatapackUpdateCandidate>();
      for (const item of res.updates) {
        next.set(item.datapack_id, item);
      }
      setUpdatesMap(next);
      setUpdateSummary({
        checkedCount: managedCount,
        updatesCount: res.updates.length,
      });
    } catch (err) {
      setError(translateApiError(err, t, "datapacks.errors.check_updates"));
    } finally {
      setCheckingUpdates(false);
    }
  }

  async function handleEnableOrDisable(dp: InstalledDatapack) {
    if (readOnly || !dp.can_toggle) return;
    if (dp.enabled && dp.kind === "managed" && dp.dependents.length > 0) {
      setActionState({ kind: "disable", datapack: dp });
      return;
    }
    const key = dp.id ?? dp.disk_filename;
    setTogglingKey(key);
    setError(null);
    try {
      await toggleServerDatapack(serverId, {
        datapack_id: dp.kind === "managed" ? dp.id : null,
        filename: dp.kind === "unmanaged" ? dp.disk_filename : null,
        enabled: !dp.enabled,
      });
      await loadDatapacks();
      onDatapacksChanged?.();
    } catch (err) {
      setError(translateApiError(err, t, "datapacks.errors.toggle"));
    } finally {
      setTogglingKey(null);
    }
  }

  if (loading && !data) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-6 text-sm text-vp-muted">
        {t("common.states.loading")}
      </div>
    );
  }

  const worldName = data?.world_name ?? "world";
  const resolvedMc = data?.resolved_mc_version ?? null;
  const versionUnresolved = Boolean(data?.version_unresolved) || !resolvedMc;

  return (
    <div className="space-y-4">
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <div>
            <div className="flex flex-wrap items-center gap-2">
              <h2 className="text-base font-semibold text-vp-text">{t("datapacks.title")}</h2>
              <HelpLink
                to="/docs/mods-and-datapacks#datapacks-browser"
                onNavigate={onOpenDocs}
                label={t("datapacks.help_label")}
              />
              <span className="rounded-full border border-vp-border bg-vp-bg/60 px-2.5 py-0.5 text-xs text-vp-muted">
                {t("datapacks.badges.world", { worldName })}
              </span>
            </div>
            <p className="mt-1 text-xs text-vp-muted">
              {versionUnresolved
                ? t("datapacks.subtitle_unresolved", { worldName })
                : t("datapacks.subtitle", { worldName, mcVersion: resolvedMc ?? "" })}
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {managedCount > 0 && !versionUnresolved && (
              <button
                type="button"
                disabled={checkingUpdates}
                onClick={() => void handleCheckUpdates()}
                className="rounded-lg border border-vp-border px-3 py-2 text-xs font-medium text-vp-text hover:bg-vp-elevated disabled:opacity-50"
              >
                {checkingUpdates
                  ? t("datapacks.actions.checking_updates")
                  : t("datapacks.actions.check_updates")}
              </button>
            )}
            <button
              type="button"
              disabled={readOnly || versionUnresolved}
              onClick={() => setBrowseOpen(true)}
              className="rounded-lg bg-vp-accent px-3.5 py-2 text-xs font-medium text-white hover:bg-vp-accent-hover disabled:opacity-50"
            >
              {t("datapacks.actions.add_datapacks")}
            </button>
          </div>
        </div>

        {data && !data.world_exists && (
          <div className="mt-4 rounded-xl border border-sky-500/35 bg-sky-500/10 px-3.5 py-2.5 text-xs text-sky-200">
            {t("datapacks.banners.world_not_generated", { worldName })}
          </div>
        )}

        {readOnly && (
          <div className="mt-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            {readOnlyReason === "server_busy"
              ? t("datapacks.banners.read_only_busy")
              : t("datapacks.banners.read_only_running")}
          </div>
        )}

        {versionUnresolved && (
          <div className="mt-3 rounded-xl border border-amber-500/40 bg-amber-500/10 px-3.5 py-2.5 text-xs text-amber-200">
            {t("datapacks.banners.latest_unresolved")}
          </div>
        )}

        {updateSummary && (
          <div className="mt-3 rounded-xl border border-vp-border bg-vp-bg/60 px-3.5 py-2.5 text-xs text-vp-text">
            {updateSummary.updatesCount > 0
              ? t("datapacks.banners.updates_summary", {
                  count: updateSummary.checkedCount,
                  updates: updateSummary.updatesCount,
                })
              : t("datapacks.banners.updates_none", {
                  count: updateSummary.checkedCount,
                })}
          </div>
        )}

        {error && (
          <div className="mt-3 rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
            {error}
          </div>
        )}
      </div>

      <div className="rounded-2xl border border-vp-border bg-vp-surface p-5">
        <div className="flex flex-col gap-3 sm:flex-row sm:items-center sm:justify-between">
          <input
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("datapacks.filters.search_placeholder")}
            className="w-full rounded-lg border border-vp-border bg-vp-bg px-3 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none sm:max-w-xs"
          />

          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "all", label: t("datapacks.filters.all", { count: datapacks.length }) },
                { id: "managed", label: t("datapacks.filters.managed", { count: managedCount }) },
                {
                  id: "unmanaged",
                  label: t("datapacks.filters.unmanaged", { count: unmanagedCount }),
                },
                { id: "disabled", label: t("datapacks.filters.disabled", { count: disabledCount }) },
                { id: "updates", label: t("datapacks.filters.updates", { count: updateCount }) },
              ] as const
            ).map((chip) => (
              <button
                key={chip.id}
                type="button"
                onClick={() => setFilter(chip.id)}
                className={`rounded-lg px-2.5 py-1.5 text-xs font-medium transition-colors ${
                  filter === chip.id
                    ? "bg-vp-accent text-white"
                    : "border border-vp-border bg-vp-bg/60 text-vp-muted hover:text-vp-text"
                }`}
              >
                {chip.label}
              </button>
            ))}
          </div>
        </div>

        <div className="mt-4 space-y-2.5">
          {datapacks.length === 0 ? (
            <div className="rounded-xl border border-dashed border-vp-border py-10 text-center text-sm text-vp-muted">
              {t("datapacks.empty.no_datapacks", { worldName })}
            </div>
          ) : filteredDatapacks.length === 0 ? (
            <div className="rounded-xl border border-dashed border-vp-border py-10 text-center text-sm text-vp-muted">
              {t("datapacks.empty.no_filter_matches")}
            </div>
          ) : (
            filteredDatapacks.map((dp) => {
              const itemKey = dp.id ?? dp.disk_filename;
              const updateCandidate = dp.id ? updatesMap.get(dp.id) : undefined;
              const safeIcon = sanitizeHttpsHref(dp.icon_url ?? "");
              const safeSite = sanitizeHttpsHref(dp.website_url ?? "");
              const isBusy = togglingKey === itemKey;

              return (
                <div
                  key={itemKey}
                  className={`flex flex-col gap-3 rounded-xl border border-vp-border bg-vp-bg/50 p-3.5 sm:flex-row sm:items-center sm:justify-between ${
                    !dp.enabled ? "opacity-75" : ""
                  }`}
                >
                  <div className="flex min-w-0 items-start gap-3">
                    {safeIcon ? (
                      <img
                        src={safeIcon}
                        alt=""
                        className="h-10 w-10 shrink-0 rounded-lg border border-vp-border object-cover"
                      />
                    ) : (
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-vp-border bg-vp-elevated text-xs font-semibold text-vp-muted">
                        {dp.entry_type === "directory" ? "DIR" : "ZIP"}
                      </div>
                    )}
                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {safeSite ? (
                          <a
                            href={safeSite}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="font-semibold text-vp-text hover:text-vp-accent hover:underline"
                          >
                            {dp.name}
                          </a>
                        ) : (
                          <span className="font-semibold text-vp-text">{dp.name}</span>
                        )}

                        {dp.kind === "managed" ? (
                          <span className="rounded-full bg-vp-accent/15 px-2 py-0.5 text-[11px] font-medium text-vp-accent">
                            {formatDatapackPlatformLabel(dp.platform) ||
                              t("datapacks.badges.managed")}
                          </span>
                        ) : (
                          <span className="rounded-full bg-vp-elevated px-2 py-0.5 text-[11px] font-medium text-vp-muted">
                            {t("datapacks.badges.unmanaged")}
                          </span>
                        )}

                        {dp.entry_type === "directory" && (
                          <span className="rounded-full bg-sky-500/15 px-2 py-0.5 text-[11px] font-medium text-sky-300">
                            {t("datapacks.badges.folder")}
                          </span>
                        )}

                        {dp.version_name && (
                          <span className="rounded-full border border-vp-border px-2 py-0.5 text-[11px] text-vp-muted">
                            {dp.version_name}
                          </span>
                        )}

                        {dp.installed_as_dependency && (
                          <span className="rounded-full border border-vp-border px-2 py-0.5 text-[11px] text-vp-muted">
                            {t("datapacks.badges.dependency")}
                          </span>
                        )}

                        {!dp.enabled && (
                          <span className="rounded-full bg-amber-500/15 px-2 py-0.5 text-[11px] font-medium text-amber-300">
                            {t("datapacks.badges.disabled")}
                          </span>
                        )}

                        {updateCandidate && (
                          <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                            {t("datapacks.badges.update_available", {
                              version: updateCandidate.latest_version_name,
                            })}
                          </span>
                        )}
                      </div>

                      <div className="mt-1 text-xs text-vp-muted">
                        {t("datapacks.labels.file_meta", {
                          filename: dp.disk_filename,
                          size: formatBytes(dp.file_size_bytes),
                        })}
                      </div>

                      {dp.kind === "unmanaged" && (
                        <div className="mt-1 text-[11px] text-vp-muted">
                          {dp.entry_type === "directory"
                            ? t("datapacks.empty.unmanaged_folder_hint")
                            : t("datapacks.empty.unmanaged_archive_hint")}
                        </div>
                      )}

                      {dp.dependents.length > 0 && (
                        <div className="mt-1 text-[11px] text-amber-300/90">
                          {t("datapacks.labels.required_by", {
                            names: dp.dependents.map((d) => d.name).join(", "),
                          })}
                        </div>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-2">
                    {updateCandidate && (
                      <button
                        type="button"
                        disabled={readOnly}
                        onClick={() =>
                          setActionState({
                            kind: "update",
                            datapack: dp,
                            candidate: updateCandidate,
                          })
                        }
                        className="rounded-lg bg-emerald-600 px-2.5 py-1.5 text-xs font-medium text-white hover:bg-emerald-500 disabled:opacity-50"
                      >
                        {t("datapacks.actions.update")}
                      </button>
                    )}

                    {dp.can_toggle && (
                      <button
                        type="button"
                        disabled={readOnly || isBusy}
                        onClick={() => void handleEnableOrDisable(dp)}
                        className="rounded-lg border border-vp-border px-2.5 py-1.5 text-xs font-medium text-vp-text hover:bg-vp-elevated disabled:opacity-50"
                      >
                        {isBusy
                          ? t("datapacks.actions.toggling")
                          : dp.enabled
                            ? t("datapacks.actions.disable")
                            : t("datapacks.actions.enable")}
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={readOnly}
                      onClick={() => setActionState({ kind: "remove", datapack: dp })}
                      className="rounded-lg border border-red-500/40 px-2.5 py-1.5 text-xs font-medium text-red-300 hover:bg-red-500/15 disabled:opacity-50"
                    >
                      {t("datapacks.actions.remove")}
                    </button>
                  </div>
                </div>
              );
            })
          )}
        </div>
      </div>

      {resolvedMc && (
        <DatapackBrowseModal
          open={browseOpen}
          serverId={serverId}
          worldName={worldName}
          mcVersion={resolvedMc}
          curseforgeConfigured={Boolean(data?.curseforge_configured)}
          onClose={() => setBrowseOpen(false)}
          onInstalled={() => {
            void loadDatapacks();
            onDatapacksChanged?.();
          }}
          onOpenSettings={onOpenSettings}
          onOpenFiles={onOpenFiles}
        />
      )}

      <DatapackActionModal
        serverId={serverId}
        worldName={worldName}
        action={actionState}
        onClose={() => setActionState(null)}
        onCompleted={() => {
          void loadDatapacks();
          onDatapacksChanged?.();
        }}
        onOpenFiles={onOpenFiles}
      />
    </div>
  );
}
