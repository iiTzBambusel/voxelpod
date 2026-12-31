import { useCallback, useEffect, useRef, useState, type FormEvent } from "react";
import { getMfaStatus } from "../api/auth";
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
import { LanguageSwitcher } from "../components/LanguageSwitcher";
import { MfaManageModal } from "../components/MfaManageModal";
import { MfaSetupModal } from "../components/MfaSetupModal";
import { ThemeSwitcher } from "../components/ThemeSwitcher";
import { useI18n } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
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

const SETTINGS_CATEGORY_IDS: ReadonlyArray<SettingsCategoryId> = [
  "general",
  "security",
  "integrations",
  "logs",
  "system",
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
  backLabel,
  onBack,
}: SettingsPageProps) {
  const { locale, t, formatDateTime, formatNumber } = useI18n();
  const resolvedBackLabel = backLabel ?? t("docs.back_default");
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

  const loadStatus = useCallback(async () => {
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
      setError(translateApiError(err, t, "settings.errors.load_settings"));
    } finally {
      setLoading(false);
    }
  }, [t]);

  async function refreshSystemLogStatus() {
    setRefreshingLogs(true);
    try {
      const logData = await getSystemLogStatus();
      setSystemLogStatus(logData);
      setSysLogRetentionInput(String(logData.retention_days));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.load_system_logs"));
    } finally {
      setRefreshingLogs(false);
    }
  }

  useEffect(() => {
    void loadStatus();
  }, [loadStatus]);

  useEffect(() => {
    const elements = SETTINGS_CATEGORY_IDS.map((catId) => sectionRefs.current[catId]).filter(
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
        setActiveCategory(SETTINGS_CATEGORY_IDS[SETTINGS_CATEGORY_IDS.length - 1]);
        return;
      }
      if (visibleSet.size === 0) {
        return;
      }
      for (const catId of SETTINGS_CATEGORY_IDS) {
        if (visibleSet.has(catId)) {
          setActiveCategory(catId);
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
      setFieldError(t("settings.errors.cf_key_invalid"));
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
      setNotice(t("settings.notices.cf_key_saved"));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.cf_key_save"));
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
      setNotice(t("settings.notices.cf_key_removed"));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.cf_key_remove"));
    } finally {
      setRemoving(false);
    }
  }

  async function handleSaveRetention(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsed = Number.parseInt(retentionInput.trim(), 10);
    if (!Number.isInteger(parsed) || parsed < 1 || parsed > 3650) {
      setRetentionError(t("settings.errors.audit_retention_range"));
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
      setNotice(t("settings.notices.audit_retention_updated", { days: updated.retention_days }));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.audit_retention_save"));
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
      setNotice(t("settings.notices.audit_retention_reset", { days: updated.retention_days }));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.audit_retention_reset"));
    } finally {
      setRetentionSaving(false);
    }
  }

  async function handleSaveSystemLogRetention(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const parsed = Number.parseInt(sysLogRetentionInput.trim(), 10);
    if (!Number.isInteger(parsed) || parsed < 0 || parsed > 3650) {
      setSysLogRetentionError(t("settings.errors.syslog_retention_range"));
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
          ? t("settings.notices.syslog_cleanup_disabled")
          : t("settings.notices.syslog_retention_updated", { days: updated.retention_days }),
      );
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.syslog_retention_save"));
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
      setNotice(t("settings.notices.syslog_retention_reset", { days: updated.retention_days }));
    } catch (err) {
      setError(translateApiError(err, t, "settings.errors.syslog_retention_reset"));
    } finally {
      setSysLogRetentionSaving(false);
    }
  }

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <div className="flex items-center gap-2">
            <h1 className="text-xl font-semibold text-vp-text">{t("settings.header.title")}</h1>
            <HelpLink
              to="/docs/settings-audit-and-config"
              label={t("settings.header.help_label")}
              onNavigate={onOpenDocs}
            />
          </div>
          <p className="text-sm text-vp-muted">{t("settings.header.subtitle")}</p>
        </div>
        {onBack && (
          <button
            type="button"
            onClick={onBack}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-sm font-medium text-vp-text-secondary transition hover:bg-vp-elevated hover:text-vp-text"
          >
            &larr; {resolvedBackLabel}
          </button>
        )}
      </div>

      {/* Mobile sticky horizontal category bar */}
      <nav
        aria-label={t("settings.header.categories_aria")}
        className="sticky top-0 z-10 -mx-4 border-b border-vp-border bg-vp-bg/95 px-4 py-2.5 backdrop-blur-sm sm:-mx-6 sm:px-6 lg:hidden"
      >
        <div className="flex gap-1.5 overflow-x-auto">
          {SETTINGS_CATEGORY_IDS.map((catId) => {
            const active = activeCategory === catId;
            return (
              <button
                key={catId}
                type="button"
                aria-current={active ? "true" : undefined}
                onClick={() => scrollToCategory(catId)}
                className={`shrink-0 rounded-lg px-3 py-1.5 text-xs font-medium transition ${
                  active
                    ? "bg-vp-accent text-white"
                    : "border border-vp-border bg-vp-surface text-vp-text-secondary hover:bg-vp-elevated"
                }`}
              >
                {t(`settings.categories.${catId}`)}
              </button>
            );
          })}
        </div>
      </nav>

      <div className="lg:grid lg:grid-cols-[210px_minmax(0,1fr)] lg:items-start lg:gap-8">
        {/* Desktop sticky left sidebar */}
        <nav
          aria-label={t("settings.header.categories_aria")}
          className="hidden lg:sticky lg:top-6 lg:block"
        >
          <ul className="space-y-1">
            {SETTINGS_CATEGORY_IDS.map((catId) => {
              const active = activeCategory === catId;
              return (
                <li key={catId}>
                  <button
                    type="button"
                    aria-current={active ? "true" : undefined}
                    onClick={() => scrollToCategory(catId)}
                    className={`w-full rounded-lg border-l-2 px-3 py-2 text-left text-sm font-medium transition ${
                      active
                        ? "border-vp-accent bg-vp-accent-soft text-vp-accent"
                        : "border-transparent text-vp-muted hover:bg-vp-elevated hover:text-vp-text"
                    }`}
                  >
                    {t(`settings.categories.${catId}`)}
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
            <h2 className="text-sm font-semibold text-vp-muted">
              {t("settings.categories.general")}
            </h2>
            <div className="space-y-4">
              <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h3 className="text-base font-semibold text-vp-text">
                      {t("settings.general.appearance_title")}
                    </h3>
                    <p className="mt-1 text-sm text-vp-muted">
                      {t("settings.general.appearance_desc")}
                    </p>
                  </div>
                  <ThemeSwitcher />
                </div>
              </div>

              <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
                <div className="flex flex-wrap items-center justify-between gap-4">
                  <div>
                    <h3 className="text-base font-semibold text-vp-text">
                      {t("settings.general.language_title")}
                    </h3>
                    <p className="mt-1 text-sm text-vp-muted">
                      {t("settings.general.language_desc")}
                    </p>
                  </div>
                  <LanguageSwitcher />
                </div>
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
            <h2 className="text-sm font-semibold text-vp-muted">
              {t("settings.categories.security")}
            </h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <div className="flex items-center gap-2">
                    <h3 className="text-base font-semibold text-vp-text">
                      {t("settings.security.mfa_title")}
                    </h3>
                    <HelpLink
                      to="/docs/settings-audit-and-config#two-factor-authentication"
                      label={t("settings.security.mfa_help_label")}
                      onNavigate={onOpenDocs}
                    />
                  </div>
                  <p className="mt-1 text-sm text-vp-muted">
                    {t("settings.security.mfa_desc")}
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
                    {mfaStatus.enabled
                      ? t("settings.security.mfa_enabled")
                      : t("settings.security.mfa_not_enabled")}
                  </span>
                )}
              </div>

              {mfaStatus?.enabled ? (
                <div className="mt-4 space-y-4">
                  <div className="flex flex-wrap items-center gap-3 text-xs text-vp-muted">
                    {mfaStatus.enabled_at && (
                      <span>
                        {t("settings.security.mfa_enabled_on", {
                          date: formatDateTime(mfaStatus.enabled_at),
                        })}
                      </span>
                    )}
                    <span
                      className={`inline-flex items-center rounded-full px-2.5 py-0.5 font-medium ${
                        mfaStatus.recovery_codes_remaining <= 2
                          ? "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-200"
                          : "bg-vp-surface-muted text-vp-text-secondary ring-1 ring-vp-border-strong"
                      }`}
                    >
                      {t(
                        mfaStatus.recovery_codes_remaining === 1
                          ? "settings.security.mfa_codes_remaining_one"
                          : "settings.security.mfa_codes_remaining_other",
                        { count: formatNumber(mfaStatus.recovery_codes_remaining) },
                      )}
                    </span>
                  </div>

                  {mfaStatus.recovery_codes_remaining <= 2 && (
                    <div className="rounded-xl border border-amber-500/40 bg-amber-500/10 p-3 text-xs text-amber-800 dark:text-amber-200">
                      {t(
                        mfaStatus.recovery_codes_remaining === 1
                          ? "settings.security.mfa_codes_low_warning_one"
                          : "settings.security.mfa_codes_low_warning_other",
                        { count: formatNumber(mfaStatus.recovery_codes_remaining) },
                      )}
                    </div>
                  )}

                  <div className="flex flex-wrap items-center gap-3">
                    <button
                      type="button"
                      onClick={() => setMfaManageMode("regenerate")}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      {t("settings.security.mfa_regenerate")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setMfaManageMode("disable")}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 dark:text-rose-200"
                    >
                      {t("settings.security.mfa_disable")}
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
                    {t("settings.security.mfa_enable")}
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
            <h2 className="text-sm font-semibold text-vp-muted">
              {t("settings.categories.integrations")}
            </h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">
                    {t("settings.integrations.cf_title")}
                  </h3>
                  <p className="mt-1 text-sm text-vp-muted">
                    {t("settings.integrations.cf_desc")}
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
                    {status.configured
                      ? t("settings.integrations.cf_configured")
                      : t("settings.integrations.cf_not_configured")}
                  </span>
                )}
              </div>

              {status?.configured && status.updated_at && (
                <p className="mt-3 text-xs text-vp-muted">
                  {t("settings.integrations.cf_last_updated", {
                    date: formatDateTime(status.updated_at),
                  })}
                </p>
              )}

              <form noValidate autoComplete="off" onSubmit={(e) => void handleSave(e)} className="mt-4 space-y-4">
                <div>
                  <label
                    htmlFor="cf-api-key"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    {status?.configured
                      ? t("settings.integrations.cf_label_replace")
                      : t("settings.integrations.cf_label_enter")}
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
                    placeholder={t("settings.integrations.cf_placeholder")}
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
                    {renderRichText(t("settings.integrations.cf_hint"), {
                      link: (children) => (
                        <a
                          href="https://console.curseforge.com/"
                          target="_blank"
                          rel="noopener noreferrer"
                          className="text-vp-accent underline hover:text-vp-accent-hover"
                        >
                          {children}
                        </a>
                      ),
                    })}
                  </p>
                </div>

                <label className="flex items-center gap-2 text-xs text-vp-text-secondary">
                  <input
                    type="checkbox"
                    checked={verify}
                    onChange={(e) => setVerify(e.target.checked)}
                    className="h-4 w-4 rounded border-vp-border-strong bg-vp-input accent-vp-accent focus:ring-vp-accent"
                  />
                  {t("settings.integrations.cf_verify")}
                </label>

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={saving || !apiKey.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {saving
                      ? t("settings.integrations.saving")
                      : status?.configured
                        ? t("settings.integrations.cf_update")
                        : t("settings.integrations.cf_save")}
                  </button>

                  {status?.configured && (
                    <button
                      type="button"
                      onClick={() => void handleDelete()}
                      disabled={removing}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-50 dark:text-rose-200"
                    >
                      {removing
                        ? t("settings.integrations.cf_removing")
                        : t("settings.integrations.cf_remove")}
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
            <h2 className="text-sm font-semibold text-vp-muted">
              {t("settings.categories.logs")}
            </h2>

            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">
                    {t("settings.logs.sys_title")}
                  </h3>
                  <p className="mt-1 text-sm text-vp-muted">{t("settings.logs.sys_desc")}</p>
                  <p className="mt-1.5 text-xs text-vp-subtle">
                    {renderRichText(t("settings.logs.sys_mc_hint"), {
                      pattern: (children) => <code className="font-mono">{children}</code>,
                      path: (children) => (
                        <strong className="font-medium text-vp-text-secondary">
                          {children}
                        </strong>
                      ),
                    })}
                  </p>
                </div>
                {systemLogStatus && (
                  <div className="flex flex-wrap items-center gap-2">
                    <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                      {t(
                        systemLogStatus.file_count === 1
                          ? "settings.logs.sys_file_count_one"
                          : "settings.logs.sys_file_count_other",
                        {
                          size: formatBytes(systemLogStatus.total_bytes, locale),
                          count: formatNumber(systemLogStatus.file_count),
                        },
                      )}
                    </span>
                    <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                      {systemLogStatus.retention_days === 0
                        ? t("settings.logs.sys_cleanup_disabled")
                        : t("settings.logs.days_count", { days: systemLogStatus.retention_days })}
                    </span>
                  </div>
                )}
              </div>

              <div className="mt-4 flex flex-wrap items-center justify-between gap-3 border-b border-vp-border pb-4">
                <div className="space-y-1 text-xs text-vp-muted">
                  {systemLogStatus?.updated_at ? (
                    <p>
                      {t("settings.logs.sys_last_updated", {
                        date: formatDateTime(systemLogStatus.updated_at),
                      })}
                    </p>
                  ) : (
                    <p>{t("settings.logs.sys_checking")}</p>
                  )}
                </div>

                <div className="flex flex-wrap items-center gap-2.5">
                  <button
                    type="button"
                    disabled={refreshingLogs}
                    onClick={() => void refreshSystemLogStatus()}
                    className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-2 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                  >
                    {refreshingLogs ? t("settings.logs.refreshing") : t("settings.logs.refresh")}
                  </button>
                  <a
                    href={SYSTEM_LOGS_DOWNLOAD_URL}
                    download
                    className="inline-flex items-center rounded-lg bg-vp-accent px-4 py-2 text-xs font-semibold text-white hover:bg-vp-accent-hover"
                  >
                    {t("settings.logs.download_sys_logs")}
                  </a>
                </div>
              </div>

              <form
                noValidate
                autoComplete="off"
                onSubmit={(e) => void handleSaveSystemLogRetention(e)}
                className="mt-4 space-y-4"
              >
                <div className="max-w-xs">
                  <label
                    htmlFor="system-log-retention-days"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    {t("settings.logs.retention_label")}
                  </label>
                  <input
                    id="system-log-retention-days"
                    type="number"
                    autoComplete="off"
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
                    {renderRichText(
                      t("settings.logs.sys_retention_hint", {
                        days: systemLogStatus.default_retention_days,
                      }),
                      {
                        logfile: (children) => <code className="font-mono">{children}</code>,
                      },
                    )}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={sysLogRetentionSaving || !sysLogRetentionInput.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {sysLogRetentionSaving
                      ? t("settings.integrations.saving")
                      : t("settings.logs.save_retention")}
                  </button>

                  {systemLogStatus?.is_override && (
                    <button
                      type="button"
                      onClick={() => void handleResetSystemLogRetention()}
                      disabled={sysLogRetentionSaving}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                    >
                      {t("settings.logs.reset_default", {
                        days: systemLogStatus.default_retention_days,
                      })}
                    </button>
                  )}
                </div>
              </form>
            </div>

            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">
                    {t("settings.logs.audit_title")}
                  </h3>
                  <p className="mt-1 text-sm text-vp-muted">{t("settings.logs.audit_desc")}</p>
                </div>
                {auditSettings && (
                  <span className="inline-flex items-center rounded-full bg-vp-surface-muted px-2.5 py-0.5 text-xs font-medium text-vp-text-secondary ring-1 ring-vp-border-strong">
                    {auditSettings.is_override
                      ? t("settings.logs.audit_badge_custom", {
                          days: auditSettings.retention_days,
                        })
                      : t("settings.logs.audit_badge_default", {
                          days: auditSettings.default_retention_days,
                        })}
                  </span>
                )}
              </div>

              <form
                noValidate
                autoComplete="off"
                onSubmit={(e) => void handleSaveRetention(e)}
                className="mt-4 space-y-4"
              >
                <div className="max-w-xs">
                  <label
                    htmlFor="audit-retention-days"
                    className="block text-sm font-medium text-vp-text-secondary"
                  >
                    {t("settings.logs.retention_label")}
                  </label>
                  <input
                    id="audit-retention-days"
                    type="number"
                    autoComplete="off"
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
                    {t("settings.logs.audit_hint", {
                      days: auditSettings.default_retention_days,
                      max: formatNumber(auditSettings.max_rows),
                    })}
                  </p>
                )}

                <div className="flex flex-wrap items-center gap-3 pt-1">
                  <button
                    type="submit"
                    disabled={retentionSaving || !retentionInput.trim()}
                    className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                  >
                    {retentionSaving
                      ? t("settings.integrations.saving")
                      : t("settings.logs.save_retention")}
                  </button>

                  {auditSettings?.is_override && (
                    <button
                      type="button"
                      onClick={() => void handleResetRetention()}
                      disabled={retentionSaving}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
                    >
                      {t("settings.logs.reset_default", {
                        days: auditSettings.default_retention_days,
                      })}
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
            <h2 className="text-sm font-semibold text-vp-muted">
              {t("settings.categories.system")}
            </h2>
            <div className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
              <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
                <div>
                  <h3 className="text-base font-semibold text-vp-text">
                    {t("settings.system.title")}
                  </h3>
                  <p className="mt-1 text-sm text-vp-muted">{t("settings.system.desc")}</p>
                </div>
                {health && (
                  <span
                    className={`inline-flex items-center gap-1.5 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                      health.status === "ok" && health.docker_proxy_ok && health.database.ok
                        ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                        : "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30"
                    }`}
                  >
                    {health.docker_proxy_ok
                      ? t("settings.system.proxy_ok")
                      : t("settings.system.proxy_unreachable")}
                  </span>
                )}
              </div>

              <div className="mt-4 grid gap-3 sm:grid-cols-3">
                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">
                    {t("settings.system.card_proxy")}
                  </p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health
                      ? health.docker_proxy_ok
                        ? t("settings.system.connected")
                        : t("settings.system.unreachable")
                      : t("settings.system.checking")}
                  </p>
                </div>

                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">
                    {t("settings.system.card_backend")}
                  </p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health ? `${health.status} (v${health.version})` : t("settings.system.checking")}
                  </p>
                </div>

                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/70 p-3">
                  <p className="text-xs font-medium text-vp-muted">
                    {t("settings.system.card_db")}
                  </p>
                  <p className="mt-1 text-sm font-semibold text-vp-text">
                    {health
                      ? `${health.database.ok ? t("settings.system.db_ready") : t("settings.system.db_error")} (${health.database.journal_mode}, fk=${String(health.database.foreign_keys)})`
                      : t("settings.system.checking")}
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
                        {t("settings.system.updates_disabled")}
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
                          {t("settings.system.update_available", {
                            version: updateStatus.latest_version,
                          })}
                        </button>
                      )}
                    {updateStatus?.enabled &&
                      !updateStatus.update_available &&
                      !updateStatus.check_failed && (
                        <span className="rounded-full bg-emerald-500/12 px-2.5 py-0.5 text-xs font-medium text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30">
                          {t("settings.system.up_to_date")}
                        </span>
                      )}
                    {updateStatus?.enabled && updateStatus.check_failed && (
                      <span className="rounded-full bg-amber-500/12 px-2.5 py-0.5 text-xs font-medium text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-300 dark:ring-amber-500/30">
                        {t("settings.system.github_unreachable")}
                      </span>
                    )}
                  </div>
                  {updateStatus?.checked_at && (
                    <p className="text-xs text-vp-muted">
                      {t("settings.system.last_checked", {
                        date: formatDateTime(updateStatus.checked_at),
                      })}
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
                      {t("settings.system.refresh_status")}
                    </button>
                  )}
                  {onCheckUpdates && (
                    <button
                      type="button"
                      onClick={onCheckUpdates}
                      disabled={checkingUpdates || updateStatus?.enabled === false}
                      className="rounded-lg bg-vp-accent px-3 py-1.5 text-xs font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
                    >
                      {checkingUpdates
                        ? t("settings.system.checking_updates")
                        : t("settings.system.check_updates")}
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
          setNotice(t("settings.notices.mfa_enabled"));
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
