"""Unified async Modpack Hub client for Modrinth, CurseForge, and FTB."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any
from urllib.parse import urlparse

import httpx

from app import __version__
from app.providers.base import ModpackPlatform, ModpackSpec
from app.schemas.modpack import (
    DEFAULT_MODPACK_MEMORY_MB,
    MemoryRecommendationSource,
    ModpackDetailResponse,
    ModpackSearchResponse,
    ModpackSort,
    ModpackSummary,
    ModpackVersion,
)

if TYPE_CHECKING:
    from app.services.versions import VersionCatalogService

MODRINTH_API_BASE = "https://api.modrinth.com/v2"
CURSEFORGE_API_BASE = "https://api.curseforge.com/v1"
FTB_API_BASE = "https://api.feed-the-beast.com/v1/modpacks"

_MINECRAFT_GAME_ID = 432
_CF_MODPACKS_CLASS_ID = 4471
_CF_MODLOADER_MAP: dict[str, int] = {
    "forge": 1,
    "fabric": 4,
    "quilt": 5,
    "neoforge": 6,
}
_CF_SORT_FIELD_MAP: dict[ModpackSort, int] = {
    "downloads": 6,
    "updated": 3,
    "newest": 11,
    "relevance": 2,
}
_MC_VERSION_PREFIX_RE = re.compile(r"^(\d+)\.(\d+)(?:\.(\d+))?")
_SAFE_USER_AGENT = f"VoxelPod/{__version__} (+https://github.com/iiTzBambusel/voxelpod)"
_MODRINTH_MAX_VERSION_FACETS = 25
_CURSEFORGE_MAX_GAME_VERSIONS = 4


@dataclass(frozen=True, slots=True)
class ResolvedVersionFilter:
    """Resolved Minecraft version filter (exact version or series prefix)."""

    raw: str
    prefix: str | None
    versions: tuple[str, ...]
    is_series: bool


def resolve_mc_version_filter(
    raw_mc_version: str,
    catalog_versions: list[str],
) -> ResolvedVersionFilter:
    """Resolve an MC version filter into exact or series release versions."""
    cleaned = raw_mc_version.strip()
    explicit_wildcard = cleaned.endswith(".*")
    base = cleaned[:-2].strip() if explicit_wildcard else cleaned
    if not base:
        return ResolvedVersionFilter(raw=cleaned, prefix=None, versions=(), is_series=False)

    matches = [ver for ver in catalog_versions if ver == base or ver.startswith(f"{base}.")]
    if not explicit_wildcard and base in catalog_versions:
        has_children = any(ver.startswith(f"{base}.") for ver in catalog_versions)
        if not has_children:
            return ResolvedVersionFilter(
                raw=cleaned,
                prefix=None,
                versions=(base,),
                is_series=False,
            )

    if explicit_wildcard or len(matches) > 1:
        if matches:
            return ResolvedVersionFilter(
                raw=cleaned,
                prefix=base,
                versions=tuple(matches),
                is_series=True,
            )
        return ResolvedVersionFilter(
            raw=cleaned,
            prefix=base,
            versions=(base,),
            is_series=True,
        )

    if len(matches) == 1:
        return ResolvedVersionFilter(
            raw=cleaned,
            prefix=None,
            versions=(matches[0],),
            is_series=False,
        )

    return ResolvedVersionFilter(
        raw=cleaned,
        prefix=None,
        versions=(base,),
        is_series=False,
    )


class ModpackServiceError(RuntimeError):
    """Base error for Modpack Hub operations."""


class ModpackValidationError(ModpackServiceError):
    """Raised when modpack parameters or identifiers fail validation."""


class ModpackApiKeyMissingError(ModpackServiceError):
    """Raised when CurseForge is queried without a configured API key."""


class ModpackAuthError(ModpackServiceError):
    """Raised when CurseForge rejects the configured API key (401/403)."""


class ModpackNotFoundError(ModpackServiceError):
    """Raised when a requested modpack does not exist on the upstream platform."""


class ModpackUpstreamError(ModpackServiceError):
    """Raised when an upstream modpack API fails or times out."""


def sanitize_https_url(url: object) -> str | None:
    """Allow only clean https:// URLs with a valid hostname to prevent XSS/SSRF."""
    if not isinstance(url, str):
        return None
    cleaned = url.strip()
    if not cleaned or len(cleaned) > 1024:
        return None
    if any(ord(ch) < 32 or ch.isspace() for ch in cleaned):
        return None
    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https" or not parsed.netloc:
        return None
    return cleaned


def recommend_java_image(mc_version: str | None, java_major: int | None = None) -> str:
    """Select the best matching itzg/minecraft-server image tag for a modpack."""
    if java_major is not None:
        if java_major <= 8:
            return "itzg/minecraft-server:java8"
        if java_major <= 17:
            return "itzg/minecraft-server:java17"
        if java_major <= 21:
            return "itzg/minecraft-server:java21"
        return "itzg/minecraft-server:latest"

    if not mc_version:
        return "itzg/minecraft-server:latest"

    match = _MC_VERSION_PREFIX_RE.match(mc_version.strip())
    if not match:
        return "itzg/minecraft-server:latest"

    major = int(match.group(1))
    minor = int(match.group(2))
    patch = int(match.group(3) or 0)

    if major == 1:
        if minor <= 16:
            return "itzg/minecraft-server:java8"
        if minor <= 19 or (minor == 20 and patch <= 4):
            return "itzg/minecraft-server:java17"
        return "itzg/minecraft-server:java21"
    return "itzg/minecraft-server:latest"


def _parse_datetime(raw: object) -> datetime | None:
    if isinstance(raw, (int, float)) and raw > 0:
        return datetime.fromtimestamp(float(raw), tz=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is None:
            return parsed.replace(tzinfo=UTC)
        return parsed
    return None


def _parse_java_major(raw: object) -> int | None:
    if isinstance(raw, int):
        return raw
    if isinstance(raw, str):
        match = re.match(r"^(\d+)", raw.strip())
        if match:
            return int(match.group(1))
    return None


def _validate_project_id(platform: ModpackPlatform, project_id: str) -> str:
    cleaned = project_id.strip()
    try:
        if platform == "curseforge":
            ModpackSpec(platform="curseforge", project_id=cleaned, slug="placeholder")
        else:
            ModpackSpec(platform=platform, project_id=cleaned)
    except ValueError as exc:
        raise ModpackValidationError(str(exc)) from exc
    return cleaned


class ModpackHubService:
    """Async client and TTL cache for Modrinth, CurseForge, and FTB modpacks."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        version_catalog: VersionCatalogService | None = None,
        search_ttl_seconds: float = 300.0,
        detail_ttl_seconds: float = 900.0,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(10.0, connect=5.0),
            headers={"User-Agent": _SAFE_USER_AGENT},
            transport=transport,
        )
        self._version_catalog = version_catalog
        self._search_ttl = search_ttl_seconds
        self._detail_ttl = detail_ttl_seconds
        self._search_cache: dict[tuple[Any, ...], tuple[float, ModpackSearchResponse]] = {}
        self._detail_cache: dict[
            tuple[ModpackPlatform, str], tuple[float, ModpackDetailResponse]
        ] = {}
        self._ftb_semaphore = asyncio.Semaphore(6)

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    def invalidate_platform(self, platform: ModpackPlatform) -> None:
        """Clear cached search and detail entries for a platform."""
        self._search_cache = {
            key: value for key, value in self._search_cache.items() if key[0] != platform
        }
        self._detail_cache = {
            key: value for key, value in self._detail_cache.items() if key[0] != platform
        }

    async def _get_json(
        self,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        headers: dict[str, str] | None = None,
        platform_label: str,
    ) -> Any:
        try:
            response = await self._client.get(url, params=params, headers=headers)
        except httpx.HTTPError as exc:
            raise ModpackUpstreamError(f"{platform_label} API request failed: {exc}") from exc

        if response.status_code in (401, 403):
            raise ModpackAuthError(f"{platform_label} API rejected authentication credentials.")
        if response.status_code == 404:
            raise ModpackNotFoundError(f"Modpack not found on {platform_label}.")
        if response.status_code == 429:
            raise ModpackUpstreamError(
                f"{platform_label} API rate limit exceeded. Try again shortly."
            )
        if response.status_code >= 400:
            raise ModpackUpstreamError(
                f"{platform_label} API returned HTTP {response.status_code}."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise ModpackUpstreamError(f"{platform_label} API returned invalid JSON.") from exc

    async def validate_curseforge_key(self, api_key: str) -> None:
        """Verify a CurseForge API key against GET /v1/games/432."""
        await self._get_json(
            f"{CURSEFORGE_API_BASE}/games/{_MINECRAFT_GAME_ID}",
            headers={"x-api-key": api_key},
            platform_label="CurseForge",
        )

    async def search(
        self,
        *,
        platform: ModpackPlatform,
        query: str = "",
        mc_version: str | None = None,
        loader: str | None = None,
        sort: ModpackSort = "downloads",
        page: int = 1,
        page_size: int = 12,
        cf_api_key: str | None = None,
    ) -> ModpackSearchResponse:
        """Search modpacks on the requested platform with TTL caching."""
        clean_query = query.strip()
        clean_mc = mc_version.strip() if mc_version and mc_version.strip() else None
        clean_loader = loader.strip().lower() if loader and loader.strip() else None
        safe_page = max(1, page)
        safe_size = max(1, min(page_size, 24))

        if platform == "curseforge" and not cf_api_key:
            raise ModpackApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (
            platform,
            clean_query,
            clean_mc,
            clean_loader,
            sort,
            safe_page,
            safe_size,
        )
        now = time.monotonic()
        cached = self._search_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        resolved_filter: ResolvedVersionFilter | None = None
        if clean_mc:
            catalog_versions: list[str] = []
            if self._version_catalog is not None:
                try:
                    catalog = await self._version_catalog.get_versions("VANILLA")
                    catalog_versions = catalog.versions
                except Exception:
                    catalog_versions = []
            resolved_filter = resolve_mc_version_filter(clean_mc, catalog_versions)

        if platform == "modrinth":
            result = await self._search_modrinth(
                query=clean_query,
                mc_filter=resolved_filter,
                loader=clean_loader,
                sort=sort,
                page=safe_page,
                page_size=safe_size,
            )
        elif platform == "curseforge":
            if not cf_api_key:
                raise ModpackApiKeyMissingError("CurseForge API key is not configured.")
            result = await self._search_curseforge(
                api_key=cf_api_key,
                query=clean_query,
                mc_filter=resolved_filter,
                loader=clean_loader,
                sort=sort,
                page=safe_page,
                page_size=safe_size,
            )
        else:
            result = await self._search_ftb(
                query=clean_query,
                mc_filter=resolved_filter,
                loader=clean_loader,
                sort=sort,
                page=safe_page,
                page_size=min(safe_size, 12),
            )

        self._search_cache[cache_key] = (now + self._search_ttl, result)
        return result

    async def get_detail(
        self,
        platform: ModpackPlatform,
        project_id: str,
        *,
        cf_api_key: str | None = None,
    ) -> ModpackDetailResponse:
        """Fetch normalized modpack metadata and selectable versions."""
        clean_id = _validate_project_id(platform, project_id)
        if platform == "curseforge" and not cf_api_key:
            raise ModpackApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (platform, clean_id)
        now = time.monotonic()
        cached = self._detail_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        if platform == "modrinth":
            detail = await self._detail_modrinth(clean_id)
        elif platform == "curseforge":
            if not cf_api_key:
                raise ModpackApiKeyMissingError("CurseForge API key is not configured.")
            detail = await self._detail_curseforge(clean_id, cf_api_key)
        else:
            detail = await self._detail_ftb(clean_id)

        self._detail_cache[cache_key] = (now + self._detail_ttl, detail)
        return detail

    # --- Modrinth ---

    async def _search_modrinth(
        self,
        *,
        query: str,
        mc_filter: ResolvedVersionFilter | None,
        loader: str | None,
        sort: ModpackSort,
        page: int,
        page_size: int,
    ) -> ModpackSearchResponse:
        facets: list[list[str]] = [
            ["project_type:modpack"],
            ["server_side:required", "server_side:optional"],
        ]
        resolved_versions: list[str] = []
        truncated = False
        if mc_filter and mc_filter.versions:
            resolved_versions = list(mc_filter.versions[:_MODRINTH_MAX_VERSION_FACETS])
            truncated = len(mc_filter.versions) > _MODRINTH_MAX_VERSION_FACETS
            facets.append([f"versions:{ver}" for ver in resolved_versions])
        if loader:
            facets.append([f"categories:{loader}"])

        index_map: dict[ModpackSort, str] = {
            "downloads": "downloads",
            "updated": "updated",
            "newest": "newest",
            "relevance": "relevance",
        }
        offset = (page - 1) * page_size
        params: dict[str, Any] = {
            "facets": json.dumps(facets),
            "index": index_map[sort],
            "offset": offset,
            "limit": page_size,
        }
        if query:
            params["query"] = query

        payload = await self._get_json(
            f"{MODRINTH_API_BASE}/search",
            params=params,
            platform_label="Modrinth",
        )
        hits = payload.get("hits") if isinstance(payload, dict) else []
        total = int(payload.get("total_hits") or 0) if isinstance(payload, dict) else 0

        items: list[ModpackSummary] = []
        for hit in hits if isinstance(hits, list) else []:
            if not isinstance(hit, dict):
                continue
            pid = str(hit.get("project_id") or "").strip()
            slug = str(hit.get("slug") or pid).strip()
            if not pid:
                continue
            versions = [str(v) for v in (hit.get("versions") or []) if isinstance(v, str)]
            categories = [str(c) for c in (hit.get("categories") or []) if isinstance(c, str)]
            loaders = [
                cat for cat in categories if cat.lower() in ("fabric", "forge", "neoforge", "quilt")
            ]
            items.append(
                ModpackSummary(
                    platform="modrinth",
                    project_id=pid,
                    slug=slug,
                    name=str(hit.get("title") or slug),
                    summary=str(hit.get("description") or ""),
                    author=str(hit.get("author")) if hit.get("author") else None,
                    icon_url=sanitize_https_url(hit.get("icon_url")),
                    website_url=f"https://modrinth.com/modpack/{slug}",
                    downloads=int(hit.get("downloads") or 0),
                    mc_versions=versions[-8:],
                    loaders=loaders,
                    updated_at=_parse_datetime(hit.get("date_modified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return ModpackSearchResponse(
            platform="modrinth",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            resolved_mc_versions=resolved_versions,
            version_filter_truncated=truncated,
        )

    async def _detail_modrinth(self, project_id: str) -> ModpackDetailResponse:
        project_task = self._get_json(
            f"{MODRINTH_API_BASE}/project/{project_id}",
            platform_label="Modrinth",
        )
        versions_task = self._get_json(
            f"{MODRINTH_API_BASE}/project/{project_id}/version",
            params={"include_changelog": "false"},
            platform_label="Modrinth",
        )
        project, raw_versions = await asyncio.gather(project_task, versions_task)
        if not isinstance(project, dict):
            raise ModpackUpstreamError("Unexpected Modrinth project payload.")

        versions: list[ModpackVersion] = []
        for entry in raw_versions if isinstance(raw_versions, list) else []:
            if not isinstance(entry, dict):
                continue
            vid = str(entry.get("id") or "").strip()
            if not vid:
                continue
            mc_vers = [str(v) for v in (entry.get("game_versions") or []) if isinstance(v, str)]
            loaders = [str(ld) for ld in (entry.get("loaders") or []) if isinstance(ld, str)]
            raw_type = str(entry.get("version_type") or "release").lower()
            rel_type = raw_type if raw_type in ("release", "beta", "alpha") else "release"
            primary_mc = mc_vers[0] if mc_vers else None
            versions.append(
                ModpackVersion(
                    version_id=vid,
                    version_name=str(entry.get("version_number") or entry.get("name") or vid),
                    mc_versions=mc_vers,
                    loaders=loaders,
                    release_type=rel_type,  # type: ignore[arg-type]
                    published_at=_parse_datetime(entry.get("date_published")),
                    recommended_java_image=recommend_java_image(primary_mc),
                )
            )

        slug = str(project.get("slug") or project_id)
        all_mc = [str(v) for v in (project.get("game_versions") or []) if isinstance(v, str)]
        all_loaders = [str(ld) for ld in (project.get("loaders") or []) if isinstance(ld, str)]
        latest_ver = versions[0] if versions else None
        primary_mc = (
            latest_ver.mc_versions[0]
            if latest_ver and latest_ver.mc_versions
            else (all_mc[-1] if all_mc else None)
        )
        return ModpackDetailResponse(
            platform="modrinth",
            project_id=str(project.get("id") or project_id),
            slug=slug,
            name=str(project.get("title") or slug),
            summary=str(project.get("description") or ""),
            author=None,
            icon_url=sanitize_https_url(project.get("icon_url")),
            website_url=f"https://modrinth.com/modpack/{slug}",
            downloads=int(project.get("downloads") or 0),
            mc_versions=all_mc[-10:],
            loaders=all_loaders,
            latest_version=latest_ver,
            versions=versions[:50],
            recommended_java_image=recommend_java_image(primary_mc),
            recommended_memory_mb=DEFAULT_MODPACK_MEMORY_MB,
            minimum_memory_mb=None,
            memory_recommendation_source="default",
        )

    # --- CurseForge ---

    async def _search_curseforge(
        self,
        *,
        api_key: str,
        query: str,
        mc_filter: ResolvedVersionFilter | None,
        loader: str | None,
        sort: ModpackSort,
        page: int,
        page_size: int,
    ) -> ModpackSearchResponse:
        index = (page - 1) * page_size
        params: dict[str, Any] = {
            "gameId": _MINECRAFT_GAME_ID,
            "classId": _CF_MODPACKS_CLASS_ID,
            "sortField": _CF_SORT_FIELD_MAP[sort],
            "sortOrder": "desc",
            "index": index,
            "pageSize": page_size,
        }
        if query:
            params["searchFilter"] = query
        resolved_versions: list[str] = []
        truncated = False
        if mc_filter and mc_filter.versions:
            if len(mc_filter.versions) == 1:
                resolved_versions = [mc_filter.versions[0]]
                params["gameVersion"] = mc_filter.versions[0]
            else:
                resolved_versions = list(mc_filter.versions[:_CURSEFORGE_MAX_GAME_VERSIONS])
                truncated = len(mc_filter.versions) > _CURSEFORGE_MAX_GAME_VERSIONS
                params["gameVersions"] = json.dumps(resolved_versions)
        if loader and loader in _CF_MODLOADER_MAP:
            params["modLoaderType"] = _CF_MODLOADER_MAP[loader]

        payload = await self._get_json(
            f"{CURSEFORGE_API_BASE}/mods/search",
            params=params,
            headers={"x-api-key": api_key},
            platform_label="CurseForge",
        )
        data = payload.get("data") if isinstance(payload, dict) else []
        pagination = payload.get("pagination") if isinstance(payload, dict) else {}
        total = int((pagination or {}).get("totalCount") or 0)

        items: list[ModpackSummary] = []
        for mod in data if isinstance(data, list) else []:
            if not isinstance(mod, dict):
                continue
            pid = str(mod.get("id") or "").strip()
            slug = str(mod.get("slug") or "").strip()
            if not pid or not slug:
                continue
            authors = mod.get("authors") or []
            author_name = (
                str(authors[0].get("name"))
                if isinstance(authors, list) and authors and isinstance(authors[0], dict)
                else None
            )
            logo = mod.get("logo") if isinstance(mod.get("logo"), dict) else {}
            links = mod.get("links") if isinstance(mod.get("links"), dict) else {}
            indexes = mod.get("latestFilesIndexes") or []
            mc_vers: list[str] = []
            for idx in indexes if isinstance(indexes, list) else []:
                if isinstance(idx, dict) and isinstance(idx.get("gameVersion"), str):
                    gv = idx["gameVersion"]
                    if gv not in mc_vers:
                        mc_vers.append(gv)
            items.append(
                ModpackSummary(
                    platform="curseforge",
                    project_id=pid,
                    slug=slug,
                    name=str(mod.get("name") or slug),
                    summary=str(mod.get("summary") or ""),
                    author=author_name,
                    icon_url=sanitize_https_url(
                        (logo or {}).get("thumbnailUrl") or (logo or {}).get("url")
                    ),
                    website_url=sanitize_https_url((links or {}).get("websiteUrl")),
                    downloads=int(mod.get("downloadCount") or 0),
                    mc_versions=mc_vers[:8],
                    loaders=[],
                    updated_at=_parse_datetime(mod.get("dateModified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return ModpackSearchResponse(
            platform="curseforge",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            resolved_mc_versions=resolved_versions,
            version_filter_truncated=truncated,
        )

    async def _detail_curseforge(self, project_id: str, api_key: str) -> ModpackDetailResponse:
        headers = {"x-api-key": api_key}
        mod_task = self._get_json(
            f"{CURSEFORGE_API_BASE}/mods/{project_id}",
            headers=headers,
            platform_label="CurseForge",
        )
        files_task = self._get_json(
            f"{CURSEFORGE_API_BASE}/mods/{project_id}/files",
            params={"pageSize": 50},
            headers=headers,
            platform_label="CurseForge",
        )
        mod_payload, files_payload = await asyncio.gather(mod_task, files_task)
        mod = mod_payload.get("data") if isinstance(mod_payload, dict) else None
        if not isinstance(mod, dict):
            raise ModpackUpstreamError("Unexpected CurseForge mod payload.")

        raw_files = files_payload.get("data") if isinstance(files_payload, dict) else []
        versions: list[ModpackVersion] = []
        for entry in raw_files if isinstance(raw_files, list) else []:
            if not isinstance(entry, dict):
                continue
            fid = str(entry.get("id") or "").strip()
            if not fid:
                continue
            raw_gv = [str(v) for v in (entry.get("gameVersions") or []) if isinstance(v, str)]
            mc_vers = [v for v in raw_gv if re.match(r"^\d+\.\d+", v)]
            loaders = [
                v.lower() for v in raw_gv if v.lower() in ("forge", "fabric", "neoforge", "quilt")
            ]
            rel_num = entry.get("releaseType")
            rel_type = "beta" if rel_num == 2 else ("alpha" if rel_num == 3 else "release")
            primary_mc = mc_vers[0] if mc_vers else None
            versions.append(
                ModpackVersion(
                    version_id=fid,
                    version_name=str(entry.get("displayName") or entry.get("fileName") or fid),
                    mc_versions=mc_vers,
                    loaders=loaders,
                    release_type=rel_type,  # type: ignore[arg-type]
                    published_at=_parse_datetime(entry.get("fileDate")),
                    recommended_java_image=recommend_java_image(primary_mc),
                )
            )

        slug = str(mod.get("slug") or project_id)
        authors = mod.get("authors") or []
        author_name = (
            str(authors[0].get("name"))
            if isinstance(authors, list) and authors and isinstance(authors[0], dict)
            else None
        )
        logo = mod.get("logo") if isinstance(mod.get("logo"), dict) else {}
        links = mod.get("links") if isinstance(mod.get("links"), dict) else {}
        latest_ver = versions[0] if versions else None
        primary_mc = latest_ver.mc_versions[0] if latest_ver and latest_ver.mc_versions else None
        all_mc = list(dict.fromkeys(v for ver in versions for v in ver.mc_versions))
        all_loaders = list(dict.fromkeys(ld for ver in versions for ld in ver.loaders))

        return ModpackDetailResponse(
            platform="curseforge",
            project_id=str(mod.get("id") or project_id),
            slug=slug,
            name=str(mod.get("name") or slug),
            summary=str(mod.get("summary") or ""),
            author=author_name,
            icon_url=sanitize_https_url(
                (logo or {}).get("thumbnailUrl") or (logo or {}).get("url")
            ),
            website_url=sanitize_https_url((links or {}).get("websiteUrl")),
            downloads=int(mod.get("downloadCount") or 0),
            mc_versions=all_mc[:10],
            loaders=all_loaders,
            latest_version=latest_ver,
            versions=versions,
            recommended_java_image=recommend_java_image(primary_mc),
            recommended_memory_mb=DEFAULT_MODPACK_MEMORY_MB,
            minimum_memory_mb=None,
            memory_recommendation_source="default",
        )

    # --- FTB ---

    async def _search_ftb(
        self,
        *,
        query: str,
        mc_filter: ResolvedVersionFilter | None,
        loader: str | None,
        sort: ModpackSort,
        page: int,
        page_size: int,
    ) -> ModpackSearchResponse:
        if query:
            payload = await self._get_json(
                f"{FTB_API_BASE}/public/modpack/search/40",
                params={"term": query},
                platform_label="FTB",
            )
        elif sort == "updated":
            payload = await self._get_json(
                f"{FTB_API_BASE}/public/modpack/updated/40",
                platform_label="FTB",
            )
        elif sort == "newest":
            payload = await self._get_json(
                f"{FTB_API_BASE}/public/modpack/all",
                platform_label="FTB",
            )
        else:
            payload = await self._get_json(
                f"{FTB_API_BASE}/public/modpack/popular/plays/40",
                platform_label="FTB",
            )

        raw_packs = payload.get("packs") if isinstance(payload, dict) else []
        pack_ids = [str(pid) for pid in (raw_packs if isinstance(raw_packs, list) else []) if pid]
        if not query and sort == "newest":
            pack_ids = pack_ids[:40]

        async def _fetch_summary(pid: str) -> ModpackDetailResponse | None:
            async with self._ftb_semaphore:
                try:
                    return await self.get_detail("ftb", pid)
                except ModpackServiceError:
                    return None

        def _matches_mc_filter(detail: ModpackDetailResponse) -> bool:
            if mc_filter is None or not mc_filter.versions:
                return True
            if mc_filter.is_series and mc_filter.prefix:
                prefix = mc_filter.prefix
                return any(
                    ver == prefix or ver.startswith(f"{prefix}.") for ver in detail.mc_versions
                )
            allowed = set(mc_filter.versions)
            return any(ver in allowed for ver in detail.mc_versions)

        def _ftb_sort_key(detail: ModpackDetailResponse) -> tuple[float, int]:
            published = detail.latest_version.published_at if detail.latest_version else None
            ts = published.timestamp() if published is not None else 0.0
            pid_num = int(detail.project_id) if detail.project_id.isdigit() else 0
            return (ts, pid_num)

        needs_detail_sort = bool(query and sort in ("newest", "updated"))
        if mc_filter or loader or needs_detail_sort:
            details = await asyncio.gather(*(_fetch_summary(pid) for pid in pack_ids))
            filtered = [
                d
                for d in details
                if d is not None
                and _matches_mc_filter(d)
                and (not loader or loader in [ld.lower() for ld in d.loaders])
            ]
            if needs_detail_sort:
                filtered.sort(key=_ftb_sort_key, reverse=True)
            total = len(filtered)
            start = (page - 1) * page_size
            page_details = filtered[start : start + page_size]
        else:
            total = len(pack_ids)
            start = (page - 1) * page_size
            slice_ids = pack_ids[start : start + page_size]
            fetched = await asyncio.gather(*(_fetch_summary(pid) for pid in slice_ids))
            page_details = [d for d in fetched if d is not None]

        items = [
            ModpackSummary(
                platform="ftb",
                project_id=d.project_id,
                slug=d.slug,
                name=d.name,
                summary=d.summary,
                author=d.author,
                icon_url=d.icon_url,
                website_url=d.website_url,
                downloads=d.downloads,
                mc_versions=d.mc_versions,
                loaders=d.loaders,
                updated_at=d.latest_version.published_at if d.latest_version else None,
            )
            for d in page_details
        ]
        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return ModpackSearchResponse(
            platform="ftb",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            resolved_mc_versions=list(mc_filter.versions) if mc_filter else [],
            version_filter_truncated=False,
        )

    async def _detail_ftb(self, project_id: str) -> ModpackDetailResponse:
        pack = await self._get_json(
            f"{FTB_API_BASE}/public/modpack/{project_id}",
            platform_label="FTB",
        )
        if not isinstance(pack, dict) or pack.get("status") == "error":
            raise ModpackNotFoundError(f"FTB modpack '{project_id}' not found.")

        versions: list[ModpackVersion] = []
        all_mc: list[str] = []
        all_loaders: list[str] = []

        raw_versions_val = pack.get("versions")
        raw_versions: list[Any] = raw_versions_val if isinstance(raw_versions_val, list) else []
        for entry in reversed(raw_versions):
            if not isinstance(entry, dict) or entry.get("private"):
                continue
            vid = str(entry.get("id") or "").strip()
            if not vid:
                continue
            raw_targets = entry.get("targets")
            targets: list[Any] = raw_targets if isinstance(raw_targets, list) else []
            mc_ver: str | None = None
            loader_name: str | None = None
            java_major: int | None = None
            for target in targets:
                if not isinstance(target, dict):
                    continue
                t_type = str(target.get("type") or "").lower()
                t_name = str(target.get("name") or "").strip()
                t_ver = str(target.get("version") or "").strip()
                if t_type == "game" and t_name == "minecraft" and t_ver:
                    mc_ver = t_ver
                    if t_ver not in all_mc:
                        all_mc.append(t_ver)
                elif t_type == "modloader" and t_name:
                    loader_name = t_name.lower()
                    if loader_name not in all_loaders:
                        all_loaders.append(loader_name)
                elif t_type == "runtime" and t_name == "java":
                    java_major = _parse_java_major(t_ver)

            raw_specs = entry.get("specs")
            specs: dict[str, Any] = raw_specs if isinstance(raw_specs, dict) else {}
            raw_rec = specs.get("recommended")
            rec_mem = raw_rec if isinstance(raw_rec, int) and raw_rec > 0 else None
            if rec_mem is not None:
                rec_mem = max(512, min(rec_mem, 65536))
            raw_min = specs.get("minimum")
            min_mem = raw_min if isinstance(raw_min, int) and raw_min > 0 else None
            if min_mem is not None:
                min_mem = max(512, min(min_mem, 65536))

            raw_type = str(entry.get("type") or "release").lower()
            rel_type = raw_type if raw_type in ("release", "beta", "alpha") else "release"
            versions.append(
                ModpackVersion(
                    version_id=vid,
                    version_name=str(entry.get("name") or vid),
                    mc_versions=[mc_ver] if mc_ver else [],
                    loaders=[loader_name] if loader_name else [],
                    release_type=rel_type,  # type: ignore[arg-type]
                    published_at=_parse_datetime(entry.get("released") or entry.get("updated")),
                    recommended_java_image=recommend_java_image(mc_ver, java_major),
                    recommended_memory_mb=rec_mem,
                    minimum_memory_mb=min_mem,
                )
            )

        raw_art = pack.get("art")
        art_list: list[Any] = raw_art if isinstance(raw_art, list) else []
        icon_url: str | None = None
        for art in art_list:
            if isinstance(art, dict) and art.get("type") in ("square", "logo"):
                icon_url = sanitize_https_url(art.get("url"))
                if icon_url:
                    break
        if icon_url is None and art_list and isinstance(art_list[0], dict):
            icon_url = sanitize_https_url(art_list[0].get("url"))

        raw_authors = pack.get("authors")
        authors: list[Any] = raw_authors if isinstance(raw_authors, list) else []
        author_name = (
            str(authors[0].get("name"))
            if authors and isinstance(authors[0], dict) and authors[0].get("name")
            else None
        )
        slug = str(pack.get("slug") or project_id)
        latest_ver = versions[0] if versions else None
        rec_java = (
            latest_ver.recommended_java_image
            if latest_ver and latest_ver.recommended_java_image
            else "itzg/minecraft-server:latest"
        )
        min_mem_detail = latest_ver.minimum_memory_mb if latest_ver else None
        mem_source: MemoryRecommendationSource = "default"
        if latest_ver and latest_ver.recommended_memory_mb is not None:
            rec_mem = latest_ver.recommended_memory_mb
            mem_source = "platform"
        elif min_mem_detail is not None:
            rec_mem = max(min_mem_detail, 2048)
            mem_source = "platform"
        else:
            rec_mem = DEFAULT_MODPACK_MEMORY_MB

        return ModpackDetailResponse(
            platform="ftb",
            project_id=str(pack.get("id") or project_id),
            slug=slug,
            name=str(pack.get("name") or slug),
            summary=str(pack.get("synopsis") or pack.get("description") or ""),
            author=author_name,
            icon_url=icon_url,
            website_url=f"https://www.feed-the-beast.com/modpacks/{project_id}-{slug}",
            downloads=int(pack.get("installs") or pack.get("plays") or 0),
            mc_versions=all_mc[:10],
            loaders=all_loaders,
            latest_version=latest_ver,
            versions=versions[:50],
            recommended_java_image=rec_java,
            recommended_memory_mb=rec_mem,
            minimum_memory_mb=min_mem_detail,
            memory_recommendation_source=mem_source,
        )
