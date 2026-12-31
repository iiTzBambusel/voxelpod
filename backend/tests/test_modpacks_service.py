"""Unit tests for ModpackHubService (Modrinth, CurseForge, FTB, caching, security)."""

from __future__ import annotations

import json

import httpx
import pytest

from app.schemas.server import VersionCatalogResponse
from app.services.modpacks import (
    ModpackApiKeyMissingError,
    ModpackAuthError,
    ModpackHubService,
    ModpackValidationError,
    recommend_java_image,
    resolve_mc_version_filter,
    sanitize_https_url,
)


def test_sanitize_https_url_and_recommend_java_image() -> None:
    assert sanitize_https_url("https://cdn.modrinth.com/icon.png") == (
        "https://cdn.modrinth.com/icon.png"
    )
    assert sanitize_https_url("http://insecure.example/icon.png") is None
    assert sanitize_https_url("javascript:alert(1)") is None
    assert sanitize_https_url("data:image/png;base64,AAAA") is None
    assert sanitize_https_url(None) is None

    assert recommend_java_image("1.12.2") == "itzg/minecraft-server:java8"
    assert recommend_java_image("1.16.5") == "itzg/minecraft-server:java8"
    assert recommend_java_image("1.20.1") == "itzg/minecraft-server:java17"
    assert recommend_java_image("1.21.1") == "itzg/minecraft-server:java21"
    assert recommend_java_image("26.3") == "itzg/minecraft-server:latest"
    assert recommend_java_image("1.21.1", java_major=8) == "itzg/minecraft-server:java8"
    assert recommend_java_image("1.12.2", java_major=17) == "itzg/minecraft-server:java17"


async def test_modrinth_search_server_facet_and_detail_caching() -> None:
    calls: list[str] = []

    def handler(request: httpx.Request) -> httpx.Response:
        calls.append(f"{request.url.host}{request.url.path}")
        if request.url.path == "/v2/search":
            facets = json.loads(request.url.params["facets"])
            assert ["project_type:modpack"] in facets
            assert ["server_side:required", "server_side:optional"] in facets
            return httpx.Response(
                200,
                json={
                    "total_hits": 1,
                    "hits": [
                        {
                            "project_id": "abc123",
                            "slug": "cobblemon-fabric",
                            "title": "Cobblemon Official",
                            "description": "Pokemon in Minecraft",
                            "author": "Cobble",
                            "downloads": 150000,
                            "icon_url": "javascript:alert(1)",
                            "versions": ["1.21.1"],
                            "categories": ["fabric", "adventure"],
                            "date_modified": "2026-12-01T10:00:00Z",
                        }
                    ],
                },
            )
        if request.url.path == "/v2/project/abc123":
            return httpx.Response(
                200,
                json={
                    "id": "abc123",
                    "slug": "cobblemon-fabric",
                    "title": "Cobblemon Official",
                    "description": "Pokemon in Minecraft",
                    "icon_url": "https://cdn.modrinth.com/cobble.png",
                    "downloads": 150000,
                    "game_versions": ["1.21.1"],
                    "loaders": ["fabric"],
                },
            )
        if request.url.path == "/v2/project/abc123/version":
            return httpx.Response(
                200,
                json=[
                    {
                        "id": "ver_1",
                        "version_number": "1.6.0",
                        "version_type": "release",
                        "game_versions": ["1.21.1"],
                        "loaders": ["fabric"],
                        "date_published": "2026-12-01T10:00:00Z",
                    }
                ],
            )
        return httpx.Response(404)

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    try:
        res1 = await hub.search(platform="modrinth", query="cobble")
        res2 = await hub.search(platform="modrinth", query="cobble")
        assert len(res1.items) == 1
        assert res1.items[0].icon_url is None  # javascript: sanitized away
        assert res1 == res2
        assert calls.count("api.modrinth.com/v2/search") == 1  # served from TTL cache

        detail = await hub.get_detail("modrinth", "abc123")
        assert detail.recommended_java_image == "itzg/minecraft-server:java21"
        assert detail.latest_version is not None
        assert detail.latest_version.version_id == "ver_1"
    finally:
        await hub.aclose()


async def test_curseforge_search_files_and_auth_handling() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert request.headers.get("x-api-key") == "cf-valid-key"
        if request.url.path == "/v1/games/432":
            return httpx.Response(200, json={"data": {"id": 432}})
        if request.url.path == "/v1/mods/search":
            assert request.url.params["gameId"] == "432"
            assert request.url.params["classId"] == "4471"
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 925200,
                            "slug": "all-the-mods-10",
                            "name": "All the Mods 10",
                            "summary": "Kitchen sink pack",
                            "authors": [{"name": "ATMTeam"}],
                            "logo": {"thumbnailUrl": "https://media.forgecdn.net/atm10.png"},
                            "links": {
                                "websiteUrl": "https://www.curseforge.com/minecraft/modpacks/atm10"
                            },
                            "downloadCount": 2500000,
                            "latestFilesIndexes": [{"gameVersion": "1.21.1"}],
                            "dateModified": "2026-12-10T00:00:00Z",
                        }
                    ],
                    "pagination": {"totalCount": 1},
                },
            )
        if request.url.path == "/v1/mods/925200":
            return httpx.Response(
                200,
                json={
                    "data": {
                        "id": 925200,
                        "slug": "all-the-mods-10",
                        "name": "All the Mods 10",
                        "summary": "Kitchen sink pack",
                    }
                },
            )
        if request.url.path == "/v1/mods/925200/files":
            return httpx.Response(
                200,
                json={
                    "data": [
                        {
                            "id": 5990001,
                            "displayName": "ATM10-2.15",
                            "releaseType": 1,
                            "gameVersions": ["1.21.1", "NeoForge"],
                            "fileDate": "2026-12-10T00:00:00Z",
                        }
                    ]
                },
            )
        return httpx.Response(404)

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ModpackApiKeyMissingError):
            await hub.search(platform="curseforge", query="atm10", cf_api_key=None)

        await hub.validate_curseforge_key("cf-valid-key")
        res = await hub.search(platform="curseforge", query="atm10", cf_api_key="cf-valid-key")
        assert res.items[0].slug == "all-the-mods-10"
        detail = await hub.get_detail("curseforge", "925200", cf_api_key="cf-valid-key")
        assert detail.versions[0].version_id == "5990001"
        assert detail.loaders == ["neoforge"]
    finally:
        await hub.aclose()


async def test_curseforge_invalid_key_raises_auth_error() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(403, json={"error": "Forbidden"})

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    try:
        with pytest.raises(ModpackAuthError):
            await hub.validate_curseforge_key("bad-key-12345")
    finally:
        await hub.aclose()


async def test_ftb_search_resolves_pack_ids_and_recommendations() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        assert "VoxelPod/" in request.headers.get("User-Agent", "")
        if request.url.path == "/v1/modpacks/public/modpack/popular/plays/40":
            return httpx.Response(200, json={"packs": [125]})
        if request.url.path == "/v1/modpacks/public/modpack/125":
            return httpx.Response(
                200,
                json={
                    "status": "success",
                    "id": 125,
                    "slug": "ftb-evolution",
                    "name": "FTB Evolution",
                    "synopsis": "Tech and magic pack",
                    "installs": 496794,
                    "authors": [{"name": "FTB Team"}],
                    "art": [{"type": "square", "url": "https://cdn.feed-the-beast.com/evo.png"}],
                    "versions": [
                        {
                            "id": 100653,
                            "name": "1.49.0",
                            "type": "release",
                            "released": 1795711202,
                            "private": False,
                            "specs": {"minimum": 6144, "recommended": 8192},
                            "targets": [
                                {"type": "game", "name": "minecraft", "version": "1.21.1"},
                                {"type": "modloader", "name": "neoforge", "version": "21.1.265"},
                                {"type": "runtime", "name": "java", "version": "21.0.4+7-LTS"},
                            ],
                        }
                    ],
                },
            )
        return httpx.Response(404)

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    try:
        res = await hub.search(platform="ftb")
        assert res.total == 1
        assert res.items[0].name == "FTB Evolution"
        assert res.items[0].loaders == ["neoforge"]

        detail = await hub.get_detail("ftb", "125")
        assert detail.recommended_memory_mb == 8192
        assert detail.memory_recommendation_source == "platform"
        assert detail.recommended_java_image == "itzg/minecraft-server:java21"

        with pytest.raises(ModpackValidationError):
            await hub.get_detail("ftb", "../etc/passwd")
    finally:
        await hub.aclose()


async def test_modrinth_defaults_to_6144_mb_with_default_source() -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v2/project/cobblemon":
            return httpx.Response(
                200,
                json={
                    "id": "abc",
                    "slug": "cobblemon",
                    "title": "Cobblemon",
                    "game_versions": ["1.21.1"],
                },
            )
        if request.url.path == "/v2/project/cobblemon/version":
            return httpx.Response(200, json=[])
        return httpx.Response(404)

    hub = ModpackHubService(transport=httpx.MockTransport(handler))
    try:
        detail = await hub.get_detail("modrinth", "cobblemon")
        assert detail.recommended_memory_mb == 6144
        assert detail.minimum_memory_mb is None
        assert detail.memory_recommendation_source == "default"
    finally:
        await hub.aclose()


def test_resolve_mc_version_filter_series_and_exact() -> None:
    catalog = ["26.4.1", "26.4", "26.3", "26.2", "26.1.2", "26.1.1", "26.1", "1.21.4", "1.21"]

    res_26 = resolve_mc_version_filter("26", catalog)
    assert res_26.is_series is True
    assert res_26.prefix == "26"
    assert res_26.versions == ("26.4.1", "26.4", "26.3", "26.2", "26.1.2", "26.1.1", "26.1")

    res_26_1 = resolve_mc_version_filter("26.1.*", catalog)
    assert res_26_1.is_series is True
    assert res_26_1.prefix == "26.1"
    assert res_26_1.versions == ("26.1.2", "26.1.1", "26.1")

    res_exact = resolve_mc_version_filter("26.1.2", catalog)
    assert res_exact.is_series is False
    assert res_exact.versions == ("26.1.2",)

    res_leaf = resolve_mc_version_filter("26.4.1", catalog)
    assert res_leaf.is_series is False
    assert res_leaf.versions == ("26.4.1",)


class _StubVersionCatalog:
    def __init__(self, versions: list[str]) -> None:
        self._versions = versions

    async def get_versions(self, mc_type: str) -> VersionCatalogResponse:
        return VersionCatalogResponse(
            mc_type="VANILLA",
            latest=self._versions[0] if self._versions else None,
            versions=self._versions,
            source="cache",
        )


async def test_series_filter_and_newest_sort_across_platforms() -> None:
    seen_requests: list[tuple[str, str, dict[str, str]]] = []
    catalog_versions = ["26.4.1", "26.4", "26.3", "26.2", "26.1.2", "26.1.1", "26.1"]

    def handler(request: httpx.Request) -> httpx.Response:
        seen_requests.append((request.url.host, request.url.path, dict(request.url.params)))
        if request.url.host == "api.modrinth.com" and request.url.path == "/v2/search":
            assert request.url.params["index"] == "newest"
            facets = json.loads(request.url.params["facets"])
            assert [f"versions:{v}" for v in catalog_versions] in facets
            return httpx.Response(200, json={"total_hits": 0, "hits": []})

        if request.url.host == "api.curseforge.com" and request.url.path == "/v1/mods/search":
            assert request.url.params["sortField"] == "11"
            assert "gameVersion" not in request.url.params
            assert json.loads(request.url.params["gameVersions"]) == [
                "26.4.1",
                "26.4",
                "26.3",
                "26.2",
            ]
            return httpx.Response(200, json={"data": [], "pagination": {"totalCount": 0}})

        if request.url.host == "api.feed-the-beast.com":
            if request.url.path == "/v1/modpacks/public/modpack/all":
                return httpx.Response(200, json={"packs": [200, 100]})
            if request.url.path == "/v1/modpacks/public/modpack/updated/40":
                return httpx.Response(200, json={"packs": [100]})
            if request.url.path == "/v1/modpacks/public/modpack/200":
                return httpx.Response(
                    200,
                    json={
                        "id": 200,
                        "name": "FTB New Pack",
                        "tags": [{"name": "neoforge"}],
                        "versions": [
                            {
                                "id": 1,
                                "name": "1.0.0",
                                "type": "release",
                                "released": 1735600000,
                                "targets": [
                                    {"type": "game", "name": "minecraft", "version": "26.1.2"}
                                ],
                            }
                        ],
                    },
                )
            if request.url.path == "/v1/modpacks/public/modpack/100":
                return httpx.Response(
                    200,
                    json={
                        "id": 100,
                        "name": "FTB Old Pack",
                        "tags": [{"name": "fabric"}],
                        "versions": [
                            {
                                "id": 1,
                                "name": "1.0.0",
                                "type": "release",
                                "released": 1700000000,
                                "targets": [
                                    {"type": "game", "name": "minecraft", "version": "1.20.1"}
                                ],
                            }
                        ],
                    },
                )
        return httpx.Response(404)

    hub = ModpackHubService(
        transport=httpx.MockTransport(handler),
        version_catalog=_StubVersionCatalog(catalog_versions),  # type: ignore[arg-type]
    )
    try:
        mr = await hub.search(platform="modrinth", mc_version="26", sort="newest")
        assert mr.resolved_mc_versions == catalog_versions
        assert mr.version_filter_truncated is False

        cf = await hub.search(
            platform="curseforge",
            mc_version="26.*",
            sort="newest",
            cf_api_key="cf-valid-key",
        )
        assert cf.resolved_mc_versions == ["26.4.1", "26.4", "26.3", "26.2"]
        assert cf.version_filter_truncated is True

        ftb_new = await hub.search(platform="ftb", mc_version="26", sort="newest")
        assert ftb_new.total == 1
        assert ftb_new.items[0].name == "FTB New Pack"
        assert ftb_new.version_filter_truncated is False

        ftb_upd = await hub.search(platform="ftb", sort="updated")
        assert ftb_upd.total == 1
        assert ftb_upd.items[0].name == "FTB Old Pack"
    finally:
        await hub.aclose()
