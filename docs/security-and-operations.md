# Security, Configuration & Operations Reference

This document lists all VoxelPod runtime configuration variables, `voxelpod-cli` administrative commands, backup/recovery procedures, and the security architecture including known residual risks.

---

## Environment Variables Reference

All application settings (except `DOCKER_PROXY_URL`) use the `VOXELPOD_` prefix.

### Storage & Permissions

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_DATA_DIR` | `/data` | Application data directory inside the runtime environment (`app/`, `servers/`, `backups/`, `imports/`). |
| `VOXELPOD_HOST_DATA_DIR` | `None` (auto-detected; `./data` in Compose) | Optional host path for Docker bind mounts (`./data` in `docker-compose.yml`). When unset in Docker, VoxelPod auto-detects the `/data` bind path or Docker volume (`VolumeOptions.Subpath`) via `socket-proxy`. System roots (`/`, `/etc`, `/var`, `/usr`, etc.) are rejected. |
| `VOXELPOD_SECRETS_DIR` | `./secrets` (Compose) | Host directory mounted to `/secrets` for `master.key` in `docker-compose.yml`. |
| `VOXELPOD_VERSION` | `latest` (Compose) | Container image tag used by `docker-compose.yml` (set e.g. `0.2.3` in `.env` to pin a release). |
| `VOXELPOD_UID` | `1000` | Non-root UID (`1`–`65534`) shared with managed Minecraft containers. |
| `VOXELPOD_GID` | `1000` | Non-root GID (`1`–`65534`) shared with managed Minecraft containers. |
| `VOXELPOD_STATIC_DIR` | `None` | Path to the built frontend `dist` directory (set to `/app/static` in Docker). |

### Docker & Networking

| Variable | Default | Description |
| --- | --- | --- |
| `DOCKER_PROXY_URL` | `http://socket-proxy:2375` | URL of `wollomatic/socket-proxy` (`VOXELPOD_DOCKER_PROXY_URL` is also accepted). |
| `DOCKER_GID` | `986` | Host GID of the `docker` group used by `socket-proxy` in `docker-compose.yml`. |
| `VOXELPOD_BIND_ADDRESS` | `0.0.0.0` (Compose) | Dashboard host bind IP (`127.0.0.1` recommended behind a reverse proxy). |
| `VOXELPOD_PORT` | `8000` (Compose) | Dashboard host port published by `docker-compose.yml`. |
| `VOXELPOD_MC_NETWORK` | `voxelpod-mc` | Docker bridge network shared by VoxelPod and managed Minecraft containers. |
| `VOXELPOD_MC_BIND_ADDRESS` | `0.0.0.0` | Host bind IP for Minecraft game ports (`127.0.0.1` for local/tunnel-only setups). |
| `VOXELPOD_RCON_ADDRESS_MODE` | `dns` | `dns` for Docker Compose (`voxelpod-mc` DNS) or `bridge_ip` for native Linux hosts. |
| `VOXELPOD_PORT_RANGE` | `25565-25665` | Inclusive `start-end` range (`1024`–`65535`) for automatic server port allocation. |
| `VOXELPOD_DEFAULT_MC_IMAGE` | `itzg/minecraft-server:latest` | Default allowed Minecraft container image. |
| `VOXELPOD_STOP_TIMEOUT_SECONDS` | `30` | Graceful stop timeout (`5`–`300`) before Docker sends `SIGKILL`. |
| `VOXELPOD_ENABLE_DOCKER_EVENTS` | `true` | Enables live Docker event listener for container state updates. |

### Encryption, Auth & Reverse Proxy

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_MASTER_KEY_FILE` | `None` (`/secrets/master.key` in Compose) | Recommended: path to a `chmod 600` file containing the 256-bit URL-safe base64 master key, stored outside `<data_dir>/app/`. Auto-generated on first startup when no SQLite database exists yet; fails fast if an existing database is present without its key. |
| `VOXELPOD_MASTER_KEY` | `None` | Fallback: inline 256-bit URL-safe base64 master key (takes lower precedence than `VOXELPOD_MASTER_KEY_FILE`). |
| `VOXELPOD_SESSION_SLIDING_DAYS` | `7` | Sliding session inactivity window (`1`–`90` days). |
| `VOXELPOD_SESSION_ABSOLUTE_DAYS` | `30` | Maximum absolute session lifetime (`1`–`365` days, `>= sliding`). |
| `VOXELPOD_SESSION_COOKIE_NAME` | `voxelpod_session` | Name of the `HttpOnly` session cookie. |
| `VOXELPOD_TRUSTED_PROXIES` | `""` | Comma-separated proxy IPs/CIDRs trusted for `X-Forwarded-For` / `X-Forwarded-Proto`. |
| `VOXELPOD_PUBLIC_URL` | `None` | Public origin (`https://panel.example.com`) used for CSRF and WebSocket `Origin` checks. |
| `VOXELPOD_COOKIE_SECURE` | `auto` | `auto`, `true`, or `false` for the session cookie `Secure` flag. |

### Backups, Scheduler, Resources & Audit Log

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_BACKUP_MAX_CONCURRENCY` | `2` | Max concurrent `.tar.zst` archive/restore jobs (`1`–`8`). |
| `VOXELPOD_BACKUP_ZSTD_LEVEL` | `3` | Zstandard compression level (`1`–`19`). |
| `VOXELPOD_BACKUP_MIN_FREE_BYTES` | `536870912` | Minimum free disk space (`512 MiB`) required before rollback staging. |
| `VOXELPOD_BACKUP_PRE_ROLLBACK_RETENTION` | `5` | Number of automatic `pre_rollback` safety backups kept per server (`1`–`50`). |
| `VOXELPOD_ENABLE_BACKUP_SCHEDULER` | `true` | Enables `APScheduler` for server schedules and daily audit log pruning. |
| `VOXELPOD_RAM_WARNING_THRESHOLD_PERCENT` | `80` | Host RAM allocation warning threshold (`50`–`100`). |
| `VOXELPOD_RAM_CONFIRM_THRESHOLD_PERCENT` | `95` | Host RAM confirmation modal threshold (`50`–`100`, `>= warning`). |
| `VOXELPOD_AUDIT_RETENTION_DAYS` | `90` | Default audit log retention in days (`1`–`3650`, overridable in UI Settings). |
| `VOXELPOD_AUDIT_MAX_ROWS` | `50000` | Maximum retained audit log rows (`1000`–`500000`). |

### File Explorer & Archive Import

| Variable | Default | Description |
| --- | --- | --- |
| `VOXELPOD_FILE_MAX_UPLOAD_MB` | `1024` | Per-file upload limit in MiB for the server File Explorer (`0` = unlimited). |
| `VOXELPOD_FILE_MAX_ZIP_DOWNLOAD_MB` | `0` | Optional ZIP64 download limit in MiB (`0` = unlimited). |
| `VOXELPOD_FILE_ZIP_MAX_CONCURRENCY` | `2` | Max concurrent ZIP64 download streams (`1`–`8`). |
| `VOXELPOD_IMPORT_MAX_UPLOAD_MB` | `16384` | Max archive upload size in MiB for server/world imports (`0` = unlimited). |
| `VOXELPOD_IMPORT_MAX_EXTRACT_MB` | `32768` | Max uncompressed extraction size in MiB for server/world imports (`0` = unlimited). |
| `VOXELPOD_IMPORT_STAGING_TTL_MINUTES` | `120` | TTL in minutes before abandoned import staging folders under `imports/` are cleaned up. |
| `VOXELPOD_UPDATE_CHECK_ENABLED` | `true` | Checks GitHub Releases every 10 minutes (using ETag caching) for newer VoxelPod versions; set `false` for offline/air-gapped hosts. |

---

## `voxelpod-cli` Reference

In Docker Compose, run commands inside the `voxelpod` service (or with `docker run --rm`):

```bash
docker compose exec voxelpod voxelpod-cli <command>
```

On native Linux:

```bash
sudo -u voxelpod PYTHONPATH=/opt/voxelpod/backend python3 -m app.cli <command>
```

### Generate a Master Key

```bash
voxelpod-cli generate-key [--output /path/to/master.key] [--force]
```

Creates a 256-bit URL-safe base64 key. With `--output`, writes the file with `0600` permissions.

### Rotate the Master Key

Re-encrypts all database secrets (RCON passwords, CurseForge API key) from the old key to a new key and records an audit event:

```bash
voxelpod-cli rotate-key \
  [--data-dir /data] \
  [--old-key-file /secrets/master.key | --old-key-env OLD_KEY_VAR] \
  (--new-key-file /secrets/master.key.new | --new-key-env NEW_KEY_VAR)
```

After rotation, update `VOXELPOD_MASTER_KEY_FILE` (or `VOXELPOD_MASTER_KEY`) to the new key and restart VoxelPod.

### Reset an Administrator Password

Updates the user's Argon2id password hash, revokes all active sessions, and records an audit event:

```bash
voxelpod-cli reset-password <username> [--data-dir /data] [--password-stdin]
```

Minimum password length is 12 characters.

### Disable Two-Factor Authentication (Emergency Recovery)

Disables TOTP 2FA for a user, deletes encrypted TOTP secrets and recovery codes, revokes all active sessions, and records a `cli.disable_mfa` security audit event:

```bash
voxelpod-cli disable-mfa <username> [--data-dir /data]
```

---

## Operations & Recovery

- **Keep key and database backups separate:** Store `data/app/voxelpod.db` separately from `secrets/master.key` in Docker (or `/srv/voxelpod/app/voxelpod.db` separately from `/etc/voxelpod/master.key` on native Linux).
- **Crash recovery:** On startup, VoxelPod automatically reconciles container states, sends `save-on` and removes `.tar.zst.tmp` if a live backup was interrupted, and recovers interrupted rollback swaps (`.old` / `.staging-*`).
- **Audit log pruning:** Runs at startup and daily at `03:15 UTC` via `APScheduler`, trimming entries older than the configured retention period or exceeding `VOXELPOD_AUDIT_MAX_ROWS`.
- **Import staging cleanup:** Abandoned archive import staging directories under `imports/` are cleaned up automatically at startup and daily at `03:30 UTC` after `VOXELPOD_IMPORT_STAGING_TTL_MINUTES`.

---

## Security Architecture & Known Residual Risks

### Defense-in-Depth Controls

- **Socket Proxy Isolation:** VoxelPod never mounts `/var/run/docker.sock` directly. `wollomatic/socket-proxy` enforces a strict HTTP method + path allowlist (no `exec`, `attach`, `volumes`, `networks`, `build`, or `prune`).
- **Hardened Sibling Containers:** Minecraft containers run as non-root (`User: <uid>:<gid>`), `Privileged: false`, `no-new-privileges:true`, `CapDrop: ["ALL"]`, with dynamic memory headroom (`25%` of heap, clamped to `512`–`4096 MB`), swap disabled (`MemorySwap = Memory`), and an image allowlist.
- **Encryption at Rest:** Sensitive database fields use versioned AES-256-GCM (`v1:`) with fail-fast startup validation.
- **Authentication, 2FA & Sessions:** Argon2id password hashes, optional RFC 6238 TOTP two-factor authentication (160-bit secrets encrypted with AES-256-GCM in `app_secrets`, atomic time-step replay protection, 8 Argon2id-hashed single-use recovery codes, dedicated 2FA rate limiting with security webhook alerts), 256-bit session tokens stored only as SHA-256 digests in SQLite, `HttpOnly; SameSite=Lax` cookies, session-bound `X-CSRF-Token` headers, `Origin` verification, and dual IP + username login rate limiting.
- **Input, Path & SSRF Guards:** Central `Path.resolve().is_relative_to(...)` and symlink checks for all server, backup, config, crash-snapshot, mod/datapack, and player-data operations; tar-slip and size guards on rollback extraction; strict server-side protection for `rcon.password`, `enable-rcon`, `rcon.port`, `server-port`, `server-ip`, and `*.password`/`*.secret` keys in `server.properties`; strict Mojang texture and CDN (`cdn.modrinth.com`, `edge.forgecdn.net`, `mediafilez.forgecdn.net`) allowlists with redirect validation and mandatory upstream hash verification; persistent crash log snapshots stored outside container mounts (`crashes/<server_id>/`) with secret redaction and rotation (`VOXELPOD_CRASH_HISTORY_MAX_PER_SERVER`); append-only audit log with recursive secret redaction.

### Known Residual Risks (Transparent Trade-Offs)

1. **Path-level socket proxy (`wollomatic/socket-proxy`):** `wollomatic/socket-proxy` filters HTTP methods and URL paths, not JSON request bodies on `POST /containers/create`. A full compromise of the VoxelPod process itself could still create privileged containers via the allowed endpoint; protecting the VoxelPod dashboard and host remains critical.
2. **Shared `voxelpod-mc` bridge network:** Managed Minecraft containers share the `voxelpod-mc` bridge so VoxelPod can reach RCON. This is mitigated by unique, randomly generated 32-character RCON passwords per server and strict isolation from `voxelpod-docker`.
3. **Plaintext `RCON_PASSWORD_FILE` in server directory:** `itzg/minecraft-server` reads `.voxelpod-rcon-secret` (`chmod 600`) instead of an environment variable (avoiding exposure via `docker inspect`). The file is strictly excluded from `.tar.zst` backups and inaccessible through the config editor.
4. **Optional `playit.gg` host networking (`docs/examples/docker-compose.playit.yml`):** `playit-agent` uses `network_mode: host` so tunnels can reach `127.0.0.1:<server_port>` directly, and drops all Linux capabilities (`cap_drop: [ALL]`) while re-adding only `CHOWN` (required by `playitd >= 2.1.0` to assign `/run/playit/playitd.sock` to the `playit` group). While `playit-agent` shares the host network stack (instead of a bridge network), `socket-proxy` remains isolated in `voxelpod-docker` and RCON (`25575`) is never published on the host.
