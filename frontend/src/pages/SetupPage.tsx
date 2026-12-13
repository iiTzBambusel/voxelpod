import { useState, type FormEvent } from "react";
import { completeSetup } from "../api/auth";
import { ApiError } from "../api/client";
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
    <main className="mx-auto flex min-h-screen max-w-lg flex-col justify-center px-6 py-12">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 shadow-xl">
        <h1 className="text-2xl font-semibold tracking-tight text-white">
          VoxelPod Initial Setup
        </h1>
        <p className="mt-1 text-sm text-slate-400">
          Create the first administrator account to secure your dashboard.
        </p>

        <div className="mt-5 rounded-xl border border-sky-500/30 bg-sky-500/10 p-4 text-xs leading-relaxed text-sky-200">
          Find the one-time setup token in your VoxelPod startup logs (for example via{" "}
          <code className="rounded bg-slate-950/70 px-1.5 py-0.5 font-mono text-sky-100">
            docker logs voxelpod
          </code>
          ).
        </div>

        {error && (
          <div
            role="alert"
            aria-live="polite"
            className="mt-5 rounded-lg border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200"
          >
            {error}
          </div>
        )}

        <form onSubmit={(e) => void handleSubmit(e)} className="mt-6 space-y-5">
          <div>
            <label htmlFor="setup-token" className="block text-sm font-medium text-slate-200">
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
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 font-mono text-base text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
              placeholder="Paste token from startup log"
            />
          </div>

          <div>
            <label htmlFor="setup-username" className="block text-sm font-medium text-slate-200">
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
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 text-base text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            />
            <p id="setup-username-hint" className="mt-1 text-xs text-slate-400">
              3-32 characters (letters, digits, ., _, -).
            </p>
          </div>

          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="setup-password" className="block text-sm font-medium text-slate-200">
                Password
              </label>
              <button
                type="button"
                aria-pressed={showPassword}
                onClick={() => setShowPassword((prev) => !prev)}
                className="text-xs font-medium text-slate-400 hover:text-slate-200"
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
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 text-base text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            />
            <p id="setup-password-hint" className="mt-1 text-xs text-slate-400">
              Minimum 12 characters. Password managers and pasting are supported.
            </p>
          </div>

          <div>
            <label
              htmlFor="setup-password-confirm"
              className="block text-sm font-medium text-slate-200"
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
              className="mt-1.5 block w-full rounded-lg border border-slate-700 bg-slate-950/80 px-3.5 py-2.5 text-base text-white placeholder-slate-500 focus:border-emerald-500 focus:outline-none focus:ring-1 focus:ring-emerald-500"
            />
          </div>

          <button
            type="submit"
            disabled={submitting}
            className="w-full rounded-lg bg-emerald-600 px-4 py-2.5 text-sm font-semibold text-white transition hover:bg-emerald-500 disabled:opacity-50"
          >
            {submitting ? "Creating account..." : "Create administrator account"}
          </button>
        </form>
      </div>
    </main>
  );
}
