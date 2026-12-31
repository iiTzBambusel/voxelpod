import { useCallback, useEffect, useRef, useState } from "react";
import {
  getServerDatapackDetail,
  installServerDatapack,
  planServerDatapackInstall,
  searchServerDatapacks,
} from "../api/datapacks";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type {
  DatapackDetailResponse,
  DatapackPlanResponse,
  DatapackPlatform,
  DatapackSearchItem,
  DatapackSort,
} from "../types/datapacks";
import { formatBytes, formatDownloads } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";

interface DatapackBrowseModalProps {
  open: boolean;
  serverId: string;
  worldName: string;
  mcVersion: string;
  curseforgeConfigured: boolean;
  onClose: () => void;
  onInstalled: () => void;
  onOpenSettings: () => void;
  onOpenFiles: () => void;
}

export function DatapackBrowseModal({
  open,
  serverId,
  worldName,
  mcVersion,
  curseforgeConfigured,
  onClose,
  onInstalled,
  onOpenSettings,
  onOpenFiles,
}: DatapackBrowseModalProps) {
  const { locale, t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const scrollRef = useRef<HTMLDivElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);
  const requestIdRef = useRef(0);
  const loadingRef = useRef(false);

  const [platform, setPlatform] = useState<DatapackPlatform>("modrinth");
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [sort, setSort] = useState<DatapackSort>("downloads");

  const [items, setItems] = useState<DatapackSearchItem[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [cfConfigured, setCfConfigured] = useState(curseforgeConfigured);
  const [initialLoading, setInitialLoading] = useState(false);
  const [loadingMore, setLoadingMore] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);

  const [selectedPack, setSelectedPack] = useState<DatapackSearchItem | null>(null);
  const [detail, setDetail] = useState<DatapackDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [plan, setPlan] = useState<DatapackPlanResponse | null>(null);
  const [loadingPlan, setLoadingPlan] = useState(false);
  const [installing, setInstalling] = useState(false);
  const [detailError, setDetailError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open) {
      setSelectedPack(null);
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
        const res = await searchServerDatapacks(serverId, {
          platform,
          query: debouncedQuery,
          sort,
          page: targetPage,
          page_size: 12,
        });
        if (reqId !== requestIdRef.current) return;
        setCfConfigured(res.curseforge_configured);
        setItems((prev) => {
          if (isReset) return res.items;
          const seen = new Set(prev.map((item) => `${item.platform}:${item.project_id}`));
          const appended = res.items.filter(
            (item) => !seen.has(`${item.platform}:${item.project_id}`),
          );
          return [...prev, ...appended];
        });
        setPage(targetPage);
        setHasMore(targetPage < res.total_pages && res.items.length > 0);
      } catch (err) {
        if (reqId !== requestIdRef.current) return;
        setBrowseError(translateApiError(err, t, "datapacks.errors.search"));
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
    [open, serverId, platform, debouncedQuery, sort, t],
  );

  useEffect(() => {
    if (!open) return;
    if (platform === "curseforge" && !cfConfigured) {
      setItems([]);
      setHasMore(false);
      setBrowseError(null);
      return;
    }
    if (scrollRef.current) {
      scrollRef.current.scrollTop = 0;
    }
    void fetchPage(1, true);
  }, [open, platform, cfConfigured, debouncedQuery, sort, fetchPage]);

  useEffect(() => {
    if (!open || selectedPack || !hasMore) return;
    const root = scrollRef.current;
    const target = sentinelRef.current;
    if (!root || !target) return;

    const observer = new IntersectionObserver(
      (entries) => {
        if (entries.some((e) => e.isIntersecting) && !loadingRef.current && hasMore) {
          void fetchPage(page + 1, false);
        }
      },
      { root, rootMargin: "160px" },
    );
    observer.observe(target);
    return () => observer.disconnect();
  }, [open, selectedPack, hasMore, page, fetchPage]);

  async function openPackDetail(item: DatapackSearchItem) {
    setSelectedPack(item);
    setDetail(null);
    setPlan(null);
    setDetailError(null);
    setSelectedVersionId("");
    setLoadingDetail(true);
    try {
      const res = await getServerDatapackDetail(serverId, item.platform, item.project_id);
      setDetail(res);
      if (res.versions.length > 0) {
        const preferred =
          res.versions.find((v) => v.release_type === "release") ?? res.versions[0];
        setSelectedVersionId(preferred.version_id);
      }
    } catch (err) {
      setDetailError(translateApiError(err, t, "datapacks.errors.detail"));
    } finally {
      setLoadingDetail(false);
    }
  }

  useEffect(() => {
    if (!selectedPack || !selectedVersionId) return;
    let cancelled = false;
    setLoadingPlan(true);
    setDetailError(null);
    void planServerDatapackInstall(serverId, {
      platform: selectedPack.platform,
      project_id: selectedPack.project_id,
      version_id: selectedVersionId,
    })
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setDetailError(translateApiError(err, t, "datapacks.errors.plan"));
          setPlan(null);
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
  }, [selectedPack, selectedVersionId, serverId, t]);

  async function handleInstall() {
    if (!selectedPack || !selectedVersionId || !plan || !plan.can_install) return;
    setInstalling(true);
    setDetailError(null);
    try {
      await installServerDatapack(serverId, {
        platform: selectedPack.platform,
        project_id: selectedPack.project_id,
        version_id: selectedVersionId,
      });
      onInstalled();
      onClose();
    } catch (err) {
      setDetailError(translateApiError(err, t, "datapacks.errors.install"));
    } finally {
      setInstalling(false);
    }
  }

  const showCurseForgeMissing = platform === "curseforge" && !cfConfigured;

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        if (!installing) onClose();
      }}
      className="m-auto w-full max-w-[95vw] sm:w-[90vw] sm:max-w-5xl max-h-[90vh] open:flex open:flex-col rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/70"
    >
      <div className="flex items-center justify-between gap-3 border-b border-vp-border px-5 py-4">
        <div>
          <h2 className="text-base font-semibold text-vp-text">
            {t("datapacks.browse.title", { mcVersion })}
          </h2>
          <p className="mt-0.5 text-xs text-vp-muted">
            {t("datapacks.browse.target_world", { worldName })}
          </p>
        </div>
        <button
          type="button"
          disabled={installing}
          onClick={onClose}
          className="rounded-lg p-1.5 text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
          aria-label={t("common.actions.close")}
        >
          ✕
        </button>
      </div>

      {!selectedPack ? (
        <>
          <div className="space-y-3 border-b border-vp-border bg-vp-bg/40 px-5 py-3.5">
            <div className="flex flex-wrap items-center justify-between gap-2">
              <div className="flex items-center gap-1.5">
                {(["modrinth", "curseforge"] as const).map((plat) => (
                  <button
                    key={plat}
                    type="button"
                    onClick={() => setPlatform(plat)}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition-colors ${
                      platform === plat
                        ? "bg-vp-accent text-white"
                        : "border border-vp-border bg-vp-surface text-vp-muted hover:text-vp-text"
                    }`}
                  >
                    {plat === "modrinth" ? "Modrinth" : "CurseForge"}
                  </button>
                ))}
              </div>
            </div>

            {!showCurseForgeMissing && (
              <div className="flex flex-col gap-2 sm:flex-row">
                <input
                  type="search"
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={queryInput}
                  onChange={(e) => setQueryInput(e.target.value)}
                  placeholder={t("datapacks.browse.search_placeholder")}
                  className="flex-1 rounded-lg border border-vp-border bg-vp-bg px-3 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:border-vp-accent focus:outline-none"
                />
                <select
                  value={sort}
                  onChange={(e) => setSort(e.target.value as DatapackSort)}
                  className="rounded-lg border border-vp-border bg-vp-bg px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                >
                  <option value="downloads">{t("datapacks.browse.sort_downloads")}</option>
                  <option value="updated">{t("datapacks.browse.sort_updated")}</option>
                  <option value="newest">{t("datapacks.browse.sort_newest")}</option>
                  <option value="relevance">{t("datapacks.browse.sort_relevance")}</option>
                </select>
              </div>
            )}
          </div>

          <div ref={scrollRef} className="flex-1 overflow-y-auto px-5 py-4">
            {showCurseForgeMissing ? (
              <div className="rounded-xl border border-vp-border bg-vp-bg/60 p-6 text-center">
                <div className="text-sm font-medium text-vp-text">
                  {t("datapacks.browse.cf_missing_title")}
                </div>
                <p className="mt-1 text-xs text-vp-muted">
                  {t("datapacks.browse.cf_missing_body")}
                </p>
                <button
                  type="button"
                  onClick={() => {
                    onClose();
                    onOpenSettings();
                  }}
                  className="mt-4 rounded-lg bg-vp-accent px-3.5 py-2 text-xs font-medium text-white hover:bg-vp-accent-hover"
                >
                  {t("datapacks.actions.open_settings")}
                </button>
              </div>
            ) : initialLoading ? (
              <div className="py-12 text-center text-sm text-vp-muted">
                {t("datapacks.browse.loading")}
              </div>
            ) : browseError ? (
              <div className="rounded-xl border border-red-500/40 bg-red-500/10 p-4 text-sm text-red-200">
                {browseError}
              </div>
            ) : items.length === 0 ? (
              <div className="py-12 text-center text-sm text-vp-muted">
                {t("datapacks.browse.empty", { mcVersion })}
              </div>
            ) : (
              <div className="space-y-2.5">
                {items.map((item) => {
                  const safeIcon = sanitizeHttpsHref(item.icon_url ?? "");
                  return (
                    <button
                      key={`${item.platform}:${item.project_id}`}
                      type="button"
                      onClick={() => void openPackDetail(item)}
                      className="flex w-full items-start gap-3.5 rounded-xl border border-vp-border bg-vp-bg/50 p-3.5 text-left transition-colors hover:border-vp-accent/60 hover:bg-vp-elevated/60"
                    >
                      {safeIcon ? (
                        <img
                          src={safeIcon}
                          alt=""
                          className="h-11 w-11 shrink-0 rounded-lg border border-vp-border object-cover"
                        />
                      ) : (
                        <div className="flex h-11 w-11 shrink-0 items-center justify-center rounded-lg border border-vp-border bg-vp-elevated text-sm font-semibold text-vp-muted">
                          {item.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <div className="flex flex-wrap items-center gap-2">
                          <span className="font-semibold text-vp-text">{item.name}</span>
                          {item.author && (
                            <span className="text-xs text-vp-muted">{item.author}</span>
                          )}
                          {item.installed && (
                            <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] font-medium text-emerald-300">
                              {t("datapacks.badges.installed")}
                            </span>
                          )}
                        </div>
                        <p className="mt-1 line-clamp-2 text-xs text-vp-muted">{item.summary}</p>
                        <div className="mt-2 text-[11px] text-vp-muted">
                          {t("datapacks.browse.downloads", {
                            count: formatDownloads(item.downloads, locale),
                          })}
                        </div>
                      </div>
                    </button>
                  );
                })}
                <div ref={sentinelRef} className="h-4" />
                {loadingMore && (
                  <div className="py-2 text-center text-xs text-vp-muted">
                    {t("datapacks.browse.loading_more")}
                  </div>
                )}
                {!loadingMore && hasMore && (
                  <div className="pt-1 text-center">
                    <button
                      type="button"
                      onClick={() => void fetchPage(page + 1, false)}
                      className="rounded-lg border border-vp-border px-3 py-1.5 text-xs text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                    >
                      {t("datapacks.actions.load_more")}
                    </button>
                  </div>
                )}
              </div>
            )}
          </div>
        </>
      ) : (
        <>
          <div className="flex items-center justify-between border-b border-vp-border bg-vp-bg/40 px-5 py-3">
            <button
              type="button"
              disabled={installing}
              onClick={() => {
                setSelectedPack(null);
                setDetail(null);
                setPlan(null);
                setDetailError(null);
              }}
              className="text-xs font-medium text-vp-accent hover:underline disabled:opacity-40"
            >
              ← {t("datapacks.actions.back_to_results")}
            </button>
            {sanitizeHttpsHref(selectedPack.website_url ?? "") && (
              <a
                href={sanitizeHttpsHref(selectedPack.website_url ?? "") ?? undefined}
                target="_blank"
                rel="noopener noreferrer"
                className="text-xs text-vp-muted hover:text-vp-text hover:underline"
              >
                {selectedPack.platform === "modrinth" ? "Modrinth ↗" : "CurseForge ↗"}
              </a>
            )}
          </div>

          <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4">
            <div className="flex items-start gap-3.5">
              {sanitizeHttpsHref(selectedPack.icon_url ?? "") && (
                <img
                  src={sanitizeHttpsHref(selectedPack.icon_url ?? "") ?? undefined}
                  alt=""
                  className="h-12 w-12 shrink-0 rounded-xl border border-vp-border object-cover"
                />
              )}
              <div className="min-w-0 flex-1">
                <h3 className="text-base font-semibold text-vp-text">{selectedPack.name}</h3>
                <p className="mt-1 text-xs text-vp-muted">{selectedPack.summary}</p>
              </div>
            </div>

            {loadingDetail ? (
              <div className="py-8 text-center text-sm text-vp-muted">
                {t("datapacks.browse.loading")}
              </div>
            ) : detail && detail.versions.length === 0 ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-4 text-xs text-amber-200">
                {t("datapacks.browse.no_compatible_versions", { mcVersion })}
              </div>
            ) : (
              detail && (
                <div className="space-y-4">
                  <div>
                    <label className="mb-1.5 block text-xs font-medium text-vp-text">
                      {t("datapacks.browse.version_label")}
                    </label>
                    <select
                      value={selectedVersionId}
                      disabled={installing}
                      onChange={(e) => setSelectedVersionId(e.target.value)}
                      className="w-full rounded-lg border border-vp-border bg-vp-bg px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                    >
                      {detail.versions.map((ver) => (
                        <option key={ver.version_id} value={ver.version_id}>
                          {ver.version_name} · {ver.filename} ({formatBytes(ver.file_size_bytes)})
                        </option>
                      ))}
                    </select>
                  </div>

                  {loadingPlan && (
                    <div className="text-xs text-vp-muted">
                      {t("datapacks.browse.loading_plan")}
                    </div>
                  )}

                  {plan && (
                    <div className="space-y-3">
                      <div className="rounded-xl border border-vp-border bg-vp-bg/60 p-3.5">
                        <div className="text-xs font-medium text-vp-muted">
                          {t("datapacks.browse.plan_primary")}
                        </div>
                        <div className="mt-1 flex flex-wrap items-center justify-between gap-2 text-sm">
                          <span className="font-medium text-vp-text">
                            {plan.primary.name} ({plan.primary.version_name})
                          </span>
                          <span className="text-xs text-vp-muted">
                            {formatBytes(plan.primary.file_size_bytes)}
                          </span>
                        </div>
                      </div>

                      <div className="rounded-xl border border-vp-border bg-vp-bg/60 p-3.5">
                        <div className="text-xs font-medium text-vp-text">
                          {plan.dependencies.length > 0
                            ? t("datapacks.browse.plan_dependencies", {
                                count: plan.dependencies.length,
                              })
                            : t("datapacks.browse.plan_no_dependencies")}
                        </div>
                        {plan.dependencies.length > 0 && (
                          <ul className="mt-2 space-y-1.5 text-xs">
                            {plan.dependencies.map((dep) => (
                              <li
                                key={`${dep.platform}:${dep.project_id}`}
                                className="flex flex-wrap items-center justify-between gap-2 text-vp-muted"
                              >
                                <span>
                                  • {dep.name} ({dep.version_name})
                                </span>
                                {dep.already_installed ? (
                                  <span className="rounded-full bg-emerald-500/15 px-2 py-0.5 text-[11px] text-emerald-300">
                                    {t("datapacks.badges.already_installed")}
                                  </span>
                                ) : (
                                  <span>{formatBytes(dep.file_size_bytes)}</span>
                                )}
                              </li>
                            ))}
                          </ul>
                        )}
                      </div>

                      {plan.optional_dependencies.length > 0 && (
                        <div className="rounded-xl border border-vp-border bg-vp-bg/40 p-3.5 text-xs">
                          <div className="font-medium text-vp-text">
                            {t("datapacks.browse.plan_optional")}
                          </div>
                          <div className="mt-1.5 flex flex-wrap gap-2">
                            {plan.optional_dependencies.map((opt) => {
                              const href = sanitizeHttpsHref(opt.website_url ?? "");
                              return href ? (
                                <a
                                  key={opt.project_id}
                                  href={href}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="rounded-md border border-vp-border px-2 py-1 text-vp-muted hover:text-vp-text"
                                >
                                  {opt.name} ↗
                                </a>
                              ) : (
                                <span
                                  key={opt.project_id}
                                  className="rounded-md border border-vp-border px-2 py-1 text-vp-muted"
                                >
                                  {opt.name}
                                </span>
                              );
                            })}
                          </div>
                        </div>
                      )}

                      {plan.incompatible_datapacks.length > 0 && (
                        <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-200">
                          <div className="font-semibold text-amber-100">
                            {t("datapacks.browse.plan_incompatible")}
                          </div>
                          <ul className="mt-1 list-disc pl-4">
                            {plan.incompatible_datapacks.map((inc) => (
                              <li key={inc.project_id}>{inc.name}</li>
                            ))}
                          </ul>
                        </div>
                      )}

                      {!plan.can_install && plan.blocked_items.length > 0 && (
                        <div className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-200">
                          <div className="font-semibold text-amber-100">
                            {t("datapacks.browse.cf_blocked_title")}
                          </div>
                          <p>{t("datapacks.browse.cf_blocked_body")}</p>
                          <div className="flex flex-wrap gap-2">
                            {plan.blocked_items.map((blocked) => {
                              const href = sanitizeHttpsHref(blocked.manual_download_url ?? "");
                              return href ? (
                                <a
                                  key={`${blocked.platform}:${blocked.project_id}`}
                                  href={href}
                                  target="_blank"
                                  rel="noopener noreferrer"
                                  className="rounded-lg border border-amber-400/50 px-2.5 py-1 font-medium text-amber-100 hover:bg-amber-500/20"
                                >
                                  {t("datapacks.browse.cf_manual_link", { name: blocked.name })}
                                </a>
                              ) : null;
                            })}
                            <button
                              type="button"
                              onClick={() => {
                                onClose();
                                onOpenFiles();
                              }}
                              className="rounded-lg border border-vp-border px-2.5 py-1 font-medium text-vp-text hover:bg-vp-elevated"
                            >
                              {t("datapacks.actions.open_files")}
                            </button>
                          </div>
                        </div>
                      )}
                    </div>
                  )}
                </div>
              )
            )}

            {detailError && (
              <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
                {detailError}
              </div>
            )}
          </div>

          <div className="flex items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
            <button
              type="button"
              disabled={installing}
              onClick={onClose}
              className="rounded-lg border border-vp-border px-3.5 py-2 text-xs font-medium text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
            >
              {t("common.actions.cancel")}
            </button>
            <button
              type="button"
              disabled={installing || loadingPlan || !plan || !plan.can_install}
              onClick={() => void handleInstall()}
              className="rounded-lg bg-vp-accent px-4 py-2 text-xs font-medium text-white hover:bg-vp-accent-hover disabled:opacity-50"
            >
              {installing ? t("datapacks.actions.installing") : t("datapacks.actions.install")}
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}
