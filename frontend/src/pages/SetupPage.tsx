import { useState, type FormEvent } from "react";
import { completeSetup } from "../api/auth";
import { ApiError } from "../api/client";
import { BrandLogo } from "../components/BrandLogo";
import type { AuthResponse } from "../types/auth";

interface SetupPageProps {
  onSuccess: (auth: AuthResponse) => void;
}

export function SetupPage({ onSuccess }: SetupPageProps) {
  const [setupToken, setSetupToken] = useState("");
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [confirmPassword, setConfirmPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);

    if (password.length < 12) {
      setError("Password must be at least 12 characters long.");
      return;
    }
    if (password !== confirmPassword) {
      setError("Passwords do not match.");
      return;
    }

    setSubmitting(true);
    try {
      const auth = await completeSetup({
        setup_token: setupToken.trim(),
        username: username.trim(),
        password,
      });
      onSuccess(auth);
    } catch (err) {
      if (err instanceof ApiError) {
        if (err.status === 429 && err.retryAfterSeconds) {
          setError(`${err.message} Retry in ${err.retryAfterSeconds}s.`);
        } else {
          setError(err.message);
        }
      } else {
        setError("Setup failed. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-lg flex-col justify-center px-6 py-10">
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 shadow-xl">
        <div className="mb-3">
          <BrandLogo size="md" />
        </div>
        <h1 className="text-xl font-semibold tracking-tight text-vp-text">Initial Setup</h1>
        <p className="mt-1 text-sm text-vp-muted">
          Create the first administrator account to secure your dashboard.
        </p>

        <div className="mt-5 rounded-xl border border-vp-accent/35 bg-vp-accent-soft p-4 text-xs leading-relaxed text-vp-text-secondary">
          Find the one-time setup token in your VoxelPod startup logs (for example via{" "}
          <code className="rounded bg-vp-surface-muted px-1.5 py-0.5 font-mono text-vp-text">
            docker logs voxelpod
          </code>
          ).
        </div>

        {error && (
          <div
            role="alert"
            aria-live="polite"
            className="mt-5 rounded-lg border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-5">
          <div>
            <label htmlFor="setup-token" className="block text-sm font-medium text-vp-text-secondary">
              One-Time Setup Token
            </label>
            <input
              id="setup-token"
              name="setup_token"
              type="text"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              enterKeyHint="next"
              required
              value={setupToken}
              onChange={(e) => setSetupToken(e.target.value)}
              className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 font-mono text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
              placeholder="Paste token from startup log"
            />
          </div>

          <div>
            <label htmlFor="setup-username" className="block text-sm font-medium text-vp-text-secondary">
              Admin Username
            </label>
            <input
              id="setup-username"
              name="username"
              type="text"
              autoComplete="username"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              enterKeyHint="next"
              minLength={3}
              maxLength={32}
              required
              aria-describedby="setup-username-hint"
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
            />
            <p id="setup-username-hint" className="mt-1 text-xs text-vp-muted">
              3-32 characters (letters, digits, ., _, -).
            </p>
          </div>

          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="setup-password" className="block text-sm font-medium text-vp-text-secondary">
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
              id="setup-password"
              name="new_password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              enterKeyHint="next"
              minLength={12}
              maxLength={128}
              required
              aria-describedby="setup-password-hint"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
            />
            <p id="setup-password-hint" className="mt-1 text-xs text-vp-muted">
              Minimum 12 characters. Password managers and pasting are supported.
            </p>
          </div>

          <div>
            <label
              htmlFor="setup-password-confirm"
              className="block text-sm font-medium text-vp-text-secondary"
            >
              Confirm Password
            </label>
            <input
              id="setup-password-confirm"
              name="confirm_password"
              type={showPassword ? "text" : "password"}
              autoComplete="new-password"
              enterKeyHint="done"
              minLength={12}
              maxLength={128}
              required
              value={confirmPassword}
              onChange={(e) => setConfirmPassword(e.target.value)}
              className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-vp-accent px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {submitting ? "Creating account..." : "Create administrator account"}
          </button>
        </form>
      </div>
    </main>
  );
}
