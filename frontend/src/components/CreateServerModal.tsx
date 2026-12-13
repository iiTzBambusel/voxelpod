import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { createServer } from "../api/servers";
import type { Server, ServerMetaResponse, ServerType } from "../types/server";
import { formatServerType, JAVA_IMAGE_OPTIONS } from "../utils/format";
import { VersionCombobox } from "./VersionCombobox";

interface CreateServerModalProps {
  open: boolean;
  meta: ServerMetaResponse | null;
  onClose: () => void;
  onCreated: (server: Server) => void;
}

const RAM_PRESETS = [1024, 2048, 4096, 8192];
const FALLBACK_TYPES: ServerType[] = ["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"];

export function CreateServerModal({
  open,
  meta,
  onClose,
  onCreated,
}: CreateServerModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [name, setName] = useState("");
  const [mcType, setMcType] = useState<ServerType>("VANILLA");
  const [mcVersion, setMcVersion] = useState("LATEST");
  const [memoryMb, setMemoryMb] = useState(2048);
  const [portMode, setPortMode] = useState<"auto" | "manual">("auto");
  const [manualPort, setManualPort] = useState("25565");
  const [image, setImage] = useState("itzg/minecraft-server:latest");
  const [autoStart, setAutoStart] = useState(true);
  const [acceptEula, setAcceptEula] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setName("");
      setMcType("VANILLA");
      setMcVersion("LATEST");
      setMemoryMb(2048);
      setPortMode("auto");
      setManualPort(String(meta?.next_available_port ?? 25565));
      setImage(meta?.default_image ?? "itzg/minecraft-server:latest");
      setAutoStart(true);
      setAcceptEula(false);
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, meta]);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!acceptEula) {
      setError("You must accept the Minecraft EULA before creating a server.");
      return;
    }

    let parsedPort: number | null = null;
    if (portMode === "manual") {
      parsedPort = Number.parseInt(manualPort, 10);
      if (!Number.isFinite(parsedPort) || parsedPort < 1024 || parsedPort > 65535) {
        setError("Manual port must be between 1024 and 65535.");
        return;
      }
    }

    setSubmitting(true);
    setError(null);
    try {
      const server = await createServer({
        name: name.trim(),
        mc_type: mcType,
        mc_version: mcVersion.trim() || "LATEST",
        memory_mb: memoryMb,
        host_port: parsedPort,
        image: image.trim() || "itzg/minecraft-server:latest",
        accept_eula: true,
        auto_start: autoStart,
      });
      onCreated(server);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to create server.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  const supportedTypes = meta?.supported_types ?? FALLBACK_TYPES;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto w-full max-w-lg rounded-2xl border border-slate-800 bg-slate-900 p-6 text-slate-100 shadow-2xl"
    >
      <div className="flex items-center justify-between gap-4 border-b border-slate-800 pb-4">
        <h1 id={titleId} className="text-lg font-semibold text-white">
          Create Minecraft Server
        </h1>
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
          <label htmlFor="create-name" className="block text-sm font-medium text-slate-200">
            Server Name
          </label>
          <input
            id="create-name"
            type="text"
            required
            maxLength={100}
            autoFocus
            placeholder="e.g. Survival SMP"
            value={name}
            onChange={(e) => setName(e.target.value)}
            className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
          />
        </div>

        <div className="grid gap-4 sm:grid-cols-2">
          <div>
            <label htmlFor="create-type" className="block text-sm font-medium text-slate-200">
              Server Type
            </label>
            <select
              id="create-type"
              value={mcType}
              onChange={(e) => setMcType(e.target.value as ServerType)}
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950 px-3 py-2 text-sm text-white focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            >
              {supportedTypes.map((typeOption) => (
                <option key={typeOption} value={typeOption}>
                  {formatServerType(typeOption)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="create-version" className="block text-sm font-medium text-slate-200">
              Minecraft Version
            </label>
            <VersionCombobox
              id="create-version"
              mcType={mcType}
              value={mcVersion}
              onChange={setMcVersion}
            />
          </div>
        </div>

        <div>
          <span className="block text-sm font-medium text-slate-200">Memory (RAM)</span>
          <div className="mt-1.5 flex flex-wrap items-center gap-2">
            {RAM_PRESETS.map((preset) => (
              <button
                key={preset}
                type="button"
                onClick={() => setMemoryMb(preset)}
                className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  memoryMb === preset
                    ? "bg-emerald-600 text-white"
                    : "border border-slate-700 bg-slate-950 text-slate-300 hover:bg-slate-800"
                }`}
              >
                {preset >= 1024 ? `${preset / 1024} GB` : `${preset} MB`}
              </button>
            ))}
            <input
              aria-label="Custom memory in MB"
              type="number"
              min={512}
              max={65536}
              step={256}
              value={memoryMb}
              onChange={(e) => setMemoryMb(Number.parseInt(e.target.value, 10) || 512)}
              className="w-28 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-xs text-white focus:border-emerald-500 focus:outline-none"
            />
            <span className="text-xs text-slate-400">MB</span>
          </div>
        </div>

        <div>
          <span className="block text-sm font-medium text-slate-200">Game Port</span>
          <div className="mt-1.5 flex flex-wrap items-center gap-4 text-sm">
            <label className="inline-flex items-center gap-2 text-slate-300">
              <input
                type="radio"
                name="portMode"
                checked={portMode === "auto"}
                onChange={() => setPortMode("auto")}
                className="accent-emerald-500"
              />
              Auto ({meta?.next_available_port ?? "next free"})
            </label>
            <label className="inline-flex items-center gap-2 text-slate-300">
              <input
                type="radio"
                name="portMode"
                checked={portMode === "manual"}
                onChange={() => setPortMode("manual")}
                className="accent-emerald-500"
              />
              Manual
            </label>
            {portMode === "manual" && (
              <input
                aria-label="Manual host port"
                type="number"
                min={1024}
                max={65535}
                value={manualPort}
                onChange={(e) => setManualPort(e.target.value)}
                className="w-28 rounded-lg border border-slate-700 bg-slate-950 px-2.5 py-1.5 text-sm text-white focus:border-emerald-500 focus:outline-none"
              />
            )}
          </div>
          {meta && (
            <p className="mt-1 text-xs text-slate-400">
              Auto range: {meta.port_range} · Bind: {meta.mc_bind_address}
            </p>
          )}
        </div>

        <details className="rounded-lg border border-slate-800 bg-slate-950/60 p-3">
          <summary className="cursor-pointer text-xs font-medium text-slate-300">
            Advanced: Java Runtime
          </summary>
          <div className="mt-2.5">
            <label htmlFor="create-image" className="block text-xs text-slate-400">
              Java version (uses official itzg/minecraft-server runtime)
            </label>
            <select
              id="create-image"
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

        <label className="flex items-center gap-2.5 text-sm text-slate-300">
          <input
            type="checkbox"
            checked={autoStart}
            onChange={(e) => setAutoStart(e.target.checked)}
            className="h-4 w-4 rounded accent-emerald-500"
          />
          Start server immediately after creation
        </label>

        <div className="rounded-xl border border-amber-500/30 bg-amber-500/10 p-3.5">
          <label className="flex items-start gap-2.5 text-sm text-amber-100">
            <input
              type="checkbox"
              required
              checked={acceptEula}
              onChange={(e) => setAcceptEula(e.target.checked)}
              className="mt-0.5 h-4 w-4 rounded accent-emerald-500"
            />
            <span>
              I agree to the{" "}
              <a
                href="https://aka.ms/MinecraftEULA"
                target="_blank"
                rel="noopener noreferrer"
                className="font-semibold text-amber-300 underline hover:text-amber-200"
              >
                Minecraft End User License Agreement (EULA)
              </a>
              .
            </span>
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
            disabled={submitting}
            className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
          >
            {submitting ? "Creating..." : "Create Server"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
