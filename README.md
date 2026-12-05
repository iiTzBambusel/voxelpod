# VoxelPod

A lightweight, security-focused web dashboard for deploying and managing Dockerized Minecraft servers.

## Overview
VoxelPod runs each Minecraft instance as an isolated sibling container, combining a streamlined, intuitive management workflow with native modpack deployment and RCON-synchronized backups.

## Planned Core Features
- **Container-per-Server Isolation:** Manages each server instance in a dedicated container behind a restricted Docker socket proxy.
- **Integrated Modpack Browser:** Search and install modpacks directly from **Modrinth**, **CurseForge**, and **Feed The Beast (FTB)** without manual archive handling.
- **Automated Backups & One-Click Reroll:** Consistent world snapshots (`.tar.zst`) coordinated via RCON (`save-off` / `save-all` / `save-on`) with fast state restoration.
- **Real-Time Console & Telemetry:** WebSocket log streaming, RCON command execution, and live resource monitoring.

## Disclaimer & Maintenance Status
This project is developed primarily as a personal hobby and learning exercise.

- **No Maintenance Guarantee:** This software is provided as-is. Issues, pull requests, and feature requests may not be actively monitored or addressed.
- **Use at Your Own Risk:** VoxelPod interacts with container runtimes and host storage. You are solely responsible for securing your deployment, managing backups, and evaluating security implications in your own environment.

## License
Licensed under the [MIT License](LICENSE).
