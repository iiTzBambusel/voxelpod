"""Unit and API security tests for server.properties config editor."""

from __future__ import annotations

import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.paths import PathSecurityError
from app.services.server_properties import (
    ConfigValidationError,
    ManagedPropertyError,
    read_server_properties,
    write_server_properties,
)


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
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


def test_read_and_write_preserves_comments_and_strips_rcon_password(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    srv_dir = data_dir / "servers" / "srv_cfg1"
    srv_dir.mkdir(parents=True)
    props_file = srv_dir / "server.properties"
    props_file.write_text(
        "# Header comment\n"
        "gamemode=survival\n"
        "rcon.password:super-secret-value\n"
        "management-server-secret=mc-mgmt-secret-123456\n"
        "management-server-tls-keystore-password=keystore-secret-xyz\n"
        "enable-rcon=true\n"
        "rcon.port=25575\n"
        "server-port=25565\n"
        "server-ip=\n"
        "motd=Hello World\n",
        encoding="utf-8",
    )

    read_res = read_server_properties(data_dir, "srv_cfg1")
    assert read_res.exists is True
    assert "rcon.password" not in read_res.properties
    assert "rcon.password" not in read_res.locked_values
    assert "management-server-secret" not in read_res.properties
    assert "management-server-tls-keystore-password" not in read_res.properties
    assert read_res.properties == {"gamemode": "survival", "motd": "Hello World"}
    assert read_res.locked_values["enable-rcon"] == "true"

    updated = write_server_properties(
        data_dir,
        "srv_cfg1",
        {"gamemode": "creative", "view-distance": "12"},
        rcon_password="db-rcon-secret-value-123456",
    )
    assert updated.properties["gamemode"] == "creative"
    assert updated.properties["view-distance"] == "12"
    assert "rcon.password" not in updated.properties
    assert "management-server-secret" not in updated.properties

    raw_after = props_file.read_text(encoding="utf-8")
    assert "# Header comment" in raw_after
    assert "rcon.password=db-rcon-secret-value-123456" in raw_after
    assert "management-server-secret=mc-mgmt-secret-123456" in raw_after
    assert "management-server-tls-keystore-password=keystore-secret-xyz" in raw_after
    assert "super-secret-value" not in raw_after


def test_managed_keys_and_invalid_inputs_are_rejected(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    (data_dir / "servers" / "srv_cfg2").mkdir(parents=True)

    for forbidden in (
        "rcon.password",
        "RCON.PASSWORD",
        "enable-rcon",
        "rcon.port",
        "server-port",
        "server-ip",
        "management-server-secret",
        "management-server-tls-keystore-password",
        "custom.secret",
        "custom-password",
    ):
        with pytest.raises(ManagedPropertyError):
            write_server_properties(
                data_dir,
                "srv_cfg2",
                {forbidden: "evil"},
                rcon_password="secret-password-value",
            )
        with pytest.raises(ManagedPropertyError):
            write_server_properties(
                data_dir,
                "srv_cfg2",
                {"motd": "ok"},
                rcon_password="secret-password-value",
                remove_keys=[forbidden],
            )

    for bad_updates in (
        {"motd": "line1\nline2"},
        {"motd": "line1\rline2"},
        {"motd": "null\x00byte"},
        {"bad key with spaces": "1"},
        {"max-players": "0"},
        {"view-distance": "64"},
        {"gamemode": "godmode"},
        {"difficulty": "impossible"},
        {"pvp": "maybe"},
    ):
        with pytest.raises(ConfigValidationError):
            write_server_properties(
                data_dir,
                "srv_cfg2",
                bad_updates,
                rcon_password="secret-password-value",
            )


def test_symlink_server_properties_is_blocked(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    srv_dir = data_dir / "servers" / "srv_sym"
    srv_dir.mkdir(parents=True)
    outside = tmp_path / "outside.txt"
    outside.write_text("secret=123\n", encoding="utf-8")
    (srv_dir / "server.properties").symlink_to(outside)

    with pytest.raises(PathSecurityError):
        read_server_properties(data_dir, "srv_sym")


async def test_config_api_auth_csrf_and_managed_key_protection(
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

        create_resp = client.post(
            "/api/servers",
            headers=headers,
            json={"name": "ConfigSrv", "accept_eula": True, "auto_start": False},
        )
        assert create_resp.status_code == 201
        server_id = create_resp.json()["id"]
        await app.state.server_manager.wait_for_tasks()

        # Initial config file does not exist yet
        get_initial = client.get(f"/api/servers/{server_id}/config")
        assert get_initial.status_code == 200
        assert get_initial.headers.get("cache-control") == "no-store"
        assert get_initial.json()["exists"] is False

        # Missing CSRF rejected
        no_csrf = client.put(
            f"/api/servers/{server_id}/config",
            headers={"Origin": "http://localhost:8000"},
            json={"properties": {"motd": "Test"}},
        )
        assert no_csrf.status_code == 403

        # Managed and secret keys rejected with 400
        for forbidden_key in ("rcon.password", "management-server-secret"):
            bad_put = client.put(
                f"/api/servers/{server_id}/config",
                headers=headers,
                json={"properties": {forbidden_key: "hijack"}},
            )
            assert bad_put.status_code == 400

        # Valid save creates server.properties without leaking rcon.password
        ok_put = client.put(
            f"/api/servers/{server_id}/config",
            headers=headers,
            json={"properties": {"motd": "Welcome!", "max-players": "30", "pvp": "false"}},
        )
        assert ok_put.status_code == 200
        assert ok_put.headers.get("cache-control") == "no-store"
        body = ok_put.json()
        assert body["exists"] is True
        assert body["restart_required"] is False
        assert body["properties"]["motd"] == "Welcome!"
        assert "rcon.password" not in body["properties"]
        assert "rcon.password" not in body["locked_values"]

        # Start server -> saving now returns restart_required=True
        assert client.post(f"/api/servers/{server_id}/start", headers=headers).status_code == 200
        running_put = client.put(
            f"/api/servers/{server_id}/config",
            headers=headers,
            json={"properties": {"motd": "Updated Live"}},
        )
        assert running_put.status_code == 200
        assert running_put.json()["restart_required"] is True

        # Unauthenticated check
        client.cookies.clear()
        assert client.get(f"/api/servers/{server_id}/config").status_code == 401
