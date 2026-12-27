import { useEffect, useRef, useState, type FormEvent } from "react";
import { getMfaStatus } from "../api/auth";
import { ApiError } from "../api/client";
import {
  SYSTEM_LOGS_DOWNLOAD_URL,
  deleteCurseForgeKey,
  getAuditSettings,
  getCurseForgeSettings,
  getSystemLogStatus,
  saveCurseForgeKey,
  updateAuditSettings,
  updateSystemLogRetention,
  type SystemLogStatus,
} from "../api/settings";
import { HelpLink } from "../components/HelpLink";
import { MfaManageModal } from "../components/MfaManageModal";
import { MfaSetupModal } from "../components/MfaSetupModal";
import { ThemeSwitcher } from "../components/ThemeSwitcher";
import type { AuditSettingsOut } from "../types/audit";
import type { MfaStatusResponse } from "../types/auth";
import type { HealthResponse } from "../types/health";
import type { CurseForgeSettingsStatus } from "../types/modpack";
import type { UpdateCheckResponse } from "../types/updates";
import { formatBytes } from "../utils/format";

interface SettingsPageProps {
  username?: string;
  health?: HealthResponse | null;
  updateStatus?: UpdateCheckResponse | null;
  checkingUpdates?: boolean;
  onRefreshHealth?: () => void;
  onCheckUpdates?: () => void;
  onOpenUpdateModal?: () => void;
  onOpenDocs?: (path: string) => void;
  backLabel?: string;
  onBack?: () => void;
}

type SettingsCategoryId = "general" | "security" | "integrations" | "logs" | "system";

const SETTINGS_CATEGORIES: ReadonlyArray<{ id: SettingsCategoryId; label: string }> = [
  { id: "general", label: "General" },
  { id: "security", label: "Security" },
  { id: "integrations", label: "Integrations" },
  { id: "logs", label: "Logs & Audit" },
  { id: "system", label: "System & Updates" },
];

export function SettingsPage({
  username = "Admin",
  health = null,
  updateStatus = null,
  checkingUpdates = false,
  onRefreshHealth,
  onCheckUpdates,
  onOpenUpdateModal,
  onOpenDocs,
  backLabel = "Back to Servers",
  onBack,
}: SettingsPageProps) {
  const [status, setStatus] = useState<CurseForgeSettingsStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [apiKey, setApiKey] = useState("");
  const [verify, setVerify] = useState(true);
  const [saving, setSaving] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  const [auditSettings, setAuditSettings] = useState<AuditSettingsOut | null>(null);
  const [retentionInput, setRetentionInput] = useState("");
  const [retentionSaving, setRetentionSaving] = useState(false);
  const [retentionError, setRetentionError] = useState<string | null>(null);

  const [systemLogStatus, setSystemLogStatus] = useState<SystemLogStatus | null>(null);
  const [refreshingLogs, setRefreshingLogs] = useState(false);
  const [sysLogRetentionInput, setSysLogRetentionInput] = useState("");
  const [sysLogRetentionSaving, setSysLogRetentionSaving] = useState(false);
  const [sysLogRetentionError, setSysLogRetentionError] = useState<string | null>(null);

  const [mfaStatus, setMfaStatus] = useState<MfaStatusResponse | null>(null);
  const [mfaSetupOpen, setMfaSetupOpen] = useState(false);
  const [mfaManageMode, setMfaManageMode] = useState<"regenerate" | "disable" | null>(null);

  const [activeCategory, setActiveCategory] = useState<SettingsCategoryId>("general");
  const sectionRefs = useRef<Partial<Record<SettingsCategoryId, HTMLElement | null>>>({});
  const scrollLockUntilRef = useRef(0);

  async function loadStatus() {
    setLoading(true);
    try {
      const [cfData, auditData, logData, mfaData] = await Promise.all([
        getCurseForgeSettings(),
        getAuditSettings(),
        getSystemLogStatus().catch(() => null),
        getMfaStatus().catch(() => null),
      ]);
      setStatus(cfData);
      setAuditSettings(auditData);
      setRetentionInput(String(auditData.retention_days));
      if (logData) {
        setSystemLogStatus(logData);
        setSysLogRetentionInput(String(logData.retention_days));
      }
      if (mfaData) {
        setMfaStatus(mfaData);
      }
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load settings.");
    } finally {
      setLoading(false);
    }
  }

  async function refreshSystemLogStatus() {
    setRefreshingLogs(true);
    try {
      const logData = await getSystemLogStatus();
      setSystemLogStatus(logData);
      setSysLogRetentionInput(String(logData.retention_days));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load system log status.");
    } finally {
      setRefreshingLogs(false);
    }
  }

  useEffect(() => {
    void loadStatus();
  }, []);

  useEffect(() => {
    const elements = SETTINGS_CATEGORIES.map((cat) => sectionRefs.current[cat.id]).filter(
      (el): el is HTMLElement => el !== null && el !== undefined,
    );
    if (elements.length === 0) {
      return;
    }

    const visibleSet = new Map<SettingsCategoryId, number>();

    const updateFromScroll = () => {
      if (Date.now() < scrollLockUntilRef.current) {
        return;
      }
      const scrollY = window.scrollY;
      if (scrollY <= 40) {
        setActiveCategory("general");
        return;
      }
      const docHeight = document.documentElement.scrollHeight;
      if (scrollY + window.innerHeight >= docHeight - 24) {
        setActiveCategory(SETTINGS_CATEGORIES[SETTINGS_CATEGORIES.length - 1].id);
        return;
      }
      if (visibleSet.size === 0) {
        return;
      }
      for (const cat of SETTINGS_CATEGORIES) {
        if (visibleSet.has(cat.id)) {
          setActiveCategory(cat.id);
          return;
        }
      }
    };

    const observer = new IntersectionObserver(
      (entries) => {
        for (const entry of entries) {
          const catId = entry.target.getAttribute("data-settings-category") as
            | SettingsCategoryId
            | null;
          if (!catId) {
            continue;
          }
          if (entry.isIntersecting) {
            visibleSet.set(catId, entry.intersectionRatio);
          } else {
            visibleSet.delete(catId);
          }
        }
        updateFromScroll();
      },
      {
        rootMargin: "-15% 0px -55% 0px",
        threshold: [0, 0.25, 0.5, 1],
      },
    );

    for (const el of elements) {
      observer.observe(el);
    }
    window.addEventListener("scroll", updateFromScroll, { passive: true });
    return () => {
      observer.disconnect();
      window.removeEventListener("scroll", updateFromScroll);
    };
  }, []);

  function scrollToCategory(categoryId: SettingsCategoryId) {
    setActiveCategory(categoryId);
    scrollLockUntilRef.current = Date.now() + 600;
    const target = sectionRefs.current[categoryId];
    if (!target) {
      return;
    }
    const prefersReducedMotion =
      typeof window !== "undefined" &&
      window.matchMedia("(prefers-reduced-motion: reduce)").matches;
    target.scrollIntoView({
      behavior: prefersReducedMotion ? "auto" : "smooth",
      block: "start",
    });
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    if (!apiKey.trim() || apiKey.trim().length < 8) {
      setFieldError("Please enter a valid CurseForge API key (minimum 8 characters).");
      return;
    }
    setFieldError(null);
    setSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await saveCurseForgeKey(apiKey.trim(), verify);
      setStatus(updated);
      setApiKey("");
      setNotice("CurseForge API key encrypted and saved.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save CurseForge API key.");
    } finally {
      setSaving(false);
    }
  }

  async function handleDelete() {
    setRemoving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await deleteCurseForgeKey();
      setStatus(updated);
      setNotice("CurseForge API key removed.");
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to remove CurseForge API key.");
    } finally {
      setRemoving(false);
    }
  }

  async function handleSaveRetention(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsed = Number.parseInt(retentionInput.trim(), 10);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 3650) {
      setRetentionError("Retention days must be a whole number between 1 and 3650.");
      return;
    }
    setRetentionError(null);
    setRetentionSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await updateAuditSettings(parsed);
      setAuditSettings(updated);
      setRetentionInput(String(updated.retention_days));
      setNotice(`Audit log retention updated to ${updated.retention_days} days.`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update audit retention.");
    } finally {
      setRetentionSaving(false);
    }
  }

  async function handleResetRetention() {
    setRetentionError(null);
    setRetentionSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await updateAuditSettings(null);
      setAuditSettings(updated);
      setRetentionInput(String(updated.retention_days));
      setNotice(`Audit log retention reset to default (${updated.retention_days} days).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reset audit retention.");
    } finally {
      setRetentionSaving(false);
    }
  }

  async function handleSaveSystemLogRetention(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsed = Number.parseInt(sysLogRetentionInput.trim(), 10);
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 3650) {
      setSysLogRetentionError("Retention days must be a whole number between 0 and 3650.");
      return;
    }
    setSysLogRetentionError(null);
    setSysLogRetentionSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await updateSystemLogRetention(parsed);
      setSystemLogStatus(updated);
      setSysLogRetentionInput(String(updated.retention_days));
      setNotice(
        updated.retention_days === 0
          ? "System log automatic deletion disabled."
          : `System log retention updated to ${updated.retention_days} days.`,
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to update system log retention.");
    } finally {
      setSysLogRetentionSaving(false);
    }
  }

  async function handleResetSystemLogRetention() {
    setSysLogRetentionError(null);
    setSysLogRetentionSaving(true);
    setError(null);
    setNotice(null);
    try {
      const updated = await updateSystemLogRetention(null);
      setSystemLogStatus(updated);
      setSysLogRetentionInput(String(updated.retention_days));
      setNotice(`System log retention reset to default (${updated.retention_days} days).`);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to reset system log retention.");
    } finally {
      setSysLogRetentionSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold text-vp-text">Settings</h1>
            <HelpLink
              to="/docs/settings-audit-and-config"
              label="Settings, Audit Log & CLI"
              onNavigate={onOpenDocs}
            />
          </div>
          <p className="text-sm text-vp-muted">
            Manage appearance, encrypted API credentials, logs, and system health.
          </p>
        </div>
        {onBack && (
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
          >
            &larr; {backLabel}
          </button>
        )}
      </div>

      {/* Mobile sticky horizontal category bar */}
      <nav
        aria-label="Settings categories"
        className="sticky top-0 z-10 -mx-4 border-b border-vp-border bg-vp-bg/95 px-4 py-2.5 backdrop-blur-sm sm:-mx-6 sm:px-6 lg:hidden"
      >
        <div className="flex gap-1.5 overflow-x-auto">
          {SETTINGS_CATEGORIES.map((cat) => {
            const active = activeCategory === cat.id;
            return (
              <button
                key={cat.id}
                type="button"
                aria-current={active ? "true" : undefined}
                onClick={() => scrollToCategory(cat.id)}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-vp-accent text-white"
                    : "border border-vp-border bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {cat.label}
              </button>
            );
          })}
        </div>
      </nav>

      <div className="lg:grid lg:grid-cols-[210px_minmax(0,1fr)] lg:items-start lg:gap-8">
        {/* Desktop sticky left sidebar */}
        <nav
          aria-label="Settings categories"
          className="hidden lg:sticky lg:top-6 lg:block"
        >
          <ul className="space-y-1">
            {SETTINGS_CATEGORIES.map((cat) => {
              const active = activeCategory === cat.id;
              return (
                <li key={cat.id}>
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => scrollToCategory(cat.id)}
                    className={`w-full rounded-lg border-l-2 px-3 py-2 text-left text-sm font-medium transition ${
                      active
                        ? "border-vp-accent bg-vp-accent-soft text-vp-accent"
                        : "border-transparent text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                    }`}
                  >
                    {cat.label}
                  </button>
                </li>
              );
            })}
          </ul>
        </nav>

        <div className="min-w-0 space-y-6">
          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
            >
              {error}
            </div>
          )}

          {notice && (
            <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3.5 text-sm text-emerald-700 dark:text-emerald-200">
              {notice}
            </div>
          )}

          {/* Category: General */}
          <section
            id="settings-general"
            data-settings-category="general"
            ref={(el) => {
              sectionRefs.current.general = el;
            }}
            className="scroll-mt-20 space-y-4 lg:scroll-mt-6"
          >
            <h2 className="text-sm font-semibold text-vp-muted">General</h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-center justify-between gap-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">Appearance</h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    Theme preference is stored locally in this browser. Live Console stays dark for
                    log readability.
                  </p>
                </div>
                <ThemeSwitcher />
              </div>
            </div>
          </section>

          {/* Category: Security */}
          <section
            id="settings-security"
            data-settings-category="security"
            ref={(el) => {
              sectionRefs.current.security = el;
            }}
            className="scroll-mt-20 space-y-4 lg:scroll-mt-6"
          >
            <h2 className="text-sm font-semibold text-vp-muted">Security</h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-semibold text-vp-text">
                      Two-Factor Authentication (2FA)
                    </h3>
                    <HelpLink
                      to="/docs/settings-audit-and-config#two-factor-authentication"
                      label="Two-Factor Authentication"
                      onNavigate={onOpenDocs}
                    />
                  </div>
                  <p className="mt-1 text-sm text-vp-muted">
                    Add an optional TOTP authenticator app (such as Aegis, Google Authenticator,
                    Bitwarden, or 1Password) for two-step sign-in.
                  </p>
                </div>
                {!loading && mfaStatus && (
                  <span
                    className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      mfaStatus.enabled
                        ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                        : "bg-vp-surface-muted text-vp-muted ring-1 ring-vp-border-strong"
                    }`}
                  >
                    {mfaStatus.enabled ? "Enabled" : "Not enabled"}
                  </span>
                )}
              </div>

              {mfaStatus?.enabled ? (
                <div className="mt-4 space-y-4">
                  <div className="flex flex-wrap items-center gap-3 text-xs text-vp-muted">
                    {mfaStatus.enabled_at && (
                      <span>Enabled on {new Date(mfaStatus.enabled_at).toLocaleString()}</span>
                    )}
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-medium ${
                        mfaStatus.recovery_codes_remaining <= 2
                          ? "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-200"
                          : "bg-vp-surface-muted text-vp-text-secondary ring-1 ring-vp-border-strong"
                      }`}
                    >
                      {mfaStatus.recovery_codes_remaining} recovery{" "}
                      {mfaStatus.recovery_codes_remaining === 1 ? "code" : "codes"} remaining
                    </span>
                  </div>

                  {mfaStatus.recovery_codes_remaining <= 2 && (
                    <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                      You have {mfaStatus.recovery_codes_remaining} unused recovery{" "}
                      {mfaStatus.recovery_codes_remaining === 1 ? "code" : "codes"} left. Consider
                      regenerating a fresh set.
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={() => setMfaManageMode("regenerate")}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      Regenerate Recovery Codes
                    </button>
                    <button
                      type="button"
                      onClick={() => setMfaManageMode("disable")}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 dark:text-rose-200"
                    >
                      Disable 2FA
                    </button>
                  </div>
                </div>
              ) : (
                <div className="mt-4">
                  <button
                    type="button"
                    disabled={loading}
                    onClick={() => setMfaSetupOpen(true)}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    Enable 2FA
                  </button>
                </div>
              )}
            </div>
          </section>

          {/* Category: Integrations */}
          <section
            id="settings-integrations"
            data-settings-category="integrations"
            ref={(el) => {
              sectionRefs.current.integrations = el;
            }}
            className="scroll-mt-20 space-y-4 lg:scroll-mt-6"
          >
            <h2 className="text-sm font-semibold text-vp-muted">Integrations</h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">CurseForge API Key</h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    Required to search and browse CurseForge modpacks in VoxelPod. Stored encrypted
                    with AES-256-GCM and never returned to the browser.
                  </p>
                </div>
                {!loading && status && (
                  <span
                    className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      status.configured
                        ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                        : "bg-vp-surface-muted text-vp-muted ring-1 ring-vp-border-strong"
                    }`}
                  >
                    {status.configured ? "Configured" : "Not configured"}
                  </span>
                )}
              </div>

              {status?.configured && status.updated_at && (
                <p className="mt-3 text-xs text-vp-muted">
                  Last updated: {new Date(status.updated_at).toLocaleString()}
                </p>
              )}

              <form noValidate onSubmit={(e) => void handleSave(e)} className="mt-4 space-y-4">
                <div>
                  <label
                    htmlFor="cf-api-key"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    {status?.configured ? "Replace CurseForge API Key" : "Enter CurseForge API Key"}
                  </label>
                  <input
                    id="cf-api-key"
                    type="password"
                    autoComplete="off"
                    maxLength={512}
                    value={apiKey}
                    onChange={(e) => {
                      setApiKey(e.target.value);
                      setFieldError(null);
                    }}
                    placeholder="Paste your CurseForge Eternal API key..."
                    aria-invalid={Boolean(fieldError)}
                    className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text placeholder-vp-subtle focus:outline-none ${
                      fieldError
                        ? "border-rose-500 focus:border-rose-500"
                        : "border-vp-border-strong focus:border-vp-accent"
                    }`}
                  />
                  {fieldError && (
                    <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{fieldError}</p>
                  )}
                  <p className="mt-1.5 text-xs text-vp-muted">
                    You can create a free key in the{" "}
                    <a
                      href="https://console.curseforge.com/"
                      target="_blank"
                      rel="noopener noreferrer"
                      className="text-vp-accent underline hover:text-vp-accent-hover"
                    >
                      CurseForge Developer Console
                    </a>
                    . Modrinth and FTB work without an API key.
                  </p>
                </div>

                <label className="flex items-center gap-2 text-xs text-vp-text-secondary">
                  <input
                    type="checkbox"
                    checked={verify}
                    onChange={(e) => setVerify(e.target.checked)}
                    className="h-4 w-4 rounded border-vp-border-strong bg-vp-input accent-vp-accent focus:ring-vp-accent"
                  />
                  Verify key with CurseForge before saving
                </label>

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={saving || !apiKey.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {saving ? "Saving..." : status?.configured ? "Update Key" : "Save Key"}
                  </button>

                  {status?.configured && (
                    <button
                      type="button"
                      onClick={() => void handleDelete()}
                      disabled={removing}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-50 dark:text-rose-200"
                    >
                      {removing ? "Removing..." : "Remove Key"}
                    </button>
                  )}
                </div>
              </form>
            </div>
          </section>

          {/* Category: Logs & Audit */}
          <section
            id="settings-logs"
            data-settings-category="logs"
            ref={(el) => {
              sectionRefs.current.logs = el;
            }}
            className="scroll-mt-20 space-y-4 lg:scroll-mt-6"
          >
            <h2 className="text-sm font-semibold text-vp-muted">Logs &amp; Audit</h2>

            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">System Logs</h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    Download VoxelPod backend logs for troubleshooting. Sensitive tokens, cookies,
                    API keys, and encrypted values are automatically redacted.
                  </p>
                  <p className="mt-1.5 text-xs text-vp-subtle">
                    Minecraft server log retention (<code className="font-mono">*.log.gz</code>)
                    is configured per server under{" "}
                    <strong className="font-medium text-vp-text-secondary">
                      Server &rarr; Edit &rarr; Advanced Settings
                    </strong>
                    .
                  </p>
                </div>
                {systemLogStatus && (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                      {formatBytes(systemLogStatus.total_bytes)} ({systemLogStatus.file_count}{" "}
                      {systemLogStatus.file_count === 1 ? "file" : "files"})
                    </span>
                    <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                      {systemLogStatus.retention_days === 0
                        ? "Cleanup disabled"
                        : `${systemLogStatus.retention_days} days`}
                    </span>
                  </div>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-b border-vp-border pb-4">
                <div className="space-y-1 text-xs text-vp-muted">
                  {systemLogStatus?.updated_at ? (
                    <p>Last updated: {new Date(systemLogStatus.updated_at).toLocaleString()}</p>
                  ) : (
                    <p>Checking system log files...</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    disabled={refreshingLogs}
                    onClick={() => void refreshSystemLogStatus()}
                    className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-2 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                  >
                    {refreshingLogs ? "Refreshing..." : "Refresh"}
                  </button>
                  <a
                    href={SYSTEM_LOGS_DOWNLOAD_URL}
                    download
                    className="inline-flex items-center rounded-lg bg-vp-accent px-4 py-2 text-xs font-semibold text-white hover:bg-vp-accent-hover"
                  >
                    Download System Logs
                  </a>
                </div>
              </div>

              <form
                noValidate
                onSubmit={(e) => void handleSaveSystemLogRetention(e)}
                className="mt-4 space-y-4"
              >
                <div className="max-w-xs">
                  <label
                    htmlFor="system-log-retention-days"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    Retention Period (Days)
                  </label>
                  <input
                    id="system-log-retention-days"
                    type="number"
                    min={0}
                    max={3650}
                    value={sysLogRetentionInput}
                    onChange={(e) => {
                      setSysLogRetentionInput(e.target.value);
                      setSysLogRetentionError(null);
                    }}
                    aria-invalid={Boolean(sysLogRetentionError)}
                    className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                      sysLogRetentionError
                        ? "border-rose-500 focus:border-rose-500"
                        : "border-vp-border-strong focus:border-vp-accent"
                    }`}
                  />
                  {sysLogRetentionError && (
                    <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                      {sysLogRetentionError}
                    </p>
                  )}
                </div>

                {systemLogStatus && (
                  <p className="text-xs text-vp-muted">
                    Deletes rotated system log files older than this many days (set 0 to disable
                    automatic cleanup; active <code className="font-mono">voxelpod.log</code> is
                    never deleted). Environment default: {systemLogStatus.default_retention_days}{" "}
                    days.
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={sysLogRetentionSaving || !sysLogRetentionInput.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {sysLogRetentionSaving ? "Saving..." : "Save Retention"}
                  </button>

                  {systemLogStatus?.is_override && (
                    <button
                      type="button"
                      onClick={() => void handleResetSystemLogRetention()}
                      disabled={sysLogRetentionSaving}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                    >
                      Reset to Default ({systemLogStatus.default_retention_days} days)
                    </button>
                  )}
                </div>
              </form>
            </div>

            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">Audit Log Retention</h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    Older security and administrative audit entries are pruned automatically at
                    startup and daily at 03:15 UTC.
                  </p>
                </div>
                {auditSettings && (
                  <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                    {auditSettings.is_override
                      ? `Custom (${auditSettings.retention_days} days)`
                      : `Default (${auditSettings.default_retention_days} days)`}
                  </span>
                )}
              </div>

              <form
                noValidate
                onSubmit={(e) => void handleSaveRetention(e)}
                className="mt-4 space-y-4"
              >
                <div className="max-w-xs">
                  <label
                    htmlFor="audit-retention-days"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    Retention Period (Days)
                  </label>
                  <input
                    id="audit-retention-days"
                    type="number"
                    min={1}
                    max={3650}
                    value={retentionInput}
                    onChange={(e) => {
                      setRetentionInput(e.target.value);
                      setRetentionError(null);
                    }}
                    aria-invalid={Boolean(retentionError)}
                    className={`mt-1.5 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                      retentionError
                        ? "border-rose-500 focus:border-rose-500"
                        : "border-vp-border-strong focus:border-vp-accent"
                    }`}
                  />
                  {retentionError && (
                    <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                      {retentionError}
                    </p>
                  )}
                </div>

                {auditSettings && (
                  <p className="text-xs text-vp-muted">
                    Environment default: {auditSettings.default_retention_days} days · Maximum
                    stored entries: {auditSettings.max_rows.toLocaleString()}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={retentionSaving || !retentionInput.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {retentionSaving ? "Saving..." : "Save Retention"}
                  </button>

                  {auditSettings?.is_override && (
                    <button
                      type="button"
                      onClick={() => void handleResetRetention()}
                      disabled={retentionSaving}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                    >
                      Reset to Default ({auditSettings.default_retention_days} days)
                    </button>
                  )}
                </div>
              </form>
            </div>
          </section>

          {/* Category: System & Updates */}
          <section
            id="settings-system"
            data-settings-category="system"
            ref={(el) => {
              sectionRefs.current.system = el;
            }}
            className="scroll-mt-20 space-y-4 lg:scroll-mt-6"
          >
            <h2 className="text-sm font-semibold text-vp-muted">System &amp; Updates</h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">
                    System Status &amp; Updates
                  </h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    Monitor backend, Docker socket proxy, SQLite health, and check for new VoxelPod
                    releases.
                  </p>
                </div>
                {health && (
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      health.status === "ok" && health.docker_proxy_ok && health.database.ok
                        ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                        : "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30"
                    }`}
                  >
                    {health.docker_proxy_ok ? "Docker Proxy OK" : "Docker Proxy Unreachable"}
                  </span>
                )}
              </div>

              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">Docker Proxy</p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health
                      ? health.docker_proxy_ok
                        ? "Connected"
                        : "Unreachable"
                      : "Checking..."}
                  </p>
                </div>

                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">Backend</p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health ? `${health.status} (v${health.version})` : "Checking..."}
                  </p>
                </div>

                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">Database (SQLite)</p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health
                      ? `${health.database.ok ? "Ready" : "Error"} (${health.database.journal_mode}, fk=${String(health.database.foreign_keys)})`
                      : "Checking..."}
                  </p>
                </div>
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-t border-vp-border pt-4">
                <div className="space-y-1">
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="text-sm font-medium text-vp-text">
                      VoxelPod {health ? `v${health.version}` : ""}
                    </span>
                    {updateStatus && !updateStatus.enabled && (
                      <span className="rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs text-vp-muted ring-1 ring-vp-border-strong">
                        Update checks disabled
                      </span>
                    )}
                    {updateStatus?.enabled &&
                      updateStatus.update_available &&
                      updateStatus.latest_version && (
                        <button
                          type="button"
                          onClick={onOpenUpdateModal}
                          className="rounded-full bg-vp-accent-soft px-2.5 py-0.5 text-xs font-semibold text-vp-accent ring-1 ring-vp-accent/35 hover:bg-vp-accent/20"
                        >
                          Update available: v{updateStatus.latest_version} &rarr;
                        </button>
                      )}
                    {updateStatus?.enabled &&
                      !updateStatus.update_available &&
                      !updateStatus.check_failed && (
                        <span className="rounded-full bg-emerald-500/12 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30">
                          Up to date
                        </span>
                      )}
                    {updateStatus?.enabled && updateStatus.check_failed && (
                      <span className="rounded-full bg-amber-500/12 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30">
                        Unable to reach GitHub Releases
                      </span>
                    )}
                  </div>
                  {updateStatus?.checked_at && (
                    <p className="text-xs text-vp-muted">
                      Last checked: {new Date(updateStatus.checked_at).toLocaleString()}
                    </p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  {onRefreshHealth && (
                    <button
                      type="button"
                      onClick={onRefreshHealth}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      Refresh Status
                    </button>
                  )}
                  {onCheckUpdates && (
                    <button
                      type="button"
                      onClick={onCheckUpdates}
                      disabled={checkingUpdates || updateStatus?.enabled === false}
                      className="rounded-lg bg-vp-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                    >
                      {checkingUpdates ? "Checking..." : "Check for Updates"}
                    </button>
                  )}
                </div>
              </div>
            </div>
          </section>
        </div>
      </div>

      <MfaSetupModal
        open={mfaSetupOpen}
        username={username}
        onClose={() => setMfaSetupOpen(false)}
        onCompleted={() => {
          setNotice("Two-factor authentication enabled.");
          void loadStatus();
        }}
      />

      {mfaManageMode && (
        <MfaManageModal
          open={true}
          mode={mfaManageMode}
          username={username}
          onClose={() => setMfaManageMode(null)}
          onCompleted={(msg) => {
            setNotice(msg);
            void loadStatus();
          }}
        />
      )}
    </div>
  );
}
