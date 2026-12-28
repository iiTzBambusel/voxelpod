import { useEffect, useId, useRef, useState } from "react";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { UpdateCheckResponse } from "../types/updates";
import { SafeMarkdown } from "./SafeMarkdown";

interface UpdateModalProps {
  open: boolean;
  updateStatus: UpdateCheckResponse;
  onClose: () => void;
}

type InstallMethod = "docker" | "native";

function normalizeVersion(raw: string | null): string {
  if (!raw) return "latest";
  const cleaned = raw.trim().replace(/^v/, "");
  return /^\d+\.\d+\.\d+$/.test(cleaned) ? cleaned : "latest";
}

export function UpdateModal({ open, updateStatus, onClose }: UpdateModalProps) {
  const { t, formatDate } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [method, setMethod] = useState<InstallMethod>(updateStatus.deployment_mode);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      setMethod(updateStatus.deployment_mode);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, updateStatus.deployment_mode]);

  // Light-dismiss fallback for browsers without native dialog closedby support.
  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog || "closedBy" in HTMLDialogElement.prototype) return;

    let pressedOutside = false;
    const isOutside = (e: PointerEvent) => {
      const rect = dialog.getBoundingClientRect();
      return (
        e.clientX < rect.left ||
        e.clientX > rect.right ||
        e.clientY < rect.top ||
        e.clientY > rect.bottom
      );
    };
    const onDown = (e: PointerEvent) => {
      pressedOutside = isOutside(e);
    };
    const onUp = (e: PointerEvent) => {
      if (pressedOutside && isOutside(e)) {
        dialog.close();
      }
    };
    dialog.addEventListener("pointerdown", onDown);
    dialog.addEventListener("pointerup", onUp);
    return () => {
      dialog.removeEventListener("pointerdown", onDown);
      dialog.removeEventListener("pointerup", onUp);
    };
  }, []);

  const targetVersion = normalizeVersion(updateStatus.latest_version);
  const isLatestTag = updateStatus.running_image_tag === "latest";

  const dockerCommands = isLatestTag
    ? ["docker compose pull voxelpod", "docker compose up -d"].join("\n")
    : [
        "# Switch .env to :latest once so future updates only need pull + up:",
        "sed -i 's/^VOXELPOD_VERSION=.*/VOXELPOD_VERSION=latest/' .env",
        "docker compose pull voxelpod",
        "docker compose up -d",
      ].join("\n");

  const nativeCommands = [
    "cd /opt/voxelpod",
    `sudo git fetch --tags && sudo git checkout v${targetVersion}`,
    "sudo python3 -m pip install --no-cache-dir -r backend/requirements.txt",
    "sudo npm --prefix frontend ci && sudo npm --prefix frontend run build",
    "sudo systemctl restart voxelpod",
  ].join("\n");

  const activeCommands = method === "docker" ? dockerCommands : nativeCommands;

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onClose={onClose}
      {...({ closedby: "any" } as Record<string, string>)}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] overflow-y-auto rounded-2xl border border-vp-border bg-vp-surface p-4 text-vp-text shadow-2xl open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl sm:p-6"
    >
      <div className="flex items-start justify-between gap-4">
        <div>
          <h1 id={titleId} className="text-lg font-semibold text-vp-text">
            {updateStatus.update_available
              ? t("settings.update_modal.title_available")
              : t("settings.update_modal.title_version")}
          </h1>
          <div className="mt-2 flex flex-wrap items-center gap-2 text-xs">
            <span className="rounded-full bg-vp-surface-muted px-2.5 py-0.5 font-mono text-vp-text-secondary ring-1 ring-vp-border-strong">
              v{updateStatus.current_version}
            </span>
            {updateStatus.latest_version && (
              <>
                <span className="text-vp-subtle">→</span>
                <span className="rounded-full bg-vp-accent-soft px-2.5 py-0.5 font-mono font-semibold text-vp-accent ring-1 ring-vp-accent/35">
                  v{updateStatus.latest_version}
                </span>
              </>
            )}
            {updateStatus.published_at && (
              <span className="text-vp-muted">
                {t("settings.update_modal.released", {
                  date: formatDate(updateStatus.published_at),
                })}
              </span>
            )}
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label={t("settings.update_modal.close_aria")}
          className="rounded-lg p-1.5 text-vp-muted transition hover:bg-vp-elevated hover:text-vp-text"
        >
          <svg
            aria-hidden="true"
            viewBox="0 0 20 20"
            fill="none"
            stroke="currentColor"
            strokeWidth="1.75"
            className="h-5 w-5"
          >
            <path strokeLinecap="round" strokeLinejoin="round" d="M5 5l10 10M15 5L5 15" />
          </svg>
        </button>
      </div>

      <div className="mt-5">
        <div
          role="tablist"
          aria-label={t("settings.update_modal.tablist_aria")}
          className="inline-flex rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5"
        >
          <button
            type="button"
            role="tab"
            aria-selected={method === "docker"}
            onClick={() => setMethod("docker")}
            className={`rounded-md px-3 py-1 text-xs font-medium transition ${
              method === "docker"
                ? "bg-vp-accent text-white shadow-sm"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            Docker Compose
            {updateStatus.deployment_mode === "docker" ? t("settings.update_modal.detected") : ""}
          </button>
          <button
            type="button"
            role="tab"
            aria-selected={method === "native"}
            onClick={() => setMethod("native")}
            className={`rounded-md px-3 py-1 text-xs font-medium transition ${
              method === "native"
                ? "bg-vp-accent text-white shadow-sm"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            Native Linux
            {updateStatus.deployment_mode === "native" ? t("settings.update_modal.detected") : ""}
          </button>
        </div>

        <pre className="vp-terminal-scroll mt-3 overflow-x-auto rounded-xl border border-vp-border-strong bg-[#0b0f19] p-3.5 text-xs leading-relaxed text-slate-200">
          <code>{activeCommands}</code>
        </pre>

        {method === "docker" ? (
          <p className="mt-2 text-xs text-vp-muted">
            {isLatestTag
              ? renderRichText(
                  t("settings.update_modal.docker_latest_note", { version: targetVersion }),
                  {
                    tag: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                    env: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                    ver: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                  },
                )
              : renderRichText(
                  t("settings.update_modal.docker_pinned_note", { version: targetVersion }),
                  {
                    env: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                    latest: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                    cmd: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                    ver: (children) => (
                      <code className="font-mono text-vp-text-secondary">{children}</code>
                    ),
                  },
                )}
          </p>
        ) : null}

        <p className="mt-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200">
          {method === "docker"
            ? renderRichText(t("settings.update_modal.release_notes_warning_docker"), {
                compose: (children) => (
                  <code className="font-mono font-semibold">{children}</code>
                ),
              })
            : renderRichText(t("settings.update_modal.release_notes_warning_native"), {
                svc: (children) => <code className="font-mono font-semibold">{children}</code>,
                proxy: (children) => <code className="font-mono font-semibold">{children}</code>,
              })}
        </p>
      </div>

      {updateStatus.release_notes && (
        <div className="mt-5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-vp-muted">
            {t("settings.update_modal.release_notes")}
          </h2>
          <div className="mt-2 max-h-56 overflow-y-auto rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3.5">
            <SafeMarkdown content={updateStatus.release_notes} />
          </div>
        </div>
      )}

      <div className="mt-6 flex flex-wrap items-center justify-between gap-3 border-t border-vp-border pt-4">
        {updateStatus.release_url ? (
          <a
            href={updateStatus.release_url}
            target="_blank"
            rel="noopener noreferrer"
            className="text-xs font-medium text-vp-accent underline hover:text-vp-accent-hover"
          >
            {t("settings.update_modal.view_github")}
          </a>
        ) : (
          <span />
        )}

        <button
          type="button"
          autoFocus
          onClick={onClose}
          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary transition hover:bg-vp-elevated"
        >
          {t("settings.update_modal.close")}
        </button>
      </div>
    </dialog>
  );
}
