import { useCallback, useEffect, useMemo, useState, type ReactNode } from "react";
import {
  applyLocale,
  detectBrowserLocale,
  formatDate as formatLocaleDate,
  formatDateTime as formatLocaleDateTime,
  formatNumber as formatLocaleNumber,
  readStoredLocalePreference,
  resolveLocale,
  translate,
  type Locale,
  type LocalePreference,
  type TranslationKey,
  type TranslationParams,
} from "./index.ts";
import { I18nContext } from "./I18nContext.ts";

export function I18nProvider({ children }: { children: ReactNode }) {
  const [preference, setPreferenceState] = useState<LocalePreference>(() =>
    readStoredLocalePreference(),
  );
  const [detectedBrowserLocale] = useState<Locale>(() => detectBrowserLocale());
  const [locale, setLocale] = useState<Locale>(() =>
    resolveLocale(readStoredLocalePreference()),
  );

  const setPreference = useCallback((next: LocalePreference) => {
    setPreferenceState(next);
    setLocale(applyLocale(next));
  }, []);

  useEffect(() => {
    setLocale(applyLocale(preference));
  }, [preference]);

  const t = useCallback(
    (key: TranslationKey | (string & {}), params?: TranslationParams) =>
      translate(locale, key, params),
    [locale],
  );

  const formatDateTime = useCallback(
    (value: string | number | Date, options?: Intl.DateTimeFormatOptions) =>
      formatLocaleDateTime(locale, value, options),
    [locale],
  );

  const formatDate = useCallback(
    (value: string | number | Date, options?: Intl.DateTimeFormatOptions) =>
      formatLocaleDate(locale, value, options),
    [locale],
  );

  const formatNumber = useCallback(
    (value: number, options?: Intl.NumberFormatOptions) =>
      formatLocaleNumber(locale, value, options),
    [locale],
  );

  const value = useMemo(
    () => ({
      locale,
      preference,
      detectedBrowserLocale,
      setPreference,
      t,
      formatDateTime,
      formatDate,
      formatNumber,
    }),
    [
      locale,
      preference,
      detectedBrowserLocale,
      setPreference,
      t,
      formatDateTime,
      formatDate,
      formatNumber,
    ],
  );

  return <I18nContext.Provider value={value}>{children}</I18nContext.Provider>;
}
