"""Per-server archived Minecraft log (*.log.gz) retention and safe cleanup."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Callable
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.server import Server
from app.security.paths import PathSecurityError, resolve_within_root, validate_server_id

logger = logging.getLogger("voxelpod.server_logs")


def prune_server_mc_logs(
    data_dir: Path,
    server_id: str,
    retention_days: int,
    *,
    now: datetime | None = None,
) -> int:
    """Delete archived *.log.gz files in servers/<id>/logs/ older than retention_days.

    Never deletes latest.log, subdirectories, or symlinks. Returns deleted file count.
    """
    if retention_days <= 0:
        return 0

    clean_id = validate_server_id(server_id)
    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    server_dir = resolve_within_root(servers_root, clean_id, allow_symlinks=False)
    logs_candidate = server_dir / "logs"
    if logs_candidate.is_symlink() or not logs_candidate.is_dir():
        return 0

    logs_dir = resolve_within_root(server_dir, "logs", allow_symlinks=False)
    cutoff_ts = (now or datetime.now(UTC)).timestamp() - (retention_days * 86400)
    deleted = 0

    with os.scandir(logs_dir) as entries:
        for entry in entries:
            if entry.is_symlink():
                continue
            try:
                if not entry.is_file(follow_symlinks=False):
                    continue
                if not entry.name.lower().endswith(".log.gz"):
                    continue
                target = resolve_within_root(logs_dir, entry.name, allow_symlinks=False)
                stat_result = entry.stat(follow_symlinks=False)
            except (OSError, PathSecurityError):
                continue

            if stat_result.st_mtime < cutoff_ts:
                try:
                    target.unlink(missing_ok=True)
                    deleted += 1
                except OSError as exc:
                    logger.warning(
                        "Failed to remove expired log '%s' for server '%s': %s",
                        entry.name,
                        clean_id,
                        exc,
                    )

    return deleted


async def prune_all_servers_mc_logs(
    session_factory: async_sessionmaker[AsyncSession],
    data_dir: Path,
    *,
    on_server_pruned: Callable[[str], None] | None = None,
) -> int:
    """Prune expired archived Minecraft logs across all servers with retention > 0."""
    async with session_factory() as db:
        rows = (
            await db.execute(
                select(Server.id, Server.mc_log_retention_days).where(
                    Server.mc_log_retention_days > 0
                )
            )
        ).all()

    total_deleted = 0
    for server_id, retention_days in rows:
        try:
            deleted = await asyncio.to_thread(
                prune_server_mc_logs,
                data_dir,
                str(server_id),
                int(retention_days),
            )
        except (PathSecurityError, OSError) as exc:
            logger.warning("Log retention pruning skipped for '%s': %s", server_id, exc)
            continue

        if deleted > 0:
            total_deleted += deleted
            if on_server_pruned is not None:
                on_server_pruned(str(server_id))

    return total_deleted
