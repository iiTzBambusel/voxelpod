import { useCallback, useEffect, useState } from "react";
import { fetchMe, fetchSetupStatus, logout, logoutAll } from "./api/auth";
import { fetchHealth } from "./api/health";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { ModpacksPage } from "./pages/ModpacksPage";
import { ServerDetailPage } from "./pages/ServerDetailPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import type { AuthResponse, User } from "./types/auth";
import type { HealthResponse } from "./types/health";

type ViewState = "loading" | "setup" | "login" | "authenticated";
type AppRoute =
  | { page: "dashboard" }
  | { page: "modpacks" }
  | { page: "settings" }
  | { page: "server"; serverId: string };

function parseRoute(pathname: string): AppRoute {
  if (pathname === "/modpacks" || pathname === "/modpacks/") {
    return { page: "modpacks" };
  }
  if (pathname === "/settings" || pathname === "/settings/") {
    return { page: "settings" };
  }
  const match = /^\/servers\/([a-z0-9][a-z0-9_-]{2,47})\/?$/.exec(pathname);
  if (match) {
    return { page: "server", serverId: match[1] };
  }
  return { page: "dashboard" };
}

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
  const [healthOpen, setHealthOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [route, setRoute] = useState(() => parseRoute(window.location.pathname));

  const navigate = useCallback((path: string) => {
    if (window.location.pathname !== path) {
      window.history.pushState({}, "", path);
    }
    setRoute(parseRoute(path));
  }, []);

  useEffect(() => {
    function handlePopState() {
      setRoute(parseRoute(window.location.pathname));
    }
    window.addEventListener("popstate", handlePopState);
    return () => window.removeEventListener("popstate", handlePopState);
  }, []);

  const loadHealth = useCallback(async () => {
    try {
      const data = await fetchHealth();
      setHealth(data);
    } catch {
      setHealth(null);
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

  const systemOk = Boolean(health?.status === "ok" && health?.docker_proxy_ok && health?.database.ok);

  return (
    <div className="min-h-screen bg-slate-950 text-slate-100">
      <header className="border-b border-slate-800 bg-slate-900/70">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-4 px-4 py-3.5 sm:px-6">
          <div className="flex items-center gap-4">
            <button
              type="button"
              onClick={() => navigate("/")}
              className="text-lg font-semibold tracking-tight text-white hover:text-emerald-300"
            >
              VoxelPod
            </button>
            <nav aria-label="Primary navigation" className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => navigate("/")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "dashboard" || route.page === "server"
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                Servers
              </button>
              <button
                type="button"
                onClick={() => navigate("/modpacks")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "modpacks"
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                Modpacks
              </button>
              <button
                type="button"
                onClick={() => navigate("/settings")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "settings"
                    ? "bg-slate-800 text-white"
                    : "text-slate-400 hover:bg-slate-800/60 hover:text-slate-200"
                }`}
              >
                Settings
              </button>
            </nav>
            {health && (
              <button
                type="button"
                onClick={() => setHealthOpen((prev) => !prev)}
                className="inline-flex items-center gap-2 rounded-full border border-slate-800 bg-slate-950/70 px-2.5 py-1 text-xs text-slate-300 hover:border-slate-700"
              >
                <StatusBadge
                  ok={systemOk}
                  label={
                    health.docker_proxy_ok
                      ? "Docker Proxy OK"
                      : "Docker Proxy Unreachable"
                  }
                />
                <span className="text-slate-500">v{health.version}</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <span className="text-xs text-slate-400">
              Signed in as <strong className="text-slate-200">{user?.username}</strong>
            </span>
            <button
              type="button"
              onClick={() => void handleLogout(false)}
              disabled={signingOut}
              className="rounded-lg border border-slate-700 bg-slate-800 px-3 py-1.5 text-xs font-medium text-slate-200 hover:bg-slate-700 disabled:opacity-50"
            >
              Sign out
            </button>
            <button
              type="button"
              onClick={() => void handleLogout(true)}
              disabled={signingOut}
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
            >
              Sign out all devices
            </button>
          </div>
        </div>

        {healthOpen && health && (
          <div className="border-t border-slate-800 bg-slate-950/60 px-4 py-2.5 sm:px-6">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 text-xs text-slate-300">
              <span>Backend: {health.status}</span>
              <span>Docker Proxy: {health.docker_proxy_ok ? "connected" : "unreachable"}</span>
              <span>
                SQLite: {health.database.ok ? "ready" : "error"} (journal=
                {health.database.journal_mode}, fk={String(health.database.foreign_keys)})
              </span>
            </div>
          </div>
        )}
      </header>

      <main className="mx-auto max-w-6xl px-4 py-6 sm:px-6">
        {route.page === "dashboard" ? (
          <DashboardPage onOpenServer={(id) => navigate(`/servers/${id}`)} />
        ) : route.page === "modpacks" ? (
          <ModpacksPage
            onOpenSettings={() => navigate("/settings")}
            onDeployedServer={(srv) => navigate(`/servers/${srv.id}`)}
          />
        ) : route.page === "settings" ? (
          <SettingsPage />
        ) : (
          <ServerDetailPage serverId={route.serverId} onBack={() => navigate("/")} />
        )}
      </main>
    </div>
  );
}
