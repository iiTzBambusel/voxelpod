import { useEffect, useState, type FormEvent } from "react";
import { ApiError } from "../api/client";
import {
  deleteCurseForgeKey,
  getCurseForgeSettings,
  saveCurseForgeKey,
} from "../api/settings";
import type { CurseForgeSettingsStatus } from "../types/modpack";

export function SettingsPage() {
  const [status, setStatus] = useState<CurseForgeSettingsStatus | null>(null);
  const [loading, setLoading] = useState(true);
  const [apiKey, setApiKey] = useState("");
  const [verify, setVerify] = useState(true);
  const [saving, setSaving] = useState(false);
  const [removing, setRemoving] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldError, setFieldError] = useState<string | null>(null);
  const [notice, setNotice] = useState<string | null>(null);

  async function loadStatus() {
    setLoading(true);
    try {
      const data = await getCurseForgeSettings();
      setStatus(data);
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

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-xl font-semibold text-white">Settings</h1>
        <p className="text-sm text-slate-400">
          Manage encrypted API credentials and integration settings.
        </p>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/30 bg-rose-500/10 p-3.5 text-sm text-rose-200"
        >
          {error}
        </div>
      )}

      {notice && (
        <div className="rounded-xl border border-emerald-500/30 bg-emerald-500/10 p-3.5 text-sm text-emerald-200">
          {notice}
        </div>
      )}

      <section className="rounded-2xl border border-slate-800 bg-slate-900/60 p-4 sm:p-6">
        <div className="flex flex-wrap items-start justify-between gap-4 border-b border-slate-800 pb-4">
          <div>
            <h2 className="text-base font-semibold text-white">CurseForge API Key</h2>
            <p className="mt-1 text-sm text-slate-400">
              Required to search and browse CurseForge modpacks in VoxelPod. Stored encrypted
              with AES-256-GCM and never returned to the browser.
            </p>
          </div>
          {!loading && status && (
            <span
              className={`inline-flex items-center rounded-full px-2.5 py-0.5 text-xs font-medium ${
                status.configured
                  ? "bg-emerald-500/15 text-emerald-300 ring-1 ring-emerald-500/30"
                  : "bg-slate-800 text-slate-400 ring-1 ring-slate-700"
              }`}
            >
              {status.configured ? "Configured" : "Not configured"}
            </span>
          )}
        </div>

        {status?.configured && status.updated_at && (
          <p className="mt-3 text-xs text-slate-400">
            Last updated: {new Date(status.updated_at).toLocaleString()}
          </p>
        )}

        <form noValidate onSubmit={(e) => void handleSave(e)} className="mt-4 space-y-4">
          <div>
            <label htmlFor="cf-api-key" className="block text-sm font-medium text-slate-200">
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
              className={`mt-1.5 block w-full rounded-lg border bg-slate-950 px-3 py-2 text-sm text-white focus:outline-none ${
                fieldError
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-slate-700 focus:border-emerald-500"
              }`}
            />
            {fieldError && <p className="mt-1 text-xs text-rose-400">{fieldError}</p>}
            <p className="mt-1.5 text-xs text-slate-400">
              You can create a free key in the{" "}
              <a
                href="https://console.curseforge.com/"
                target="_blank"
                rel="noopener noreferrer"
                className="text-emerald-400 underline hover:text-emerald-300"
              >
                CurseForge Developer Console
              </a>
              . Modrinth and FTB work without an API key.
            </p>
          </div>

          <label className="flex items-center gap-2 text-xs text-slate-300">
            <input
              type="checkbox"
              checked={verify}
              onChange={(e) => setVerify(e.target.checked)}
              className="h-4 w-4 rounded border-slate-700 bg-slate-950 text-emerald-600 focus:ring-emerald-500"
            />
            Verify key with CurseForge before saving
          </label>

          <div className="flex flex-wrap items-center gap-3 pt-1">
            <button
              type="submit"
              disabled={saving || !apiKey.trim()}
              className="rounded-lg bg-emerald-600 px-4 py-2 text-sm font-semibold text-white hover:bg-emerald-500 disabled:opacity-50"
            >
              {saving ? "Saving..." : status?.configured ? "Update Key" : "Save Key"}
            </button>

            {status?.configured && (
              <button
                type="button"
                onClick={() => void handleDelete()}
                disabled={removing}
                className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-4 py-2 text-sm font-medium text-rose-200 hover:bg-rose-500/20 disabled:opacity-50"
              >
                {removing ? "Removing..." : "Remove Key"}
              </button>
            )}
          </div>
        </form>
      </section>
    </div>
  );
}
