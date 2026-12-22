import { useEffect, useId, useRef, useState } from "react";
import type { UpdateCheckResponse } from "../types/updates";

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
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [method, setMethod] = useState<InstallMethod>(updateStatus.deployment_mode);
  const [copied, setCopied] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      setMethod(updateStatus.deployment_mode);
      setCopied(false);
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
        "# If your .env pins VOXELPOD_VERSION, update it (or set =latest for future pulls):",
        `sed -i 's/^VOXELPOD_VERSION=.*/VOXELPOD_VERSION=${targetVersion}/' .env`,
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

  async function handleCopy() {
    try {
      await navigator.clipboard.writeText(activeCommands);
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    } catch {
      setCopied(false);
    }
  }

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
            {updateStatus.update_available ? "Update Available" : "VoxelPod Version"}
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
                Released {new Date(updateStatus.published_at).toLocaleDateString()}
              </span>
            )}
          </div>
        </div>

        <button
          type="button"
          onClick={onClose}
          aria-label="Close update dialog"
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
        <div className="flex flex-wrap items-center justify-between gap-2">
          <div
            role="tablist"
            aria-label="Update installation method"
            className="inline-flex rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5"
          >
            <button
              type="button"
              role="tab"
              aria-selected={method === "docker"}
              onClick={() => {
                setMethod("docker");
                setCopied(false);
              }}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                method === "docker"
                  ? "bg-vp-accent text-white shadow-sm"
                  : "text-vp-muted hover:text-vp-text"
              }`}
            >
              Docker Compose{updateStatus.deployment_mode === "docker" ? " (Detected)" : ""}
            </button>
            <button
              type="button"
              role="tab"
              aria-selected={method === "native"}
              onClick={() => {
                setMethod("native");
                setCopied(false);
              }}
              className={`rounded-md px-3 py-1 text-xs font-medium transition ${
                method === "native"
                  ? "bg-vp-accent text-white shadow-sm"
                  : "text-vp-muted hover:text-vp-text"
              }`}
            >
              Native Linux{updateStatus.deployment_mode === "native" ? " (Detected)" : ""}
            </button>
          </div>

          <button
            type="button"
            onClick={() => void handleCopy()}
            className="inline-flex items-center gap-1.5 rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
          >
            {copied ? "Copied!" : "Copy commands"}
          </button>
        </div>

        <pre className="vp-terminal-scroll mt-3 overflow-x-auto rounded-xl border border-vp-border-strong bg-[#0b0f19] p-3.5 text-xs leading-relaxed text-slate-200">
          <code>{activeCommands}</code>
        </pre>

        {method === "docker" ? (
          <p className="mt-2 text-xs text-vp-muted">
            {isLatestTag ? (
              <>
                Running on <code className="font-mono text-vp-text-secondary">:latest</code>. If you
                prefer pinning versions in <code className="font-mono text-vp-text-secondary">.env</code>
                , set{" "}
                <code className="font-mono text-vp-text-secondary">
                  VOXELPOD_VERSION={targetVersion}
                </code>{" "}
                before pulling.
              </>
            ) : (
              <>
                Tip: switching <code className="font-mono text-vp-text-secondary">VOXELPOD_VERSION=latest</code>{" "}
                in <code className="font-mono text-vp-text-secondary">.env</code> lets future updates
                use just{" "}
                <code className="font-mono text-vp-text-secondary">
                  docker compose pull voxelpod && docker compose up -d
                </code>
                .
              </>
            )}
          </p>
        ) : null}

        <p className="mt-2.5 rounded-lg border border-amber-500/30 bg-amber-500/10 px-3 py-2 text-xs text-amber-800 dark:text-amber-200">
          Before restarting, check the release notes below for any updates to{" "}
          {method === "docker" ? (
            <code className="font-mono font-semibold">docker-compose.yml</code>
          ) : (
            <>
              <code className="font-mono font-semibold">voxelpod.service</code> or{" "}
              <code className="font-mono font-semibold">socket-proxy</code>
            </>
          )}
          .
        </p>
      </div>

      {updateStatus.release_notes && (
        <div className="mt-5">
          <h2 className="text-xs font-semibold uppercase tracking-wider text-vp-muted">
            Release Notes
          </h2>
          <div className="mt-2 max-h-56 overflow-y-auto rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3.5 text-xs leading-relaxed text-vp-text-secondary whitespace-pre-wrap">
            {updateStatus.release_notes}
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
            View release on GitHub ↗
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
          Close
        </button>
      </div>
    </dialog>
  );
}
