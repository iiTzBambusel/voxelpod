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

## Features (v0.4.0)

- **Isolated Server Lifecycle:** Run **Vanilla**, **Paper**, **Fabric**, **NeoForge**, and **Forge** servers in dedicated non-root `itzg/minecraft-server` sibling containers behind an allowlisted `wollomatic/socket-proxy`, with automatic port allocation, curated JVM performance presets (Aikar, MeowIce, Generational ZGC), swap protection, safe forward upgrades (`pre_upgrade` backups), and persistent **Crash Diagnostics** with redacted container log snapshots.
- **Modpack Hub, Mods & Datapacks:** Search and deploy modpacks from **Modrinth**, **CurseForge**, and **FTB** (with **Newest** sorting and series version filters like `26.*` or `1.21.*`), install mods with automatic dependency resolution for **Fabric**/**NeoForge**/**Forge**, manage world-scoped **Datapacks** on any server, or import `.zip`/`.tar.gz`/`.tar.zst` archives with Paper ↔ Vanilla conversion.
- **Live Console, Players & File Explorer:** Stream ANSI/`§`-colored logs over WebSocket, run internal RCON commands, manage online/offline players with cached avatars, browse/upload/edit files, and safely edit `server.properties`.
- **Backups, Rollback & Schedules:** Create non-blocking `live` or `cold` `.tar.zst` snapshots with exclusion trees, retention rules, `APScheduler` automation, and atomic one-click rollbacks (including server type/version metadata).
- **Multi-Language UI, Security & Offline Help:** Full **English & German** localization, optional TOTP 2FA with recovery codes, encrypted server/system Discord notifications, append-only audit log with JSON/CSV export, Light/Dark/System themes, and the bundled offline **Help & Docs** right inside the dashboard.

For the full feature walkthrough with screenshots, see the [User Guide](docs/user-guide/README.md).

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
| [User Guide](docs/user-guide/README.md) | Complete feature walkthrough with screenshots (also bundled offline in VoxelPod under **Help & Docs**). |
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
