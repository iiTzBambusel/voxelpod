"""Tests for SQLite WAL mode, mandatory pragmas, and Alembic migrations."""

from __future__ import annotations

from pathlib import Path

from alembic.config import Config
from sqlalchemy import text

from alembic import command
from app.config import Settings
from app.db.session import check_db_health, create_db_engine
from app.security.paths import ensure_data_directories

BACKEND_DIR = Path(__file__).resolve().parents[1]


async def test_sqlite_pragmas_enabled(tmp_settings: Settings) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    engine = create_db_engine(tmp_settings.database_url)
    try:
        health = await check_db_health(engine)
        assert health.ok is True
        assert health.journal_mode == "wal"
        assert health.foreign_keys is True
        assert health.busy_timeout_ms == 5000

        async with engine.connect() as conn:
            sync_mode = int((await conn.execute(text("PRAGMA synchronous"))).scalar_one())
            # SQLite NORMAL synchronous mode corresponds to 1.
            assert sync_mode == 1
    finally:
        await engine.dispose()


async def test_alembic_upgrade_head_creates_app_meta(tmp_settings: Settings) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    alembic_cfg = Config((BACKEND_DIR / "alembic.ini").as_posix())
    alembic_cfg.set_main_option("sqlalchemy.url", tmp_settings.sync_database_url)

    command.upgrade(alembic_cfg, "head")

    engine = create_db_engine(tmp_settings.database_url)
    try:
        async with engine.connect() as conn:
            result = await conn.execute(
                text("SELECT name FROM sqlite_master WHERE type='table' AND name='app_meta'")
            )
            assert result.scalar_one_or_none() == "app_meta"
    finally:
        await engine.dispose()
