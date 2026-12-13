import { useCallback, useEffect, useState } from "react";
import { fetchMe, fetchSetupStatus, logout, logoutAll } from "./api/auth";
import { fetchHealth } from "./api/health";
import { LoginPage } from "./pages/LoginPage";
import { SetupPage } from "./pages/SetupPage";
import type { AuthResponse, User } from "./types/auth";
import type { HealthResponse } from "./types/health";

type ViewState = "loading" | "setup" | "login" | "authenticated";

function StatusBadge({ ok, label }: { ok: boolean; label: string }) {
  return (
    <span
      className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
        ok
          ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
          : "bg-amber-500/15 text-amber-300 ring-1 ring-amber-500/30"
      }`}
    >
      {label}
    </span>
  );
}

export default function App() {
  const [view, setView] = useState<ViewState>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [healthError, setHealthError] = useState<string | null>(null);
  const [healthLoading, setHealthLoading] = useState<boolean>(false);
  const [signingOut, setSigningOut] = useState<boolean>(false);

  const loadHealth = useCallback(async () => {
    setHealthLoading(true);
    setHealthError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setHealthError(err instanceof Error ? err.message : "Failed to load health status");
    } finally {
      setHealthLoading(false);
    }
  }, []);

  const bootstrapAuth = useCallback(async () => {
    setBootError(null);
    try {
      const status = await fetchSetupStatus();
      if (status.setup_required) {
        setUser(null);
        setView("setup");
        return;
      }
      try {
        const me = await fetchMe();
        setUser(me.user);
        setView("authenticated");
      } catch {
        setUser(null);
        setView("login");
      }
    } catch (err) {
      setBootError(err instanceof Error ? err.message : "Failed to connect to VoxelPod backend");
      setView("login");
    }
  }, []);

  useEffect(() => {
    void bootstrapAuth();
  }, [bootstrapAuth]);

  useEffect(() => {
    if (view === "authenticated") {
      void loadHealth();
    }
  }, [view, loadHealth]);

  function handleAuthenticated(auth: AuthResponse) {
    setUser(auth.user);
    setBootError(null);
    setView("authenticated");
  }

  async function handleLogout(allDevices: boolean) {
    setSigningOut(true);
    try {
      if (allDevices) {
        await logoutAll();
      } else {
        await logout();
      }
    } finally {
      setUser(null);
      setHealth(null);
      setSigningOut(false);
      setView("login");
    }
  }

  if (view === "loading") {
    return (
      <main className="mx-auto flex min-h-screen max-w-md flex-col justify-center px-6 py-12 text-center">
        <p className="text-sm text-slate-400">Loading VoxelPod...</p>
      </main>
    );
  }

  if (view === "setup") {
    return <SetupPage onSuccess={handleAuthenticated} />;
  }

  if (view === "login") {
    return (
      <>
        {bootError && (
          <div className="mx-auto max-w-md px-6 pt-6">
            <div
              role="alert"
              className="rounded-lg border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200"
            >
              {bootError}
            </div>
          </div>
        )}
        <LoginPage onSuccess={handleAuthenticated} />
      </>
    );
  }

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center px-6 py-12">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 shadow-xl">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">VoxelPod</h1>
            <p className="mt-1 text-sm text-slate-400">
              Minecraft Server Dashboard — Signed in as{" "}
              <span className="font-medium text-slate-200">{user?.username}</span>
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <button
              type="button"
              onClick={() => void loadHealth()}
              disabled={healthLoading}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
            >
              {healthLoading ? "Checking..." : "Refresh"}
            </button>
            <button
              type="button"
              onClick={() => void handleLogout(false)}
              disabled={signingOut}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
            >
              Sign out
            </button>
            <button
              type="button"
              onClick={() => void handleLogout(true)}
              disabled={signingOut}
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3.5 py-2 text-sm font-medium text-rose-200 transition hover:bg-rose-500/20 disabled:opacity-50"
            >
              Sign out all devices
            </button>
          </div>
        </div>

        {healthError && (
          <div className="mt-6 rounded-lg border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200">
            {healthError}
          </div>
        )}

        {health && (
          <dl className="mt-6 grid gap-4 sm:grid-cols-2">
            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Backend</dt>
              <dd className="mt-2 flex items-center justify-between">
                <span className="font-mono text-sm text-slate-200">v{health.version}</span>
                <StatusBadge ok={health.status === "ok"} label={health.status} />
              </dd>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4">
              <dt className="text-xs uppercase tracking-wider text-slate-400">Docker Proxy</dt>
              <dd className="mt-2 flex items-center justify-between">
                <span className="text-sm text-slate-200">wollomatic/socket-proxy</span>
                <StatusBadge
                  ok={health.docker_proxy_ok}
                  label={health.docker_proxy_ok ? "connected" : "unreachable"}
                />
              </dd>
            </div>

            <div className="rounded-xl border border-slate-800 bg-slate-950/60 p-4 sm:col-span-2">
              <dt className="text-xs uppercase tracking-wider text-slate-400">SQLite Database</dt>
              <dd className="mt-2 flex flex-wrap items-center gap-3 text-sm text-slate-200">
                <StatusBadge
                  ok={health.database.ok}
                  label={health.database.ok ? "ready" : "error"}
                />
                <span className="font-mono text-xs text-slate-300">
                  journal_mode={health.database.journal_mode}
                </span>
                <span className="font-mono text-xs text-slate-300">
                  foreign_keys={String(health.database.foreign_keys)}
                </span>
                <span className="font-mono text-xs text-slate-300">
                  busy_timeout={health.database.busy_timeout_ms}ms
                </span>
              </dd>
            </div>
          </dl>
        )}
      </div>
    </main>
  );
}
