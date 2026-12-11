"""Async SQLite engine setup with mandatory WAL and integrity pragmas."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

from sqlalchemy import event, text
from sqlalchemy.ext.asyncio import AsyncEngine, create_async_engine


@dataclass(frozen=True, slots=True)
class DatabaseHealth:
    """Snapshot of SQLite connectivity and pragma state."""

    ok: bool
    journal_mode: str
    foreign_keys: bool
    busy_timeout_ms: int


def _apply_sqlite_pragmas(dbapi_connection: Any, _connection_record: Any) -> None:
    """Apply mandatory SQLite pragmas on every new DBAPI connection."""
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA journal_mode = WAL;")
        cursor.execute("PRAGMA foreign_keys = ON;")
        cursor.execute("PRAGMA busy_timeout = 5000;")
        cursor.execute("PRAGMA synchronous = NORMAL;")
    finally:
        cursor.close()


def create_db_engine(database_url: str) -> AsyncEngine:
    """Create an async SQLAlchemy engine configured for SQLite WAL mode."""
    engine = create_async_engine(database_url, echo=False)
    event.listen(engine.sync_engine, "connect", _apply_sqlite_pragmas)
    return engine


async def check_db_health(engine: AsyncEngine) -> DatabaseHealth:
    """Verify database connectivity and active SQLite pragmas."""
    async with engine.connect() as conn:
        await conn.execute(text("SELECT 1"))
        journal_mode = str((await conn.execute(text("PRAGMA journal_mode"))).scalar_one())
        foreign_keys = bool((await conn.execute(text("PRAGMA foreign_keys"))).scalar_one())
        busy_timeout = int((await conn.execute(text("PRAGMA busy_timeout"))).scalar_one())

    return DatabaseHealth(
        ok=True,
        journal_mode=journal_mode.lower(),
        foreign_keys=foreign_keys,
        busy_timeout_ms=busy_timeout,
    )
