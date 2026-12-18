import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import {
  deleteCurseForgeKey,
  getAuditSettings,
  getCurseForgeSettings,
  saveCurseForgeKey,
  updateAuditSettings,
} from "../api/settings";
import { ThemeSwitcher } from "../components/ThemeSwitcher";
import type { AuditSettingsOut } from "../types/audit";
import type { HealthResponse } from "../types/health";
import type { CurseForgeSettingsStatus } from "../types/modpack";
import type { UpdateCheckResponse } from "../types/updates";

interface SettingsPageProps {
  health?: HealthResponse | null;
  updateStatus?: UpdateCheckResponse | null;
  checkingUpdates?: boolean;
  onRefreshHealth?: () => void;
  onCheckUpdates?: () => void;
  onOpenUpdateModal?: () => void;
}

export function SettingsPage({
  health = null,
  updateStatus = null,
  checkingUpdates = false,
  onRefreshHealth,
  onCheckUpdates,
  onOpenUpdateModal,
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

  async function loadStatus() {
    setLoading(true);
    try {
      const [cfData, auditData] = await Promise.all([
        getCurseForgeSettings(),
        getAuditSettings(),
      ]);
      setStatus(cfData);
      setAuditSettings(auditData);
      setRetentionInput(String(auditData.retention_days));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load settings.");
    } finally {
      setLoading(false);
    }
  }

  useEffect(() => {
    void loadStatus();
  }, []);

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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-vp-text">Settings</h1>
        <p className="text-sm text-vp-muted">
          Manage appearance, encrypted API credentials, and integration settings.
        </p>
      </div>

      <section className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-center justify-between gap-4">
          <div>
            <h2 className="text-base font-semibold text-vp-text">Appearance</h2>
            <p className="mt-1 text-sm text-vp-muted">
              Theme preference is stored locally in this browser. Live Console stays dark for log
              readability.
            </p>
          </div>
          <ThemeSwitcher />
        </div>
      </section>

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

      <section className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
          <div>
            <h2 className="text-base font-semibold text-vp-text">CurseForge API Key</h2>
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
            <label htmlFor="cf-api-key" className="block text-sm font-medium text-vp-text-secondary">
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
      </section>

      <section className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
          <div>
            <h2 className="text-base font-semibold text-vp-text">Audit Log Retention</h2>
            <p className="mt-1 text-sm text-vp-muted">
              Older security and administrative audit entries are pruned automatically at startup
              and daily at 03:15 UTC.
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

        <form noValidate onSubmit={(e) => void handleSaveRetention(e)} className="mt-4 space-y-4">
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
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{retentionError}</p>
            )}
          </div>

          {auditSettings && (
            <p className="text-xs text-vp-muted">
              Environment default: {auditSettings.default_retention_days} days · Maximum stored
              entries: {auditSettings.max_rows.toLocaleString()}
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
      </section>

      <section className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-vp-border pb-4">
          <div>
            <h2 className="text-base font-semibold text-vp-text">System Status &amp; Updates</h2>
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
              {updateStatus?.enabled && updateStatus.update_available && updateStatus.latest_version && (
                <button
                  type="button"
                  onClick={onOpenUpdateModal}
                  className="rounded-full bg-vp-accent-soft px-2.5 py-0.5 text-xs font-semibold text-vp-accent ring-1 ring-vp-accent/35 hover:bg-vp-accent/20"
                >
                  Update available: v{updateStatus.latest_version} →
                </button>
              )}
              {updateStatus?.enabled && !updateStatus.update_available && !updateStatus.check_failed && (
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
      </section>
    </div>
  );
}
