import {
  type DragEvent,
  type FormEvent,
  useEffect,
  useId,
  useRef,
  useState,
} from "react";
import { ApiError } from "../api/client";
import {
  discardServerImport,
  finalizeServerImport,
  uploadImportArchive,
  type ImportUploadHandle,
} from "../api/imports";
import { getModpackDetail, searchModpacks } from "../api/modpacks";
import type {
  ImportAnalysisResponse,
  ImportTargetMode,
} from "../types/imports";
import type {
  ModpackDetailResponse,
  ModpackPlatform,
  ModpackSummary,
} from "../types/modpack";
import type {
  JvmFlagsPreset,
  Server,
  ServerMetaResponse,
  ServerType,
} from "../types/server";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
import { formatBytes, formatDownloads, formatServerType } from "../utils/format";
import { isJvmPresetCompatibleWithImage } from "../utils/jvmPresets";
import { computeDefaultModpackMemoryMb } from "../utils/memory";
import { HelpLink } from "./HelpLink";
import { RamOvercommitNotice } from "./RamOvercommitNotice";
import { ServerAdvancedSettings } from "./ServerAdvancedSettings";
import { ServerJvmFlagsSelect } from "./ServerJvmFlagsSelect";
import { ServerMemoryInput } from "./ServerMemoryInput";
import { VersionCombobox } from "./VersionCombobox";

interface ImportServerModalProps {
  open: boolean;
  meta: ServerMetaResponse | null;
  onClose: () => void;
  onOpenSettings: () => void;
  onImported: (server: Server) => void;
}

const BASE_TYPES: ServerType[] = ["VANILLA", "PAPER", "FABRIC", "NEOFORGE", "FORGE"];
const PLATFORMS: Array<{ id: ModpackPlatform; label: string }> = [
  { id: "modrinth", label: "Modrinth" },
  { id: "curseforge", label: "CurseForge" },
  { id: "ftb", label: "FTB" },
];

export function ImportServerModal({
  open,
  meta,
  onClose,
  onOpenSettings,
  onImported,
}: ImportServerModalProps) {
  const { locale, t, formatNumber } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const fileInputRef = useRef<HTMLInputElement>(null);
  const uploadHandleRef = useRef<ImportUploadHandle | null>(null);
  const titleId = useId();

  const [dragActive, setDragActive] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadProgress, setUploadProgress] = useState(0);
  const [analysis, setAnalysis] = useState<ImportAnalysisResponse | null>(null);

  const [targetMode, setTargetMode] = useState<ImportTargetMode>("base");
  const [name, setName] = useState("");
  const [mcType, setMcType] = useState<ServerType>("VANILLA");
  const [mcVersion, setMcVersion] = useState("LATEST");
  const [memoryMb, setMemoryMb] = useState(4096);
  const [jvmFlagsPreset, setJvmFlagsPreset] = useState<JvmFlagsPreset>("none");
  const [portMode, setPortMode] = useState<"auto" | "manual">("auto");
  const [manualPort, setManualPort] = useState("25565");
  const [image, setImage] = useState("itzg/minecraft-server:latest");
  const [autoStart, setAutoStart] = useState(false);
  const [acceptEula, setAcceptEula] = useState(false);
  const [mcLogRetentionDays, setMcLogRetentionDays] = useState(30);

  // Modpack target state
  const [platform, setPlatform] = useState<ModpackPlatform>("modrinth");
  const [modpackQuery, setModpackQuery] = useState("");
  const [modpackResults, setModpackResults] = useState<ModpackSummary[]>([]);
  const [searchingModpacks, setSearchingModpacks] = useState(false);
  const [cfConfigured, setCfConfigured] = useState(true);
  const [selectedModpack, setSelectedModpack] = useState<ModpackSummary | null>(null);
  const [modpackDetail, setModpackDetail] = useState<ModpackDetailResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [selectedVersionId, setSelectedVersionId] = useState("");
  const [keepConfigOverrides, setKeepConfigOverrides] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      setDragActive(false);
      setUploading(false);
      setUploadProgress(0);
      setAnalysis(null);
      setTargetMode("base");
      setName("");
      setMcType("VANILLA");
      setMcVersion("LATEST");
      setMemoryMb(4096);
      setJvmFlagsPreset("none");
      setPortMode("auto");
      setManualPort(String(meta?.next_available_port ?? 25565));
      setImage(meta?.default_image ?? "itzg/minecraft-server:latest");
      setAutoStart(false);
      setAcceptEula(false);
      setMcLogRetentionDays(30);
      setPlatform("modrinth");
      setModpackQuery("");
      setModpackResults([]);
      setSelectedModpack(null);
      setModpackDetail(null);
      setSelectedVersionId("");
      setKeepConfigOverrides(false);
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, meta]);

  function handleCloseAndCleanup() {
    if (uploading) {
      uploadHandleRef.current?.abort();
      uploadHandleRef.current = null;
      setUploading(false);
    }
    if (analysis) {
      void discardServerImport(analysis.import_id).catch(() => undefined);
    }
    onClose();
  }

  async function handleFileSelected(file: File) {
    if (uploading || submitting) return;
    if (analysis) {
      void discardServerImport(analysis.import_id).catch(() => undefined);
      setAnalysis(null);
    }

    setUploading(true);
    setUploadProgress(0);
    setError(null);
    setFieldErrors({});

    const handle = uploadImportArchive(file, (loaded, total) => {
      if (total > 0) {
        setUploadProgress(Math.min(100, Math.round((loaded / total) * 100)));
      }
    });
    uploadHandleRef.current = handle;

    try {
      const res = await handle.promise;
      setAnalysis(res);
      setName(res.suggested_name);
      const sug = res.suggestion;
      if (sug) {
        setTargetMode(sug.target_mode);
        if (sug.mc_type) {
          setMcType(sug.mc_type);
        }
        if (sug.mc_version) {
          setMcVersion(sug.mc_version);
        }
        if (sug.image) {
          setImage(sug.image);
        }
        if (sug.target_mode === "modpack") {
          const defaultMpMem = computeDefaultModpackMemoryMb(
            null,
            meta?.host_memory?.host_total_memory_mb,
          );
          setMemoryMb(defaultMpMem.memoryMb);
          if (sug.modpack_platform) {
            setPlatform(sug.modpack_platform);
          }
          if (sug.modpack_name || sug.modpack_slug) {
            setModpackQuery(sug.modpack_name ?? sug.modpack_slug ?? "");
          }
          if (sug.modpack_platform && sug.modpack_project_id) {
            const mpPlatform = sug.modpack_platform;
            const mpProjectId = sug.modpack_project_id;
            const mpVersionId = sug.modpack_version_id ?? "";
            setLoadingDetail(true);
            void getModpackDetail(mpPlatform, mpProjectId)
              .then((det) => {
                setSelectedModpack({
                  platform: det.platform,
                  project_id: det.project_id,
                  slug: det.slug,
                  name: det.name,
                  summary: det.summary,
                  author: det.author,
                  icon_url: det.icon_url,
                  website_url: det.website_url,
                  downloads: det.downloads,
                  mc_versions: det.mc_versions,
                  loaders: det.loaders,
                  updated_at: null,
                });
                setModpackDetail(det);
                if (mpVersionId && det.versions.some((v) => v.version_id === mpVersionId)) {
                  setSelectedVersionId(mpVersionId);
                } else if (det.versions.length > 0) {
                  setSelectedVersionId(det.versions[0].version_id);
                }
                const mpMem = computeDefaultModpackMemoryMb(
                  det.recommended_memory_mb,
                  meta?.host_memory?.host_total_memory_mb,
                );
                setMemoryMb(mpMem.memoryMb);
                if (det.recommended_java_image) {
                  setImage(det.recommended_java_image);
                }
              })
              .catch(() => undefined)
              .finally(() => setLoadingDetail(false));
          }
        }
      } else if (res.mods_count > 0) {
        setMcType("FORGE");
      } else if (res.plugins_count > 0 || res.source_world_layout === "paper_split") {
        setMcType("PAPER");
      } else {
        setMcType("VANILLA");
      }
    } catch (err) {
      if (err instanceof ApiError && err.message === "Upload cancelled.") {
        setError(null);
      } else {
        setError(translateApiError(err, t, "server.import_modal.err_upload"));
      }
    } finally {
      uploadHandleRef.current = null;
      setUploading(false);
    }
  }

  async function handleSearchModpacks(targetPlatform = platform) {
    setSearchingModpacks(true);
    setError(null);
    try {
      const res = await searchModpacks({
        platform: targetPlatform,
        query: modpackQuery,
        page: 1,
        page_size: 12,
      });
      setModpackResults(res.items);
      setCfConfigured(res.curseforge_configured);
    } catch (err) {
      setError(translateApiError(err, t, "server.import_modal.err_modpack_search"));
    } finally {
      setSearchingModpacks(false);
    }
  }

  useEffect(() => {
    if (open && analysis && targetMode === "modpack") {
      void handleSearchModpacks(platform);
    }
    // eslint-disable-next-line react-hooks/exhaustive-deps
  }, [open, analysis, targetMode, platform]);

  async function handleSelectModpack(item: ModpackSummary) {
    setSelectedModpack(item);
    setModpackDetail(null);
    setSelectedVersionId("");
    setLoadingDetail(true);
    setError(null);
    try {
      const det = await getModpackDetail(item.platform, item.project_id);
      setModpackDetail(det);
      if (det.versions.length > 0) {
        setSelectedVersionId(det.versions[0].version_id);
      }
      if (det.recommended_java_image) {
        setImage(det.recommended_java_image);
      }
      const mpMem = computeDefaultModpackMemoryMb(
        det.recommended_memory_mb,
        meta?.host_memory?.host_total_memory_mb,
      );
      setMemoryMb(mpMem.memoryMb);
    } catch (err) {
      setError(translateApiError(err, t, "server.import_modal.err_modpack_versions"));
    } finally {
      setLoadingDetail(false);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!analysis) return;

    const errors: Record<string, string> = {};
    if (!name.trim()) {
      errors.name = t("server.import_modal.err_name_required");
    }
    if (!Number.isFinite(memoryMb) || memoryMb < 512 || memoryMb > 65536) {
      errors.memoryMb = t("server.import_modal.err_memory_invalid");
    }
    let parsedPort: number | null = null;
    if (portMode === "manual") {
      parsedPort = Number.parseInt(manualPort, 10);
      if (!Number.isFinite(parsedPort) || parsedPort < 1024 || parsedPort > 65535) {
        errors.manualPort = t("server.import_modal.err_port_range");
      }
    }
    if (targetMode === "modpack" && !selectedModpack) {
      errors.modpack = t("server.import_modal.err_modpack_required");
    }
    if (!acceptEula) {
      errors.acceptEula = t("server.import_modal.err_eula_required");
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
      errors.mcLogRetentionDays = t("server.import_modal.err_retention_range");
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) return;

    const chosenVersion = modpackDetail?.versions.find((v) => v.version_id === selectedVersionId);

    setSubmitting(true);
    setError(null);
    try {
      const server = await finalizeServerImport(analysis.import_id, {
        name: name.trim(),
        target_mode: targetMode,
        mc_type: mcType,
        mc_version:
          targetMode === "modpack"
            ? (chosenVersion?.mc_versions[0] ?? "LATEST")
            : mcVersion,
        modpack_platform: targetMode === "modpack" ? selectedModpack?.platform : undefined,
        modpack_project_id: targetMode === "modpack" ? selectedModpack?.project_id : undefined,
        modpack_slug: targetMode === "modpack" ? selectedModpack?.slug : undefined,
        modpack_name: targetMode === "modpack" ? selectedModpack?.name : undefined,
        modpack_version_id: targetMode === "modpack" ? (selectedVersionId || null) : undefined,
        modpack_version_name:
          targetMode === "modpack" ? (chosenVersion?.version_name ?? null) : undefined,
        keep_config_overrides: targetMode === "modpack" ? keepConfigOverrides : false,
        memory_mb: memoryMb,
        use_aikar_flags: jvmFlagsPreset === "aikar",
        jvm_flags_preset: jvmFlagsPreset,
        mc_log_retention_days: mcLogRetentionDays,
        host_port: parsedPort,
        image,
        auto_start: autoStart,
        accept_eula: true,
      });
      setAnalysis(null);
      onImported(server);
      onClose();
    } catch (err) {
      setError(translateApiError(err, t, "server.import_modal.err_submit"));
    } finally {
      setSubmitting(false);
    }
  }

  function handleDrop(event: DragEvent<HTMLDivElement>) {
    event.preventDefault();
    event.stopPropagation();
    setDragActive(false);
    const file = event.dataTransfer.files?.[0];
    if (file) {
      void handleFileSelected(file);
    }
  }

  const targetWillConvertTo =
    analysis && targetMode === "base" && mcType === "PAPER" && analysis.source_world_layout === "vanilla_integrated"
      ? t("server.import_modal.layout_paper")
      : analysis &&
          !(targetMode === "base" && mcType === "PAPER") &&
          analysis.source_world_layout === "paper_split"
        ? t("server.import_modal.layout_vanilla")
        : null;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        if (!submitting) handleCloseAndCleanup();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !submitting) {
          handleCloseAndCleanup();
        }
      }}
      className="m-auto w-full max-w-[95vw] rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-5xl max-h-[90vh]"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <div>
          <div className="flex items-center gap-2">
            <h2 id={titleId} className="text-base font-semibold text-vp-text">
              {t("server.import_modal.title")}
            </h2>
            <HelpLink
              to="/docs/server-import"
              label={t("server.import_modal.help_label")}
              newTab
            />
          </div>
          <p className="text-xs text-vp-muted">
            {t("server.import_modal.subtitle")}
          </p>
        </div>
        <button
          type="button"
          disabled={submitting}
          onClick={handleCloseAndCleanup}
          aria-label={t("server.import_modal.close_aria")}
          className="rounded-lg px-2 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
        >
          &times;
        </button>
      </div>

      <div className="min-h-0 flex-1 overflow-y-auto px-5 py-4">
        {error && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-rose-500/35 bg-rose-500/12 px-4 py-3 text-sm text-rose-700 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        {!analysis ? (
          <div className="space-y-4">
            <div
              onDragOver={(e) => {
                e.preventDefault();
                setDragActive(true);
              }}
              onDragLeave={() => setDragActive(false)}
              onDrop={handleDrop}
              className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-10 text-center transition ${
                dragActive
                  ? "border-vp-accent bg-vp-accent-soft/60"
                  : "border-vp-border-strong bg-vp-bg"
              }`}
            >
              <input
                ref={fileInputRef}
                type="file"
                accept=".zip,.tar.gz,.tgz,.tar.zst"
                className="hidden"
                onChange={(e) => {
                  const file = e.target.files?.[0];
                  e.target.value = "";
                  if (file) void handleFileSelected(file);
                }}
              />
              <p className="text-sm font-semibold text-vp-text">
                {uploading ? t("server.import_modal.uploading") : t("server.import_modal.dropzone_title")}
              </p>
              <p className="mt-1 text-xs text-vp-muted">
                {t("server.import_modal.dropzone_hint")}
              </p>

              {uploading ? (
                <div className="mt-5 w-full max-w-md space-y-2">
                  <div className="h-2 w-full overflow-hidden rounded-full bg-vp-surface-muted">
                    <div
                      className="h-full bg-vp-accent transition-all"
                      style={{ width: `${uploadProgress}%` }}
                    />
                  </div>
                  <div className="flex items-center justify-between text-xs text-vp-muted">
                    <span>{t("server.import_modal.upload_progress", { progress: uploadProgress })}</span>
                    <button
                      type="button"
                      onClick={() => uploadHandleRef.current?.abort()}
                      className="rounded border border-vp-border-strong px-2.5 py-1 text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      {t("server.import_modal.cancel")}
                    </button>
                  </div>
                </div>
              ) : (
                <button
                  type="button"
                  onClick={() => fileInputRef.current?.click()}
                  className="mt-4 rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover"
                >
                  {t("server.import_modal.choose_archive")}
                </button>
              )}
            </div>
          </div>
        ) : (
          <form noValidate autoComplete="off" onSubmit={(e) => void handleSubmit(e)} className="space-y-5">
            {/* Analysis Summary Card */}
            <div className="rounded-xl border border-vp-border bg-vp-bg p-4">
              <div className="flex flex-wrap items-center justify-between gap-2">
                <div>
                  <p className="text-xs font-semibold uppercase tracking-wide text-vp-accent">
                    {analysis.import_kind === "world_only"
                      ? t("server.import_modal.kind_world")
                      : t("server.import_modal.kind_full")}
                  </p>
                  <p className="mt-0.5 font-mono text-sm font-semibold text-vp-text">
                    {analysis.filename}
                  </p>
                </div>
                <button
                  type="button"
                  onClick={() => {
                    void discardServerImport(analysis.import_id).catch(() => undefined);
                    setAnalysis(null);
                  }}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {t("server.import_modal.change_archive")}
                </button>
              </div>

              <dl className="mt-3 grid grid-cols-2 gap-3 text-xs sm:grid-cols-4">
                <div>
                  <dt className="text-vp-muted">{t("server.import_modal.world_folder")}</dt>
                  <dd className="font-mono font-medium text-vp-text">{analysis.world_name}</dd>
                </div>
                <div>
                  <dt className="text-vp-muted">{t("server.import_modal.extracted_size")}</dt>
                  <dd className="font-mono font-medium text-vp-text">
                    {t("server.import_modal.analysis_files", {
                      size: formatBytes(analysis.extracted_bytes, locale),
                      count: formatNumber(analysis.file_count),
                    })}
                  </dd>
                </div>
                <div>
                  <dt className="text-vp-muted">{t("server.import_modal.mods_plugins")}</dt>
                  <dd className="font-medium text-vp-text">
                    {t("server.import_modal.mods_plugins_value", {
                      mods: formatNumber(analysis.mods_count),
                      plugins: formatNumber(analysis.plugins_count),
                    })}
                  </dd>
                </div>
                <div>
                  <dt className="text-vp-muted">{t("server.import_modal.source_layout")}</dt>
                  <dd className="font-mono font-medium text-vp-text">
                    {analysis.source_world_layout}
                  </dd>
                </div>
              </dl>

              {analysis.suggestion && (
                <div className="mt-3 rounded-lg border border-vp-border bg-vp-surface-muted px-3 py-2 text-xs text-vp-text-secondary">
                  <span className="font-semibold text-vp-text">
                    {analysis.suggestion.source_label}:
                  </span>{" "}
                  {t("server.import_modal.suggestion_hint")}
                </div>
              )}

              {targetWillConvertTo && (
                <div className="mt-3 rounded-lg border border-vp-accent/35 bg-vp-accent-soft px-3 py-2 text-xs text-vp-text">
                  {renderRichText(
                    t("server.import_modal.conversion_notice", { target: targetWillConvertTo }),
                    {
                      label: (children) => <span className="font-semibold">{children}</span>,
                      target: (children) => <span className="font-mono">{children}</span>,
                    },
                  )}
                </div>
              )}

              {analysis.warnings.length > 0 && (
                <ul className="mt-3 space-y-1 text-xs text-amber-800 dark:text-amber-200">
                  {analysis.warnings.map((w, idx) => (
                    <li key={idx}>• {w}</li>
                  ))}
                </ul>
              )}
            </div>

            {/* Target Mode Tabs: Base Server | Modpack */}
            <div className="flex items-center gap-2 border-b border-vp-border pb-3">
              <button
                type="button"
                onClick={() => setTargetMode("base")}
                className={`rounded-lg px-3.5 py-1.5 text-sm font-medium ${
                  targetMode === "base"
                    ? "bg-vp-accent text-white"
                    : "bg-vp-surface-muted text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {t("server.import_modal.target_base")}
              </button>
              <button
                type="button"
                onClick={() => setTargetMode("modpack")}
                className={`rounded-lg px-3.5 py-1.5 text-sm font-medium ${
                  targetMode === "modpack"
                    ? "bg-vp-accent text-white"
                    : "bg-vp-surface-muted text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {t("server.import_modal.target_modpack")}
              </button>
            </div>

            {targetMode === "base" ? (
              <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
                <div className="space-y-1.5">
                  <label className="block text-xs font-medium text-vp-text-secondary">
                    {t("server.import_modal.server_type")}
                  </label>
                  <select
                    value={mcType}
                    onChange={(e) => setMcType(e.target.value as ServerType)}
                    className="w-full rounded-xl border border-vp-border-strong bg-vp-bg px-3 py-2 text-sm text-vp-text"
                  >
                    {BASE_TYPES.map((tp) => (
                      <option key={tp} value={tp}>
                        {formatServerType(tp)}
                      </option>
                    ))}
                  </select>
                </div>
                <div className="space-y-1.5">
                  <label className="block text-xs font-medium text-vp-text-secondary">
                    {t("server.import_modal.mc_version")}
                  </label>
                  <VersionCombobox
                    id="import-mc-version"
                    mcType={mcType}
                    value={mcVersion}
                    onChange={setMcVersion}
                  />
                </div>
              </div>
            ) : (
              <div className="space-y-4 rounded-xl border border-vp-border bg-vp-bg p-4">
                <div className="rounded-lg border border-vp-accent/35 bg-vp-accent-soft px-3 py-2 text-xs text-vp-text-secondary">
                  {renderRichText(t("server.import_modal.clean_modpack_notice"), {
                    label: (children) => (
                      <span className="font-semibold text-vp-text">{children}</span>
                    ),
                    mono1: (children) => <span className="font-mono">{children}</span>,
                    mono2: (children) => <span className="font-mono">{children}</span>,
                  })}
                </div>

                <div className="flex flex-wrap items-center gap-2">
                  {PLATFORMS.map((p) => (
                    <button
                      key={p.id}
                      type="button"
                      onClick={() => setPlatform(p.id)}
                      className={`rounded-lg px-3 py-1.5 text-xs font-medium ${
                        platform === p.id
                          ? "bg-vp-accent text-white"
                          : "bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
                      }`}
                    >
                      {p.label}
                    </button>
                  ))}
                  <div className="flex flex-1 gap-2">
                    <input
                      type="search"
                      autoComplete="off"
                      autoCorrect="off"
                      autoCapitalize="none"
                      spellCheck={false}
                      value={modpackQuery}
                      onChange={(e) => setModpackQuery(e.target.value)}
                      onKeyDown={(e) => {
                        if (e.key === "Enter") {
                          e.preventDefault();
                          void handleSearchModpacks();
                        }
                      }}
                      placeholder={t("server.import_modal.modpack_search_placeholder", {
                        platform,
                      })}
                      className="min-w-0 flex-1 rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs text-vp-text"
                    />
                    <button
                      type="button"
                      onClick={() => void handleSearchModpacks()}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      {t("server.import_modal.modpack_search_btn")}
                    </button>
                  </div>
                </div>

                {platform === "curseforge" && !cfConfigured && (
                  <div className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-amber-500/40 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200">
                    <span>{t("server.import_modal.curseforge_key_notice")}</span>
                    <button
                      type="button"
                      onClick={() => {
                        handleCloseAndCleanup();
                        onOpenSettings();
                      }}
                      className="rounded bg-amber-600 px-2.5 py-1 font-medium text-white"
                    >
                      {t("server.import_modal.open_settings")}
                    </button>
                  </div>
                )}

                {fieldErrors.modpack && (
                  <p className="text-xs text-rose-600 dark:text-rose-300">{fieldErrors.modpack}</p>
                )}

                <div className="grid max-h-52 grid-cols-1 gap-2 overflow-y-auto sm:grid-cols-2">
                  {searchingModpacks ? (
                    <p className="col-span-full py-4 text-center text-xs text-vp-muted">
                      {t("server.import_modal.modpack_searching")}
                    </p>
                  ) : (
                    modpackResults.map((mp) => {
                      const active = selectedModpack?.project_id === mp.project_id;
                      return (
                        <button
                          key={`${mp.platform}-${mp.project_id}`}
                          type="button"
                          onClick={() => void handleSelectModpack(mp)}
                          className={`rounded-xl border p-2.5 text-left transition ${
                            active
                              ? "border-vp-accent bg-vp-accent-soft"
                              : "border-vp-border bg-vp-surface hover:bg-vp-elevated"
                          }`}
                        >
                          <p className="truncate text-xs font-semibold text-vp-text">{mp.name}</p>
                          <p className="mt-0.5 truncate text-[11px] text-vp-muted">
                            {mp.author ?? mp.platform} ·{" "}
                            {t("server.import_modal.modpack_downloads", {
                              count: formatDownloads(mp.downloads, locale),
                            })}
                          </p>
                        </button>
                      );
                    })
                  )}
                </div>

                {selectedModpack && (
                  <div className="space-y-2 rounded-lg border border-vp-border bg-vp-surface p-3">
                    <p className="text-xs font-semibold text-vp-text">
                      {t("server.import_modal.modpack_selected", { name: selectedModpack.name })}
                    </p>
                    {loadingDetail ? (
                      <p className="text-xs text-vp-muted">
                        {t("server.import_modal.modpack_loading_versions")}
                      </p>
                    ) : modpackDetail && modpackDetail.versions.length > 0 ? (
                      <select
                        value={selectedVersionId}
                        onChange={(e) => setSelectedVersionId(e.target.value)}
                        className="w-full rounded-lg border border-vp-border-strong bg-vp-bg px-3 py-1.5 text-xs text-vp-text"
                      >
                        {modpackDetail.versions.map((ver) => (
                          <option key={ver.version_id} value={ver.version_id}>
                            {ver.version_name} ({ver.mc_versions.join(", ") || "MC"})
                          </option>
                        ))}
                      </select>
                    ) : null}

                    <label className="flex items-center gap-2 pt-1 text-xs text-vp-text-secondary">
                      <input
                        type="checkbox"
                        checked={keepConfigOverrides}
                        onChange={(e) => setKeepConfigOverrides(e.target.checked)}
                        className="h-4 w-4 rounded accent-vp-accent"
                      />
                      <span>{t("server.import_modal.keep_config_overrides")}</span>
                    </label>
                  </div>
                )}
              </div>
            )}

            {/* Common Server Configuration */}
            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-vp-text-secondary">
                  {t("server.import_modal.server_name")}
                </label>
                <input
                  type="text"
                  autoComplete="off"
                  autoCorrect="off"
                  autoCapitalize="none"
                  spellCheck={false}
                  value={name}
                  onChange={(e) => setName(e.target.value)}
                  className="w-full rounded-xl border border-vp-border-strong bg-vp-bg px-3 py-2 text-sm text-vp-text"
                />
                {fieldErrors.name && (
                  <p className="text-xs text-rose-600 dark:text-rose-300">{fieldErrors.name}</p>
                )}
              </div>

              <div className="space-y-1.5">
                <label className="block text-xs font-medium text-vp-text-secondary">
                  {t("server.import_modal.port_label")}
                </label>
                <div className="flex gap-2">
                  <select
                    value={portMode}
                    onChange={(e) => setPortMode(e.target.value as "auto" | "manual")}
                    className="rounded-xl border border-vp-border-strong bg-vp-bg px-3 py-2 text-sm text-vp-text"
                  >
                    <option value="auto">
                      {t("server.import_modal.port_auto", {
                        port: meta?.next_available_port ?? 25565,
                      })}
                    </option>
                    <option value="manual">{t("server.import_modal.port_manual")}</option>
                  </select>
                  {portMode === "manual" && (
                    <input
                      type="number"
                      autoComplete="off"
                      value={manualPort}
                      onChange={(e) => setManualPort(e.target.value)}
                      className="w-full rounded-xl border border-vp-border-strong bg-vp-bg px-3 py-2 text-sm text-vp-text"
                    />
                  )}
                </div>
                {fieldErrors.manualPort && (
                  <p className="text-xs text-rose-600 dark:text-rose-300">
                    {fieldErrors.manualPort}
                  </p>
                )}
              </div>
            </div>

            <div className="space-y-2.5">
              <ServerMemoryInput
                idPrefix="import"
                valueMb={memoryMb}
                onChangeMb={setMemoryMb}
                hostMemory={meta?.host_memory ?? null}
                minPresetMb={2048}
                error={fieldErrors.memoryMb}
                onClearError={() => setFieldErrors((prev) => ({ ...prev, memoryMb: "" }))}
              />
              <ServerJvmFlagsSelect
                idPrefix="import"
                value={jvmFlagsPreset}
                onChange={setJvmFlagsPreset}
                memoryMb={memoryMb}
                image={image}
                mcType={mcType}
                hostCpuCores={meta?.host_cpu_cores}
                hostArch={meta?.host_arch}
              />
              <RamOvercommitNotice
                hostMemory={meta?.host_memory ?? null}
                additionalMemoryMb={memoryMb}
              />
            </div>

            <ServerAdvancedSettings
              idPrefix="import"
              image={image}
              onImageChange={setImage}
              retentionDays={mcLogRetentionDays}
              onRetentionDaysChange={setMcLogRetentionDays}
              retentionError={fieldErrors.mcLogRetentionDays}
              onClearRetentionError={() =>
                setFieldErrors((prev) => ({ ...prev, mcLogRetentionDays: "" }))
              }
            />

            <div className="space-y-3 border-t border-vp-border pt-3">
              <label className="flex items-center gap-2.5 text-sm text-vp-text-secondary">
                <input
                  type="checkbox"
                  checked={autoStart}
                  onChange={(e) => setAutoStart(e.target.checked)}
                  className="h-4 w-4 rounded accent-vp-accent"
                />
                <span>{t("server.import_modal.auto_start")}</span>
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
                      {renderRichText(t("server.import_modal.eula_text"), {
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
            </div>

            <div className="flex justify-end gap-2 border-t border-vp-border pt-4">
              <button
                type="button"
                disabled={submitting}
                onClick={handleCloseAndCleanup}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("server.import_modal.cancel")}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-40"
              >
                {submitting
                  ? t("server.import_modal.submit_importing")
                  : t("server.import_modal.submit_import")}
              </button>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}
