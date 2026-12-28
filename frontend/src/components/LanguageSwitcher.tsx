import { hasTranslationKey, type Locale, type LocalePreference } from "../i18n/index.ts";
import { useI18n } from "../i18n/I18nContext.ts";

interface LanguageSwitcherProps {
  compact?: boolean;
}

const COMPACT_OPTIONS: ReadonlyArray<{ id: Locale; labelKey: "common.language.short_en" | "common.language.short_de" }> = [
  { id: "en", labelKey: "common.language.short_en" },
  { id: "de", labelKey: "common.language.short_de" },
];

const FULL_OPTIONS: ReadonlyArray<LocalePreference> = ["auto", "en", "de"];

export function LanguageSwitcher({ compact = false }: LanguageSwitcherProps) {
  const { locale, preference, detectedBrowserLocale, setPreference, t } = useI18n();

  if (compact) {
    return (
      <div
        role="radiogroup"
        aria-label={t("common.language.aria_label")}
        className="inline-flex items-center rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5"
      >
        {COMPACT_OPTIONS.map((opt) => {
          const active = locale === opt.id;
          const fullLabel = t(`common.language.${opt.id}`);
          return (
            <button
              key={opt.id}
              type="button"
              role="radio"
              aria-checked={active}
              aria-label={fullLabel}
              title={fullLabel}
              onClick={() => setPreference(opt.id)}
              className={`inline-flex items-center rounded-md px-2 py-1 text-xs font-medium transition-colors ${
                active
                  ? "bg-vp-accent text-white shadow-xs"
                  : "text-vp-muted hover:text-vp-text"
              }`}
            >
              {t(opt.labelKey)}
            </button>
          );
        })}
      </div>
    );
  }

  const detectedName = hasTranslationKey(`common.language.${detectedBrowserLocale}`)
    ? t(`common.language.${detectedBrowserLocale}`)
    : detectedBrowserLocale.toUpperCase();

  return (
    <div
      role="radiogroup"
      aria-label={t("common.language.aria_label")}
      className="inline-flex items-center rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5"
    >
      {FULL_OPTIONS.map((opt) => {
        const active = preference === opt;
        const label =
          opt === "auto"
            ? t("common.language.auto_with_detected", { detected: detectedName })
            : t(`common.language.${opt}`);
        return (
          <button
            key={opt}
            type="button"
            role="radio"
            aria-checked={active}
            aria-label={label}
            title={label}
            onClick={() => setPreference(opt)}
            className={`inline-flex items-center rounded-md px-3 py-1.5 text-xs font-medium transition-colors ${
              active
                ? "bg-vp-accent text-white shadow-xs"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            {label}
          </button>
        );
      })}
    </div>
  );
}
