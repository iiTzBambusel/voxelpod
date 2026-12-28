import { useI18n } from "../i18n/I18nContext";
import { renderRichText } from "../i18n/richText";
import type { HostResourcesResponse } from "../types/server";
import { formatBytes } from "../utils/format";

interface HostResourcesBarProps {
  resources: HostResourcesResponse | null;
}

function barColor(percent: number, warnAt = 80, critAt = 95): string {
  if (percent >= critAt) {
    return "bg-rose-500";
  }
  if (percent >= warnAt) {
    return "bg-amber-500";
  }
  return "bg-emerald-500";
}

export function HostResourcesBar({ resources }: HostResourcesBarProps) {
  const { locale, t, formatNumber } = useI18n();

  if (!resources || !resources.available) {
    return null;
  }

  function formatGb(mb: number | null): string {
    if (mb === null || !Number.isFinite(mb)) {
      return t("dashboard.host.na");
    }
    return `${formatNumber(mb / 1024, { minimumFractionDigits: 1, maximumFractionDigits: 1 })} GB`;
  }

  const cpuPct = Math.min(100, Math.max(0, resources.cpu_percent));
  const memPct = Math.min(100, Math.max(0, resources.memory_percent));
  const diskPct = Math.min(100, Math.max(0, resources.disk_percent ?? 0));
  const hasDisk =
    resources.disk_total_bytes !== null && resources.disk_total_bytes > 0;
  const allocPct = Math.max(0, resources.running_allocated_percent ?? 0);

  return (
    <section aria-label={t("dashboard.host.section_aria")} className="space-y-2.5">
      <div className="grid grid-cols-1 gap-3 md:grid-cols-3">
        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">{t("dashboard.host.cpu_title")}</span>
            <span className="font-mono font-semibold text-vp-text">
              {formatNumber(cpuPct, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%
            </span>
          </div>
          <div
            role="progressbar"
            aria-label={t("dashboard.host.cpu_aria")}
            aria-valuenow={Math.round(cpuPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(cpuPct, 80, 95)}`}
              style={{ width: `${cpuPct}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            {t("dashboard.host.cpu_cores", { count: resources.cpu_cores })}
          </p>
        </div>

        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">{t("dashboard.host.ram_title")}</span>
            <span className="font-mono font-semibold text-vp-text">
              {formatGb(resources.memory_used_mb)} / {formatGb(resources.memory_total_mb)} (
              {formatNumber(memPct, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%)
            </span>
          </div>
          <div
            role="progressbar"
            aria-label={t("dashboard.host.ram_aria")}
            aria-valuenow={Math.round(memPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(memPct, 80, 95)}`}
              style={{ width: `${memPct}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            {t("dashboard.host.ram_detail", {
              available: formatGb(resources.memory_available_mb),
              allocated: formatGb(resources.allocated_running_memory_mb),
            })}
          </p>
        </div>

        <div className="rounded-xl border border-vp-border bg-vp-surface p-3.5">
          <div className="flex items-center justify-between text-xs">
            <span className="font-medium text-vp-muted">{t("dashboard.host.disk_title")}</span>
            <span className="font-mono font-semibold text-vp-text">
              {hasDisk
                ? `${formatBytes(resources.disk_used_bytes, locale)} / ${formatBytes(resources.disk_total_bytes, locale)} (${formatNumber(diskPct, { minimumFractionDigits: 1, maximumFractionDigits: 1 })}%)`
                : t("dashboard.host.na")}
            </span>
          </div>
          <div
            role="progressbar"
            aria-label={t("dashboard.host.disk_aria")}
            aria-valuenow={Math.round(diskPct)}
            aria-valuemin={0}
            aria-valuemax={100}
            className="mt-2 h-2 w-full overflow-hidden rounded-full bg-vp-elevated"
          >
            <div
              className={`h-full transition-all duration-300 ${barColor(diskPct, 80, 90)}`}
              style={{ width: `${hasDisk ? diskPct : 0}%` }}
            />
          </div>
          <p className="mt-1.5 text-[11px] text-vp-subtle">
            {hasDisk
              ? t("dashboard.host.disk_free", {
                  free: formatBytes(resources.disk_free_bytes, locale),
                })
              : t("dashboard.host.disk_unavailable")}
          </p>
        </div>
      </div>

      {resources.overcommit_warning && (
        <div
          role="status"
          className={`rounded-xl border px-3.5 py-2.5 text-xs ${
            allocPct >= resources.confirm_threshold_percent
              ? "border-rose-500/40 bg-rose-500/10 text-rose-700 dark:text-rose-200"
              : "border-amber-500/40 bg-amber-500/10 text-amber-800 dark:text-amber-200"
          }`}
        >
          <span className="font-semibold">{t("dashboard.host.overcommit_title")}</span>{" "}
          {renderRichText(
            t("dashboard.host.overcommit_body", {
              allocated: resources.allocated_running_memory_mb,
              percent: formatNumber(allocPct, { minimumFractionDigits: 1, maximumFractionDigits: 1 }),
              total: resources.memory_total_mb ?? 0,
              threshold: resources.warning_threshold_percent,
            }),
            {
              highlight: (content) => <span className="font-mono font-semibold">{content}</span>,
            },
          )}
        </div>
      )}
    </section>
  );
}
