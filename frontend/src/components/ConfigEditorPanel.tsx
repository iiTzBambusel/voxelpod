import { type FormEvent, useCallback, useEffect, useMemo, useRef, useState } from "react";
import { fetchServerConfig, restartServer, updateServerConfig } from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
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
  labelKey: string;
  type: "text" | "number" | "boolean" | "select";
  defaultValue: string;
  min?: number;
  max?: number;
  options?: Array<{ value: string; labelKey: string }>;
  section: "gameplay" | "world" | "access";
}

const CURATED_FIELDS: CuratedFieldDef[] = [
  {
    key: "gamemode",
    labelKey: "server.config.field_gamemode",
    type: "select",
    defaultValue: "survival",
    options: [
      { value: "survival", labelKey: "server.game_settings.gamemode_survival" },
      { value: "creative", labelKey: "server.game_settings.gamemode_creative" },
      { value: "adventure", labelKey: "server.game_settings.gamemode_adventure" },
      { value: "spectator", labelKey: "server.game_settings.gamemode_spectator" },
    ],
    section: "gameplay",
  },
  {
    key: "difficulty",
    labelKey: "server.config.field_difficulty",
    type: "select",
    defaultValue: "easy",
    options: [
      { value: "peaceful", labelKey: "server.game_settings.difficulty_peaceful" },
      { value: "easy", labelKey: "server.game_settings.difficulty_easy" },
      { value: "normal", labelKey: "server.game_settings.difficulty_normal" },
      { value: "hard", labelKey: "server.game_settings.difficulty_hard" },
    ],
    section: "gameplay",
  },
  {
    key: "max-players",
    labelKey: "server.config.field_max_players",
    type: "number",
    defaultValue: "20",
    min: 1,
    max: 10000,
    section: "gameplay",
  },
  {
    key: "pvp",
    labelKey: "server.config.field_pvp",
    type: "boolean",
    defaultValue: "true",
    section: "gameplay",
  },
  {
    key: "hardcore",
    labelKey: "server.config.field_hardcore",
    type: "boolean",
    defaultValue: "false",
    section: "gameplay",
  },
  {
    key: "force-gamemode",
    labelKey: "server.config.field_force_gamemode",
    type: "boolean",
    defaultValue: "false",
    section: "gameplay",
  },
  {
    key: "motd",
    labelKey: "server.config.field_motd",
    type: "text",
    defaultValue: "A Minecraft Server",
    section: "gameplay",
  },
  {
    key: "level-name",
    labelKey: "server.config.field_level_name",
    type: "text",
    defaultValue: "world",
    section: "world",
  },
  {
    key: "level-seed",
    labelKey: "server.config.field_level_seed",
    type: "text",
    defaultValue: "",
    section: "world",
  },
  {
    key: "view-distance",
    labelKey: "server.config.field_view_distance",
    type: "number",
    defaultValue: "10",
    min: 3,
    max: 32,
    section: "world",
  },
  {
    key: "simulation-distance",
    labelKey: "server.config.field_simulation_distance",
    type: "number",
    defaultValue: "10",
    min: 3,
    max: 32,
    section: "world",
  },
  {
    key: "spawn-protection",
    labelKey: "server.config.field_spawn_protection",
    type: "number",
    defaultValue: "16",
    min: 0,
    max: 1000,
    section: "world",
  },
  {
    key: "allow-nether",
    labelKey: "server.config.field_allow_nether",
    type: "boolean",
    defaultValue: "true",
    section: "world",
  },
  {
    key: "spawn-monsters",
    labelKey: "server.config.field_spawn_monsters",
    type: "boolean",
    defaultValue: "true",
    section: "world",
  },
  {
    key: "spawn-animals",
    labelKey: "server.config.field_spawn_animals",
    type: "boolean",
    defaultValue: "true",
    section: "world",
  },
  {
    key: "spawn-npcs",
    labelKey: "server.config.field_spawn_npcs",
    type: "boolean",
    defaultValue: "true",
    section: "world",
  },
  {
    key: "online-mode",
    labelKey: "server.config.field_online_mode",
    type: "boolean",
    defaultValue: "true",
    section: "access",
  },
  {
    key: "white-list",
    labelKey: "server.config.field_white_list",
    type: "boolean",
    defaultValue: "false",
    section: "access",
  },
  {
    key: "enforce-whitelist",
    labelKey: "server.config.field_enforce_whitelist",
    type: "boolean",
    defaultValue: "false",
    section: "access",
  },
  {
    key: "allow-flight",
    labelKey: "server.config.field_allow_flight",
    type: "boolean",
    defaultValue: "false",
    section: "access",
  },
  {
    key: "enable-command-block",
    labelKey: "server.config.field_enable_command_block",
    type: "boolean",
    defaultValue: "false",
    section: "access",
  },
];

const CURATED_KEYS = new Set(CURATED_FIELDS.map((f) => f.key));
const SECTIONS: Array<{ id: CuratedFieldDef["section"]; titleKey: string }> = [
  { id: "gameplay", titleKey: "server.config.section_gameplay" },
  { id: "world", titleKey: "server.config.section_world" },
  { id: "access", titleKey: "server.config.section_access" },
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
  const { t } = useI18n();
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
      setError(translateApiError(err, t, "server.config.err_load"));
    } finally {
      setLoading(false);
    }
  }, [serverId, t]);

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
      setNewPropError(t("server.config.err_key_format"));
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
      setNewPropError(t("server.config.err_key_protected", { key: cleanKey }));
      return;
    }
    if (/[\r\n\0]/.test(newVal) || newVal.length > 512) {
      setNewPropError(t("server.config.err_value_line"));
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
          errors[field.key] = t("server.config.err_number_range", {
            min: field.min ?? 0,
            max: field.max ?? 0,
          });
        }
      } else if (/[\r\n\0]/.test(raw) || raw.length > 512) {
        errors[field.key] = t("server.config.err_field_line");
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
      setError(translateApiError(err, t, "server.config.err_save"));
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
      setError(translateApiError(err, t, "server.config.err_restart"));
    } finally {
      setRestarting(false);
    }
  }

  if (loading && !config) {
    return (
      <div className="rounded-2xl border border-vp-border bg-vp-surface p-6 text-center text-sm text-vp-muted">
        {t("server.config.loading")}
      </div>
    );
  }

  return (
    <form ref={formRef} noValidate autoComplete="off" onSubmit={(e) => void handleSave(e)} className="space-y-5">
      {returnToLabel && onReturn && (
        <div className="flex flex-wrap items-center justify-between gap-2 rounded-xl border border-vp-accent/35 bg-vp-accent-soft px-3.5 py-2.5 text-xs text-vp-text">
          <span>{t("server.config.opened_from", { tab: returnToLabel })}</span>
          <button
            type="button"
            onClick={onReturn}
            className="rounded-lg border border-vp-accent/40 bg-vp-surface px-3 py-1 text-xs font-medium text-vp-accent hover:bg-vp-elevated"
          >
            &larr; {t("server.config.back_to_tab", { tab: returnToLabel })}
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
          {renderRichText(t("server.config.not_created_notice"), {
            bold: (content) => <span className="font-semibold text-vp-text">{content}</span>,
          })}
        </div>
      )}

      {restartRequired && (
        <div
          role="status"
          className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-amber-500/40 bg-amber-500/10 p-3.5 text-xs text-amber-800 dark:text-amber-200"
        >
          <span>
            {renderRichText(t("server.config.saved_restart_required"), {
              code: (content) => <code className="font-semibold">{content}</code>,
            })}
          </span>
          {(runtimeState === "running" || runtimeState === "starting") && (
            <button
              type="button"
              disabled={restarting}
              onClick={() => void handleRestartAfterSave()}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {restarting ? t("server.config.restarting") : t("server.config.restart_server")}
            </button>
          )}
        </div>
      )}

      {saveSuccess && !restartRequired && (
        <div className="rounded-xl border border-emerald-500/35 bg-emerald-500/10 p-3 text-xs text-emerald-700 dark:text-emerald-200">
          {renderRichText(t("server.config.saved"), {
            code: (content) => <code className="font-semibold">{content}</code>,
          })}
        </div>
      )}

      {SECTIONS.map((section, sectionIdx) => (
        <div
          key={section.id}
          className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-5"
        >
          <div className="flex items-center gap-2">
            <h2 className="text-sm font-semibold text-vp-text">{t(section.titleKey)}</h2>
            {sectionIdx === 0 && (
              <HelpLink
                to="/docs/files-and-config#config-editor"
                label={t("server.config.help_label")}
                onNavigate={onOpenDocs}
              />
            )}
          </div>
          <div className="mt-3.5 grid grid-cols-1 gap-4 sm:grid-cols-2">
            {CURATED_FIELDS.filter((f) => f.section === section.id).map((field) => {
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
                    <span>{t(field.labelKey)}</span>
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
                    {t(field.labelKey)}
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
                          {t(opt.labelKey)}
                        </option>
                      ))}
                    </select>
                  ) : (
                    <input
                      id={`cfg-${field.key}`}
                      type={field.type}
                      autoComplete="off"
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
          {t("server.config.other_summary", { count: otherKeys.length })}
        </summary>
        <div className="mt-4 space-y-3">
          <input
            type="search"
            autoComplete="off"
            autoCorrect="off"
            autoCapitalize="none"
            spellCheck={false}
            aria-label={t("server.config.other_filter_aria")}
            placeholder={t("server.config.other_filter_placeholder")}
            value={otherFilter}
            onChange={(e) => setOtherFilter(e.target.value)}
            className="block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:max-w-xs"
          />

          {otherKeys.length === 0 ? (
            <p className="text-xs text-vp-muted">{t("server.config.other_empty")}</p>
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
                    autoComplete="off"
                    autoCorrect="off"
                    autoCapitalize="none"
                    spellCheck={false}
                    value={draft[key] ?? ""}
                    onChange={(e) => setValue(key, e.target.value)}
                    className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text focus:border-vp-accent focus:outline-none"
                  />
                </div>
              ))}
            </div>
          )}

          <div className="border-t border-vp-border pt-3">
            <p className="text-xs font-medium text-vp-text-secondary">
              {t("server.config.add_title")}
            </p>
            <div className="mt-2 flex flex-col gap-2 sm:flex-row">
              <input
                type="text"
                autoComplete="off"
                autoCorrect="off"
                autoCapitalize="none"
                spellCheck={false}
                aria-label={t("server.config.add_key_aria")}
                placeholder={t("server.config.add_key_placeholder")}
                value={newKey}
                onChange={(e) => setNewKey(e.target.value)}
                className="rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none sm:w-56"
              />
              <input
                type="text"
                autoComplete="off"
                aria-label={t("server.config.add_value_aria")}
                placeholder={t("server.config.add_value_placeholder")}
                value={newVal}
                onChange={(e) => setNewVal(e.target.value)}
                className="flex-1 rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 font-mono text-xs text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
              />
              <button
                type="button"
                onClick={handleAddCustomProperty}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("server.config.add_button")}
              </button>
            </div>
            {newPropError && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{newPropError}</p>
            )}
          </div>
        </div>
      </details>

      <div className="rounded-2xl border border-vp-border bg-vp-surface-muted p-4 text-xs text-vp-muted">
        <p className="font-semibold text-vp-text-secondary">{t("server.config.managed_title")}</p>
        <p className="mt-1">
          {renderRichText(t("server.config.managed_body"), {
            code: (content) => <code className="text-vp-text-secondary">{content}</code>,
          })}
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
              ? t("server.config.saved_restart_short")
              : t("server.config.saved_short")}
          </span>
          {restartRequired && (runtimeState === "running" || runtimeState === "starting") && (
            <button
              type="button"
              disabled={restarting}
              onClick={() => void handleRestartAfterSave()}
              className="rounded-lg bg-amber-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-amber-500 disabled:opacity-50"
            >
              {restarting ? t("server.config.restarting") : t("server.config.restart_server")}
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
            &larr; {t("server.config.back_to_tab", { tab: returnToLabel })}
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
            {t("server.config.reset")}
          </button>
          <button
            type="submit"
            disabled={saving}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {saving ? t("server.config.saving") : t("server.config.save_changes")}
          </button>
        </div>
      </div>
    </form>
  );
}
