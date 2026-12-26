# Importing Servers & Worlds

Click **+ New Server → Import Server / World** on the dashboard to migrate an existing Minecraft world or full server archive into VoxelPod.

![Import Server or World archive dialog](./images/05-server-import.webp)

## Supported Archive Formats

VoxelPod accepts the following archive formats:

- `.zip` (including ZIP64 archives)
- `.tar.gz` / `.tgz`
- `.tar.zst`

All uploaded archives are extracted in an isolated staging area with strict security guards against path traversal (Zip-Slip), symlinks, and decompression bombs.

## Automatic Detection

After uploading an archive, VoxelPod inspects its contents read-only and pre-fills **non-binding suggestions** (every field remains editable before import):

1. **`.voxelpod-meta.json`** — If the archive is a VoxelPod backup, VoxelPod reads the exact server type, Minecraft version, Java runtime, and modpack metadata.
2. **Modpack Manifests** — Recognizes Modrinth, CurseForge, and FTB manifests where present.
3. **`level.dat` (NBT) & Loader Heuristics** — Reads the world's `level.dat` with a hardened read-only NBT parser to detect the Minecraft version and inspects server files (`mods/`, `plugins/`, server JARs) to suggest the matching loader.

## Paper ↔ Vanilla World Conversion

Minecraft **Paper / Spigot** stores Nether (`DIM-1`) and End (`DIM1`) dimensions in separate `world_nether` and `world_the_end` folders, whereas **Vanilla / Fabric / Forge / NeoForge** store them inside `world/DIM-1` and `world/DIM1`.

During import, VoxelPod automatically detects the source layout and converts dimensions losslessly to match your chosen target server type.

## Hardened `server.properties` Import

If your archive includes a `server.properties` file, VoxelPod preserves your gameplay settings while automatically sanitizing or overriding managed infrastructure keys:

- `server-port` is reassigned to VoxelPod's allocated port.
- `rcon.port`, `rcon.password`, `enable-rcon`, and `server-ip` are managed securely by VoxelPod and never exposed externally.

## Import Limits

Default limits are generous for large worlds and modpacks, and can be adjusted via environment variables:

- **Upload limit:** `VOXELPOD_IMPORT_MAX_UPLOAD_MB` (default `16384` MiB = `16 GiB`; `0` = unlimited)
- **Extraction limit:** `VOXELPOD_IMPORT_MAX_EXTRACT_MB` (default `32768` MiB = `32 GiB`; `0` = unlimited)
- **Staging cleanup TTL:** `VOXELPOD_IMPORT_STAGING_TTL_MINUTES` (default `120` minutes)
