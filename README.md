<p>
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/assets/voxelpod-logo-dark.svg" />
    <source media="(prefers-color-scheme: light)" srcset="docs/assets/voxelpod-logo-light.svg" />
    <img alt="VoxelPod" src="docs/assets/voxelpod-logo-dark.svg" width="280" />
  </picture>
</p>

# VoxelPod

A lightweight, security-focused web dashboard for deploying and managing Dockerized Minecraft servers.

## Overview

VoxelPod runs each Minecraft instance as an isolated sibling container (`itzg/minecraft-server`) behind an allowlisted Docker socket proxy (`wollomatic/socket-proxy`), combining a clean, straightforward web UI with native modpack deployment, RCON-synchronized backups, and strong security defaults.

## Features (v0.2.4)

- **Container-per-Server Isolation:** Manages each Minecraft server in a dedicated non-root sibling container (`CapDrop: ALL`, `no-new-privileges:true`, dynamic memory headroom, automatic Docker log rotation) behind a restricted `wollomatic/socket-proxy`.
- **Dashboard Overview & Custom Order:** Reorder servers freely via drag-and-drop (desktop + keyboard) or mobile arrows with persistent SQLite ordering, alongside live per-server RAM bars, online player counts/tooltips, and directory sizes.
- **Server Lifecycle & Wizard:** Create, start, stop, restart, edit, and recreate **Vanilla**, **Paper**, **Fabric**, **NeoForge**, and **Forge** servers with searchable version selection (including offline fallback), automatic port allocation (no manual Compose port-range mapping required), explicit EULA confirmation, an optional 2-step Game Settings wizard, optional Aikar's JVM flags, and automatic archived log retention (`logs/*.log.gz`).
- **Server & World Archive Import:** Upload existing `.zip`, `.tar.gz`, `.tgz`, or `.tar.zst` worlds or full server archives to create new Base or Modpack servers with automatic lossless Paper/Spigot ↔ Vanilla/Fabric/Forge dimension conversion and hardened `server.properties` import.
- **Per-Server File Explorer:** Browse server directories, drag-and-drop multi-file and folder uploads (with folder-hover merge and conflict resolution), multi-select bulk ZIP64 downloads and deletes, edit mod/plugin configs in a full-width inline editor, and enforce strict read-only protection while a server is running.
- **Real-Time Console & RCON:** WebSocket log streaming with ANSI and Minecraft `§` color rendering plus authenticated internal RCON command execution.
- **Integrated Modpack Hub:** Search, inspect, and deploy modpacks directly from **Modrinth**, **CurseForge** (with AES-256-GCM encrypted API key storage), and **Feed The Beast (FTB)** without manual archive handling.
- **Automated Backups & One-Click Reroll:** Non-blocking `.tar.zst` world snapshots (`live` via `save-off` / `save-all` / `save-on` or `cold` with RCON countdown), configurable exclusion trees, per-profile retention, `APScheduler` task schedules, and atomic staging rollbacks with pre-rollback safety backups.
- **Config Editor & Live Telemetry:** Edit `server.properties` safely with server-side protection for managed keys and secrets, alongside live container CPU/RAM stats and host RAM overcommit warnings.
- **Graphical Player Management:** View online and recently seen players (with playtime and SSRF-hardened cached Mojang avatars) and run kick, ban/unban, op/deop, and whitelist actions in both running and stopped server modes.
- **Themes, Audit Log & CLI:** Switchable Light, Dark, and System themes (with a permanently dark console), an append-only security and administrative audit log with configurable retention, and `voxelpod-cli` for master key generation, key rotation, and password resets.

## Quick Start

### Option 1: One-Line Installer (Docker)

Run the Docker Compose quick installer, press Enter once to accept the detected defaults, and open the printed URL:

```bash
curl -fsSLO https://raw.githubusercontent.com/iiTzBambusel/voxelpod/main/scripts/install.sh && bash install.sh
```

### Option 2: Manual Docker Compose

Create the host folders (`./data` and `./secrets`), download `docker-compose.yml`, and start VoxelPod — the master encryption key and server ports are initialized automatically:

```bash
mkdir -p voxelpod/data voxelpod/secrets && chmod 700 voxelpod/secrets && cd voxelpod
curl -fsSLO https://raw.githubusercontent.com/iiTzBambusel/voxelpod/main/docker-compose.yml
docker compose up -d
docker compose logs voxelpod 2>&1 | grep "One-Time Setup Token"
```

Open `http://<server-ip>:8000` in your browser to create the initial administrator account.

## Documentation

| Guide | Description |
| --- | --- |
| [Docker & Container Platforms](docs/deployment-docker.md) | Zero-config Compose setup, upgrades, backups, plus Podman, Portainer, Unraid, and TrueNAS SCALE. |
| [Docker with `playit.gg`](docs/deployment-playit.md) | Expose Minecraft servers without router port forwarding (`install.sh --playit` or Docker Compose). |
| [Native Linux Deployment](docs/deployment-native-linux.md) | Run VoxelPod natively via `systemd` with `wollomatic/socket-proxy` on `127.0.0.1:2375`. |
| [Reverse Proxy & HTTPS](docs/reverse-proxy.md) | Production TLS and WebSocket configurations for Caddy, Nginx, and Traefik v3. |
| [Security, Config & Operations](docs/security-and-operations.md) | Environment variable reference, `voxelpod-cli` commands, recovery procedures, and threat model. |
| [Changelog](CHANGELOG.md) | Release history and changes per version. |

## Development & Requirements

- **Python:** 3.12+ (official Docker runtime/test image uses `python:3.14-slim`)
- **Node.js:** 24 LTS (`node:24-alpine` in Docker frontend build)
- **Backend checks:** `ruff check backend && ruff format --check backend && mypy --config-file backend/pyproject.toml backend/app && pytest backend/tests -m "not integration"`
- **Frontend checks:** `npm --prefix frontend run lint && npm --prefix frontend run typecheck && npm --prefix frontend run build`
- **Docker test target:** `docker build --target test -f docker/Dockerfile -t voxelpod-test . && docker run --rm voxelpod-test pytest backend/tests -m "not integration"`

## Disclaimer & Maintenance Status

This project is developed primarily as a personal hobby and learning exercise.

- **No Maintenance Guarantee:** This software is provided as-is. Issues, pull requests, and feature requests may not be actively monitored or addressed.
- **Use at Your Own Risk:** VoxelPod interacts with container runtimes and host storage. You are solely responsible for securing your deployment, managing backups, and evaluating security implications in your own environment.

## License

Licensed under the [MIT License](LICENSE).
