import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { deployModpack, getModpackDetail, searchModpacks } from "../api/modpacks";
import type {
  ModpackDetailResponse,
  ModpackPlatform,
  ModpackSort,
  ModpackSummary,
  ModpackVersion,
} from "../types/modpack";
import type {
  InitialGameSettings,
  JvmFlagsPreset,
  Server,
  ServerMetaResponse,
} from "../types/server";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
import { formatDownloads } from "../utils/format";
import {
  DEFAULT_GAME_SETTINGS,
  validateGameSettings,
} from "../utils/gameSettings";
import { isJvmPresetCompatibleWithImage } from "../utils/jvmPresets";
import { sanitizeHttpsHref } from "../utils/markdown";
import {
  computeDefaultModpackMemoryMb,
  DEFAULT_MODPACK_MEMORY_MB,
} from "../utils/memory";
import { GameSettingsFields } from "./GameSettingsFields";
import { RamOvercommitNotice } from "./RamOvercommitNotice";
import { ServerAdvancedSettings } from "./ServerAdvancedSettings";
import { ServerJvmFlagsSelect } from "./ServerJvmFlagsSelect";
import { ServerMemoryInput } from "./ServerMemoryInput";
import { VersionCombobox } from "./VersionCombobox";

interface ModpackCreateFlowProps {
  meta: ServerMetaResponse | null;
  onClose: () => void;
  onOpenSettings: () => void;
  onCreated: (server: Server) => void;
}

const PLATFORMS: Array<{ key: ModpackPlatform; label: string }> = [
  { key: "modrinth", label: "Modrinth" },
  { key: "curseforge", label: "CurseForge" },
  { key: "ftb", label: "FTB" },
];

export function ModpackCreateFlow({
  meta,
  onClose,
  onOpenSettings,
  onCreated,
}: ModpackCreateFlowProps) {
  const { locale, t } = useI18n();
  const [platform, setPlatform] = useState<ModpackPlatform>("modrinth");
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [mcVersionFilter, setMcVersionFilter] = useState("");
  const [loader, setLoader] = useState("");
  const [sort, setSort] = useState<ModpackSort>("downloads");

  const [items, setItems] = useState<ModpackSummary[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [curseforgeConfigured, setCurseforgeConfigured] = useState(true);
  const [resolvedMcVersions, setResolvedMcVersions] = useState<string[]>([]);
  const [versionFilterTruncated, setVersionFilterTruncated] = useState(false);
  const [initialLoading, setInitialLoading] = useState(true);
  const [loadingMore, setLoadingMore] = useState(false);
  const [browseError, setBrowseError] = useState<string | null>(null);
  const [loadMoreError, setLoadMoreError] = useState<string | null>(null);

  const requestIdRef = useRef(0);
  const loadingRef = useRef(false);
  const scrollContainerRef = useRef<HTMLDivElement>(null);
  const sentinelRef = useRef<HTMLDivElement>(null);

  const [selectedPack, setSelectedPack] = useState<ModpackSummary | null>(null);
  const [deployStep, setDeployStep] = useState<1 | 2>(1);
  const [detail, setDetail] = useState<ModpackDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [versionQuery, setVersionQuery] = useState("");
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [serverName, setServerName] = useState("");
  const [memoryMb, setMemoryMb] = useState(DEFAULT_MODPACK_MEMORY_MB);
  const [memoryCappedToHost, setMemoryCappedToHost] = useState(false);
  const [jvmFlagsPreset, setJvmFlagsPreset] = useState<JvmFlagsPreset>("none");
  const [portMode, setPortMode] = useState<"auto" | "manual">("auto");
  const [manualPort, setManualPort] = useState(String(meta?.next_available_port ?? 25565));
  const [image, setImage] = useState("itzg/minecraft-server:latest");
  const [acceptEula, setAcceptEula] = useState(false);
  const [autoStart, setAutoStart] = useState(false);
  const [mcLogRetentionDays, setMcLogRetentionDays] = useState(30);
  const [gameSettings, setGameSettings] = useState<InitialGameSettings>({
    ...DEFAULT_GAME_SETTINGS,
  });
  const [submitting, setSubmitting] = useState(false);
  const [submitError, setSubmitError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedQuery(queryInput);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [queryInput]);

  const fetchPage = useCallback(
    async (targetPage: number, isReset: boolean) => {
      const reqId = ++requestIdRef.current;
      loadingRef.current = true;
      if (isReset) {
        setInitialLoading(true);
        setLoadingMore(false);
        setBrowseError(null);
        setLoadMoreError(null);
      } else {
        setLoadingMore(true);
        setLoadMoreError(null);
      }

      try {
        const res = await searchModpacks({
          platform,
          query: debouncedQuery,
          mc_version: mcVersionFilter,
          loader,
          sort,
          page: targetPage,
          page_size: 12,
        });
        if (reqId !== requestIdRef.current) {
          return;
        }
        setCurseforgeConfigured(res.curseforge_configured);
        setResolvedMcVersions(res.resolved_mc_versions ?? []);
        setVersionFilterTruncated(Boolean(res.version_filter_truncated));
        if (isReset) {
          setItems(res.items);
        } else {
          setItems((prev) => {
            const seen = new Set(prev.map((p) => `${p.platform}:${p.project_id}`));
            const next = res.items.filter((p) => !seen.has(`${p.platform}:${p.project_id}`));
            return [...prev, ...next];
          });
        }
        setPage(res.page);
        setHasMore(
          res.page < res.total_pages &&
            res.items.length > 0 &&
            (platform !== "curseforge" || res.curseforge_configured),
        );
      } catch (err) {
        if (reqId !== requestIdRef.current) {
          return;
        }
        const msg = translateApiError(err, t, "modpacks.errors.load_failed");
        if (isReset) {
          setBrowseError(msg);
          setItems([]);
          setHasMore(false);
        } else {
          setLoadMoreError(msg);
        }
      } finally {
        if (reqId === requestIdRef.current) {
          loadingRef.current = false;
          setInitialLoading(false);
          setLoadingMore(false);
        }
      }
    },
    [platform, debouncedQuery, mcVersionFilter, loader, sort, t],
  );

  useEffect(() => {
    if (scrollContainerRef.current) {
      scrollContainerRef.current.scrollTop = 0;
    }
    setPage(1);
    setHasMore(true);
    void fetchPage(1, true);
  }, [fetchPage]);

  useEffect(() => {
    const sentinel = sentinelRef.current;
    const root = scrollContainerRef.current;
    if (!sentinel || !root || !hasMore || loadMoreError || initialLoading || selectedPack) {
      return;
    }
    const observer = new IntersectionObserver(
      (entries) => {
        if (
          entries[0]?.isIntersecting &&
          hasMore &&
          !loadingRef.current &&
          !loadMoreError &&
          !initialLoading &&
          !selectedPack
        ) {
          void fetchPage(page + 1, false);
        }
      },
      { root, rootMargin: "200px 0px", threshold: 0 },
    );
    observer.observe(sentinel);
    return () => observer.disconnect();
  }, [hasMore, loadMoreError, initialLoading, loadingMore, page, selectedPack, fetchPage]);

  useEffect(() => {
    if (!selectedPack) {
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);
    setDeployStep(1);
    setDetail(null);
    setVersionQuery("");
    setSelectedVersionId("");
    setServerName(selectedPack.name.slice(0, 100));
    const initialMem = computeDefaultModpackMemoryMb(
      null,
      meta?.host_memory?.host_total_memory_mb,
    );
    setMemoryMb(initialMem.memoryMb);
    setMemoryCappedToHost(initialMem.wasCapped);
    setJvmFlagsPreset("none");
    setPortMode("auto");
    setManualPort(String(meta?.next_available_port ?? 25565));
    setImage("itzg/minecraft-server:latest");
    setAcceptEula(false);
    setAutoStart(false);
    setGameSettings({ ...DEFAULT_GAME_SETTINGS });
    setSubmitError(null);
    setFieldErrors({});

    void getModpackDetail(selectedPack.platform, selectedPack.project_id)
      .then((packDetail) => {
        if (cancelled) {
          return;
        }
        setDetail(packDetail);
        const computed = computeDefaultModpackMemoryMb(
          packDetail.recommended_memory_mb,
          meta?.host_memory?.host_total_memory_mb,
        );
        setMemoryMb(computed.memoryMb);
        setMemoryCappedToHost(computed.wasCapped);
        setImage(packDetail.recommended_java_image || "itzg/minecraft-server:latest");
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setSubmitError(translateApiError(err, t, "modpacks.errors.versions_failed"));
        }
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingDetail(false);
        }
      });

    return () => {
      cancelled = true;
    };
  }, [selectedPack, meta?.next_available_port, meta?.host_memory?.host_total_memory_mb, t]);

  const filteredVersions = useMemo(() => {
    if (!detail) {
      return [];
    }
    const q = versionQuery.trim().toLowerCase();
    if (!q) {
      return detail.versions;
    }
    return detail.versions.filter(
      (v) =>
        v.version_name.toLowerCase().includes(q) ||
        v.mc_versions.some((mc) => mc.toLowerCase().includes(q)) ||
        v.loaders.some((ld) => ld.toLowerCase().includes(q)),
    );
  }, [detail, versionQuery]);

  const selectedVersion: ModpackVersion | null = useMemo(() => {
    if (!detail) {
      return null;
    }
    if (!selectedVersionId) {
      return detail.latest_version;
    }
    return (
      detail.versions.find((v) => v.version_id === selectedVersionId) ?? detail.latest_version
    );
  }, [detail, selectedVersionId]);

  function handleVersionChange(newVersionId: string) {
    setSelectedVersionId(newVersionId);
    if (!detail) {
      return;
    }
    const chosen = newVersionId
      ? detail.versions.find((v) => v.version_id === newVersionId)
      : detail.latest_version;
    if (chosen?.recommended_java_image) {
      setImage(chosen.recommended_java_image);
    }
    const computed = computeDefaultModpackMemoryMb(
      chosen?.recommended_memory_mb ?? detail.recommended_memory_mb,
      meta?.host_memory?.host_total_memory_mb,
    );
    setMemoryMb(computed.memoryMb);
    setMemoryCappedToHost(computed.wasCapped);
  }

  function validateDeployStep1(): { errors: Record<string, string>; parsedPort: number | null } {
    const errors: Record<string, string> = {};
    if (!serverName.trim()) {
      errors.serverName = t("modpacks.errors.name_required");
    }
    if (!Number.isFinite(memoryMb) || memoryMb < 512 || memoryMb > 65536) {
      errors.memoryMb = t("modpacks.errors.memory_invalid");
    }
    let parsedPort: number | null = null;
    if (portMode === "manual") {
      parsedPort = Number.parseInt(manualPort, 10);
      if (!Number.isFinite(parsedPort) || parsedPort < 1024 || parsedPort > 65535) {
        errors.manualPort = t("modpacks.errors.port_range");
      }
    }
    if (!acceptEula) {
      errors.acceptEula = t("modpacks.errors.eula_required");
    }
    const jvmCompat = isJvmPresetCompatibleWithImage(jvmFlagsPreset, image, t);
    if (!jvmCompat.compatible && jvmCompat.reason) {
      errors.jvmFlagsPreset = jvmCompat.reason;
    }
    if (
      !Number.isFinite(mcLogRetentionDays) ||
      mcLogRetentionDays < 0 ||
      mcLogRetentionDays > 3650
    ) {
      errors.mcLogRetentionDays = t("modpacks.errors.retention_range");
    }
    return { errors, parsedPort };
  }

  function handleNextDeployStep() {
    const { errors } = validateDeployStep1();
    setFieldErrors(errors);
    if (Object.keys(errors).length === 0) {
      setDeployStep(2);
    }
  }

  async function handleDeploySubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!selectedPack) {
      return;
    }

    const { errors, parsedPort } = validateDeployStep1();
    if (deployStep === 2) {
      Object.assign(errors, validateGameSettings(gameSettings, t));
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    setSubmitError(null);
    try {
      const created = await deployModpack({
        platform: selectedPack.platform,
        project_id: selectedPack.project_id,
        slug: detail?.slug ?? selectedPack.slug,
        modpack_name: detail?.name ?? selectedPack.name,
        version_id: selectedVersionId || null,
        version_name: selectedVersion?.version_name ?? null,
        mc_version: selectedVersion?.mc_versions[0] ?? selectedPack.mc_versions[0] ?? null,
        server_name: serverName.trim(),
        memory_mb: memoryMb,
        use_aikar_flags: jvmFlagsPreset === "aikar",
        jvm_flags_preset: jvmFlagsPreset,
        mc_log_retention_days: mcLogRetentionDays,
        host_port: parsedPort,
        image,
        accept_eula: true,
        auto_start: autoStart,
        game_settings: deployStep === 2 ? gameSettings : undefined,
      });
      onCreated(created);
      onClose();
    } catch (err) {
      setSubmitError(translateApiError(err, t, "modpacks.errors.deploy_failed"));
    } finally {
      setSubmitting(false);
    }
  }

  if (selectedPack) {
    const isJava8CurseForge =
      selectedPack.platform === "curseforge" && image.toLowerCase().includes(":java8");

    return (
      <form
        noValidate
        autoComplete="off"
        onSubmit={(e) => void handleDeploySubmit(e)}
        className="mt-4 min-h-0 flex-1 space-y-4 overflow-y-auto pr-1"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-vp-border bg-vp-surface-muted p-3">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-vp-text">{selectedPack.name}</p>
            <p className="text-xs text-vp-muted">
              {PLATFORMS.find((p) => p.key === selectedPack.platform)?.label}
              {selectedPack.author
                ? t("modpacks.detail.by_author", { author: selectedPack.author })
                : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setSelectedPack(null)}
            className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("modpacks.detail.change_modpack")}
          </button>
        </div>

        {submitError && (
          <div
            role="alert"
            className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
          >
            {submitError}
          </div>
        )}

        {deployStep === 2 ? (
          <GameSettingsFields
            value={gameSettings}
            onChange={setGameSettings}
            fieldErrors={fieldErrors}
            onClearError={(field) => setFieldErrors((prev) => ({ ...prev, [field]: "" }))}
            idPrefix="mp-gs"
          />
        ) : (
          <>
        <div>
          <label htmlFor="mp-server-name" className="block text-sm font-medium text-vp-text-secondary">
            {t("modpacks.detail.server_name")}
          </label>
          <input
            id="mp-server-name"
            type="text"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            maxLength={100}
            value={serverName}
            onChange={(e) => {
              setServerName(e.target.value);
              setFieldErrors((prev) => ({ ...prev, serverName: "" }));
            }}
            aria-invalid={Boolean(fieldErrors.serverName)}
            className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
              fieldErrors.serverName
                ? "border-rose-500 focus:border-rose-500"
                : "border-vp-border-strong focus:border-vp-accent"
            }`}
          />
          {fieldErrors.serverName && (
            <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
              {fieldErrors.serverName}
            </p>
          )}
        </div>

        <div>
          <div className="flex items-center justify-between">
            <label htmlFor="mp-version" className="block text-sm font-medium text-vp-text-secondary">
              {t("modpacks.detail.modpack_version")}
            </label>
            {loadingDetail && (
              <span className="text-xs text-vp-muted">{t("modpacks.detail.loading_versions")}</span>
            )}
          </div>
          <input
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-label={t("modpacks.detail.version_filter_aria")}
            value={versionQuery}
            onChange={(e) => setVersionQuery(e.target.value)}
            placeholder={t("modpacks.detail.version_filter_placeholder")}
            className="mt-1.5 block w-full rounded-lg border border-vp-border bg-vp-input px-3 py-1.5 text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
          />
          <select
            id="mp-version"
            value={selectedVersionId}
            onChange={(e) => handleVersionChange(e.target.value)}
            disabled={loadingDetail}
            className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
          >
            <option value="">
              {detail?.latest_version
                ? t("modpacks.detail.version_latest_name", {
                    name: `${detail.latest_version.version_name}${detail.latest_version.mc_versions[0] ? ` · MC ${detail.latest_version.mc_versions[0]}` : ""}`,
                  })
                : t("modpacks.detail.version_latest")}
            </option>
            {filteredVersions.map((ver) => (
              <option key={ver.version_id} value={ver.version_id}>
                {ver.version_name}
                {ver.mc_versions[0] ? ` · MC ${ver.mc_versions[0]}` : ""}
                {ver.release_type !== "release" ? ` (${ver.release_type})` : ""}
              </option>
            ))}
          </select>
        </div>

        <div>
          <ServerMemoryInput
            idPrefix="mp"
            valueMb={memoryMb}
            onChangeMb={setMemoryMb}
            hostMemory={meta?.host_memory}
            minPresetMb={2048}
            error={fieldErrors.memoryMb}
            onClearError={() => setFieldErrors((prev) => ({ ...prev, memoryMb: "" }))}
          />

          {detail && (
            <div className="mt-2 flex flex-wrap items-center gap-2 text-xs text-vp-muted">
              {detail.memory_recommendation_source === "platform" ? (
                <>
                  <span className="inline-flex items-center rounded-md border border-vp-accent/35 bg-vp-accent-soft px-2 py-0.5 font-medium text-vp-text">
                    {t("modpacks.detail.ram_recommended", {
                      size: (detail.recommended_memory_mb / 1024).toFixed(1).replace(/\.0$/, ""),
                    })}
                  </span>
                  {(selectedVersion?.minimum_memory_mb ?? detail.minimum_memory_mb) !== null && (
                    <span className="inline-flex items-center rounded-md border border-vp-border bg-vp-surface-muted px-2 py-0.5 text-vp-text-secondary">
                      {t("modpacks.detail.ram_minimum", {
                        size: (
                          ((selectedVersion?.minimum_memory_mb ?? detail.minimum_memory_mb) ?? 0) /
                          1024
                        )
                          .toFixed(1)
                          .replace(/\.0$/, ""),
                      })}
                    </span>
                  )}
                </>
              ) : (
                <span>{t("modpacks.detail.ram_default_hint")}</span>
              )}
              {memoryCappedToHost && (
                <span className="text-amber-700 dark:text-amber-300">
                  {t("modpacks.detail.ram_host_cap")}
                </span>
              )}
              {sanitizeHttpsHref(detail.website_url ?? "") && (
                <a
                  href={sanitizeHttpsHref(detail.website_url ?? "") ?? undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-vp-accent underline hover:text-vp-accent-hover"
                >
                  {t("modpacks.detail.website_link")}
                </a>
              )}
            </div>
          )}

          <div className="mt-3">
            <ServerJvmFlagsSelect
              idPrefix="mp"
              value={jvmFlagsPreset}
              onChange={setJvmFlagsPreset}
              memoryMb={memoryMb}
              image={image}
              mcType={selectedPack.platform.toUpperCase()}
              hostCpuCores={meta?.host_cpu_cores}
              hostArch={meta?.host_arch}
            />
          </div>
        </div>

        <RamOvercommitNotice hostMemory={meta?.host_memory} additionalMemoryMb={memoryMb} />

        <div>
          <span className="block text-sm font-medium text-vp-text-secondary">
            {t("modpacks.detail.game_port")}
          </span>
          <div className="mt-1.5 flex flex-wrap items-center gap-4 text-sm">
            <label className="inline-flex items-center gap-2 text-vp-text-secondary">
              <input
                type="radio"
                name="mpPortMode"
                checked={portMode === "auto"}
                onChange={() => {
                  setPortMode("auto");
                  setFieldErrors((prev) => ({ ...prev, manualPort: "" }));
                }}
                className="accent-vp-accent"
              />
              {t("modpacks.detail.port_auto", {
                port: meta?.next_available_port ?? t("modpacks.detail.port_auto_next"),
              })}
            </label>
            <label className="inline-flex items-center gap-2 text-vp-text-secondary">
              <input
                type="radio"
                name="mpPortMode"
                checked={portMode === "manual"}
                onChange={() => setPortMode("manual")}
                className="accent-vp-accent"
              />
              {t("modpacks.detail.port_manual")}
            </label>
            {portMode === "manual" && (
              <input
                aria-label={t("modpacks.detail.port_manual_aria")}
                type="number"
                autoComplete="off"
                value={manualPort}
                onChange={(e) => {
                  setManualPort(e.target.value);
                  setFieldErrors((prev) => ({ ...prev, manualPort: "" }));
                }}
                className={`w-28 rounded-lg border bg-vp-input px-2.5 py-1.5 text-sm text-vp-text focus:outline-none ${
                  fieldErrors.manualPort
                    ? "border-rose-500 focus:border-rose-500"
                    : "border-vp-border-strong focus:border-vp-accent"
                }`}
              />
            )}
          </div>
          {fieldErrors.manualPort && (
            <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
              {fieldErrors.manualPort}
            </p>
          )}
        </div>

        <ServerAdvancedSettings
          idPrefix="mp"
          image={image}
          onImageChange={setImage}
          retentionDays={mcLogRetentionDays}
          onRetentionDaysChange={setMcLogRetentionDays}
          retentionError={fieldErrors.mcLogRetentionDays}
          onClearRetentionError={() =>
            setFieldErrors((prev) => ({ ...prev, mcLogRetentionDays: "" }))
          }
        />

        {isJava8CurseForge && (
          <div className="rounded-lg border border-amber-500/35 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
            {renderRichText(t("modpacks.detail.java8_notice"), {
              codeTag: (children) => <code className="font-semibold">{children}</code>,
            })}
          </div>
        )}

        <label className="flex items-center gap-2.5 text-sm text-vp-text-secondary">
          <input
            type="checkbox"
            checked={autoStart}
            onChange={(e) => setAutoStart(e.target.checked)}
            className="h-4 w-4 rounded accent-vp-accent"
          />
          {t("modpacks.detail.auto_start")}
        </label>

        <div>
          <div
            className={`rounded-xl border p-3.5 ${
              fieldErrors.acceptEula
                ? "border-rose-500 bg-rose-500/10"
                : "border-amber-500/35 bg-amber-500/10"
            }`}
          >
            <label className="flex items-start gap-2.5 text-sm text-amber-900 dark:text-amber-100">
              <input
                type="checkbox"
                checked={acceptEula}
                onChange={(e) => {
                  setAcceptEula(e.target.checked);
                  setFieldErrors((prev) => ({ ...prev, acceptEula: "" }));
                }}
                className="mt-0.5 h-4 w-4 rounded accent-vp-accent"
              />
              <span>
                {renderRichText(t("modpacks.detail.eula_text"), {
                  eula: (children) => (
                    <a
                      href="https://aka.ms/MinecraftEULA"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="font-semibold text-amber-700 underline hover:text-amber-800 dark:text-amber-300 dark:hover:text-amber-200"
                    >
                      {children}
                    </a>
                  ),
                })}
              </span>
            </label>
          </div>
          {fieldErrors.acceptEula && (
            <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
              {fieldErrors.acceptEula}
            </p>
          )}
        </div>
          </>
        )}

        <div className="flex flex-col-reverse gap-2 border-t border-vp-border pt-4 sm:flex-row sm:justify-between">
          {deployStep === 2 ? (
            <>
              <button
                type="button"
                onClick={() => setDeployStep(1)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("modpacks.detail.back")}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? t("modpacks.detail.deploying_btn") : t("modpacks.detail.deploy_btn")}
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("modpacks.detail.cancel")}
              </button>
              <div className="flex flex-col-reverse gap-2 sm:flex-row">
                <button
                  type="button"
                  onClick={handleNextDeployStep}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {t("modpacks.detail.next_game_settings")}
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                >
                  {submitting ? t("modpacks.detail.deploying_btn") : t("modpacks.detail.deploy_btn")}
                </button>
              </div>
            </>
          )}
        </div>
      </form>
    );
  }

  return (
    <div className="mt-4 flex min-h-0 flex-1 flex-col gap-3">
      <div className="shrink-0 space-y-3">
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div className="inline-flex rounded-xl border border-vp-border bg-vp-surface-muted p-1">
            {PLATFORMS.map((tab) => {
              const active = platform === tab.key;
              return (
                <button
                  key={tab.key}
                  type="button"
                  onClick={() => {
                    setPlatform(tab.key);
                    setBrowseError(null);
                  }}
                  className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                    active
                      ? "bg-vp-accent text-white shadow"
                      : "text-vp-muted hover:text-vp-text"
                  }`}
                >
                  {tab.label}
                </button>
              );
            })}
          </div>
        </div>

        <div className="grid grid-cols-1 gap-2.5 sm:grid-cols-2 lg:grid-cols-12">
          <input
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-label={t("modpacks.browse.search_aria")}
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
            placeholder={t("modpacks.browse.search_placeholder", {
              platform: PLATFORMS.find((p) => p.key === platform)?.label ?? "",
            })}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:col-span-2 lg:col-span-5"
          />
          <VersionCombobox
            id="mp-mc-version-filter"
            mode="filter"
            mcType="VANILLA"
            ariaLabel={t("modpacks.browse.mc_version_aria")}
            value={mcVersionFilter}
            onChange={setMcVersionFilter}
            placeholder={t("modpacks.browse.mc_version_all")}
            className="lg:col-span-3"
          />
          <select
            aria-label={t("modpacks.browse.loader_aria")}
            value={loader}
            onChange={(e) => setLoader(e.target.value)}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none lg:col-span-2"
          >
            <option value="">{t("modpacks.browse.loader_all")}</option>
            <option value="forge">Forge</option>
            <option value="neoforge">NeoForge</option>
            <option value="fabric">Fabric</option>
            <option value="quilt">Quilt</option>
          </select>
          <select
            aria-label={t("modpacks.browse.sort_aria")}
            value={sort}
            onChange={(e) => setSort(e.target.value as ModpackSort)}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none lg:col-span-2"
          >
            <option value="downloads">{t("modpacks.browse.sort_downloads")}</option>
            <option value="updated">{t("modpacks.browse.sort_updated")}</option>
            <option value="newest">{t("modpacks.browse.sort_newest")}</option>
            <option value="relevance">{t("modpacks.browse.sort_relevance")}</option>
          </select>
        </div>
        {versionFilterTruncated && resolvedMcVersions.length > 0 && (
          <p className="mt-2 text-xs text-vp-muted">
            {t("modpacks.browse.version_filter_truncated_hint", {
              versions: resolvedMcVersions.join(", "),
              count: resolvedMcVersions.length,
            })}
          </p>
        )}
      </div>

      <div
        ref={scrollContainerRef}
        className="min-h-[300px] max-h-[55vh] flex-1 overflow-y-auto pr-1"
      >
        {platform === "curseforge" && !curseforgeConfigured && !initialLoading ? (
          <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-6 text-center">
            <h2 className="text-sm font-semibold text-vp-text">
              {t("modpacks.browse.curseforge_title")}
            </h2>
            <p className="mx-auto mt-1.5 max-w-md text-xs text-vp-muted">
              {t("modpacks.browse.curseforge_notice")}
            </p>
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenSettings();
              }}
              className="mt-3 rounded-lg bg-vp-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover"
            >
              {t("modpacks.browse.open_settings")}
            </button>
          </div>
        ) : initialLoading && items.length === 0 ? (
          <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {Array.from({ length: 6 }).map((_, idx) => (
              <div
                key={idx}
                className="h-36 animate-pulse rounded-xl border border-vp-border bg-vp-surface-muted p-3.5"
              />
            ))}
          </div>
        ) : browseError && items.length === 0 ? (
          <div
            role="alert"
            className="flex flex-col items-center gap-3 rounded-xl border border-rose-500/35 bg-rose-500/10 p-6 text-center text-sm text-rose-700 dark:text-rose-200"
          >
            <p>{browseError}</p>
            <button
              type="button"
              onClick={() => void fetchPage(1, true)}
              className="rounded-lg border border-rose-500/40 bg-rose-500/15 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/25 dark:text-rose-100"
            >
              {t("modpacks.browse.retry")}
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-6 text-center text-sm text-vp-muted">
            {t("modpacks.browse.empty")}
          </div>
        ) : (
          <>
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2 lg:grid-cols-3">
              {items.map((pack) => (
                <div
                  key={`${pack.platform}:${pack.project_id}`}
                  className="flex flex-col justify-between rounded-xl border border-vp-border bg-vp-surface-muted p-3.5"
                >
                  <div className="space-y-2">
                    <div className="flex items-start gap-2.5">
                      {pack.icon_url ? (
                        <img
                          src={pack.icon_url}
                          alt=""
                          className="h-10 w-10 shrink-0 rounded-lg border border-vp-border bg-vp-surface object-cover"
                        />
                      ) : (
                        <div className="flex h-10 w-10 shrink-0 items-center justify-center rounded-lg border border-vp-border bg-vp-surface text-xs font-semibold text-vp-accent">
                          {pack.name.slice(0, 2).toUpperCase()}
                        </div>
                      )}
                      <div className="min-w-0 flex-1">
                        <h3 className="truncate text-sm font-semibold text-vp-text">{pack.name}</h3>
                        <p className="truncate text-[11px] text-vp-muted">
                          {pack.author
                            ? t("modpacks.browse.by_author", { author: pack.author })
                            : ""}
                          {t("modpacks.browse.downloads", {
                            count: formatDownloads(pack.downloads, locale),
                          })}
                        </p>
                      </div>
                    </div>
                    <p className="line-clamp-2 text-xs text-vp-text-secondary">
                      {pack.summary || t("modpacks.browse.no_description")}
                    </p>
                  </div>

                  <div className="mt-3 flex items-center justify-between gap-2 border-t border-vp-border pt-2.5">
                    <div className="flex flex-wrap gap-1">
                      {pack.loaders.slice(0, 2).map((ld) => (
                        <span
                          key={ld}
                          className="rounded bg-vp-surface px-1.5 py-0.5 text-[10px] capitalize text-vp-text-secondary"
                        >
                          {ld}
                        </span>
                      ))}
                    </div>
                    <button
                      type="button"
                      onClick={() => setSelectedPack(pack)}
                      className="rounded-lg bg-vp-accent px-3 py-1 text-xs font-semibold text-white hover:bg-vp-accent-hover"
                    >
                      {t("modpacks.browse.select_btn")}
                    </button>
                  </div>
                </div>
              ))}
              {loadingMore &&
                Array.from({ length: 3 }).map((_, idx) => (
                  <div
                    key={`more-${idx}`}
                    className="h-36 animate-pulse rounded-xl border border-vp-border bg-vp-surface-muted p-3.5"
                  />
                ))}
            </div>

            {loadMoreError ? (
              <div className="mt-3 flex items-center justify-center gap-3 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-200">
                <span>{loadMoreError}</span>
                <button
                  type="button"
                  onClick={() => void fetchPage(page + 1, false)}
                  className="rounded border border-rose-500/40 bg-rose-500/15 px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-500/25 dark:text-rose-100"
                >
                  {t("modpacks.browse.retry")}
                </button>
              </div>
            ) : loadingMore ? (
              <p className="py-3 text-center text-xs text-vp-muted">
                {t("modpacks.browse.loading_more")}
              </p>
            ) : !hasMore ? (
              <p className="py-3 text-center text-xs text-vp-subtle">
                {t("modpacks.browse.end_of_results")}
              </p>
            ) : null}

            {hasMore && !loadMoreError && (
              <div ref={sentinelRef} aria-hidden="true" className="h-4 w-full" />
            )}
          </>
        )}
      </div>
    </div>
  );
}
