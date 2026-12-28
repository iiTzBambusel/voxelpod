import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { JvmFlagsPreset } from "../types/server";
import {
  getJvmPresetMeta,
  getJvmPresetOptions,
  getJvmPresetWarnings,
  getRecommendedJvmPreset,
} from "../utils/jvmPresets";

interface ServerJvmFlagsSelectProps {
  idPrefix: string;
  value: JvmFlagsPreset;
  onChange: (nextPreset: JvmFlagsPreset) => void;
  memoryMb: number;
  image: string;
  mcType?: string;
  hostCpuCores?: number | null;
  hostArch?: string | null;
}

export function ServerJvmFlagsSelect({
  idPrefix,
  value,
  onChange,
  memoryMb,
  image,
  mcType,
  hostCpuCores,
  hostArch,
}: ServerJvmFlagsSelectProps) {
  const { t } = useI18n();
  const selectId = `${idPrefix}-jvm-flags`;
  const recommended = getRecommendedJvmPreset({
    memoryMb,
    image,
    mcType,
    hostCpuCores,
  });
  const presetOptions = getJvmPresetOptions(t);
  const selectedMeta = getJvmPresetMeta(value, t);
  const recommendedMeta = getJvmPresetMeta(recommended, t);
  const { hardError, softWarnings } = getJvmPresetWarnings(
    {
      preset: value,
      memoryMb,
      image,
      hostCpuCores,
      hostArch,
    },
    t,
  );

  return (
    <div className="space-y-2">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <label htmlFor={selectId} className="text-sm font-medium text-vp-text-secondary">
          {t("server.jvm_presets.label")}
        </label>
        {value !== recommended ? (
          <button
            type="button"
            onClick={() => onChange(recommended)}
            className="rounded-md border border-vp-accent/35 bg-vp-accent-soft px-2 py-0.5 text-[11px] font-medium text-vp-accent hover:bg-vp-accent hover:text-white"
          >
            {t("server.jvm_presets.recommended_button", { label: recommendedMeta.label })}
          </button>
        ) : (
          <span className="rounded-md border border-emerald-500/35 bg-emerald-500/10 px-2 py-0.5 text-[11px] font-medium text-emerald-700 dark:text-emerald-300">
            {t("server.jvm_presets.recommended_badge")}
          </span>
        )}
      </div>

      <select
        id={selectId}
        value={value}
        onChange={(e) => onChange(e.target.value as JvmFlagsPreset)}
        aria-invalid={Boolean(hardError)}
        className={`block w-full rounded-lg border bg-vp-input px-3 py-2 text-sm text-vp-text focus:outline-none ${
          hardError
            ? "border-rose-500 focus:border-rose-500"
            : "border-vp-border-strong focus:border-vp-accent"
        }`}
      >
        {presetOptions.map((opt) => (
          <option key={opt.value} value={opt.value}>
            {opt.label}
            {opt.value === recommended
              ? t("server.jvm_presets.recommended_option_suffix")
              : ""}
          </option>
        ))}
      </select>

      <p className="text-[11px] text-vp-muted">{selectedMeta.summary}</p>

      {hardError && (
        <div
          role="alert"
          className="rounded-lg border border-rose-500/40 bg-rose-500/10 p-2.5 text-xs text-rose-700 dark:text-rose-200"
        >
          <span className="font-semibold">{t("server.jvm_presets.incompatible_title")}</span>{" "}
          {hardError}
        </div>
      )}

      {softWarnings.length > 0 && (
        <div className="space-y-1 rounded-lg border border-amber-500/35 bg-amber-500/10 p-2.5 text-xs text-amber-800 dark:text-amber-200">
          {softWarnings.map((warning) => (
            <p key={warning}>{warning}</p>
          ))}
        </div>
      )}

      <details className="rounded-lg border border-vp-border bg-vp-surface-muted p-2.5 text-xs">
        <summary className="cursor-pointer font-medium text-vp-text-secondary">
          {t("server.jvm_presets.guide_summary")}
        </summary>
        <div className="mt-2.5 space-y-2.5 border-t border-vp-border/70 pt-2.5 text-[11px] text-vp-muted">
          <div className="overflow-x-auto">
            <table className="w-full border-collapse text-left">
              <thead>
                <tr className="border-b border-vp-border text-vp-text-secondary">
                  <th className="py-1 pr-3 font-medium">{t("server.jvm_presets.table_preset")}</th>
                  <th className="py-1 pr-3 font-medium">{t("server.jvm_presets.table_gc")}</th>
                  <th className="py-1 pr-3 font-medium">{t("server.jvm_presets.table_java_mc")}</th>
                  <th className="py-1 font-medium">{t("server.jvm_presets.table_best_for")}</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-vp-border/60">
                {presetOptions.map((opt) => (
                  <tr key={opt.value}>
                    <td className="py-1.5 pr-3 font-medium text-vp-text">{opt.label}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{opt.gcType}</td>
                    <td className="py-1.5 pr-3 whitespace-nowrap">{opt.javaAndMc}</td>
                    <td className="py-1.5">{opt.bestFor}</td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
          <p>
            {renderRichText(t("server.jvm_presets.ram_bar_note"), {
              bold: (content) => <strong className="text-vp-text-secondary">{content}</strong>,
              medium: (content) => <span className="font-medium">{content}</span>,
              code: (content) => <code className="font-mono">{content}</code>,
            })}
          </p>
          <p>
            {renderRichText(t("server.jvm_presets.perf_tip"), {
              bold: (content) => <strong className="text-vp-text-secondary">{content}</strong>,
            })}
          </p>
        </div>
      </details>
    </div>
  );
}
