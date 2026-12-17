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
VoxelPod runs each Minecraft instance as an isolated sibling container, combining a streamlined, intuitive management workflow with native modpack deployment and RCON-synchronized backups.

## Planned Core Features
- **Container-per-Server Isolation:** Manages each server instance in a dedicated container behind a restricted Docker socket proxy.
- **Integrated Modpack Browser:** Search and install modpacks directly from **Modrinth**, **CurseForge**, and **Feed The Beast (FTB)** without manual archive handling.
- **Automated Backups & One-Click Reroll:** Consistent world snapshots (`.tar.zst`) coordinated via RCON (`save-off` / `save-all` / `save-on`) with fast state restoration.
- **Real-Time Console & Telemetry:** WebSocket log streaming, RCON command execution, and live resource monitoring.

## Development & Requirements
- **Python:** 3.12+ (official Docker runtime/test image uses `python:3.14-slim`)
- **Node.js:** 24 LTS (`node:24-alpine` in Docker frontend build)
- **Backend checks:** `ruff check backend && ruff format --check backend && mypy backend/app && pytest backend/tests -m "not integration"`
- **Frontend checks:** `npm --prefix frontend run lint && npm --prefix frontend run typecheck && npm --prefix frontend run build`
- **Docker test target:** `docker build --target test -f docker/Dockerfile -t voxelpod-test . && docker run --rm voxelpod-test pytest backend/tests -m "not integration"`

## Disclaimer & Maintenance Status
This project is developed primarily as a personal hobby and learning exercise.

- **No Maintenance Guarantee:** This software is provided as-is. Issues, pull requests, and feature requests may not be actively monitored or addressed.
- **Use at Your Own Risk:** VoxelPod interacts with container runtimes and host storage. You are solely responsible for securing your deployment, managing backups, and evaluating security implications in your own environment.

## License
Licensed under the [MIT License](LICENSE).
