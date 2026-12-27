# Dashboard & Creating Servers

The **Servers** dashboard (`/`) gives you an at-a-glance overview of host capacity and every managed Minecraft server.

## Host Resource Bar

At the top of the dashboard, VoxelPod shows live host telemetry:

- **CPU** — Current host CPU utilization.
- **RAM** — Allocated server memory compared against total host RAM.
- **Disk** — Used and available storage on the VoxelPod data volume.

### RAM Overcommit Warnings

VoxelPod tracks total memory allocated to running servers:

- **Warning threshold (default `80%`)** — Displays a soft warning when starting another server would push allocated RAM past the threshold.
- **Confirmation threshold (default `95%`)** — Opens a confirmation modal before starting a server that would exceed this threshold.

Both thresholds can be tuned via `VOXELPOD_RAM_WARNING_THRESHOLD_PERCENT` and `VOXELPOD_RAM_CONFIRM_THRESHOLD_PERCENT` (see [Settings, Audit Log & CLI](./settings-audit-and-config.md#runtime-configuration-reference)).

## Server List & Custom Order

Each server row or card displays:

- **Name, Type & Version** — Server display name, type badge (`Vanilla`, `Paper`, `Fabric`, `NeoForge`, `Forge`, or `Modpack`), and resolved Minecraft version.
- **Runtime State** — `Running`, `Stopped`, `Starting`, `Stopping`, `Crashed`, or an active operation badge (such as `Backup` or `Restoring`).
- **Live RAM Bar** — Real-time container memory consumption relative to the server's configured limit.
- **Players** — Current online count out of `max-players`. Hover or focus on the count to see the list of online player names.
- **Disk Size** — Cached directory size of the server data folder.
- **Quick Actions** — `Start`, `Stop`, or `Restart` buttons directly on the row. Clicking anywhere else on the row opens the server's detail page.

### Reordering Servers

You can arrange servers in any custom order (persisted in SQLite):

- **Desktop:** Drag the grip handle on the left of a server row, or focus the handle and move it with keyboard arrow keys.
- **Mobile:** Use the up/down arrow buttons on each server card.

## Creating a Server

Click **+ New Server** on the dashboard and choose **Create Server** to open the creation wizard.

![Create Server wizard and advanced settings](./images/02-create-server-wizard.webp)

### Step 1: Core Settings

1. **Server Name** — Human-readable display name (used to derive a safe container slug).
2. **Server Type** — Choose **Vanilla**, **Paper**, **Fabric**, **NeoForge**, or **Forge**.
3. **Minecraft Version** — Searchable combobox populated from live upstream catalogs. If VoxelPod is offline, an offline fallback list lets you pick common versions or enter a custom version string.
4. **Memory (`ServerMemoryInput`)** — Unified slider (`0.5 GB` steps, capped at `80%` of host RAM) with clickable scale marks and a **`GB | MB`** toggle for custom values up to `64 GB`. Beneath the slider, VoxelPod shows the resulting **Docker container limit** (`Heap + Headroom`, where headroom scales at `25%` clamped to `512–4096 MB`) so you can avoid host memory overcommitment.
5. **Auto-Allocated Port** — VoxelPod automatically assigns the next free port from `VOXELPOD_PORT_RANGE` (default `25565–25665`). RCON ports remain internal to the Docker network and are never published to the host.
6. **JVM Performance Flags (`ServerJvmFlagsSelect`)** — Choose one of four curated presets with a dynamic **Recommended** hint and an inline **Which preset should I choose?** comparison table:
   - **Default (Standard JVM)** — Dynamic startup heap (`Xms = 25%`, up to `2 GB`, growing to `Xmx`). Best for small Vanilla servers (`< 4 GB` RAM).
   - **Aikar's Flags (G1GC)** — Pre-allocated heap (`Xms = Xmx`) with proven G1GC tuning. Compatible with Java 8+ (all MC versions).
   - **MeowIce Flags (G1GC · Java 17+)** — Modernized G1GC flags for Java 17+ / MC 1.18+ (also enables `-XX:+UseCompactObjectHeaders` automatically on Java 24/25 inside `itzg/minecraft-server`). Ideal for most modern Paper, Fabric, NeoForge, and Forge servers (`4–20 GB`).
   - **Generational ZGC (MeowIce · Java 21+)** — Low-latency ZGC with automatic `SoftMaxHeapSize` (`Memory - 2 GB`) for Java 21+ / MC 1.20.5+. Best for large heaps (`16–32 GB+`) on hosts with `8+` CPU cores; requires `itzg/minecraft-server` `2026.11.0+` (or `:latest`).
7. **Minecraft EULA** — Explicit confirmation checkbox linking to the official Minecraft EULA (`https://aka.ms/MinecraftEULA`) before the server can be created.

> [!NOTE]
> **Container Swap Protection & OOM Diagnostics:** All managed Minecraft containers run with swap disabled (`MemorySwap = Memory`) to prevent disk-swap GC freeze spikes. If your host kernel does not have cgroup swap accounting enabled, Docker logs a harmless warning without blocking container startup. If a container is terminated by the kernel OOM killer, VoxelPod surfaces **`(OOMKilled)`** directly in the server status and error banner — see [Troubleshooting `OOMKilled`](./dashboard-and-servers.md#troubleshooting-oomkilled-exit-code-137).

> [!TIP]
> Pre-allocated presets (**Aikar's**, **MeowIce**, **Generational ZGC**) reserve the full `Xmx` heap immediately at startup—seeing `95–98%` in the live RAM bar is normal and not a memory leak. JVM flags only reduce GC pauses; if TPS still drops, the bottleneck is usually world load, entities, view distance, plugins, or mods (check with a dedicated server profiler plugin/mod if needed). On `ARM64` hosts, `itzg/minecraft-server` automatically filters x86-specific MeowIce flags (VoxelPod displays a soft reminder).

### Advanced Settings

Expand **Advanced Settings** to configure optional low-level parameters:

- **Java Runtime** — Override the default `itzg/minecraft-server` Java tag (for example `Java 21` for MC 1.20.5–1.21.11 or `Java 17` for MC 1.18–1.20.4) if a specific version or plugin requires it.
- **Custom Port** — Override the auto-allocated port if you need a specific host port within the allowed range.
- **Auto-Start** — Automatically start the server container immediately after creation.

### Step 2: Optional Game Settings Wizard

Before finishing, you can optionally review and customize initial `server.properties` values (such as **MOTD**, **Gamemode**, **Difficulty**, **Max Players**, **View Distance**, **PvP**, and **Online Mode**) in a clean 2-step flow, or skip straight to creation and edit them later in the [Config Editor](./files-and-config.md#config-editor).

## Troubleshooting `OOMKilled` (Exit Code 137)

When Linux terminates a container for exceeding its memory limit (`OOMKilled`), follow these steps:

1. **Check Host RAM vs. Single-Server Limit:** Look at the **Host Resource Bar** on the dashboard. If host RAM is nearly full, stop other running servers or reduce their memory limits; if the host has plenty of free RAM, only this server exceeded its own container limit.
2. **Increase Server Memory (`Heap + Headroom`):** Open **Edit** on the server and raise **Memory (RAM)** (for example `+1–2 GB`). Always check the displayed **Docker container limit** (`Heap + Headroom`) against your available host RAM.
3. **Inspect Console & Logs:** Check the **Console** tab or open `logs/latest.log` in the **Files** tab for `OutOfMemoryError`, runaway world generation, or misbehaving mods/plugins.
4. **Tune World & JVM Settings:** Lower `view-distance` and `simulation-distance` in the **Config** tab. On larger modded servers, switching from **Default** to **MeowIce Flags** often stabilizes heap usage—and if you enabled **Generational ZGC** below `16 GB` RAM, switch back to **MeowIce Flags (G1GC)**.
