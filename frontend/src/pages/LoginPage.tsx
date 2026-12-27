import { useState, type FormEvent } from "react";
import { login, verifyMfaLogin } from "../api/auth";
import { ApiError } from "../api/client";
import { BrandLogo } from "../components/BrandLogo";
import type { AuthResponse } from "../types/auth";
import { isValidRecoveryCode, isValidTotpCode } from "../utils/mfa";

interface LoginPageProps {
  onSuccess: (auth: AuthResponse) => void;
}

export function LoginPage({ onSuccess }: LoginPageProps) {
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
      setError("Please enter both username and password.");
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
      if (err instanceof ApiError) {
        if (err.status === 429 && err.retryAfterSeconds) {
          setError(`${err.message} Retry in ${err.retryAfterSeconds}s.`);
        } else {
          setError(err.message);
        }
      } else {
        setError("Sign in failed. Please try again.");
      }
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
        setError("Enter a valid recovery code (e.g. XXXXX-XXXXX).");
        return;
      }
    } else if (!isValidTotpCode(mfaCode)) {
      setError("Enter the 6-digit code from your authenticator app.");
      return;
    }

    setError(null);
    setSubmitting(true);

    try {
      const auth = await verifyMfaLogin(mfaToken, mfaCode.trim());
      onSuccess(auth);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 429 && err.retryAfterSeconds) {
          setError(`${err.message} Retry in ${err.retryAfterSeconds}s.`);
        } else {
          setError(err.message);
        }
      } else {
        setError("Two-factor verification failed. Please try again.");
      }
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
          {mfaToken ? "VoxelPod Two-Factor Verification" : "VoxelPod Sign In"}
        </h1>
        <p className="text-sm text-vp-muted">
          {mfaToken
            ? useRecoveryCode
              ? "Enter one of your single-use recovery codes to sign in."
              : "Enter the 6-digit verification code from your authenticator app."
            : "Sign in to manage your Minecraft servers."}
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
                Username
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
                  Password
                </label>
                <button
                  type="button"
                  aria-pressed={showPassword}
                  onClick={() => setShowPassword((prev) => !prev)}
                  className="text-xs font-medium text-vp-muted hover:text-vp-text"
                >
                  {showPassword ? "Hide password" : "Show password"}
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
              {submitting ? "Signing in..." : "Sign in"}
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
                {useRecoveryCode ? "Recovery Code" : "Authenticator Code"}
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
              {submitting ? "Verifying..." : "Verify & Sign in"}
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
                {useRecoveryCode ? "Use an authenticator code" : "Use a recovery code"}
              </button>
              <button
                type="button"
                onClick={handleBackToLogin}
                className="text-vp-muted hover:text-vp-text"
              >
                &larr; Back to sign in
              </button>
            </div>
          </form>
        )}
      </div>
    </main>
  );
}
