"""Unit and API tests for per-server mod browser, dependencies, updates, and management."""

from __future__ import annotations

import hashlib
import json
import logging
import re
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
from app.services.mods_catalog import ModsCatalogService
from app.services.reconciler import reconcile_servers
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, set_encrypted_secret
from app.services.versions import VersionCatalogService

BASE_HEADERS = {"Origin": "http://localhost:8000"}


def _jar_bytes(tag: str) -> bytes:
    return b"PK\x03\x04" + tag.encode("utf-8") * 4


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
    name: str = "Fabric Test",
    mc_type: str = "FABRIC",
    mc_version: str = "1.21.1",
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


class _FakeModUpstream:
    """In-memory Modrinth & CurseForge mock transport for deterministic mod tests."""

    def __init__(self) -> None:
        self.jars: dict[str, bytes] = {
            "sodium-1.0.jar": _jar_bytes("sodium-v1"),
            "sodium-2.0.jar": _jar_bytes("sodium-v2"),
            "fabric-api-1.0.jar": _jar_bytes("fabric-api-v1"),
            "cloth-config-1.0.jar": _jar_bytes("cloth-v1"),
            "cf-jei-1.0.jar": _jar_bytes("cf-jei-v1"),
            "cf-dep-1.0.jar": _jar_bytes("cf-dep-v1"),
        }
        self.block_cf_dep = False
        self.sodium_updated = False
        self.requests: list[tuple[str, str]] = []

    def _mr_hashes(self, filename: str) -> dict[str, str]:
        data = self.jars[filename]
        return {
            "sha512": hashlib.sha512(data).hexdigest(),
            "sha1": hashlib.sha1(data).hexdigest(),  # noqa: S324
        }

    def _cf_hashes(self, filename: str) -> list[dict[str, Any]]:
        data = self.jars[filename]
        return [
            {"algo": 1, "value": hashlib.sha1(data).hexdigest()},  # noqa: S324
            {"algo": 2, "value": hashlib.md5(data).hexdigest()},  # noqa: S324
        ]

    def handler(self, request: httpx.Request) -> httpx.Response:
        self.requests.append((request.method, str(request.url)))
        host = request.url.host or ""
        path = request.url.path

        if host == "cdn.modrinth.com":
            fname = path.rsplit("/", maxsplit=1)[-1]
            if fname in self.jars:
                return httpx.Response(
                    200,
                    content=self.jars[fname],
                    headers={"Content-Length": str(len(self.jars[fname]))},
                )
            return httpx.Response(404)

        if host == "mediafilez.forgecdn.net":
            fname = path.rsplit("/", maxsplit=1)[-1]
            if fname in self.jars:
                return httpx.Response(
                    200,
                    content=self.jars[fname],
                    headers={"Content-Length": str(len(self.jars[fname]))},
                )
            return httpx.Response(404)

        if host == "api.modrinth.com":
            if path == "/v2/search":
                facets = json.loads(request.url.params.get("facets", "[]"))
                include_client = not any("server_side:required" in group for group in facets)
                hits = [
                    {
                        "project_id": "AANobbMI",
                        "slug": "sodium",
                        "title": "Sodium",
                        "description": "Fast renderer",
                        "author": "jellysquid3",
                        "downloads": 5000000,
                        "server_side": "optional",
                        "client_side": "required",
                    }
                ]
                if include_client:
                    hits.append(
                        {
                            "project_id": "CLIENT01",
                            "slug": "iris",
                            "title": "Iris Shaders",
                            "description": "Client shaders",
                            "author": "coderbot",
                            "downloads": 2000000,
                            "server_side": "unsupported",
                            "client_side": "required",
                        }
                    )
                return httpx.Response(200, json={"hits": hits, "total_hits": len(hits)})

            if path == "/v2/project/AANobbMI":
                return httpx.Response(
                    200,
                    json={
                        "id": "AANobbMI",
                        "slug": "sodium",
                        "title": "Sodium",
                        "description": "Fast renderer",
                        "downloads": 5000000,
                        "server_side": "optional",
                        "client_side": "required",
                    },
                )
            if path == "/v2/project/AANobbMI/version":
                versions = []
                if self.sodium_updated:
                    versions.append(
                        {
                            "id": "ver_sod_2",
                            "version_number": "2.0.0",
                            "version_type": "release",
                            "date_published": "2026-12-28T00:00:00Z",
                            "files": [
                                {
                                    "filename": "sodium-2.0.jar",
                                    "url": "https://cdn.modrinth.com/data/AANobbMI/versions/2/sodium-2.0.jar",
                                    "primary": True,
                                    "size": len(self.jars["sodium-2.0.jar"]),
                                    "hashes": self._mr_hashes("sodium-2.0.jar"),
                                }
                            ],
                            "dependencies": [
                                {"project_id": "P7dR8mSH", "dependency_type": "required"}
                            ],
                        }
                    )
                versions.append(
                    {
                        "id": "ver_sod_1",
                        "version_number": "1.0.0",
                        "version_type": "release",
                        "date_published": "2026-12-20T00:00:00Z",
                        "files": [
                            {
                                "filename": "sodium-1.0.jar",
                                "url": "https://cdn.modrinth.com/data/AANobbMI/versions/1/sodium-1.0.jar",
                                "primary": True,
                                "size": len(self.jars["sodium-1.0.jar"]),
                                "hashes": self._mr_hashes("sodium-1.0.jar"),
                            }
                        ],
                        "dependencies": [
                            {"project_id": "P7dR8mSH", "dependency_type": "required"},
                            {"project_id": "OPTMOD01", "dependency_type": "optional"},
                        ],
                    }
                )
                return httpx.Response(200, json=versions)

            if path == "/v2/project/P7dR8mSH":
                return httpx.Response(
                    200,
                    json={
                        "id": "P7dR8mSH",
                        "slug": "fabric-api",
                        "title": "Fabric API",
                        "description": "Core hooks",
                        "downloads": 9000000,
                        "server_side": "required",
                        "client_side": "required",
                    },
                )
            if path == "/v2/project/P7dR8mSH/version":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "ver_fapi_1",
                            "version_number": "1.0.0",
                            "version_type": "release",
                            "date_published": "2026-12-19T00:00:00Z",
                            "files": [
                                {
                                    "filename": "fabric-api-1.0.jar",
                                    "url": "https://cdn.modrinth.com/data/P7dR8mSH/versions/1/fabric-api-1.0.jar",
                                    "primary": True,
                                    "size": len(self.jars["fabric-api-1.0.jar"]),
                                    "hashes": self._mr_hashes("fabric-api-1.0.jar"),
                                }
                            ],
                            "dependencies": [
                                {"project_id": "CLOTH001", "dependency_type": "required"}
                            ],
                        }
                    ],
                )

            if path == "/v2/project/CLOTH001":
                return httpx.Response(
                    200,
                    json={
                        "id": "CLOTH001",
                        "slug": "cloth-config",
                        "title": "Cloth Config",
                        "description": "Config lib",
                        "downloads": 3000000,
                        "server_side": "optional",
                        "client_side": "required",
                    },
                )
            if path == "/v2/project/CLOTH001/version":
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": "ver_cloth_1",
                            "version_number": "1.0.0",
                            "version_type": "release",
                            "files": [
                                {
                                    "filename": "cloth-config-1.0.jar",
                                    "url": "https://cdn.modrinth.com/data/CLOTH001/versions/1/cloth-config-1.0.jar",
                                    "primary": True,
                                    "size": len(self.jars["cloth-config-1.0.jar"]),
                                    "hashes": self._mr_hashes("cloth-config-1.0.jar"),
                                }
                            ],
                            "dependencies": [],
                        }
                    ],
                )

            if path in ("/v2/project/CYC_A", "/v2/project/CYC_B"):
                pid = path.rsplit("/", maxsplit=1)[-1]
                return httpx.Response(
                    200,
                    json={"id": pid, "slug": pid.lower(), "title": pid, "downloads": 10},
                )
            if path in ("/v2/project/CYC_A/version", "/v2/project/CYC_B/version"):
                pid = path.split("/")[-2]
                other = "CYC_B" if pid == "CYC_A" else "CYC_A"
                fname = "sodium-1.0.jar" if pid == "CYC_A" else "fabric-api-1.0.jar"
                return httpx.Response(
                    200,
                    json=[
                        {
                            "id": f"ver_{pid}",
                            "version_number": "1.0.0",
                            "version_type": "release",
                            "files": [
                                {
                                    "filename": fname,
                                    "url": f"https://cdn.modrinth.com/data/{pid}/versions/1/{fname}",
                                    "primary": True,
                                    "size": len(self.jars[fname]),
                                    "hashes": self._mr_hashes(fname),
                                }
                            ],
                            "dependencies": [{"project_id": other, "dependency_type": "required"}],
                        }
                    ],
                )

            if path.startswith("/v2/project/DEEP_"):
                parts = path.strip("/").split("/")
                pid = parts[2]
                level = int(pid.split("_")[1])
                if len(parts) == 3:
                    return httpx.Response(
                        200,
                        json={"id": pid, "slug": pid.lower(), "title": pid, "downloads": 10},
                    )
                if len(parts) == 4 and parts[3] == "version":
                    deps = (
                        [{"project_id": f"DEEP_{level + 1}", "dependency_type": "required"}]
                        if level < 5
                        else []
                    )
                    return httpx.Response(
                        200,
                        json=[
                            {
                                "id": f"ver_{pid}",
                                "version_number": "1.0.0",
                                "version_type": "release",
                                "files": [
                                    {
                                        "filename": "sodium-1.0.jar",
                                        "url": f"https://cdn.modrinth.com/data/{pid}/versions/1/sodium-1.0.jar",
                                        "primary": True,
                                        "size": len(self.jars["sodium-1.0.jar"]),
                                        "hashes": self._mr_hashes("sodium-1.0.jar"),
                                    }
                                ],
                                "dependencies": deps,
                            }
                        ],
                    )

            if path == "/v2/projects":
                return httpx.Response(
                    200,
                    json=[{"id": "OPTMOD01", "slug": "modmenu", "title": "Mod Menu"}],
                )

            if path == "/v2/version_files/update":
                body = json.loads(request.content.decode("utf-8"))
                sod_old_hash = hashlib.sha512(self.jars["sodium-1.0.jar"]).hexdigest()
                resp_map: dict[str, Any] = {}
                if self.sodium_updated and sod_old_hash in body.get("hashes", []):
                    resp_map[sod_old_hash] = {
                        "id": "ver_sod_2",
                        "version_number": "2.0.0",
                        "version_type": "release",
                        "date_published": "2026-12-28T00:00:00Z",
                        "files": [
                            {
                                "filename": "sodium-2.0.jar",
                                "url": "https://cdn.modrinth.com/data/AANobbMI/versions/2/sodium-2.0.jar",
                                "primary": True,
                                "size": len(self.jars["sodium-2.0.jar"]),
                                "hashes": self._mr_hashes("sodium-2.0.jar"),
                            }
                        ],
                        "dependencies": [],
                    }
                return httpx.Response(200, json=resp_map)

        if host == "api.curseforge.com":
            if path == "/v1/mods/search":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 238222,
                                "slug": "jei",
                                "name": "Just Enough Items",
                                "summary": "Recipe viewer",
                                "downloadCount": 1000000,
                                "allowModDistribution": True,
                                "authors": [{"name": "mezz"}],
                            }
                        ],
                        "pagination": {"totalCount": 1},
                    },
                )
            if path == "/v1/mods/238222":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 238222,
                            "slug": "jei",
                            "name": "Just Enough Items",
                            "summary": "Recipe viewer",
                            "downloadCount": 1000000,
                            "allowModDistribution": True,
                        }
                    },
                )
            if path == "/v1/mods/238222/files":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 5001,
                                "displayName": "jei-1.0",
                                "fileName": "cf-jei-1.0.jar",
                                "fileLength": len(self.jars["cf-jei-1.0.jar"]),
                                "downloadUrl": "https://mediafilez.forgecdn.net/files/5001/cf-jei-1.0.jar",
                                "hashes": self._cf_hashes("cf-jei-1.0.jar"),
                                "dependencies": [{"modId": 999001, "relationType": 3}],
                                "releaseType": 1,
                            }
                        ]
                    },
                )
            if path == "/v1/mods/999001":
                return httpx.Response(
                    200,
                    json={
                        "data": {
                            "id": 999001,
                            "slug": "cf-dep",
                            "name": "CF Core Dep",
                            "summary": "Core lib",
                            "downloadCount": 500000,
                            "allowModDistribution": not self.block_cf_dep,
                        }
                    },
                )
            if path == "/v1/mods/999001/files":
                return httpx.Response(
                    200,
                    json={
                        "data": [
                            {
                                "id": 6001,
                                "displayName": "cf-dep-1.0",
                                "fileName": "cf-dep-1.0.jar",
                                "fileLength": len(self.jars["cf-dep-1.0.jar"]),
                                "downloadUrl": (
                                    None
                                    if self.block_cf_dep
                                    else "https://mediafilez.forgecdn.net/files/6001/cf-dep-1.0.jar"
                                ),
                                "hashes": self._cf_hashes("cf-dep-1.0.jar"),
                                "dependencies": [],
                                "releaseType": 1,
                            }
                        ]
                    },
                )

        return httpx.Response(404)


def test_mod_eligibility_and_latest_guard(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeModUpstream()
    catalog = ModsCatalogService(transport=httpx.MockTransport(upstream.handler))
    offline_versions = VersionCatalogService(
        transport=httpx.MockTransport(lambda _req: httpx.Response(503))
    )
    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        rate_limiter=AuthRateLimiter(),
        version_catalog=offline_versions,
        mods_catalog=catalog,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        headers = _setup_and_csrf(client, caplog)
        vanilla = _create_server(client, headers, name="Vanilla", mc_type="VANILLA")
        latest_fabric = _create_server(
            client, headers, name="Latest Fabric", mc_type="FABRIC", mc_version="LATEST"
        )

        # Vanilla is not eligible
        v_list = client.get(f"/api/servers/{vanilla['id']}/mods")
        assert v_list.status_code == 200
        assert v_list.json()["eligible"] is False
        assert v_list.json()["ineligible_reason"] == "not_modloader"

        v_search = client.get(f"/api/servers/{vanilla['id']}/mods/search")
        assert v_search.status_code == 409
        assert v_search.json()["error_code"] == "mods.ineligible_server"

        v_toggle = client.patch(
            f"/api/servers/{vanilla['id']}/mods/toggle",
            headers=headers,
            json={"filename": "foo.jar", "enabled": False},
        )
        assert v_toggle.status_code == 409
        assert v_toggle.json()["error_code"] == "mods.ineligible_server"

        v_remove = client.delete(
            f"/api/servers/{vanilla['id']}/mods?filename=foo.jar",
            headers=headers,
        )
        assert v_remove.status_code == 409
        assert v_remove.json()["error_code"] == "mods.ineligible_server"

        # CurseForge search without API key: unresolved Latest still returns 409
        cf_no_key = client.get(
            f"/api/servers/{latest_fabric['id']}/mods/search?platform=curseforge"
        )
        assert cf_no_key.status_code == 409

        # Unresolved LATEST Fabric: list works, search blocked
        l_list = client.get(f"/api/servers/{latest_fabric['id']}/mods")
        assert l_list.status_code == 200
        assert l_list.json()["eligible"] is True
        assert l_list.json()["version_unresolved"] is True

        l_search = client.get(f"/api/servers/{latest_fabric['id']}/mods/search")
        assert l_search.status_code == 409
        assert l_search.json()["error_code"] == "mods.version_unresolved"


def test_modrinth_install_dependencies_toggle_update_remove_and_unmanaged(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeModUpstream()
    catalog = ModsCatalogService(transport=httpx.MockTransport(upstream.handler))
    provider = FakeServerProvider()
    app = create_app(
        settings=tmp_settings,
        provider=provider,
        rate_limiter=AuthRateLimiter(),
        mods_catalog=catalog,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        headers = _setup_and_csrf(client, caplog)
        srv = _create_server(
            client, headers, name="Fabric Main", mc_type="FABRIC", mc_version="1.21.1"
        )
        sid = srv["id"]
        mods_dir = tmp_settings.data_dir / "servers" / sid / "mods"
        mods_dir.mkdir(parents=True, exist_ok=True)

        # Place an unmanaged jar and a hidden file
        (mods_dir / "manual-mod.jar").write_bytes(_jar_bytes("manual"))
        (mods_dir / ".hidden.jar").write_bytes(_jar_bytes("hidden"))

        # Search hides client-only by default, shows when toggled
        s1 = client.get(f"/api/servers/{sid}/mods/search?platform=modrinth")
        assert s1.status_code == 200
        assert [i["slug"] for i in s1.json()["items"]] == ["sodium"]

        s2 = client.get(
            f"/api/servers/{sid}/mods/search?platform=modrinth&include_client_only=true"
        )
        assert s2.status_code == 200
        assert [i["slug"] for i in s2.json()["items"]] == ["sodium", "iris"]

        # Plan resolves nested dependencies (Sodium -> Fabric API -> Cloth Config)
        plan_resp = client.post(
            f"/api/servers/{sid}/mods/plan",
            headers=headers,
            json={"platform": "modrinth", "project_id": "AANobbMI"},
        )
        assert plan_resp.status_code == 200
        plan = plan_resp.json()
        assert plan["can_install"] is True
        assert [d["slug"] for d in plan["dependencies"]] == ["fabric-api", "cloth-config"]
        assert [o["name"] for o in plan["optional_dependencies"]] == ["Mod Menu"]

        # Install Sodium + both dependencies
        inst_resp = client.post(
            f"/api/servers/{sid}/mods/install",
            headers=headers,
            json={"platform": "modrinth", "project_id": "AANobbMI"},
        )
        assert inst_resp.status_code == 201, inst_resp.text
        assert len(inst_resp.json()["installed"]) == 3
        assert (mods_dir / "sodium-1.0.jar").is_file()
        assert (mods_dir / "fabric-api-1.0.jar").is_file()
        assert (mods_dir / "cloth-config-1.0.jar").is_file()

        # List shows 3 managed + 1 unmanaged (hidden ignored)
        listed = client.get(f"/api/servers/{sid}/mods").json()["mods"]
        assert len(listed) == 4
        managed_by_slug = {m["slug"]: m for m in listed if m["kind"] == "managed"}
        unmanaged = [m for m in listed if m["kind"] == "unmanaged"]
        assert len(unmanaged) == 1
        assert unmanaged[0]["filename"] == "manual-mod.jar"
        assert len(managed_by_slug["fabric-api"]["dependents"]) == 1

        # CurseForge search without API key returns 200 with curseforge_configured=False
        cf_no_key = client.get(f"/api/servers/{sid}/mods/search?platform=curseforge")
        assert cf_no_key.status_code == 200
        assert cf_no_key.json()["curseforge_configured"] is False
        assert cf_no_key.json()["items"] == []

        # Cyclic dependencies (CYC_A <-> CYC_B) resolve cleanly without infinite loop
        cyc_plan = client.post(
            f"/api/servers/{sid}/mods/plan",
            headers=headers,
            json={"platform": "modrinth", "project_id": "CYC_A"},
        )
        assert cyc_plan.status_code == 200
        assert [d["project_id"] for d in cyc_plan.json()["dependencies"]] == ["CYC_B"]

        # Dependency depth > 3 returns 422 mods.dependency_limit
        deep_plan = client.post(
            f"/api/servers/{sid}/mods/plan",
            headers=headers,
            json={"platform": "modrinth", "project_id": "DEEP_0"},
        )
        assert deep_plan.status_code == 422
        assert deep_plan.json()["error_code"] == "mods.dependency_limit"

        # Disabling Fabric API without force returns 409 mods.dependents_present
        fapi_id = managed_by_slug["fabric-api"]["id"]
        tog_blocked = client.patch(
            f"/api/servers/{sid}/mods/toggle",
            headers=headers,
            json={"mod_id": fapi_id, "enabled": False, "force": False},
        )
        assert tog_blocked.status_code == 409
        assert tog_blocked.json()["error_code"] == "mods.dependents_present"

        # Removing Fabric API without force returns 409 mods.dependents_present; force=true succeeds
        rem_blocked = client.delete(
            f"/api/servers/{sid}/mods?mod_id={fapi_id}",
            headers=headers,
        )
        assert rem_blocked.status_code == 409
        assert rem_blocked.json()["error_code"] == "mods.dependents_present"

        rem_forced = client.delete(
            f"/api/servers/{sid}/mods?mod_id={fapi_id}&force=true",
            headers=headers,
        )
        assert rem_forced.status_code == 204
        assert not (mods_dir / "fabric-api-1.0.jar").exists()

        # Unmanaged mod toggles and removes cleanly without dependency checks
        tog_unmanaged = client.patch(
            f"/api/servers/{sid}/mods/toggle",
            headers=headers,
            json={"filename": "manual-mod.jar", "enabled": False},
        )
        assert tog_unmanaged.status_code == 200
        assert tog_unmanaged.json()["disk_filename"] == "manual-mod.jar.disabled"
        assert (mods_dir / "manual-mod.jar.disabled").is_file()

        del_unmanaged = client.delete(
            f"/api/servers/{sid}/mods?filename=manual-mod.jar.disabled",
            headers=headers,
        )
        assert del_unmanaged.status_code == 204
        assert not (mods_dir / "manual-mod.jar.disabled").exists()

        # Disable Sodium, publish update 2.0.0, check-updates & update preserving disabled state
        sod_id = managed_by_slug["sodium"]["id"]
        tog_sod = client.patch(
            f"/api/servers/{sid}/mods/toggle",
            headers=headers,
            json={"mod_id": sod_id, "enabled": False},
        )
        assert tog_sod.status_code == 200
        assert (mods_dir / "sodium-1.0.jar.disabled").is_file()

        upstream.sodium_updated = True
        catalog.invalidate_platform("modrinth")
        chk = client.post(f"/api/servers/{sid}/mods/check-updates", headers=headers)
        assert chk.status_code == 200
        updates = chk.json()["updates"]
        assert len(updates) == 1
        assert updates[0]["latest_version_name"] == "2.0.0"

        upd = client.post(
            f"/api/servers/{sid}/mods/{sod_id}/update",
            headers=headers,
            json={},
        )
        assert upd.status_code == 200
        assert upd.json()["version_name"] == "2.0.0"
        assert upd.json()["enabled"] is False
        assert upd.json()["disk_filename"] == "sodium-2.0.jar.disabled"
        assert not (mods_dir / "sodium-1.0.jar.disabled").exists()
        assert (mods_dir / "sodium-2.0.jar.disabled").is_file()

        # Simulate rollback drift: overwrite cloth-config-1.0.jar on disk -> becomes unmanaged
        (mods_dir / "cloth-config-1.0.jar").write_bytes(_jar_bytes("older-backup-version"))
        after_drift = client.get(f"/api/servers/{sid}/mods").json()["mods"]
        cloth_entry = next(m for m in after_drift if m["filename"] == "cloth-config-1.0.jar")
        assert cloth_entry["kind"] == "unmanaged"

        # Read-only enforcement when server is running
        start_resp = client.post(f"/api/servers/{sid}/start", headers=headers)
        assert start_resp.status_code == 200
        denied = client.patch(
            f"/api/servers/{sid}/mods/toggle",
            headers=headers,
            json={"mod_id": sod_id, "enabled": True},
        )
        assert denied.status_code == 409
        assert denied.json()["error_code"] == "mods.server_must_be_stopped"

        # Audit log contains mods entries
        audit_resp = client.get(f"/api/audit?category=mods&server_id={sid}")
        assert audit_resp.status_code == 200
        actions = {row["action"] for row in audit_resp.json()["items"]}
        assert "mods.installed" in actions
        assert "mods.toggled" in actions
        assert "mods.updated" in actions
        assert "mods.removed" in actions
        assert "mods.action_denied" in actions


@pytest.mark.asyncio
async def test_curseforge_blocked_dependency_and_reconciler_cleanup(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    upstream = _FakeModUpstream()
    upstream.block_cf_dep = True
    catalog = ModsCatalogService(transport=httpx.MockTransport(upstream.handler))
    provider = FakeServerProvider()
    app = create_app(
        settings=tmp_settings,
        provider=provider,
        rate_limiter=AuthRateLimiter(),
        mods_catalog=catalog,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        # Insert CurseForge API key directly into app_secrets
        cipher = SecretCipher(load_master_key(tmp_settings))
        engine = create_db_engine(tmp_settings.database_url)
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            await set_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET, "cf-test-key")
            await db.commit()

        headers = _setup_and_csrf(client, caplog)

        srv = _create_server(client, headers, name="Forge CF", mc_type="FORGE", mc_version="1.20.1")
        sid = srv["id"]

        plan_resp = client.post(
            f"/api/servers/{sid}/mods/plan",
            headers=headers,
            json={"platform": "curseforge", "project_id": "238222"},
        )
        assert plan_resp.status_code == 200
        plan = plan_resp.json()
        assert plan["can_install"] is False
        assert len(plan["blocked_items"]) == 1
        assert plan["blocked_items"][0]["project_id"] == "999001"
        assert "curseforge.com" in plan["blocked_items"][0]["manual_download_url"]

        inst_resp = client.post(
            f"/api/servers/{sid}/mods/install",
            headers=headers,
            json={"platform": "curseforge", "project_id": "238222"},
        )
        assert inst_resp.status_code == 409
        assert inst_resp.json()["error_code"] == "mods.distribution_blocked"

        mods_dir = tmp_settings.data_dir / "servers" / sid / "mods"
        assert not mods_dir.exists() or list(mods_dir.iterdir()) == []  # noqa: ASYNC240

        # Simulate interrupted managing_mods operation + leftover temp file -> reconciler cleans up
        mods_dir.mkdir(parents=True, exist_ok=True)
        stale_tmp = mods_dir / ".voxelpod-mod.tmp.deadbeef"
        stale_tmp.write_bytes(b"partial")
        async with session_factory() as db:
            row = await db.get(Server, sid)
            assert row is not None
            row.active_operation = "managing_mods"
            await db.commit()

        await reconcile_servers(
            session_factory,
            provider,
            cipher,
            tmp_settings,
        )
        assert not stale_tmp.exists()
        async with session_factory() as db:
            row = await db.get(Server, sid)
            assert row is not None
            assert row.active_operation == "none"

        await engine.dispose()
