"""Unit and API tests for per-server world datapack browser, dependencies, and management."""

from __future__ import annotations

import hashlib
import io
import json
import logging
import re
import zipfile
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app
from app.models.server import Server
from app.providers.fake import FakeServerProvider
from app.security.crypto import SecretCipher, load_master_key
from app.security.rate_limit import AuthRateLimiter
from app.services.datapacks_catalog import DatapacksCatalogService
from app.services.reconciler import reconcile_servers
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, set_encrypted_secret
from app.services.versions import VersionCatalogService

BASE_HEADERS = {"Origin": "http://testserver"}


def _datapack_zip_bytes(tag: str, *, include_pack_mcmeta: bool = True) -> bytes:
    buf = io.BytesIO()
    with zipfile.ZipFile(buf, "w", compression=zipfile.ZIP_DEFLATED) as zf:
        if include_pack_mcmeta:
            zf.writestr(
                "pack.mcmeta",
                json.dumps({"pack": {"pack_format": 61, "description": tag}}),
            )
        zf.writestr(f"data/{tag}/function/init.mcfunction", "say hello\n")
    return buf.getvalue()


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token banner not found")


def _setup_and_csrf(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
) -> dict[str, str]:
    token = _extract_setup_token(caplog)
    resp = client.post(
        "/api/setup",
        headers=BASE_HEADERS,
        json={
            "setup_token": token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    csrf = resp.json()["csrf_token"]
    return {**BASE_HEADERS, "X-CSRF-Token": csrf}


def _create_server(
    client: TestClient,
    headers: dict[str, str],
    *,
    name: str = "Vanilla Test",
    mc_type: str = "VANILLA",
    mc_version: str = "1.21.4",
) -> dict[str, Any]:
    resp = client.post(
        "/api/servers",
        headers=headers,
        json={
            "name": name,
            "mc_type": mc_type,
            "mc_version": mc_version,
            "memory_mb": 2048,
            "accept_eula": True,
            "auto_start": False,
        },
    )
    assert resp.status_code == 201, resp.text
    return resp.json()  # type: ignore[no-any-return]


class _FakeDatapackUpstream:
    """In-memory Modrinth & CurseForge mock transport for deterministic datapack tests."""

    def __init__(self) -> None:
        self.zips: dict[str, bytes] = {
            "Terralith_v2.5.8.zip": _datapack_zip_bytes("terralith-v1"),
            "Terralith_v2.5.9.zip": _datapack_zip_bytes("terralith-v2"),
            "Lithostitched_dp_1.0.zip": _datapack_zip_bytes("litho-v1"),
            "cf-veinminer-1.0.zip": _datapack_zip_bytes("cf-veinminer-v1"),
            "cf-lib-1.0.zip": _datapack_zip_bytes("cf-lib-v1"),
            "broken-no-meta.zip": _datapack_zip_bytes("broken", include_pack_mcmeta=False),
        }
        self.block_cf_dep = False
        self.terralith_updated = False
        self.requests: list[tuple[str, str]] = []

    def _mr_hashes(self, filename: str) -> dict[str, str]:
        data = self.zips[filename]
        return {
            "sha512": hashlib.sha512(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest(),  # noqa: S324
        }

    def _cf_hashes(self, filename: str) -> list[dict[str, Any]]:
        data = self.zips[filename]
        return [
            {"algo": 1, "value": hashlib.sha1(data).hexdigest()},  # noqa: S324
            {"algo": 2, "value": hashlib.md5(data).hexdigest()},  # noqa: S324
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, str(request.url)))
        host = request.url.host or ""
        path = request.url.path

        if host == "cdn.modrinth.com":
            fname = path.rsplit("/", 1)[-1]
            if fname in self.zips:
                return httpx.Response(
                    200,
                    content=self.zips[fname],
                    headers={"Content-Length": str(len(self.zips[fname]))},
                )
            return httpx.Response(404)

        if host == "edge.forgecdn.net":
            fname = path.rsplit("/", 1)[-1]
            if fname in self.zips:
                return httpx.Response(
                    200,
                    content=self.zips[fname],
                    headers={"Content-Length": str(len(self.zips[fname]))},
                )
            return httpx.Response(404)

        if host == "api.modrinth.com":
            if path == "/v2/search":
                return httpx.Response(
                    200,
                    json={
                        "hits": [
                            {
                                "project_id": "8oi3bsk5",
                                "slug": "terralith",
                                "title": "Terralith",
                                "description": "Overworld generation datapack",
                                "author": "StardustLabs",
                                "project_type": "mod",
                                "downloads": 9500000,
                                "icon_url": "https://cdn.modrinth.com/data/8oi3bsk5/icon.png",
                                "date_modified": "2026-01-01T00:00:00Z",
                            },
                            {
                                "project_id": "litho001",
                                "slug": "lithostitched-dp",
                                "title": "Lithostitched DP",
                                "description": "Worldgen library datapack",
                                "author": "Apollo",
                                "project_type": "datapack",
                                "downloads": 4000000,
                                "icon_url": None,
                                "date_modified": "2026-01-02T00:00:00Z",
                            },
                        ],
                        "total_hits": 2,
                    },
                )
            if path == "/v2/project/8oi3bsk5":
                return httpx.Response(
                    200,
                    json={
                        "id": "8oi3bsk5",
                        "slug": "terralith",
                        "title": "Terralith",
                        "description": "Overworld generation datapack",
                        "project_type": "mod",
                        "downloads": 9500000,
                        "icon_url": "https://cdn.modrinth.com/data/8oi3bsk5/icon.png",
                    },
                )
            if path == "/v2/project/8oi3bsk5/version":
                versions = [
                    {
                        "id": "mr-terralith-v1",
                        "version_number": "2.5.8",
                        "version_type": "release",
                        "date_published": "2026-01-01T00:00:00Z",
                        "game_versions": ["1.21.4"],
                        "loaders": ["datapack"],
                        "dependencies": [{"project_id": "litho001", "dependency_type": "required"}],
                        "files": [
                            {
                                "filename": "Terralith_v2.5.8.zip",
                                "primary": True,
                                "size": len(self.zips["Terralith_v2.5.8.zip"]),
                                "url": "https://cdn.modrinth.com/data/8oi3bsk5/Terralith_v2.5.8.zip",
                                "hashes": self._mr_hashes("Terralith_v2.5.8.zip"),
                            }
                        ],
                    }
                ]
                if self.terralith_updated:
                    versions.insert(
                        0,
                        {
                            "id": "mr-terralith-v2",
                            "version_number": "2.5.9",
                            "version_type": "release",
                            "date_published": "2026-02-01T00:00:00Z",
                            "game_versions": ["1.21.4"],
                            "loaders": ["datapack"],
                            "dependencies": [
                                {"project_id": "litho001", "dependency_type": "required"}
                            ],
                            "files": [
                                {
                                    "filename": "Terralith_v2.5.9.zip",
                                    "primary": True,
                                    "size": len(self.zips["Terralith_v2.5.9.zip"]),
                                    "url": "https://cdn.modrinth.com/data/8oi3bsk5/Terralith_v2.5.9.zip",
                                    "hashes": self._mr_hashes("Terralith_v2.5.9.zip"),
                                }
                            ],
                        },
                    )
                return httpx.Response(200, json=versions)

            if path == "/v2/project/litho001":
                return httpx.Response(
                    200,
                    json={
                        "id": "litho001",
                        "slug": "lithostitched-dp",
                        "title": "Lithostitched DP",
                        "description": "Worldgen library datapack",
                        "project_type": "datapack",
                        "downloads": 4000000,
                    },
                )
            if path == "/v2/project/litho001/version":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "mr-litho-v1",
                            "version_number": "1.0.0",
                            "version_type": "release",
                            "date_published": "2026-01-01T00:00:00Z",
                            "game_versions": ["1.21.4"],
                            "loaders": ["datapack"],
                            "dependencies": [],
                            "files": [
                                {
                                    "filename": "Lithostitched_dp_1.0.zip",
                                    "primary": True,
                                    "size": len(self.zips["Lithostitched_dp_1.0.zip"]),
                                    "url": "https://cdn.modrinth.com/data/litho001/Lithostitched_dp_1.0.zip",
                                    "hashes": self._mr_hashes("Lithostitched_dp_1.0.zip"),
                                }
                            ],
                        }
                    ],
                )

            if path == "/v2/project/broken01":
                return httpx.Response(
                    200,
                    json={
                        "id": "broken01",
                        "slug": "broken-dp",
                        "title": "Broken Datapack",
                        "description": "Missing pack.mcmeta",
                        "project_type": "datapack",
                        "downloads": 10,
                    },
                )
            if path == "/v2/project/broken01/version":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "mr-broken-v1",
                            "version_number": "1.0.0",
                            "version_type": "release",
                            "date_published": "2026-01-01T00:00:00Z",
                            "game_versions": ["1.21.4"],
                            "loaders": ["datapack"],
                            "dependencies": [],
                            "files": [
                                {
                                    "filename": "broken-no-meta.zip",
                                    "primary": True,
                                    "size": len(self.zips["broken-no-meta.zip"]),
                                    "url": "https://cdn.modrinth.com/data/broken01/broken-no-meta.zip",
                                    "hashes": self._mr_hashes("broken-no-meta.zip"),
                                }
                            ],
                        }
                    ],
                )

        if host == "api.curseforge.com":
            if request.headers.get("x-api-key") != "cf-secret-key":
                return httpx.Response(403, json={"error": "forbidden"})
            if path == "/v1/mods/search":
                assert request.url.params.get("classId") == "6945"
                assert "modLoaderType" not in request.url.params
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 555001,
                                "classId": 6945,
                                "slug": "cf-veinminer",
                                "name": "CF Veinminer",
                                "summary": "Veinminer datapack",
                                "downloadCount": 50000,
                                "authors": [{"name": "CFAuthor"}],
                                "links": {
                                    "websiteUrl": "https://www.curseforge.com/minecraft/data-packs/cf-veinminer"
                                },
                                "dateModified": "2026-01-03T00:00:00Z",
                            }
                        ],
                        "pagination": {"totalCount": 1},
                    },
                )
            if path == "/v1/mods/555001":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 555001,
                            "classId": 6945,
                            "slug": "cf-veinminer",
                            "name": "CF Veinminer",
                            "summary": "Veinminer datapack",
                            "downloadCount": 50000,
                            "authors": [{"name": "CFAuthor"}],
                        }
                    },
                )
            if path == "/v1/mods/555001/files":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 9001,
                                "displayName": "1.0.0",
                                "fileName": "cf-veinminer-1.0.zip",
                                "fileLength": len(self.zips["cf-veinminer-1.0.zip"]),
                                "releaseType": 1,
                                "fileDate": "2026-01-03T00:00:00Z",
                                "isAvailable": True,
                                "downloadUrl": "https://edge.forgecdn.net/files/9001/cf-veinminer-1.0.zip",
                                "hashes": self._cf_hashes("cf-veinminer-1.0.zip"),
                                "gameVersions": ["1.21.4"],
                                "dependencies": [
                                    {"modId": 555002, "relationType": 3},
                                    {"modId": 555999, "relationType": 3},
                                ],
                            }
                        ]
                    },
                )
            if path == "/v1/mods/555002":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 555002,
                            "classId": 6945,
                            "slug": "cf-lib",
                            "name": "CF Lib Datapack",
                            "summary": "Shared lib datapack",
                            "downloadCount": 20000,
                        }
                    },
                )
            if path == "/v1/mods/555002/files":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 9002,
                                "displayName": "1.0.0",
                                "fileName": "cf-lib-1.0.zip",
                                "fileLength": len(self.zips["cf-lib-1.0.zip"]),
                                "releaseType": 1,
                                "fileDate": "2026-01-03T00:00:00Z",
                                "isAvailable": not self.block_cf_dep,
                                "downloadUrl": (
                                    None
                                    if self.block_cf_dep
                                    else "https://edge.forgecdn.net/files/9002/cf-lib-1.0.zip"
                                ),
                                "hashes": self._cf_hashes("cf-lib-1.0.zip"),
                                "gameVersions": ["1.21.4"],
                                "dependencies": [],
                            }
                        ]
                    },
                )
            if path == "/v1/mods/555999/files":
                return httpx.Response(200, json={"data": []})
            if path == "/v1/mods/555999":
                # Regular mod (classId=6) referenced by datapack -> must not be downloaded as .jar
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 555999,
                            "classId": 6,
                            "slug": "some-mod",
                            "name": "Some Regular Mod",
                            "summary": "Mod",
                            "downloadCount": 1000,
                        }
                    },
                )

        return httpx.Response(404)


def _make_app(
    tmp_settings: Settings,
    upstream: _FakeDatapackUpstream,
) -> tuple[Any, FakeServerProvider, Settings]:
    provider = FakeServerProvider()
    catalog = DatapacksCatalogService(
        transport=httpx.MockTransport(upstream.handler),
        search_ttl_seconds=0.0,
        detail_ttl_seconds=0.0,
        update_ttl_seconds=0.0,
    )
    version_catalog = VersionCatalogService(
        transport=httpx.MockTransport(lambda _r: httpx.Response(200, json={}))
    )
    app = create_app(
        settings=tmp_settings,
        provider=provider,
        rate_limiter=AuthRateLimiter(),
        version_catalog=version_catalog,
        datapacks_catalog=catalog,
    )
    return app, provider, tmp_settings


def test_datapacks_all_server_types_and_latest_guard(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeDatapackUpstream()
    app, _provider, _settings = _make_app(tmp_settings, upstream)

    with TestClient(app) as client:
        headers = _setup_and_csrf(client, caplog)
        vanilla = _create_server(client, headers, name="Vanilla", mc_type="VANILLA")
        paper = _create_server(client, headers, name="Paper", mc_type="PAPER")
        latest = _create_server(
            client, headers, name="Latest", mc_type="VANILLA", mc_version="LATEST"
        )

        for srv in (vanilla, paper):
            resp = client.get(f"/api/servers/{srv['id']}/datapacks")
            assert resp.status_code == 200
            body = resp.json()
            assert body["world_name"] == "world"
            assert body["world_exists"] is False
            assert body["version_unresolved"] is False

        # GET on Latest works (returns empty list, version_unresolved=True), search blocked
        latest_list = client.get(f"/api/servers/{latest['id']}/datapacks")
        assert latest_list.status_code == 200
        assert latest_list.json()["version_unresolved"] is True

        latest_search = client.get(
            f"/api/servers/{latest['id']}/datapacks/search?platform=modrinth"
        )
        assert latest_search.status_code == 409
        assert latest_search.json()["error_code"] == "datapacks.version_unresolved"


def test_datapacks_install_toggle_update_remove_and_pack_mcmeta_guard(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeDatapackUpstream()
    app, _provider, _settings = _make_app(tmp_settings, upstream)
    tmp_path = tmp_settings.data_dir

    with TestClient(app) as client:
        headers = _setup_and_csrf(client, caplog)
        vanilla = _create_server(client, headers, name="Vanilla DP", mc_type="VANILLA")
        sid = vanilla["id"]

        # Before install: world directory is not created by GET
        assert not (tmp_path / "servers" / sid / "world").exists()

        # Search Modrinth (Hybrid project_type="mod" works!)
        search_resp = client.get(f"/api/servers/{sid}/datapacks/search?platform=modrinth")
        assert search_resp.status_code == 200
        assert len(search_resp.json()["items"]) == 2

        # Plan Terralith (pulls Lithostitched DP as required dependency)
        plan_resp = client.post(
            f"/api/servers/{sid}/datapacks/plan",
            headers=headers,
            json={"platform": "modrinth", "project_id": "8oi3bsk5"},
        )
        assert plan_resp.status_code == 200
        plan = plan_resp.json()
        assert plan["can_install"] is True
        assert len(plan["dependencies"]) == 1
        assert plan["dependencies"][0]["project_id"] == "litho001"

        # Install Terralith + required dependency directly into world/datapacks/
        install_resp = client.post(
            f"/api/servers/{sid}/datapacks/install",
            headers=headers,
            json={"platform": "modrinth", "project_id": "8oi3bsk5"},
        )
        assert install_resp.status_code == 201, install_resp.text
        installed = install_resp.json()["installed"]
        assert len(installed) == 2
        terralith_id = next(item["id"] for item in installed if item["project_id"] == "8oi3bsk5")
        litho_id = next(item["id"] for item in installed if item["project_id"] == "litho001")

        dp_dir = tmp_path / "servers" / sid / "world" / "datapacks"
        assert (dp_dir / "Terralith_v2.5.8.zip").is_file()
        assert (dp_dir / "Lithostitched_dp_1.0.zip").is_file()

        # world_exists remains False until level.dat exists
        list_before_start = client.get(f"/api/servers/{sid}/datapacks").json()
        assert list_before_start["world_exists"] is False
        (tmp_path / "servers" / sid / "world" / "level.dat").write_bytes(b"fake-nbt")
        list_after_start = client.get(f"/api/servers/{sid}/datapacks").json()
        assert list_after_start["world_exists"] is True

        # Missing pack.mcmeta is rejected cleanly with no leftover files
        bad_install = client.post(
            f"/api/servers/{sid}/datapacks/install",
            headers=headers,
            json={"platform": "modrinth", "project_id": "broken01"},
        )
        assert bad_install.status_code == 502
        assert bad_install.json()["error_code"] == "datapacks.download_failed"
        assert not (dp_dir / "broken-no-meta.zip").exists()
        assert not any(p.name.startswith(".voxelpod-datapack.tmp.") for p in dp_dir.iterdir())

        # Reverse-dependency guard when disabling Lithostitched DP
        blocked_toggle = client.patch(
            f"/api/servers/{sid}/datapacks/toggle",
            headers=headers,
            json={"datapack_id": litho_id, "enabled": False, "force": False},
        )
        assert blocked_toggle.status_code == 409
        assert blocked_toggle.json()["error_code"] == "datapacks.dependents_present"

        # Disable Terralith, then update Terralith (preserves .disabled state!)
        disable_terralith = client.patch(
            f"/api/servers/{sid}/datapacks/toggle",
            headers=headers,
            json={"datapack_id": terralith_id, "enabled": False},
        )
        assert disable_terralith.status_code == 200
        assert (dp_dir / "Terralith_v2.5.8.zip.disabled").is_file()

        upstream.terralith_updated = True
        check_resp = client.post(
            f"/api/servers/{sid}/datapacks/check-updates",
            headers=headers,
        )
        assert check_resp.status_code == 200
        assert len(check_resp.json()["updates"]) == 1

        update_resp = client.post(
            f"/api/servers/{sid}/datapacks/{terralith_id}/update",
            headers=headers,
            json={},
        )
        assert update_resp.status_code == 200
        assert update_resp.json()["version_name"] == "2.5.9"
        assert update_resp.json()["enabled"] is False
        assert (dp_dir / "Terralith_v2.5.9.zip.disabled").is_file()
        assert not (dp_dir / "Terralith_v2.5.8.zip.disabled").exists()

        # Remove Terralith, then Lithostitched DP
        del_t = client.delete(
            f"/api/servers/{sid}/datapacks?datapack_id={terralith_id}",
            headers=headers,
        )
        assert del_t.status_code == 204
        del_l = client.delete(
            f"/api/servers/{sid}/datapacks?datapack_id={litho_id}",
            headers=headers,
        )
        assert del_l.status_code == 204
        assert not (dp_dir / "Terralith_v2.5.9.zip.disabled").exists()
        assert not (dp_dir / "Lithostitched_dp_1.0.zip").exists()

        # Audit log recorded datapacks events
        audit_resp = client.get("/api/audit?category=datapacks")
        assert audit_resp.status_code == 200
        assert audit_resp.json()["total"] >= 4


def test_datapacks_unmanaged_archives_directories_world_switch_and_security(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeDatapackUpstream()
    app, _provider, _settings = _make_app(tmp_settings, upstream)
    tmp_path = tmp_settings.data_dir

    with TestClient(app) as client:
        headers = _setup_and_csrf(client, caplog)
        srv = _create_server(client, headers, name="World Switch", mc_type="PAPER")
        sid = srv["id"]
        server_dir = tmp_path / "servers" / sid
        server_dir.mkdir(parents=True, exist_ok=True)

        # Set custom level-name
        (server_dir / "server.properties").write_text("level-name=survival_map\n", encoding="utf-8")
        dp_dir = server_dir / "survival_map" / "datapacks"
        dp_dir.mkdir(parents=True)
        (dp_dir / "manual.zip").write_bytes(_datapack_zip_bytes("manual"))

        # Create an unpacked folder datapack with pack.mcmeta
        folder_dp = dp_dir / "unpacked_pack"
        folder_dp.mkdir()
        (folder_dp / "pack.mcmeta").write_text('{"pack":{"pack_format":61}}', encoding="utf-8")

        listing = client.get(f"/api/servers/{sid}/datapacks").json()
        assert listing["world_name"] == "survival_map"
        assert len(listing["datapacks"]) == 2
        archive_entry = next(d for d in listing["datapacks"] if d["filename"] == "manual.zip")
        dir_entry = next(d for d in listing["datapacks"] if d["filename"] == "unpacked_pack")
        assert archive_entry["entry_type"] == "archive"
        assert archive_entry["can_toggle"] is True
        assert dir_entry["entry_type"] == "directory"
        assert dir_entry["can_toggle"] is False

        # Toggling directory datapack must fail with validation error
        dir_toggle = client.patch(
            f"/api/servers/{sid}/datapacks/toggle",
            headers=headers,
            json={"filename": "unpacked_pack", "enabled": False},
        )
        assert dir_toggle.status_code == 400
        assert dir_toggle.json()["error_code"] == "datapacks.validation_error"

        # Toggle unmanaged .zip works, removing directory works
        ok_toggle = client.patch(
            f"/api/servers/{sid}/datapacks/toggle",
            headers=headers,
            json={"filename": "manual.zip", "enabled": False},
        )
        assert ok_toggle.status_code == 200
        assert (dp_dir / "manual.zip.disabled").is_file()

        del_dir = client.delete(
            f"/api/servers/{sid}/datapacks?filename=unpacked_pack",
            headers=headers,
        )
        assert del_dir.status_code == 204
        assert not folder_dp.exists()

        # Unsafe level-name traversal is rejected with 400 datapacks.invalid_world
        (server_dir / "server.properties").write_text("level-name=../etc\n", encoding="utf-8")
        bad_world = client.get(f"/api/servers/{sid}/datapacks")
        assert bad_world.status_code == 400
        assert bad_world.json()["error_code"] == "datapacks.invalid_world"

        # Restore safe level-name and verify running server read-only guard
        (server_dir / "server.properties").write_text("level-name=survival_map\n", encoding="utf-8")
        start_resp = client.post(f"/api/servers/{sid}/start", headers=headers)
        assert start_resp.status_code == 200

        ro_toggle = client.patch(
            f"/api/servers/{sid}/datapacks/toggle",
            headers=headers,
            json={"filename": "manual.zip", "enabled": True},
        )
        assert ro_toggle.status_code == 409
        assert ro_toggle.json()["error_code"] == "datapacks.server_must_be_stopped"


def test_datapacks_curseforge_and_distribution_blocked(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeDatapackUpstream()
    app, _provider, _settings = _make_app(tmp_settings, upstream)
    tmp_path = tmp_settings.data_dir

    with TestClient(app) as client:
        headers = _setup_and_csrf(client, caplog)
        srv = _create_server(client, headers, name="CF Server", mc_type="VANILLA")
        sid = srv["id"]

        # Without API key -> 400 datapacks.api_key_missing
        no_key = client.get(f"/api/servers/{sid}/datapacks/search?platform=curseforge")
        assert no_key.status_code == 400
        assert no_key.json()["error_code"] == "datapacks.api_key_missing"

        # Configure CF API key in DB
        import asyncio

        async def _store_key() -> None:
            async with app.state.session_factory() as db:
                await set_encrypted_secret(
                    db,
                    app.state.cipher,
                    CURSEFORGE_API_KEY_SECRET,
                    "cf-secret-key",
                )
                await db.commit()

        asyncio.run(_store_key())

        search_cf = client.get(f"/api/servers/{sid}/datapacks/search?platform=curseforge")
        assert search_cf.status_code == 200
        assert search_cf.json()["items"][0]["project_id"] == "555001"

        # Blocked dependency prevents install
        upstream.block_cf_dep = True
        blocked_plan = client.post(
            f"/api/servers/{sid}/datapacks/plan",
            headers=headers,
            json={"platform": "curseforge", "project_id": "555001"},
        )
        assert blocked_plan.status_code == 200
        assert blocked_plan.json()["can_install"] is False
        assert len(blocked_plan.json()["blocked_items"]) == 1

        blocked_install = client.post(
            f"/api/servers/{sid}/datapacks/install",
            headers=headers,
            json={"platform": "curseforge", "project_id": "555001"},
        )
        assert blocked_install.status_code == 409
        assert blocked_install.json()["error_code"] == "datapacks.distribution_blocked"

        # Unblock and install cleanly (non-datapack modId=555999 is demoted to optional hint)
        upstream.block_cf_dep = False
        ok_install = client.post(
            f"/api/servers/{sid}/datapacks/install",
            headers=headers,
            json={"platform": "curseforge", "project_id": "555001"},
        )
        assert ok_install.status_code == 201
        assert len(ok_install.json()["installed"]) == 2
        dp_dir = tmp_path / "servers" / sid / "world" / "datapacks"
        assert (dp_dir / "cf-veinminer-1.0.zip").is_file()
        assert (dp_dir / "cf-lib-1.0.zip").is_file()


@pytest.mark.asyncio
async def test_reconciler_recovers_managing_datapacks_lock_and_temp_files(
    tmp_settings: Settings,
) -> None:
    settings = tmp_settings
    tmp_path = tmp_settings.data_dir
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    import asyncio

    from app.db.session import run_migrations
    from app.security.paths import ensure_data_directories

    ensure_data_directories(settings.data_dir)
    await asyncio.to_thread(run_migrations, settings.sync_database_url)
    cipher = SecretCipher(load_master_key(settings))
    provider = FakeServerProvider()

    dp_dir = tmp_path / "servers" / "srv_dp_recover" / "world" / "datapacks"
    dp_dir.mkdir(parents=True)
    stale_tmp = dp_dir / ".voxelpod-datapack.tmp.deadbeef"
    stale_tmp.write_bytes(b"partial")

    from datetime import UTC, datetime

    async with session_factory() as db:
        db.add(
            Server(
                id="srv_dp_recover",
                name="Recover DP",
                mc_type="VANILLA",
                mc_version="1.21.4",
                image="itzg/minecraft-server:latest",
                memory_mb=2048,
                host_port=25575,
                runtime_state="stopped",
                active_operation="managing_datapacks",
                operation_started_at=datetime.now(UTC),
                eula_accepted_at=datetime.now(UTC),
            )
        )
        await db.commit()

    await reconcile_servers(session_factory, provider, cipher, settings)

    assert not stale_tmp.exists()
    async with session_factory() as db:
        srv = await db.get(Server, "srv_dp_recover")
        assert srv is not None
        assert srv.active_operation == "none"
    await engine.dispose()


def test_datapacks_modpack_server_and_world_isolation(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeDatapackUpstream()
    app, _provider, _settings = _make_app(tmp_settings, upstream)

    with TestClient(app) as client:
        headers = _setup_and_csrf(client, caplog)
        srv = _create_server(client, headers, name="Modpack Server", mc_type="FABRIC")
        sid = srv["id"]

        # Simulate a modpack-managed server in DB: datapacks must still be available
        import asyncio

        async def _mark_modpack() -> None:
            async with app.state.session_factory() as db:
                row = await db.get(Server, sid)
                assert row is not None
                row.modpack_platform = "modrinth"
                row.modpack_project_id = "pack123"
                await db.commit()

        asyncio.run(_mark_modpack())

        install_resp = client.post(
            f"/api/servers/{sid}/datapacks/install",
            headers=headers,
            json={"platform": "modrinth", "project_id": "litho001"},
        )
        assert install_resp.status_code == 201
        assert len(install_resp.json()["installed"]) == 1

        # Switch level-name to second_world -> isolated empty list
        server_dir = tmp_settings.data_dir / "servers" / sid
        (server_dir / "server.properties").write_text("level-name=second_world\n", encoding="utf-8")
        second_list = client.get(f"/api/servers/{sid}/datapacks").json()
        assert second_list["world_name"] == "second_world"
        assert second_list["datapacks"] == []

        # Switch back to world -> managed datapack is still tracked & intact
        (server_dir / "server.properties").write_text("level-name=world\n", encoding="utf-8")
        first_list = client.get(f"/api/servers/{sid}/datapacks").json()
        assert first_list["world_name"] == "world"
        assert len(first_list["datapacks"]) == 1
        assert first_list["datapacks"][0]["kind"] == "managed"
        assert first_list["datapacks"][0]["project_id"] == "litho001"
