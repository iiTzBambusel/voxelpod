import { useEffect, useRef, useState } from "react";
import {
  planServerDatapackInstall,
  removeServerDatapack,
  toggleServerDatapack,
  updateServerDatapack,
} from "../api/datapacks";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type {
  DatapackPlanResponse,
  DatapackUpdateCandidate,
  InstalledDatapack,
} from "../types/datapacks";
import { formatBytes } from "../utils/format";
import { sanitizeHttpsHref } from "../utils/markdown";

export type DatapackActionState =
  | { kind: "remove"; datapack: InstalledDatapack }
  | { kind: "disable"; datapack: InstalledDatapack }
  | { kind: "update"; datapack: InstalledDatapack; candidate: DatapackUpdateCandidate };

interface DatapackActionModalProps {
  serverId: string;
  worldName: string;
  action: DatapackActionState | null;
  onClose: () => void;
  onCompleted: () => void;
  onOpenFiles: () => void;
}

export function DatapackActionModal({
  serverId,
  worldName,
  action,
  onClose,
  onCompleted,
  onOpenFiles,
}: DatapackActionModalProps) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [plan, setPlan] = useState<DatapackPlanResponse | null>(null);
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
    if (
      !action ||
      action.kind !== "update" ||
      !action.datapack.platform ||
      !action.datapack.project_id
    ) {
      return;
    }
    let cancelled = false;
    setLoadingPlan(true);
    void planServerDatapackInstall(serverId, {
      platform: action.datapack.platform,
      project_id: action.datapack.project_id,
      version_id: action.candidate.latest_version_id,
    })
      .then((res) => {
        if (!cancelled) {
          setPlan(res);
        }
      })
      .catch((err) => {
        if (!cancelled) {
          setError(translateApiError(err, t, "datapacks.errors.plan"));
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
        await removeServerDatapack(serverId, {
          datapack_id: action.datapack.kind === "managed" ? action.datapack.id : null,
          filename: action.datapack.kind === "unmanaged" ? action.datapack.disk_filename : null,
          force: action.datapack.kind === "managed" && action.datapack.dependents.length > 0,
        });
      } else if (action.kind === "disable") {
        await toggleServerDatapack(serverId, {
          datapack_id: action.datapack.kind === "managed" ? action.datapack.id : null,
          filename: action.datapack.kind === "unmanaged" ? action.datapack.disk_filename : null,
          enabled: false,
          force: action.datapack.kind === "managed" && action.datapack.dependents.length > 0,
        });
      } else {
        if (!action.datapack.id) return;
        await updateServerDatapack(
          serverId,
          action.datapack.id,
          action.candidate.latest_version_id,
        );
      }
      onCompleted();
      onClose();
    } catch (err) {
      const fallback =
        action.kind === "remove"
          ? "datapacks.errors.remove"
          : action.kind === "disable"
            ? "datapacks.errors.toggle"
            : "datapacks.errors.update";
      setError(translateApiError(err, t, fallback));
    } finally {
      setBusy(false);
    }
  }

  const dependents = action && action.datapack.kind === "managed" ? action.datapack.dependents : [];
  const hasDependents =
    dependents.length > 0 && (action?.kind === "remove" || action?.kind === "disable");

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
                ? t("datapacks.modal.remove_title", { name: action.datapack.name })
                : action.kind === "disable"
                  ? t("datapacks.modal.disable_title", { name: action.datapack.name })
                  : t("datapacks.modal.update_title", { name: action.datapack.name })}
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

          <div className="flex-1 space-y-4 overflow-y-auto px-5 py-4 text-sm text-vp-muted">
            {action.kind === "remove" && (
              <p>
                {renderRichText(
                  action.datapack.entry_type === "directory"
                    ? t("datapacks.modal.remove_folder_body", {
                        filename: action.datapack.disk_filename,
                        worldName,
                      })
                    : t("datapacks.modal.remove_body", {
                        filename: action.datapack.disk_filename,
                        worldName,
                      }),
                  {
                    code: (c) => (
                      <code className="rounded bg-vp-bg px-1 py-0.5 font-mono text-xs text-vp-text">
                        {c}
                      </code>
                    ),
                  },
                )}
              </p>
            )}

            {action.kind === "disable" && (
              <p>
                {renderRichText(
                  t("datapacks.modal.disable_body", {
                    filename: action.datapack.filename,
                  }),
                  {
                    code: (c) => (
                      <code className="rounded bg-vp-bg px-1 py-0.5 font-mono text-xs text-vp-text">
                        {c}
                      </code>
                    ),
                  },
                )}
              </p>
            )}

            {action.kind === "update" && (
              <div className="space-y-3">
                <div className="rounded-xl border border-vp-border bg-vp-bg/60 p-3.5">
                  <div className="font-medium text-vp-text">
                    {t("datapacks.modal.update_version_change", {
                      current: action.candidate.current_version_name,
                      latest: action.candidate.latest_version_name,
                    })}
                  </div>
                  <div className="mt-1 text-xs text-vp-muted">
                    {t("datapacks.labels.file_meta", {
                      filename: action.candidate.latest_filename,
                      size: formatBytes(action.candidate.latest_file_size_bytes),
                    })}
                  </div>
                </div>

                {loadingPlan && (
                  <p className="text-xs text-vp-muted">{t("datapacks.browse.loading_plan")}</p>
                )}

                {plan && plan.dependencies.some((d) => !d.already_installed) && (
                  <div className="rounded-xl border border-vp-border bg-vp-bg/60 p-3.5">
                    <div className="text-xs font-medium text-vp-text">
                      {t("datapacks.browse.plan_dependencies", {
                        count: plan.dependencies.filter((d) => !d.already_installed).length,
                      })}
                    </div>
                    <ul className="mt-2 space-y-1 text-xs text-vp-muted">
                      {plan.dependencies
                        .filter((d) => !d.already_installed)
                        .map((dep) => (
                          <li key={`${dep.platform}:${dep.project_id}`}>
                            • {dep.name} ({dep.version_name})
                          </li>
                        ))}
                    </ul>
                  </div>
                )}

                {updateBlocked && (
                  <div className="space-y-2 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-200">
                    <p>{t("datapacks.modal.update_blocked_hint")}</p>
                    <div className="flex flex-wrap gap-2">
                      {manualHref && (
                        <a
                          href={manualHref}
                          target="_blank"
                          rel="noopener noreferrer"
                          className="rounded-lg border border-amber-400/50 px-2.5 py-1 font-medium text-amber-100 hover:bg-amber-500/20"
                        >
                          {t("datapacks.browse.cf_manual_link", {
                            name: action.datapack.name,
                          })}
                        </a>
                      )}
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

            {hasDependents && (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-200">
                <div className="font-semibold text-amber-100">
                  {t("datapacks.modal.dependents_warning_title")}
                </div>
                <p className="mt-1">{t("datapacks.modal.dependents_warning_body")}</p>
                <ul className="mt-2 list-disc space-y-0.5 pl-4">
                  {dependents.map((dep) => (
                    <li key={dep.datapack_id}>{dep.name}</li>
                  ))}
                </ul>
              </div>
            )}

            {error && (
              <div className="rounded-xl border border-red-500/40 bg-red-500/10 px-3.5 py-2.5 text-xs text-red-200">
                {error}
              </div>
            )}
          </div>

          <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border px-5 py-3.5">
            <button
              type="button"
              disabled={busy}
              onClick={onClose}
              className="rounded-lg border border-vp-border px-3.5 py-2 text-xs font-medium text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
            >
              {t("common.actions.cancel")}
            </button>
            {action.kind !== "update" && (
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleConfirm()}
                className={`rounded-lg px-3.5 py-2 text-xs font-medium text-white disabled:opacity-50 ${
                  action.kind === "remove"
                    ? "bg-red-600 hover:bg-red-500"
                    : "bg-amber-600 hover:bg-amber-500"
                }`}
              >
                {busy
                  ? action.kind === "remove"
                    ? t("datapacks.actions.removing")
                    : t("datapacks.actions.toggling")
                  : action.kind === "remove"
                    ? hasDependents
                      ? t("datapacks.actions.remove_anyway")
                      : t("datapacks.actions.remove")
                    : hasDependents
                      ? t("datapacks.actions.disable_anyway")
                      : t("datapacks.actions.disable")}
              </button>
            )}
            {action.kind === "update" && !updateBlocked && (
              <button
                type="button"
                disabled={busy || loadingPlan}
                onClick={() => void handleConfirm()}
                className="rounded-lg bg-vp-accent px-3.5 py-2 text-xs font-medium text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {busy ? t("datapacks.actions.updating") : t("datapacks.actions.update")}
              </button>
            )}
          </div>
        </>
      )}
    </dialog>
  );
}
