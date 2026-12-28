import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { startMfaSetup, verifyMfaSetup } from "../api/auth";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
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
  const { t } = useI18n();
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
      setError(t("auth.mfa_setup.error_confirm_saved"));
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
      setError(t("auth.mfa_setup.error_missing_password"));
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
      setError(translateApiError(err, t, "auth.mfa_setup.error_start_failed"));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleVerifySetup(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!isValidTotpCode(code)) {
      setError(t("auth.login.error_invalid_totp"));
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
      setError(translateApiError(err, t, "auth.mfa_setup.error_verify_failed"));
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
    const content = formatRecoveryCodesDownload(username, recoveryCodes, {
      title: t("auth.recovery_download.title"),
      accountPrefix: t("auth.recovery_download.account_prefix"),
      generatedPrefix: t("auth.recovery_download.generated_prefix"),
      line1: t("auth.recovery_download.line1"),
      line2: t("auth.recovery_download.line2"),
    });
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
          setError(t("auth.mfa_setup.error_confirm_saved"));
          return;
        }
        e.preventDefault();
        handleRequestClose();
      }}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <h2 id={titleId} className="text-base font-semibold text-vp-text">
          {t("auth.mfa_setup.title")}
        </h2>
        <button
          type="button"
          onClick={handleRequestClose}
          className="rounded-lg px-2 py-1 text-sm text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
        >
          {t("common.actions.close")}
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
            <p className="text-sm text-vp-muted">{t("auth.mfa_setup.password_intro")}</p>
            <div>
              <label
                htmlFor="mfa-setup-password"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {t("auth.mfa_setup.current_password_label")}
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
                {t("common.actions.cancel")}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? t("auth.mfa_setup.generating") : t("common.actions.continue")}
              </button>
            </div>
          </form>
        )}

        {step === "verify" && setupData && (
          <form noValidate onSubmit={(e) => void handleVerifySetup(e)} className="space-y-5">
            <p className="text-sm text-vp-muted">{t("auth.mfa_setup.verify_intro")}</p>

            <div className="flex flex-col items-center gap-4 rounded-xl border border-vp-border bg-vp-surface-muted/50 p-4 sm:flex-row sm:items-start">
              <QrCodeSvg matrix={setupData.qr_matrix} />
              <div className="min-w-0 flex-1 space-y-2.5 text-xs">
                <p className="font-medium text-vp-text">{t("auth.mfa_setup.manual_key_label")}</p>
                <div className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 font-mono text-xs tracking-wider text-vp-text break-all">
                  {formatSetupKey(setupData.secret)}
                </div>
                <button
                  type="button"
                  onClick={() => void handleCopySetupKey()}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                >
                  {copiedKey ? t("common.actions.copied") : t("auth.mfa_setup.copy_key")}
                </button>
                <p className="text-[11px] text-vp-muted">
                  {t("auth.mfa_setup.other_sessions_hint")}
                </p>
              </div>
            </div>

            <div>
              <label
                htmlFor="mfa-verify-code"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {t("auth.mfa_setup.code_label")}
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
                {t("common.actions.cancel")}
              </button>
              <button
                type="submit"
                disabled={submitting}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {submitting ? t("auth.mfa_setup.verifying") : t("auth.mfa_setup.verify_submit")}
              </button>
            </div>
          </form>
        )}

        {step === "recovery" && (
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
              {renderRichText(t("auth.mfa_setup.recovery_banner"), {
                bold: (content) => <strong>{content}</strong>,
              })}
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
                {copiedCodes ? t("common.actions.copied") : t("common.actions.copy_all")}
              </button>
              <button
                type="button"
                onClick={handleDownloadRecoveryCodes}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("common.actions.download_txt")}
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
              {t("auth.mfa_setup.confirm_saved")}
            </label>

            <div className="flex justify-end pt-2">
              <button
                type="button"
                disabled={!savedConfirmed}
                onClick={handleRequestClose}
                className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
              >
                {t("common.actions.done")}
              </button>
            </div>
          </div>
        )}
      </div>
    </dialog>
  );
}
