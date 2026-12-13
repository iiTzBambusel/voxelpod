"""Security and functional tests for WebSocket live console and RCON command API."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi.testclient import TestClient
from starlette.websockets import WebSocketDisconnect

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    setup_token = ""
    for record in reversed(caplog.records):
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


async def test_websocket_auth_origin_and_live_logs_and_rcon(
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
    rcon_calls: list[tuple[str, int, str]] = []

    async def fake_rcon(host: str, port: int, password: str, cmd: str) -> str:
        assert len(password) >= 16
        rcon_calls.append((host, port, cmd))
        return "There are 0 of a max of 20 players online:"

    app = create_app(settings=settings, provider=provider, rcon_sender=fake_rcon)

    # 1. Unauthenticated WebSocket is rejected before accept.
    with TestClient(app, base_url="http://localhost:8000") as unauth_client:
        with pytest.raises(WebSocketDisconnect):
            with unauth_client.websocket_connect(
                "/api/servers/srv_missing/console/ws",
                headers={"Origin": "http://localhost:8000"},
            ):
                pass

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        raw_cookie = client.cookies.get(settings.session_cookie_name)
        assert raw_cookie
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}
        ws_cookie_header = f"{settings.session_cookie_name}={raw_cookie}"

        created = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "ConsoleTest",
                "mc_type": "PAPER",
                "accept_eula": True,
                "auto_start": False,
            },
        ).json()
        await app.state.server_manager.wait_for_tasks()
        server_id = created["id"]

        # 2. Stopped server rejects RCON command with 409.
        stopped_cmd = client.post(
            f"/api/servers/{server_id}/command",
            headers=headers,
            json={"command": "list"},
        )
        assert stopped_cmd.status_code == 409

        # 3. Foreign Origin on WebSocket is rejected even with valid session cookie.
        with pytest.raises(WebSocketDisconnect):
            with client.websocket_connect(
                f"/api/servers/{server_id}/console/ws",
                headers={
                    "Origin": "https://evil.example",
                    "Host": "localhost:8000",
                    "Cookie": ws_cookie_header,
                },
            ):
                pass

        # 3b. Unknown server closes with 4404.
        with pytest.raises(WebSocketDisconnect) as missing_exc:
            with client.websocket_connect(
                "/api/servers/srv_nonexistent/console/ws",
                headers={
                    "Origin": "http://localhost:8000",
                    "Host": "localhost:8000",
                    "Cookie": ws_cookie_header,
                },
            ):
                pass
        assert missing_exc.value.code == 4404

        # Start server and execute valid RCON command (also rejects control characters).
        started = client.post(f"/api/servers/{server_id}/start", headers=headers)
        assert started.status_code == 200

        bad_ctrl = client.post(
            f"/api/servers/{server_id}/command",
            headers=headers,
            json={"command": "list\nstop"},
        )
        assert bad_ctrl.status_code == 422

        ok_cmd = client.post(
            f"/api/servers/{server_id}/command",
            headers=headers,
            json={"command": "list"},
        )
        assert ok_cmd.status_code == 200
        assert "players online" in ok_cmd.json()["output"]
        assert rcon_calls == [(f"voxelpod-mc-{server_id}", 25575, "list")]

        # 4. Authenticated WebSocket receives initial status and tail logs.
        with client.websocket_connect(
            f"/api/servers/{server_id}/console/ws",
            headers={
                "Origin": "http://localhost:8000",
                "Host": "localhost:8000",
                "Cookie": ws_cookie_header,
            },
        ) as ws:
            first_msg = ws.receive_json()
            assert first_msg["type"] == "status"
            assert first_msg["runtime_state"] == "running"

            log_msg = ws.receive_json()
            assert log_msg["type"] == "log"
            assert "Starting PAPER server" in log_msg["line"]

            ws.send_json({"type": "ping"})
            pong = ws.receive_json()
            assert pong == {"type": "pong"}
