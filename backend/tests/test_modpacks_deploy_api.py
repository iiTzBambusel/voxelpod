"""API and lifecycle tests for deploying and updating modpack servers."""

from __future__ import annotations

import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.modpacks import ModpackHubService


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


async def test_modpack_deploy_all_platforms_and_version_update_recreate(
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
        if request.url.path == "/v1/games/432":
            return httpx.Response(200, json={"data": {"id": 432}})
        if request.url.path == "/v2/search":
            return httpx.Response(200, json={"total_hits": 0, "hits": []})
        if request.url.path == "/v2/project/mod_pack_1":
            return httpx.Response(
                200,
                json={"id": "mod_pack_1", "slug": "prominence", "title": "Prominence II"},
            )
        if request.url.path == "/v2/project/mod_pack_1/version":
            return httpx.Response(
                200,
                json=[
                    {"id": "v2_0", "version_number": "2.0.0", "game_versions": ["1.21.1"]},
                    {"id": "v1_0", "version_number": "1.0.0", "game_versions": ["1.21.1"]},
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

            # Unconfigured CurseForge search returns clean curseforge_configured=False.
            cf_unconf = client.get("/api/modpacks/search?platform=curseforge")
            assert cf_unconf.status_code == 200
            assert cf_unconf.json()["curseforge_configured"] is False

            # EULA acceptance is mandatory.
            no_eula = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "modrinth",
                    "project_id": "abc123",
                    "slug": "cobble",
                    "modpack_name": "Cobblemon",
                    "server_name": "Cobble",
                    "accept_eula": False,
                },
            )
            assert no_eula.status_code == 422

            # Java 8 CurseForge requires a configured CurseForge API key.
            cf_java8_missing = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "curseforge",
                    "project_id": "238222",
                    "slug": "skyfactory-4",
                    "modpack_name": "SkyFactory 4",
                    "server_name": "SF4",
                    "image": "itzg/minecraft-server:java8",
                    "accept_eula": True,
                },
            )
            assert cf_java8_missing.status_code == 400

            # Modern CurseForge (Java 21) works without a user CurseForge API key!
            cf_java21 = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "curseforge",
                    "project_id": "925200",
                    "slug": "all-the-mods-10",
                    "modpack_name": "All the Mods 10",
                    "version_id": "5990001",
                    "version_name": "2.15",
                    "mc_version": "1.21.1",
                    "server_name": "ATM10 Server",
                    "memory_mb": 6144,
                    "image": "itzg/minecraft-server:java21",
                    "accept_eula": True,
                    "auto_start": True,
                },
            )
            assert cf_java21.status_code == 201
            cf_srv = cf_java21.json()
            assert cf_srv["mc_type"] == "AUTO_CURSEFORGE"
            assert cf_srv["modpack_platform"] == "curseforge"
            assert cf_srv["modpack_version_id"] == "5990001"
            await app.state.server_manager.wait_for_tasks()

            # Deploy Modrinth & FTB servers too.
            mr_resp = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "modrinth",
                    "project_id": "mod_pack_1",
                    "slug": "prominence",
                    "modpack_name": "Prominence II",
                    "version_id": "v1_0",
                    "version_name": "1.0.0",
                    "server_name": "Prominence",
                    "accept_eula": True,
                    "auto_start": False,
                },
            )
            assert mr_resp.status_code == 201
            mr_id = mr_resp.json()["id"]
            await app.state.server_manager.wait_for_tasks()

            ftb_resp = client.post(
                "/api/modpacks/deploy",
                headers=headers,
                json={
                    "platform": "ftb",
                    "project_id": "125",
                    "slug": "ftb-evolution",
                    "modpack_name": "FTB Evolution",
                    "version_id": "100653",
                    "version_name": "1.49.0",
                    "server_name": "Evolution",
                    "accept_eula": True,
                    "auto_start": False,
                },
            )
            assert ftb_resp.status_code == 201
            await app.state.server_manager.wait_for_tasks()

            # Changing mc_type on a modpack server is rejected with 409.
            bad_type = client.patch(
                f"/api/servers/{mr_id}",
                headers=headers,
                json={"mc_type": "VANILLA"},
            )
            assert bad_type.status_code == 409

            # Updating modpack version triggers container recreate.
            old_cid = client.get(f"/api/servers/{mr_id}").json()["container_id"]
            upd = client.patch(
                f"/api/servers/{mr_id}",
                headers=headers,
                json={
                    "modpack_version_id": "v2_0",
                    "modpack_version_name": "2.0.0",
                    "confirm_upgrade": True,
                },
            )
            assert upd.status_code == 200
            await app.state.server_manager.wait_for_tasks()
            after = client.get(f"/api/servers/{mr_id}").json()
            assert after["modpack_version_id"] == "v2_0"
            assert after["modpack_version_name"] == "2.0.0"
            assert after["container_id"] == old_cid  # FakeProvider keeps id after recreate
            assert provider._containers[old_cid][0].modpack is not None
            assert provider._containers[old_cid][0].modpack.version_id == "v2_0"

            # Resetting modpack_version_id to null (Latest) also triggers recreate.
            reset = client.patch(
                f"/api/servers/{mr_id}",
                headers=headers,
                json={
                    "modpack_version_id": None,
                    "modpack_version_name": None,
                    "confirm_upgrade": True,
                },
            )
            assert reset.status_code == 200
            await app.state.server_manager.wait_for_tasks()
            after_reset = client.get(f"/api/servers/{mr_id}").json()
            assert after_reset["modpack_version_id"] is None
            assert after_reset["modpack_version_name"] is None
    finally:
        await hub.aclose()
