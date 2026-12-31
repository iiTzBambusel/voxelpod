# Mods & Datapacks

VoxelPod lets you search, install, enable/disable, update, and remove **Mods** (for `Fabric`, `NeoForge`, and `Forge` servers) and **Datapacks** (for any server world) directly from the server detail view.

![Mods browser and management panel](./images/10-mods-and-datapacks.webp)

## Mods Browser

The **Mods** tab appears on standalone **Fabric**, **NeoForge**, and **Forge** servers (modpack-managed servers, Vanilla, and Paper do not use this tab).

- **Pre-Filtered Search:** Browse **Modrinth** (works immediately) and **CurseForge** (when a CurseForge API key is configured in **Settings → Integrations**), automatically filtered to your server's modloader and Minecraft version.
- **Sorting:** Sort results by **Downloads**, **Recently Updated**, **Newest**, or **Relevance**.
- **Automatic Dependencies:** Required dependencies are resolved before installation (up to depth 3 / 25 mods) and listed for review; already-installed mods are skipped automatically, optional dependencies are shown as clickable hints, and incompatible mods trigger a warning.
- **Managed vs. Unmanaged `.jar` Files:** Mods installed via VoxelPod are tracked in SQLite (`server_mods`) with SHA-256 verification and support **Check for Updates** + 1-click updates. Manually uploaded `.jar` / `.jar.disabled` files in `mods/` appear as **Unmanaged** and can still be enabled, disabled, or deleted.

> [!NOTE]
> Installing, toggling, updating, or removing mods requires the server to be **Stopped** (or **Crashed**) with no active background operation. If a server uses `Latest` and has not started yet, start it once or pin a concrete Minecraft version in **Edit** before browsing mods.

## Datapacks Browser

The **Datapacks** tab is available on **every** server type—including **Vanilla**, **Paper**, **Fabric**, **NeoForge**, **Forge**, and **Modpack** servers.

- **World-Scoped (`<level-name>/datapacks/`):** VoxelPod reads `level-name` from `server.properties` (defaulting to `world`). If the world has not been generated yet, VoxelPod still lets you install datapacks into `<level-name>/datapacks/` beforehand so world-generation datapacks (like Terralith or Tectonic) take effect on first start.
- **Hybrid & Dependency Support:** Modrinth (`loaders=["datapack"]`) and CurseForge (`classId=6945`) searches automatically resolve required datapack dependencies.
- **Archives & Folders:** Managed `.zip` datapacks support **Check for Updates** and reverse-dependency warnings. Manually added `.zip` / `.zip.disabled` archives can be toggled or deleted; unpacked datapack folders containing `pack.mcmeta` are shown as folders and can be deleted cleanly.

## Security & Size Limits

- Downloads are restricted to `https://` allowlisted CDN hosts (`cdn.modrinth.com`, `edge.forgecdn.net`, `mediafilez.forgecdn.net`) with redirect validation, free-disk checks, magic-byte / `pack.mcmeta` inspection, and mandatory upstream hash verification before atomic placement.
- Maximum file sizes default to **256 MiB** for mods (`VOXELPOD_MOD_MAX_FILE_MB`) and **128 MiB** for datapacks (`VOXELPOD_DATAPACK_MAX_FILE_MB`).
