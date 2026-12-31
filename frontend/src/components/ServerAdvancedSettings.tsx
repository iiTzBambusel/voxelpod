import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import { getJavaImageOptions } from "../utils/format";

interface ServerAdvancedSettingsProps {
  idPrefix: string;
  image: string;
  onImageChange: (nextImage: string) => void;
  retentionDays: number;
  onRetentionDaysChange: (days: number) => void;
  retentionError?: string;
  onClearRetentionError?: () => void;
}

export function ServerAdvancedSettings({
  idPrefix,
  image,
  onImageChange,
  retentionDays,
  onRetentionDaysChange,
  retentionError,
  onClearRetentionError,
}: ServerAdvancedSettingsProps) {
  const { t } = useI18n();
  const javaOptions = getJavaImageOptions(t);
  const hasCustomImage = !javaOptions.some((opt) => opt.value === image);

  return (
    <details className="rounded-lg border border-vp-border bg-vp-surface-muted p-3">
      <summary className="cursor-pointer text-xs font-medium text-vp-text-secondary">
        {t("server.advanced.summary")}
      </summary>

      <div className="mt-3 space-y-4 border-t border-vp-border/70 pt-3">
        <div>
          <label htmlFor={`${idPrefix}-image`} className="block text-xs font-medium text-vp-muted">
            {t("server.advanced.java_runtime_label")}
          </label>
          <select
            id={`${idPrefix}-image`}
            value={image}
            onChange={(e) => onImageChange(e.target.value)}
            className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-xs text-vp-text focus:border-vp-accent focus:outline-none"
          >
            {javaOptions.map((opt) => (
              <option key={opt.value} value={opt.value}>
                {opt.label}
              </option>
            ))}
            {hasCustomImage && <option value={image}>{image}</option>}
          </select>
          <p className="mt-1 text-[11px] text-vp-subtle">
            {renderRichText(t("server.advanced.java_runtime_hint"), {
              code: (content) => <code className="font-mono">{content}</code>,
            })}
          </p>
        </div>

        <div className="space-y-1.5">
          <div className="max-w-xs">
            <label
              htmlFor={`${idPrefix}-mc-log-retention`}
              className="block text-xs font-medium text-vp-muted"
            >
              {t("server.advanced.log_retention_label")}
            </label>
            <input
              id={`${idPrefix}-mc-log-retention`}
              type="number"
              autoComplete="off"
              min={0}
              max={3650}
              value={retentionDays}
              onChange={(e) => {
                const parsed = Number.parseInt(e.target.value, 10);
                onRetentionDaysChange(Number.isNaN(parsed) ? 0 : parsed);
                onClearRetentionError?.();
              }}
              className={`mt-1 block w-full rounded-lg border bg-vp-input px-3 py-1.5 text-xs text-vp-text focus:outline-none ${
                retentionError
                  ? "border-rose-500 focus:border-rose-500"
                  : "border-vp-border-strong focus:border-vp-accent"
              }`}
            />
            {retentionError && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-400">{retentionError}</p>
            )}
          </div>
          <p className="text-[11px] text-vp-subtle">
            {renderRichText(t("server.advanced.log_retention_hint"), {
              code: (content) => <code className="font-mono">{content}</code>,
            })}
          </p>
        </div>
      </div>
    </details>
  );
}
