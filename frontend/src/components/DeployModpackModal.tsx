import { useEffect, useId, useMemo, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { deployModpack, getModpackDetail } from "../api/modpacks";
import { fetchServerMeta } from "../api/servers";
import type {
  ModpackDetailResponse,
  ModpackSummary,
  ModpackVersion,
} from "../types/modpack";
import type { Server, ServerMetaResponse } from "../types/server";
import { JAVA_IMAGE_OPTIONS } from "../utils/format";

interface DeployModpackModalProps {
  open: boolean;
  modpack: ModpackSummary | null;
  onClose: () => void;
  onDeployed: (server: Server) => void;
}

const PLATFORM_LABEL: Record<ModpackSummary["platform"], string> = {
  modrinth: "Modrinth",
  curseforge: "CurseForge",
  ftb: "FTB",
};

export function DeployModpackModal({
  open,
  modpack,
  onClose,
  onDeployed,
}: DeployModpackModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [detail, setDetail] = useState<ModpackDetailResponse | null>(null);
  const [meta, setMeta] = useState<ServerMetaResponse | null>(null);
  const [loadingDetail, setLoadingDetail] = useState(false);

  const [versionQuery, setVersionQuery] = useState("");
  const [selectedVersionId, setSelectedVersionId] = useState<string>("");
  const [serverName, setServerName] = useState("");
  const [memoryMb, setMemoryMb] = useState(4096);
  const [portInput, setPortInput] = useState("");
  const [image, setImage] = useState("itzg/minecraft-server:latest");
  const [acceptEula, setAcceptEula] = useState(false);
  const [autoStart, setAutoStart] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && modpack && !dialog.open) {
      setDetail(null);
      setVersionQuery("");
      setSelectedVersionId("");
      setServerName(modpack.name.slice(0, 100));
      setMemoryMb(4096);
      setPortInput("");
      setImage("itzg/minecraft-server:latest");
      setAcceptEula(false);
      setAutoStart(true);
      setError(null);
      dialog.showModal();
    } else if ((!open || !modpack) && dialog.open) {
      dialog.close();
    }
  }, [open, modpack]);

  useEffect(() => {
    if (!open || !modpack) {
      return;
    }
    let cancelled = false;
    setLoadingDetail(true);

    void Promise.all([
      getModpackDetail(modpack.platform, modpack.project_id),
      fetchServerMeta().catch(() => null),
    ])
      .then(([packDetail, serverMeta]) => {
        if (cancelled) {
          return;
        }
        setDetail(packDetail);
        if (serverMeta) {
          setMeta(serverMeta);
        }
        setMemoryMb(packDetail.recommended_memory_mb || 4096);
        setImage(packDetail.recommended_java_image || "itzg/minecraft-server:latest");
      })
      .catch((err: unknown) => {
        if (!cancelled) {
          setError(err instanceof ApiError ? err.message : "Failed to load modpack versions.");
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
  }, [open, modpack]);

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
    return detail.versions.find((v) => v.version_id === selectedVersionId) ?? detail.latest_version;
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
    if (chosen?.recommended_memory_mb) {
      setMemoryMb(chosen.recommended_memory_mb);
    }
  }

  const isJava8CurseForge =
    modpack?.platform === "curseforge" &&
    image.toLowerCase().includes(":java8");

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!modpack || !acceptEula) {
      return;
    }

    const parsedPort = portInput.trim() ? Number.parseInt(portInput.trim(), 10) : null;
    if (portInput.trim() && (parsedPort === null || Number.isNaN(parsedPort))) {
      setError("Host port must be a valid number.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const created = await deployModpack({
        platform: modpack.platform,
        project_id: modpack.project_id,
        slug: detail?.slug ?? modpack.slug,
        modpack_name: detail?.name ?? modpack.name,
        version_id: selectedVersionId || null,
        version_name: selectedVersion?.version_name ?? null,
        mc_version: selectedVersion?.mc_versions[0] ?? modpack.mc_versions[0] ?? null,
        server_name: serverName.trim(),
        memory_mb: memoryMb,
        host_port: parsedPort,
        image,
        accept_eula: true,
        auto_start: autoStart,
      });
      onDeployed(created);
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to deploy modpack.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 p-6 text-slate-100 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <div>
          <h1 id={titleId} className="text-lg font-semibold text-white">
            Install Modpack
          </h1>
          {modpack && (
            <p className="text-xs text-slate-400">
              {PLATFORM_LABEL[modpack.platform]} &middot; {modpack.name}
            </p>
          )}
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg px-2.5 py-1 text-sm text-slate-400 hover:bg-slate-800 hover:text-white"
        >
          Close
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      <form onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
        <div>
          <label htmlFor="deploy-server-name" className="block text-sm font-medium text-slate-200">
            Server Name
          </label>
          <input
            id="deploy-server-name"
            type="text"
            required
            maxLength={100}
            autoFocus
            value={serverName}
            onChange={(e) => setServerName(e.target.value)}
            className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
          />
        </div>

        <div>
          <div className="flex items-center justify-between">
            <label htmlFor="deploy-version" className="block text-sm font-medium text-slate-200">
              Modpack Version
            </label>
            {loadingDetail && <span className="text-xs text-slate-400">Loading versions...</span>}
          </div>
          <input
            type="search"
            aria-label="Filter versions"
            value={versionQuery}
            onChange={(e) => setVersionQuery(e.target.value)}
            placeholder="Filter by version or MC version..."
            className="mt-1.5 block w-full rounded-lg border border-slate-800 bg-slate-950/70 px-3 py-1.5 text-xs text-slate-200 placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
          />
          <select
            id="deploy-version"
            value={selectedVersionId}
            onChange={(e) => handleVersionChange(e.target.value)}
            disabled={loadingDetail}
            className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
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

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="deploy-memory" className="block text-sm font-medium text-slate-200">
              Memory (MB)
            </label>
            <input
              id="deploy-memory"
              type="number"
              min={512}
              max={65536}
              step={256}
              value={memoryMb}
              onChange={(e) => setMemoryMb(Number.parseInt(e.target.value, 10) || 1024)}
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="deploy-port" className="block text-sm font-medium text-slate-200">
              Host Port
            </label>
            <input
              id="deploy-port"
              type="number"
              min={1024}
              max={65535}
              value={portInput}
              onChange={(e) => setPortInput(e.target.value)}
              placeholder={
                meta?.next_available_port ? `Auto (${meta.next_available_port})` : "Auto"
              }
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none"
            />
          </div>
        </div>

        <details className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
          <summary className="cursor-pointer text-xs font-medium text-slate-300">
            Advanced: Java Runtime ({JAVA_IMAGE_OPTIONS.find((o) => o.value === image)?.label ?? image})
          </summary>
          <div className="mt-2.5">
            <label htmlFor="deploy-image" className="block text-xs text-slate-400">
              Auto-selected from the modpack&apos;s Minecraft/Java requirements
            </label>
            <select
              id="deploy-image"
              value={image}
              onChange={(e) => setImage(e.target.value)}
              className="mt-1 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
            >
              {JAVA_IMAGE_OPTIONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
          </div>
        </details>

        {isJava8CurseForge && (
          <div className="rounded-lg border border-amber-500/30 bg-amber-500/10 p-3 text-xs text-amber-200">
            Legacy Java 8 CurseForge modpack: VoxelPod will securely provide your configured
            CurseForge API key via <code className="text-amber-100">CF_API_KEY_FILE</code>{" "}
            (excluded from backups).
          </div>
        )}

        <div className="space-y-2.5 rounded-xl border border-slate-800 bg-slate-950/60 p-3.5">
          <label className="flex items-start gap-2.5 text-sm text-slate-200">
            <input
              type="checkbox"
              checked={acceptEula}
              onChange={(e) => setAcceptEula(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded border-slate-700 bg-slate-950 text-emerald-600 focus:ring-emerald-500"
            />
            <span>
              I accept the{" "}
              <a
                href="https://aka.ms/MinecraftEULA"
                target="_blank"
                rel="noopener noreferrer"
                className="text-emerald-400 underline hover:text-emerald-300"
              >
                Minecraft EULA
              </a>{" "}
              (required to run a server).
            </span>
          </label>

          <label className="flex items-center gap-2.5 text-sm text-slate-300">
            <input
              type="checkbox"
              checked={autoStart}
              onChange={(e) => setAutoStart(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-emerald-600 focus:ring-emerald-500"
            />
            <span>Start server immediately after creation</span>
          </label>
        </div>

        <div className="flex justify-end gap-2.5 border-t border-slate-800 pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-slate-700 bg-slate-800 px-4 py-2 text-sm font-medium text-slate-200 hover:bg-slate-700"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting || !acceptEula || !serverName.trim()}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {submitting ? "Deploying..." : "Deploy Modpack"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
