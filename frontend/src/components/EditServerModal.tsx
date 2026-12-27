import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import { getModpackDetail } from "../api/modpacks";
import { updateServer } from "../api/servers";
import type { ModpackDetailResponse } from "../types/modpack";
import type { HostMemorySummary, JvmFlagsPreset, Server, ServerType } from "../types/server";
import { formatBytes, formatServerType } from "../utils/format";
import { isJvmPresetCompatibleWithImage } from "../utils/jvmPresets";
import { getAllowedTargetTypes, isBaseVersionUpgradeAllowed } from "../utils/versions";
import { HelpLink } from "./HelpLink";
import { RamOvercommitNotice } from "./RamOvercommitNotice";
import { ServerAdvancedSettings } from "./ServerAdvancedSettings";
import { ServerJvmFlagsSelect } from "./ServerJvmFlagsSelect";
import { ServerMemoryInput } from "./ServerMemoryInput";
import { VersionCombobox } from "./VersionCombobox";

interface EditServerModalProps {
  open: boolean;
  server: Server;
  hostMemory?: HostMemorySummary | null;
  hostCpuCores?: number;
  hostArch?: string;
  diskFreeBytes?: number | null;
  onOpenBackups?: () => void;
  onClose: () => void;
  onUpdated: (server: Server) => void;
}

const EDIT_FALLBACK_TYPES: ServerType[] = ["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"];

export function EditServerModal({
  open,
  server,
  hostMemory,
  hostCpuCores,
  hostArch,
  diskFreeBytes,
  onOpenBackups,
  onClose,
  onUpdated,
}: EditServerModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [name, setName] = useState(server.name);
  const [mcType, setMcType] = useState<ServerType>(server.mc_type as ServerType);
  const [mcVersion, setMcVersion] = useState(server.mc_version);
  const [memoryMb, setMemoryMb] = useState(server.memory_mb);
  const [jvmFlagsPreset, setJvmFlagsPreset] = useState<JvmFlagsPreset>(server.jvm_flags_preset);
  const [hostPort, setHostPort] = useState(server.host_port);
  const [image, setImage] = useState(server.image);
  const [mcLogRetentionDays, setMcLogRetentionDays] = useState(server.mc_log_retention_days);
  const [modpackVersionId, setModpackVersionId] = useState(server.modpack_version_id ?? "");
  const [modpackDetail, setModpackDetail] = useState<ModpackDetailResponse | null>(null);
  const [loadingModpack, setLoadingModpack] = useState(false);
  const [confirmUpgrade, setConfirmUpgrade] = useState(false);
  const [skipPreUpgradeBackup, setSkipPreUpgradeBackup] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  const isModpack = Boolean(server.modpack_platform && server.modpack_project_id);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      setName(server.name);
      setMcType(server.mc_type as ServerType);
      setMcVersion(server.mc_version);
      setMemoryMb(server.memory_mb);
      setJvmFlagsPreset(server.jvm_flags_preset);
      setHostPort(server.host_port);
      setImage(server.image);
      setMcLogRetentionDays(server.mc_log_retention_days);
      setModpackVersionId(server.modpack_version_id ?? "");
      setModpackDetail(null);
      setConfirmUpgrade(false);
      setSkipPreUpgradeBackup(false);
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, server]);

  useEffect(() => {
    if (!open || !server.modpack_platform || !server.modpack_project_id) {
      return;
    }
    let cancelled = false;
    setLoadingModpack(true);
    void getModpackDetail(server.modpack_platform, server.modpack_project_id)
      .then((detail) => {
        if (!cancelled) {
          setModpackDetail(detail);
        }
      })
      .catch(() => {
        // Non-fatal offline fallback: keep current modpack version selectable.
      })
      .finally(() => {
        if (!cancelled) {
          setLoadingModpack(false);
        }
      });
    return () => {
      cancelled = true;
    };
  }, [open, server.modpack_platform, server.modpack_project_id]);

  const isTypeOrVersionUpgrade = isModpack
    ? modpackVersionId !== (server.modpack_version_id ?? "")
    : mcType !== server.mc_type || mcVersion.trim() !== server.mc_version;

  const allowedTargetTypes = isModpack ? [] : getAllowedTargetTypes(server.mc_type);
  const isTypeLocked = !isModpack && allowedTargetTypes.length <= 1;
  const effectiveMinVersion =
    server.mc_version.toUpperCase() === "LATEST" ? server.detected_mc_version : server.mc_version;

  const currentModpackIndex = modpackDetail?.versions.findIndex(
    (v) => v.version_id === server.modpack_version_id,
  ) ?? -1;

  const requiresRecreate = isModpack
    ? modpackVersionId !== (server.modpack_version_id ?? "") ||
      memoryMb !== server.memory_mb ||
      jvmFlagsPreset !== server.jvm_flags_preset ||
      hostPort !== server.host_port ||
      image.trim() !== server.image
    : mcType !== server.mc_type ||
      mcVersion.trim() !== server.mc_version ||
      memoryMb !== server.memory_mb ||
      jvmFlagsPreset !== server.jvm_flags_preset ||
      hostPort !== server.host_port ||
      image.trim() !== server.image;

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors: Record<string, string> = {};
    if (!name.trim()) {
      errors.name = "Please enter a server name.";
    }
    if (!isModpack && mcVersion.trim() !== server.mc_version) {
      if (!isBaseVersionUpgradeAllowed(server.mc_version, server.detected_mc_version, mcVersion)) {
        errors.mcVersion =
          server.mc_version.toUpperCase() === "LATEST" && !server.detected_mc_version
            ? "Pinning from Latest requires a detected Minecraft version (start the server once or keep Latest)."
            : "Downgrading to an older Minecraft version is blocked. Use a backup rollback instead.";
      }
    }
    if (isTypeOrVersionUpgrade && !confirmUpgrade) {
      errors.confirmUpgrade = "Please confirm the pre-upgrade safety backup and upgrade.";
    }
    const jvmCompat = isJvmPresetCompatibleWithImage(jvmFlagsPreset, image.trim());
    if (!jvmCompat.compatible && jvmCompat.reason) {
      errors.jvmFlagsPreset = jvmCompat.reason;
    }
    if (!Number.isFinite(memoryMb) || memoryMb < 512 || memoryMb > 65536) {
      errors.memoryMb = "Memory must be between 512 MB and 65536 MB.";
    }
    if (!Number.isFinite(hostPort) || hostPort < 1024 || hostPort > 65535) {
      errors.hostPort = "Port must be between 1024 and 65535.";
    }
    if (
      !Number.isFinite(mcLogRetentionDays) ||
      mcLogRetentionDays < 0 ||
      mcLogRetentionDays > 3650
    ) {
      errors.mcLogRetentionDays = "Must be between 0 and 3650 days.";
    }
    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      const selectedModpackVer = modpackDetail?.versions.find(
        (v) => v.version_id === modpackVersionId,
      );
      const updated = await updateServer(
        server.id,
        isModpack
          ? {
              name: name.trim(),
              modpack_version_id: modpackVersionId || null,
              modpack_version_name: modpackVersionId
                ? (selectedModpackVer?.version_name ?? server.modpack_version_name)
                : null,
              memory_mb: memoryMb,
              use_aikar_flags: jvmFlagsPreset === "aikar",
              jvm_flags_preset: jvmFlagsPreset,
              mc_log_retention_days: mcLogRetentionDays,
              host_port: hostPort,
              image: image.trim(),
              confirm_upgrade: isTypeOrVersionUpgrade ? confirmUpgrade : false,
              skip_pre_upgrade_backup:
                isTypeOrVersionUpgrade && server.pre_upgrade_backup_failed
                  ? skipPreUpgradeBackup
                  : false,
            }
          : {
              name: name.trim(),
              mc_type: mcType,
              mc_version: mcVersion.trim(),
              memory_mb: memoryMb,
              use_aikar_flags: jvmFlagsPreset === "aikar",
              jvm_flags_preset: jvmFlagsPreset,
              mc_log_retention_days: mcLogRetentionDays,
              host_port: hostPort,
              image: image.trim(),
              confirm_upgrade: isTypeOrVersionUpgrade ? confirmUpgrade : false,
              skip_pre_upgrade_backup:
                isTypeOrVersionUpgrade && server.pre_upgrade_backup_failed
                  ? skipPreUpgradeBackup
                  : false,
            },
      );
      onUpdated(updated);
      onClose();
    } catch (err) {
      if (err instanceof ApiError) {
        setError(err.message);
      } else {
        setError("Failed to update server.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-vp-border bg-vp-surface p-4 text-vp-text shadow-2xl sm:w-[90vw] sm:max-w-5xl sm:p-6"
    >
      <div className="flex items-center justify-between gap-4 border-b border-vp-border pb-4">
        <div className="flex items-center gap-2">
          <h1 id={titleId} className="text-lg font-semibold text-vp-text">
            Edit Server
          </h1>
          <HelpLink
            to="/docs/modpacks-and-upgrades#safe-upgrades"
            label="Safe Upgrades"
            newTab
          />
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg px-2.5 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          Close
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="mt-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      <form noValidate onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
        <div>
          <label htmlFor="edit-name" className="block text-sm font-medium text-vp-text-secondary">
            Server Name
          </label>
          <input
            id="edit-name"
            type="text"
            maxLength={100}
            autoFocus
            value={name}
            onChange={(e) => {
              setName(e.target.value);
              setFieldErrors((prev) => ({ ...prev, name: "" }));
            }}
            aria-invalid={Boolean(fieldErrors.name)}
            className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
              fieldErrors.name
                ? "border-rose-500 focus:border-rose-500"
                : "border-vp-border-strong focus:border-vp-accent"
            }`}
          />
          {fieldErrors.name && (
            <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{fieldErrors.name}</p>
          )}
        </div>

        {isModpack ? (
          <div className="space-y-2 rounded-xl border border-vp-border bg-vp-surface-muted p-3.5">
            <div className="flex items-center justify-between text-xs text-vp-muted">
              <span>
                Modpack: <strong className="text-vp-text-secondary">{server.modpack_name}</strong> (
                {formatServerType(server.mc_type)})
              </span>
              {loadingModpack && <span>Loading versions...</span>}
            </div>
            <div>
              <label
                htmlFor="edit-modpack-version"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                Modpack Version
              </label>
              <select
                id="edit-modpack-version"
                value={modpackVersionId}
                onChange={(e) => setModpackVersionId(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
              >
                <option value="">
                  {modpackDetail?.latest_version
                    ? `Latest (${modpackDetail.latest_version.version_name})`
                    : "Latest"}
                </option>
                {server.modpack_version_id &&
                  !modpackDetail?.versions.some(
                    (v) => v.version_id === server.modpack_version_id,
                  ) && (
                    <option value={server.modpack_version_id}>
                      {server.modpack_version_name ?? server.modpack_version_id} (current)
                    </option>
                  )}
                {(modpackDetail?.versions ?? []).map((ver, idx) => {
                  const isOlder =
                    (!server.modpack_version_id && idx > 0) ||
                    (currentModpackIndex >= 0 && idx > currentModpackIndex);
                  return (
                    <option key={ver.version_id} value={ver.version_id} disabled={isOlder}>
                      {ver.version_name}
                      {ver.mc_versions[0] ? ` · MC ${ver.mc_versions[0]}` : ""}
                      {ver.release_type !== "release" ? ` (${ver.release_type})` : ""}
                      {isOlder ? " (older — use Backup Rollback)" : ""}
                    </option>
                  );
                })}
              </select>
            </div>
          </div>
        ) : (
          <div className="grid gap-4 sm:grid-cols-2">
            <div>
              <label htmlFor="edit-type" className="block text-sm font-medium text-vp-text-secondary">
                Server Type
              </label>
              <select
                id="edit-type"
                disabled={isTypeLocked}
                value={mcType}
                onChange={(e) => {
                  setMcType(e.target.value as ServerType);
                  setConfirmUpgrade(false);
                  setSkipPreUpgradeBackup(false);
                  setFieldErrors((prev) => ({ ...prev, confirmUpgrade: "" }));
                }}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none disabled:cursor-not-allowed disabled:opacity-60"
              >
                {(allowedTargetTypes.length > 0 ? allowedTargetTypes : EDIT_FALLBACK_TYPES).map(
                  (typeOption) => (
                    <option key={typeOption} value={typeOption}>
                      {formatServerType(typeOption)}
                    </option>
                  ),
                )}
              </select>
              {isTypeLocked && (
                <p className="mt-1 text-xs text-vp-muted">
                  Mod loader type cannot be changed on an existing server.
                </p>
              )}
            </div>

            <div>
              <label htmlFor="edit-version" className="block text-sm font-medium text-vp-text-secondary">
                Minecraft Version
              </label>
              <VersionCombobox
                id="edit-version"
                mcType={mcType}
                value={mcVersion}
                minVersion={effectiveMinVersion}
                onChange={(nextVal) => {
                  setMcVersion(nextVal);
                  setConfirmUpgrade(false);
                  setFieldErrors((prev) => ({ ...prev, mcVersion: "", confirmUpgrade: "" }));
                }}
              />
              {fieldErrors.mcVersion && (
                <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                  {fieldErrors.mcVersion}
                </p>
              )}
            </div>
          </div>
        )}

        <ServerMemoryInput
          idPrefix="edit"
          valueMb={memoryMb}
          onChangeMb={setMemoryMb}
          hostMemory={hostMemory}
          minPresetMb={isModpack ? 2048 : 1024}
          error={fieldErrors.memoryMb}
          onClearError={() => setFieldErrors((prev) => ({ ...prev, memoryMb: "" }))}
        />

        <ServerJvmFlagsSelect
          idPrefix="edit"
          value={jvmFlagsPreset}
          onChange={setJvmFlagsPreset}
          memoryMb={memoryMb}
          image={image}
          mcType={mcType}
          hostCpuCores={hostCpuCores}
          hostArch={hostArch}
        />

        <RamOvercommitNotice
          hostMemory={hostMemory}
          additionalMemoryMb={
            server.runtime_state === "running" || server.runtime_state === "starting"
              ? memoryMb - server.memory_mb
              : 0
          }
        />

        <div className="max-w-xs">
          <label htmlFor="edit-port" className="block text-sm font-medium text-vp-text-secondary">
            Host Port
          </label>
          <input
            id="edit-port"
            type="number"
            min={1024}
            max={65535}
            value={hostPort}
            onChange={(e) => {
              setHostPort(Number.parseInt(e.target.value, 10) || 0);
              setFieldErrors((prev) => ({ ...prev, hostPort: "" }));
            }}
            className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
              fieldErrors.hostPort
                ? "border-rose-500 focus:border-rose-500"
                : "border-vp-border-strong focus:border-vp-accent"
            }`}
          />
          {fieldErrors.hostPort && (
            <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{fieldErrors.hostPort}</p>
          )}
        </div>

        <ServerAdvancedSettings
          idPrefix="edit"
          image={image}
          onImageChange={setImage}
          retentionDays={mcLogRetentionDays}
          onRetentionDaysChange={setMcLogRetentionDays}
          retentionError={fieldErrors.mcLogRetentionDays}
          onClearRetentionError={() =>
            setFieldErrors((prev) => ({ ...prev, mcLogRetentionDays: "" }))
          }
        />

        {isTypeOrVersionUpgrade ? (
          <div
            className={`rounded-xl border p-3.5 text-xs ${
              fieldErrors.confirmUpgrade
                ? "border-rose-500 bg-rose-500/10 text-rose-900 dark:text-rose-100"
                : "border-amber-500/40 bg-amber-500/10 text-amber-900 dark:text-amber-100"
            }`}
          >
            <p className="font-semibold">Upgrade &amp; Safety Backup</p>
            <p className="mt-1">
              VoxelPod will stop the server if running, create an automatic{" "}
              <span className="font-semibold">Pre-Upgrade</span> safety backup, and recreate the
              container for{" "}
              <span className="font-semibold">
                {isModpack
                  ? `modpack version ${modpackDetail?.versions.find((v) => v.version_id === modpackVersionId)?.version_name ?? "Latest"}`
                  : `${formatServerType(mcType)} ${mcVersion}`}
              </span>
              . You can revert both files and server type/version anytime via Backup Rollback.
            </p>
            {!isModpack && server.mc_type === "VANILLA" && mcType === "PAPER" && (
              <p className="mt-1.5">
                Paper automatically migrates Nether (<span className="font-mono">DIM-1</span>) and
                End (<span className="font-mono">DIM1</span>) into{" "}
                <span className="font-mono">world_nether</span> /{" "}
                <span className="font-mono">world_the_end</span> on first start.
              </p>
            )}
            {!isModpack && server.mc_type === "PAPER" && mcType === "VANILLA" && (
              <p className="mt-1.5">
                VoxelPod will merge <span className="font-mono">world_nether</span> and{" "}
                <span className="font-mono">world_the_end</span> back into{" "}
                <span className="font-mono">world/DIM-1</span> and{" "}
                <span className="font-mono">world/DIM1</span> losslessly. Existing files in{" "}
                <span className="font-mono">plugins/</span> are kept on disk but ignored by Vanilla.
              </p>
            )}
            {!isModpack &&
              server.mc_type === "VANILLA" &&
              (mcType === "FABRIC" || mcType === "NEOFORGE" || mcType === "FORGE") && (
                <p className="mt-1.5">
                  Switching from Vanilla to a mod loader can only be reversed via Backup Rollback.
                </p>
              )}
            <label className="mt-2.5 flex cursor-pointer items-start gap-2 font-medium">
              <input
                type="checkbox"
                checked={confirmUpgrade}
                onChange={(e) => {
                  setConfirmUpgrade(e.target.checked);
                  setFieldErrors((prev) => ({ ...prev, confirmUpgrade: "" }));
                }}
                className="mt-0.5 h-4 w-4 shrink-0 rounded accent-vp-accent"
              />
              <span>
                {skipPreUpgradeBackup
                  ? "I understand and confirm this upgrade without a pre-upgrade backup."
                  : "I understand and want VoxelPod to create a safety backup before upgrading."}
              </span>
            </label>
            {fieldErrors.confirmUpgrade && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.confirmUpgrade}
              </p>
            )}

            {server.pre_upgrade_backup_failed && (
              <div className="mt-3 rounded-lg border border-rose-500/45 bg-rose-500/10 p-3 text-xs text-rose-900 dark:text-rose-100">
                <p className="font-semibold">Previous Pre-Upgrade Backup Failed</p>
                {server.last_error && <p className="mt-1">{server.last_error}</p>}
                {typeof diskFreeBytes === "number" && (
                  <p className="mt-1">
                    Available free space on data volume:{" "}
                    <span className="font-mono font-semibold">{formatBytes(diskFreeBytes)}</span>
                  </p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span>
                    Free up disk space (e.g. remove old backups) and retry safely, or skip the
                    backup at your own risk.
                  </span>
                  {onOpenBackups && (
                    <button
                      type="button"
                      onClick={() => {
                        onClose();
                        onOpenBackups();
                      }}
                      className="rounded-md border border-rose-500/40 bg-vp-surface px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-500/15 dark:text-rose-200"
                    >
                      Manage Backups
                    </button>
                  )}
                </div>
                <label className="mt-2.5 flex cursor-pointer items-start gap-2 font-semibold text-rose-800 dark:text-rose-200">
                  <input
                    type="checkbox"
                    checked={skipPreUpgradeBackup}
                    onChange={(e) => setSkipPreUpgradeBackup(e.target.checked)}
                    className="mt-0.5 h-4 w-4 shrink-0 rounded accent-rose-600"
                  />
                  <span>
                    Skip pre-upgrade safety backup and upgrade without a backup (I accept the risk
                    of permanent world/data loss)
                  </span>
                </label>
              </div>
            )}
          </div>
        ) : (
          <div
            className={`rounded-lg border p-3 text-xs ${
              requiresRecreate
                ? "border-amber-500/35 bg-amber-500/10 text-amber-800 dark:text-amber-200"
                : "border-vp-border bg-vp-surface-muted text-vp-muted"
            }`}
          >
            {requiresRecreate
              ? "Runtime configuration changed: VoxelPod will recreate the container while keeping all world data on disk. Running servers will briefly restart."
              : "Only display name and/or archived log cleanup changed: updates immediately without restarting the container."}
          </div>
        )}

        <div className="flex justify-end gap-2.5 border-t border-vp-border pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-elevated px-4 py-2 text-sm font-medium text-vp-text hover:bg-vp-surface-muted"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 ${
              isTypeOrVersionUpgrade && server.pre_upgrade_backup_failed && skipPreUpgradeBackup
                ? "bg-rose-600 hover:bg-rose-500"
                : "bg-vp-accent hover:bg-vp-accent-hover"
            }`}
          >
            {submitting
              ? "Saving..."
              : isTypeOrVersionUpgrade && server.pre_upgrade_backup_failed && skipPreUpgradeBackup
                ? "Upgrade Without Backup"
                : requiresRecreate
                  ? "Save & Recreate Container"
                  : "Save Changes"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
