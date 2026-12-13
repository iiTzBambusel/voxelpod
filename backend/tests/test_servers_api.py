"""API tests for server CRUD, EULA, port allocation, recreate, pagination, and delete."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.crypto import (
    SecretCipher,
    decode_master_key,
    generate_master_key,
    load_master_key,
)
from app.services.secrets import rotate_database_secrets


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


async def test_server_crud_eula_types_recreate_and_safe_delete(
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
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        # Reject missing or false accept_eula.
        bad_eula = client.post(
            "/api/servers",
            headers=headers,
            json={"name": "NoEula", "mc_type": "VANILLA", "accept_eula": False},
        )
        assert bad_eula.status_code == 422

        # Create servers of all 5 supported types.
        created_ids: list[str] = []
        for idx, mc_type in enumerate(["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"]):
            create_resp = client.post(
                "/api/servers",
                headers=headers,
                json={
                    "name": f"Srv-{mc_type}",
                    "mc_type": mc_type,
                    "mc_version": "1.21.4",
                    "memory_mb": 2048,
                    "accept_eula": True,
                    "auto_start": idx == 0,
                },
            )
            assert create_resp.status_code == 201
            created = create_resp.json()
            assert created["host_port"] == 25565 + idx
            created_ids.append(created["id"])

        await app.state.server_manager.wait_for_tasks()

        # First server auto-started; others are stopped.
        first_detail = client.get(f"/api/servers/{created_ids[0]}").json()
        assert first_detail["runtime_state"] == "running"
        assert first_detail["active_operation"] == "none"

        # Name-only PATCH updates immediately without recreate.
        rename_resp = client.patch(
            f"/api/servers/{created_ids[0]}",
            headers=headers,
            json={"name": "Renamed Vanilla"},
        )
        assert rename_resp.status_code == 200
        assert rename_resp.json()["name"] == "Renamed Vanilla"
        assert rename_resp.json()["active_operation"] == "none"

        # Runtime PATCH triggers recreate while preserving running state.
        recreate_resp = client.patch(
            f"/api/servers/{created_ids[0]}",
            headers=headers,
            json={"memory_mb": 4096},
        )
        assert recreate_resp.status_code == 200
        await app.state.server_manager.wait_for_tasks()
        after_recreate = client.get(f"/api/servers/{created_ids[0]}").json()
        assert after_recreate["memory_mb"] == 4096
        assert after_recreate["runtime_state"] == "running"

        # Verify encrypted RCON secrets rotate cleanly with voxelpod-cli rotate-key helper.
        new_key = generate_master_key()
        old_cipher = SecretCipher(load_master_key(settings))
        rotated = rotate_database_secrets(
            settings.sync_database_url,
            old_cipher,
            SecretCipher(decode_master_key(new_key)),
        )
        assert rotated == 5

        # Create dummy world directory and test delete_data=False keeps it.
        world_a = settings.data_dir / "servers" / created_ids[1]
        world_a.mkdir(parents=True, exist_ok=True)
        (world_a / "level.dat").write_bytes(b"keep-me")
        del_keep = client.delete(f"/api/servers/{created_ids[1]}", headers=headers)
        assert del_keep.status_code == 204
        assert world_a.exists()

        # delete_data=True removes directory safely without following symlinks.
        world_b = settings.data_dir / "servers" / created_ids[2]
        outside_file = settings.data_dir / "outside-secret.txt"
        outside_file.write_text("do-not-delete", encoding="utf-8")
        world_b.mkdir(parents=True, exist_ok=True)
        (world_b / "escape-link").symlink_to(outside_file)
        del_wipe = client.delete(
            f"/api/servers/{created_ids[2]}?delete_data=true",
            headers=headers,
        )
        assert del_wipe.status_code == 204
        assert not world_b.exists()
        assert outside_file.exists()


async def test_server_pagination_search_and_filter(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        port_range="25565-25620",
        enable_docker_events=False,
    )
    app = create_app(settings=settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        for idx in range(25):
            mc_type = "PAPER" if idx % 2 == 0 else "VANILLA"
            resp = client.post(
                "/api/servers",
                headers=headers,
                json={
                    "name": f"World-{idx:02d}",
                    "mc_type": mc_type,
                    "accept_eula": True,
                },
            )
            assert resp.status_code == 201
        await app.state.server_manager.wait_for_tasks()

        page1 = client.get("/api/servers?page=1&page_size=10&sort=host_port&order=asc").json()
        assert page1["total"] == 25
        assert page1["total_pages"] == 3
        assert len(page1["items"]) == 10
        assert page1["items"][0]["host_port"] == 25565

        filtered = client.get("/api/servers?mc_type=PAPER&search=World-02").json()
        assert filtered["total"] == 1
        assert filtered["items"][0]["name"] == "World-02"

        meta = client.get("/api/servers/meta").json()
        assert meta["next_available_port"] == 25590


async def test_concurrent_operation_lock_returns_409(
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
    provider.pull_delay_seconds = 0.4
    app = create_app(settings=settings, provider=provider)

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        created = client.post(
            "/api/servers",
            headers=headers,
            json={"name": "LockTest", "mc_type": "VANILLA", "accept_eula": True},
        )
        assert created.status_code == 201
        server_id = created.json()["id"]
        assert created.json()["active_operation"] == "creating"

        assert client.post(f"/api/servers/{server_id}/start", headers=headers).status_code == 409
        assert (
            client.patch(
                f"/api/servers/{server_id}",
                headers=headers,
                json={"name": "Blocked"},
            ).status_code
            == 409
        )
        assert client.delete(f"/api/servers/{server_id}", headers=headers).status_code == 409
        assert (
            client.post(
                f"/api/servers/{server_id}/command",
                headers=headers,
                json={"command": "list"},
            ).status_code
            == 409
        )

        await app.state.server_manager.wait_for_tasks()
        assert client.post(f"/api/servers/{server_id}/start", headers=headers).status_code == 200
