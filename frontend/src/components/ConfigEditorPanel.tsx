import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { fetchServerConfig, restartServer, updateServerConfig } from "../api/servers";
import type { RuntimeState, ServerConfigResponse } from "../types/server";
import { HelpLink } from "./HelpLink";

interface ConfigEditorPanelProps {
  serverId: string;
  runtimeState: RuntimeState;
  onServerRestarted?: () => void;
  onConfigSaved?: () => void;
  focusPropertyKey?: string | null;
  onFocusPropertyHandled?: () => void;
  returnToLabel?: string | null;
  onReturn?: () => void;
  onOpenDocs?: (path: string) => void;
}

interface CuratedFieldDef {
  key: string;
  label: string;
  type: "text" | "number" | "boolean" | "select";
  defaultValue: string;
  min?: number;
  max?: number;
  options?: Array<{ value: string; label: string }>;
  section: "Gameplay" | "World & Performance" | "Access & Security";
}

const CURATED_FIELDS: CuratedFieldDef[] = [
  {
    key: "gamemode",
    label: "Gamemode",
    type: "select",
    defaultValue: "survival",
    options: [
      { value: "survival", label: "Survival" },
      { value: "creative", label: "Creative" },
      { value: "adventure", label: "Adventure" },
      { value: "spectator", label: "Spectator" },
    ],
    section: "Gameplay",
  },
  {
    key: "difficulty",
    label: "Difficulty",
    type: "select",
    defaultValue: "easy",
    options: [
      { value: "peaceful", label: "Peaceful" },
      { value: "easy", label: "Easy" },
      { value: "normal", label: "Normal" },
      { value: "hard", label: "Hard" },
    ],
    section: "Gameplay",
  },
  {
    key: "max-players",
    label: "Max Players",
    type: "number",
    defaultValue: "20",
    min: 1,
    max: 10000,
    section: "Gameplay",
  },
  { key: "pvp", label: "Enable PvP", type: "boolean", defaultValue: "true", section: "Gameplay" },
  {
    key: "hardcore",
    label: "Hardcore Mode",
    type: "boolean",
    defaultValue: "false",
    section: "Gameplay",
  },
  {
    key: "force-gamemode",
    label: "Force Gamemode on Join",
    type: "boolean",
    defaultValue: "false",
    section: "Gameplay",
  },
  {
    key: "motd",
    label: "MOTD",
    type: "text",
    defaultValue: "A Minecraft Server",
    section: "Gameplay",
  },
  {
    key: "level-name",
    label: "World Name",
    type: "text",
    defaultValue: "world",
    section: "World & Performance",
  },
  {
    key: "level-seed",
    label: "World Seed",
    type: "text",
    defaultValue: "",
    section: "World & Performance",
  },
  {
    key: "view-distance",
    label: "View Distance",
    type: "number",
    defaultValue: "10",
    min: 3,
    max: 32,
    section: "World & Performance",
  },
  {
    key: "simulation-distance",
    label: "Simulation Distance",
    type: "number",
    defaultValue: "10",
    min: 3,
    max: 32,
    section: "World & Performance",
  },
  {
    key: "spawn-protection",
    label: "Spawn Protection Radius",
    type: "number",
    defaultValue: "16",
    min: 0,
    max: 1000,
    section: "World & Performance",
  },
  {
    key: "allow-nether",
    label: "Allow Nether",
    type: "boolean",
    defaultValue: "true",
    section: "World & Performance",
  },
  {
    key: "spawn-monsters",
    label: "Spawn Monsters",
    type: "boolean",
    defaultValue: "true",
    section: "World & Performance",
  },
  {
    key: "spawn-animals",
    label: "Spawn Animals",
    type: "boolean",
    defaultValue: "true",
    section: "World & Performance",
  },
  {
    key: "spawn-npcs",
    label: "Spawn Villagers / NPCs",
    type: "boolean",
    defaultValue: "true",
    section: "World & Performance",
  },
  {
    key: "online-mode",
    label: "Online Mode (Mojang Auth)",
    type: "boolean",
    defaultValue: "true",
    section: "Access & Security",
  },
  {
    key: "white-list",
    label: "Enable Whitelist",
    type: "boolean",
    defaultValue: "false",
    section: "Access & Security",
  },
  {
    key: "enforce-whitelist",
    label: "Enforce Whitelist",
    type: "boolean",
    defaultValue: "false",
    section: "Access & Security",
  },
  {
    key: "allow-flight",
    label: "Allow Flight",
    type: "boolean",
    defaultValue: "false",
    section: "Access & Security",
  },
  {
    key: "enable-command-block",
    label: "Enable Command Blocks",
    type: "boolean",
    defaultValue: "false",
    section: "Access & Security",
  },
];

const CURATED_KEYS = new Set(CURATED_FIELDS.map((f) => f.key));
const SECTIONS: Array<CuratedFieldDef["section"]> = [
  "Gameplay",
  "World & Performance",
  "Access & Security",
];
const KEY_RE = /^[A-Za-z0-9._-]{1,128}$/;

export function ConfigEditorPanel({
  serverId,
  runtimeState,
  onServerRestarted,
  onConfigSaved,
  focusPropertyKey = null,
  onFocusPropertyHandled,
  returnToLabel = null,
  onReturn,
  onOpenDocs,
}: ConfigEditorPanelProps) {
  const formRef = useRef<HTMLFormElement>(null);
  const [highlightedKey, setHighlightedKey] = useState<string | null>(null);
  const [config, setConfig] = useState<ServerConfigResponse | null>(null);
  const [draft, setDraft] = useState<Record<string, string>>({});
  const [loading, setLoading] = useState(true);
  const [saving, setSaving] = useState(false);
  const [restarting, setRestarting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});
  const [saveSuccess, setSaveSuccess] = useState(false);
  const [restartRequired, setRestartRequired] = useState(false);

  const [otherFilter, setOtherFilter] = useState("");
  const [newKey, setNewKey] = useState("");
  const [newVal, setNewVal] = useState("");
  const [newPropError, setNewPropError] = useState<string | null>(null);

  const loadConfig = useCallback(async () => {
    setLoading(true);
    setError(null);
    try {
      const res = await fetchServerConfig(serverId);
      setConfig(res);
      setDraft({ ...res.properties });
      setFieldErrors({});
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to load server.properties.");
    } finally {
      setLoading(false);
    }
  }, [serverId]);

  useEffect(() => {
    void loadConfig();
  }, [loadConfig]);

  useEffect(() => {
    if (!focusPropertyKey || loading || !config) {
      return;
    }
    const root = formRef.current;
    if (!root) {
      return;
    }
    const target = Array.from(root.querySelectorAll<HTMLElement>("[data-config-key]")).find(
      (el) => el.dataset.configKey === focusPropertyKey,
    );
    if (!target) {
      onFocusPropertyHandled?.();
      return;
    }
    target.scrollIntoView({ behavior: "smooth", block: "center" });
    const control = target.querySelector<HTMLElement>("input, select");
    control?.focus({ preventScroll: true });
    setHighlightedKey(focusPropertyKey);
    onFocusPropertyHandled?.();
    const timer = window.setTimeout(() => {
      setHighlightedKey((prev) => (prev === focusPropertyKey ? null : prev));
    }, 2500);
    return () => window.clearTimeout(timer);
  }, [focusPropertyKey, loading, config, onFocusPropertyHandled]);

  const hasChanges = useMemo(() => {
    if (!config) {
      return false;
    }
    const origKeys = Object.keys(config.properties);
    const draftKeys = Object.keys(draft);
    if (origKeys.length !== draftKeys.length) {
      return true;
    }
    return draftKeys.some((k) => config.properties[k] !== draft[k]);
  }, [config, draft]);

  const otherKeys = useMemo(() => {
    const filter = otherFilter.trim().toLowerCase();
    return Object.keys(draft)
      .filter((k) => !CURATED_KEYS.has(k.toLowerCase()))
      .filter((k) => !filter || k.toLowerCase().includes(filter))
      .sort();
  }, [draft, otherFilter]);

  function setValue(key: string, value: string) {
    setDraft((prev) => ({ ...prev, [key]: value }));
    setFieldErrors((prev) => ({ ...prev, [key]: "" }));
    setSaveSuccess(false);
  }

  function handleAddCustomProperty() {
    const cleanKey = newKey.trim();
    if (!KEY_RE.test(cleanKey)) {
      setNewPropError("Key must match A-Z, a-z, 0-9, '.', '_' or '-'.");
      return;
    }
    const lowered = cleanKey.toLowerCase();
    const managed = new Set([...(config?.locked_keys ?? []), ...(config?.hidden_keys ?? [])]);
    const isSecretKey =
      managed.has(lowered) ||
      lowered === "management-server-secret" ||
      lowered === "management-server-tls-keystore-password" ||
      lowered.endsWith(".password") ||
      lowered.endsWith("-password") ||
      lowered.endsWith(".secret") ||
      lowered.endsWith("-secret");
    if (isSecretKey) {
      setNewPropError(`'${cleanKey}' is a protected or secret property and cannot be edited.`);
      return;
    }
    if (/[\r\n\0]/.test(newVal) || newVal.length > 512) {
      setNewPropError("Value must be a single line up to 512 characters.");
      return;
    }
    setNewPropError(null);
    setValue(cleanKey, newVal);
    setNewKey("");
    setNewVal("");
  }

  async function handleSave(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const errors: Record<string, string> = {};
    for (const field of CURATED_FIELDS) {
      const raw = draft[field.key] ?? field.defaultValue;
      if (field.type === "number") {
        const parsed = Number.parseInt(raw, 10);
        if (
          !Number.isFinite(parsed) ||
          (field.min !== undefined && parsed < field.min) ||
          (field.max !== undefined && parsed > field.max)
        ) {
          errors[field.key] = `Must be between ${field.min} and ${field.max}.`;
        }
      } else if (/[\r\n\0]/.test(raw) || raw.length > 512) {
        errors[field.key] = "Must be a single line up to 512 characters.";
      }
    }

    setFieldErrors(errors);
    if (Object.keys(errors).length > 0) {
      return;
    }

    setSaving(true);
    setError(null);
    setSaveSuccess(false);
    try {
      const payloadProps: Record<string, string> = { ...draft };
      for (const field of CURATED_FIELDS) {
        if (payloadProps[field.key] === undefined) {
          payloadProps[field.key] = field.defaultValue;
        }
      }
      const updated = await updateServerConfig(serverId, { properties: payloadProps });
      setConfig(updated);
      setDraft({ ...updated.properties });
      setSaveSuccess(true);
      setRestartRequired(updated.restart_required);
      onConfigSaved?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save server.properties.");
    } finally {
      setSaving(false);
    }
  }

  async function handleRestartAfterSave() {
    setRestarting(true);
    setError(null);
    try {
      await restartServer(serverId);
      setRestartRequired(false);
      onServerRestarted?.();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to restart server.");
    } finally {
      setRestarting(false);
    }
  }

  if (loading && !config) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-6 text-center text-sm text-vp-muted">
        Loading server.properties...
      </div>
    );
  }

  return (
    <form ref={formRef} noValidate onSubmit={(e) => void handleSave(e)} className="space-y-5">
      {returnToLabel && onReturn && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-vp-accent/35 bg-vp-accent-soft px-3.5 py-2.5 text-xs text-vp-text">
          <span>Opened from {returnToLabel} settings.</span>
          <button
            type="button"
            onClick={onReturn}
            className="rounded-lg border border-vp-accent/40 bg-vp-surface px-3 py-1 text-xs font-medium text-vp-accent hover:bg-vp-elevated"
          >
            &larr; Back to {returnToLabel}
          </button>
        </div>
      )}

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {!config?.exists && (
        <div className="rounded-xl border border-vp-border bg-vp-surface p-4 text-xs text-vp-text-secondary">
          <span className="font-semibold text-vp-text">server.properties</span> has not been created
          yet. You can pre-configure settings below and save to generate it now, or start the
          server once so Minecraft generates all defaults.
        </div>
      )}

      {restartRequired && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200"
        >
          <span>
            Saved <code className="font-semibold">server.properties</code>. Restart the server to
            apply changes.
          </span>
          {(runtimeState === "running" || runtimeState === "starting") && (
            <button
              type="button"
              disabled={restarting}
              onClick={() => void handleRestartAfterSave()}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {restarting ? "Restarting..." : "Restart Server"}
            </button>
          )}
        </div>
      )}

      {saveSuccess && !restartRequired && (
        <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-200">
          Saved <code className="font-semibold">server.properties</code>.
        </div>
      )}

      {SECTIONS.map((section, sectionIdx) => (
        <div
          key={section}
          className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-5"
        >
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-vp-text">{section}</h2>
            {sectionIdx === 0 && (
              <HelpLink
                to="/docs/files-and-config#config-editor"
                label="Config Editor"
                onNavigate={onOpenDocs}
              />
            )}
          </div>
          <div className="mt-3.5 grid grid-cols-1 gap-4 sm:grid-cols-2">
            {CURATED_FIELDS.filter((f) => f.section === section).map((field) => {
              const current = draft[field.key] ?? field.defaultValue;
              const isHighlighted = highlightedKey === field.key;
              if (field.type === "boolean") {
                return (
                  <label
                    key={field.key}
                    data-config-key={field.key}
                    className={`flex items-center justify-between gap-3 rounded-lg border px-3 py-2.5 text-sm text-vp-text-secondary transition-all ${
                      isHighlighted
                        ? "border-vp-accent bg-vp-accent-soft ring-2 ring-vp-accent/80"
                        : "border-vp-border bg-vp-surface-muted"
                    }`}
                  >
                    <span>{field.label}</span>
                    <input
                      type="checkbox"
                      checked={current.toLowerCase() === "true"}
                      onChange={(e) => setValue(field.key, e.target.checked ? "true" : "false")}
                      className="h-4 w-4 rounded accent-vp-accent"
                    />
                  </label>
                );
              }
              return (
                <div key={field.key}>
                  <label
                    htmlFor={`cfg-${field.key}`}
                    className="block text-xs font-medium text-vp-text-secondary"
                  >
                    {field.label}
                  </label>
                  {field.type === "select" ? (
                    <select
                      id={`cfg-${field.key}`}
                      value={current}
                      onChange={(e) => setValue(field.key, e.target.value)}
                      className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-2 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
                    >
                      {field.options?.map((opt) => (
                        <option key={opt.value} value={opt.value}>
                          {opt.label}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id={`cfg-${field.key}`}
                      type={field.type}
                      min={field.min}
                      max={field.max}
                      value={current}
                      onChange={(e) => setValue(field.key, e.target.value)}
                      className={`mt-1 block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
                        fieldErrors[field.key]
                          ? "border-rose-500 focus:border-rose-500"
                          : "border-vp-border-strong focus:border-vp-accent"
                      }`}
                    />
                  )}
                  {fieldErrors[field.key] && (
                    <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">
                      {fieldErrors[field.key]}
                    </p>
                  )}
                </div>
              );
            })}
          </div>
        </div>
      ))}

      <details className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-5">
        <summary className="cursor-pointer text-sm font-semibold text-vp-text">
          All Other Properties ({otherKeys.length})
        </summary>
        <div className="mt-4 space-y-3">
          <input
            type="search"
            aria-label="Filter other properties"
            placeholder="Filter keys..."
            value={otherFilter}
            onChange={(e) => setOtherFilter(e.target.value)}
            className="block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:max-w-xs"
          />

          {otherKeys.length === 0 ? (
            <p className="text-xs text-vp-muted">No additional properties found.</p>
          ) : (
            <div className="grid grid-cols-1 gap-3 sm:grid-cols-2">
              {otherKeys.map((key) => (
                <div key={key}>
                  <label
                    htmlFor={`cfg-other-${key}`}
                    className="block font-mono text-xs text-vp-text-secondary"
                  >
                    {key}
                  </label>
                  <input
                    id={`cfg-other-${key}`}
                    type="text"
                    value={draft[key] ?? ""}
                    onChange={(e) => setValue(key, e.target.value)}
                    className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text focus:border-vp-accent focus:outline-none"
                  />
                </div>
              ))}
            </div>
          )}

          <div className="border-t border-vp-border pt-3">
            <p className="text-xs font-medium text-vp-text-secondary">Add Property</p>
            <div className="mt-2 flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                aria-label="New property key"
                placeholder="property-key"
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:w-56"
              />
              <input
                type="text"
                aria-label="New property value"
                placeholder="value"
                value={newVal}
                onChange={(e) => setNewVal(e.target.value)}
                className="flex-1 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
              />
              <button
                type="button"
                onClick={handleAddCustomProperty}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                + Add
              </button>
            </div>
            {newPropError && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{newPropError}</p>
            )}
          </div>
        </div>
      </details>

      <div className="rounded-2xl border border-vp-border bg-vp-surface-muted p-4 text-xs text-vp-muted">
        <p className="font-semibold text-vp-text-secondary">Managed by VoxelPod (Read-Only)</p>
        <p className="mt-1">
          <code className="text-vp-text-secondary">rcon.password</code> and other server secret/password keys
          (such as <code className="text-vp-text-secondary">management-server-secret</code> and{" "}
          <code className="text-vp-text-secondary">management-server-tls-keystore-password</code>) are
          automatically hidden from the browser and preserved safely on disk. Internal container
          bindings (<code className="text-vp-text-secondary">enable-rcon</code>,{" "}
          <code className="text-vp-text-secondary">rcon.port</code>,{" "}
          <code className="text-vp-text-secondary">server-port</code>,{" "}
          <code className="text-vp-text-secondary">server-ip</code>) are locked to keep RCON and port
          mapping safe.
        </p>
      </div>

      {returnToLabel && onReturn && saveSuccess && (
        <div
          role="status"
          className={`flex flex-wrap items-center justify-between gap-3 rounded-xl border p-3 text-xs ${
            restartRequired
              ? "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
              : "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-200"
          }`}
        >
          <span>
            {restartRequired
              ? "Saved — restart server to apply changes."
              : "Saved server.properties."}
          </span>
          {restartRequired && (runtimeState === "running" || runtimeState === "starting") && (
            <button
              type="button"
              disabled={restarting}
              onClick={() => void handleRestartAfterSave()}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {restarting ? "Restarting..." : "Restart Server"}
            </button>
          )}
        </div>
      )}

      <div
        className={`flex flex-wrap items-center gap-2.5 ${
          returnToLabel && onReturn ? "justify-between" : "justify-end"
        }`}
      >
        {returnToLabel && onReturn && (
          <button
            type="button"
            onClick={onReturn}
            className="rounded-lg border border-vp-accent/40 bg-vp-accent-soft px-4 py-2 text-sm font-medium text-vp-accent hover:bg-vp-accent/25"
          >
            &larr; Back to {returnToLabel}
          </button>
        )}
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={!hasChanges || saving}
            onClick={() => {
              if (config) {
                setDraft({ ...config.properties });
                setFieldErrors({});
                setSaveSuccess(false);
              }
            }}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            Reset
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {saving ? "Saving..." : "Save Changes"}
          </button>
        </div>
      </div>
    </form>
  );
}
