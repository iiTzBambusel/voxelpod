import { useCallback, useEffect, useRef, useState } from "react";
import {
  clearServerCrashes,
  deleteServerCrash,
  fetchServerCrashDetail,
  fetchServerCrashes,
} from "../api/servers";
import { translateApiError } from "../i18n/apiErrors";
import { useI18n } from "../i18n/I18nContext";
import type { CrashCauseCode, ServerCrash, ServerCrashDetail } from "../types/server";
import { copyTextWithFallback } from "../utils/clipboard";
import { HelpLink } from "./HelpLink";

function formatCrashTimestamp(iso: string, locale: string): string {
  try {
    return new Intl.DateTimeFormat(locale, {
      dateStyle: "medium",
      timeStyle: "medium",
    }).format(new Date(iso));
  } catch {
    return iso;
  }
}

interface CrashDiagnosticsModalProps {
  open: boolean;
  serverId: string;
  serverName: string;
  onClose: () => void;
  onOpenDocs?: (docPath: string) => void;
  onChanged?: () => void;
}

const CAUSE_BADGE_STYLES: Record<CrashCauseCode, string> = {
  container_oom:
    "bg-rose-500/15 text-rose-700 ring-1 ring-rose-500/35 dark:text-rose-200",
  java_heap_oom:
    "bg-rose-500/15 text-rose-700 ring-1 ring-rose-500/35 dark:text-rose-200",
  java_version_mismatch:
    "bg-amber-500/15 text-amber-800 ring-1 ring-amber-500/35 dark:text-amber-200",
  eula_not_accepted:
    "bg-amber-500/15 text-amber-800 ring-1 ring-amber-500/35 dark:text-amber-200",
  port_in_use:
    "bg-amber-500/15 text-amber-800 ring-1 ring-amber-500/35 dark:text-amber-200",
  world_corrupt:
    "bg-rose-500/15 text-rose-700 ring-1 ring-rose-500/35 dark:text-rose-200",
  mod_or_plugin_error:
    "bg-amber-500/15 text-amber-800 ring-1 ring-amber-500/35 dark:text-amber-200",
  startup_failed:
    "bg-amber-500/15 text-amber-800 ring-1 ring-amber-500/35 dark:text-amber-200",
  unknown:
    "bg-vp-elevated text-vp-text-secondary ring-1 ring-vp-border-strong",
};

export function CrashDiagnosticsModal({
  open,
  serverId,
  serverName,
  onClose,
  onOpenDocs,
  onChanged,
}: CrashDiagnosticsModalProps) {
  const { locale, t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);

  const [items, setItems] = useState<ServerCrash[]>([]);
  const [selectedId, setSelectedId] = useState<string | null>(null);
  const [detail, setDetail] = useState<ServerCrashDetail | null>(null);
  const [loadingList, setLoadingList] = useState(false);
  const [loadingDetail, setLoadingDetail] = useState(false);
  const [busy, setBusy] = useState(false);
  const [confirmClear, setConfirmClear] = useState(false);
  const [copied, setCopied] = useState(false);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (open && !dialog.open) {
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open]);

  const loadDetail = useCallback(
    async (crashId: string) => {
      setLoadingDetail(true);
      setError(null);
      try {
        const res = await fetchServerCrashDetail(serverId, crashId);
        setDetail(res);
      } catch (err) {
        setError(translateApiError(err, t, "server.crashes.errors.load_failed"));
      } finally {
        setLoadingDetail(false);
      }
    },
    [serverId, t],
  );

  const loadCrashes = useCallback(async () => {
    setLoadingList(true);
    setError(null);
    setConfirmClear(false);
    try {
      const res = await fetchServerCrashes(serverId);
      setItems(res.items);
      if (res.items.length > 0) {
        const nextId = res.items[0].id;
        setSelectedId(nextId);
        await loadDetail(nextId);
      } else {
        setSelectedId(null);
        setDetail(null);
      }
    } catch (err) {
      setError(translateApiError(err, t, "server.crashes.errors.load_failed"));
    } finally {
      setLoadingList(false);
    }
  }, [loadDetail, serverId, t]);

  useEffect(() => {
    if (open) {
      setCopied(false);
      void loadCrashes();
    }
  }, [open, loadCrashes]);

  async function handleSelect(crashId: string) {
    setSelectedId(crashId);
    setCopied(false);
    await loadDetail(crashId);
  }

  async function handleDeleteOne(crashId: string) {
    setBusy(true);
    setError(null);
    try {
      await deleteServerCrash(serverId, crashId);
      onChanged?.();
      await loadCrashes();
    } catch (err) {
      setError(translateApiError(err, t, "server.crashes.errors.delete_failed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleClearAll() {
    setBusy(true);
    setError(null);
    try {
      await clearServerCrashes(serverId);
      setItems([]);
      setSelectedId(null);
      setDetail(null);
      setConfirmClear(false);
      onChanged?.();
    } catch (err) {
      setError(translateApiError(err, t, "server.crashes.errors.clear_failed"));
    } finally {
      setBusy(false);
    }
  }

  async function handleCopyLog() {
    if (!detail?.log_content) return;
    const ok = await copyTextWithFallback(detail.log_content);
    if (ok) {
      setCopied(true);
      window.setTimeout(() => setCopied(false), 2000);
    }
  }

  function handleDownloadLog() {
    if (!detail?.log_content) return;
    const safeSlug =
      serverName
        .toLowerCase()
        .replace(/[^a-z0-9]+/g, "-")
        .replace(/^-+|-+$/g, "") || "server";
    const ts = detail.occurred_at.replace(/[:.]/g, "-");
    const blob = new Blob([detail.log_content], { type: "text/plain;charset=utf-8" });
    const url = URL.createObjectURL(blob);
    const link = document.createElement("a");
    link.href = url;
    link.download = `${safeSlug}-crash-${ts}.log`;
    document.body.appendChild(link);
    link.click();
    document.body.removeChild(link);
    URL.revokeObjectURL(url);
  }

  if (!open) {
    return null;
  }

  return (
    <dialog
      ref={dialogRef}
      onCancel={(e) => {
        e.preventDefault();
        onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current) {
          onClose();
        }
      }}
      className="m-auto w-full max-w-[95vw] sm:w-[90vw] sm:max-w-5xl max-h-[90vh] overflow-hidden rounded-2xl border border-vp-border bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-slate-950/75 open:flex open:flex-col"
    >
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-vp-border px-5 py-4">
        <div className="flex items-center gap-2">
          <div>
            <h2 className="text-base font-semibold text-vp-text">
              {t("server.crashes.modal_title")}
            </h2>
            <p className="text-xs text-vp-muted">
              {t("server.crashes.modal_subtitle", { name: serverName })}
            </p>
          </div>
          <HelpLink
            to="/docs/console-and-players#crash-diagnostics"
            onNavigate={(docPath: string) => {
              onClose();
              onOpenDocs?.(docPath);
            }}
            label={t("server.crashes.help_label")}
          />
        </div>

        <div className="flex items-center gap-2">
          {items.length > 0 && !confirmClear && (
            <button
              type="button"
              disabled={busy}
              onClick={() => setConfirmClear(true)}
              className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
            >
              {t("server.crashes.clear_all")}
            </button>
          )}
          {confirmClear && (
            <div className="flex items-center gap-1.5">
              <button
                type="button"
                disabled={busy}
                onClick={() => void handleClearAll()}
                className="rounded-lg bg-rose-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-rose-700 disabled:opacity-40"
              >
                {t("server.crashes.confirm_clear")}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => setConfirmClear(false)}
                className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1.5 text-xs text-vp-text-secondary hover:bg-vp-elevated"
              >
                {t("common.actions.cancel")}
              </button>
            </div>
          )}
          <button
            type="button"
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
          >
            {t("common.actions.close")}
          </button>
        </div>
      </div>

      <div className="flex-1 overflow-y-auto p-5 vp-scrollbar">
        {error && (
          <div
            role="alert"
            className="mb-4 rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-xs text-rose-700 dark:text-rose-200"
          >
            {error}
          </div>
        )}

        {loadingList ? (
          <div className="py-12 text-center text-sm text-vp-muted">
            {t("common.states.loading")}
          </div>
        ) : items.length === 0 ? (
          <div className="rounded-xl border border-vp-border bg-vp-surface-muted/60 p-8 text-center">
            <p className="text-sm font-medium text-vp-text">
              {t("server.crashes.empty_title")}
            </p>
            <p className="mt-1 text-xs text-vp-muted">
              {t("server.crashes.empty_body")}
            </p>
          </div>
        ) : (
          <div className="grid grid-cols-1 gap-4 lg:grid-cols-12">
            <div className="space-y-2 lg:col-span-4">
              <p className="text-xs font-medium text-vp-muted">
                {t("server.crashes.history_heading", { count: items.length })}
              </p>
              <div className="max-h-[420px] space-y-2 overflow-y-auto pr-1 vp-scrollbar">
                {items.map((item) => {
                  const isSelected = item.id === selectedId;
                  return (
                    <button
                      key={item.id}
                      type="button"
                      onClick={() => void handleSelect(item.id)}
                      className={`w-full rounded-xl border p-3 text-left transition-colors ${
                        isSelected
                          ? "border-vp-accent bg-vp-accent-soft/60"
                          : "border-vp-border bg-vp-surface-muted/50 hover:bg-vp-elevated"
                      }`}
                    >
                      <div className="flex flex-wrap items-center justify-between gap-1.5">
                        <span
                          className={`inline-flex rounded-full px-2 py-0.5 text-[11px] font-medium ${CAUSE_BADGE_STYLES[item.cause_code]}`}
                        >
                          {t(`server.crashes.causes.${item.cause_code}.label`)}
                        </span>
                        {item.exit_code !== null && (
                          <span className="font-mono text-[11px] text-vp-muted">
                            {t("server.crashes.exit_code", { code: item.exit_code })}
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 text-xs text-vp-text-secondary">
                        {formatCrashTimestamp(item.occurred_at, locale)}
                      </p>
                    </button>
                  );
                })}
              </div>
            </div>

            <div className="lg:col-span-8">
              {loadingDetail || !detail ? (
                <div className="rounded-xl border border-vp-border bg-vp-surface-muted/50 p-6 text-sm text-vp-muted">
                  {t("common.states.loading")}
                </div>
              ) : (
                <div className="space-y-4 rounded-xl border border-vp-border bg-vp-surface-muted/40 p-4">
                  <div className="flex flex-wrap items-start justify-between gap-3">
                    <div>
                      <div className="flex flex-wrap items-center gap-2">
                        <span
                          className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-medium ${CAUSE_BADGE_STYLES[detail.cause_code]}`}
                        >
                          {t(`server.crashes.causes.${detail.cause_code}.label`)}
                        </span>
                        {detail.oom_killed && (
                          <span className="inline-flex rounded-full bg-rose-500/15 px-2 py-0.5 text-xs font-medium text-rose-700 ring-1 ring-rose-500/35 dark:text-rose-200">
                            OOMKilled
                          </span>
                        )}
                        {detail.exit_code !== null && (
                          <span className="font-mono text-xs text-vp-muted">
                            {t("server.crashes.exit_code", { code: detail.exit_code })}
                          </span>
                        )}
                      </div>
                      <p className="mt-1.5 text-xs text-vp-muted">
                        {formatCrashTimestamp(detail.occurred_at, locale)}
                      </p>
                    </div>

                    <button
                      type="button"
                      disabled={busy}
                      onClick={() => void handleDeleteOne(detail.id)}
                      className="rounded-lg border border-rose-500/35 bg-rose-500/10 px-2.5 py-1 text-xs font-medium text-rose-700 hover:bg-rose-500/20 disabled:opacity-40 dark:text-rose-200"
                    >
                      {t("server.crashes.delete_one")}
                    </button>
                  </div>

                  <div className="rounded-xl border border-vp-border bg-vp-surface p-3 text-xs text-vp-text-secondary">
                    <p className="font-semibold text-vp-text">
                      {t("server.crashes.advice_heading")}
                    </p>
                    <p className="mt-1">
                      {t(`server.crashes.causes.${detail.cause_code}.advice`)}
                    </p>
                    {detail.cause_summary && (
                      <p className="mt-2 rounded-lg bg-vp-surface-muted px-2.5 py-1.5 font-mono text-[11px] text-vp-text break-all">
                        {detail.cause_summary}
                      </p>
                    )}
                  </div>

                  <div>
                    <div className="mb-2 flex flex-wrap items-center justify-between gap-2">
                      <span className="text-xs font-medium text-vp-text-secondary">
                        {t("server.crashes.log_heading", { count: detail.log_line_count })}
                        {detail.log_truncated ? ` · ${t("server.crashes.log_truncated")}` : ""}
                      </span>
                      {detail.log_content && (
                        <div className="flex items-center gap-2">
                          <button
                            type="button"
                            onClick={() => void handleCopyLog()}
                            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                          >
                            {copied
                              ? t("server.crashes.copied")
                              : t("server.crashes.copy_log")}
                          </button>
                          <button
                            type="button"
                            onClick={handleDownloadLog}
                            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-2.5 py-1 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                          >
                            {t("server.crashes.download_log")}
                          </button>
                        </div>
                      )}
                    </div>

                    {detail.log_content ? (
                      <pre className="max-h-72 overflow-auto rounded-xl border border-vp-border bg-slate-950 p-3 font-mono text-[11px] leading-relaxed text-slate-200 vp-scrollbar">
                        {detail.log_content}
                      </pre>
                    ) : (
                      <p className="rounded-xl border border-vp-border bg-vp-surface p-4 text-xs text-vp-muted">
                        {t("server.crashes.no_log_available")}
                      </p>
                    )}
                  </div>
                </div>
              )}
            </div>
          </div>
        )}
      </div>
    </dialog>
  );
}
