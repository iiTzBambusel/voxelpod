import { useState, type FormEvent } from "react";
import { login } from "../api/auth";
import { ApiError } from "../api/client";
import { BrandLogo } from "../components/BrandLogo";
import type { AuthResponse } from "../types/auth";

interface LoginPageProps {
  onSuccess: (auth: AuthResponse) => void;
}

export function LoginPage({ onSuccess }: LoginPageProps) {
  const [username, setUsername] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [submitting, setSubmitting] = useState(false);

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    setError(null);
    setSubmitting(true);

    try {
      const auth = await login({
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
        setError("Sign in failed. Please try again.");
      }
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <main className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-md flex-col justify-center px-6 py-10">
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 shadow-xl">
        <div className="mb-4">
          <BrandLogo size="md" />
        </div>
        <h1 className="sr-only">VoxelPod Sign In</h1>
        <p className="text-sm text-vp-muted">Sign in to manage your Minecraft servers.</p>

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
            <label htmlFor="login-username" className="block text-sm font-medium text-vp-text-secondary">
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
              required
              value={username}
              onChange={(e) => setUsername(e.target.value)}
              className="mt-1.5 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3.5 py-2.5 text-base text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none focus:ring-1 focus:ring-vp-accent"
            />
          </div>

          <div>
            <div className="flex items-center justify-between">
              <label htmlFor="login-password" className="block text-sm font-medium text-vp-text-secondary">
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
              required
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
      </div>
    </main>
  );
}
