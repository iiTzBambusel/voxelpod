"""API and service tests for BackupConfig, live/cold backups, rollback, and ServerSchedule."""

from __future__ import annotations

import logging
import os
import re
import time

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services import backup_archive
from app.services.backups import COLD_BACKUP_COUNTDOWN_STEPS


def _bootstrap_client(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> str:
    setup_token = ""
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            setup_token = match.group(1)
            break
    assert setup_token

    resp = client.post(
        "/api/setup",
        headers={"Origin": "http://localhost:8000"},
        json={
            "setup_token": setup_token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def _create_running_server(
    client: TestClient,
    headers: dict[str, str],
    settings: Settings,
    name: str = "Survival",
) -> str:
    resp = client.post(
        "/api/servers",
        headers=headers,
        json={
            "name": name,
            "mc_type": "VANILLA",
            "mc_version": "1.21.4",
            "memory_mb": 2048,
            "accept_eula": True,
            "auto_start": True,
        },
    )
    assert resp.status_code == 201
    server_id = str(resp.json()["id"])

    for _ in range(50):
        detail = client.get(f"/api/servers/{server_id}").json()
        if detail["active_operation"] == "none":
            break
        time.sleep(0.02)

    srv_dir = settings.data_dir / "servers" / server_id
    (srv_dir / "world").mkdir(parents=True, exist_ok=True)
    (srv_dir / "world" / "level.dat").write_bytes(b"v1-world")
    (srv_dir / "server.properties").write_text(
        "motd=VoxelPod\nrcon.password=initial-rcon-secret\n",
        encoding="utf-8",
    )
    (srv_dir / ".voxelpod-rcon-secret").write_text("initial-rcon-secret", encoding="utf-8")
    return server_id


def _wait_for_server_idle(client: TestClient, server_id: str) -> dict[str, object]:
    for _ in range(100):
        data = client.get(f"/api/servers/{server_id}").json()
        if data["active_operation"] == "none":
            return dict(data)
        time.sleep(0.02)
    raise AssertionError("Server did not return to active_operation=none in time.")


async def test_live_backup_with_save_all_fallback_and_guaranteed_save_on(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        enable_backup_scheduler=False,
        backup_rcon_flush_delay_seconds=0.0,
    )
    provider = FakeServerProvider()
    rcon_log: list[str] = []

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        _ = host, port, password
        rcon_log.append(cmd)
        if cmd == "save-all flush":
            return "Unknown command: save-all flush"
        return "OK"

    app = create_app(settings=settings, provider=provider, rcon_sender=fake_rcon)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        server_id = _create_running_server(client, headers, settings)

        # Invalid exclude_paths must be rejected.
        bad_cfg = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={"name": "Bad", "mode": "live", "exclude_paths": ["../escape"]},
        )
        assert bad_cfg.status_code == 422

        cfg_resp = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={
                "name": "Hourly Live",
                "mode": "live",
                "max_backups": 2,
                "exclude_paths": ["logs"],
                "before_commands": ["say Starting backup"],
                "after_commands": ["say Finished backup"],
            },
        )
        assert cfg_resp.status_code == 201
        config_id = cfg_resp.json()["id"]

        bkp_resp = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"config_id": config_id, "note": "Live test"},
        )
        assert bkp_resp.status_code == 202
        _wait_for_server_idle(client, server_id)

        assert rcon_log == [
            "say Starting backup",
            "save-off",
            "save-all flush",
            "save-all",
            "save-on",
            "say Finished backup",
        ]

        # Even if archive creation fails, save-on must still be sent in finally.
        rcon_log.clear()

        def fail_archive(*args: object, **kwargs: object) -> object:
            _ = args, kwargs
            raise RuntimeError("Simulated disk write failure")

        monkeypatch.setattr("app.services.backups.create_tar_zst_archive", fail_archive)
        fail_resp = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"config_id": config_id},
        )
        assert fail_resp.status_code == 202
        _wait_for_server_idle(client, server_id)
        assert "save-on" in rcon_log
        assert "say Finished backup" not in rcon_log


async def test_cold_backup_countdown_say_fallback_and_restart(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        enable_backup_scheduler=False,
        backup_countdown_tick_seconds=0.0,
        backup_rcon_ready_poll_seconds=0.01,
    )
    provider = FakeServerProvider()
    rcon_log: list[str] = []

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        _ = host, port, password
        rcon_log.append(cmd)
        if cmd.startswith("tellraw ") and "5 minutes" in cmd:
            return "Unknown command: tellraw"
        return "OK"

    app = create_app(settings=settings, provider=provider, rcon_sender=fake_rcon)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        server_id = _create_running_server(client, headers, settings)

        cfg_resp = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={
                "name": "Nightly Cold",
                "mode": "cold",
                "max_backups": 5,
                "before_commands": ["save-all"],
                "after_commands": ["say Back online"],
            },
        )
        assert cfg_resp.status_code == 201
        config_id = cfg_resp.json()["id"]

        bkp_resp = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"config_id": config_id, "skip_countdown": False},
        )
        assert bkp_resp.status_code == 202
        detail = _wait_for_server_idle(client, server_id)
        assert detail["runtime_state"] == "running"

        # All 10 countdown steps + 0s stopping warning + say fallback for 5 minutes.
        tellraw_cmds = [c for c in rcon_log if c.startswith("tellraw @a ")]
        assert len(tellraw_cmds) == len(COLD_BACKUP_COUNTDOWN_STEPS) + 1
        assert any("say [VoxelPod] Server stopping for backup in 5 minutes." == c for c in rcon_log)
        assert '"color": "red"' in tellraw_cmds[-1]
        assert "Server is stopping for backup now." in tellraw_cmds[-1]
        assert "save-all" in rcon_log
        assert "stop" in rcon_log
        assert rcon_log[-1] == "say Back online"

        # skip_countdown=True skips all tellraw warnings.
        rcon_log.clear()
        skip_resp = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"config_id": config_id, "skip_countdown": True},
        )
        assert skip_resp.status_code == 202
        _wait_for_server_idle(client, server_id)
        assert not any(c.startswith("tellraw ") for c in rcon_log)


async def test_retention_download_restore_and_event_loop_responsiveness(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        enable_backup_scheduler=False,
        backup_rcon_flush_delay_seconds=0.0,
    )
    provider = FakeServerProvider()

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        _ = host, port, password, cmd
        return "OK"

    app = create_app(settings=settings, provider=provider, rcon_sender=fake_rcon)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        server_id = _create_running_server(client, headers, settings)

        # 1. Manual one-off backup without config (must survive config retention).
        one_off = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"note": "Milestone"},
        )
        assert one_off.status_code == 202
        one_off_id = one_off.json()["id"]
        _wait_for_server_idle(client, server_id)

        # 2. Config with max_backups=1: running twice retains only the latest config backup.
        cfg = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={"name": "KeepOne", "mode": "live", "max_backups": 1},
        ).json()
        for _ in range(2):
            res = client.post(
                f"/api/servers/{server_id}/backups",
                headers=headers,
                json={"config_id": cfg["id"]},
            )
            assert res.status_code == 202
            _wait_for_server_idle(client, server_id)

        listed = client.get(f"/api/servers/{server_id}/backups").json()
        assert listed["free_disk_bytes"] > 0
        ids = {item["id"] for item in listed["items"]}
        assert one_off_id in ids
        assert len([item for item in listed["items"] if item["config_id"] == cfg["id"]]) == 1

        # 3. Download one-off backup.
        dl = client.get(f"/api/servers/{server_id}/backups/{one_off_id}/download")
        assert dl.status_code == 200
        assert "attachment" in dl.headers.get("content-disposition", "")
        assert dl.headers.get("cache-control") == "no-store"
        assert len(dl.content) > 0

        # 4. Mutate world, then restore one-off backup (with pre-rollback backup + restart).
        srv_dir = settings.data_dir / "servers" / server_id
        (srv_dir / "world" / "level.dat").write_bytes(b"v2-corrupted")

        rst = client.post(
            f"/api/servers/{server_id}/backups/{one_off_id}/restore",
            headers=headers,
            json={"create_pre_rollback_backup": True, "restart_after_restore": True},
        )
        assert rst.status_code == 202
        detail = _wait_for_server_idle(client, server_id)
        assert detail["runtime_state"] == "running"
        assert (srv_dir / "world" / "level.dat").read_bytes() == b"v1-world"
        assert (srv_dir / ".voxelpod-rcon-secret").exists()
        props_text = (srv_dir / "server.properties").read_text(encoding="utf-8")
        assert "rcon.password=" in props_text
        assert "rcon.password=\n" not in props_text

        after_restore = client.get(f"/api/servers/{server_id}/backups").json()["items"]
        assert any(item["trigger"] == "pre_rollback" for item in after_restore)

        # 5. Event-loop responsiveness during blocking archive compression.
        orig_create = backup_archive.create_tar_zst_archive

        def slow_create(*args: object, **kwargs: object) -> object:
            time.sleep(0.25)
            return orig_create(*args, **kwargs)  # type: ignore[arg-type]

        monkeypatch.setattr("app.services.backups.create_tar_zst_archive", slow_create)
        slow_resp = client.post(
            f"/api/servers/{server_id}/backups",
            headers=headers,
            json={"note": "Slow check"},
        )
        assert slow_resp.status_code == 202
        t0 = time.monotonic()
        health = client.get("/api/health")
        elapsed = time.monotonic() - t0
        assert health.status_code == 200
        assert elapsed < 0.2
        _wait_for_server_idle(client, server_id)

        # 6. Delete a backup.
        del_resp = client.delete(
            f"/api/servers/{server_id}/backups/{one_off_id}",
            headers=headers,
        )
        assert del_resp.status_code == 204


async def test_server_schedules_crud_and_all_five_actions(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        enable_backup_scheduler=True,
        backup_rcon_flush_delay_seconds=0.0,
    )
    provider = FakeServerProvider()
    rcon_log: list[str] = []

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        _ = host, port, password
        rcon_log.append(cmd)
        return "OK"

    app = create_app(settings=settings, provider=provider, rcon_sender=fake_rcon)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        server_id = _create_running_server(client, headers, settings)

        cfg = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={"name": "Sched Profile", "mode": "live", "max_backups": 5},
        ).json()

        # Create schedules for all 5 actions.
        s_cmd = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Announce",
                "action": "custom_command",
                "custom_command": "say Hello players",
                "schedule_type": "interval",
                "interval_value": 15,
                "interval_unit": "minutes",
                "enabled": True,
                "delete_after_execution": True,
            },
        )
        assert s_cmd.status_code == 201
        cmd_sch_id = s_cmd.json()["id"]
        assert s_cmd.json()["next_run_at"] is not None

        s_bkp = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Daily Backup",
                "action": "backup_server",
                "backup_config_id": cfg["id"],
                "schedule_type": "daily",
                "time_of_day": "04:00",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert s_bkp.status_code == 201
        bkp_sch_id = s_bkp.json()["id"]

        s_restart = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Weekly Restart",
                "action": "restart_server",
                "schedule_type": "weekly",
                "day_of_week": 6,
                "time_of_day": "05:00",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert s_restart.status_code == 201

        s_stop = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Night Shutdown",
                "action": "shutdown_server",
                "schedule_type": "daily",
                "time_of_day": "23:00",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert s_stop.status_code == 201

        s_start = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Morning Start",
                "action": "start_server",
                "schedule_type": "daily",
                "time_of_day": "08:00",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert s_start.status_code == 201

        schedule_manager = app.state.schedule_manager

        # Execute via TestClient portal: custom_command, backup, restart, stop, start.
        client.portal.call(schedule_manager.execute_schedule, cmd_sch_id)
        assert "say Hello players" in rcon_log
        remaining_ids = {s["id"] for s in client.get(f"/api/servers/{server_id}/schedules").json()}
        assert cmd_sch_id not in remaining_ids

        client.portal.call(schedule_manager.execute_schedule, bkp_sch_id)
        backups = client.get(f"/api/servers/{server_id}/backups").json()["items"]
        assert any(b["trigger"] == "scheduled" and b["status"] == "completed" for b in backups)

        client.portal.call(schedule_manager.execute_schedule, s_restart.json()["id"])
        assert client.get(f"/api/servers/{server_id}").json()["runtime_state"] == "running"

        client.portal.call(schedule_manager.execute_schedule, s_stop.json()["id"])
        assert client.get(f"/api/servers/{server_id}").json()["runtime_state"] == "stopped"

        client.portal.call(schedule_manager.execute_schedule, s_start.json()["id"])
        assert client.get(f"/api/servers/{server_id}").json()["runtime_state"] == "running"

        # Deleting BackupConfig disables linked backup_server schedule.
        del_cfg = client.delete(
            f"/api/servers/{server_id}/backup-configs/{cfg['id']}",
            headers=headers,
        )
        assert del_cfg.status_code == 204
        schedules_after = client.get(f"/api/servers/{server_id}/schedules").json()
        linked = next(s for s in schedules_after if s["id"] == bkp_sch_id)
        assert linked["enabled"] is False
        assert linked["backup_config_id"] is None
        assert linked["next_run_at"] is None


async def test_server_file_tree_and_extended_schedule_frequencies(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        enable_backup_scheduler=True,
    )
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        server_id = _create_running_server(client, headers, settings)

        srv_dir = settings.data_dir / "servers" / server_id
        (srv_dir / "logs").mkdir(exist_ok=True)
        (srv_dir / "logs" / "latest.log").write_text("hi\n", encoding="utf-8")
        (srv_dir / "world" / "session.lock").write_bytes(b"lock")
        outside = settings.data_dir / "outside.txt"
        outside.write_text("nope", encoding="utf-8")
        os.symlink(outside, srv_dir / "escape.txt")

        tree_resp = client.get(f"/api/servers/{server_id}/files/tree?depth=2")
        assert tree_resp.status_code == 200
        tree = tree_resp.json()
        assert tree["exists"] is True
        names = {node["name"] for node in tree["entries"]}
        assert {"logs", "world", "server.properties"} <= names
        assert ".voxelpod-rcon-secret" not in names
        assert "escape.txt" not in names

        world_node = next(n for n in tree["entries"] if n["name"] == "world")
        child_names = {c["name"] for c in world_node["children"]}
        assert "level.dat" in child_names
        assert "session.lock" not in child_names

        sub_resp = client.get(f"/api/servers/{server_id}/files/tree?path=logs&depth=1")
        assert sub_resp.status_code == 200
        assert [e["name"] for e in sub_resp.json()["entries"]] == ["latest.log"]

        bad_tree = client.get(f"/api/servers/{server_id}/files/tree?path=../app")
        assert bad_tree.status_code == 400

        # Every X Days schedule
        every_days = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Every 3 Days Restart",
                "action": "restart_server",
                "schedule_type": "every_x_days",
                "interval_value": 3,
                "time_of_day": "04:30",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert every_days.status_code == 201
        assert every_days.json()["interval_value"] == 3
        assert every_days.json()["time_of_day"] == "04:30"
        assert every_days.json()["next_run_at"] is not None

        # Multi-day Weekly schedule
        empty_weekly = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Invalid Weekly",
                "action": "restart_server",
                "schedule_type": "weekly",
                "days_of_week": [],
                "time_of_day": "05:00",
            },
        )
        assert empty_weekly.status_code == 422

        multi_weekly = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "MWF Restart",
                "action": "restart_server",
                "schedule_type": "weekly",
                "days_of_week": [4, 0, 2],
                "time_of_day": "05:15",
                "enabled": True,
                "delete_after_execution": False,
            },
        )
        assert multi_weekly.status_code == 201
        assert multi_weekly.json()["days_of_week"] == [0, 2, 4]
        assert multi_weekly.json()["next_run_at"] is not None
