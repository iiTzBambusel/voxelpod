import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { disableMfa, regenerateRecoveryCodes } from "../api/auth";
import { ApiError } from "../api/client";
import { copyTextWithFallback } from "../utils/clipboard";
import {
  formatRecoveryCodesDownload,
  isValidRecoveryCode,
  isValidTotpCode,
} from "../utils/mfa";

interface MfaManageModalProps {
  open: boolean;
  mode: "regenerate" | "disable";
  username: string;
  onClose: () => void;
  onCompleted: (message: string) => void;
}

export function MfaManageModal({
  open,
  mode,
  username,
  onClose,
  onCompleted,
}: MfaManageModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [password, setPassword] = useState("");
  const [code, setCode] = useState("");
  const [newCodes, setNewCodes] = useState<string[] | null>(null);
  const [savedConfirmed, setSavedConfirmed] = useState(false);
  const [copiedCodes, setCopiedCodes] = useState(false);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      setPassword("");
      setCode("");
      setNewCodes(null);
      setSavedConfirmed(false);
      setCopiedCodes(false);
      setError(null);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, mode]);

  function handleRequestClose() {
    if (newCodes && !savedConfirmed) {
      setError("Please confirm that you have saved your new recovery codes.");
      return;
    }
    if (newCodes) {
      onCompleted("Generated 8 new 2FA recovery codes.");
    }
    onClose();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!password) {
      setError("Please enter your current password.");
      return;
    }
    if (mode === "regenerate" && !isValidTotpCode(code)) {
      setError("Enter a valid 6-digit authenticator code.");
      return;
    }
    if (mode === "disable" && !isValidTotpCode(code) && !isValidRecoveryCode(code)) {
      setError("Enter a valid 6-digit authenticator code or recovery code.");
      return;
    }

    setSubmitting(true);
    setError(null);
    try {
      if (mode === "regenerate") {
        const res = await regenerateRecoveryCodes(password, code.trim());
        setNewCodes(res.recovery_codes);
        setPassword("");
        setCode("");
      } else {
        await disableMfa(password, code.trim());
        onCompleted("Two-factor authentication disabled.");
        onClose();
      }
    } catch (err) {
      if (err instanceof ApiError && err.status === 429 && err.retryAfterSeconds) {
        setError(`${err.message} Retry in ${err.retryAfterSeconds}s.`);
      } else {
        setError(err instanceof ApiError ? err.message : "Operation failed.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCopyCodes() {
    if (!newCodes) return;
    const ok = await copyTextWithFallback(newCodes.join("\n"));
    if (ok) {
      setCopiedCodes(true);
      window.setTimeout(() => setCopiedCodes(false), 2000);
    }
  }

  function handleDownloadCodes() {
    if (!newCodes) return;
    const content = formatRecoveryCodesDownload(username, newCodes);
    const blob = new Blob([content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `voxelpod-recovery-codes-${username}.txt`;
    document.body.appendChild(link);
    try {
      link.click();
    } finally {
      document.body.removeChild(link);
      URL.revokeObjectURL(url);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        handleRequestClose();
      }}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <h2 id={titleId} className="text-base font-semibold text-vp-text">
          {mode === "regenerate"
            ? "Regenerate Recovery Codes"
            : "Disable Two-Factor Authentication"}
        </h2>
        <button
          type="button"
          onClick={handleRequestClose}
          className="rounded-lg px-2 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          Close
        </button>
      </div>

      <div className="overflow-y-auto px-5 py-4">
        {error && (
          <div
            role="alert"
            className="mb-4 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        {newCodes ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
              All previous recovery codes are now invalid. Save these new codes before closing.
            </div>

            <div className="grid grid-cols-2 gap-2 rounded-xl border border-vp-border bg-vp-surface-muted/60 p-4 font-mono text-sm text-vp-text">
              {newCodes.map((rc) => (
                <div
                  key={rc}
                  className="rounded-lg border border-vp-border bg-vp-input px-3 py-1.5 text-center tracking-wider"
                >
                  {rc}
                </div>
              ))}
            </div>

            <div className="flex flex-wrap gap-2">
              <button
                type="button"
                onClick={() => void handleCopyCodes()}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {copiedCodes ? "Copied!" : "Copy All"}
              </button>
              <button
                type="button"
                onClick={handleDownloadCodes}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                Download .txt
              </button>
            </div>

            <label className="flex items-center gap-2.5 text-sm text-vp-text-secondary">
              <input
                type="checkbox"
                checked={savedConfirmed}
                onChange={(e) => {
                  setSavedConfirmed(e.target.checked);
                  if (e.target.checked) {
                    setError(null);
                  }
                }}
                className="h-4 w-4 rounded border-vp-border-strong bg-vp-input accent-vp-accent"
              />
              I have saved my new recovery codes
            </label>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                disabled={!savedConfirmed}
                onClick={handleRequestClose}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                Done
              </button>
            </div>
          </div>
        ) : (
          <form noValidate onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {mode === "disable" ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
                Disabling 2FA reduces account security. Signing in will only require your password.
              </div>
            ) : (
              <p className="text-sm text-vp-muted">
                Generating new recovery codes immediately invalidates all unused previous codes.
              </p>
            )}

            <div>
              <label
                htmlFor="mfa-manage-password"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                Current Password
              </label>
              <input
                id="mfa-manage-password"
                type="password"
                autoComplete="current-password"
                autoFocus
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
              />
            </div>

            <div>
              <label
                htmlFor="mfa-manage-code"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {mode === "regenerate"
                  ? "6-Digit Authenticator Code"
                  : "Authenticator Code or Recovery Code"}
              </label>
              <input
                id="mfa-manage-code"
                type="text"
                autoComplete="one-time-code"
                inputMode={mode === "regenerate" ? "numeric" : "text"}
                placeholder={mode === "regenerate" ? "123456" : "123456 or XXXXX-XXXXX"}
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="mt-1.5 block w-full max-w-xs rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-sm tracking-wider text-vp-text focus:border-vp-accent focus:outline-none"
              />
            </div>

            <div className="flex justify-end gap-2 pt-2">
              <button
                type="button"
                onClick={handleRequestClose}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                Cancel
              </button>
              <button
                type="submit"
                disabled={submitting}
                className={`rounded-lg px-4 py-2 text-sm font-semibold text-white disabled:opacity-50 ${
                  mode === "disable"
                    ? "bg-rose-600 hover:bg-rose-700"
                    : "bg-vp-accent hover:bg-vp-accent-hover"
                }`}
              >
                {submitting
                  ? "Processing..."
                  : mode === "regenerate"
                    ? "Regenerate Codes"
                    : "Disable 2FA"}
              </button>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}
