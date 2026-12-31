# Modpacks & Safe Upgrades

VoxelPod integrates directly with major modpack platforms and protects existing worlds when you upgrade a server's type or Minecraft version.

## Modpack Hub

Click **+ New Server → Install Modpack** on the dashboard to browse and deploy modpacks without manually downloading or extracting server packs.

![Modpack Hub search and provider tabs](./images/03-modpack-browser.webp)

### Supported Providers

- **Modrinth** — Works out of the box with no API key required.
- **Feed The Beast (FTB)** — Works out of the box and displays **Minimum** and **Recommended** RAM badges when provided by FTB.
- **CurseForge** — Requires a free CurseForge API key configured under **Account Menu → Settings → Integrations**. Once saved (encrypted at rest with AES-256-GCM), CurseForge search and deployment unlock automatically.

Use the searchable **Minecraft Version** combobox in the filter bar (populated from the official release catalog, supporting both exact versions like `26.1.2` and series filters like `26.*` or `1.21.*`, with **All versions** reset and offline/custom fallback) to filter modpacks consistently across Modrinth, CurseForge, and FTB. You can sort results by **Popular** (Downloads), **Updated**, **Newest**, or **Relevance**.

> [!NOTE]
> CurseForge allows up to 4 version values per search query. When filtering a broad series (such as `26.*` or `1.21.*`), VoxelPod queries the 4 newest releases in that series on CurseForge and displays a note showing the exact versions used.

### Memory Defaults for Modpacks

Modpacks default to **6 GB (`6144 MB`)** of RAM (gently capped to `<= 80%` of host RAM in `512 MB` steps). When Modrinth or CurseForge does not publish structured RAM requirements, VoxelPod shows a direct `https://` link to the modpack's store page so you can check the author's recommendation.

> [!NOTE]
> Deploying a modpack downloads and initializes files inside the `itzg/minecraft-server` container on first start. Watch the **Console** tab to follow initial modpack installation progress.

## Safe Upgrades

Open any server and click **Edit** (or the settings action on the server detail header) to modify its configuration. Existing servers enforce safe upgrade rules to protect worlds from accidental corruption.

![Edit Server modal with safe upgrade confirmation](./images/04-safe-upgrade-modal.webp)

1. **Target Type & Version** — Only safe forward versions and allowed server-type transitions can be selected.
2. **Pre-Upgrade Safety Backup & Confirmation** — Summarizes world conversion steps and requires explicit confirmation before creating the automatic `pre_upgrade` backup.

### Allowed Type & Version Changes

| Current Server Type | Allowed Target Types | Version Rules |
| --- | --- | --- |
| **Vanilla** | **Vanilla**, **Paper**, **Fabric**, **NeoForge**, **Forge** | Forward upgrades only (no downgrades) |
| **Paper** | **Paper**, **Vanilla** | Forward upgrades only (no downgrades) |
| **Fabric / NeoForge / Forge** | Locked to current loader | Forward upgrades only (no downgrades) |
| **Modpacks** | Locked to modpack | Update modpack version forward |

If a server was created with `Latest`, VoxelPod validates target versions against the server's detected Minecraft version so you cannot accidentally downgrade.

### Automatic `pre_upgrade` Safety Backup

Whenever a server edit changes its **type**, **Minecraft version**, or **modpack version**, VoxelPod requires explicit upgrade confirmation and performs these steps atomically:

1. **Stops the server** cleanly if it is currently running.
2. **Creates a `pre_upgrade` safety backup** (retained separately up to `VOXELPOD_BACKUP_PRE_UPGRADE_RETENTION`, default `3`).
3. **Aborts immediately** if the safety backup fails—leaving your database record and world files untouched.
4. **Converts world layout** automatically when switching **Paper → Vanilla** (moving `world_nether/DIM-1` and `world_the_end/DIM1` back into `world/` losslessly while keeping `plugins/` intact for safety). Switching **Vanilla → Paper** uses Paper's native migration on first start.
5. **Recreates the container** with the updated configuration.

> [!TIP]
> If an upgrade ever behaves unexpectedly, open the server's **Backups** tab and use [One-Click Rollback](./backups-and-schedules.md#one-click-rollback) on the `pre_upgrade` backup to restore both your world files and previous server type/version.

### Recovering from a Failed `pre_upgrade` Backup

If the automatic `pre_upgrade` backup fails (for example due to low disk space), VoxelPod aborts the upgrade cleanly without touching your world or database configuration. When you reopen **Edit Server** for an upgrade, VoxelPod displays the failure reason, available free disk space, and a **Manage Backups** shortcut so you can free up space and retry safely. If you intentionally want to proceed without a safety backup, you can check the explicit risk confirmation (**Skip pre-upgrade safety backup**) and click **Upgrade Without Backup** (logged in the Audit Log).
