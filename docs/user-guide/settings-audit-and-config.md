# Settings, Audit Log & CLI

This chapter covers global dashboard configuration, the append-only audit log, runtime environment variables, and emergency CLI commands.

## Settings (`/settings`)

Open **Account Menu → Settings** to manage global VoxelPod options across five categories:

1. **General** — Switch between **Light**, **Dark**, and **System** appearance themes, and choose the interface **Language** (**Auto (Browser)**, **English**, or **Deutsch**; also available as a compact `EN | DE` switcher on the Setup and Login screens).
2. **Security** — Enable or manage optional **Two-Factor Authentication (2FA)** via TOTP authenticator apps and single-use recovery codes.
3. **Integrations** — Add, verify, or remove your **CurseForge API Key** (stored encrypted with AES-256-GCM) to unlock CurseForge modpack search and deployment.
4. **Logs & Audit** — Configure **Audit Log Retention** (`1–3650` days, default `90`) and **System Log Retention** (`0–3650` days, default `30`, `0` disables auto-deletion), or download rotated VoxelPod application logs for troubleshooting.
5. **System & Updates** — Inspect Docker proxy health, VoxelPod version, and check for new GitHub releases manually.

## Two-Factor Authentication

Two-factor authentication is **optional** per user account and disabled by default so local home-network setups remain frictionless. If you expose VoxelPod over a reverse proxy, enabling 2FA adds a second verification step using standard RFC 6238 TOTP (compatible with Aegis, Google Authenticator, Bitwarden, 1Password, and Apple Passwords).

- **Setup:** Under **Settings → Security**, click **Enable 2FA**, confirm your current password, scan the locally rendered QR code (or copy the manual setup key), and enter the 6-digit code from your app. Enabling 2FA signs out any other active browser sessions.
- **Recovery Codes:** After verification, VoxelPod displays **8 single-use recovery codes** (`XXXXX-XXXXX`) once. Copy or download the `.txt` file and store it safely. You can regenerate a fresh set at any time (requiring your password and a current authenticator code).
- **Two-Step Sign-In:** When 2FA is active, signing in requires your username/password followed by a 6-digit authenticator code (or a single-use recovery code). Repeated failed attempts are rate-limited (`429`) and can trigger a `security_alert` Discord webhook.
- **Disabling 2FA:** Disable 2FA under **Settings → Security → Disable 2FA** using your password and an authenticator or recovery code. If you lose both your authenticator device and recovery codes, use `voxelpod-cli disable-mfa <username>` on the host.

> [!TIP]
> TOTP codes depend on accurate system time (`±30s` tolerance). Ensure your host clock is synchronized via NTP if valid codes are rejected.

## Audit Log (`/audit`)

Click **Audit Log** in the top navigation bar (or **View Audit Log** from a server) to inspect the append-only administrative and security event log.

- **Filtering:** Filter entries by **Category** (Auth, Server, Backup, Schedule, Config, File, Player, Webhook, System), **Outcome**, **Timeframe**, **Server**, or free-text **Search**.
- **Exporting (JSON & CSV):** Click **Export JSON** or **Export CSV** in the Audit Log header to download all entries matching your current filters (`Cache-Control: no-store`). CSV exports neutralize leading spreadsheet formula characters (`=`, `+`, `-`, `@`).
- **Secret Redaction:** Passwords, API keys, TOTP/recovery codes, RCON credentials, and webhook URLs are automatically redacted before being recorded.

## Runtime Configuration Reference

All application settings use the `VOXELPOD_` prefix (except `DOCKER_PROXY_URL`, which also accepts `VOXELPOD_DOCKER_PROXY_URL`). Set them in `.env` or your container environment and restart VoxelPod to apply changes.

### Core, Storage & Networking

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_DATA_DIR` | `/data` | Internal data root (`app/`, `servers/`, `backups/`, `imports/`) |
| `VOXELPOD_HOST_DATA_DIR` | Auto-detected | Host path bound to `/data` for sibling Minecraft containers |
| `VOXELPOD_UID` / `VOXELPOD_GID` | `1000` / `1000` | Non-root UID/GID (`1–65534`) for VoxelPod and Minecraft containers |
| `DOCKER_PROXY_URL` | `http://socket-proxy:2375` | URL of `wollomatic/socket-proxy` |
| `VOXELPOD_MC_NETWORK` | `voxelpod-mc` | Shared Docker bridge network for VoxelPod and servers |
| `VOXELPOD_MC_BIND_ADDRESS` | `0.0.0.0` | Host bind IP for Minecraft game ports (`127.0.0.1` for tunnel-only) |
| `VOXELPOD_RCON_ADDRESS_MODE` | `dns` | `dns` (Docker Compose) or `bridge_ip` (native Linux) |
| `VOXELPOD_PORT_RANGE` | `25565-25665` | Inclusive port range (`1024–65535`) for auto-allocation |
| `VOXELPOD_DEFAULT_MC_IMAGE` | `itzg/minecraft-server:latest` | Default allowed Minecraft container image |
| `VOXELPOD_STOP_TIMEOUT_SECONDS` | `30` | Graceful stop timeout (`5–300`) before `SIGKILL` |
| `VOXELPOD_ENABLE_DOCKER_EVENTS` | `true` | Live Docker event listener for container state changes |

### Encryption, Sessions & Reverse Proxy

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_MASTER_KEY_FILE` | `/secrets/master.key` | Recommended path (`chmod 600`) to 256-bit base64 master key |
| `VOXELPOD_MASTER_KEY` | `None` | Inline fallback master key (lower precedence than key file) |
| `VOXELPOD_SESSION_SLIDING_DAYS` | `7` | Sliding session inactivity window (`1–90` days) |
| `VOXELPOD_SESSION_ABSOLUTE_DAYS` | `30` | Maximum absolute session lifetime (`1–365` days) |
| `VOXELPOD_SESSION_COOKIE_NAME` | `voxelpod_session` | Name of the `HttpOnly` session cookie |
| `VOXELPOD_TRUSTED_PROXIES` | `""` | Comma-separated proxy IPs/CIDRs for `X-Forwarded-*` |
| `VOXELPOD_PUBLIC_URL` | `None` | Public origin (`https://panel.example.com`) for CSRF/WebSocket checks |
| `VOXELPOD_COOKIE_SECURE` | `auto` | `auto`, `true`, or `false` for session cookie `Secure` flag |

### Backups, Resources, Files, Imports, Logs & Webhooks

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_BACKUP_MAX_CONCURRENCY` | `2` | Max concurrent `.tar.zst` backup/restore jobs (`1–8`) |
| `VOXELPOD_BACKUP_ZSTD_LEVEL` | `3` | Zstandard compression level (`1–19`) |
| `VOXELPOD_BACKUP_MIN_FREE_BYTES` | `536870912` | Minimum free disk bytes (`512 MiB`) before rollback staging |
| `VOXELPOD_BACKUP_PRE_ROLLBACK_RETENTION` | `5` | Retained `pre_rollback` safety backups per server (`1–50`) |
| `VOXELPOD_BACKUP_PRE_UPGRADE_RETENTION` | `3` | Retained `pre_upgrade` safety backups per server (`1–50`) |
| `VOXELPOD_ENABLE_BACKUP_SCHEDULER` | `true` | Enables `APScheduler` for schedules and daily log pruning |
| `VOXELPOD_RAM_WARNING_THRESHOLD_PERCENT` | `80` | Host RAM allocation warning threshold (`50–100`) |
| `VOXELPOD_RAM_CONFIRM_THRESHOLD_PERCENT` | `95` | Host RAM confirmation modal threshold (`50–100`) |
| `VOXELPOD_FILE_MAX_UPLOAD_MB` | `1024` | Max per-file upload size in MiB (`1–10240`) |
| `VOXELPOD_FILE_MAX_ZIP_DOWNLOAD_MB` | `0` | Max bulk ZIP64 download size in MiB (`0` = unlimited) |
| `VOXELPOD_FILE_ZIP_MAX_CONCURRENCY` | `2` | Max concurrent ZIP64 download streams (`1–8`) |
| `VOXELPOD_IMPORT_MAX_UPLOAD_MB` | `16384` | Max server import archive upload in MiB (`0` = unlimited) |
| `VOXELPOD_IMPORT_MAX_EXTRACT_MB` | `32768` | Max server import uncompressed size in MiB (`0` = unlimited) |
| `VOXELPOD_IMPORT_STAGING_TTL_MINUTES` | `120` | Minutes before abandoned import staging folders are removed |
| `VOXELPOD_AUDIT_RETENTION_DAYS` | `90` | Default audit log retention in days (`1–3650`) |
| `VOXELPOD_AUDIT_MAX_ROWS` | `50000` | Maximum retained audit log rows (`1000–500000`) |
| `VOXELPOD_SYSTEM_LOG_MAX_MB` | `5` | Max size per rotating system log file in MiB (`1–50`) |
| `VOXELPOD_SYSTEM_LOG_BACKUP_COUNT` | `3` | Number of rotated system log files kept (`1–10`) |
| `VOXELPOD_SYSTEM_LOG_RETENTION_DAYS` | `30` | Default system log retention in days (`0–3650`) |
| `VOXELPOD_UPDATE_CHECK_ENABLED` | `true` | Enables GitHub release checks (`false` for air-gapped hosts) |
| `VOXELPOD_WEBHOOK_TIMEOUT_SECONDS` | `6.0` | HTTP timeout for Discord webhook requests (`1.0–30.0`) |
| `VOXELPOD_WEBHOOK_MAX_CONCURRENCY` | `4` | Max concurrent background webhook dispatches (`1–16`) |
| `VOXELPOD_WEBHOOK_RESOURCE_CHECK_INTERVAL_SECONDS` | `300` | Host disk/RAM critical check interval (`60–3600`) |
| `VOXELPOD_WEBHOOK_UPDATE_CHECK_INTERVAL_SECONDS` | `21600` | Webhook update notification check interval (`600–86400`) |
| `VOXELPOD_WEBHOOK_DISK_CRITICAL_PERCENT` | `90` | Disk usage threshold for critical webhook alerts (`50–99`) |
| `VOXELPOD_WEBHOOK_RAM_CRITICAL_PERCENT` | `90` | RAM usage threshold for critical webhook alerts (`50–99`) |
| `VOXELPOD_MOD_MAX_FILE_MB` | `256` | Max single mod download size in MiB (`1–1024`) |
| `VOXELPOD_DATAPACK_MAX_FILE_MB` | `128` | Max single datapack download size in MiB (`1–512`) |
| `VOXELPOD_CRASH_LOG_MAX_LINES` | `200` | Max container log lines stored per crash snapshot (`50–1000`) |
| `VOXELPOD_CRASH_LOG_MAX_KB` | `128` | Max crash snapshot file size in KiB (`16–512`) |
| `VOXELPOD_CRASH_HISTORY_MAX_PER_SERVER` | `10` | Max retained crash reports per server (`3–50`) |

## `voxelpod-cli` Recovery Commands

Run administrative commands inside the Docker container:

```bash
docker compose exec voxelpod voxelpod-cli <command>
```

| Command | Purpose |
| --- | --- |
| `voxelpod-cli generate-key [--output /secrets/master.key] [--force]` | Generates a new 256-bit URL-safe base64 master key (`chmod 600`) |
| `voxelpod-cli rotate-key [--old-key-file ...] (--new-key-file ... \| --new-key-env ...)` | Re-encrypts all database secrets (RCON passwords, CurseForge key, webhook URLs, TOTP secrets) to a new master key |
| `voxelpod-cli reset-password <username> [--password-stdin]` | Resets an administrator password, revokes all active sessions, and records an audit event |
| `voxelpod-cli disable-mfa <username>` | Emergency recovery: disables TOTP 2FA, deletes recovery codes, and revokes all active sessions |

> [!WARNING]
> Always back up your `master.key` independently of your database. Without the active master key, encrypted RCON passwords, CurseForge credentials, and webhook URLs cannot be decrypted.
