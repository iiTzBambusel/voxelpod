import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { startMfaSetup, verifyMfaSetup } from "../api/auth";
import { ApiError } from "../api/client";
import type { MfaSetupStartResponse } from "../types/auth";
import { copyTextWithFallback } from "../utils/clipboard";
import {
  formatRecoveryCodesDownload,
  formatSetupKey,
  isValidTotpCode,
} from "../utils/mfa";
import { QrCodeSvg } from "./QrCodeSvg";

interface MfaSetupModalProps {
  open: boolean;
  username: string;
  onClose: () => void;
  onCompleted: () => void;
}

type SetupStep = "password" | "verify" | "recovery";

export function MfaSetupModal({
  open,
  username,
  onClose,
  onCompleted,
}: MfaSetupModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  const [step, setStep] = useState<SetupStep>("password");
  const [password, setPassword] = useState("");
  const [setupData, setSetupData] = useState<MfaSetupStartResponse | null>(null);
  const [code, setCode] = useState("");
  const [recoveryCodes, setRecoveryCodes] = useState<string[]>([]);
  const [savedConfirmed, setSavedConfirmed] = useState(false);

  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState(false);
  const [copiedCodes, setCopiedCodes] = useState(false);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;

    if (open && !dialog.open) {
      setStep("password");
      setPassword("");
      setSetupData(null);
      setCode("");
      setRecoveryCodes([]);
      setSavedConfirmed(false);
      setError(null);
      setCopiedKey(false);
      setCopiedCodes(false);
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  function handleRequestClose() {
    if (step === "recovery" && !savedConfirmed) {
      setError("Please confirm that you have saved your recovery codes before closing.");
      return;
    }
    if (step === "recovery") {
      onCompleted();
    }
    onClose();
  }

  async function handleStartSetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!password) {
      setError("Please enter your current password.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const data = await startMfaSetup(password);
      setSetupData(data);
      setPassword("");
      setStep("verify");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to start 2FA setup.");
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerifySetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isValidTotpCode(code)) {
      setError("Enter the 6-digit code from your authenticator app.");
      return;
    }
    setSubmitting(true);
    setError(null);
    try {
      const res = await verifyMfaSetup(code.trim());
      setRecoveryCodes(res.recovery_codes);
      setStep("recovery");
      onCompleted();
    } catch (err) {
      if (err instanceof ApiError && err.status === 429 && err.retryAfterSeconds) {
        setError(`${err.message} Retry in ${err.retryAfterSeconds}s.`);
      } else {
        setError(err instanceof ApiError ? err.message : "Failed to verify 2FA code.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  async function handleCopySetupKey() {
    if (!setupData) return;
    const ok = await copyTextWithFallback(setupData.secret);
    if (ok) {
      setCopiedKey(true);
      window.setTimeout(() => setCopiedKey(false), 2000);
    }
  }

  async function handleCopyRecoveryCodes() {
    const ok = await copyTextWithFallback(recoveryCodes.join("\n"));
    if (ok) {
      setCopiedCodes(true);
      window.setTimeout(() => setCopiedCodes(false), 2000);
    }
  }

  function handleDownloadRecoveryCodes() {
    const content = formatRecoveryCodesDownload(username, recoveryCodes);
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
        if (step === "recovery" && !savedConfirmed) {
          e.preventDefault();
          setError("Please confirm that you have saved your recovery codes before closing.");
          return;
        }
        e.preventDefault();
        handleRequestClose();
      }}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <h2 id={titleId} className="text-base font-semibold text-vp-text">
          Enable Two-Factor Authentication (2FA)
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

        {step === "password" && (
          <form noValidate onSubmit={(e) => void handleStartSetup(e)} className="space-y-4">
            <p className="text-sm text-vp-muted">
              Confirm your current password to generate a new authenticator setup key.
            </p>
            <div>
              <label
                htmlFor="mfa-setup-password"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                Current Password
              </label>
              <input
                id="mfa-setup-password"
                type="password"
                autoComplete="current-password"
                autoFocus
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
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
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? "Generating..." : "Continue"}
              </button>
            </div>
          </form>
        )}

        {step === "verify" && setupData && (
          <form noValidate onSubmit={(e) => void handleVerifySetup(e)} className="space-y-5">
            <p className="text-sm text-vp-muted">
              Scan this QR code with your authenticator app (such as Aegis, Google Authenticator,
              Bitwarden, or 1Password), or enter the setup key manually.
            </p>

            <div className="flex flex-col items-center gap-4 rounded-xl border border-vp-border bg-vp-surface-muted/50 p-4 sm:flex-row sm:items-start">
              <QrCodeSvg matrix={setupData.qr_matrix} />
              <div className="min-w-0 flex-1 space-y-2.5 text-xs">
                <p className="font-medium text-vp-text">Manual Setup Key</p>
                <div className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-xs tracking-wider text-vp-text break-all">
                  {formatSetupKey(setupData.secret)}
                </div>
                <button
                  type="button"
                  onClick={() => void handleCopySetupKey()}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {copiedKey ? "Copied!" : "Copy Setup Key"}
                </button>
                <p className="text-[11px] text-vp-muted">
                  Enabling 2FA will sign out any other active browser sessions for security.
                </p>
              </div>
            </div>

            <div>
              <label
                htmlFor="mfa-verify-code"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                6-Digit Verification Code
              </label>
              <input
                id="mfa-verify-code"
                type="text"
                inputMode="numeric"
                autoComplete="one-time-code"
                autoFocus
                maxLength={12}
                placeholder="123456"
                value={code}
                onChange={(e) => setCode(e.target.value)}
                className="mt-1.5 block w-full max-w-xs rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-base tracking-widest text-vp-text focus:border-vp-accent focus:outline-none"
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
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? "Verifying..." : "Verify & Enable 2FA"}
              </button>
            </div>
          </form>
        )}

        {step === "recovery" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
              <strong>Save these recovery codes now.</strong> Each code works once if you lose
              access to your authenticator app. They will not be shown again.
            </div>

            <div className="grid grid-cols-2 gap-2 rounded-xl border border-vp-border bg-vp-surface-muted/60 p-4 font-mono text-sm text-vp-text">
              {recoveryCodes.map((rc) => (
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
                onClick={() => void handleCopyRecoveryCodes()}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {copiedCodes ? "Copied!" : "Copy All"}
              </button>
              <button
                type="button"
                onClick={handleDownloadRecoveryCodes}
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
              I have saved my recovery codes in a safe place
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
        )}
      </div>
    </dialog>
  );
}
