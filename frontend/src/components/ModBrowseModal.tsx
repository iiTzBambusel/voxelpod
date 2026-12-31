import { useCallback, useEffect, useRef, useState } from "react";
import {
  getServerModDetail,
  installServerMod,
  planServerModInstall,
  searchServerMods,
} from "../api/mods";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type {
  ModDetailResponse,
  ModPlanResponse,
  ModPlatform,
  ModSearchItem,
  ModSort,
} from "../types/mods";
import { formatBytes, formatDownloads } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";
import { formatModLoaderLabel } from "../utils/mods";

interface ModBrowseModalProps {
  open: boolean;
  serverId: string;
  loader: string;
  mcVersion: string;
  curseforgeConfigured: boolean;
  onClose: () => void;
  onInstalled: () => void;
  onOpenSettings: () => void;
  onOpenFiles: () => void;
}

export function ModBrowseModal({
  open,
  serverId,
  loader,
  mcVersion,
  curseforgeConfigured,
  onClose,
  onInstalled,
  onOpenSettings,
  onOpenFiles,
}: ModBrowseModalProps) {
  const { locale, t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const requestIdRef = useRef(0);
  const loadingRef = useRef(false);

  const [platform, setPlatform] = useState<ModPlatform>("modrinth");
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [sort, setSort] = useState<ModSort>("downloads");
  const [includeClientOnly, setIncludeClientOnly] = useState(false);

  const [items, setItems] = useState<ModSearchItem[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [cfConfigured, setCfConfigured] = useState(curseforgeConfigured);
  const [cfBestEffort, setCfBestEffort] = useState(false);
  const [initialLoading, setInitialLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);

  const [selectedMod, setSelectedMod] = useState<ModSearchItem | null>(null);
  const [detail, setDetail] = useState<ModDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [plan, setPlan] = useState<ModPlanResponse | null>(null);
  const [loadingPlan, setLoadingPlan] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      setSelectedMod(null);
      setDetail(null);
      setPlan(null);
      setDetailError(null);
      setCfConfigured(curseforgeConfigured);
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [open, curseforgeConfigured]);

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(queryInput);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const fetchPage = useCallback(
    async (targetPage: number, isReset: boolean) => {
      if (!open) return;
      const reqId = ++requestIdRef.current;
      loadingRef.current = true;
      if (isReset) {
        setInitialLoading(true);
        setLoadingMore(false);
        setBrowseError(null);
      } else {
        setLoadingMore(true);
      }

      try {
        const res = await searchServerMods(serverId, {
          platform,
          query: debouncedQuery,
          sort,
          include_client_only: includeClientOnly,
          page: targetPage,
          page_size: 12,
        });
        if (reqId !== requestIdRef.current) return;
        setCfConfigured(res.curseforge_configured);
        setCfBestEffort(res.client_side_filter_best_effort);
        if (isReset) {
          setItems(res.items);
        } else {
          setItems((prev) => {
            const seen = new Set(prev.map((p) => `${p.platform}:${p.project_id}`));
            return [...prev, ...res.items.filter((p) => !seen.has(`${p.platform}:${p.project_id}`))];
          });
        }
        setPage(res.page);
        setHasMore(
          res.page < res.total_pages &&
            res.items.length > 0 &&
            (platform !== "curseforge" || res.curseforge_configured),
        );
      } catch (err) {
        if (reqId !== requestIdRef.current) return;
        setBrowseError(translateApiError(err, t, "mods.errors.search"));
        if (isReset) {
          setItems([]);
          setHasMore(false);
        }
      } finally {
        if (reqId === requestIdRef.current) {
          loadingRef.current = false;
          setInitialLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [open, serverId, platform, debouncedQuery, sort, includeClientOnly, t],
  );

  useEffect(() => {
    if (!open || selectedMod) return;
    void fetchPage(1, true);
  }, [open, selectedMod, fetchPage]);

  useEffect(() => {
    if (!open || selectedMod || !hasMore) return;
    const sentinel = sentinelRef.current;
    const root = scrollRef.current;
    if (!sentinel || !root) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries[0]?.isIntersecting && !loadingRef.current && hasMore) {
          void fetchPage(page + 1, false);
        }
      },
      { root, rootMargin: "120px" },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [open, selectedMod, hasMore, page, fetchPage]);

  async function openModDetail(item: ModSearchItem) {
    setSelectedMod(item);
    setDetail(null);
    setPlan(null);
    setSelectedVersionId("");
    setDetailError(null);
    setLoadingDetail(true);
    try {
      const res = await getServerModDetail(serverId, item.platform, item.project_id);
      setDetail(res);
      const preferred =
        res.versions.find((v) => v.release_type === "release") ?? res.versions[0] ?? null;
      if (preferred) {
        setSelectedVersionId(preferred.version_id);
      }
    } catch (err) {
      setDetailError(translateApiError(err, t, "mods.errors.detail"));
    } finally {
      setLoadingDetail(false);
    }
  }

  useEffect(() => {
    if (!selectedMod || !selectedVersionId) {
      setPlan(null);
      return;
    }
    let cancelled = false;
    setLoadingPlan(true);
    setDetailError(null);
    void planServerModInstall(serverId, {
      platform: selectedMod.platform,
      project_id: selectedMod.project_id,
      version_id: selectedVersionId,
    })
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDetailError(translateApiError(err, t, "mods.errors.plan"));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingPlan(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [serverId, selectedMod, selectedVersionId, t]);

  async function handleInstall() {
    if (!selectedMod || !selectedVersionId) return;
    setInstalling(true);
    setDetailError(null);
    try {
      await installServerMod(serverId, {
        platform: selectedMod.platform,
        project_id: selectedMod.project_id,
        version_id: selectedVersionId,
      });
      onInstalled();
      onClose();
    } catch (err) {
      setDetailError(translateApiError(err, t, "mods.errors.install"));
    } finally {
      setInstalling(false);
    }
  }

  const loaderLabel = formatModLoaderLabel(loader);

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        if (!installing) onClose();
      }}
      className="m-auto w-full max-w-[95vw] sm:w-[90vw] sm:max-w-5xl max-h-[90vh] open:flex open:flex-col rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/70"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <div className="flex items-center gap-3">
          {selectedMod && (
            <button
              type="button"
              disabled={installing}
              onClick={() => {
                setSelectedMod(null);
                setDetail(null);
                setPlan(null);
                setDetailError(null);
              }}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
            >
              &larr; {t("mods.actions.back_to_results")}
            </button>
          )}
          <h2 className="text-base font-semibold text-vp-text">
            {selectedMod
              ? selectedMod.name
              : t("mods.browse.title", { loader: loaderLabel, mcVersion })}
          </h2>
        </div>
        <button
          type="button"
          disabled={installing}
          onClick={onClose}
          className="rounded-lg p-1 text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
          aria-label={t("common.actions.close")}
        >
          ✕
        </button>
      </div>

      {!selectedMod ? (
        <>
          <div className="space-y-3 border-b border-vp-border bg-vp-surface-muted/40 px-5 py-3.5">
            <div className="flex flex-wrap items-center justify-between gap-3">
              <div className="inline-flex rounded-lg border border-vp-border bg-vp-surface p-0.5">
                {(["modrinth", "curseforge"] as const).map((plat) => (
                  <button
                    key={plat}
                    type="button"
                    onClick={() => setPlatform(plat)}
                    className={`rounded-md px-3 py-1 text-xs font-medium transition-colors ${
                      platform === plat
                        ? "bg-vp-accent text-white"
                        : "text-vp-muted hover:text-vp-text"
                    }`}
                  >
                    {plat === "modrinth" ? "Modrinth" : "CurseForge"}
                  </button>
                ))}
              </div>

              <label className="inline-flex items-center gap-2 text-xs text-vp-text-secondary">
                <input
                  type="checkbox"
                  checked={includeClientOnly}
                  onChange={(e) => setIncludeClientOnly(e.target.checked)}
                  className="h-4 w-4 rounded border-vp-border-strong bg-vp-surface text-vp-accent"
                />
                {t("mods.browse.include_client_only")}
              </label>
            </div>

            <div className="flex flex-col gap-2 sm:flex-row">
              <input
                type="search"
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                value={queryInput}
                onChange={(e) => setQueryInput(e.target.value)}
                placeholder={t("mods.browse.search_placeholder")}
                className="min-w-0 flex-1 rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none"
              />
              <select
                value={sort}
                onChange={(e) => setSort(e.target.value as ModSort)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
              >
                <option value="downloads">{t("mods.browse.sort_downloads")}</option>
                <option value="updated">{t("mods.browse.sort_updated")}</option>
                <option value="newest">{t("mods.browse.sort_newest")}</option>
                <option value="relevance">{t("mods.browse.sort_relevance")}</option>
              </select>
            </div>

            {platform === "curseforge" && cfBestEffort && cfConfigured && (
              <p className="text-[11px] text-vp-muted">{t("mods.browse.cf_best_effort_hint")}</p>
            )}
          </div>

          <div ref={scrollRef} className="min-h-0 flex-1 space-y-3 overflow-y-auto px-5 py-4">
            {platform === "curseforge" && !cfConfigured ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-sm text-amber-900 dark:text-amber-200">
                <p className="font-semibold">{t("mods.browse.cf_missing_title")}</p>
                <p className="mt-1 text-xs">{t("mods.browse.cf_missing_body")}</p>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings();
                  }}
                  className="mt-3 rounded-lg border border-amber-500/50 bg-amber-500/15 px-3 py-1.5 text-xs font-semibold hover:bg-amber-500/25"
                >
                  {t("mods.actions.open_settings")}
                </button>
              </div>
            ) : initialLoading ? (
              <p className="py-8 text-center text-sm text-vp-muted">{t("mods.browse.loading")}</p>
            ) : browseError ? (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
              >
                {browseError}
              </div>
            ) : items.length === 0 ? (
              <p className="py-8 text-center text-sm text-vp-muted">
                {t("mods.browse.empty", { loader: loaderLabel, mcVersion })}
              </p>
            ) : (
              <div className="grid grid-cols-1 gap-3 md:grid-cols-2">
                {items.map((item) => {
                  const iconSrc = item.icon_url ? sanitizeHttpsHref(item.icon_url) : null;
                  return (
                    <button
                      key={`${item.platform}:${item.project_id}`}
                      type="button"
                      onClick={() => void openModDetail(item)}
                      className="flex items-start gap-3 rounded-xl border border-vp-border bg-vp-surface-muted/40 p-3.5 text-left transition-colors hover:border-vp-accent/60 hover:bg-vp-elevated"
                    >
                      {iconSrc ? (
                        <img
                          src={iconSrc}
                          alt=""
                          className="h-11 w-11 shrink-0 rounded-lg border border-vp-border object-cover"
                        />
                      ) : (
                        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-vp-border bg-vp-surface text-xs font-semibold text-vp-muted">
                          {item.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-1.5">
                          <span className="truncate text-sm font-semibold text-vp-text">
                            {item.name}
                          </span>
                          {item.installed && (
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
                              {t("mods.badges.installed")}
                            </span>
                          )}
                          {item.environment_side === "client_only" && (
                            <span className="rounded bg-amber-500/15 px-1.5 py-0.5 text-[11px] font-medium text-amber-800 dark:text-amber-200">
                              {t("mods.badges.client_only")}
                            </span>
                          )}
                        </div>
                        <p className="mt-1 line-clamp-2 text-xs text-vp-muted">{item.summary}</p>
                        <p className="mt-1.5 text-[11px] text-vp-text-secondary">
                          {item.author ? `${item.author} · ` : ""}
                          {t("mods.browse.downloads", {
                            count: formatDownloads(item.downloads, locale),
                          })}
                        </p>
                      </div>
                    </button>
                  );
                })}
              </div>
            )}

            <div ref={sentinelRef} className="h-2" />
            {loadingMore && (
              <p className="py-2 text-center text-xs text-vp-muted">
                {t("mods.browse.loading_more")}
              </p>
            )}
            {hasMore && !initialLoading && !loadingMore && items.length > 0 && (
              <div className="flex justify-center pt-1">
                <button
                  type="button"
                  onClick={() => void fetchPage(page + 1, false)}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {t("mods.actions.load_more")}
                </button>
              </div>
            )}
          </div>
        </>
      ) : (
        <>
          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4 text-sm">
            {loadingDetail ? (
              <p className="py-6 text-center text-vp-muted">{t("mods.browse.loading")}</p>
            ) : detail && detail.versions.length === 0 ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-900 dark:text-amber-200">
                {t("mods.browse.no_compatible_versions", { loader: loaderLabel, mcVersion })}
              </div>
            ) : detail ? (
              <>
                <p className="text-xs text-vp-text-secondary">{detail.summary}</p>
                <div>
                  <label className="mb-1.5 block text-xs font-medium text-vp-text-secondary">
                    {t("mods.browse.version_label")}
                  </label>
                  <select
                    value={selectedVersionId}
                    onChange={(e) => setSelectedVersionId(e.target.value)}
                    className="w-full rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                  >
                    {detail.versions.map((ver) => (
                      <option key={ver.version_id} value={ver.version_id}>
                        {ver.version_name} ({ver.release_type}) · {ver.filename} (
                        {formatBytes(ver.file_size_bytes)})
                      </option>
                    ))}
                  </select>
                </div>

                {loadingPlan && (
                  <p className="text-xs text-vp-muted">{t("mods.browse.loading_plan")}</p>
                )}

                {plan && (
                  <div className="space-y-3">
                    <div className="rounded-xl border border-vp-border bg-vp-surface-muted/60 p-3.5">
                      <p className="text-xs font-semibold text-vp-text">
                        {t("mods.browse.plan_primary")}
                      </p>
                      <div className="mt-1.5 flex flex-wrap items-center justify-between gap-2 text-xs">
                        <span className="font-medium text-vp-text">
                          {plan.primary.name} ·{" "}
                          <span className="font-mono text-vp-muted">{plan.primary.filename}</span>
                        </span>
                        <span className="text-vp-muted">
                          {formatBytes(plan.primary.file_size_bytes)}
                        </span>
                      </div>
                    </div>

                    <div className="rounded-xl border border-vp-border bg-vp-surface-muted/60 p-3.5">
                      <p className="text-xs font-semibold text-vp-text">
                        {t("mods.browse.plan_dependencies", { count: plan.dependencies.length })}
                      </p>
                      {plan.dependencies.length === 0 ? (
                        <p className="mt-1 text-xs text-vp-muted">
                          {t("mods.browse.plan_no_dependencies")}
                        </p>
                      ) : (
                        <ul className="mt-2 space-y-1.5 text-xs">
                          {plan.dependencies.map((dep) => (
                            <li
                              key={`${dep.platform}:${dep.project_id}`}
                              className="flex flex-wrap items-center justify-between gap-2"
                            >
                              <span className="text-vp-text-secondary">
                                {dep.name}{" "}
                                <span className="font-mono text-vp-muted">({dep.version_name})</span>
                              </span>
                              <div className="flex items-center gap-2">
                                {dep.already_installed && (
                                  <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] text-emerald-700 dark:text-emerald-300">
                                    {t("mods.badges.already_installed")}
                                  </span>
                                )}
                                <span className="text-vp-muted">
                                  {formatBytes(dep.file_size_bytes)}
                                </span>
                              </div>
                            </li>
                          ))}
                        </ul>
                      )}
                    </div>

                    {plan.optional_dependencies.length > 0 && (
                      <div className="rounded-xl border border-vp-border bg-vp-surface-muted/40 p-3.5">
                        <p className="text-xs font-semibold text-vp-text">
                          {t("mods.browse.plan_optional")}
                        </p>
                        <div className="mt-2 flex flex-wrap gap-1.5">
                          {plan.optional_dependencies.map((opt) => (
                            <button
                              key={`${opt.platform}:${opt.project_id}`}
                              type="button"
                              onClick={() => {
                                setSelectedMod(null);
                                setDetail(null);
                                setPlan(null);
                                setPlatform(opt.platform);
                                setQueryInput(opt.name);
                              }}
                              className="rounded-lg border border-vp-border-strong bg-vp-surface px-2.5 py-1 text-xs text-vp-text-secondary hover:bg-vp-elevated"
                            >
                              {opt.name}
                              {opt.already_installed ? ` ✓` : ""}
                            </button>
                          ))}
                        </div>
                      </div>
                    )}

                    {plan.incompatible_mods.length > 0 && (
                      <div className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-xs text-rose-700 dark:text-rose-200">
                        <p className="font-semibold">{t("mods.browse.plan_incompatible")}</p>
                        <ul className="mt-1 list-disc pl-5">
                          {plan.incompatible_mods.map((inc) => (
                            <li key={`${inc.platform}:${inc.project_id}`}>{inc.name}</li>
                          ))}
                        </ul>
                      </div>
                    )}

                    {!plan.can_install && plan.blocked_items.length > 0 && (
                      <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-900 dark:text-amber-200">
                        <p className="font-semibold">{t("mods.browse.cf_blocked_title")}</p>
                        <p className="mt-1">{t("mods.browse.cf_blocked_body")}</p>
                        <div className="mt-2.5 flex flex-wrap gap-2">
                          {plan.blocked_items.map((blocked) => {
                            const rawBlockedUrl =
                              blocked.manual_download_url ?? blocked.website_url;
                            const href = rawBlockedUrl ? sanitizeHttpsHref(rawBlockedUrl) : null;
                            return href ? (
                              <a
                                key={`${blocked.platform}:${blocked.project_id}`}
                                href={href}
                                target="_blank"
                                rel="noopener noreferrer"
                                className="rounded-lg border border-amber-500/50 bg-amber-500/15 px-2.5 py-1 font-medium hover:bg-amber-500/25"
                              >
                                {t("mods.browse.cf_manual_link", { name: blocked.name })} &nearr;
                              </a>
                            ) : null;
                          })}
                          <button
                            type="button"
                            onClick={() => {
                              onClose();
                              onOpenFiles();
                            }}
                            className="rounded-lg border border-vp-border-strong bg-vp-surface px-2.5 py-1 font-medium text-vp-text hover:bg-vp-elevated"
                          >
                            {t("mods.actions.open_files")}
                          </button>
                        </div>
                      </div>
                    )}
                  </div>
                )}
              </>
            ) : null}

            {detailError && (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-200"
              >
                {detailError}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
            <button
              type="button"
              disabled={installing}
              onClick={onClose}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
            >
              {t("common.actions.cancel")}
            </button>
            <button
              type="button"
              disabled={
                installing ||
                loadingDetail ||
                loadingPlan ||
                !plan ||
                !plan.can_install ||
                plan.primary.already_installed
              }
              onClick={() => void handleInstall()}
              className="rounded-lg bg-vp-accent px-4 py-1.5 text-sm font-semibold text-white hover:opacity-90 disabled:opacity-40"
            >
              {installing
                ? t("mods.actions.installing")
                : plan?.primary.already_installed
                  ? t("mods.badges.already_installed")
                  : t("mods.actions.install")}
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}
