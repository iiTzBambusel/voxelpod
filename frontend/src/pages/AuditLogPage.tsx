import { useCallback, useEffect, useMemo, useState } from "react";
import { downloadAuditExport, listAuditLogs, type AuditExportFormat } from "../api/audit";
import { listServers } from "../api/servers";
import { useI18n, type TranslateFn } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
import type { AuditCategory, AuditLogEntry, AuditLogListResponse, AuditOutcome } from "../types/audit";
import type { Server } from "../types/server";

interface AuditLogPageProps {
  initialServerId?: string;
  onOpenServer: (serverId: string) => void;
  onOpenSettings: () => void;
}

const CATEGORY_VALUES: AuditCategory[] = [
  "auth",
  "security",
  "server",
  "console",
  "config",
  "backup",
  "schedule",
  "player",
  "files",
  "mods",
  "datapacks",
  "webhook",
  "settings",
];

const OUTCOME_VALUES: AuditOutcome[] = ["success", "failure", "denied"];

type TimeRange = "all" | "24h" | "7d" | "30d";

function outcomeBadgeClass(outcome: string): string {
  if (outcome === "success") {
    return "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30";
  }
  if (outcome === "denied") {
    return "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-200 dark:ring-amber-500/30";
  }
  return "bg-rose-500/12 text-rose-700 ring-1 ring-rose-500/35 dark:bg-rose-500/15 dark:text-rose-200 dark:ring-rose-500/30";
}

function formatOutcome(outcome: string, t: TranslateFn): string {
  if (outcome === "success") return t("audit.outcomes.success");
  if (outcome === "denied") return t("audit.outcomes.denied");
  if (outcome === "failure") return t("audit.outcomes.failure");
  return outcome;
}

function formatCategory(category: string, t: TranslateFn): string {
  if ((CATEGORY_VALUES as string[]).includes(category)) {
    return t(`audit.categories.${category}`);
  }
  return category;
}

function resolveFromDate(range: TimeRange): string | undefined {
  if (range === "all") return undefined;
  const now = Date.now();
  const ms =
    range === "24h"
      ? 24 * 60 * 60 * 1000
      : range === "7d"
        ? 7 * 24 * 60 * 60 * 1000
        : 30 * 24 * 60 * 60 * 1000;
  return new Date(now - ms).toISOString();
}

export function AuditLogPage({
  initialServerId,
  onOpenServer,
  onOpenSettings,
}: AuditLogPageProps) {
  const { t, formatDateTime, formatNumber } = useI18n();
  const [data, setData] = useState<AuditLogListResponse | null>(null);
  const [servers, setServers] = useState<Server[]>([]);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [search, setSearch] = useState("");
  const [category, setCategory] = useState<AuditCategory | "">("");
  const [outcome, setOutcome] = useState<AuditOutcome | "">("");
  const [serverId, setServerId] = useState(initialServerId ?? "");
  const [timeRange, setTimeRange] = useState<TimeRange>("all");
  const [page, setPage] = useState(1);
  const [exporting, setExporting] = useState<AuditExportFormat | null>(null);
  const pageSize = 50;

  useEffect(() => {
    setServerId(initialServerId ?? "");
    setPage(1);
  }, [initialServerId]);

  useEffect(() => {
    void listServers({ page: 1, page_size: 100 })
      .then((res) => setServers(res.items))
      .catch(() => undefined);
  }, []);

  const loadLogs = useCallback(async () => {
    setLoading(true);
    try {
      const res = await listAuditLogs({
        category,
        outcome,
        serverId: serverId || undefined,
        search: search.trim() || undefined,
        fromDate: resolveFromDate(timeRange),
        page,
        pageSize,
      });
      setData(res);
      setError(null);
    } catch (err) {
      setError(translateApiError(err, t, "audit.errors.load"));
    } finally {
      setLoading(false);
    }
  }, [category, outcome, serverId, search, timeRange, page, t]);

  useEffect(() => {
    void loadLogs();
  }, [loadLogs]);

  const totalPages = useMemo(() => {
    if (!data || data.total === 0) return 1;
    return Math.max(1, Math.ceil(data.total / data.page_size));
  }, [data]);

  const hasActiveFilters = Boolean(search.trim() || category || outcome || serverId || timeRange !== "all");

  function clearFilters() {
    setSearch("");
    setCategory("");
    setOutcome("");
    setServerId("");
    setTimeRange("all");
    setPage(1);
  }

  async function handleExport(format: AuditExportFormat) {
    setExporting(format);
    setError(null);
    try {
      await downloadAuditExport(
        {
          category,
          outcome,
          serverId: serverId || undefined,
          search: search.trim() || undefined,
          fromDate: resolveFromDate(timeRange),
        },
        format,
      );
    } catch (err) {
      setError(translateApiError(err, t, "audit.errors.export"));
    } finally {
      setExporting(null);
    }
  }

  return (
    <div className="space-y-5">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-xl font-semibold text-vp-text">{t("audit.title")}</h1>
          <p className="text-sm text-vp-muted">{t("audit.subtitle")}</p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          {data && (
            <button
              type="button"
              onClick={onOpenSettings}
              className="rounded-lg border border-vp-border bg-vp-surface px-3 py-1.5 text-xs text-vp-text-secondary hover:bg-vp-elevated"
            >
              {renderRichText(
                t("audit.retention_badge", {
                  days: data.retention_days,
                  max: formatNumber(data.max_rows),
                }),
                {
                  days: (children) => <strong className="text-vp-text">{children}</strong>,
                },
              )}
            </button>
          )}
          <button
            type="button"
            onClick={() => void handleExport("json")}
            disabled={loading || exporting !== null || !data || data.total === 0}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
          >
            {exporting === "json" ? t("audit.exporting_json") : t("audit.export_json")}
          </button>
          <button
            type="button"
            onClick={() => void handleExport("csv")}
            disabled={loading || exporting !== null || !data || data.total === 0}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
          >
            {exporting === "csv" ? t("audit.exporting_csv") : t("audit.export_csv")}
          </button>
          <button
            type="button"
            onClick={() => void loadLogs()}
            disabled={loading}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-50"
          >
            {loading ? t("audit.refreshing") : t("audit.refresh")}
          </button>
        </div>
      </div>

      <section className="rounded-2xl border border-vp-border bg-vp-surface p-4">
        <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-5">
          <div className="lg:col-span-2">
            <label htmlFor="audit-search" className="block text-xs font-medium text-vp-muted">
              {t("audit.search_label")}
            </label>
            <input
              id="audit-search"
              type="search"
              autoComplete="off"
              autoCorrect="off"
              autoCapitalize="none"
              spellCheck={false}
              value={search}
              onChange={(e) => {
                setSearch(e.target.value);
                setPage(1);
              }}
              placeholder={t("audit.search_placeholder")}
              className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text placeholder-vp-subtle focus:border-vp-accent focus:outline-none"
            />
          </div>

          <div>
            <label htmlFor="audit-category" className="block text-xs font-medium text-vp-muted">
              {t("audit.category_label")}
            </label>
            <select
              id="audit-category"
              value={category}
              onChange={(e) => {
                setCategory(e.target.value as AuditCategory | "");
                setPage(1);
              }}
              className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
            >
              <option value="">{t("audit.all_categories")}</option>
              {CATEGORY_VALUES.map((val) => (
                <option key={val} value={val}>
                  {t(`audit.categories.${val}`)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="audit-outcome" className="block text-xs font-medium text-vp-muted">
              {t("audit.outcome_label")}
            </label>
            <select
              id="audit-outcome"
              value={outcome}
              onChange={(e) => {
                setOutcome(e.target.value as AuditOutcome | "");
                setPage(1);
              }}
              className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
            >
              <option value="">{t("audit.all_outcomes")}</option>
              {OUTCOME_VALUES.map((val) => (
                <option key={val} value={val}>
                  {t(`audit.outcomes.${val}`)}
                </option>
              ))}
            </select>
          </div>

          <div>
            <label htmlFor="audit-range" className="block text-xs font-medium text-vp-muted">
              {t("audit.timeframe_label")}
            </label>
            <select
              id="audit-range"
              value={timeRange}
              onChange={(e) => {
                setTimeRange(e.target.value as TimeRange);
                setPage(1);
              }}
              className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
            >
              <option value="all">{t("audit.range_all")}</option>
              <option value="24h">{t("audit.range_24h")}</option>
              <option value="7d">{t("audit.range_7d")}</option>
              <option value="30d">{t("audit.range_30d")}</option>
            </select>
          </div>
        </div>

        <div className="mt-3 flex flex-wrap items-end justify-between gap-3">
          <div className="w-full sm:w-72">
            <label htmlFor="audit-server" className="block text-xs font-medium text-vp-muted">
              {t("audit.server_label")}
            </label>
            <select
              id="audit-server"
              value={serverId}
              onChange={(e) => {
                setServerId(e.target.value);
                setPage(1);
              }}
              className="mt-1 block w-full rounded-lg border border-vp-border-strong bg-vp-input px-3 py-1.5 text-sm text-vp-text focus:border-vp-accent focus:outline-none"
            >
              <option value="">{t("audit.all_servers")}</option>
              {servers.map((srv) => (
                <option key={srv.id} value={srv.id}>
                  {srv.name} ({srv.id})
                </option>
              ))}
              {serverId && !servers.some((srv) => srv.id === serverId) && (
                <option value={serverId}>{serverId}</option>
              )}
            </select>
          </div>

          {hasActiveFilters && (
            <button
              type="button"
              onClick={clearFilters}
              className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
            >
              {t("audit.clear_filters")}
            </button>
          )}
        </div>
      </section>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {loading && !data ? (
        <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
          {t("audit.loading")}
        </div>
      ) : data && data.items.length === 0 ? (
        <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
          {t("audit.empty")}
        </div>
      ) : (
        data && (
          <div className="space-y-3">
            {/* Desktop table */}
            <div className="hidden overflow-x-auto rounded-2xl border border-vp-border bg-vp-surface md:block">
              <table className="w-full border-collapse text-left text-sm">
                <thead>
                  <tr className="border-b border-vp-border bg-vp-surface-muted/60 text-xs font-medium text-vp-muted">
                    <th className="px-4 py-3">{t("audit.col_time")}</th>
                    <th className="px-4 py-3">{t("audit.col_outcome")}</th>
                    <th className="px-4 py-3">{t("audit.col_category")}</th>
                    <th className="px-4 py-3">{t("audit.col_actor")}</th>
                    <th className="px-4 py-3">{t("audit.col_summary")}</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-vp-border">
                  {data.items.map((entry) => (
                    <AuditRow
                      key={entry.id}
                      entry={entry}
                      onOpenServer={onOpenServer}
                      t={t}
                      formatDateTime={formatDateTime}
                    />
                  ))}
                </tbody>
              </table>
            </div>

            {/* Mobile cards */}
            <div className="space-y-2.5 md:hidden">
              {data.items.map((entry) => (
                <AuditCard
                  key={entry.id}
                  entry={entry}
                  onOpenServer={onOpenServer}
                  t={t}
                  formatDateTime={formatDateTime}
                />
              ))}
            </div>

            <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-vp-border bg-vp-surface px-4 py-2.5 text-xs text-vp-muted">
              <span>
                {t("audit.pagination_showing", {
                  from: formatNumber((data.page - 1) * data.page_size + 1),
                  to: formatNumber(Math.min(data.page * data.page_size, data.total)),
                  total: formatNumber(data.total),
                })}
              </span>
              <div className="flex items-center gap-2">
                <button
                  type="button"
                  disabled={page <= 1 || loading}
                  onClick={() => setPage((p) => Math.max(1, p - 1))}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1 font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {t("audit.previous")}
                </button>
                <span>{t("audit.page_of", { page, total: totalPages })}</span>
                <button
                  type="button"
                  disabled={page >= totalPages || loading}
                  onClick={() => setPage((p) => Math.min(totalPages, p + 1))}
                  className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1 font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                >
                  {t("audit.next")}
                </button>
              </div>
            </div>
          </div>
        )
      )}
    </div>
  );
}

function AuditRow({
  entry,
  onOpenServer,
  t,
  formatDateTime,
}: {
  entry: AuditLogEntry;
  onOpenServer: (serverId: string) => void;
  t: TranslateFn;
  formatDateTime: (value: string | number | Date) => string;
}) {
  return (
    <tr className="align-top hover:bg-vp-surface-muted/40">
      <td className="whitespace-nowrap px-4 py-3 text-xs text-vp-muted" title={entry.created_at}>
        {formatDateTime(entry.created_at)}
      </td>
      <td className="whitespace-nowrap px-4 py-3">
        <span
          className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${outcomeBadgeClass(entry.outcome)}`}
        >
          {formatOutcome(entry.outcome, t)}
        </span>
      </td>
      <td className="whitespace-nowrap px-4 py-3 text-xs">
        <span className="rounded-md border border-vp-border-strong bg-vp-surface-muted px-2 py-0.5 font-medium text-vp-text-secondary">
          {formatCategory(entry.category, t)}
        </span>
        <div className="mt-1 font-mono text-[11px] text-vp-muted">{entry.action}</div>
      </td>
      <td className="px-4 py-3 text-xs">
        <div className="font-medium text-vp-text">
          {entry.actor_name ?? entry.actor_type}
        </div>
        <div className="font-mono text-[11px] text-vp-muted">
          {entry.ip_address ?? entry.actor_type}
        </div>
      </td>
      <td className="px-4 py-3 text-xs">
        <p className="text-sm text-vp-text">{entry.summary}</p>
        <div className="mt-1 flex flex-wrap items-center gap-2 text-[11px] text-vp-muted">
          {entry.server_id && (
            <button
              type="button"
              onClick={() => onOpenServer(entry.server_id!)}
              className="font-mono text-vp-accent underline hover:text-vp-accent-hover"
            >
              {entry.server_id}
            </button>
          )}
          {entry.target_label && (
            <span>{t("audit.target_prefix", { target: entry.target_label })}</span>
          )}
        </div>
        {entry.details && Object.keys(entry.details).length > 0 && (
          <details className="mt-1.5">
            <summary className="cursor-pointer text-[11px] font-medium text-vp-accent hover:text-vp-accent-hover">
              {t("audit.details")}
            </summary>
            <pre className="mt-1 max-w-xl overflow-x-auto rounded-lg border border-vp-border bg-vp-surface-muted p-2 font-mono text-[11px] text-vp-text-secondary">
              {JSON.stringify(entry.details, null, 2)}
            </pre>
          </details>
        )}
      </td>
    </tr>
  );
}

function AuditCard({
  entry,
  onOpenServer,
  t,
  formatDateTime,
}: {
  entry: AuditLogEntry;
  onOpenServer: (serverId: string) => void;
  t: TranslateFn;
  formatDateTime: (value: string | number | Date) => string;
}) {
  return (
    <article className="rounded-xl border border-vp-border bg-vp-surface p-3.5 text-xs">
      <div className="flex flex-wrap items-center justify-between gap-2">
        <div className="flex items-center gap-2">
          <span
            className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${outcomeBadgeClass(entry.outcome)}`}
          >
            {formatOutcome(entry.outcome, t)}
          </span>
          <span className="rounded-md border border-vp-border-strong bg-vp-surface-muted px-2 py-0.5 font-medium text-vp-text-secondary">
            {formatCategory(entry.category, t)}
          </span>
        </div>
        <span className="text-[11px] text-vp-muted" title={entry.created_at}>
          {formatDateTime(entry.created_at)}
        </span>
      </div>

      <p className="mt-2 text-sm text-vp-text">{entry.summary}</p>
      <div className="mt-1.5 flex flex-wrap items-center gap-x-3 gap-y-1 text-[11px] text-vp-muted">
        <span className="font-mono">{entry.action}</span>
        <span>
          {t("audit.actor_prefix", { actor: entry.actor_name ?? entry.actor_type })}
        </span>
        {entry.ip_address && <span className="font-mono">{entry.ip_address}</span>}
        {entry.server_id && (
          <button
            type="button"
            onClick={() => onOpenServer(entry.server_id!)}
            className="font-mono text-vp-accent underline hover:text-vp-accent-hover"
          >
            {entry.server_id}
          </button>
        )}
      </div>

      {entry.details && Object.keys(entry.details).length > 0 && (
        <details className="mt-2">
          <summary className="cursor-pointer text-[11px] font-medium text-vp-accent hover:text-vp-accent-hover">
            {t("audit.details")}
          </summary>
          <pre className="mt-1 overflow-x-auto rounded-lg border border-vp-border bg-vp-surface-muted p-2 font-mono text-[11px] text-vp-text-secondary">
            {JSON.stringify(entry.details, null, 2)}
          </pre>
        </details>
      )}
    </article>
  );
}
