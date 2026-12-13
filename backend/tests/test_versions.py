"""Unit and API tests for Minecraft version catalog parsing, caching, and log detection."""

from __future__ import annotations

import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.versions import (
    VersionCatalogService,
    extract_mc_version_from_log,
    parse_fabric_game_versions,
    parse_forge_promotions,
    parse_neoforge_versions,
    parse_paper_project,
    parse_vanilla_manifest,
)


def test_version_parsers_for_all_five_server_types() -> None:
    vanilla_latest, vanilla_list = parse_vanilla_manifest(
        {
            "latest": {"release": "26.4", "snapshot": "26.4.1-rc-1"},
            "versions": [
                {"id": "26.4.1-rc-1", "type": "snapshot"},
                {"id": "26.4", "type": "release"},
                {"id": "26.3", "type": "release"},
            ],
        }
    )
    assert vanilla_latest == "26.4"
    assert vanilla_list == ["26.4", "26.3"]

    paper_latest, paper_list = parse_paper_project(
        {
            "versions": {
                "26.4": ["26.4", "26.4-rc-1"],
                "26.3": ["26.3"],
            }
        }
    )
    assert paper_latest == "26.4"
    assert paper_list == ["26.4", "26.3"]

    fabric_latest, fabric_list = parse_fabric_game_versions(
        [
            {"version": "26.4-pre1", "stable": False},
            {"version": "26.4", "stable": True},
            {"version": "26.3", "stable": True},
        ]
    )
    assert fabric_latest == "26.4"
    assert fabric_list == ["26.4", "26.3"]

    neoforge_latest, neoforge_list = parse_neoforge_versions(
        {
            "versions": [
                "21.1.120",
                "26.3.0.119",
                "26.4.0.30-beta",
            ]
        }
    )
    assert neoforge_latest == "26.3"
    assert neoforge_list == ["26.4", "26.3", "1.21.1"]

    forge_latest, forge_list = parse_forge_promotions(
        {
            "promos": {
                "1.20.1-recommended": "47.3.0",
                "26.3-latest": "63.0.1",
                "26.4-latest": "64.0.0",
            }
        }
    )
    assert forge_latest == "26.4"
    assert forge_list == ["26.4", "26.3", "1.20.1"]


def test_extract_mc_version_from_log() -> None:
    assert (
        extract_mc_version_from_log(
            "[20:30:10] [Server thread/INFO]: Starting minecraft server version 26.3"
        )
        == "26.3"
    )
    assert extract_mc_version_from_log("[init] Resolved version 1.21.4") == "1.21.4"
    assert extract_mc_version_from_log("[Server thread/INFO]: Done (1.5s)!") is None


async def test_version_catalog_caching_and_offline_fallback() -> None:
    calls = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        if "mojang" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "latest": {"release": "26.4"},
                    "versions": [{"id": "26.4", "type": "release"}],
                },
            )
        raise httpx.ConnectError("offline", request=request)

    service = VersionCatalogService(
        ttl_seconds=60.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        live = await service.get_versions("VANILLA")
        assert live.source == "live"
        assert live.latest == "26.4"
        assert calls == 1

        cached = await service.get_versions("VANILLA")
        assert cached.source == "cache"
        assert calls == 1

        fallback = await service.get_versions("PAPER")
        assert fallback.source == "fallback"
        assert fallback.versions == []
        assert fallback.latest is None
    finally:
        await service.aclose()


async def test_versions_endpoint_and_live_log_version_detection(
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

    def handler(request: httpx.Request) -> httpx.Response:
        assert "neoforged" in str(request.url)
        return httpx.Response(200, json={"versions": ["26.3.0.119", "26.4.0.30-beta"]})

    catalog = VersionCatalogService(transport=httpx.MockTransport(handler))
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider, version_catalog=catalog)

    try:
        with TestClient(app, base_url="http://localhost:8000") as client:
            token = ""
            for record in reversed(caplog.records):
                match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
                if match:
                    token = match.group(1)
                    break
            assert token

            setup_resp = client.post(
                "/api/setup",
                headers={"Origin": "http://localhost:8000"},
                json={
                    "setup_token": token,
                    "username": "AdminUser",
                    "password": "correct-horse-battery-staple",
                },
            )
            assert setup_resp.status_code == 201
            csrf = setup_resp.json()["csrf_token"]
            raw_cookie = client.cookies.get(settings.session_cookie_name)
            assert raw_cookie

            ver_resp = client.get("/api/servers/versions?mc_type=NEOFORGE")
            assert ver_resp.status_code == 200
            assert ver_resp.json()["latest"] == "26.3"
            assert ver_resp.json()["versions"] == ["26.4", "26.3"]

            created = client.post(
                "/api/servers",
                headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
                json={
                    "name": "NeoTest",
                    "mc_type": "NEOFORGE",
                    "mc_version": "LATEST",
                    "accept_eula": True,
                    "auto_start": False,
                },
            ).json()
            await app.state.server_manager.wait_for_tasks()
            server_id = created["id"]

            # Even before starting, Latest is pre-populated from the catalog.
            stopped_detail = client.get(f"/api/servers/{server_id}").json()
            assert stopped_detail["runtime_state"] == "stopped"
            assert stopped_detail["detected_mc_version"] == "26.3"

            assert (
                client.post(
                    f"/api/servers/{server_id}/start",
                    headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
                ).status_code
                == 200
            )

            # Seed startup log line containing actual MC version 26.3.1 overriding catalog estimate.
            provider.append_log(
                f"fake-{server_id}",
                "[20:30:00] [Server thread/INFO]: Starting minecraft server version 26.3.1",
            )

            with client.websocket_connect(
                f"/api/servers/{server_id}/console/ws",
                headers={
                    "Origin": "http://localhost:8000",
                    "Host": "localhost:8000",
                    "Cookie": f"{settings.session_cookie_name}={raw_cookie}",
                },
            ) as ws:
                _ = ws.receive_json()
                saw_version_update = False
                for _ in range(5):
                    msg = ws.receive_json()
                    if msg.get("type") == "status" and msg.get("detected_mc_version") == "26.3.1":
                        saw_version_update = True
                        break
                assert saw_version_update

            detail = client.get(f"/api/servers/{server_id}").json()
            assert detail["detected_mc_version"] == "26.3.1"
    finally:
        await catalog.aclose()
