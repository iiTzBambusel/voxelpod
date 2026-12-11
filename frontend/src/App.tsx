import { useCallback, useEffect, useState } from "react";
import { fetchHealth } from "./api/health";
import type { HealthResponse } from "./types/health";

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
  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [loading, setLoading] = useState<boolean>(true);

  const loadHealth = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch (err) {
      setError(err instanceof Error ? err.message : "Failed to load health status");
    } finally {
      setLoading(false);
    }
  }, []);

  useEffect(() => {
    void loadHealth();
  }, [loadHealth]);

  return (
    <main className="mx-auto flex min-h-screen max-w-3xl flex-col justify-center px-6 py-12">
      <div className="rounded-2xl border border-slate-800 bg-slate-900/70 p-8 shadow-xl">
        <div className="flex items-center justify-between gap-4">
          <div>
            <h1 className="text-2xl font-semibold tracking-tight text-white">VoxelPod</h1>
            <p className="mt-1 text-sm text-slate-400">
              Minecraft Server Dashboard — System Health
            </p>
          </div>
          <button
            type="button"
            onClick={() => void loadHealth()}
            disabled={loading}
            className="rounded-lg border border-slate-700 bg-slate-800 px-3.5 py-2 text-sm font-medium text-slate-200 transition hover:bg-slate-700 disabled:opacity-50"
          >
            {loading ? "Checking..." : "Refresh"}
          </button>
        </div>

        {error && (
          <div className="mt-6 rounded-lg border border-rose-500/30 bg-rose-500/10 p-4 text-sm text-rose-200">
            {error}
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
