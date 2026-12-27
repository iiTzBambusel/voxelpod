"""Tests for safe server upgrades, pre_upgrade backups, world conversion, and metadata rollback."""

from __future__ import annotations

import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.backup_metadata import extract_backup_metadata_from_tar_zst
from app.services.modpacks import ModpackHubService
from app.services.server_upgrades import (
    ServerUpgradeValidationError,
    compare_mc_versions,
    validate_base_upgrade,
)


def _setup_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    token = ""
    for record in reversed(caplog.records):
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            token = match.group(1)
            break
    assert token
    resp = client.post(
        "/api/setup",
        headers={"Origin": "http://localhost:8000"},
        json={
            "setup_token": token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def test_version_comparison_and_transition_matrix() -> None:
    assert compare_mc_versions("1.20.4", "1.21.4") == -1
    assert compare_mc_versions("1.21.11", "26.1") == -1
    assert compare_mc_versions("1.21.5-rc1", "1.21.5") == -1
    assert compare_mc_versions("1.21.5-pre2", "1.21.5-rc1") == -1
    assert compare_mc_versions("25w14a", "26w01a") == -1

    # Vanilla -> Paper, Fabric, NeoForge, Forge allowed
    for target in ("PAPER", "FABRIC", "NEOFORGE", "FORGE"):
        plan = validate_base_upgrade(
            current_type="VANILLA",
            current_version="1.20.4",
            current_detected_version="1.20.4",
            target_type=target,
            target_version="1.21.4",
        )
        assert plan.requires_backup is True
        assert plan.target_world_layout is None

    # Paper -> Vanilla allowed with world conversion
    p2v = validate_base_upgrade(
        current_type="PAPER",
        current_version="1.21.4",
        current_detected_version="1.21.4",
        target_type="VANILLA",
        target_version="1.21.4",
    )
    assert p2v.target_world_layout == "vanilla_integrated"

    # Mod loaders cannot switch type
    for loader in ("FABRIC", "NEOFORGE", "FORGE"):
        with pytest.raises(ServerUpgradeValidationError):
            validate_base_upgrade(
                current_type=loader,
                current_version="1.21.1",
                current_detected_version="1.21.1",
                target_type="VANILLA",
                target_version="1.21.4",
            )

    # Downgrade blocked
    with pytest.raises(ServerUpgradeValidationError):
        validate_base_upgrade(
            current_type="VANILLA",
            current_version="1.21.4",
            current_detected_version="1.21.4",
            target_type="VANILLA",
            target_version="1.20.4",
        )

    # LATEST pinning rules
    with pytest.raises(ServerUpgradeValidationError):
        validate_base_upgrade(
            current_type="VANILLA",
            current_version="LATEST",
            current_detected_version=None,
            target_type="VANILLA",
            target_version="1.21.4",
        )
    with pytest.raises(ServerUpgradeValidationError):
        validate_base_upgrade(
            current_type="VANILLA",
            current_version="LATEST",
            current_detected_version="1.21.5",
            target_type="VANILLA",
            target_version="1.21.4",
        )
    pin_ok = validate_base_upgrade(
        current_type="VANILLA",
        current_version="LATEST",
        current_detected_version="1.21.4",
        target_type="VANILLA",
        target_version="1.21.4",
    )
    assert pin_ok.requires_backup is True


async def test_upgrade_creates_pre_upgrade_backup_converts_world_and_rollback_reverts_metadata(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        backup_pre_upgrade_retention=2,
        backup_min_free_bytes=0,
    )
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider)

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        create_resp = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "Survival World",
                "mc_type": "VANILLA",
                "mc_version": "1.20.4",
                "memory_mb": 2048,
                "accept_eula": True,
                "auto_start": False,
            },
        )
        assert create_resp.status_code == 201
        srv = create_resp.json()
        srv_id = srv["id"]
        await app.state.server_manager.wait_for_tasks()

        # Populate Vanilla world with DIM-1 / DIM1
        srv_dir = settings.data_dir / "servers" / srv_id
        (srv_dir / "world" / "DIM-1").mkdir(parents=True, exist_ok=True)
        (srv_dir / "world" / "DIM-1" / "nether.mca").write_bytes(b"nether-data")
        (srv_dir / "world" / "DIM1").mkdir(parents=True, exist_ok=True)
        (srv_dir / "world" / "DIM1" / "end.mca").write_bytes(b"end-data")

        # Upgrade without confirm_upgrade -> 400
        no_confirm = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"mc_type": "PAPER", "mc_version": "1.21.4"},
        )
        assert no_confirm.status_code == 400

        # Downgrade attempt -> 400
        downgrade = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"mc_version": "1.19.4", "confirm_upgrade": True},
        )
        assert downgrade.status_code == 400

        # Confirmed upgrade Vanilla 1.20.4 -> Paper 1.21.4
        ok_upgrade = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"mc_type": "PAPER", "mc_version": "1.21.4", "confirm_upgrade": True},
        )
        assert ok_upgrade.status_code == 200
        await app.state.server_manager.wait_for_tasks()

        upgraded = client.get(f"/api/servers/{srv_id}").json()
        assert upgraded["mc_type"] == "PAPER"
        assert upgraded["mc_version"] == "1.21.4"
        # Vanilla -> Paper leaves DIM-1/DIM1 in place for Paper's native migration on first start.
        assert (srv_dir / "world" / "DIM-1" / "nether.mca").is_file()
        assert (srv_dir / "world" / "DIM1" / "end.mca").is_file()

        # Verify pre_upgrade backup exists with old metadata
        backups = client.get(f"/api/servers/{srv_id}/backups").json()["items"]
        pre_upgrades = [b for b in backups if b["trigger"] == "pre_upgrade"]
        assert len(pre_upgrades) == 1
        bkp = pre_upgrades[0]
        assert bkp["status"] == "completed"
        assert bkp["server_metadata"]["mc_type"] == "VANILLA"
        assert bkp["server_metadata"]["mc_version"] == "1.20.4"

        archive_file = settings.data_dir / "backups" / srv_id / bkp["filename"]
        extracted_meta = extract_backup_metadata_from_tar_zst(archive_file)
        assert extracted_meta is not None
        assert extracted_meta.mc_type == "VANILLA"
        assert extracted_meta.mc_version == "1.20.4"

        # Restore that pre_upgrade backup -> should revert files AND mc_type/mc_version!
        restore_resp = client.post(
            f"/api/servers/{srv_id}/backups/{bkp['id']}/restore",
            headers=headers,
            json={"create_pre_rollback_backup": False, "restart_after_restore": False},
        )
        assert restore_resp.status_code == 202
        await app.state.backup_manager.wait_for_tasks()

        restored = client.get(f"/api/servers/{srv_id}").json()
        assert restored["mc_type"] == "VANILLA"
        assert restored["mc_version"] == "1.20.4"
        assert (srv_dir / "world" / "DIM-1" / "nether.mca").is_file()
        assert not (srv_dir / "world_nether").exists()


async def test_paper_to_vanilla_preserves_plugins_and_pre_upgrade_retention_prunes(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        backup_pre_upgrade_retention=2,
        backup_min_free_bytes=0,
    )
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider)

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        create_resp = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "Paper Server",
                "mc_type": "PAPER",
                "mc_version": "1.21.1",
                "memory_mb": 2048,
                "accept_eula": True,
                "auto_start": False,
            },
        )
        assert create_resp.status_code == 201
        srv_id = create_resp.json()["id"]
        await app.state.server_manager.wait_for_tasks()

        srv_dir = settings.data_dir / "servers" / srv_id
        (srv_dir / "world").mkdir(parents=True, exist_ok=True)
        (srv_dir / "world_nether" / "DIM-1").mkdir(parents=True, exist_ok=True)
        (srv_dir / "world_nether" / "DIM-1" / "nether.mca").write_bytes(b"nether")
        (srv_dir / "plugins").mkdir(parents=True, exist_ok=True)
        (srv_dir / "plugins" / "example.jar").write_bytes(b"plugin")

        # 1. Paper 1.21.1 -> Vanilla 1.21.2 (keeps plugins/)
        r1 = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"mc_type": "VANILLA", "mc_version": "1.21.2", "confirm_upgrade": True},
        )
        assert r1.status_code == 200
        await app.state.server_manager.wait_for_tasks()
        assert (srv_dir / "world" / "DIM-1" / "nether.mca").is_file()
        assert (srv_dir / "plugins" / "example.jar").is_file()

        # 2. Vanilla 1.21.2 -> 1.21.3, then -> 1.21.4 (total 3 pre_upgrade backups -> retention=2)
        for ver in ("1.21.3", "1.21.4"):
            r = client.patch(
                f"/api/servers/{srv_id}",
                headers=headers,
                json={"mc_version": ver, "confirm_upgrade": True},
            )
            assert r.status_code == 200
            await app.state.server_manager.wait_for_tasks()

        backups = client.get(f"/api/servers/{srv_id}/backups").json()["items"]
        pre_upgrades = [b for b in backups if b["trigger"] == "pre_upgrade"]
        assert len(pre_upgrades) == 2


async def test_modpack_downgrade_blocked_and_upgrade_aborts_when_backup_fails(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        backup_min_free_bytes=0,
    )

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/project/abc123":
            return httpx.Response(200, json={"id": "abc123", "slug": "cobble", "title": "Cobble"})
        if request.url.path == "/v2/project/abc123/version":
            return httpx.Response(
                200,
                json=[
                    {"id": "v3", "version_number": "3.0.0", "game_versions": ["1.21.1"]},
                    {"id": "v2", "version_number": "2.0.0", "game_versions": ["1.21.1"]},
                    {"id": "v1", "version_number": "1.0.0", "game_versions": ["1.21.1"]},
                ],
            )
        return httpx.Response(404)

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider, modpack_hub=hub)

    try:
        with TestClient(app, base_url="http://localhost:8000") as client:
            csrf = _setup_client(client, caplog)
            headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

            dep = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "modrinth",
                    "project_id": "abc123",
                    "slug": "cobble",
                    "modpack_name": "Cobble",
                    "version_id": "v2",
                    "version_name": "2.0.0",
                    "mc_version": "1.21.1",
                    "server_name": "Cobble Server",
                    "accept_eula": True,
                    "auto_start": False,
                },
            )
            assert dep.status_code == 201
            srv_id = dep.json()["id"]
            await app.state.server_manager.wait_for_tasks()

            # Downgrade v2 -> v1 blocked
            down = client.patch(
                f"/api/servers/{srv_id}",
                headers=headers,
                json={"modpack_version_id": "v1", "confirm_upgrade": True},
            )
            assert down.status_code == 400

            # Force backup failure -> DB must remain at v2
            srv_dir = settings.data_dir / "servers" / srv_id
            srv_dir.mkdir(parents=True, exist_ok=True)
            (srv_dir / "marker.txt").write_text("hello", encoding="utf-8")

            async def _fail_backup(_sid: str, _note: str) -> None:
                raise RuntimeError("Simulated insufficient disk space")

            app.state.server_manager.set_pre_upgrade_backup_fn(_fail_backup)

            up = client.patch(
                f"/api/servers/{srv_id}",
                headers=headers,
                json={
                    "modpack_version_id": "v3",
                    "modpack_version_name": "3.0.0",
                    "confirm_upgrade": True,
                },
            )
            assert up.status_code == 200
            await app.state.server_manager.wait_for_tasks()

            after_fail = client.get(f"/api/servers/{srv_id}").json()
            assert after_fail["modpack_version_id"] == "v2"
            assert after_fail["pre_upgrade_backup_failed"] is True
            assert "Simulated insufficient disk space" in (after_fail["last_error"] or "")
    finally:
        await hub.aclose()


async def test_skip_pre_upgrade_backup_guard_reset_audit_and_jvm_precedence(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
    )
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider)

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        created = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "SkipGuardSMP",
                "mc_type": "VANILLA",
                "mc_version": "1.20.4",
                "memory_mb": 4096,
                "use_aikar_flags": True,
                "accept_eula": True,
                "auto_start": False,
            },
        )
        assert created.status_code == 201
        srv = created.json()
        srv_id = srv["id"]
        assert srv["jvm_flags_preset"] == "aikar"
        assert srv["use_aikar_flags"] is True
        assert srv["pre_upgrade_backup_failed"] is False
        await app.state.server_manager.wait_for_tasks()

        # Skipping before any failure must be rejected (400)
        premature_skip = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={
                "mc_version": "1.21.4",
                "confirm_upgrade": True,
                "skip_pre_upgrade_backup": True,
            },
        )
        assert premature_skip.status_code == 400

        # Seed server dir and force pre_upgrade backup failure
        srv_dir = settings.data_dir / "servers" / srv_id
        srv_dir.mkdir(parents=True, exist_ok=True)
        (srv_dir / "world.dat").write_text("world-data", encoding="utf-8")

        async def _fail_backup(_sid: str, _note: str) -> None:
            raise RuntimeError("No space left on device")

        app.state.server_manager.set_pre_upgrade_backup_fn(_fail_backup)

        failed_up = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"mc_version": "1.21.4", "confirm_upgrade": True},
        )
        assert failed_up.status_code == 200
        await app.state.server_manager.wait_for_tasks()

        after_fail = client.get(f"/api/servers/{srv_id}").json()
        assert after_fail["mc_version"] == "1.20.4"
        assert after_fail["pre_upgrade_backup_failed"] is True

        # Normal start/stop/rename must NOT clear pre_upgrade_backup_failed
        assert client.post(f"/api/servers/{srv_id}/start", headers=headers).status_code == 200
        assert client.post(f"/api/servers/{srv_id}/stop", headers=headers).status_code == 200
        assert (
            client.patch(
                f"/api/servers/{srv_id}",
                headers=headers,
                json={"name": "SkipGuardSMP-Renamed"},
            ).status_code
            == 200
        )
        still_failed = client.get(f"/api/servers/{srv_id}").json()
        assert still_failed["pre_upgrade_backup_failed"] is True

        # Retry with skip_pre_upgrade_backup=True succeeds and resets flag
        retry_skip = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={
                "mc_version": "1.21.4",
                "confirm_upgrade": True,
                "skip_pre_upgrade_backup": True,
                "jvm_flags_preset": "meowice",
            },
        )
        assert retry_skip.status_code == 200
        await app.state.server_manager.wait_for_tasks()

        upgraded = client.get(f"/api/servers/{srv_id}").json()
        assert upgraded["mc_version"] == "1.21.4"
        assert upgraded["pre_upgrade_backup_failed"] is False
        assert upgraded["jvm_flags_preset"] == "meowice"
        assert upgraded["use_aikar_flags"] is False

        audit_items = client.get(f"/api/audit?server_id={srv_id}").json()["items"]
        assert any(
            item["action"] == "server.updated"
            and item["details"].get("skip_pre_upgrade_backup") is True
            and "skipped pre-upgrade safety backup" in item["summary"]
            for item in audit_items
        )

        # Incompatible image downgrade with active meowice_zgc must be rejected (400)
        assert (
            client.patch(
                f"/api/servers/{srv_id}",
                headers=headers,
                json={"jvm_flags_preset": "meowice_zgc"},
            ).status_code
            == 200
        )
        await app.state.server_manager.wait_for_tasks()

        bad_img = client.patch(
            f"/api/servers/{srv_id}",
            headers=headers,
            json={"image": "itzg/minecraft-server:java17"},
        )
        assert bad_img.status_code == 400

        # OOMKilled reporting via Docker event handler
        from app.providers.base import ContainerEvent
        from app.services.reconciler import handle_container_event

        detail_before_oom = client.get(f"/api/servers/{srv_id}").json()
        cid = detail_before_oom["container_id"]
        assert cid
        provider.set_state(cid, "crashed")
        provider.mark_oom_killed(cid, True)
        await handle_container_event(
            ContainerEvent(action="die", container_id=cid, server_id=srv_id, exit_code=137),
            app.state.session_factory,
            provider,
        )
        oom_detail = client.get(f"/api/servers/{srv_id}").json()
        assert oom_detail["runtime_state"] == "crashed"
        assert oom_detail["last_oom_killed"] is True
        assert "OOMKilled" in (oom_detail["last_error"] or "")

        # Starting again clears last_oom_killed and OOM last_error
        assert client.post(f"/api/servers/{srv_id}/start", headers=headers).status_code == 200
        started_after_oom = client.get(f"/api/servers/{srv_id}").json()
        assert started_after_oom["last_oom_killed"] is False
        assert started_after_oom["last_error"] is None


def test_alembic_0013_upgrade_backfill_and_downgrade(tmp_path) -> None:
    import sqlite3
    from pathlib import Path

    from alembic.config import Config

    from alembic import command

    db_path = tmp_path / "mig_test.db"
    cfg = Config(str(Path(__file__).resolve().parents[1] / "alembic.ini"))
    cfg.set_main_option("script_location", str(Path(__file__).resolve().parents[1] / "alembic"))
    cfg.set_main_option("sqlalchemy.url", f"sqlite:///{db_path}")

    command.upgrade(cfg, "0012_stage_6c_totp_mfa")
    with sqlite3.connect(db_path) as conn:
        conn.execute(
            """
            INSERT INTO servers (
                id, name, mc_type, mc_version, image, memory_mb, use_aikar_flags,
                host_port, runtime_state, active_operation, eula_accepted_at
            ) VALUES (
                'srv_legacy', 'Legacy', 'VANILLA', '1.21.4', 'itzg/minecraft-server:latest',
                4096, 1, 25565, 'stopped', 'none', '2026-01-01T00:00:00Z'
            )
            """
        )
        conn.commit()

    command.upgrade(cfg, "0013_stage_6d_jvm_presets_and_upgrade_retry")
    with sqlite3.connect(db_path) as conn:
        row = conn.execute(
            "SELECT jvm_flags_preset, pre_upgrade_backup_failed, last_oom_killed "
            "FROM servers WHERE id = 'srv_legacy'"
        ).fetchone()
        assert row == ("aikar", 0, 0)

    command.downgrade(cfg, "0012_stage_6c_totp_mfa")
    command.upgrade(cfg, "head")
