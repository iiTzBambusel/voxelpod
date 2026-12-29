import { useEffect, useRef, useState } from "react";
import { planServerModInstall, removeServerMod, toggleServerMod, updateServerMod } from "../api/mods";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { InstalledMod, ModPlanResponse, ModUpdateCandidate } from "../types/mods";
import { formatBytes } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";

export type ModActionState =
  | { kind: "remove"; mod: InstalledMod }
  | { kind: "disable"; mod: InstalledMod }
  | { kind: "update"; mod: InstalledMod; candidate: ModUpdateCandidate };

interface ModActionModalProps {
  serverId: string;
  action: ModActionState | null;
  onClose: () => void;
  onCompleted: () => void;
  onOpenFiles: () => void;
}

export function ModActionModal({
  serverId,
  action,
  onClose,
  onCompleted,
  onOpenFiles,
}: ModActionModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<ModPlanResponse | null>(null);
  const [loadingPlan, setLoadingPlan] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (action) {
      setError(null);
      setPlan(null);
      if (!dialog.open) {
        dialog.showModal();
      }
    } else if (dialog.open) {
      dialog.close();
    }
  }, [action]);

  useEffect(() => {
    if (!action || action.kind !== "update" || !action.mod.platform || !action.mod.project_id) {
      return;
    }
    let cancelled = false;
    setLoadingPlan(true);
    void planServerModInstall(serverId, {
      platform: action.mod.platform,
      project_id: action.mod.project_id,
      version_id: action.candidate.latest_version_id,
    })
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(translateApiError(err, t, "mods.errors.plan"));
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
  }, [action, serverId, t]);

  async function handleConfirm() {
    if (!action) return;
    setBusy(true);
    setError(null);
    try {
      if (action.kind === "remove") {
        await removeServerMod(serverId, {
          mod_id: action.mod.kind === "managed" ? action.mod.id : null,
          filename: action.mod.kind === "unmanaged" ? action.mod.disk_filename : null,
          force: action.mod.kind === "managed" && action.mod.dependents.length > 0,
        });
      } else if (action.kind === "disable") {
        await toggleServerMod(serverId, {
          mod_id: action.mod.kind === "managed" ? action.mod.id : null,
          filename: action.mod.kind === "unmanaged" ? action.mod.disk_filename : null,
          enabled: false,
          force: action.mod.kind === "managed" && action.mod.dependents.length > 0,
        });
      } else {
        if (!action.mod.id) return;
        await updateServerMod(serverId, action.mod.id, action.candidate.latest_version_id);
      }
      onCompleted();
      onClose();
    } catch (err) {
      const fallback =
        action.kind === "remove"
          ? "mods.errors.remove"
          : action.kind === "disable"
            ? "mods.errors.toggle"
            : "mods.errors.update";
      setError(translateApiError(err, t, fallback));
    } finally {
      setBusy(false);
    }
  }

  const dependents =
    action && action.mod.kind === "managed"
      ? action.mod.dependents
      : [];
  const hasDependents = dependents.length > 0 && (action?.kind === "remove" || action?.kind === "disable");

  const updateBlocked =
    action?.kind === "update" &&
    (!action.candidate.download_allowed || (plan !== null && !plan.can_install));

  const manualHref =
    action?.kind === "update" && action.candidate.manual_download_url
      ? sanitizeHttpsHref(action.candidate.manual_download_url)
      : null;

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onClose();
      }}
      className="m-auto w-full max-w-[95vw] sm:w-[90vw] sm:max-w-2xl max-h-[90vh] open:flex open:flex-col rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/70"
    >
      {action && (
        <>
          <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
            <h2 className="text-base font-semibold text-vp-text">
              {action.kind === "remove"
                ? t("mods.modal.remove_title", { name: action.mod.name })
                : action.kind === "disable"
                  ? t("mods.modal.disable_title", { name: action.mod.name })
                  : t("mods.modal.update_title", { name: action.mod.name })}
            </h2>
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="rounded-lg p-1 text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
              aria-label={t("common.actions.close")}
            >
              ✕
            </button>
          </div>

          <div className="min-h-0 flex-1 space-y-4 overflow-y-auto px-5 py-4 text-sm">
            {action.kind === "remove" && (
              <p className="text-vp-text-secondary">
                {renderRichText(
                  t("mods.modal.remove_body", { filename: action.mod.disk_filename }),
                  { code: (c) => <code className="rounded bg-vp-elevated px-1 py-0.5 font-mono text-xs">{c}</code> },
                )}
              </p>
            )}

            {action.kind === "disable" && (
              <p className="text-vp-text-secondary">
                {renderRichText(
                  t("mods.modal.disable_body", { filename: action.mod.filename }),
                  { code: (c) => <code className="rounded bg-vp-elevated px-1 py-0.5 font-mono text-xs">{c}</code> },
                )}
              </p>
            )}

            {hasDependents && (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-amber-900 dark:text-amber-200">
                <p className="font-semibold">{t("mods.modal.dependents_warning_title")}</p>
                <p className="mt-1 text-xs">{t("mods.modal.dependents_warning_body")}</p>
                <ul className="mt-2 list-disc space-y-1 pl-5 text-xs">
                  {dependents.map((dep) => (
                    <li key={dep.mod_id}>{dep.name}</li>
                  ))}
                </ul>
              </div>
            )}

            {action.kind === "update" && (
              <div className="space-y-3">
                <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-3.5">
                  <p className="font-mono text-xs text-vp-text">
                    {t("mods.modal.update_version_change", {
                      current: action.candidate.current_version_name,
                      latest: action.candidate.latest_version_name,
                    })}
                  </p>
                  <p className="mt-1 text-xs text-vp-muted">
                    {t("mods.labels.file_meta", {
                      filename: action.candidate.latest_filename,
                      size: formatBytes(action.candidate.latest_file_size_bytes),
                    })}
                  </p>
                </div>

                {loadingPlan && (
                  <p className="text-xs text-vp-muted">{t("mods.browse.loading_plan")}</p>
                )}

                {plan && plan.dependencies.length > 0 && (
                  <div className="rounded-xl border border-vp-border bg-vp-surface-muted p-3.5">
                    <p className="text-xs font-semibold text-vp-text">
                      {t("mods.browse.plan_dependencies", { count: plan.dependencies.length })}
                    </p>
                    <ul className="mt-2 space-y-1.5 text-xs">
                      {plan.dependencies.map((dep) => (
                        <li key={`${dep.platform}:${dep.project_id}`} className="flex items-center justify-between gap-2">
                          <span className="text-vp-text-secondary">
                            {dep.name} <span className="font-mono text-vp-muted">({dep.version_name})</span>
                          </span>
                          {dep.already_installed && (
                            <span className="rounded bg-emerald-500/15 px-1.5 py-0.5 text-[11px] text-emerald-700 dark:text-emerald-300">
                              {t("mods.badges.already_installed")}
                            </span>
                          )}
                        </li>
                      ))}
                    </ul>
                  </div>
                )}

                {updateBlocked && (
                  <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-900 dark:text-amber-200">
                    <p className="font-semibold">{t("mods.browse.cf_blocked_title")}</p>
                    <p className="mt-1">{t("mods.modal.update_blocked_hint")}</p>
                    <div className="mt-2.5 flex flex-wrap gap-2">
                      {manualHref && (
                        <a
                          href={manualHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rounded-lg border border-amber-500/50 bg-amber-500/15 px-2.5 py-1 font-medium hover:bg-amber-500/25"
                        >
                          {t("mods.browse.cf_manual_link", { name: action.mod.name })} &nearr;
                        </a>
                      )}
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

            {error && (
              <div
                role="alert"
                className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-200"
              >
                {error}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3.5 py-1.5 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
            >
              {t("common.actions.cancel")}
            </button>
            <button
              type="button"
              disabled={busy || loadingPlan || Boolean(updateBlocked)}
              onClick={() => void handleConfirm()}
              className={`rounded-lg px-3.5 py-1.5 text-sm font-semibold text-white disabled:opacity-40 ${
                action.kind === "remove"
                  ? "bg-rose-600 hover:bg-rose-500"
                  : action.kind === "disable"
                    ? "bg-amber-600 hover:bg-amber-500"
                    : "bg-vp-accent hover:opacity-90"
              }`}
            >
              {busy
                ? action.kind === "remove"
                  ? t("mods.actions.removing")
                  : action.kind === "disable"
                    ? t("mods.actions.toggling")
                    : t("mods.actions.updating")
                : action.kind === "remove"
                  ? hasDependents
                    ? t("mods.actions.remove_anyway")
                    : t("mods.actions.remove")
                  : action.kind === "disable"
                    ? hasDependents
                      ? t("mods.actions.disable_anyway")
                      : t("mods.actions.disable")
                    : t("mods.actions.update")}
            </button>
          </div>
        </>
      )}
    </dialog>
  );
}
