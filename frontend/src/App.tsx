import { useCallback, useEffect, useState } from "react";
import { fetchMe, fetchSetupStatus, logout, logoutAll } from "./api/auth";
import { fetchHealth } from "./api/health";
import { BrandLogo } from "./components/BrandLogo";
import { ThemeSwitcher } from "./components/ThemeSwitcher";
import { AuditLogPage } from "./pages/AuditLogPage";
import { DashboardPage } from "./pages/DashboardPage";
import { LoginPage } from "./pages/LoginPage";
import { ServerDetailPage } from "./pages/ServerDetailPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import type { AuthResponse, User } from "./types/auth";
import type { HealthResponse } from "./types/health";

type ViewState = "loading" | "setup" | "login" | "authenticated";
type AppRoute =
  | { page: "dashboard" }
  | { page: "audit"; serverId?: string }
  | { page: "settings" }
  | { page: "server"; serverId: string };

function parseRoute(pathname: string, search = ""): AppRoute {
  if (pathname === "/audit" || pathname === "/audit/") {
    const params = new URLSearchParams(search);
    const serverParam = params.get("server")?.trim() || undefined;
    return { page: "audit", serverId: serverParam };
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
          ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
          : "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30"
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
  const [route, setRoute] = useState(() =>
    parseRoute(window.location.pathname, window.location.search),
  );

  const navigate = useCallback((path: string) => {
    const current = `${window.location.pathname}${window.location.search}`;
    if (current !== path) {
      window.history.pushState({}, "", path);
    }
    const [pathname, query = ""] = path.split("?");
    setRoute(parseRoute(pathname, query ? `?${query}` : ""));
  }, []);

  useEffect(() => {
    function handlePopState() {
      setRoute(parseRoute(window.location.pathname, window.location.search));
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
      <div className="min-h-screen bg-vp-bg text-vp-text">
        <div className="flex justify-end px-4 pt-4 sm:px-6">
          <ThemeSwitcher compact />
        </div>
        <main className="mx-auto flex min-h-[calc(100vh-4rem)] max-w-md flex-col justify-center px-6 py-12 text-center">
          <p className="text-sm text-vp-muted">Loading VoxelPod...</p>
        </main>
      </div>
    );
  }

  if (view === "setup") {
    return (
      <div className="min-h-screen bg-vp-bg text-vp-text">
        <div className="flex justify-end px-4 pt-4 sm:px-6">
          <ThemeSwitcher compact />
        </div>
        <SetupPage onSuccess={handleAuthenticated} />
      </div>
    );
  }

  if (view === "login") {
    return (
      <div className="min-h-screen bg-vp-bg text-vp-text">
        <div className="flex justify-end px-4 pt-4 sm:px-6">
          <ThemeSwitcher compact />
        </div>
        {bootError && (
          <div className="mx-auto max-w-md px-6 pt-6">
            <div
              role="alert"
              className="rounded-lg border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
            >
              {bootError}
            </div>
          </div>
        )}
        <LoginPage onSuccess={handleAuthenticated} />
      </div>
    );
  }

  const systemOk = Boolean(health?.status === "ok" && health?.docker_proxy_ok && health?.database.ok);

  return (
    <div className="min-h-screen bg-vp-bg text-vp-text">
      <header className="border-b border-vp-border bg-vp-surface/90 backdrop-blur-sm">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-3 px-4 py-3 sm:px-6">
          <div className="flex flex-wrap items-center gap-3 sm:gap-4">
            <button
              type="button"
              onClick={() => navigate("/")}
              className="rounded-lg focus:outline-none focus-visible:ring-2 focus-visible:ring-vp-accent"
            >
              <BrandLogo size="sm" />
            </button>
            <nav aria-label="Primary navigation" className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => navigate("/")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "dashboard" || route.page === "server"
                    ? "bg-vp-accent text-white"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                Servers
              </button>
              <button
                type="button"
                onClick={() => navigate("/audit")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "audit"
                    ? "bg-vp-accent text-white"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                Audit Log
              </button>
              <button
                type="button"
                onClick={() => navigate("/settings")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "settings"
                    ? "bg-vp-accent text-white"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                Settings
              </button>
            </nav>
            {health && (
              <button
                type="button"
                onClick={() => setHealthOpen((prev) => !prev)}
                className="inline-flex items-center gap-2 rounded-full border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs text-vp-text-secondary hover:border-vp-accent/50"
              >
                <StatusBadge
                  ok={systemOk}
                  label={
                    health.docker_proxy_ok
                      ? "Docker Proxy OK"
                      : "Docker Proxy Unreachable"
                  }
                />
                <span className="text-vp-muted">v{health.version}</span>
              </button>
            )}
          </div>

          <div className="flex flex-wrap items-center gap-2.5">
            <ThemeSwitcher compact />
            <span className="text-xs text-vp-muted">
              Signed in as <strong className="text-vp-text">{user?.username}</strong>
            </span>
            <button
              type="button"
              onClick={() => void handleLogout(false)}
              disabled={signingOut}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
            >
              Sign out
            </button>
            <button
              type="button"
              onClick={() => void handleLogout(true)}
              disabled={signingOut}
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-50 dark:text-rose-200"
            >
              Sign out all devices
            </button>
          </div>
        </div>

        {healthOpen && health && (
          <div className="border-t border-vp-border bg-vp-surface-muted/70 px-4 py-2.5 sm:px-6">
            <div className="mx-auto flex max-w-6xl flex-wrap items-center gap-4 text-xs text-vp-text-secondary">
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
          <DashboardPage
            onOpenServer={(id) => navigate(`/servers/${id}`)}
            onOpenSettings={() => navigate("/settings")}
          />
        ) : route.page === "audit" ? (
          <AuditLogPage
            initialServerId={route.serverId}
            onOpenServer={(id) => navigate(`/servers/${id}`)}
            onOpenSettings={() => navigate("/settings")}
          />
        ) : route.page === "settings" ? (
          <SettingsPage />
        ) : (
          <ServerDetailPage
            serverId={route.serverId}
            onBack={() => navigate("/")}
            onOpenAudit={(id) => navigate(`/audit?server=${encodeURIComponent(id)}`)}
          />
        )}
      </main>
    </div>
  );
}
