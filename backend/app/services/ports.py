"""Host port allocation and collision detection across SQLite and Docker."""

from __future__ import annotations

import logging

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models.server import Server
from app.providers.base import ProviderError, ServerProvider

logger = logging.getLogger("voxelpod.ports")


class PortConflictError(RuntimeError):
    """Raised when a requested port is occupied or the port range is exhausted."""


async def get_occupied_ports(
    db: AsyncSession,
    provider: ServerProvider,
    *,
    exclude_server_id: str | None = None,
) -> set[int]:
    """Return all host ports currently reserved in SQLite or bound in Docker."""
    stmt = select(Server.host_port)
    if exclude_server_id is not None:
        stmt = stmt.where(Server.id != exclude_server_id)
    db_ports = set((await db.execute(stmt)).scalars().all())

    docker_ports: set[int] = set()
    try:
        docker_ports = await provider.list_used_docker_ports()
    except ProviderError as exc:
        logger.warning("Could not query Docker ports during port check: %s", exc)

    return db_ports | docker_ports


def find_next_available_port(occupied: set[int], start: int, end: int) -> int | None:
    """Return the lowest unallocated port within [start, end], or None if full."""
    for candidate in range(start, end + 1):
        if candidate not in occupied:
            return candidate
    return None


async def allocate_port(
    db: AsyncSession,
    provider: ServerProvider,
    settings: Settings,
    requested_port: int | None,
    *,
    exclude_server_id: str | None = None,
) -> int:
    """Validate a requested port or automatically allocate a free port from range."""
    occupied = await get_occupied_ports(db, provider, exclude_server_id=exclude_server_id)

    if requested_port is not None:
        if not (1024 <= requested_port <= 65535):
            raise PortConflictError("Host port must be between 1024 and 65535.")
        if requested_port in occupied:
            raise PortConflictError(f"Host port {requested_port} is already in use.")
        return requested_port

    start, end = settings.port_range_bounds
    candidate = find_next_available_port(occupied, start, end)
    if candidate is None:
        raise PortConflictError(f"No free ports remaining in configured range {start}-{end}.")
    return candidate
