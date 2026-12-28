import { useState, type FormEvent } from "react";
import { login, verifyMfaLogin } from "../api/auth";
import { BrandLogo } from "../components/BrandLogo";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type { AuthResponse } from "../types/auth";
import { isValidRecoveryCode, isValidTotpCode } from "../utils/mfa";

interface LoginPageProps {
  onSuccess: (auth: AuthResponse) => void;
}

export function LoginPage({ onSuccess }: LoginPageProps) {
  const { t } = useI18n();
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);

  const [mfaToken, setMfaToken] = useState<string | null>(null);
  const [mfaCode, setMfaCode] = useState("");
  const [useRecoveryCode, setUseRecoveryCode] = useState(false);

  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleCredentialsSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!username.trim() || !password) {
      setError(t("auth.login.error_missing_credentials"));
      return;
    }

    setError(null);
    setSubmitting(true);

    try {
      const res = await login({
        username: username.trim(),
        password,
      });
      if (res.mfa_required) {
        setMfaToken(res.mfa_token);
        setMfaCode("");
        setUseRecoveryCode(false);
      } else {
        onSuccess(res);
      }
    } catch (err) {
      setError(translateApiError(err, t, "auth.login.error_failed"));
    } finally {
      setSubmitting(false);
    }
  }

  async function handleMfaSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!mfaToken) {
      return;
    }

    if (useRecoveryCode) {
      if (!isValidRecoveryCode(mfaCode)) {
        setError(t("auth.login.error_invalid_recovery"));
        return;
      }
    } else if (!isValidTotpCode(mfaCode)) {
      setError(t("auth.login.error_invalid_totp"));
      return;
    }

    setError(null);
    setSubmitting(true);

    try {
      const auth = await verifyMfaLogin(mfaToken, mfaCode.trim());
      onSuccess(auth);
    } catch (err) {
      setError(translateApiError(err, t, "auth.login.error_mfa_failed"));
    } finally {
      setSubmitting(false);
    }
  }

  function handleBackToLogin() {
    setMfaToken(null);
    setMfaCode("");
    setUseRecoveryCode(false);
    setError(null);
  }

  return (
    <main className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-md flex-col justify-center px-6 py-10">
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 shadow-xl">
        <div className="mb-4">
          <BrandLogo size="md" />
        </div>
        <h1 className="sr-only">
          {mfaToken ? t("auth.login.sr_title_mfa") : t("auth.login.sr_title")}
        </h1>
        <p className="text-sm text-vp-muted">
          {mfaToken
            ? useRecoveryCode
              ? t("auth.login.subtitle_recovery")
              : t("auth.login.subtitle_totp")
            : t("auth.login.subtitle")}
        </p>

        {error && (
          <div
            role="alert"
            aria-live="polite"
            className="mt-5 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        {!mfaToken ? (
          <form
            noValidate
            onSubmit={(e) => void handleCredentialsSubmit(e)}
            className="mt-6 space-y-5"
          >
            <div>
              <label
                htmlFor="login-username"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {t("auth.login.username_label")}
              </label>
              <input
                id="login-username"
                name="username"
                type="text"
                autoComplete="username"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                enterKeyHint="next"
                value={username}
                onChange={(e) => setUsername(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
              />
            </div>

            <div>
              <div className="flex items-center justify-between">
                <label
                  htmlFor="login-password"
                  className="block text-sm font-medium text-vp-text-secondary"
                >
                  {t("auth.login.password_label")}
                </label>
                <button
                  type="button"
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="text-xs font-medium text-vp-muted hover:text-vp-text"
                >
                  {showPassword ? t("auth.setup.hide_password") : t("auth.setup.show_password")}
                </button>
              </div>
              <input
                id="login-password"
                name="password"
                type={showPassword ? "text" : "password"}
                autoComplete="current-password"
                enterKeyHint="done"
                value={password}
                onChange={(e) => setPassword(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-vp-accent px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-vp-accent-hover disabled:opacity-50"
            >
              {submitting ? t("auth.login.submitting") : t("auth.login.submit")}
            </button>
          </form>
        ) : (
          <form
            noValidate
            onSubmit={(e) => void handleMfaSubmit(e)}
            className="mt-6 space-y-5"
          >
            <div>
              <label
                htmlFor="login-mfa-code"
                className="block text-sm font-medium text-vp-text-secondary"
              >
                {useRecoveryCode
                  ? t("auth.login.recovery_code_label")
                  : t("auth.login.mfa_code_label")}
              </label>
              <input
                id="login-mfa-code"
                name="mfa_code"
                type="text"
                autoFocus
                autoComplete="one-time-code"
                inputMode={useRecoveryCode ? "text" : "numeric"}
                enterKeyHint="done"
                placeholder={useRecoveryCode ? "XXXXX-XXXXX" : "123456"}
                value={mfaCode}
                onChange={(e) => setMfaCode(e.target.value)}
                className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 font-mono text-base tracking-widest text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
              />
            </div>

            <button
              type="submit"
              disabled={submitting}
              className="w-full rounded-lg bg-vp-accent px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-vp-accent-hover disabled:opacity-50"
            >
              {submitting ? t("auth.login.mfa_submitting") : t("auth.login.mfa_submit")}
            </button>

            <div className="flex flex-wrap items-center justify-between gap-2 text-xs">
              <button
                type="button"
                onClick={() => {
                  setUseRecoveryCode((prev) => !prev);
                  setMfaCode("");
                  setError(null);
                }}
                className="font-medium text-vp-accent hover:text-vp-accent-hover"
              >
                {useRecoveryCode
                  ? t("auth.login.use_authenticator")
                  : t("auth.login.use_recovery")}
              </button>
              <button
                type="button"
                onClick={handleBackToLogin}
                className="text-vp-muted hover:text-vp-text"
              >
                &larr; {t("auth.login.back_to_login")}
              </button>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
