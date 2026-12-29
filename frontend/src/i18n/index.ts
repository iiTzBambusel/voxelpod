import enAudit from "./locales/en/audit.json" with { type: "json" };
import enAuth from "./locales/en/auth.json" with { type: "json" };
import enBackups from "./locales/en/backups.json" with { type: "json" };
import enCommon from "./locales/en/common.json" with { type: "json" };
import enDashboard from "./locales/en/dashboard.json" with { type: "json" };
import enDatapacks from "./locales/en/datapacks.json" with { type: "json" };
import enDocs from "./locales/en/docs.json" with { type: "json" };
import enErrors from "./locales/en/errors.json" with { type: "json" };
import enFiles from "./locales/en/files.json" with { type: "json" };
import enModpacks from "./locales/en/modpacks.json" with { type: "json" };
import enMods from "./locales/en/mods.json" with { type: "json" };
import enPlayers from "./locales/en/players.json" with { type: "json" };
import enServer from "./locales/en/server.json" with { type: "json" };
import enSettings from "./locales/en/settings.json" with { type: "json" };
import enWebhooks from "./locales/en/webhooks.json" with { type: "json" };

import deAudit from "./locales/de/audit.json" with { type: "json" };
import deAuth from "./locales/de/auth.json" with { type: "json" };
import deBackups from "./locales/de/backups.json" with { type: "json" };
import deCommon from "./locales/de/common.json" with { type: "json" };
import deDashboard from "./locales/de/dashboard.json" with { type: "json" };
import deDatapacks from "./locales/de/datapacks.json" with { type: "json" };
import deDocs from "./locales/de/docs.json" with { type: "json" };
import deErrors from "./locales/de/errors.json" with { type: "json" };
import deFiles from "./locales/de/files.json" with { type: "json" };
import deModpacks from "./locales/de/modpacks.json" with { type: "json" };
import deMods from "./locales/de/mods.json" with { type: "json" };
import dePlayers from "./locales/de/players.json" with { type: "json" };
import deServer from "./locales/de/server.json" with { type: "json" };
import deSettings from "./locales/de/settings.json" with { type: "json" };
import deWebhooks from "./locales/de/webhooks.json" with { type: "json" };

export type Locale = "en" | "de";
export type LocalePreference = "auto" | Locale;
export type TranslationParams = Record<string, string | number | boolean>;

export const LOCALE_STORAGE_KEY = "voxelpod_locale";

type PrefixKeys<Prefix extends string, T extends Record<string, string>> = {
  [K in keyof T & string as `${Prefix}.${K}`]: string;
};

function prefixNamespace<Prefix extends string, T extends Record<string, string>>(
  prefix: Prefix,
  entries: T,
): PrefixKeys<Prefix, T> {
  const result: Record<string, string> = {};
  for (const [key, value] of Object.entries(entries)) {
    result[`${prefix}.${key}`] = value;
  }
  return result as PrefixKeys<Prefix, T>;
}

export const RAW_LOCALES = {
  en: {
    common: enCommon,
    auth: enAuth,
    dashboard: enDashboard,
    datapacks: enDatapacks,
    server: enServer,
    modpacks: enModpacks,
    mods: enMods,
    backups: enBackups,
    files: enFiles,
    players: enPlayers,
    webhooks: enWebhooks,
    settings: enSettings,
    audit: enAudit,
    docs: enDocs,
    errors: enErrors,
  },
  de: {
    common: deCommon,
    auth: deAuth,
    dashboard: deDashboard,
    datapacks: deDatapacks,
    server: deServer,
    modpacks: deModpacks,
    mods: deMods,
    backups: deBackups,
    files: deFiles,
    players: dePlayers,
    webhooks: deWebhooks,
    settings: deSettings,
    audit: deAudit,
    docs: deDocs,
    errors: deErrors,
  },
} as const;

const EN_MESSAGES = {
  ...prefixNamespace("common", enCommon),
  ...prefixNamespace("auth", enAuth),
  ...prefixNamespace("dashboard", enDashboard),
  ...prefixNamespace("datapacks", enDatapacks),
  ...prefixNamespace("server", enServer),
  ...prefixNamespace("modpacks", enModpacks),
  ...prefixNamespace("mods", enMods),
  ...prefixNamespace("backups", enBackups),
  ...prefixNamespace("files", enFiles),
  ...prefixNamespace("players", enPlayers),
  ...prefixNamespace("webhooks", enWebhooks),
  ...prefixNamespace("settings", enSettings),
  ...prefixNamespace("audit", enAudit),
  ...prefixNamespace("docs", enDocs),
  ...prefixNamespace("errors", enErrors),
} as const;

export type TranslationKey = keyof typeof EN_MESSAGES;
export type TranslateFn = (key: TranslationKey | (string & {}), params?: TranslationParams) => string;

const DE_MESSAGES: Record<string, string> = {
  ...prefixNamespace("common", deCommon),
  ...prefixNamespace("auth", deAuth),
  ...prefixNamespace("dashboard", deDashboard),
  ...prefixNamespace("datapacks", deDatapacks),
  ...prefixNamespace("server", deServer),
  ...prefixNamespace("modpacks", deModpacks),
  ...prefixNamespace("mods", deMods),
  ...prefixNamespace("backups", deBackups),
  ...prefixNamespace("files", deFiles),
  ...prefixNamespace("players", dePlayers),
  ...prefixNamespace("webhooks", deWebhooks),
  ...prefixNamespace("settings", deSettings),
  ...prefixNamespace("audit", deAudit),
  ...prefixNamespace("docs", deDocs),
  ...prefixNamespace("errors", deErrors),
};

export const MESSAGES: Record<Locale, Record<string, string>> = {
  en: EN_MESSAGES,
  de: DE_MESSAGES,
};

const INTL_LOCALE_TAG: Record<Locale, string> = {
  en: "en-US",
  de: "de-DE",
};

const pluralRulesCache = new Map<Locale, Intl.PluralRules>();
const dateTimeFormatterCache = new Map<string, Intl.DateTimeFormat>();
const numberFormatterCache = new Map<string, Intl.NumberFormat>();

function getPluralRules(locale: Locale): Intl.PluralRules {
  let rules = pluralRulesCache.get(locale);
  if (!rules) {
    rules = new Intl.PluralRules(locale);
    pluralRulesCache.set(locale, rules);
  }
  return rules;
}

function getDateTimeFormatter(
  locale: Locale,
  options?: Intl.DateTimeFormatOptions,
): Intl.DateTimeFormat {
  const cacheKey = `${locale}:${options ? JSON.stringify(options) : "default"}`;
  let formatter = dateTimeFormatterCache.get(cacheKey);
  if (!formatter) {
    formatter = new Intl.DateTimeFormat(INTL_LOCALE_TAG[locale], options);
    dateTimeFormatterCache.set(cacheKey, formatter);
  }
  return formatter;
}

function getNumberFormatter(
  locale: Locale,
  options?: Intl.NumberFormatOptions,
): Intl.NumberFormat {
  const cacheKey = `${locale}:${options ? JSON.stringify(options) : "default"}`;
  let formatter = numberFormatterCache.get(cacheKey);
  if (!formatter) {
    formatter = new Intl.NumberFormat(INTL_LOCALE_TAG[locale], options);
    numberFormatterCache.set(cacheKey, formatter);
  }
  return formatter;
}

export function detectBrowserLocale(languages?: readonly string[]): Locale {
  let candidates: readonly string[] = [];
  if (languages && languages.length > 0) {
    candidates = languages;
  } else if (typeof navigator !== "undefined") {
    if (Array.isArray(navigator.languages) && navigator.languages.length > 0) {
      candidates = navigator.languages;
    } else if (typeof navigator.language === "string" && navigator.language) {
      candidates = [navigator.language];
    }
  }

  for (const raw of candidates) {
    const lowered = raw.trim().toLowerCase();
    if (lowered.startsWith("de")) {
      return "de";
    }
    if (lowered.startsWith("en")) {
      return "en";
    }
  }
  return "en";
}

export function readStoredLocalePreference(): LocalePreference {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      const raw = window.localStorage.getItem(LOCALE_STORAGE_KEY);
      if (raw === "auto" || raw === "en" || raw === "de") {
        return raw;
      }
    }
  } catch {
    // Ignore storage errors in restricted browser contexts.
  }
  return "auto";
}

export function resolveLocale(
  preference: LocalePreference,
  browserLanguages?: readonly string[],
): Locale {
  if (preference === "en" || preference === "de") {
    return preference;
  }
  return detectBrowserLocale(browserLanguages);
}

export function applyLocale(preference: LocalePreference): Locale {
  try {
    if (typeof window !== "undefined" && window.localStorage) {
      window.localStorage.setItem(LOCALE_STORAGE_KEY, preference);
    }
  } catch {
    // Ignore storage errors in restricted browser contexts.
  }

  const resolved = resolveLocale(preference);
  if (typeof document !== "undefined" && document.documentElement) {
    document.documentElement.lang = resolved;
  }
  return resolved;
}

export function hasTranslationKey(key: string): boolean {
  return Object.hasOwn(EN_MESSAGES, key);
}

export function translate(
  locale: Locale,
  key: TranslationKey | (string & {}),
  params?: TranslationParams,
): string {
  const activeCatalog = MESSAGES[locale];
  const fallbackCatalog = MESSAGES.en;

  let template: string | undefined;
  if (params && typeof params.count === "number" && Number.isFinite(params.count)) {
    const category = getPluralRules(locale).select(params.count);
    const pluralKey = `${key}_${category}`;
    template = activeCatalog[pluralKey] ?? fallbackCatalog[pluralKey];
  }
  if (template === undefined) {
    template = activeCatalog[key] ?? fallbackCatalog[key] ?? key;
  }

  if (!params) {
    return template;
  }
  return template.replace(/\{\{([a-zA-Z0-9_]+)\}\}/g, (match, name: string) => {
    if (!Object.hasOwn(params, name)) {
      return match;
    }
    return String(params[name]);
  });
}

export function formatDateTime(
  locale: Locale,
  value: string | number | Date,
  options?: Intl.DateTimeFormatOptions,
): string {
  const date = value instanceof Date ? value : new Date(value);
  if (Number.isNaN(date.getTime())) {
    return "—";
  }
  return getDateTimeFormatter(locale, options).format(date);
}

export function formatDate(
  locale: Locale,
  value: string | number | Date,
  options?: Intl.DateTimeFormatOptions,
): string {
  return formatDateTime(locale, value, options ?? { dateStyle: "medium" });
}

export function formatNumber(
  locale: Locale,
  value: number,
  options?: Intl.NumberFormatOptions,
): string {
  if (!Number.isFinite(value)) {
    return "—";
  }
  return getNumberFormatter(locale, options).format(value);
}
