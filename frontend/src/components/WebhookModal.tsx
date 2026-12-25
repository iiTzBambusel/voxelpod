import { type FormEvent, useEffect, useId, useRef, useState } from "react";
import { ApiError } from "../api/client";
import { createWebhook, updateWebhook } from "../api/webhooks";
import type { Webhook, WebhookEventOption, WebhookScope } from "../types/webhook";

interface WebhookModalProps {
  open: boolean;
  scope: WebhookScope;
  serverId?: string;
  webhook: Webhook | null;
  availableEvents: WebhookEventOption[];
  defaultCooldownSeconds: number;
  onClose: () => void;
  onSaved: () => void;
}

const COOLDOWN_PRESETS = [
  { label: "No cooldown (0s)", value: 0 },
  { label: "1 minute", value: 60 },
  { label: "5 minutes", value: 300 },
  { label: "15 minutes", value: 900 },
  { label: "1 hour", value: 3600 },
  { label: "6 hours", value: 21600 },
  { label: "24 hours", value: 86400 },
];

const DISCORD_WEBHOOK_URL_RE =
  /^https:\/\/(?:discord\.com|discordapp\.com)\/api(?:\/v\d+)?\/webhooks\/\d{17,22}\/[A-Za-z0-9._-]{30,128}(?:\?thread_id=\d{17,22})?$/;

export function WebhookModal({
  open,
  scope,
  serverId,
  webhook,
  availableEvents,
  defaultCooldownSeconds,
  onClose,
  onSaved,
}: WebhookModalProps) {
  const dialogRef = useRef<HTMLDialogElement>(null);
  const titleId = useId();
  const nameId = useId();
  const urlId = useId();
  const cooldownPresetId = useId();
  const customCooldownId = useId();
  const enabledId = useId();

  const [name, setName] = useState("");
  const [url, setUrl] = useState("");
  const [events, setEvents] = useState<string[]>([]);
  const [cooldownPreset, setCooldownPreset] = useState<string>(String(defaultCooldownSeconds));
  const [customCooldown, setCustomCooldown] = useState(String(defaultCooldownSeconds));
  const [enabled, setEnabled] = useState(true);
  const [submitting, setSubmitting] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [fieldErrors, setFieldErrors] = useState<Record<string, string>>({});

  useEffect(() => {
    const dialog = dialogRef.current;
    if (!dialog) {
      return;
    }
    if (open && !dialog.open) {
      if (webhook) {
        setName(webhook.name);
        setUrl("");
        setEvents(webhook.events);
        const matchesPreset = COOLDOWN_PRESETS.some((p) => p.value === webhook.cooldown_seconds);
        setCooldownPreset(matchesPreset ? String(webhook.cooldown_seconds) : "custom");
        setCustomCooldown(String(webhook.cooldown_seconds));
        setEnabled(webhook.enabled);
      } else {
        setName("");
        setUrl("");
        setEvents(
          scope === "server"
            ? ["backup_failed", "server_crashed"]
            : ["system_resources_critical", "system_update_available", "security_alert"],
        );
        const matchesPreset = COOLDOWN_PRESETS.some((p) => p.value === defaultCooldownSeconds);
        setCooldownPreset(matchesPreset ? String(defaultCooldownSeconds) : "custom");
        setCustomCooldown(String(defaultCooldownSeconds));
        setEnabled(true);
      }
      setError(null);
      setFieldErrors({});
      dialog.showModal();
    } else if (!open && dialog.open) {
      dialog.close();
    }
  }, [open, webhook, scope, defaultCooldownSeconds]);

  function toggleEvent(key: string) {
    setEvents((prev) =>
      prev.includes(key) ? prev.filter((item) => item !== key) : [...prev, key],
    );
    setFieldErrors((prev) => {
      if (!prev.events) return prev;
      const next = { ...prev };
      delete next.events;
      return next;
    });
  }

  async function handleSubmit(event: FormEvent<HTMLFormElement>) {
    event.preventDefault();
    const nextErrors: Record<string, string> = {};
    const trimmedName = name.trim();
    const trimmedUrl = url.trim();

    if (!trimmedName) {
      nextErrors.name = "Please enter a webhook name.";
    } else if (trimmedName.length > 100) {
      nextErrors.name = "Webhook name must be 100 characters or fewer.";
    }

    if (!webhook && !trimmedUrl) {
      nextErrors.url = "Please enter a Discord webhook URL.";
    } else if (trimmedUrl && !DISCORD_WEBHOOK_URL_RE.test(trimmedUrl)) {
      nextErrors.url =
        "Must be an https://discord.com/api/webhooks/<id>/<token> URL (optional ?thread_id=<digits>).";
    }

    if (events.length === 0) {
      nextErrors.events = "Select at least one event to notify about.";
    }

    const rawCooldown = cooldownPreset === "custom" ? customCooldown : cooldownPreset;
    const parsedCooldown = Number.parseInt(rawCooldown, 10);
    if (!Number.isFinite(parsedCooldown) || parsedCooldown < 0 || parsedCooldown > 86400) {
      nextErrors.cooldown = "Cooldown must be between 0 and 86400 seconds.";
    }

    if (Object.keys(nextErrors).length > 0) {
      setFieldErrors(nextErrors);
      return;
    }

    setFieldErrors({});
    setError(null);
    setSubmitting(true);
    try {
      if (webhook) {
        await updateWebhook(
          scope,
          webhook.id,
          {
            name: trimmedName,
            ...(trimmedUrl ? { url: trimmedUrl } : {}),
            events,
            cooldown_seconds: parsedCooldown,
            enabled,
          },
          serverId,
        );
      } else {
        await createWebhook(
          scope,
          {
            name: trimmedName,
            url: trimmedUrl,
            events,
            cooldown_seconds: parsedCooldown,
            enabled,
          },
          serverId,
        );
      }
      onSaved();
      onClose();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Failed to save webhook.");
    } finally {
      setSubmitting(false);
    }
  }

  return (
    <dialog
      ref={dialogRef}
      aria-labelledby={titleId}
      onCancel={(e) => {
        e.preventDefault();
        if (!submitting) onClose();
      }}
      onClick={(e) => {
        if (e.target === dialogRef.current && !submitting) {
          onClose();
        }
      }}
      className="m-auto w-full max-w-[95vw] max-h-[90vh] flex-col rounded-2xl border border-vp-border-strong bg-vp-surface p-0 text-vp-text shadow-2xl backdrop:bg-black/65 open:flex open:flex-col sm:w-[90vw] sm:max-w-2xl"
    >
      <div className="flex items-center justify-between border-b border-vp-border px-6 py-4">
        <div>
          <h2 id={titleId} className="text-lg font-semibold text-vp-text">
            {webhook ? "Edit Discord Webhook" : "Add Discord Webhook"}
          </h2>
          <p className="mt-0.5 text-xs text-vp-muted">
            {scope === "server"
              ? "Notifications for this Minecraft server will be sent as Discord embeds."
              : "Global alerts for VoxelPod host resources, updates, and security events."}
          </p>
        </div>
        <button
          type="button"
          disabled={submitting}
          onClick={onClose}
          aria-label="Close modal"
          className="rounded-lg p-1.5 text-vp-muted hover:bg-vp-elevated hover:text-vp-text disabled:opacity-40"
        >
          <span aria-hidden="true" className="text-lg leading-none">
            &times;
          </span>
        </button>
      </div>

      <form
        noValidate
        onSubmit={(e) => void handleSubmit(e)}
        className="flex min-h-0 flex-1 flex-col overflow-hidden"
      >
        <div className="vp-scrollbar flex-1 space-y-5 overflow-y-auto px-6 py-5">
          {error && (
            <div
              role="alert"
              className="rounded-xl border border-rose-500/35 bg-rose-500/10 p-3 text-sm text-rose-700 dark:text-rose-200"
            >
              {error}
            </div>
          )}

          <div>
            <label htmlFor={nameId} className="block text-sm font-medium text-vp-text-secondary">
              Name
            </label>
            <input
              id={nameId}
              type="text"
              value={name}
              onChange={(e) => setName(e.target.value)}
              placeholder={scope === "server" ? "e.g. Survival Alerts" : "e.g. Admin Ops Channel"}
              className={`mt-1.5 w-full rounded-lg border bg-vp-surface-muted px-3 py-2 text-sm text-vp-text placeholder:text-vp-muted focus:outline-none focus:ring-2 focus:ring-vp-accent ${
                fieldErrors.name ? "border-rose-500/60" : "border-vp-border-strong"
              }`}
            />
            {fieldErrors.name && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-300">{fieldErrors.name}</p>
            )}
          </div>

          <div>
            <label htmlFor={urlId} className="block text-sm font-medium text-vp-text-secondary">
              Discord Webhook URL {webhook && <span className="font-normal text-vp-muted">(optional)</span>}
            </label>
            <input
              id={urlId}
              type="url"
              autoComplete="off"
              spellCheck={false}
              value={url}
              onChange={(e) => setUrl(e.target.value)}
              placeholder={
                webhook
                  ? "Leave blank to keep existing webhook URL"
                  : "https://discord.com/api/webhooks/..."
              }
              className={`mt-1.5 w-full rounded-lg border bg-vp-surface-muted px-3 py-2 font-mono text-xs text-vp-text placeholder:font-sans placeholder:text-sm placeholder:text-vp-muted focus:outline-none focus:ring-2 focus:ring-vp-accent ${
                fieldErrors.url ? "border-rose-500/60" : "border-vp-border-strong"
              }`}
            />
            {webhook && (
              <p className="mt-1.5 break-all font-mono text-[11px] text-vp-muted">
                Current: {webhook.url_masked}
              </p>
            )}
            <p className="mt-1 text-xs text-vp-muted">
              Only official <span className="font-mono">discord.com</span> or{" "}
              <span className="font-mono">discordapp.com</span> HTTPS URLs are accepted. The URL
              is encrypted at rest with AES-256-GCM.
            </p>
            {fieldErrors.url && (
              <p className="mt-1 text-xs text-rose-600 dark:text-rose-300">{fieldErrors.url}</p>
            )}
          </div>

          <div className="grid grid-cols-1 gap-4 sm:grid-cols-2">
            <div>
              <label
                htmlFor={cooldownPresetId}
                className="block text-sm font-medium text-vp-text-secondary"
              >
                Cooldown (Spam Protection)
              </label>
              <select
                id={cooldownPresetId}
                value={cooldownPreset}
                onChange={(e) => {
                  const next = e.target.value;
                  setCooldownPreset(next);
                  if (next !== "custom") {
                    setCustomCooldown(next);
                  }
                }}
                className="mt-1.5 w-full rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-2 text-sm text-vp-text focus:outline-none focus:ring-2 focus:ring-vp-accent"
              >
                {COOLDOWN_PRESETS.map((preset) => (
                  <option key={preset.value} value={String(preset.value)}>
                    {preset.label}
                  </option>
                ))}
                <option value="custom">Custom (seconds)</option>
              </select>
            </div>

            {cooldownPreset === "custom" && (
              <div>
                <label
                  htmlFor={customCooldownId}
                  className="block text-sm font-medium text-vp-text-secondary"
                >
                  Custom Cooldown (Seconds)
                </label>
                <input
                  id={customCooldownId}
                  type="number"
                  min={0}
                  max={86400}
                  value={customCooldown}
                  onChange={(e) => setCustomCooldown(e.target.value)}
                  className="mt-1.5 w-full rounded-lg border border-vp-border-strong bg-vp-surface-muted px-3 py-2 text-sm text-vp-text focus:outline-none focus:ring-2 focus:ring-vp-accent"
                />
              </div>
            )}
          </div>
          {fieldErrors.cooldown && (
            <p className="-mt-3 text-xs text-rose-600 dark:text-rose-300">{fieldErrors.cooldown}</p>
          )}

          <fieldset>
            <legend className="text-sm font-medium text-vp-text-secondary">Events</legend>
            <div className="mt-2 space-y-2">
              {availableEvents.map((option) => {
                const checked = events.includes(option.key);
                return (
                  <label
                    key={option.key}
                    className={`flex cursor-pointer items-start gap-3 rounded-xl border p-3 transition ${
                      checked
                        ? "border-vp-accent/60 bg-vp-accent-soft"
                        : "border-vp-border bg-vp-surface-muted hover:border-vp-border-strong"
                    }`}
                  >
                    <input
                      type="checkbox"
                      checked={checked}
                      onChange={() => toggleEvent(option.key)}
                      className="mt-0.5 h-4 w-4 rounded border-vp-border-strong accent-vp-accent"
                    />
                    <span className="min-w-0">
                      <span className="block text-sm font-medium text-vp-text">{option.label}</span>
                      <span className="block text-xs text-vp-muted">{option.description}</span>
                    </span>
                  </label>
                );
              })}
            </div>
            {fieldErrors.events && (
              <p className="mt-1.5 text-xs text-rose-600 dark:text-rose-300">{fieldErrors.events}</p>
            )}
          </fieldset>

          <label
            htmlFor={enabledId}
            className="flex cursor-pointer items-center gap-2.5 text-sm text-vp-text-secondary"
          >
            <input
              id={enabledId}
              type="checkbox"
              checked={enabled}
              onChange={(e) => setEnabled(e.target.checked)}
              className="h-4 w-4 rounded border-vp-border-strong accent-vp-accent"
            />
            <span>Enabled (deliver notifications when subscribed events occur)</span>
          </label>
        </div>

        <div className="flex flex-wrap items-center justify-end gap-2 border-t border-vp-border bg-vp-surface px-6 py-4">
          <button
            type="button"
            disabled={submitting}
            onClick={onClose}
            className="rounded-lg border border-vp-border-strong bg-vp-surface-muted px-4 py-2 text-sm font-medium text-vp-text-secondary hover:bg-vp-elevated disabled:opacity-40"
          >
            Cancel
          </button>
          <button
            type="submit"
            disabled={submitting}
            className="rounded-lg bg-vp-accent px-4 py-2 text-sm font-semibold text-white hover:bg-vp-accent-hover disabled:opacity-50"
          >
            {submitting ? "Saving..." : webhook ? "Save Changes" : "Add Webhook"}
          </button>
        </div>
      </form>
    </dialog>
  );
}
