import { useCallback, useEffect, useState } from "react";
import { fetchMe, fetchSetupStatus, logout, logoutAll } from "./api/auth";
import { fetchHealth } from "./api/health";
import { fetchUpdateStatus } from "./api/updates";
import { BrandLogo } from "./components/BrandLogo";
import { LanguageSwitcher } from "./components/LanguageSwitcher";
import { ThemeSwitcher } from "./components/ThemeSwitcher";
import { UpdateModal } from "./components/UpdateModal";
import { UserMenu } from "./components/UserMenu";
import { translateApiError } from "./i18n/apiErrors";
import type { TranslateFn } from "./i18n/index";
import { useI18n } from "./i18n/I18nContext";
import { AuditLogPage } from "./pages/AuditLogPage";
import { DashboardPage } from "./pages/DashboardPage";
import { DocsPage } from "./pages/DocsPage";
import { LoginPage } from "./pages/LoginPage";
import { ServerDetailPage } from "./pages/ServerDetailPage";
import { SettingsPage } from "./pages/SettingsPage";
import { SetupPage } from "./pages/SetupPage";
import { SystemWebhooksPage } from "./pages/SystemWebhooksPage";
import type { AuthResponse, User } from "./types/auth";
import type { HealthResponse } from "./types/health";
import type { UpdateCheckResponse } from "./types/updates";

type ViewState = "loading" | "setup" | "login" | "authenticated";
type AppRoute =
  | { page: "dashboard" }
  | { page: "audit"; serverId?: string }
  | { page: "settings" }
  | { page: "webhooks" }
  | { page: "docs"; slug?: string; hash?: string }
  | { page: "server"; serverId: string };

function parseRoute(pathname: string, search = "", hash = ""): AppRoute {
  if (pathname === "/audit" || pathname === "/audit/") {
    const params = new URLSearchParams(search);
    const serverParam = params.get("server")?.trim() || undefined;
    return { page: "audit", serverId: serverParam };
  }
  if (pathname === "/settings" || pathname === "/settings/") {
    return { page: "settings" };
  }
  if (pathname === "/webhooks" || pathname === "/webhooks/") {
    return { page: "webhooks" };
  }
  if (pathname === "/docs" || pathname === "/docs/") {
    const cleanHash = hash.replace(/^#/, "").trim() || undefined;
    return { page: "docs", hash: cleanHash };
  }
  const docsMatch = /^\/docs\/([a-z0-9-]+)\/?$/.exec(pathname);
  if (docsMatch) {
    const cleanHash = hash.replace(/^#/, "").trim() || undefined;
    return { page: "docs", slug: docsMatch[1], hash: cleanHash };
  }
  const match = /^\/servers\/([a-z0-9][a-z0-9_-]{2,47})\/?$/.exec(pathname);
  if (match) {
    return { page: "server", serverId: match[1] };
  }
  return { page: "dashboard" };
}

function getBackLabel(path: string | null, t: TranslateFn): string {
  if (path?.startsWith("/servers/")) return t("common.nav.back_to_server");
  if (path?.startsWith("/audit")) return t("common.nav.back_to_audit");
  if (path?.startsWith("/settings")) return t("common.nav.back_to_settings");
  if (path?.startsWith("/webhooks")) return t("common.nav.back_to_webhooks");
  return t("common.nav.back_to_servers");
}

export default function App() {
  const { t } = useI18n();
  const [view, setView] = useState<ViewState>("loading");
  const [user, setUser] = useState<User | null>(null);
  const [bootError, setBootError] = useState<string | null>(null);

  const [health, setHealth] = useState<HealthResponse | null>(null);
  const [updateStatus, setUpdateStatus] = useState<UpdateCheckResponse | null>(null);
  const [checkingUpdates, setCheckingUpdates] = useState(false);
  const [updateModalOpen, setUpdateModalOpen] = useState(false);
  const [signingOut, setSigningOut] = useState(false);
  const [route, setRoute] = useState(() =>
    parseRoute(window.location.pathname, window.location.search, window.location.hash),
  );
  const [previousNonSettingsPath, setPreviousNonSettingsPath] = useState<string | null>(null);
  const [docsReturnPath, setDocsReturnPath] = useState<string | null>(null);

  const navigate = useCallback((path: string, options?: { fromHelpLink?: boolean }) => {
    const currentPath = window.location.pathname;
    const current = `${currentPath}${window.location.search}${window.location.hash}`;
    const hashIdx = path.indexOf("#");
    const pathWithoutHash = hashIdx >= 0 ? path.slice(0, hashIdx) : path;
    const hashPart = hashIdx >= 0 ? path.slice(hashIdx) : "";
    const [pathname, query = ""] = pathWithoutHash.split("?");

    if (
      (pathname === "/settings" ||
        pathname === "/settings/" ||
        pathname === "/webhooks" ||
        pathname === "/webhooks/") &&
      currentPath !== "/settings" &&
      currentPath !== "/settings/" &&
      currentPath !== "/webhooks" &&
      currentPath !== "/webhooks/"
    ) {
      setPreviousNonSettingsPath(current);
    }

    if (pathname === "/docs" || pathname.startsWith("/docs/")) {
      if (options?.fromHelpLink && currentPath !== "/docs" && !currentPath.startsWith("/docs/")) {
        setDocsReturnPath(current);
      } else if (!options?.fromHelpLink && currentPath !== "/docs" && !currentPath.startsWith("/docs/")) {
        setDocsReturnPath(null);
      }
    } else {
      setDocsReturnPath(null);
    }

    if (current !== path) {
      window.history.pushState({}, "", path);
    }
    setRoute(parseRoute(pathname, query ? `?${query}` : "", hashPart));
  }, []);

  useEffect(() => {
    function handlePopState() {
      setRoute(parseRoute(window.location.pathname, window.location.search, window.location.hash));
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

  const loadUpdates = useCallback(async (refresh = false) => {
    setCheckingUpdates(true);
    try {
      const data = await fetchUpdateStatus(refresh);
      setUpdateStatus(data);
    } catch {
      // Keep previous update status silently when offline
    } finally {
      setCheckingUpdates(false);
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
      setBootError(translateApiError(err, t, "common.app.backend_connect_failed"));
      setView("login");
    }
  }, [t]);

  useEffect(() => {
    void bootstrapAuth();
  }, [bootstrapAuth]);

  useEffect(() => {
    if (view !== "authenticated") {
      return;
    }
    void loadHealth();
    void loadUpdates(false);
    const intervalId = window.setInterval(() => {
      void loadUpdates(false);
    }, 10 * 60 * 1000);
    return () => window.clearInterval(intervalId);
  }, [view, loadHealth, loadUpdates]);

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
      setUpdateStatus(null);
      setUpdateModalOpen(false);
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
          <p className="text-sm text-vp-muted">{t("common.app.loading")}</p>
        </main>
      </div>
    );
  }

  if (view === "setup") {
    return (
      <div className="min-h-screen bg-vp-bg text-vp-text">
        <div className="flex items-center justify-end gap-2 px-4 pt-4 sm:px-6">
          <LanguageSwitcher compact />
          <ThemeSwitcher compact />
        </div>
        <SetupPage onSuccess={handleAuthenticated} />
      </div>
    );
  }

  if (view === "login") {
    return (
      <div className="min-h-screen bg-vp-bg text-vp-text">
        <div className="flex items-center justify-end gap-2 px-4 pt-4 sm:px-6">
          <LanguageSwitcher compact />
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

  const hasUpdate = Boolean(updateStatus?.update_available && updateStatus.latest_version);

  return (
    <div className="flex min-h-screen flex-col bg-vp-bg text-vp-text">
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
            <nav aria-label={t("common.nav.primary_aria")} className="flex items-center gap-1">
              <button
                type="button"
                onClick={() => navigate("/")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "dashboard" || route.page === "server"
                    ? "bg-vp-accent text-white"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                {t("common.nav.servers")}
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
                {t("common.nav.audit_log")}
              </button>
              <button
                type="button"
                onClick={() => navigate("/docs")}
                className={`rounded-lg px-2.5 py-1 text-xs font-medium transition ${
                  route.page === "docs"
                    ? "bg-vp-accent text-white"
                    : "text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                }`}
              >
                {t("common.nav.help_docs")}
              </button>
            </nav>
          </div>

          <div className="flex items-center gap-3">
            {hasUpdate && updateStatus?.latest_version && (
              <button
                type="button"
                onClick={() => setUpdateModalOpen(true)}
                className="inline-flex items-center gap-1.5 rounded-lg px-2.5 py-1 text-xs transition hover:bg-rose-500/10"
              >
                <span className="font-semibold text-rose-600 dark:text-rose-400">
                  {t("common.app.update_available_badge")}
                </span>
                <span className="font-mono text-vp-text-secondary">
                  {t("common.app.update_version", { version: updateStatus.latest_version })}
                </span>
              </button>
            )}

            <UserMenu
              username={user?.username ?? "Admin"}
              signingOut={signingOut}
              isSettingsActive={route.page === "settings"}
              isWebhooksActive={route.page === "webhooks"}
              onOpenSettings={() => navigate("/settings")}
              onOpenWebhooks={() => navigate("/webhooks")}
              onLogout={(allDevices) => void handleLogout(allDevices)}
            />
          </div>
        </div>
      </header>

      <main className="mx-auto w-full max-w-6xl flex-1 px-4 py-6 sm:px-6">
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
          <SettingsPage
            username={user?.username ?? "Admin"}
            health={health}
            updateStatus={updateStatus}
            checkingUpdates={checkingUpdates}
            onRefreshHealth={() => void loadHealth()}
            onCheckUpdates={() => void loadUpdates(true)}
            onOpenUpdateModal={() => setUpdateModalOpen(true)}
            onOpenDocs={(docPath) => navigate(docPath, { fromHelpLink: true })}
            backLabel={getBackLabel(previousNonSettingsPath, t)}
            onBack={() => navigate(previousNonSettingsPath ?? "/")}
          />
        ) : route.page === "webhooks" ? (
          <SystemWebhooksPage
            backLabel={getBackLabel(previousNonSettingsPath, t)}
            onBack={() => navigate(previousNonSettingsPath ?? "/")}
            onOpenDocs={(docPath) => navigate(docPath, { fromHelpLink: true })}
          />
        ) : route.page === "docs" ? (
          <DocsPage
            slug={route.slug}
            hash={route.hash}
            onNavigate={(docPath) => navigate(docPath)}
            backLabel={docsReturnPath ? getBackLabel(docsReturnPath, t) : undefined}
            onBack={docsReturnPath ? () => navigate(docsReturnPath) : undefined}
          />
        ) : (
          <ServerDetailPage
            serverId={route.serverId}
            onBack={() => navigate("/")}
            onOpenAudit={(id) => navigate(`/audit?server=${encodeURIComponent(id)}`)}
            onOpenDocs={(docPath) => navigate(docPath, { fromHelpLink: true })}
            onOpenSettings={() => navigate("/settings")}
          />
        )}
      </main>

      <footer className="mt-auto border-t border-vp-border/70 bg-vp-surface/50 px-4 py-3 sm:px-6">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 text-xs text-vp-muted">
          <div className="flex flex-wrap items-center gap-3">
            <span>VoxelPod {health ? `v${health.version}` : ""}</span>
            <button
              type="button"
              onClick={() => navigate("/docs")}
              className="text-vp-muted underline-offset-2 transition hover:text-vp-text hover:underline"
            >
              {t("common.nav.help_docs")}
            </button>
            {hasUpdate && updateStatus?.latest_version && (
              <button
                type="button"
                onClick={() => setUpdateModalOpen(true)}
                className="font-medium text-vp-accent underline hover:text-vp-accent-hover"
              >
                {t("common.app.footer_update_available", { version: updateStatus.latest_version })}
              </button>
            )}
          </div>

          {health && (
            <button
              type="button"
              onClick={() => navigate("/settings")}
              className="inline-flex items-center gap-2 rounded-full px-2 py-0.5 text-xs text-vp-text-secondary transition hover:bg-vp-elevated"
            >
              <span
                aria-hidden="true"
                className={`h-2 w-2 rounded-full ${
                  health.docker_proxy_ok ? "bg-emerald-500" : "bg-amber-500"
                }`}
              />
              <span>
                {health.docker_proxy_ok
                  ? t("common.app.docker_proxy_ok")
                  : t("common.app.docker_proxy_unreachable")}
              </span>
            </button>
          )}
        </div>
      </footer>

      {updateStatus && (
        <UpdateModal
          open={updateModalOpen}
          updateStatus={updateStatus}
          onClose={() => setUpdateModalOpen(false)}
        />
      )}
    </div>
  );
}
