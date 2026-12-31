# Changelog

All notable changes to VoxelPod are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [0.4.0] - 2026-12-31

### Added

- **Full English & German Localization (i18n):** Added a zero-dependency `I18nProvider` with `Intl`-aware number/date formatting, an accessible `LanguageSwitcher` on Setup, Login, and **Settings → General**, structured backend `ErrorCode` responses (`AppHTTPException`) with localized frontend error messages, and a hardened `422` validation handler stripping raw `input` fields.
- **One-Click Mod Browser & Management:** Added a dedicated **Mods** tab for standalone `Fabric`, `NeoForge`, and `Forge` servers supporting Modrinth and CurseForge search, BFS `required` dependency resolution (depth `3`, max `25`), optional/incompatible hints, managed vs. unmanaged `.jar`/`.jar.disabled` toggling and deletion, manual **Check for Updates** with 1-click updates, and hardened HTTPS CDN downloads (strict host allowlist, redirect validation, free-disk checks, ZIP magic-byte & mandatory upstream hash verification, atomic `.voxelpod-mod.tmp.*` staging, `managing_mods` lock & crash recovery, Alembic migration `0014`).
- **World-Scoped Datapack Browser & Management:** Added a **Datapacks** tab for all server types (including modpack servers) targeting `<level-name>/datapacks/` (even before initial world generation for worldgen datapacks), supporting Modrinth (`loaders=["datapack"]` including hybrid projects) and CurseForge (`classId=6945`), dependency resolution, ZIP `pack.mcmeta` structure validation, managed `.zip` updates, unmanaged `.zip`/folder management, and `managing_datapacks` lock & crash recovery (Alembic migration `0015`).
- **Persistent Server Crash Diagnostics & Log Snapshots:** Unexpected container exits now persist structured crash reports (`server_crashes` via Alembic migration `0016`) and redacted container `stdout`/`stderr` tail snapshots under `<data_dir>/crashes/<server_id>/` across restarts and container recreates, with broad cause classification (`container_oom`, `java_heap_oom`, `java_version_mismatch`, `eula_not_accepted`, `port_in_use`, `world_corrupt`, `mod_or_plugin_error`, `startup_failed`, `unknown`), `server.crashed` Audit Log entries, enriched `server_crashed` Discord webhook embeds, and a new **Crash Diagnostics** dialog accessible from crash banners and the Console header.
- **Unified "Newest" Sorting & Series Version Filtering:** Added **Newest** sorting across the Modpack Hub (Modrinth, CurseForge `sortField=11`, FTB `/public/modpack/all`), Mods browser, and Datapacks browser, plus series/prefix Minecraft version filtering in the Modpack Hub (e.g. typing `26` or `26.*` matches all `26.x` releases via Modrinth OR-facets, CurseForge `gameVersions` up to 4 releases with a UI hint, and FTB prefix matching).
- **Documentation & Help Links:** Added the `Mods & Datapacks` chapter to the offline **Help & Docs** guide, wired `?` help links in the Mods, Datapacks, and Crash Diagnostics views, and updated the User Guide for i18n, series version filtering, and crash diagnostics.

## [0.3.0] - 2026-12-27

### Added

- **Curated JVM Performance Presets & Container Swap Protection:** Replaced the single Aikar checkbox across all four server modals (*Create*, *Modpacks*, *Import*, *Edit*) with `ServerJvmFlagsSelect` offering four curated `itzg/minecraft-server` presets (`Default`, `Aikar's Flags`, `MeowIce Flags` for Java 17+, and `Generational ZGC` for Java 21+ on `itzg >= 2026.11.0`), dynamic **Recommended** hints, Java compatibility validation, soft warnings for low RAM/cores/`ARM64`, and an inline **Which preset should I choose?** matrix (Alembic migration `0013` automatically migrates existing `use_aikar_flags=true` servers to `aikar`). Managed Minecraft containers now disable swap (`MemorySwap = Memory`), raise the container headroom cap from `2048 MB` to `4096 MB` (displayed alongside `Heap + Headroom` in `ServerMemoryInput`), and surface `OOMKilled` crashes clearly in the UI.
- **Searchable Minecraft Version Combobox in Modpack Hub:** Replaced the plain MC version text input in `ModpackCreateFlow` with a searchable `VersionCombobox` (`filter` mode) backed by `VersionCatalogService`, featuring prefix-first matching, an **All versions** reset option, clear button, keyboard navigation, and offline custom-input fallback across Modrinth, CurseForge, and FTB.
- **Optional Pre-Upgrade Backup Skip After Failure:** When an automatic `pre_upgrade` safety backup fails (e.g. insufficient disk space), `EditServerModal` now surfaces the failure reason, free disk space, a **Manage Backups** shortcut, and an explicit opt-in checkbox (**Upgrade Without Backup**) enforced server-side only after a prior failure and recorded in the Audit Log.
- **Optional TOTP Two-Factor Authentication (2FA):** Added optional per-account RFC 6238 TOTP 2FA under **Settings → Security** with locally rendered SVG QR codes (`segno`, zero external requests), manual setup key, AES-256-GCM encrypted TOTP secrets in `app_secrets` (rotated automatically by `voxelpod-cli rotate-key`), 8 Argon2id-hashed single-use recovery codes (copy/download + regeneration), two-step login flow, atomic TOTP time-step replay protection, dedicated 2FA rate limiting (with `security_alert` Discord webhook support), audit logging, and emergency recovery command `voxelpod-cli disable-mfa <username>` (Alembic migration `0012`).
- **Filtered Audit Log Export (JSON & CSV):** Added `GET /api/audit/export` and **Export JSON** / **Export CSV** actions in the Audit Log view, preserving all active filters with `Cache-Control: no-store`, chunked streaming, `audit.exported` audit recording, and OWASP CSV formula-injection neutralization.
- **Integrated Offline User Guide (`Help & Docs`):** Added a modular English user guide under `docs/user-guide/` (9 chapters with cropped, annotated dark-mode `.webp` screenshots) as a single source of truth for GitHub and the VoxelPod UI. Bundled offline into the frontend build (`vite.config.ts` / `docker/Dockerfile`) with a new `/docs` view reachable from the primary header navigation and footer, featuring a sticky scroll-spy sidebar, instant local full-text search, native `<dialog>` screenshot lightbox, contextual `?` help links across pages and modals, and strict XSS-safe AST rendering via `SafeMarkdown` (allowlisted local images only, no external requests).
- **Discord Webhooks (Server & System Notifications):** Added per-server Discord webhooks (new `Webhooks` tab on server detail pages for backup/rollback failures, backup completions, server crashes, and separate start/stop/restart events) and global system webhooks (new `System Webhooks` page in the user menu for critical host disk/RAM usage, VoxelPod update availability, and security alerts such as login rate limits). Webhook URLs are validated against an SSRF allowlist (`discord.com` / `discordapp.com` with optional `?thread_id=...`, redirects blocked), encrypted at rest with AES-256-GCM in `app_secrets` (automatically rotated by `voxelpod-cli rotate-key`), masked in UI and audit logs, and dispatched asynchronously with per-event cooldowns and a synchronous `Test` button (Alembic migration `0011`).

## [0.2.6] - 2026-12-24

### Added

- **Safe Server Upgrades & Pre-Upgrade Safety Backups:** Restricted existing server type/version edits to safe forward upgrades (`Vanilla → Paper / Fabric / NeoForge / Forge`, `Paper → Vanilla`, mod loaders & modpacks type-locked, no version downgrades, `LATEST` pinning validated against detected version). Every type or version change requires explicit confirmation and automatically stops the server, creates a `pre_upgrade` safety backup (retained via `VOXELPOD_BACKUP_PRE_UPGRADE_RETENTION`, default `3`), and performs lossless `Paper → Vanilla` world conversion before recreating the container (`Vanilla → Paper` uses Paper's native migration on first start).
- **Backup Metadata & Automatic Configuration Rollback:** All VoxelPod `.tar.zst` backups now embed secret-free server metadata (`.voxelpod-meta.json` and `backups.server_metadata_json` via Alembic migration `0010`). Restoring a backup automatically reverts server type, version, Java image, and modpack version (including container recreate) and previews configuration changes in the Restore modal.
- **Non-Binding Import Suggestions (`level.dat` & Manifests):** Server archive analysis now pre-fills non-binding type, version, Java image, and modpack suggestions from `.voxelpod-meta.json`, Modrinth/CurseForge/FTB manifests, or a hardened read-only `level.dat` NBT reader + loader heuristics, while always keeping every setting editable.
- **Improved Modpack Memory Recommendations:** Raised default modpack RAM pre-selection from `4 GB` to `6 GB` (`6144 MB`, gently capped to `<= 80%` of host RAM), displays FTB `Minimum` and `Recommended` specs as badges, and links directly to Modrinth/CurseForge modpack pages where platforms omit structured RAM specs.

## [0.2.5] - 2026-12-23

### Added

- **Unified Memory Slider (`ServerMemoryInput`):** Replaced per-modal RAM preset rows and the bare MB input in `Edit Server` with a unified, accessible range slider (`0.5 GB` steps, dynamically capped at `80%` of host RAM with clickable scale marks and a `GB | MB` unit toggle supporting custom inputs up to `64 GB`) across *New Server*, *Modpacks*, *Import Server*, and *Edit Server*.
- **Formatted Release Notes (`UpdateModal`):** Added a lightweight, XSS-safe React Markdown renderer (headings, lists, blockquotes, inline code, fenced code blocks, and sanitized `https://` links without raw HTML) for GitHub release notes in the Update modal.

### Changed

- **Consistent EULA & Checkbox Styling in Import Modal:** Aligned the `Import Server` modal's EULA agreement box (amber highlight, error state, clickable `https://aka.ms/MinecraftEULA` link), auto-start toggle, and Aikar's JVM Flags wording with `New Server` and `Modpacks`.

### Fixed

- **Dashboard Online Players Tooltip Positioning:** Added explicit CSS anchor binding (`anchor-name` / `position-anchor`) and robust fallback positioning so the online players tooltip anchors directly above the server's player count instead of detaching to the top-left corner of the viewport.
- **Players Tab Refresh & Mixed UUID Resolution:** Automatically refresh the `Players` tab when a server's runtime state or active operation finishes (e.g. after stopping), and fall back across mixed online (v4) / offline (v3) UUID entries so `Last Seen` and `Playtime` resolve reliably and offline moderation actions match the server's configured `online-mode`.
- **Preserve `Last Seen` Timestamps on Import & Rollback:** Safely restore original regular-file modification timestamps (`mtime`) when extracting `.zip`, `.tar.gz`, and `.tar.zst` archives during server imports and backup rollbacks so `world/playerdata/<uuid>.dat` timestamps are preserved.

## [0.2.4] - 2026-12-23

### Changed

- **Update Modal (`:latest` Migration & Controls):** For containers running a pinned image tag, the Docker Compose update commands now switch `.env` to `VOXELPOD_VERSION=latest` once so all subsequent updates only need `docker compose pull voxelpod && docker compose up -d` (with a note explaining how to keep pinning a specific version if preferred).
- **Update Modal Cleanup:** Removed the non-functional `Copy commands` button (blocked by browsers on plain HTTP LAN origins); commands remain directly selectable in the code block.

## [0.2.3] - 2026-12-22

### Upgrading from v0.2.x (Switching to `:latest`)

Starting with `v0.2.3`, VoxelPod Compose defaults use `VOXELPOD_VERSION=latest` so future updates only require `docker compose pull voxelpod && docker compose up -d`. If your existing `.env` pins `VOXELPOD_VERSION=0.2.2`, you can switch it once with `sed -i 's/^VOXELPOD_VERSION=.*/VOXELPOD_VERSION=latest/' .env` (or keep pinning specific versions if you prefer). Future releases will automatically detect whether your container runs `:latest` or a pinned tag.

### Added

- **Custom Dashboard Server Order:** Added persistent SQLite-backed custom server ordering (`sort_order` with Alembic migration `0009`, `PUT /api/servers/order`, and `sort=custom` default) featuring desktop drag-and-drop (`⋮⋮` handle + keyboard `Space`/`Enter` + `ArrowUp`/`ArrowDown` reordering) and mobile `↑`/`↓` buttons, with new/imported servers automatically placed at the top and no pagination in Custom Order mode.
- **Enhanced Dashboard Server Overview:** Replaced the `Port` column on the dashboard overview (port remains visible on server detail pages) with a compact single-line live RAM bar (`% | bar | used / limit`), live RCON player count (`online / max` with an accessible hover/focus/click tooltip listing online player names), and cached per-server directory sizes (`servers/<id>/` excluding `backups/`) served via `GET /api/servers/metrics`.
- **Per-Server Minecraft Log Retention & Global System Log Retention:** Added scheduled/startup cleanup of archived per-server `servers/<id>/logs/*.log.gz` files (`mc_log_retention_days`, default `30` days, `0` to disable, never touching `latest.log`) under **Advanced Settings** in server modals alongside fixed `10m × 3` Docker container log rotation, plus configurable day-based retention for VoxelPod system logs (`PUT /api/system/logs/retention`, default `30` days, `0` to disable) directly in **Settings → Logs & Audit → System Logs**.
- **Release Tooling:** Added `scripts/bump-version.sh` (`--check`, `--dry-run`, and version bump mode) for consistent SemVer updates across backend, frontend, and documentation.

### Changed

- **`:latest` Image Defaults & `main` Raw URLs:** Updated `docker-compose.yml`, `docs/examples/docker-compose.playit.yml`, `.env.example`, `scripts/install.sh`, and deployment guides to default to `:latest` / `main` while keeping optional version pinning via `VOXELPOD_VERSION`.
- **Smart Update Modal:** Added automatic detection of the running container's image tag (`running_image_tag` in `GET /api/system/updates`) so the update modal adapts Docker commands for `:latest` vs. pinned `.env` setups and reminds users to check release notes for Compose or `systemd` changes.

## [0.2.2] - 2026-12-19

### Added

- **Host Disk Usage Tile:** Replaced the dashboard's `MC Allocated RAM (Running)` tile with live disk utilization for the VoxelPod data volume (`/data`), coloring the bar amber at `>= 80 %` and red at `>= 90 %`. Running Minecraft RAM allocation now appears in the `Host RAM` card subtitle while the RAM overcommit banner and start confirmation modal remain unchanged.
- **Rendered Server MOTD Card:** Added an XSS-safe rendered MOTD preview card directly above Live Usage on the server detail page (reading `motd` from `server.properties`, supporting classic `§` color/formatting codes, `\uXXXX` escapes, line breaks, and emojis) with an `Edit MOTD` deep link that focuses `motd` in the Config Editor and provides a return button back to the previous tab.
- **Categorized Settings with Scroll-Spy:** Organized Settings into four categories (*General*, *Integrations*, *Logs & Audit*, *System & Updates*) with a sticky left sidebar on desktop, a sticky horizontal pill bar on mobile, and scroll-spy active-state tracking.
- **Downloadable System Logs:** Added a secret-redacting `RotatingFileHandler` under `/data/app/logs/voxelpod.log` (`VOXELPOD_SYSTEM_LOG_MAX_MB=5`, `VOXELPOD_SYSTEM_LOG_BACKUP_COUNT=3`), authenticated status and streaming download endpoints (`GET /api/system/logs`, `GET /api/system/logs/download` with `Cache-Control: no-store` and audit logging), and a **System Logs** card in Settings.

### Changed

- **Cleaner Header Navigation:** Removed the duplicate `Settings` button from the top navigation bar (Settings remains accessible from the user avatar menu with active-state highlighting).
- **Compose Log Rotation:** Added default Docker `json-file` log rotation (`max-size: "10m"`, `max-file: "3"`) to `voxelpod`, `socket-proxy`, and `playit-agent` across all Compose files.

### Security

- **Playit Compose Least Privilege:** Removed the unintentionally copied `cap_add: [CHOWN]` from `socket-proxy` and `voxelpod` in `docs/examples/docker-compose.playit.yml` (keeping `CHOWN` strictly on `playit-agent` where `playitd >= 2.1.0` requires it).

## [0.2.1] - 2026-12-18

### Added

- **Update Notification & Commands Modal:** Added backend-cached GitHub Releases check (`GET /api/system/updates`, 10-minute `ETag`-cached polling with `VOXELPOD_UPDATE_CHECK_ENABLED` opt-out), a header `Update Available! Version: ...` indicator when a newer version is available, and an update modal that automatically detects Docker vs. Native Linux and shows copyable upgrade commands plus release notes.

### Changed

- **Streamlined Header & User Menu:** Replaced standalone header sign-out buttons and the header theme switcher with a click-triggered avatar dropdown menu (`Settings`, `Sign out`, `Sign out all devices`), and moved the Docker Proxy / SQLite system status from the header into **Settings → System Status & Updates** alongside a compact footer indicator.

### Fixed

- **`playit.gg` Agent Startup (`playitd >= 2.1.0`):** Added `cap_add: [CHOWN]` alongside `cap_drop: [ALL]` in `docs/examples/docker-compose.playit.yml` so `playitd` can assign `/run/playit/playitd.sock` to the `playit` group instead of failing with `Operation not permitted`.
- **Server Archive Import Error Handling:** Added pre-upload and pre-extraction free-disk-space checks and `ENOSPC` handling (`HTTP 507 Insufficient Storage` instead of `HTTP 500`), as well as clean `HTTP 400` errors for unsupported ZIP compression methods or encrypted/corrupted archives.
- **Modpack Creation Auto-Start Default:** Fixed `ModpackCreateFlow` and `ModpackDeployRequest` resetting `Start server immediately after creation` to `true` when selecting a modpack so all server creation and import flows consistently default to `false`.
- **Crashed Server File Access & Mojang Timeouts:** Allowed File Explorer write operations when a server is in the `crashed` state (so broken mods or configs can be fixed without deleting the server) and increased Mojang skin lookup timeouts (`10s` read / `6s` connect) for transient CDN/IPv6-fallback delays.

### Security

- **Container RCON Secret Protection:** Hidden and blocked `.rcon-cli.*` files (`.rcon-cli.env`, `.rcon-cli.yaml` created by `itzg/minecraft-server`) from the File Explorer, ZIP downloads, `.tar.zst` backups, and archive imports.

### Documentation

- Added `playit.gg` troubleshooting guidance in `docs/deployment-playit.md` for hosts hitting `SessionNotSetup` reconnect loops on IPv6-incomplete networks (`Only IPv4` agent setting) and for avoiding duplicate `SECRET_KEY` usage across multiple agent containers.
- Updated installer and deployment references to `v0.2.1` and documented the `CHOWN` capability trade-off in `docs/security-and-operations.md`.

## [0.2.0] - 2026-12-18

### Added

- **Per-Server File Explorer (`Files` Tab):** Browse `servers/<id>/` directories, drag-and-drop multi-file and whole-folder uploads (with folder-hover merge, empty folder creation, and `Overwrite` / `Skip` / `Overwrite All` / `Skip All` conflict handling), select multiple entries with a floating bottom-right bulk action bar for ZIP64 downloads and bulk deletes, and edit mod/plugin configs (`<= 1 MiB`) in a full-width inline code editor with line numbers, `Tab`, `Ctrl+S`, unsaved-changes guard, and a deep link to the `Config` tab.
- **Server & World Archive Import (`Import Server`):** Stream-upload `.zip`, `.tar.gz`, `.tgz`, or `.tar.zst` worlds or full server archives to create new **Base Server** or **Modpack** instances, with automatic lossless conversion between Paper/Spigot (`world_nether`, `world_the_end`) and Vanilla/Fabric/Forge (`world/DIM-1`, `world/DIM1`) dimension layouts, compatible `server.properties` import with fresh port and RCON assignment, and automatic TTL cleanup of abandoned `imports/` staging folders.
- **Audit Log Coverage:** Added `"files"` audit category and server import audit events without recording file contents.

### Changed

- **Dynamic Java Heap & Headroom Telemetry:** Non-Aikar servers now receive a dynamic `INIT_MEMORY` (`25%` of heap, clamped `512–2048 MB`) alongside `MAX_MEMORY` (while Aikar servers continue pre-allocating `INIT_MEMORY=MAX_MEMORY`), and `ResourceStatsBar` uses headroom-oriented thresholds (`92%` / `96%`) with heap markers for all servers.
- **Burst-Safe Console Auto-Scroll:** `ConsolePanel` now keeps auto-scrolling reliably across rapid log bursts using `useLayoutEffect` and disables auto-scroll only on intentional user scroll-up (`wheel` / `touchstart`) until scrolled back to the bottom or clicked.
- **Auto-Start Default:** Disabled `Start server automatically` by default across all server creation and import flows (`CreateServerModal`, `ModpackCreateFlow`, `ImportServerModal`).

### Security

- **File Explorer Guards:** Enforced central path-traversal, symlink, and `O_NOFOLLOW` guards, hard invisibility and API lock for `.voxelpod-*` secrets, secret-stripped read-only `server.properties`, and strict `409 Conflict` read-only enforcement while a server is running or busy.
- **Archive Import Guards:** Enforced Zip-/Tar-Slip, symlink, hardlink, device-node, nesting-depth (`<= 32`), file-count (`250,000`), live decompression byte-counter, and free-disk-space guards, plus automatic removal of foreign root server `.jar` binaries, executable startup scripts, and foreign secrets in `server.properties`.

## [0.1.0] - 2026-12-17

Initial public release of VoxelPod.

### Added

- **Container-per-Server Orchestration:** `ServerProvider` abstraction and `DockerItzgProvider` managing hardened `itzg/minecraft-server` sibling containers (`User: <uid>:<gid>`, `CapDrop: ALL`, `no-new-privileges:true`, dynamic memory headroom, startup reconciliation, and crash recovery).
- **Server Lifecycle & Creation Wizard:** Create, start, stop, restart, edit, recreate, and delete Vanilla, Paper, Fabric, NeoForge, and Forge servers with searchable version catalogs, automatic port allocation, explicit EULA acceptance, optional 2-step Game Settings wizard, and optional Aikar's JVM flags.
- **Live Console & Internal RCON:** WebSocket log streaming with ANSI and Minecraft `§` formatting and authenticated RCON command execution over the isolated `voxelpod-mc` network.
- **Modpack Hub:** Search, inspect, and deploy modpacks from Modrinth, CurseForge, and Feed The Beast (FTB), including encrypted CurseForge API key storage and version updates.
- **Backup Engine, Scheduler & One-Click Rollback:** Non-blocking `.tar.zst` archives (`live` RCON-synchronized and `cold` countdown modes), exclusion tree browser, per-profile retention, `APScheduler` recurring tasks, and atomic staging rollback with pre-rollback safety backups.
- **Config Editor & Live Resource Monitoring:** `server.properties` editor with server-side protection for managed keys and secrets, plus live container CPU/RAM telemetry and host RAM overcommit warnings.
- **Graphical Player Management:** Online and offline player status, kick, ban/unban, op/deop, whitelist toggling, playtime tracking, and cached Mojang player head avatars.
- **Branding & Themes:** Custom SVG logo and favicon with switchable Light, Dark, and System themes and a permanently dark console.
- **Audit Log & CLI:** Append-only SQLite security and administrative audit log with configurable retention, plus `voxelpod-cli` (`generate-key`, `rotate-key`, `reset-password`).
- **Zero-Config Docker Startup:** Automatic `/data` mount detection (host bind mounts such as `./data` or Docker volume `Subpath`) and automatic first-start master key generation in `/secrets/master.key` (with fail-fast protection when an existing database is present).
- **Release & Installer Tooling:** Multi-arch GHCR container workflow (`linux/amd64`, `linux/arm64`) and interactive quick-install script (`scripts/install.sh`, including `--playit` support).

### Security

- Restrictive `wollomatic/socket-proxy` endpoint allowlist with dual network isolation (`voxelpod-docker` internal network vs. `voxelpod-mc`).
- AES-256-GCM encryption at rest (`v1:` tokens) with fail-fast master key validation and separation from SQLite storage.
- Argon2id password hashing, SHA-256-hashed SQLite sessions, `HttpOnly; SameSite=Lax` cookies, CSRF protection, Origin checks, dual IP/username login rate limiting, and one-time startup setup token.
- Central path-traversal, symlink, tar-slip, and SSRF guards across file, backup, config, and avatar operations.
- Hardened multi-stage `docker/Dockerfile` (`runtime` running as non-root UID/GID `1000:1000`, `pip`, `ensurepip`, and `setuptools` removed, Debian security updates applied).

### Documentation

- Updated `README.md` with `v0.1.0` feature overview and quick start.
- Added Docker & container platform guide (`docs/deployment-docker.md`).
- Added dedicated `playit.gg` Docker guide (`docs/deployment-playit.md`) and compose example (`docs/examples/docker-compose.playit.yml`).
- Added native Linux `systemd` deployment guide (`docs/deployment-native-linux.md`) with `voxelpod.service` and `docker-compose.socket-proxy-native.yml`.
- Added reverse proxy guide (`docs/reverse-proxy.md`) for Caddy, Nginx, and Traefik v3.
- Added security, environment variable, CLI, and operations reference (`docs/security-and-operations.md`).
