import { useCallback, useEffect, useId, useMemo, useRef, useState } from "react";
import { deleteWebhook, listWebhooks, testWebhook, updateWebhook } from "../api/webhooks";
import { useI18n, type TranslateFn } from "../i18n/I18nContext";
import { translateApiError } from "../i18n/apiErrors";
import { renderRichText } from "../i18n/richText";
import type {
  Webhook,
  WebhookListResponse,
  WebhookScope,
  WebhookTestResponse,
} from "../types/webhook";
import { HelpLink } from "./HelpLink";
import { WebhookModal } from "./WebhookModal";

interface WebhooksPanelProps {
  scope: WebhookScope;
  serverId?: string;
  onOpenDocs?: (path: string) => void;
}

function formatCooldown(seconds: number, t: TranslateFn): string {
  if (seconds <= 0) return t("webhooks.panel.cooldown_none");
  if (seconds % 86400 === 0) return t("webhooks.panel.cooldown_days", { count: seconds / 86400 });
  if (seconds % 3600 === 0) return t("webhooks.panel.cooldown_hours", { count: seconds / 3600 });
  if (seconds % 60 === 0) return t("webhooks.panel.cooldown_minutes", { count: seconds / 60 });
  return t("webhooks.panel.cooldown_seconds", { count: seconds });
}

function statusBadgeClass(status: string): string {
  if (status === "success") {
    return "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30";
  }
  if (status === "rate_limited") {
    return "bg-amber-500/12 text-amber-800 ring-1 ring-amber-500/35 dark:bg-amber-500/15 dark:text-amber-200 dark:ring-amber-500/30";
  }
  return "bg-rose-500/12 text-rose-700 ring-1 ring-rose-500/35 dark:bg-rose-500/15 dark:text-rose-200 dark:ring-rose-500/30";
}

function statusLabel(status: string, t: TranslateFn): string {
  if (status === "success") return t("webhooks.panel.status_delivered");
  if (status === "rate_limited") return t("webhooks.panel.status_rate_limited");
  if (status === "failed") return t("webhooks.panel.status_failed");
  return status;
}

function DeleteWebhookDialog({
  webhook,
  busy,
  onCancel,
  onConfirm,
}: {
  webhook: Webhook | null;
  busy: boolean;
  onCancel: () => void;
  onConfirm: () => void;
}) {
  const { t } = useI18n();
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) return;
    if (webhook && !dialog.open) {
      dialog.showModal();
    } else if (!webhook && dialog.open) {
      dialog.close();
    }
  }, [webhook]);

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        if (!busy) onCancel();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !busy) onCancel();
      }}
      className="m-auto w-full max-w-[95vw] max-h-[90vh] flex-col rounded-2xl border border-vp-border-strong bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="border-b border-vp-border px-6 py-4">
        <h2 id={titleId} className="text-lg font-semibold text-vp-text">
          {t("webhooks.panel.delete_title")}
        </h2>
      </div>
      <div className="space-y-3 px-6 py-5 text-sm text-vp-text-secondary">
        <p>
          {renderRichText(
            t("webhooks.panel.delete_confirm", { name: webhook?.name ?? "" }),
            {
              name: (children) => (
                <span className="font-semibold text-vp-text">{children}</span>
              ),
            },
          )}
        </p>
        <p className="text-xs text-vp-muted">{t("webhooks.panel.delete_note")}</p>
      </div>
      <div className="flex items-center justify-end gap-2 border-t border-vp-border px-6 py-4">
        <button
          type="button"
          disabled={busy}
          onClick={onCancel}
          className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
        >
          {t("webhooks.panel.cancel")}
        </button>
        <button
          type="button"
          disabled={busy}
          onClick={onConfirm}
          className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-500 disabled:opacity-50"
        >
          {busy ? t("webhooks.panel.deleting") : t("webhooks.panel.delete_btn")}
        </button>
      </div>
    </dialog>
  );
}

export function WebhooksPanel({ scope, serverId, onOpenDocs }: WebhooksPanelProps) {
  const { t, formatDateTime, formatNumber } = useI18n();
  const [data, setData] = useState<WebhookListResponse | null>(null);
  const [loading, setLoading] = useState(true);
  const [error, setError] = useState<string | null>(null);

  const [modalOpen, setModalOpen] = useState(false);
  const [editing, setEditing] = useState<Webhook | null>(null);
  const [deleteTarget, setDeleteTarget] = useState<Webhook | null>(null);
  const [deleteBusy, setDeleteBusy] = useState(false);
  const [testingId, setTestingId] = useState<string | null>(null);
  const [togglingId, setTogglingId] = useState<string | null>(null);
  const [testResults, setTestResults] = useState<Record<string, WebhookTestResponse>>({});

  const loadData = useCallback(async () => {
    try {
      const res = await listWebhooks(scope, serverId);
      setData(res);
      setError(null);
    } catch (err) {
      setError(translateApiError(err, t, "webhooks.panel.err_load"));
    } finally {
      setLoading(false);
    }
  }, [scope, serverId, t]);

  useEffect(() => {
    setLoading(true);
    void loadData();
  }, [loadData]);

  const eventLabelMap = useMemo(() => {
    const map = new Map<string, string>();
    for (const opt of data?.available_events ?? []) {
      const key = `webhooks.events.${opt.key}.label`;
      const translated = t(key);
      map.set(opt.key, translated === key ? opt.label : translated);
    }
    return map;
  }, [data?.available_events, t]);

  async function handleTest(webhook: Webhook) {
    setTestingId(webhook.id);
    setError(null);
    try {
      const result = await testWebhook(scope, webhook.id, serverId);
      setTestResults((prev) => ({ ...prev, [webhook.id]: result }));
      await loadData();
    } catch (err) {
      setError(translateApiError(err, t, "webhooks.panel.err_test"));
    } finally {
      setTestingId(null);
    }
  }

  async function handleToggle(webhook: Webhook) {
    setTogglingId(webhook.id);
    setError(null);
    try {
      await updateWebhook(scope, webhook.id, { enabled: !webhook.enabled }, serverId);
      await loadData();
    } catch (err) {
      setError(translateApiError(err, t, "webhooks.panel.err_update"));
    } finally {
      setTogglingId(null);
    }
  }

  async function handleConfirmDelete() {
    if (!deleteTarget) return;
    setDeleteBusy(true);
    setError(null);
    try {
      await deleteWebhook(scope, deleteTarget.id, serverId);
      setDeleteTarget(null);
      await loadData();
    } catch (err) {
      setError(translateApiError(err, t, "webhooks.panel.err_delete"));
    } finally {
      setDeleteBusy(false);
    }
  }

  const items = data?.items ?? [];
  const limitReached = data !== null && items.length >= data.max_webhooks;

  return (
    <section className="space-y-4">
      <div className="flex flex-wrap items-start justify-between gap-3">
        <div>
          <div className="flex items-center gap-2">
            <h2 className="text-base font-semibold text-vp-text">
              {scope === "server"
                ? t("webhooks.panel.title_server")
                : t("webhooks.panel.title_system")}
            </h2>
            <HelpLink
              to="/docs/webhooks-and-notifications"
              label={t("webhooks.panel.help_label")}
              onNavigate={onOpenDocs}
            />
          </div>
          <p className="mt-0.5 text-xs text-vp-muted">
            {scope === "server"
              ? t("webhooks.panel.subtitle_server")
              : t("webhooks.panel.subtitle_system")}
          </p>
        </div>
        <button
          type="button"
          disabled={loading || limitReached || !data}
          onClick={() => {
            setEditing(null);
            setModalOpen(true);
          }}
          className="rounded-lg bg-vp-accent px-3.5 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
        >
          {t("webhooks.panel.add_btn")}
        </button>
      </div>

      {error && (
        <div
          role="alert"
          className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3.5 text-sm text-rose-700 dark:text-rose-200"
        >
          {error}
        </div>
      )}

      {loading ? (
        <div className="rounded-2xl border border-vp-border bg-vp-surface p-8 text-center text-sm text-vp-muted">
          {t("webhooks.panel.loading")}
        </div>
      ) : items.length === 0 ? (
        <div className="rounded-2xl border border-dashed border-vp-border-strong bg-vp-surface p-8 text-center">
          <p className="text-sm font-medium text-vp-text">{t("webhooks.panel.empty_title")}</p>
          <p className="mx-auto mt-1.5 max-w-md text-xs text-vp-muted">
            {renderRichText(t("webhooks.panel.empty_desc"), {
              path: (children) => (
                <span className="font-medium text-vp-text-secondary">{children}</span>
              ),
            })}
          </p>
        </div>
      ) : (
        <div className="space-y-3">
          {items.map((webhook) => {
            const testResult = testResults[webhook.id];
            return (
              <article
                key={webhook.id}
                className="rounded-2xl border border-vp-border bg-vp-surface p-4 sm:p-5"
              >
                <div className="flex flex-col gap-4 lg:flex-row lg:items-start lg:justify-between">
                  <div className="min-w-0 space-y-2.5">
                    <div className="flex flex-wrap items-center gap-2">
                      <h3 className="text-sm font-semibold text-vp-text">{webhook.name}</h3>
                      <span
                        className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${
                          webhook.enabled
                            ? "bg-emerald-500/12 text-emerald-700 ring-1 ring-emerald-500/35 dark:bg-emerald-500/15 dark:text-emerald-300 dark:ring-emerald-500/30"
                            : "bg-vp-surface-muted text-vp-muted ring-1 ring-vp-border-strong"
                        }`}
                      >
                        {webhook.enabled
                          ? t("webhooks.panel.enabled")
                          : t("webhooks.panel.disabled")}
                      </span>
                      {webhook.last_status && (
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-medium ${statusBadgeClass(
                            webhook.last_status,
                          )}`}
                        >
                          {t("webhooks.panel.last_status", {
                            status: statusLabel(webhook.last_status, t),
                          })}
                        </span>
                      )}
                      <span className="rounded-full bg-vp-surface-muted px-2 py-0.5 text-[11px] text-vp-muted ring-1 ring-vp-border">
                        {t("webhooks.panel.cooldown_badge", {
                          value: formatCooldown(webhook.cooldown_seconds, t),
                        })}
                      </span>
                    </div>

                    <p className="break-all font-mono text-xs text-vp-muted">
                      {webhook.url_masked}
                    </p>

                    <div className="flex flex-wrap gap-1.5">
                      {webhook.events.map((eventKey) => (
                        <span
                          key={eventKey}
                          className="rounded-md bg-vp-accent-soft px-2 py-0.5 text-[11px] font-medium text-vp-accent"
                        >
                          {eventLabelMap.get(eventKey) ?? eventKey}
                        </span>
                      ))}
                    </div>

                    {(webhook.last_triggered_at || webhook.last_error) && (
                      <div className="space-y-1 text-xs text-vp-muted">
                        {webhook.last_triggered_at && (
                          <p>
                            {t("webhooks.panel.last_delivery", {
                              date: formatDateTime(webhook.last_triggered_at),
                            })}
                          </p>
                        )}
                        {webhook.last_error && (
                          <p className="text-rose-600 dark:text-rose-300">{webhook.last_error}</p>
                        )}
                      </div>
                    )}

                    {testResult && (
                      <div
                        role={testResult.ok ? "status" : "alert"}
                        className={`rounded-lg border px-3 py-2 text-xs ${
                          testResult.ok
                            ? "border-emerald-500/35 bg-emerald-500/10 text-emerald-700 dark:text-emerald-200"
                            : "border-rose-500/35 bg-rose-500/10 text-rose-700 dark:text-rose-200"
                        }`}
                      >
                        {testResult.detail}
                      </div>
                    )}
                  </div>

                  <div className="flex flex-wrap items-center gap-2 lg:shrink-0">
                    <button
                      type="button"
                      disabled={testingId === webhook.id}
                      onClick={() => void handleTest(webhook)}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                    >
                      {testingId === webhook.id
                        ? t("webhooks.panel.sending")
                        : t("webhooks.panel.test_btn")}
                    </button>
                    <button
                      type="button"
                      disabled={togglingId === webhook.id}
                      onClick={() => void handleToggle(webhook)}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
                    >
                      {webhook.enabled
                        ? t("webhooks.panel.disable_btn")
                        : t("webhooks.panel.enable_btn")}
                    </button>
                    <button
                      type="button"
                      onClick={() => {
                        setEditing(webhook);
                        setModalOpen(true);
                      }}
                      className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-1.5 text-xs font-medium text-vp-text-secondary hover:bg-vp-elevated"
                    >
                      {t("webhooks.panel.edit_btn")}
                    </button>
                    <button
                      type="button"
                      onClick={() => setDeleteTarget(webhook)}
                      className="rounded-lg border border-rose-500/40 bg-rose-500/10 px-3 py-1.5 text-xs font-medium text-rose-700 hover:bg-rose-500/20 dark:text-rose-200"
                    >
                      {t("webhooks.panel.delete_action_btn")}
                    </button>
                  </div>
                </div>
              </article>
            );
          })}
        </div>
      )}

      {data && (
        <p className="text-right text-[11px] text-vp-muted">
          {t("webhooks.panel.configured_count", {
            count: formatNumber(items.length),
            max: formatNumber(data.max_webhooks),
          })}
        </p>
      )}

      {data && (
        <WebhookModal
          open={modalOpen}
          scope={scope}
          serverId={serverId}
          webhook={editing}
          availableEvents={data.available_events}
          defaultCooldownSeconds={data.default_cooldown_seconds}
          onClose={() => {
            setModalOpen(false);
            setEditing(null);
          }}
          onSaved={() => void loadData()}
        />
      )}

      <DeleteWebhookDialog
        webhook={deleteTarget}
        busy={deleteBusy}
        onCancel={() => setDeleteTarget(null)}
        onConfirm={() => void handleConfirmDelete()}
      />
    </section>
  );
}
