"""Cached live RAM, player count, and disk usage metrics for dashboard overview."""

from __future__ import annotations

import asyncio
import logging
import os
import time
from datetime import UTC, datetime
from pathlib import Path

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.server import Server
from app.providers.base import ContainerNotFoundError, ProviderError, ServerProvider
from app.schemas.server import ServerOverviewMetrics, ServerOverviewMetricsResponse
from app.security.crypto import SecretCipher
from app.security.paths import PathSecurityError, resolve_within_root, validate_server_id
from app.services.players import parse_rcon_list_output
from app.services.rcon import RconError, send_rcon_command
from app.services.resources import ServerStatsCache
from app.services.secrets import get_encrypted_secret
from app.services.server_manager import RconSender, rcon_secret_key

logger = logging.getLogger("voxelpod.server_metrics")

_MAX_ONLINE_PLAYER_NAMES = 100


def compute_server_disk_usage_bytes(data_dir: Path, server_id: str) -> int | None:
    """Safely sum byte sizes inside servers/<server_id>/ without following symlinks."""
    clean_id = validate_server_id(server_id)
    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    server_dir = resolve_within_root(servers_root, clean_id, allow_symlinks=False)
    if server_dir.is_symlink() or not server_dir.is_dir():
        return None

    total = 0
    stack: list[Path] = [server_dir]
    while stack:
        current = stack.pop()
        try:
            with os.scandir(current) as entries:
                for entry in entries:
                    if entry.is_symlink():
                        continue
                    try:
                        if entry.is_dir(follow_symlinks=False):
                            stack.append(Path(entry.path))
                        elif entry.is_file(follow_symlinks=False):
                            total += int(entry.stat(follow_symlinks=False).st_size)
                    except OSError:
                        continue
        except OSError:
            continue
    return total


class ServerOverviewMetricsService:
    """Collects and caches per-server RAM, RCON player counts, and directory sizes."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        provider: ServerProvider,
        cipher: SecretCipher,
        settings: Settings,
        stats_cache: ServerStatsCache,
        rcon_sender: RconSender = send_rcon_command,
        players_ttl_seconds: float = 10.0,
        players_error_ttl_seconds: float = 5.0,
        disk_ttl_seconds: float = 300.0,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._cipher = cipher
        self._settings = settings
        self._stats_cache = stats_cache
        self._rcon_sender = rcon_sender
        self._players_ttl_seconds = players_ttl_seconds
        self._players_error_ttl_seconds = players_error_ttl_seconds
        self._disk_ttl_seconds = disk_ttl_seconds
        self._live_sem = asyncio.Semaphore(6)
        self._disk_sem = asyncio.Semaphore(2)
        self._players_cache: dict[str, tuple[float, float, int | None, int | None, list[str]]] = {}
        self._disk_cache: dict[str, tuple[float, int | None]] = {}

    def invalidate_disk_size(self, server_id: str) -> None:
        """Invalidate cached directory size for a single server."""
        self._disk_cache.pop(server_id, None)

    def remove_server(self, server_id: str) -> None:
        """Remove all cached metrics for a deleted server."""
        self._stats_cache.invalidate(server_id)
        self._players_cache.pop(server_id, None)
        self._disk_cache.pop(server_id, None)

    async def _collect_ram(
        self,
        server: Server,
    ) -> tuple[int, int, float]:
        fallback_limit = server.memory_mb * 1024 * 1024
        if server.runtime_state not in ("running", "starting") or not server.container_id:
            return 0, fallback_limit, 0.0

        try:
            async with self._live_sem:
                stats = await self._stats_cache.get_stats(
                    server.id,
                    server.container_id,
                    self._provider,
                )
        except (ContainerNotFoundError, ProviderError):
            return 0, fallback_limit, 0.0

        limit_bytes = stats.memory_limit_bytes if stats.memory_limit_bytes > 0 else fallback_limit
        return stats.memory_usage_bytes, limit_bytes, stats.memory_percent

    async def _collect_players(
        self,
        server: Server,
    ) -> tuple[int | None, int | None, list[str]]:
        if server.runtime_state != "running" or not server.container_id:
            self._players_cache.pop(server.id, None)
            return None, None, []

        now = time.monotonic()
        cached = self._players_cache.get(server.id)
        if cached is not None and (now - cached[0]) < cached[1]:
            return cached[2], cached[3], list(cached[4])

        try:
            async with self._live_sem:
                async with self._session_factory() as db:
                    password = await get_encrypted_secret(
                        db,
                        self._cipher,
                        rcon_secret_key(server.id),
                    )
                if not password:
                    self._players_cache[server.id] = (
                        now,
                        self._players_error_ttl_seconds,
                        None,
                        None,
                        [],
                    )
                    return None, None, []

                endpoint = await self._provider.get_rcon_endpoint(server.container_id)
                raw = await asyncio.wait_for(
                    self._rcon_sender(endpoint.host, endpoint.port, password, "list"),
                    timeout=2.0,
                )
        except (ProviderError, RconError, TimeoutError, OSError):
            self._players_cache[server.id] = (
                time.monotonic(),
                self._players_error_ttl_seconds,
                None,
                None,
                [],
            )
            return None, None, []

        parsed = parse_rcon_list_output(raw)
        if parsed is None:
            self._players_cache[server.id] = (
                time.monotonic(),
                self._players_error_ttl_seconds,
                None,
                None,
                [],
            )
            return None, None, []

        online_count, max_players, entries = parsed
        names = [name for name, _ in entries][:_MAX_ONLINE_PLAYER_NAMES]
        self._players_cache[server.id] = (
            time.monotonic(),
            self._players_ttl_seconds,
            online_count,
            max_players,
            names,
        )
        return online_count, max_players, list(names)

    async def _collect_disk_size(self, server_id: str) -> int | None:
        now = time.monotonic()
        cached = self._disk_cache.get(server_id)
        if cached is not None and (now - cached[0]) < self._disk_ttl_seconds:
            return cached[1]

        async with self._disk_sem:
            now_inner = time.monotonic()
            cached_inner = self._disk_cache.get(server_id)
            if cached_inner is not None and (now_inner - cached_inner[0]) < self._disk_ttl_seconds:
                return cached_inner[1]

            try:
                size_bytes = await asyncio.to_thread(
                    compute_server_disk_usage_bytes,
                    self._settings.data_dir,
                    server_id,
                )
            except (PathSecurityError, OSError) as exc:
                logger.warning("Disk size scan skipped for '%s': %s", server_id, exc)
                size_bytes = None

            self._disk_cache[server_id] = (time.monotonic(), size_bytes)
            return size_bytes

    async def _collect_one(self, server: Server) -> tuple[str, ServerOverviewMetrics]:
        (mem_used, mem_limit, mem_pct), (online, max_p, names), disk_bytes = await asyncio.gather(
            self._collect_ram(server),
            self._collect_players(server),
            self._collect_disk_size(server.id),
        )
        return server.id, ServerOverviewMetrics(
            memory_usage_bytes=mem_used,
            memory_limit_bytes=mem_limit,
            memory_percent=mem_pct,
            configured_memory_mb=server.memory_mb,
            players_online=online,
            players_max=max_p,
            online_players=names,
            disk_usage_bytes=disk_bytes,
        )

    async def get_overview_metrics(
        self,
        server_ids: list[str] | None = None,
    ) -> ServerOverviewMetricsResponse:
        """Return cached live metrics for all or selected managed servers."""
        async with self._session_factory() as db:
            stmt = select(Server)
            if server_ids is not None:
                if not server_ids:
                    return ServerOverviewMetricsResponse(items={}, recorded_at=datetime.now(UTC))
                stmt = stmt.where(Server.id.in_(server_ids))
            servers = list((await db.execute(stmt)).scalars().all())

        results = await asyncio.gather(*(self._collect_one(srv) for srv in servers))
        return ServerOverviewMetricsResponse(
            items=dict(results),
            recorded_at=datetime.now(UTC),
        )
