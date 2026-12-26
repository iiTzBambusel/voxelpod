# Backups, Rollback & Schedules

VoxelPod includes a non-blocking `.tar.zst` backup engine, atomic one-click rollbacks, and an integrated task scheduler (`APScheduler`).

![Backup profiles, history rollback, and scheduled tasks](./images/08-backups-and-schedules.webp)

1. **Quick Backup** — Trigger an immediate one-off snapshot with an optional note.
2. **Backup Configurations** — Reusable profiles controlling `Live` vs. `Cold` mode, retention count, and folder exclusions.
3. **Backup History & One-Click Rollback** — Inspect completed snapshots, download archives, or restore world files and server metadata in one step.

## Backup Profiles

Open the **Backups** tab on a server to create and manage backup profiles. Each profile defines:

- **Name** — Descriptive label (for example `Daily World Backup`).
- **Backup Mode:**
  - **Live (`live`)** — Backs up a running server without stopping it by flushing chunks via RCON (`save-off` → `save-all` → snapshot → `save-on`).
  - **Cold (`cold`)** — Broadcasts an RCON countdown warning to online players, stops the server cleanly, creates a completely quiescent snapshot, and restarts the server afterward if it was running.
- **Exclusion Tree** — Interactive directory tree letting you exclude heavy or temporary folders (such as `logs/`, `cache/`, or `dynmap/`) from the archive.
- **Retention** — Maximum number of backups to keep for this profile. Older backups beyond the retention limit are pruned automatically after a successful run.

> [!TIP]
> Automatic safety backups (`pre_rollback` and `pre_upgrade`) use separate retention counters (`VOXELPOD_BACKUP_PRE_ROLLBACK_RETENTION=5` and `VOXELPOD_BACKUP_PRE_UPGRADE_RETENTION=3`) so they never crowd out your regular scheduled backups.

## One-Click Rollback

Every backup created by VoxelPod embeds secret-free server metadata inside `.voxelpod-meta.json` (and stores a copy in SQLite).

In the **Backup History** table:

1. Click **Restore** on any completed backup.
2. The **Restore Backup** modal compares the backup's metadata against the server's current configuration and previews any type, version, Java runtime, or modpack version differences.
3. Confirm to start the atomic rollback:
   - Stops the server if running.
   - Creates an automatic `pre_rollback` safety backup of the current state.
   - Restores the backup archive in a staging directory (preserving original file modification timestamps) and swaps it atomically.
   - Automatically reverts server type, Minecraft version, Java image, and modpack version to match the backup and recreates the container if needed.

## Schedules

Open the **Schedules** tab to automate recurring server tasks without external cron jobs.

### Supported Actions & Triggers

- **Actions:** `Start`, `Stop`, `Restart`, `Backup` (linked to a backup profile), or `RCON Command`.
- **Triggers:**
  - **Interval** — Run every *N* minutes or hours.
  - **Daily / Weekly Time** — Run at a specific clock time (using the time picker) on selected days.
  - **Cron Expression** — Standard 5-field cron expression for custom schedules.
- **Controls:** Enable/disable individual schedules, edit them, or trigger **Run Now** to test a schedule immediately.
