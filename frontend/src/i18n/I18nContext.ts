import { createContext, useContext } from "react";
import type {
  Locale,
  LocalePreference,
  TranslateFn,
} from "./index.ts";

export type { TranslateFn };

export interface I18nContextValue {
  locale: Locale;
  preference: LocalePreference;
  detectedBrowserLocale: Locale;
  setPreference: (next: LocalePreference) => void;
  t: TranslateFn;
  formatDateTime: (value: string | number | Date, options?: Intl.DateTimeFormatOptions) => string;
  formatDate: (value: string | number | Date, options?: Intl.DateTimeFormatOptions) => string;
  formatNumber: (value: number, options?: Intl.NumberFormatOptions) => string;
}

export const I18nContext = createContext<I18nContextValue | null>(null);

export function useI18n(): I18nContextValue {
  const ctx = useContext(I18nContext);
  if (!ctx) {
    throw new Error("useI18n must be used inside <I18nProvider>");
  }
  return ctx;
}
