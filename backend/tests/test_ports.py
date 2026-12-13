"""Unit tests for host port allocation and SQLite/Docker collision detection."""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.models.server import Server
from app.providers.fake import FakeServerProvider
from app.security.paths import ensure_data_directories
from app.services.ports import PortConflictError, allocate_port, find_next_available_port


def test_port_range_validation_and_next_available() -> None:
    assert find_next_available_port({25565, 25566}, 25565, 25570) == 25567
    assert find_next_available_port({25565, 25566}, 25565, 25566) is None

    with pytest.raises(ValueError):
        Settings(port_range="80-25565")
    with pytest.raises(ValueError):
        Settings(port_range="25570-25565")


async def test_allocate_port_respects_sqlite_and_docker_ports(tmp_settings: Settings) -> None:
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        port_range="25565-25567",
    )
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    provider = FakeServerProvider()
    provider.external_ports.add(25566)

    try:
        async with session_factory() as db:
            db.add(
                Server(
                    id="srv_existing01",
                    name="Existing",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25565,
                    eula_accepted_at=datetime.now(UTC),
                )
            )
            await db.commit()

            # 25565 is in SQLite, 25566 is in Docker -> auto selects 25567.
            auto_port = await allocate_port(db, provider, settings, None)
            assert auto_port == 25567

            # Manual collision against SQLite or Docker raises PortConflictError.
            with pytest.raises(PortConflictError, match="25565"):
                await allocate_port(db, provider, settings, 25565)
            with pytest.raises(PortConflictError, match="25566"):
                await allocate_port(db, provider, settings, 25566)

            # Excluding self allows keeping own port during update.
            same_port = await allocate_port(
                db,
                provider,
                settings,
                25565,
                exclude_server_id="srv_existing01",
            )
            assert same_port == 25565

            # Exhausted range raises PortConflictError.
            provider.external_ports.add(25567)
            with pytest.raises(PortConflictError, match="No free ports"):
                await allocate_port(db, provider, settings, None)
    finally:
        await engine.dispose()
