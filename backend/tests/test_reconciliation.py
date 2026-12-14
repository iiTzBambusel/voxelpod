"""Unit tests for startup reconciliation and ADR 0003 crash-recovery."""

from __future__ import annotations

from datetime import UTC, datetime

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.models.backup import Backup
from app.models.server import Server
from app.providers.base import ServerCreateSpec
from app.providers.fake import FakeServerProvider
from app.security.crypto import SecretCipher, load_master_key
from app.security.paths import ensure_data_directories
from app.services.reconciler import reconcile_servers
from app.services.secrets import set_encrypted_secret


async def test_reconciliation_syncs_states_and_recovers_operations(
    tmp_settings: Settings,
) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    run_migrations(tmp_settings.sync_database_url)
    engine = create_db_engine(tmp_settings.database_url)
    session_factory = create_session_factory(engine)
    cipher = SecretCipher(load_master_key(tmp_settings))
    provider = FakeServerProvider()

    # Prepare one running container for backing_up recovery, one deleting container,
    # and one restoring interrupted swap (<id>.old only).
    cid_backup = await provider.create_server(
        ServerCreateSpec(
            server_id="srv_backup01",
            host_port=25565,
            rcon_password="secret-rcon-password-32-characters",
            accept_eula=True,
        )
    )
    await provider.start_server(cid_backup)

    cid_delete = await provider.create_server(
        ServerCreateSpec(
            server_id="srv_delete01",
            host_port=25566,
            rcon_password="secret-rcon-password-32-characters",
            accept_eula=True,
        )
    )

    backup_dir = tmp_settings.data_dir / "backups" / "srv_backup01"
    backup_dir.mkdir(parents=True, exist_ok=True)
    tmp_archive = backup_dir / "2026-12-13.tar.zst.tmp"
    tmp_archive.write_bytes(b"partial")

    servers_root = tmp_settings.data_dir / "servers"
    servers_root.mkdir(parents=True, exist_ok=True)
    staging_dir = servers_root / ".staging-srv_restore1-123"
    staging_dir.mkdir()
    old_dir = servers_root / "srv_restore1.old"
    old_dir.mkdir()
    (old_dir / "level.dat").write_bytes(b"world")

    now = datetime.now(UTC)
    async with session_factory() as db:
        await set_encrypted_secret(
            db,
            cipher,
            "server:srv_backup01:rcon_password",
            "secret-rcon-password-32-characters",
        )
        await set_encrypted_secret(
            db,
            cipher,
            "server:srv_delete01:rcon_password",
            "secret-rcon-password-32-characters",
        )
        db.add_all(
            [
                Server(
                    id="srv_backup01",
                    name="BackupSrv",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25565,
                    container_id=cid_backup,
                    runtime_state="running",
                    active_operation="backing_up",
                    operation_started_at=now,
                    eula_accepted_at=now,
                ),
                Server(
                    id="srv_delete01",
                    name="DeleteSrv",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25566,
                    container_id=cid_delete,
                    runtime_state="stopped",
                    active_operation="deleting",
                    operation_started_at=now,
                    eula_accepted_at=now,
                ),
                Server(
                    id="srv_restore1",
                    name="RestoreSrv",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25567,
                    container_id=None,
                    runtime_state="stopped",
                    active_operation="restoring",
                    operation_started_at=now,
                    eula_accepted_at=now,
                ),
            ]
        )
        await db.commit()

    rcon_commands: list[tuple[str, str]] = []

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        _ = port, password
        rcon_commands.append((host, cmd))
        return "Automatic saving is now enabled"

    try:
        summary = await reconcile_servers(
            session_factory,
            provider,
            cipher,
            tmp_settings,
            rcon_sender=fake_rcon,
        )
        assert summary["recovered"] == 3
        assert summary["reconciled"] == 2

        # RCON save-on was sent and .tar.zst.tmp was cleaned up.
        assert rcon_commands == [("voxelpod-mc-srv_backup01", "save-on")]
        assert not tmp_archive.exists()

        # Interrupted restore rolled back <id>.old -> <id> and removed staging.
        assert not staging_dir.exists()
        assert not old_dir.exists()
        assert (servers_root / "srv_restore1" / "level.dat").read_bytes() == b"world"

        # Interrupted deleting removed container and DB row.
        assert await provider.list_managed_containers() != []
        async with session_factory() as db:
            assert await db.get(Server, "srv_delete01") is None
            b_srv = await db.get(Server, "srv_backup01")
            assert b_srv is not None and b_srv.active_operation == "none"
            r_srv = await db.get(Server, "srv_restore1")
            assert r_srv is not None and r_srv.active_operation == "none"
    finally:
        await engine.dispose()


async def test_reconciliation_skips_cleanly_when_proxy_unreachable(
    tmp_settings: Settings,
) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    run_migrations(tmp_settings.sync_database_url)
    engine = create_db_engine(tmp_settings.database_url)
    session_factory = create_session_factory(engine)
    cipher = SecretCipher(load_master_key(tmp_settings))
    provider = FakeServerProvider(healthy=False)
    try:
        summary = await reconcile_servers(session_factory, provider, cipher, tmp_settings)
        assert summary == {"reconciled": 0, "recovered": 0, "orphaned": 0}
    finally:
        await engine.dispose()


async def test_reconciliation_restarts_interrupted_cold_backup_and_restores_secrets(
    tmp_settings: Settings,
) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    run_migrations(tmp_settings.sync_database_url)
    engine = create_db_engine(tmp_settings.database_url)
    session_factory = create_session_factory(engine)
    cipher = SecretCipher(load_master_key(tmp_settings))
    provider = FakeServerProvider()

    cid_cold = await provider.create_server(
        ServerCreateSpec(
            server_id="srv_cold01",
            host_port=25570,
            rcon_password="cold-rcon-secret-32-characters-12",
            accept_eula=True,
        )
    )
    # Cold backup stopped the container before VoxelPod crashed.
    servers_root = tmp_settings.data_dir / "servers"
    restore_live = servers_root / "srv_rstsec"
    restore_old = servers_root / "srv_rstsec.old"
    restore_live.mkdir(parents=True)
    restore_old.mkdir(parents=True)
    (restore_live / "server.properties").write_text("rcon.password=\n", encoding="utf-8")

    now = datetime.now(UTC)
    async with session_factory() as db:
        await set_encrypted_secret(
            db,
            cipher,
            "server:srv_rstsec:rcon_password",
            "restored-rcon-secret-value",
        )
        db.add_all(
            [
                Server(
                    id="srv_cold01",
                    name="ColdSrv",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25570,
                    container_id=cid_cold,
                    runtime_state="stopped",
                    active_operation="backing_up",
                    operation_started_at=now,
                    eula_accepted_at=now,
                ),
                Server(
                    id="srv_rstsec",
                    name="RstSecSrv",
                    mc_type="VANILLA",
                    mc_version="LATEST",
                    image="itzg/minecraft-server:latest",
                    memory_mb=1024,
                    host_port=25571,
                    container_id=None,
                    runtime_state="stopped",
                    active_operation="restoring",
                    operation_started_at=now,
                    eula_accepted_at=now,
                ),
            ]
        )
        await db.flush()
        db.add(
            Backup(
                id="bkp_cold01",
                server_id="srv_cold01",
                filename="cold.tar.zst",
                trigger="manual",
                mode="cold",
                status="running",
                restart_after=True,
            )
        )
        await db.commit()

    try:
        summary = await reconcile_servers(session_factory, provider, cipher, tmp_settings)
        assert summary["recovered"] == 2
        assert (await provider.get_status(cid_cold)).state == "running"
        assert not restore_old.exists()
        assert (restore_live / ".voxelpod-rcon-secret").read_text(
            encoding="utf-8"
        ) == "restored-rcon-secret-value"
        assert "rcon.password=restored-rcon-secret-value" in (
            restore_live / "server.properties"
        ).read_text(encoding="utf-8")

        async with session_factory() as db:
            bkp = await db.get(Backup, "bkp_cold01")
            assert bkp is not None and bkp.status == "failed"
    finally:
        await engine.dispose()
