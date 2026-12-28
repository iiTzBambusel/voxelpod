import { useI18n } from "../i18n/I18nContext";
import type { ThemePreference } from "../utils/theme";
import { useTheme } from "../utils/themeContext";

interface ThemeSwitcherProps {
  compact?: boolean;
}

const OPTIONS: ReadonlyArray<{
  id: ThemePreference;
  labelKey: "common.theme.light" | "common.theme.dark" | "common.theme.system";
}> = [
  { id: "light", labelKey: "common.theme.light" },
  { id: "dark", labelKey: "common.theme.dark" },
  { id: "system", labelKey: "common.theme.system" },
];

function ThemeIcon({ kind }: { kind: ThemePreference }) {
  if (kind === "light") {
    return (
      <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className="h-3.5 w-3.5">
        <path d="M10 2a.75.75 0 01.75.75v1.5a.75.75 0 01-1.5 0v-1.5A.75.75 0 0110 2zm0 13a.75.75 0 01.75.75v1.5a.75.75 0 01-1.5 0v-1.5A.75.75 0 0110 15zm8-5a.75.75 0 01-.75.75h-1.5a.75.75 0 010-1.5h1.5A.75.75 0 0118 10zM5 10a.75.75 0 01-.75.75h-1.5a.75.75 0 010-1.5h1.5A.75.75 0 015 10zm10.657-5.657a.75.75 0 010 1.06l-1.06 1.061a.75.75 0 11-1.061-1.06l1.06-1.061a.75.75 0 011.061 0zm-9.193 9.193a.75.75 0 010 1.06l-1.06 1.061a.75.75 0 11-1.061-1.06l1.06-1.061a.75.75 0 011.061 0zm9.193 1.06a.75.75 0 01-1.06 0l-1.061-1.06a.75.75 0 111.06-1.061l1.061 1.06a.75.75 0 010 1.061zM6.464 6.464a.75.75 0 01-1.06 0l-1.061-1.06a.75.75 0 111.06-1.061l1.061 1.06a.75.75 0 010 1.061zM10 6.5a3.5 3.5 0 100 7 3.5 3.5 0 000-7z" />
      </svg>
    );
  }
  if (kind === "dark") {
    return (
      <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className="h-3.5 w-3.5">
        <path d="M17.293 13.293A8 8 0 016.707 2.707a8.001 8.001 0 1010.586 10.586z" />
      </svg>
    );
  }
  return (
    <svg viewBox="0 0 20 20" fill="currentColor" aria-hidden="true" className="h-3.5 w-3.5">
      <path
        fillRule="evenodd"
        d="M2 4.25A2.25 2.25 0 014.25 2h11.5A2.25 2.25 0 0118 4.25v8.5A2.25 2.25 0 0115.75 15h-3.105a3.501 3.501 0 001.1 1.677A.75.75 0 0113.26 18H6.74a.75.75 0 01-.484-1.323A3.501 3.501 0 007.355 15H4.25A2.25 2.25 0 012 12.75v-8.5zm1.5 0a.75.75 0 01.75-.75h11.5a.75.75 0 01.75.75v7.5a.75.75 0 01-.75.75H4.25a.75.75 0 01-.75-.75v-7.5z"
        clipRule="evenodd"
      />
    </svg>
  );
}

export function ThemeSwitcher({ compact = false }: ThemeSwitcherProps) {
  const { preference, setPreference } = useTheme();
  const { t } = useI18n();

  return (
    <div
      role="radiogroup"
      aria-label={t("common.theme.aria_label")}
      className="inline-flex items-center rounded-lg border border-vp-border-strong bg-vp-surface-muted p-0.5"
    >
      {OPTIONS.map((opt) => {
        const active = preference === opt.id;
        const label = t(opt.labelKey);
        const optionAria = t("common.theme.option_aria", { label });
        return (
          <button
            key={opt.id}
            type="button"
            role="radio"
            aria-checked={active}
            aria-label={optionAria}
            title={optionAria}
            onClick={() => setPreference(opt.id)}
            className={`inline-flex items-center gap-1.5 rounded-md font-medium transition-colors ${
              compact ? "px-2 py-1 text-xs" : "px-3 py-1.5 text-xs"
            } ${
              active
                ? "bg-vp-accent text-white shadow-xs"
                : "text-vp-muted hover:text-vp-text"
            }`}
          >
            <ThemeIcon kind={opt.id} />
            <span className={compact ? "hidden sm:inline" : ""}>{label}</span>
          </button>
        );
      })}
    </div>
  );
}
