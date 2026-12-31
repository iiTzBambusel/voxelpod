import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { getModpackDetail } from "../api/modpacks";
import { updateServer } from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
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
  const { locale, t } = useI18n();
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
      errors.name = t("server.create_modal.err_name_required");
    }
    if (!isModpack && mcVersion.trim() !== server.mc_version) {
      if (!isBaseVersionUpgradeAllowed(server.mc_version, server.detected_mc_version, mcVersion)) {
        errors.mcVersion =
          server.mc_version.toUpperCase() === "LATEST" && !server.detected_mc_version
            ? t("server.edit_modal.err_pin_latest")
            : t("server.edit_modal.err_downgrade_blocked");
      }
    }
    if (isTypeOrVersionUpgrade && !confirmUpgrade) {
      errors.confirmUpgrade = t("server.edit_modal.err_confirm_upgrade");
    }
    const jvmCompat = isJvmPresetCompatibleWithImage(jvmFlagsPreset, image.trim(), t);
    if (!jvmCompat.compatible && jvmCompat.reason) {
      errors.jvmFlagsPreset = jvmCompat.reason;
    }
    if (!Number.isFinite(memoryMb) || memoryMb < 512 || memoryMb > 65536) {
      errors.memoryMb = t("server.create_modal.err_memory_range");
    }
    if (!Number.isFinite(hostPort) || hostPort < 1024 || hostPort > 65535) {
      errors.hostPort = t("server.edit_modal.err_port_range");
    }
    if (
      !Number.isFinite(mcLogRetentionDays) ||
      mcLogRetentionDays < 0 ||
      mcLogRetentionDays > 3650
    ) {
      errors.mcLogRetentionDays = t("server.create_modal.err_retention_range");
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
      setError(translateApiError(err, t, "server.edit_modal.err_update_failed"));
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
            {t("server.edit_modal.title")}
          </h1>
          <HelpLink
            to="/docs/modpacks-and-upgrades#safe-upgrades"
            label={t("server.edit_modal.help_label")}
            newTab
          />
        </div>
        <button
          type="button"
          onClick={onClose}
          className="rounded-lg px-2.5 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          {t("common.actions.close")}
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

      <form noValidate autoComplete="off" onSubmit={(e) => void handleSubmit(e)} className="mt-5 space-y-4">
        <div>
          <label htmlFor="edit-name" className="block text-sm font-medium text-vp-text-secondary">
            {t("server.create_modal.name_label")}
          </label>
          <input
            id="edit-name"
            type="text"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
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
                {renderRichText(
                  t("server.edit_modal.modpack_summary", {
                    name: server.modpack_name ?? "",
                    type: formatServerType(server.mc_type),
                  }),
                  {
                    bold: (content) => (
                      <strong className="text-vp-text-secondary">{content}</strong>
                    ),
                  },
                )}
              </span>
              {loadingModpack && <span>{t("server.edit_modal.loading_versions")}</span>}
            </div>
            <div>
              <label
                htmlFor="edit-modpack-version"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {t("server.edit_modal.modpack_version_label")}
              </label>
              <select
                id="edit-modpack-version"
                value={modpackVersionId}
                onChange={(e) => setModpackVersionId(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
              >
                <option value="">
                  {modpackDetail?.latest_version
                    ? t("server.edit_modal.modpack_latest_with_ver", {
                        version: modpackDetail.latest_version.version_name,
                      })
                    : t("common.format.latest")}
                </option>
                {server.modpack_version_id &&
                  !modpackDetail?.versions.some(
                    (v) => v.version_id === server.modpack_version_id,
                  ) && (
                    <option value={server.modpack_version_id}>
                      {server.modpack_version_name ?? server.modpack_version_id}
                      {t("server.edit_modal.modpack_current_suffix")}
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
                      {isOlder ? t("server.edit_modal.modpack_older_suffix") : ""}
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
                {t("server.create_modal.type_label")}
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
                  {t("server.edit_modal.type_locked_hint")}
                </p>
              )}
            </div>

            <div>
              <label htmlFor="edit-version" className="block text-sm font-medium text-vp-text-secondary">
                {t("server.create_modal.version_label")}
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
            {t("server.edit_modal.port_label")}
          </label>
          <input
            id="edit-port"
            type="number"
            autoComplete="off"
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
            <p className="font-semibold">{t("server.edit_modal.upgrade_title")}</p>
            <p className="mt-1">
              {renderRichText(
                t("server.edit_modal.upgrade_body", {
                  target: isModpack
                    ? t("server.edit_modal.upgrade_target_modpack", {
                        version:
                          modpackDetail?.versions.find((v) => v.version_id === modpackVersionId)
                            ?.version_name ?? t("common.format.latest"),
                      })
                    : `${formatServerType(mcType)} ${mcVersion}`,
                }),
                {
                  bold: (content) => <span className="font-semibold">{content}</span>,
                },
              )}
            </p>
            {!isModpack && server.mc_type === "VANILLA" && mcType === "PAPER" && (
              <p className="mt-1.5">
                {renderRichText(t("server.edit_modal.upgrade_vanilla_to_paper"), {
                  code: (content) => <span className="font-mono">{content}</span>,
                })}
              </p>
            )}
            {!isModpack && server.mc_type === "PAPER" && mcType === "VANILLA" && (
              <p className="mt-1.5">
                {renderRichText(t("server.edit_modal.upgrade_paper_to_vanilla"), {
                  code: (content) => <span className="font-mono">{content}</span>,
                })}
              </p>
            )}
            {!isModpack &&
              server.mc_type === "VANILLA" &&
              (mcType === "FABRIC" || mcType === "NEOFORGE" || mcType === "FORGE") && (
                <p className="mt-1.5">{t("server.edit_modal.upgrade_vanilla_to_modloader")}</p>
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
                  ? t("server.edit_modal.confirm_upgrade_skip")
                  : t("server.edit_modal.confirm_upgrade_backup")}
              </span>
            </label>
            {fieldErrors.confirmUpgrade && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                {fieldErrors.confirmUpgrade}
              </p>
            )}

            {server.pre_upgrade_backup_failed && (
              <div className="mt-3 rounded-lg border border-rose-500/45 bg-rose-500/10 p-3 text-xs text-rose-900 dark:text-rose-100">
                <p className="font-semibold">{t("server.edit_modal.prev_backup_failed_title")}</p>
                {server.last_error && <p className="mt-1">{server.last_error}</p>}
                {typeof diskFreeBytes === "number" && (
                  <p className="mt-1">
                    {renderRichText(
                      t("server.edit_modal.disk_free", {
                        free: formatBytes(diskFreeBytes, locale),
                      }),
                      {
                        highlight: (content) => (
                          <span className="font-mono font-semibold">{content}</span>
                        ),
                      },
                    )}
                  </p>
                )}
                <div className="mt-2 flex flex-wrap items-center gap-2">
                  <span>{t("server.edit_modal.free_space_hint")}</span>
                  {onOpenBackups && (
                    <button
                      type="button"
                      onClick={() => {
                        onClose();
                        onOpenBackups();
                      }}
                      className="rounded-md border border-rose-500/40 bg-vp-surface px-2.5 py-1 font-medium text-rose-700 hover:bg-rose-500/15 dark:text-rose-200"
                    >
                      {t("server.edit_modal.manage_backups")}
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
                  <span>{t("server.edit_modal.skip_backup_checkbox")}</span>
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
              ? t("server.edit_modal.notice_recreate")
              : t("server.edit_modal.notice_immediate")}
          </div>
        )}

        <div className="flex justify-end gap-2.5 border-t border-vp-border pt-4">
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-elevated px-4 py-2 text-sm font-medium text-vp-text hover:bg-vp-surface-muted"
          >
            {t("common.actions.cancel")}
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
              ? t("server.config.saving")
              : isTypeOrVersionUpgrade && server.pre_upgrade_backup_failed && skipPreUpgradeBackup
                ? t("server.edit_modal.submit_upgrade_no_backup")
                : requiresRecreate
                  ? t("server.edit_modal.submit_save_recreate")
                  : t("server.config.save_changes")}
          </button>
        </div>
      </form>
    </dialog>
  );
}
