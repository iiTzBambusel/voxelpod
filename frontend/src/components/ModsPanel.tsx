import { useCallback, useEffect, useMemo, useState } from "react";
import { checkServerModUpdates, listServerMods, toggleServerMod } from "../api/mods";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type {
  InstalledMod,
  ModUpdateCandidate,
  ServerModsListResponse,
} from "../types/mods";
import { formatBytes } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";
import {
  countAvailableUpdates,
  filterInstalledMods,
  formatModLoaderLabel,
  formatModPlatformLabel,
  type ModsFilterKind,
} from "../utils/mods";
import { HelpLink } from "./HelpLink";
import { ModActionModal, type ModActionState } from "./ModActionModal";
import { ModBrowseModal } from "./ModBrowseModal";

interface ModsPanelProps {
  serverId: string;
  runtimeState: string;
  activeOperation: string;
  onOpenFiles: () => void;
  onOpenSettings: () => void;
  onModsChanged?: () => void;
  onOpenDocs?: (docPath: string) => void;
}

export function ModsPanel({
  serverId,
  runtimeState,
  activeOperation,
  onOpenFiles,
  onOpenSettings,
  onModsChanged,
  onOpenDocs,
}: ModsPanelProps) {
  const { t } = useI18n();
  const [data, setData] = useState<ServerModsListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [query, setQuery] = useState("");
  const [filter, setFilter] = useState<ModsFilterKind>("all");
  const [browseOpen, setBrowseOpen] = useState(false);
  const [actionState, setActionState] = useState<ModActionState | null>(null);
  const [togglingKey, setTogglingKey] = useState<string | null>(null);

  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updatesMap, setUpdatesMap] = useState<Map<string, ModUpdateCandidate>>(new Map());
  const [updateSummary, setUpdateSummary] = useState<{
    checkedCount: number;
    updatesCount: number;
    warnings: string[];
  } | null>(null);

  const loadMods = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listServerMods(serverId);
      setData(res);
      setError(null);
    } catch (err) {
      setError(translateApiError(err, t, "mods.errors.load"));
    } finally {
      setLoading(false);
    }
  }, [serverId, t]);

  useEffect(() => {
    void loadMods();
  }, [loadMods]);

  useEffect(() => {
    if (activeOperation === "none") {
      void loadMods();
    }
  }, [runtimeState, activeOperation, loadMods]);

  const mods = useMemo(() => data?.mods ?? [], [data]);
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
    () => countAvailableUpdates(mods, updatesMap),
    [mods, updatesMap],
  );
  const managedCount = useMemo(
    () => mods.filter((m) => m.kind === "managed").length,
    [mods],
  );
  const unmanagedCount = useMemo(
    () => mods.filter((m) => m.kind === "unmanaged").length,
    [mods],
  );
  const disabledCount = useMemo(
    () => mods.filter((m) => !m.enabled).length,
    [mods],
  );

  const filteredMods = useMemo(
    () => filterInstalledMods(mods, { query, filter, updatesByModId: updatesMap }),
    [mods, query, filter, updatesMap],
  );

  async function handleCheckUpdates() {
    setCheckingUpdates(true);
    setError(null);
    try {
      const res = await checkServerModUpdates(serverId);
      const next = new Map<string, ModUpdateCandidate>();
      for (const item of res.updates) {
        next.set(item.mod_id, item);
      }
      setUpdatesMap(next);
      setUpdateSummary({
        checkedCount: res.checked_count,
        updatesCount: res.updates.length,
        warnings: res.warnings,
      });
    } catch (err) {
      setError(translateApiError(err, t, "mods.errors.check_updates"));
    } finally {
      setCheckingUpdates(false);
    }
  }

  async function handleEnableOrDisable(mod: InstalledMod) {
    if (readOnly) return;
    if (mod.enabled && mod.kind === "managed" && mod.dependents.length > 0) {
      setActionState({ kind: "disable", mod });
      return;
    }
    const key = mod.id ?? mod.disk_filename;
    setTogglingKey(key);
    setError(null);
    try {
      await toggleServerMod(serverId, {
        mod_id: mod.kind === "managed" ? mod.id : null,
        filename: mod.kind === "unmanaged" ? mod.disk_filename : null,
        enabled: !mod.enabled,
      });
      await loadMods();
    } catch (err) {
      setError(translateApiError(err, t, "mods.errors.toggle"));
    } finally {
      setTogglingKey(null);
    }
  }

  if (loading && !data) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-6 text-center text-sm text-vp-muted">
        {t("common.app.loading")}
      </div>
    );
  }

  const loaderLabel = formatModLoaderLabel(data?.loader);
  const resolvedMc = data?.resolved_mc_version;
  const canBrowse = Boolean(data?.eligible && !data?.version_unresolved && resolvedMc);

  return (
    <div className="space-y-4">
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-2xl border border-vp-border bg-vp-surface p-4">
        <div>
          <div className="flex flex-wrap items-center gap-2">
            <h2 className="text-base font-semibold text-vp-text">{t("mods.title")}</h2>
            <HelpLink
              to="/docs/mods-and-datapacks#mods-browser"
              onNavigate={onOpenDocs}
              label={t("mods.help_label")}
            />
            {data?.loader && (
              <span className="rounded-full bg-vp-accent-soft px-2.5 py-0.5 text-xs font-medium text-vp-accent">
                {loaderLabel}
              </span>
            )}
            {resolvedMc && (
              <span className="rounded-full bg-vp-surface-muted px-2.5 py-0.5 font-mono text-xs text-vp-text-secondary">
                {resolvedMc}
              </span>
            )}
          </div>
          <p className="mt-1 text-xs text-vp-muted">
            {resolvedMc
              ? t("mods.subtitle", { loader: loaderLabel, mcVersion: resolvedMc })
              : t("mods.subtitle_unresolved")}
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <button
            type="button"
            disabled={!canBrowse || checkingUpdates || managedCount === 0}
            onClick={() => void handleCheckUpdates()}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            {checkingUpdates ? t("mods.actions.checking_updates") : t("mods.actions.check_updates")}
          </button>
          <button
            type="button"
            disabled={readOnly || !canBrowse}
            onClick={() => setBrowseOpen(true)}
            className="rounded-lg bg-vp-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:opacity-90 disabled:opacity-40"
          >
            + {t("mods.actions.add_mods")}
          </button>
        </div>
      </div>

      {readOnly && readOnlyReason && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-900 dark:text-amber-200">
          {readOnlyReason === "server_busy"
            ? t("mods.banners.read_only_busy")
            : t("mods.banners.read_only_running")}
        </div>
      )}

      {data?.version_unresolved && (
        <div className="rounded-xl border border-amber-500/35 bg-amber-500/10 p-3.5 text-xs text-amber-900 dark:text-amber-200">
          {t("mods.banners.latest_unresolved")}
        </div>
      )}

      {updateSummary && (
        <div className="rounded-xl border border-vp-border bg-vp-surface-muted/60 p-3 text-xs text-vp-text-secondary">
          <p>
            {updateSummary.updatesCount > 0
              ? t("mods.banners.updates_summary", {
                  count: updateSummary.checkedCount,
                  updates: updateSummary.updatesCount,
                })
              : t("mods.banners.updates_none", { count: updateSummary.checkedCount })}
          </p>
          {updateSummary.warnings.map((warn) => (
            <p key={warn} className="mt-1 text-amber-700 dark:text-amber-300">
              {warn}
            </p>
          ))}
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-xs text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <div className="flex flex-col gap-3 rounded-2xl border border-vp-border bg-vp-surface p-4">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="flex flex-wrap items-center gap-1.5">
            {(
              [
                { id: "all", label: t("mods.filters.all", { count: mods.length }) },
                { id: "managed", label: t("mods.filters.managed", { count: managedCount }) },
                { id: "unmanaged", label: t("mods.filters.unmanaged", { count: unmanagedCount }) },
                { id: "disabled", label: t("mods.filters.disabled", { count: disabledCount }) },
                { id: "updates", label: t("mods.filters.updates", { count: updateCount }) },
              ] as const
            ).map((btn) => (
              <button
                key={btn.id}
                type="button"
                onClick={() => setFilter(btn.id)}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition-colors ${
                  filter === btn.id
                    ? "bg-vp-accent text-white"
                    : "bg-vp-surface-muted text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {btn.label}
              </button>
            ))}
          </div>

          <input
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            value={query}
            onChange={(e) => setQuery(e.target.value)}
            placeholder={t("mods.filters.search_placeholder")}
            className="w-full rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none sm:w-64"
          />
        </div>

        {filteredMods.length === 0 ? (
          <p className="py-6 text-center text-xs text-vp-muted">
            {mods.length === 0 ? t("mods.empty.no_mods") : t("mods.empty.no_filter_matches")}
          </p>
        ) : (
          <ul className="divide-y divide-vp-border">
            {filteredMods.map((mod) => {
              const key = mod.id ?? mod.disk_filename;
              const updateCandidate = mod.id ? updatesMap.get(mod.id) : undefined;
              const iconSrc = mod.icon_url ? sanitizeHttpsHref(mod.icon_url) : null;
              const webHref = mod.website_url ? sanitizeHttpsHref(mod.website_url) : null;
              const isToggling = togglingKey === key;

              return (
                <li
                  key={key}
                  className="flex flex-col gap-3 py-3 first:pt-1 last:pb-1 sm:flex-row sm:items-center sm:justify-between"
                >
                  <div className="flex min-w-0 items-start gap-3">
                    {iconSrc ? (
                      <img
                        src={iconSrc}
                        alt=""
                        className="h-10 w-10 shrink-0 rounded-lg border border-vp-border object-cover"
                      />
                    ) : (
                      <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-vp-border bg-vp-surface-muted text-xs font-semibold text-vp-muted">
                        {mod.name.slice(0, 2).toUpperCase()}
                      </div>
                    )}

                    <div className="min-w-0 flex-1">
                      <div className="flex flex-wrap items-center gap-1.5">
                        {webHref ? (
                          <a
                            href={webHref}
                            target="_blank"
                            rel="noopener noreferrer"
                            className="truncate text-sm font-semibold text-vp-text hover:text-vp-accent"
                          >
                            {mod.name}
                          </a>
                        ) : (
                          <span className="truncate text-sm font-semibold text-vp-text">
                            {mod.name}
                          </span>
                        )}

                        {mod.kind === "managed" ? (
                          <span className="rounded bg-vp-accent-soft px-1.5 py-0.5 text-[11px] font-medium text-vp-accent">
                            {formatModPlatformLabel(mod.platform)}
                          </span>
                        ) : (
                          <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[11px] font-medium text-vp-muted ring-1 ring-vp-border">
                            {t("mods.badges.unmanaged")}
                          </span>
                        )}

                        {mod.version_name && (
                          <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 font-mono text-[11px] text-vp-text-secondary">
                            {mod.version_name}
                          </span>
                        )}

                        {mod.installed_as_dependency && (
                          <span className="rounded bg-vp-surface-muted px-1.5 py-0.5 text-[11px] text-vp-muted">
                            {t("mods.badges.dependency")}
                          </span>
                        )}

                        {!mod.enabled && (
                          <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:text-amber-200">
                            {t("mods.badges.disabled")}
                          </span>
                        )}

                        {updateCandidate && (
                          <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                            {t("mods.badges.update_available", {
                              version: updateCandidate.latest_version_name,
                            })}
                          </span>
                        )}
                      </div>

                      <p className="mt-1 truncate font-mono text-[11px] text-vp-muted">
                        {t("mods.labels.file_meta", {
                          filename: mod.disk_filename,
                          size: formatBytes(mod.file_size_bytes),
                        })}
                      </p>

                      {mod.kind === "unmanaged" && (
                        <p className="mt-0.5 text-[11px] text-vp-muted">
                          {t("mods.empty.unmanaged_hint")}
                        </p>
                      )}

                      {mod.dependents.length > 0 && (
                        <p className="mt-0.5 text-[11px] text-vp-text-secondary">
                          {t("mods.labels.required_by", {
                            names: mod.dependents.map((d) => d.name).join(", "),
                          })}
                        </p>
                      )}
                    </div>
                  </div>

                  <div className="flex flex-wrap items-center gap-1.5 sm:shrink-0">
                    {updateCandidate && mod.kind === "managed" && (
                      <button
                        type="button"
                        disabled={readOnly || isToggling}
                        onClick={() =>
                          setActionState({ kind: "update", mod, candidate: updateCandidate })
                        }
                        className="rounded-lg bg-emerald-600 px-2.5 py-1 text-xs font-semibold text-white hover:bg-emerald-500 disabled:opacity-40"
                      >
                        {t("mods.actions.update")}
                      </button>
                    )}

                    <button
                      type="button"
                      disabled={readOnly || isToggling}
                      onClick={() => void handleEnableOrDisable(mod)}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                    >
                      {isToggling
                        ? t("mods.actions.toggling")
                        : mod.enabled
                          ? t("mods.actions.disable")
                          : t("mods.actions.enable")}
                    </button>

                    <button
                      type="button"
                      disabled={readOnly || isToggling}
                      onClick={() => setActionState({ kind: "remove", mod })}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
                    >
                      {t("mods.actions.remove")}
                    </button>
                  </div>
                </li>
              );
            })}
          </ul>
        )}
      </div>

      {canBrowse && resolvedMc && data?.loader && (
        <ModBrowseModal
          open={browseOpen}
          serverId={serverId}
          loader={data.loader}
          mcVersion={resolvedMc}
          curseforgeConfigured={data.curseforge_configured}
          onClose={() => setBrowseOpen(false)}
          onInstalled={() => {
            void loadMods();
            onModsChanged?.();
          }}
          onOpenSettings={onOpenSettings}
          onOpenFiles={onOpenFiles}
        />
      )}

      <ModActionModal
        serverId={serverId}
        action={actionState}
        onClose={() => setActionState(null)}
        onCompleted={() => {
          setUpdatesMap((prev) => {
            if (actionState?.kind !== "update" && actionState?.kind !== "remove") {
              return prev;
            }
            if (!actionState.mod.id || !prev.has(actionState.mod.id)) {
              return prev;
            }
            const next = new Map(prev);
            next.delete(actionState.mod.id);
            return next;
          });
          void loadMods();
          onModsChanged?.();
        }}
        onOpenFiles={onOpenFiles}
      />
    </div>
  );
}
