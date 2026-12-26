# File Explorer & Config Editor

The **Files** and **Config** tabs let you manage server files, mods, plugins, and `server.properties` directly in the browser.

![File Explorer and server.properties Config Editor](./images/07-files-and-config.webp)

## File Explorer

Open the **Files** tab to browse the server's data directory.

### Read-Only Protection While Running

> [!WARNING]
> To prevent world corruption and file-locking conflicts, file uploads, edits, renames, and deletions are **locked while the server is running**. You can still browse directories and download files at any time. Stop the server first to make changes.

### Browsing, Uploading & Downloading

- **Directory Navigation** — Click folders or use the breadcrumb bar to move through `world/`, `mods/`, `plugins/`, `config/`, and `logs/`.
- **Drag-and-Drop Uploads** — Drop individual files or entire folders onto the file list—or directly onto a target folder row to upload into that subfolder.
- **Folder Merge & Conflict Resolution** — When uploading a file or folder that already exists, VoxelPod prompts you to overwrite, skip, or merge cleanly.
- **Multi-Select Bulk Actions** — Select multiple files and folders using the checkboxes to **Download as ZIP** (streamed with ZIP64 support) or **Delete** in bulk.
- **Inline Text Editor** — Click supported text/config files (`.yml`, `.yaml`, `.toml`, `.json`, `.properties`, `.txt`, `.cfg`, `.conf`, `.log`) to view or edit them in a full-width inline editor.

### Security & Size Limits

All file paths are validated against strict path-traversal and symlink guards (`Path.resolve().is_relative_to(...)`). You can tune limits via:

- `VOXELPOD_FILE_MAX_UPLOAD_MB` (default `1024` MiB per file)
- `VOXELPOD_FILE_MAX_ZIP_DOWNLOAD_MB` (default `0` = unlimited)
- `VOXELPOD_FILE_ZIP_MAX_CONCURRENCY` (default `2` concurrent ZIP streams)

## Config Editor

Open the **Config** tab to edit `server.properties` safely.

### Categorized Form & Raw Mode

- **Categorized Fields** — Common settings are grouped cleanly (Gameplay, World, Network, Performance) with appropriate toggles, number inputs, and dropdowns.
- **Raw View** — Inspect or edit any additional `server.properties` key-value pairs not covered by the categorized form.
- **Restart Hint** — Changes to `server.properties` take effect after restarting the server.

### Protected Managed Keys

VoxelPod automatically locks infrastructure and security keys so they cannot break container networking or leak credentials:

- `server-port`, `server-ip`, `query.port`
- `enable-rcon`, `rcon.port`, `rcon.password`
