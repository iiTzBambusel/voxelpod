import { useEffect, useId, useRef, useState, type FormEvent } from "react";
import { disableMfa, regenerateRecoveryCodes } from "../api/auth";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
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
  const { t } = useI18n();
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
      setError(t("auth.mfa_manage.error_confirm_saved"));
      return;
    }
    if (newCodes) {
      onCompleted(t("auth.mfa_manage.completed_regenerated"));
    }
    onClose();
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!password) {
      setError(t("auth.mfa_setup.error_missing_password"));
      return;
    }
    if (mode === "regenerate" && !isValidTotpCode(code)) {
      setError(t("auth.mfa_manage.error_invalid_totp"));
      return;
    }
    if (mode === "disable" && !isValidTotpCode(code) && !isValidRecoveryCode(code)) {
      setError(t("auth.mfa_manage.error_invalid_totp_or_recovery"));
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
        onCompleted(t("auth.mfa_manage.completed_disabled"));
        onClose();
      }
    } catch (err) {
      setError(translateApiError(err, t, "auth.mfa_manage.error_failed"));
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
    const content = formatRecoveryCodesDownload(username, newCodes, {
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
        e.preventDefault();
        handleRequestClose();
      }}
      className="m-auto max-h-[90vh] w-full max-w-[95vw] flex-col overflow-hidden rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-5 py-4">
        <h2 id={titleId} className="text-base font-semibold text-vp-text">
          {mode === "regenerate"
            ? t("auth.mfa_manage.title_regenerate")
            : t("auth.mfa_manage.title_disable")}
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

        {newCodes ? (
          <div className="space-y-4">
            <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
              {t("auth.mfa_manage.new_codes_warning")}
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
                {copiedCodes ? t("common.actions.copied") : t("common.actions.copy_all")}
              </button>
              <button
                type="button"
                onClick={handleDownloadCodes}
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
              {t("auth.mfa_manage.confirm_saved")}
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
        ) : (
          <form noValidate onSubmit={(e) => void handleSubmit(e)} className="space-y-4">
            {mode === "disable" ? (
              <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-sm text-amber-800 dark:text-amber-200">
                {t("auth.mfa_manage.disable_warning")}
              </div>
            ) : (
              <p className="text-sm text-vp-muted">{t("auth.mfa_manage.regenerate_intro")}</p>
            )}

            <div>
              <label
                htmlFor="mfa-manage-password"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {t("auth.mfa_setup.current_password_label")}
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
                  ? t("auth.mfa_manage.code_label_regenerate")
                  : t("auth.mfa_manage.code_label_disable")}
              </label>
              <input
                id="mfa-manage-code"
                type="text"
                autoComplete="one-time-code"
                inputMode={mode === "regenerate" ? "numeric" : "text"}
                placeholder={
                  mode === "regenerate" ? "123456" : t("auth.mfa_manage.code_placeholder_disable")
                }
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
                {t("common.actions.cancel")}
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
                  ? t("auth.mfa_manage.processing")
                  : mode === "regenerate"
                    ? t("auth.mfa_manage.regenerate_submit")
                    : t("auth.mfa_manage.disable_submit")}
              </button>
            </div>
          </form>
        )}
      </div>
    </dialog>
  );
}
