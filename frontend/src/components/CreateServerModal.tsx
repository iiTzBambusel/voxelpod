import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { createServer } from "../api/servers";
import type { InitialGameSettings, Server, ServerMetaResponse, ServerType } from "../types/server";
import { formatServerType, JAVA_IMAGE_OPTIONS } from "../utils/format";
import {
  DEFAULT_GAME_SETTINGS,
  validateGameSettings,
} from "../utils/gameSettings";
import { GameSettingsFields } from "./GameSettingsFields";
import { ModpackCreateFlow } from "./ModpackCreateFlow";
import { RamOvercommitNotice } from "./RamOvercommitNotice";
import { VersionCombobox } from "./VersionCombobox";

interface CreateServerModalProps {
  open: boolean;
  meta: ServerMetaResponse | null;
  onClose: () => void;
  onOpenSettings: () => void;
  onCreated: (server: Server) => void;
}

const RAM_PRESETS = [1024, 2048, 4096, 8192];
const FALLBACK_TYPES: ServerType[] = ["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"];

export function CreateServerModal({
  open,
  meta,
  onClose,
  onOpenSettings,
  onCreated,
}: CreateServerModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [modeTab, setModeTab] = useState<"base" | "modpacks">("base");
  const [step, setStep] = useState<1 | 2>(1);
  const [name, setName] = useState("");
  const [mcType, setMcType] = useState<ServerType>("VANILLA");
  const [mcVersion, setMcVersion] = useState("LATEST");
  const [memoryMb, setMemoryMb] = useState(2048);
  const [useAikarFlags, setUseAikarFlags] = useState(false);
  const [portMode, setPortMode] = useState<"auto" | "manual">("auto");
  const [manualPort, setManualPort] = useState("25565");
  const [image, setImage] = useState("itzg/minecraft-server:latest");
  const [autoStart, setAutoStart] = useState(false);
  const [acceptEula, setAcceptEula] = useState(false);
  const [gameSettings, setGameSettings] = useState<InitialGameSettings>({
    ...DEFAULT_GAME_SETTINGS,
  });
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setModeTab("base");
      setStep(1);
      setName("");
      setMcType("VANILLA");
      setMcVersion("LATEST");
      setMemoryMb(2048);
      setUseAikarFlags(false);
      setPortMode("auto");
      setManualPort(String(meta?.next_available_port ?? 25565));
      setImage(meta?.default_image ?? "itzg/minecraft-server:latest");
      setAutoStart(false);
      setAcceptEula(false);
      setGameSettings({ ...DEFAULT_GAME_SETTINGS });
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, meta]);

  function validateStep1(): { errors: Record<string, string>; parsedPort: number | null } {
    const errors: Record<string, string> = {};
    if (!name.trim()) {
      errors.name = "Please enter a server name.";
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
    return { errors, parsedPort };
  }

  function handleNextStep() {
    const { errors } = validateStep1();
    setFieldErrors(errors);
    if (Object.keys(errors).length === 0) {
      setStep(2);
    }
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();

    const { errors, parsedPort } = validateStep1();
    if (step === 2) {
      Object.assign(errors, validateGameSettings(gameSettings));
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const server = await createServer({
        name: name.trim(),
        mc_type: mcType,
        mc_version: mcVersion.trim() || "LATEST",
        memory_mb: memoryMb,
        use_aikar_flags: useAikarFlags,
        host_port: parsedPort,
        image: image.trim() || "itzg/minecraft-server:latest",
        accept_eula: true,
        auto_start: autoStart,
        game_settings: step === 2 ? gameSettings : undefined,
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
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-hidden rounded-2xl border border-vp-border bg-vp-surface text-vp-text shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-5xl"
    >
      <div className="shrink-0 px-4 pt-4 sm:px-6 sm:pt-6">
        <div className="flex items-center justify-between gap-4 border-b border-vp-border pb-4">
          <h1 id={titleId} className="text-lg font-semibold text-vp-text">
            Create Minecraft Server
          </h1>
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg px-2.5 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
          >
            Close
          </button>
        </div>

        <div
          role="tablist"
          aria-label="Server creation mode"
          className="mt-4 inline-flex w-full rounded-xl border border-vp-border bg-vp-surface-muted p-1 sm:w-auto"
        >
          <button
            type="button"
            role="tab"
            aria-selected={modeTab === "base"}
            onClick={() => setModeTab("base")}
            className={`flex-1 rounded-lg px-4 py-1.5 text-sm font-medium transition sm:flex-initial ${
              modeTab === "base"
                ? "bg-vp-accent text-white shadow"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            Base Server
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={modeTab === "modpacks"}
            onClick={() => setModeTab("modpacks")}
            className={`flex-1 rounded-lg px-4 py-1.5 text-sm font-medium transition sm:flex-initial ${
              modeTab === "modpacks"
                ? "bg-vp-accent text-white shadow"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            Modpacks
          </button>
        </div>
      </div>

      {modeTab === "modpacks" ? (
        <div className="flex min-h-0 flex-1 flex-col overflow-hidden px-4 pb-4 sm:px-6 sm:pb-6">
          <ModpackCreateFlow
            meta={meta}
            onClose={onClose}
            onOpenSettings={onOpenSettings}
            onCreated={onCreated}
          />
        </div>
      ) : (
        <div className="min-h-0 flex-1 overflow-y-auto px-4 pb-4 sm:px-6 sm:pb-6">
          {error && (
            <div
              role="alert"
              className="mt-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
            >
              {error}
            </div>
          )}

          <form noValidate onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
            {step === 2 ? (
              <GameSettingsFields
                value={gameSettings}
                onChange={setGameSettings}
                fieldErrors={fieldErrors}
                onClearError={(field) => setFieldErrors((prev) => ({ ...prev, [field]: "" }))}
                idPrefix="create-gs"
              />
            ) : (
              <>
            <div>
              <label htmlFor="create-name" className="block text-sm font-medium text-vp-text-secondary">
                Server Name
              </label>
              <input
                id="create-name"
                type="text"
                maxLength={100}
                autoFocus
                placeholder="e.g. Survival SMP"
                value={name}
                onChange={(e) => {
                  setName(e.target.value);
                  setFieldErrors((prev) => ({ ...prev, name: "" }));
                }}
                aria-invalid={Boolean(fieldErrors.name)}
                className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:outline-none focus:ring-1 ${
                  fieldErrors.name
                    ? "border-rose-500 focus:border-rose-500 focus:ring-rose-500"
                    : "border-vp-border-strong focus:border-vp-accent focus:ring-vp-accent"
                }`}
              />
              {fieldErrors.name && (
                <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{fieldErrors.name}</p>
              )}
            </div>

            <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
              <div>
                <label htmlFor="create-type" className="block text-sm font-medium text-vp-text-secondary">
                  Server Type
                </label>
                <select
                  id="create-type"
                  value={mcType}
                  onChange={(e) => setMcType(e.target.value as ServerType)}
                  className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
                >
                  {supportedTypes.map((typeOption) => (
                    <option key={typeOption} value={typeOption}>
                      {formatServerType(typeOption)}
                    </option>
                  ))}
                </select>
              </div>

              <div>
                <label
                  htmlFor="create-version"
                  className="block text-sm font-medium text-vp-text-secondary"
                >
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
              <span className="block text-sm font-medium text-vp-text-secondary">Memory (RAM)</span>
              <div className="mt-1.5 flex flex-wrap items-center gap-2">
                {RAM_PRESETS.map((preset) => (
                  <button
                    key={preset}
                    type="button"
                    onClick={() => {
                      setMemoryMb(preset);
                      setFieldErrors((prev) => ({ ...prev, memoryMb: "" }));
                    }}
                    className={`rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                      memoryMb === preset
                        ? "bg-vp-accent text-white"
                        : "border border-vp-border-strong bg-vp-surface-muted text-vp-text-secondary hover:bg-vp-elevated"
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
                  onChange={(e) => {
                    setMemoryMb(Number.parseInt(e.target.value, 10) || 0);
                    setFieldErrors((prev) => ({ ...prev, memoryMb: "" }));
                  }}
                  className={`w-28 rounded-lg border bg-vp-input px-2.5 py-1.5 text-xs text-vp-text focus:outline-none ${
                    fieldErrors.memoryMb
                      ? "border-rose-500 focus:border-rose-500"
                      : "border-vp-border-strong focus:border-vp-accent"
                  }`}
                />
                <span className="text-xs text-vp-muted">MB</span>
              </div>
              {fieldErrors.memoryMb && (
                <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                  {fieldErrors.memoryMb}
                </p>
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
                    name="portMode"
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
                    name="portMode"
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
              {meta && (
                <p className="mt-1 text-xs text-vp-muted">
                  Auto range: {meta.port_range} · Bind: {meta.mc_bind_address}
                </p>
              )}
            </div>

            <details className="rounded-lg border border-vp-border bg-vp-surface-muted p-3">
              <summary className="cursor-pointer text-xs font-medium text-vp-text-secondary">
                Advanced: Java Runtime
              </summary>
              <div className="mt-2.5">
                <label htmlFor="create-image" className="block text-xs text-vp-muted">
                  Java version (uses official itzg/minecraft-server runtime)
                </label>
                <select
                  id="create-image"
                  value={image}
                  onChange={(e) => setImage(e.target.value)}
                  className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-xs text-vp-text focus:border-vp-accent focus:outline-none"
                >
                  {JAVA_IMAGE_OPTIONS.map((opt) => (
                    <option key={opt.value} value={opt.value}>
                      {opt.label}
                    </option>
                  ))}
                </select>
              </div>
            </details>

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
              {step === 2 ? (
                <>
                  <button
                    type="button"
                    onClick={() => setStep(1)}
                    className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                  >
                    &larr; Back
                  </button>
                  <button
                    type="submit"
                    disabled={submitting}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {submitting ? "Creating..." : "Create Server"}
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
                      onClick={handleNextStep}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      Next: Game Settings &rarr;
                    </button>
                    <button
                      type="submit"
                      disabled={submitting}
                      className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                    >
                      {submitting ? "Creating..." : "Create Server"}
                    </button>
                  </div>
                </>
              )}
            </div>
          </form>
        </div>
      )}
    </dialog>
  );
}
