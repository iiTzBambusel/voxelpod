# Discord Webhooks

VoxelPod can send real-time Discord notifications for server lifecycle events, backups, host resource pressure, VoxelPod updates, and login security alerts.

![Discord Webhooks configuration panel](./images/09-discord-webhooks.webp)

## Server Webhooks vs. System Webhooks

Webhooks are separated into two scopes:

- **Server Webhooks** — Configured per server under **Server Detail → Webhooks** tab.
- **System Webhooks** — Configured globally under **Account Menu → System Webhooks** (`/webhooks`).

Each scope supports up to **10** webhooks.

## Creating a Discord Webhook

1. In Discord, open **Channel Settings → Integrations → Webhooks → New Webhook** and copy the Webhook URL.
2. In VoxelPod, click **+ Add Webhook** and enter:
   - **Name** — Friendly label (for example `Ops Alerts`).
   - **Discord Webhook URL** — Must match `https://discord.com/api/webhooks/<id>/<token>` (legacy `discordapp.com` URLs are normalized automatically).
   - **Forum / Thread Support (optional)** — Append `?thread_id=<17–22 digits>` to post into a specific Discord thread or forum post.
   - **Events** — Select which events should trigger this webhook.
   - **Cooldown** — Minimum seconds between repeated notifications of the same event (presets or custom value).
3. Click **Test** to send a synchronous test embed and verify delivery immediately.

> [!NOTE]
> When editing an existing webhook, leave the URL field blank to keep the currently stored encrypted URL. The UI only displays the masked suffix (`••••••<last4>`).

## Available Events

### Server Events

| Event | Trigger Condition |
| --- | --- |
| **Server Started** | Container transitions to `Running` |
| **Server Stopped** | Container stops cleanly |
| **Server Restarted** | Explicit restart completes |
| **Server Crashed** | Unexpected exit (includes exit code, detected crash cause such as `OOMKilled` / `Java Heap OutOfMemoryError` / `Mod / Plugin Error`, and a redacted summary line) |
| **Backup Succeeded** | Manual or scheduled backup finishes (`pre_upgrade` / `pre_rollback` safety backups stay quiet) |
| **Backup Failed** | Regular backup or background rollback fails (`pre_upgrade` failures do not spam) |

### System Events

| Event | Trigger Condition |
| --- | --- |
| **Host Resources Critical** | Host disk or RAM usage reaches `>= 90%` (checked every 5 minutes, separate disk/RAM cooldowns) |
| **Update Available** | A new VoxelPod GitHub release is detected (checked every 6 hours, once per release) |
| **Security Alert** | Login rate limiting (`HTTP 429`) triggers on repeated failed login attempts |

## Security & Privacy Guarantees

- **SSRF Allowlist:** Only `https://discord.com/api/webhooks/...` (and normalized `discordapp.com`) URLs with optional numeric `thread_id` are accepted; HTTP redirects are disabled (`follow_redirects=False`).
- **Encryption at Rest:** Webhook URLs are encrypted in SQLite with AES-256-GCM (`app_secrets`) and automatically re-encrypted when running `voxelpod-cli rotate-key`.
- **Safe Mentions & Redaction:** All Discord payloads set `allowed_mentions: { "parse": [] }`, and webhook tokens are never written to logs or audit entries.
