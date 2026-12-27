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
