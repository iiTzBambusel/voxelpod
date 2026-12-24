import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { deployModpack, getModpackDetail, searchModpacks } from "../api/modpacks";
import type {
  ModpackDetailResponse,
  ModpackPlatform,
  ModpackSort,
  ModpackSummary,
  ModpackVersion,
} from "../types/modpack";
import type { InitialGameSettings, Server, ServerMetaResponse } from "../types/server";
import { formatDownloads } from "../utils/format";
import {
  DEFAULT_GAME_SETTINGS,
  validateGameSettings,
} from "../utils/gameSettings";
import { sanitizeHttpsHref } from "../utils/markdown";
import {
  computeDefaultModpackMemoryMb,
  DEFAULT_MODPACK_MEMORY_MB,
} from "../utils/memory";
import { GameSettingsFields } from "./GameSettingsFields";
import { RamOvercommitNotice } from "./RamOvercommitNotice";
import { ServerAdvancedSettings } from "./ServerAdvancedSettings";
import { ServerMemoryInput } from "./ServerMemoryInput";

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
  const [platform, setPlatform] = useState<ModpackPlatform>("modrinth");
  const [queryInput, setQueryInput] = useState("");
  const [debouncedQuery, setDebouncedQuery] = useState("");
  const [mcVersionInput, setMcVersionInput] = useState("");
  const [debouncedMcVersion, setDebouncedMcVersion] = useState("");
  const [loader, setLoader] = useState("");
  const [sort, setSort] = useState<ModpackSort>("downloads");

  const [items, setItems] = useState<ModpackSummary[]>([]);
  const [page, setPage] = useState(1);
  const [hasMore, setHasMore] = useState(true);
  const [curseforgeConfigured, setCurseforgeConfigured] = useState(true);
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
  const [useAikarFlags, setUseAikarFlags] = useState(false);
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

  useEffect(() => {
    const timer = window.setTimeout(() => {
      setDebouncedMcVersion(mcVersionInput);
    }, 300);
    return () => window.clearTimeout(timer);
  }, [mcVersionInput]);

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
          mc_version: debouncedMcVersion,
          loader,
          sort,
          page: targetPage,
          page_size: 12,
        });
        if (reqId !== requestIdRef.current) {
          return;
        }
        setCurseforgeConfigured(res.curseforge_configured);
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
        const msg = err instanceof ApiError ? err.message : "Failed to load modpacks.";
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
    [platform, debouncedQuery, debouncedMcVersion, loader, sort],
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
    setUseAikarFlags(false);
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
          setSubmitError(
            err instanceof ApiError ? err.message : "Failed to load modpack versions.",
          );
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
  }, [selectedPack, meta?.next_available_port, meta?.host_memory?.host_total_memory_mb]);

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
      errors.serverName = "Please enter a server name.";
    }
    if (!Number.isFinite(memoryMb) || memoryMb < 512 || memoryMb > 65536) {
      errors.memoryMb = "Memory must be between 512 MB and 65536 MB.";
    }
    let parsedPort: number | null = null;
    if (portMode === "manual") {
      parsedPort = Number.parseInt(manualPort, 10);
      if (!Number.isFinite(parsedPort) || parsedPort < 1024 || parsedPort > 65535) {
        errors.manualPort = "Manual port must be between 1024 and 65535.";
      }
    }
    if (!acceptEula) {
      errors.acceptEula = "You must accept the Minecraft EULA to continue.";
    }
    if (
      !Number.isFinite(mcLogRetentionDays) ||
      mcLogRetentionDays < 0 ||
      mcLogRetentionDays > 3650
    ) {
      errors.mcLogRetentionDays = "Must be between 0 and 3650 days.";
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
      Object.assign(errors, validateGameSettings(gameSettings));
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
        use_aikar_flags: useAikarFlags,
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
      setSubmitError(err instanceof ApiError ? err.message : "Failed to deploy modpack.");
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
        onSubmit={(e) => void handleDeploySubmit(e)}
        className="mt-4 min-h-0 flex-1 space-y-4 overflow-y-auto pr-1"
      >
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-vp-border bg-vp-surface-muted p-3">
          <div className="min-w-0">
            <p className="truncate text-sm font-semibold text-vp-text">{selectedPack.name}</p>
            <p className="text-xs text-vp-muted">
              {PLATFORMS.find((p) => p.key === selectedPack.platform)?.label}
              {selectedPack.author ? ` · by ${selectedPack.author}` : ""}
            </p>
          </div>
          <button
            type="button"
            onClick={() => setSelectedPack(null)}
            className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            &larr; Change Modpack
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
            Server Name
          </label>
          <input
            id="mp-server-name"
            type="text"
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
              Modpack Version
            </label>
            {loadingDetail && <span className="text-xs text-vp-muted">Loading versions...</span>}
          </div>
          <input
            type="search"
            aria-label="Filter modpack versions"
            value={versionQuery}
            onChange={(e) => setVersionQuery(e.target.value)}
            placeholder="Filter by version or MC version..."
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
                ? `Latest (${detail.latest_version.version_name}${detail.latest_version.mc_versions[0] ? ` · MC ${detail.latest_version.mc_versions[0]}` : ""})`
                : "Latest"}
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
                    Recommended: {(detail.recommended_memory_mb / 1024).toFixed(1).replace(/\.0$/, "")} GB
                  </span>
                  {(selectedVersion?.minimum_memory_mb ?? detail.minimum_memory_mb) !== null && (
                    <span className="inline-flex items-center rounded-md border border-vp-border bg-vp-surface-muted px-2 py-0.5 text-vp-text-secondary">
                      Minimum:{" "}
                      {(
                        ((selectedVersion?.minimum_memory_mb ?? detail.minimum_memory_mb) ?? 0) /
                        1024
                      )
                        .toFixed(1)
                        .replace(/\.0$/, "")}{" "}
                      GB
                    </span>
                  )}
                </>
              ) : (
                <span>
                  Defaulted to 6 GB (platform does not provide RAM requirements).
                </span>
              )}
              {memoryCappedToHost && (
                <span className="text-amber-700 dark:text-amber-300">
                  Capped to 80% of host RAM.
                </span>
              )}
              {sanitizeHttpsHref(detail.website_url ?? "") && (
                <a
                  href={sanitizeHttpsHref(detail.website_url ?? "") ?? undefined}
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-medium text-vp-accent underline hover:text-vp-accent-hover"
                >
                  Check modpack page &#8599;
                </a>
              )}
            </div>
          )}

          <label className="mt-2.5 flex items-start gap-2.5 text-xs text-vp-text-secondary">
            <input
              type="checkbox"
              checked={useAikarFlags}
              onChange={(e) => setUseAikarFlags(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-vp-accent"
            />
            <span>
              <span className="font-medium text-vp-text">
                Enable Aikar&apos;s JVM Flags (G1GC optimization)
              </span>
              <span className="block text-vp-muted">
                Recommended for servers with 4 GB RAM or more.
              </span>
            </span>
          </label>
        </div>

        <RamOvercommitNotice hostMemory={meta?.host_memory} additionalMemoryMb={memoryMb} />

        <div>
          <span className="block text-sm font-medium text-vp-text-secondary">Game Port</span>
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
              Auto ({meta?.next_available_port ?? "next free"})
            </label>
            <label className="inline-flex items-center gap-2 text-vp-text-secondary">
              <input
                type="radio"
                name="mpPortMode"
                checked={portMode === "manual"}
                onChange={() => setPortMode("manual")}
                className="accent-vp-accent"
              />
              Manual
            </label>
            {portMode === "manual" && (
              <input
                aria-label="Manual host port"
                type="number"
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
            Legacy Java 8 CurseForge modpack: VoxelPod will securely provide your configured
            CurseForge API key via <code className="font-semibold">CF_API_KEY_FILE</code>{" "}
            (excluded from backups).
          </div>
        )}

        <label className="flex items-center gap-2.5 text-sm text-vp-text-secondary">
          <input
            type="checkbox"
            checked={autoStart}
            onChange={(e) => setAutoStart(e.target.checked)}
            className="h-4 w-4 rounded accent-vp-accent"
          />
          Start server immediately after creation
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
                I agree to the{" "}
                <a
                  href="https://aka.ms/MinecraftEULA"
                  target="_blank"
                  rel="noopener noreferrer"
                  className="font-semibold text-amber-700 underline hover:text-amber-800 dark:text-amber-300 dark:hover:text-amber-200"
                >
                  Minecraft End User License Agreement (EULA)
                </a>
                .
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
                &larr; Back
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? "Deploying..." : "Deploy Modpack"}
              </button>
            </>
          ) : (
            <>
              <button
                type="button"
                onClick={onClose}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                Cancel
              </button>
              <div className="flex flex-col-reverse gap-2 sm:flex-row">
                <button
                  type="button"
                  onClick={handleNextDeployStep}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  Next: Game Settings &rarr;
                </button>
                <button
                  type="submit"
                  disabled={submitting}
                  className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                >
                  {submitting ? "Deploying..." : "Deploy Modpack"}
                </button>
              </div>
            </>
          )}
        </div>
      </form>
    );
  }

  return (
    <div className="mt-4 flex min-h-0 flex-1 flex-col gap-3 overflow-hidden">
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
            aria-label="Search modpacks"
            value={queryInput}
            onChange={(e) => setQueryInput(e.target.value)}
            placeholder={`Search ${PLATFORMS.find((p) => p.key === platform)?.label ?? ""}...`}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:col-span-2 lg:col-span-5"
          />
          <input
            type="text"
            aria-label="Filter by Minecraft version"
            value={mcVersionInput}
            onChange={(e) => setMcVersionInput(e.target.value)}
            placeholder="MC version (e.g. 1.21.1)"
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none lg:col-span-3"
          />
          <select
            aria-label="Filter by mod loader"
            value={loader}
            onChange={(e) => setLoader(e.target.value)}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none lg:col-span-2"
          >
            <option value="">All loaders</option>
            <option value="forge">Forge</option>
            <option value="neoforge">NeoForge</option>
            <option value="fabric">Fabric</option>
            <option value="quilt">Quilt</option>
          </select>
          <select
            aria-label="Sort modpacks"
            value={sort}
            disabled={platform === "ftb"}
            onChange={(e) => setSort(e.target.value as ModpackSort)}
            className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none disabled:opacity-50 lg:col-span-2"
          >
            <option value="downloads">Popular</option>
            <option value="updated">Updated</option>
            <option value="relevance">Relevance</option>
          </select>
        </div>
      </div>

      <div
        ref={scrollContainerRef}
        className="min-h-[300px] max-h-[55vh] flex-1 overflow-y-auto pr-1"
      >
        {platform === "curseforge" && !curseforgeConfigured && !initialLoading ? (
          <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-6 text-center">
            <h2 className="text-sm font-semibold text-vp-text">CurseForge API Key Required</h2>
            <p className="mx-auto mt-1.5 max-w-md text-xs text-vp-muted">
              Add your free CurseForge API key in Settings to browse CurseForge modpacks.
            </p>
            <button
              type="button"
              onClick={() => {
                onClose();
                onOpenSettings();
              }}
              className="mt-3 rounded-lg bg-vp-accent px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover"
            >
              Open Settings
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
              Retry
            </button>
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-6 text-center text-sm text-vp-muted">
            No modpacks found matching your search.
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
                          {pack.author ? `by ${pack.author} · ` : ""}
                          {formatDownloads(pack.downloads)} downloads
                        </p>
                      </div>
                    </div>
                    <p className="line-clamp-2 text-xs text-vp-text-secondary">
                      {pack.summary || "No description provided."}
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
                      Select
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
                  Retry
                </button>
              </div>
            ) : loadingMore ? (
              <p className="py-3 text-center text-xs text-vp-muted">Loading more modpacks...</p>
            ) : !hasMore ? (
              <p className="py-3 text-center text-xs text-vp-subtle">End of results</p>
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
