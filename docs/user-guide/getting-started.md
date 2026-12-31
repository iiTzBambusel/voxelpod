# Getting Started & Navigation

VoxelPod manages each Minecraft server in an isolated sibling Docker container (`itzg/minecraft-server`) behind an allowlisted Docker socket proxy. All day-to-day operations—creating servers, installing modpacks, running backups, editing files, and monitoring players—happen directly in the web dashboard.

![VoxelPod dashboard overview and primary navigation](./images/01-dashboard-overview.webp)

1. **Primary Navigation** — Switch between **Servers**, **Audit Log**, and **Help & Docs** from any page.
2. **Account Menu** — Open **Settings**, **System Webhooks**, or sign out of the current or all devices.
3. **Server List & Quick Actions** — Monitor status, live RAM, players, and start, stop, or open consoles directly.

## Primary Navigation

The top header stays visible across all authenticated views:

- **VoxelPod Logo** — Returns to the main **Servers** dashboard (`/`).
- **Servers** — Lists all managed Minecraft servers with live status, RAM usage, online players, and quick actions.
- **Audit Log** — Opens the append-only security and administrative event log (`/audit`).
- **Help & Docs** — Opens this offline user guide (`/docs`) with full-text search across all chapters.

> [!TIP]
> Look for small **`?`** help icons next to complex sections (such as Backups, Schedules, Files, Config, Webhooks, and modals). Clicking `?` on a page opens the matching guide section with a **Back** button; clicking `?` inside a modal opens a new browser tab so unsaved form inputs are preserved.

## Account Menu

Click your avatar initials in the top-right corner to open the account menu:

- **Settings** — Appearance (Light, Dark, System theme), optional Two-Factor Authentication (2FA), CurseForge API key, audit and system log retention, downloadable system logs, and update checks.
- **System Webhooks** — Global Discord webhook notifications for host resources, VoxelPod updates, and login security alerts.
- **Sign out** — Ends your current browser session.
- **Sign out all devices** — Revokes all active sessions for your account across every browser and device.

## Footer & Status Indicators

The footer at the bottom of every page displays:

- **VoxelPod Version** — The currently running release version (for example `v0.3.0`).
- **Update Available** — Appears in the header and footer when a newer GitHub release is detected (if `VOXELPOD_UPDATE_CHECK_ENABLED=true`). Click it to view release notes and copy-ready upgrade commands.
- **Help & Docs** — Quick link to this documentation.
- **Docker Proxy Status** — Shows **Docker Proxy OK** (green) when VoxelPod can reach `wollomatic/socket-proxy`, or **Docker Proxy Unreachable** (amber) if the proxy is down.

## Themes & Language

VoxelPod supports **Light**, **Dark**, and **System** themes as well as **English** and **German** UI languages:

- Before login (Setup and Login pages), use the compact theme and language switchers in the top-right corner.
- Once signed in, switch themes or language under **Account Menu → Settings → General**.
- The live Minecraft console always uses a dark terminal palette for crisp ANSI and `§` color legibility.

## Next Steps

- Create your first server in [Dashboard & Creating Servers](./dashboard-and-servers.md).
- Deploy a modpack in [Modpacks & Safe Upgrades](./modpacks-and-upgrades.md).
- Bring over an existing world in [Importing Servers & Worlds](./server-import.md).
