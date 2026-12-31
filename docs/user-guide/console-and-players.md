# Live Console & Players

Click any server on the dashboard to open its detail view. The **Console** and **Players** tabs give you real-time visibility and moderation controls.

![Live console stream and graphical player management](./images/06-console-and-players.webp)

## Console Tab

The **Console** tab streams live container logs over an authenticated WebSocket connection:

- **Color Rendering** — Translates both ANSI terminal escape sequences and Minecraft `§` color codes on a permanently dark terminal background.
- **RCON Command Input** — Type Minecraft server commands (without a leading `/` or with `/`, e.g., `say Hello`, `time set day`, `gamerule keepInventory true`) and press **Enter** or click **Send**. Commands are executed via VoxelPod's internal RCON connection on the private Docker network.
- **Operation Lock** — While a server is running a `Backup`, `Restoring`, or `Upgrading` operation, destructive lifecycle actions are locked to protect world integrity.

> [!NOTE]
> Above the tabs, the **Resource Stats Bar** shows live CPU %, RAM usage (in MB and % of configured limit), and active JVM performance preset status.

## Players Tab

The **Players** tab provides graphical player management without memorizing console syntax.

### Online & Recently Seen Players

- **Online Players** — Displays currently connected players with their Mojang skin avatar, username, and session status.
- **Recently Seen Players** — Reads `usercache.json` and `world/playerdata/<uuid>.dat` timestamps to show past players, their **Last Seen** time, and recorded **Playtime**.
- **Privacy & SSRF Protection** — Player avatars are fetched and cached server-side through an SSRF-hardened Mojang profile service; your browser never leaks requests to third-party skin servers when viewing cached avatars.

### Moderation Actions

Depending on whether the server is **Running** or **Stopped**, VoxelPod automatically uses the right mechanism:

| Action | Running Server | Stopped Server |
| --- | --- | --- |
| **Kick** | RCON `kick <player> [reason]` | *(Only available while running)* |
| **Ban / Unban** | RCON `ban` / `pardon` | Updates `banned-players.json` directly |
| **Op / Deop** | RCON `op` / `deop` | Updates `ops.json` directly |
| **Whitelist Add / Remove** | RCON `whitelist add` / `remove` | Updates `whitelist.json` directly |

> [!TIP]
> In offline/stopped mode, VoxelPod respects the server's configured `online-mode` setting and falls back across v4 (online) and v3 (offline) UUIDs so moderation lists stay consistent.

## Crash Diagnostics

When a server container exits unexpectedly, VoxelPod automatically captures the container exit code, `OOMKilled` flag, and a redacted snapshot of the last container log lines (`VOXELPOD_CRASH_LOG_MAX_LINES`, default `200`, up to `VOXELPOD_CRASH_LOG_MAX_KB` `128 KiB`).

![Crash diagnostics modal with detected cause and redacted container log snapshot](./images/11-crash-diagnostics.webp)

- **Persistent Across Restarts:** Crash reports and log snapshots are stored outside the server container (`crashes/<server_id>/`) so you can still inspect why a server crashed even after restarting or recreating the container.
- **Automatic Cause Detection:** VoxelPod classifies common failures—including container `OOMKilled`, Java heap `OutOfMemoryError`, Java version mismatches, missing EULA, port conflicts, world/session lock errors, mod/plugin errors, and startup/download failures—and records them in the **Audit Log** (`server.crashed`) and `server_crashed` Discord webhooks.
- **Inspecting & Cleaning Up:** Click **View Crash Diagnostics** on the crash banner or **Crash Reports** in the **Console** header to review recommended actions, copy or download the `.log` snapshot, or delete old reports (automatically rotated to `VOXELPOD_CRASH_HISTORY_MAX_PER_SERVER`, default `10`).
