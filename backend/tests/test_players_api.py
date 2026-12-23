"""API and integration tests for Stage 4b player management and avatar proxy."""

from __future__ import annotations

import base64
import json
import os
import re
import time

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.schemas.player import compute_offline_uuid
from app.services.mojang import PNG_SIGNATURE, MojangProfileService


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


def _wait_server_idle(client: TestClient, server_id: str) -> None:
    for _ in range(50):
        detail = client.get(f"/api/servers/{server_id}")
        assert detail.status_code == 200
        if detail.json()["active_operation"] == "none":
            return
        time.sleep(0.02)
    raise AssertionError("Server did not finish creating in time.")


def _create_server(client: TestClient, csrf: str, name: str = "PlayerTestSrv") -> str:
    resp = client.post(
        "/api/servers",
        headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
        json={
            "name": name,
            "mc_type": "VANILLA",
            "mc_version": "1.21.4",
            "memory_mb": 2048,
            "accept_eula": True,
        },
    )
    assert resp.status_code == 201
    server_id = str(resp.json()["id"])
    _wait_server_idle(client, server_id)
    return server_id


def _make_mojang_mock() -> MojangProfileService:
    tex_hash = "e" * 64
    encoded_tex = base64.b64encode(
        json.dumps(
            {"textures": {"SKIN": {"url": f"https://textures.minecraft.net/texture/{tex_hash}"}}}
        ).encode("utf-8")
    ).decode("ascii")
    valid_png = PNG_SIGNATURE + b"\x00" * 64

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.host == "api.mojang.com":
            if request.url.path.endswith("/NewPlayer"):
                return httpx.Response(
                    200,
                    json={"id": "44444444444444448444444444444444", "name": "NewPlayer"},
                )
            if request.url.path.endswith("/Notch"):
                return httpx.Response(
                    200,
                    json={"id": "069a79f444e94726a5befca90e38aaf5", "name": "Notch"},
                )
            return httpx.Response(404)
        if request.url.host == "sessionserver.mojang.com":
            if "069a79f444e94726a5befca90e38aaf5" in request.url.path:
                return httpx.Response(
                    200,
                    json={"properties": [{"name": "textures", "value": encoded_tex}]},
                )
            return httpx.Response(404)
        if request.url.host == "textures.minecraft.net":
            return httpx.Response(200, content=valid_png)
        return httpx.Response(404)

    return MojangProfileService(transport=httpx.MockTransport(handler))


def test_players_endpoints_require_auth_and_csrf(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider, mojang_service=_make_mojang_mock())
    with TestClient(app, base_url="http://localhost:8000") as client:
        # Unauthenticated checks
        assert client.get("/api/servers/srv-test/players").status_code == 401
        assert (
            client.get("/api/players/avatar/069a79f4-44e9-4726-a5be-fca90e38aaf5").status_code
            == 401
        )

        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)

        # Missing CSRF token on mutations
        for method, path, body in [
            ("POST", f"/api/servers/{server_id}/players/kick", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/ban", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/unban", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/op", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/deop", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/whitelist/add", {"username": "Notch"}),
            ("POST", f"/api/servers/{server_id}/players/whitelist/remove", {"username": "Notch"}),
            ("PUT", f"/api/servers/{server_id}/players/whitelist", {"enabled": True}),
        ]:
            resp = client.request(
                method,
                path,
                headers={"Origin": "http://localhost:8000"},
                json=body,
            )
            assert resp.status_code == 403


async def test_players_live_rcon_merge_playtime_and_actions(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    rcon_commands: list[str] = []
    notch_uuid = "069a79f4-44e9-4726-a5be-fca90e38aaf5"
    alex_uuid = "ec561538-f3fd-461d-aff5-086b22154bce"
    banned_uuid = "55555555-5555-4555-8555-555555555555"

    async def fake_rcon(host: str, port: int, password: str, command: str) -> str:
        rcon_commands.append(command)
        if command == "list uuids":
            return f"There are 1 of a max of 20 players online: Notch ({notch_uuid})"
        if command == "list":
            return "There are 1 of a max of 20 players online: Notch"
        if command.startswith("kick Ghost"):
            return "No player was found"
        if command.startswith("kick "):
            return "Kicked Notch: Calm down"
        if command.startswith("ban "):
            return "Banned Notch"
        if command.startswith("pardon "):
            return "Unbanned GriefGuy"
        if command.startswith("op "):
            return "Made Notch a server operator"
        if command.startswith("deop "):
            return "Made Notch no longer a server operator"
        if command.startswith("whitelist add "):
            return "Added Alex_99 to the whitelist"
        if command.startswith("whitelist remove "):
            return "Removed Alex_99 from the whitelist"
        if command == "whitelist on":
            return "Whitelist is now turned on"
        if command == "whitelist off":
            return "Whitelist is now turned off"
        return "OK"

    provider = FakeServerProvider()
    app = create_app(
        settings=tmp_settings,
        provider=provider,
        rcon_sender=fake_rcon,
        mojang_service=_make_mojang_mock(),
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf)
        await app.state.server_manager.wait_for_tasks()

        # Seed server files + playerdata + stats
        server_dir = tmp_settings.data_dir / "servers" / server_id
        server_dir.mkdir(parents=True, exist_ok=True)
        (server_dir / "whitelist.json").write_text(
            json.dumps([{"uuid": notch_uuid, "name": "Notch"}]),
            encoding="utf-8",
        )
        (server_dir / "ops.json").write_text(
            json.dumps(
                [
                    {
                        "uuid": alex_uuid,
                        "name": "Alex_99",
                        "level": 4,
                        "bypassesPlayerLimit": False,
                    }
                ]
            ),
            encoding="utf-8",
        )
        (server_dir / "banned-players.json").write_text(
            json.dumps(
                [
                    {
                        "uuid": banned_uuid,
                        "name": "GriefGuy",
                        "created": "2026-12-16 10:00:00 +0000",
                        "source": "Server",
                        "expires": "forever",
                        "reason": "TNT",
                    }
                ]
            ),
            encoding="utf-8",
        )
        stats_dir = server_dir / "world" / "stats"
        stats_dir.mkdir(parents=True, exist_ok=True)
        (stats_dir / f"{notch_uuid}.json").write_text(
            json.dumps({"stats": {"minecraft:custom": {"minecraft:play_time": 144000}}}),
            encoding="utf-8",
        )

        # Start server
        start_resp = client.post(
            f"/api/servers/{server_id}/start",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
        )
        assert start_resp.status_code == 200

        # GET players
        resp = client.get(f"/api/servers/{server_id}/players")
        assert resp.status_code == 200
        assert resp.headers.get("Cache-Control") == "no-store"
        data = resp.json()
        assert data["live_rcon_available"] is True
        assert data["online_count"] == 1
        assert data["max_players"] == 20
        by_name = {p["name"]: p for p in data["players"]}
        assert by_name["Notch"]["online"] is True
        assert by_name["Notch"]["whitelisted"] is True
        assert by_name["Notch"]["playtime_seconds"] == 7200
        assert by_name["Notch"]["avatar_url"] == f"/api/players/avatar/{notch_uuid}"
        assert by_name["Alex_99"]["is_op"] is True
        assert by_name["GriefGuy"]["banned"] is True
        assert by_name["GriefGuy"]["ban_reason"] == "TNT"

        # RCON injection blocked at schema validation
        inj = client.post(
            f"/api/servers/{server_id}/players/kick",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "@a"},
        )
        assert inj.status_code == 422

        # Kick existing + missing
        kick_ok = client.post(
            f"/api/servers/{server_id}/players/kick",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "Notch", "reason": "Calm down"},
        )
        assert kick_ok.status_code == 200
        assert kick_ok.json()["mode"] == "live_rcon"
        assert "kick Notch Calm down" in rcon_commands

        kick_missing = client.post(
            f"/api/servers/{server_id}/players/kick",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "Ghost"},
        )
        assert kick_missing.status_code == 404

        # Whitelist toggle updates server.properties while preserving rcon.password
        wl_on = client.put(
            f"/api/servers/{server_id}/players/whitelist",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"enabled": True},
        )
        assert wl_on.status_code == 200
        assert "whitelist on" in rcon_commands
        props_text = (server_dir / "server.properties").read_text(encoding="utf-8")
        assert "white-list=true" in props_text
        assert "rcon.password=" in props_text


def test_players_offline_mode_online_and_offline_uuids(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider, mojang_service=_make_mojang_mock())

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf, name="OfflinePlayerSrv")
        server_dir = tmp_settings.data_dir / "servers" / server_id

        # Kick while stopped -> 409 Conflict
        kick_stopped = client.post(
            f"/api/servers/{server_id}/players/kick",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "NewPlayer"},
        )
        assert kick_stopped.status_code == 409

        # Offline whitelist add resolves via Mojang (online-mode=true default)
        wl_add = client.post(
            f"/api/servers/{server_id}/players/whitelist/add",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "NewPlayer"},
        )
        assert wl_add.status_code == 200
        assert wl_add.json()["mode"] == "offline_files"
        wl_json = json.loads((server_dir / "whitelist.json").read_text(encoding="utf-8"))
        assert wl_json == [{"uuid": "44444444-4444-4444-8444-444444444444", "name": "NewPlayer"}]

        # Unknown player in online-mode -> 404
        wl_unknown = client.post(
            f"/api/servers/{server_id}/players/whitelist/add",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "NoSuchUser999"},
        )
        assert wl_unknown.status_code == 404

        # Switch to online-mode=false via config API -> uses OfflinePlayer UUIDv3
        cfg_resp = client.put(
            f"/api/servers/{server_id}/config",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"properties": {"online-mode": "false"}},
        )
        assert cfg_resp.status_code == 200

        op_offline = client.post(
            f"/api/servers/{server_id}/players/op",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "LocalFriend"},
        )
        assert op_offline.status_code == 200
        ops_json = json.loads((server_dir / "ops.json").read_text(encoding="utf-8"))
        assert ops_json[0]["uuid"] == compute_offline_uuid("LocalFriend")
        assert ops_json[0]["name"] == "LocalFriend"

        # Ban & unban offline
        ban_resp = client.post(
            f"/api/servers/{server_id}/players/ban",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "LocalFriend", "reason": "Spam"},
        )
        assert ban_resp.status_code == 200
        assert ban_resp.json()["players_state"]["players"][0]["banned"] is True

        unban_resp = client.post(
            f"/api/servers/{server_id}/players/unban",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "LocalFriend"},
        )
        assert unban_resp.status_code == 200

        # Whitelist toggle offline preserves rcon.password
        wl_toggle = client.put(
            f"/api/servers/{server_id}/players/whitelist",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"enabled": True},
        )
        assert wl_toggle.status_code == 200
        assert wl_toggle.json()["players_state"]["whitelist_enabled"] is True
        props_text = (server_dir / "server.properties").read_text(encoding="utf-8")
        assert "rcon.password=" in props_text
        assert "enable-rcon=true" in props_text


def test_avatar_proxy_endpoint(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider, mojang_service=_make_mojang_mock())
    with TestClient(app, base_url="http://localhost:8000") as client:
        _bootstrap_client(client, caplog)

        ok = client.get("/api/players/avatar/069a79f4-44e9-4726-a5be-fca90e38aaf5")
        assert ok.status_code == 200
        assert ok.headers["content-type"].startswith("image/png")
        assert ok.headers.get("Cache-Control") == "private, max-age=3600"
        assert ok.headers.get("X-Content-Type-Options") == "nosniff"
        assert ok.content.startswith(PNG_SIGNATURE)

        # Offline UUIDv3 -> 404
        offline_uuid = compute_offline_uuid("Notch")
        assert client.get(f"/api/players/avatar/{offline_uuid}").status_code == 404
        # Malformed UUID -> 404
        assert client.get("/api/players/avatar/not-a-uuid").status_code == 404


def test_players_mixed_online_offline_uuid_fallback(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider, mojang_service=_make_mojang_mock())

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        server_id = _create_server(client, csrf, name="MixedUuidSrv")
        server_dir = tmp_settings.data_dir / "servers" / server_id

        # Switch to online-mode=false
        cfg_resp = client.put(
            f"/api/servers/{server_id}/config",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"properties": {"online-mode": "false"}},
        )
        assert cfg_resp.status_code == 200

        online_v4_uuid = "3bf6ad79-9006-4eb2-90da-988faedde96c"
        offline_v3_uuid = compute_offline_uuid("Bambusel")
        assert online_v4_uuid != offline_v3_uuid

        # Stale v4 UUID in ops.json, while Minecraft wrote playerdata/stats under v3 UUID
        (server_dir / "ops.json").write_text(
            json.dumps([{"uuid": online_v4_uuid, "name": "Bambusel", "level": 4}]),
            encoding="utf-8",
        )
        playerdata_dir = server_dir / "world" / "playerdata"
        stats_dir = server_dir / "world" / "stats"
        playerdata_dir.mkdir(parents=True, exist_ok=True)
        stats_dir.mkdir(parents=True, exist_ok=True)

        dat_file = playerdata_dir / f"{offline_v3_uuid}.dat"
        dat_file.write_bytes(b"nbt")
        expected_mtime = 1_715_344_200.0
        os.utime(dat_file, (expected_mtime, expected_mtime))

        (stats_dir / f"{offline_v3_uuid}.json").write_text(
            json.dumps({"stats": {"minecraft:custom": {"minecraft:play_time": 72000}}}),
            encoding="utf-8",
        )

        # Even without usercache entry for v3, fallback resolves last_seen and playtime
        resp = client.get(f"/api/servers/{server_id}/players")
        assert resp.status_code == 200
        players = resp.json()["players"]
        assert len(players) == 1
        assert players[0]["name"] == "Bambusel"
        assert players[0]["playtime_seconds"] == 3600
        assert players[0]["last_seen"] is not None

        # When usercache.json also has the v3 UUID, primary UUID switches to v3
        (server_dir / "usercache.json").write_text(
            json.dumps([{"uuid": offline_v3_uuid, "name": "Bambusel"}]),
            encoding="utf-8",
        )
        resp_with_cache = client.get(f"/api/servers/{server_id}/players")
        assert resp_with_cache.status_code == 200
        players_cached = resp_with_cache.json()["players"]
        assert len(players_cached) == 1
        assert players_cached[0]["uuid"] == offline_v3_uuid
        assert players_cached[0]["playtime_seconds"] == 3600

        # Offline action must write the v3 UUID (not the stale v4 UUID from ops.json)
        wl_add = client.post(
            f"/api/servers/{server_id}/players/whitelist/add",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            json={"username": "Bambusel"},
        )
        assert wl_add.status_code == 200
        wl_json = json.loads((server_dir / "whitelist.json").read_text(encoding="utf-8"))
        assert wl_json == [{"uuid": offline_v3_uuid, "name": "Bambusel"}]
