# Changelog

All notable changes to VoxelPod are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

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
