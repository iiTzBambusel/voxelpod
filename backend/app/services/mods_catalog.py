"""Async Modrinth and CurseForge client for per-server mods, dependencies, and update checks."""

from __future__ import annotations

import asyncio
import json
import math
import re
import time
from collections import deque
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

import httpx

from app import __version__
from app.models.mod import ServerMod
from app.schemas.mods import (
    ModDetailResponse,
    ModEnvironmentSide,
    ModPlanHint,
    ModPlanItem,
    ModPlanResponse,
    ModPlatform,
    ModReleaseType,
    ModSearchItem,
    ModSearchResponse,
    ModSort,
    ModUpdateCandidate,
    ModVersionOut,
)
from app.security.downloads import (
    CURSEFORGE_CDN_HOSTS,
    MODRINTH_CDN_HOSTS,
    DownloadSecurityError,
    sanitize_download_filename,
    validate_cdn_download_url,
    validate_expected_hashes,
)
from app.services.modpacks import (
    CURSEFORGE_API_BASE,
    MODRINTH_API_BASE,
    sanitize_https_url,
)

_MINECRAFT_GAME_ID = 432
_CF_MODS_CLASS_ID = 6
_CF_MODLOADER_MAP: dict[str, int] = {
    "forge": 1,
    "fabric": 4,
    "quilt": 5,
    "neoforge": 6,
}
_CF_SORT_FIELD_MAP: dict[ModSort, int] = {
    "downloads": 6,
    "updated": 3,
    "newest": 11,
    "relevance": 2,
}
_SAFE_USER_AGENT = f"VoxelPod/{__version__} (+https://github.com/iiTzBambusel/voxelpod)"
_MODRINTH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{1,64}$")
_CURSEFORGE_ID_RE = re.compile(r"^\d{1,20}$")

MAX_DEPENDENCY_DEPTH = 3
MAX_DEPENDENCIES = 25


class ModsCatalogError(RuntimeError):
    """Base error for mod catalog lookups."""


class ModsValidationError(ModsCatalogError):
    """Raised when mod identifiers or query parameters are invalid."""


class ModsApiKeyMissingError(ModsCatalogError):
    """Raised when CurseForge is queried without a configured API key."""


class ModsAuthError(ModsCatalogError):
    """Raised when CurseForge rejects the configured API key."""


class ModsNotFoundError(ModsCatalogError):
    """Raised when a mod project or compatible version is not found."""


class ModsUpstreamError(ModsCatalogError):
    """Raised when Modrinth or CurseForge API fails or times out."""


class ModsDependencyLimitError(ModsCatalogError):
    """Raised when dependency resolution exceeds depth or count limits."""


@dataclass(frozen=True, slots=True)
class ResolvedModFile:
    """Downloadable file metadata for a specific mod version."""

    platform: ModPlatform
    project_id: str
    slug: str
    name: str
    author: str | None
    icon_url: str | None
    website_url: str | None
    version_id: str
    version_name: str
    release_type: ModReleaseType
    published_at: datetime | None
    filename: str
    file_size_bytes: int
    download_url: str | None
    hashes: dict[str, str]
    download_allowed: bool
    manual_download_url: str | None
    required_deps: tuple[tuple[str, str | None], ...]
    optional_deps: tuple[str, ...]
    incompatible_deps: tuple[str, ...]


@dataclass(frozen=True, slots=True)
class ResolvedInstallBatch:
    """Complete verified plan + downloadable file descriptors for installation/update."""

    plan: ModPlanResponse
    files_to_download: list[ResolvedModFile]


def _parse_datetime(raw: object) -> datetime | None:
    if isinstance(raw, (int, float)) and raw > 0:
        return datetime.fromtimestamp(float(raw), tz=UTC)
    if isinstance(raw, str) and raw.strip():
        try:
            parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
        except ValueError:
            return None
        return parsed.replace(tzinfo=UTC) if parsed.tzinfo is None else parsed
    return None


def validate_mod_project_id(platform: ModPlatform, project_id: str) -> str:
    """Validate a Modrinth or CurseForge mod project identifier."""
    cleaned = project_id.strip()
    if platform == "curseforge":
        if not _CURSEFORGE_ID_RE.fullmatch(cleaned):
            raise ModsValidationError("CurseForge mod project_id must be numeric.")
    elif not _MODRINTH_ID_RE.fullmatch(cleaned):
        raise ModsValidationError("Modrinth mod project_id contains invalid characters.")
    return cleaned


def _map_modrinth_env(server_side: object, client_side: object) -> ModEnvironmentSide:
    srv = str(server_side or "").lower()
    cli = str(client_side or "").lower()
    if srv == "unsupported" and cli in ("required", "optional"):
        return "client_only"
    if cli == "unsupported" and srv in ("required", "optional"):
        return "server_only"
    if srv in ("required", "optional") and cli in ("required", "optional"):
        return "server_and_client"
    return "unknown"


def _infer_curseforge_env(mod: dict[str, Any]) -> ModEnvironmentSide:
    categories = mod.get("categories") or []
    if isinstance(categories, list):
        names = {
            str(cat.get("name") or "").strip().lower()
            for cat in categories
            if isinstance(cat, dict)
        }
        if "client" in names and "server" not in names:
            return "client_only"
    return "unknown"


def _cf_manual_url(slug: str, project_id: str, file_id: str | None = None) -> str:
    base = f"https://www.curseforge.com/minecraft/mc-mods/{slug or project_id}"
    if file_id:
        return f"{base}/files/{file_id}"
    return base


class ModsCatalogService:
    """Async Modrinth and CurseForge client for server mods, dependencies, and updates."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        search_ttl_seconds: float = 180.0,
        detail_ttl_seconds: float = 300.0,
        update_ttl_seconds: float = 300.0,
    ) -> None:
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(15.0, connect=5.0),
            headers={"User-Agent": _SAFE_USER_AGENT},
            transport=transport,
        )
        self._search_ttl = search_ttl_seconds
        self._detail_ttl = detail_ttl_seconds
        self._update_ttl = update_ttl_seconds
        self._search_cache: dict[tuple[Any, ...], tuple[float, ModSearchResponse]] = {}
        self._detail_cache: dict[tuple[Any, ...], tuple[float, ModDetailResponse]] = {}
        self._update_cache: dict[tuple[Any, ...], tuple[float, list[ModUpdateCandidate]]] = {}
        self._cf_semaphore = asyncio.Semaphore(4)

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Expose underlying AsyncClient for verified CDN downloads."""
        return self._client

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    def invalidate_platform(self, platform: ModPlatform) -> None:
        """Clear cached search, detail, and update entries for a platform."""
        self._search_cache = {k: v for k, v in self._search_cache.items() if k[0] != platform}
        self._detail_cache = {k: v for k, v in self._detail_cache.items() if k[0] != platform}
        self._update_cache.clear()

    async def _request_json(
        self,
        method: str,
        url: str,
        *,
        params: dict[str, Any] | None = None,
        json_body: Any = None,
        headers: dict[str, str] | None = None,
        platform_label: str,
    ) -> Any:
        try:
            response = await self._client.request(
                method,
                url,
                params=params,
                json=json_body,
                headers=headers,
            )
        except httpx.HTTPError as exc:
            raise ModsUpstreamError(f"{platform_label} API request failed: {exc}") from exc

        if response.status_code in (401, 403):
            raise ModsAuthError(f"{platform_label} API rejected authentication credentials.")
        if response.status_code == 404:
            raise ModsNotFoundError(f"Requested mod was not found on {platform_label}.")
        if response.status_code == 429:
            raise ModsUpstreamError(f"{platform_label} API rate limit exceeded. Try again shortly.")
        if response.status_code >= 400:
            raise ModsUpstreamError(f"{platform_label} API returned HTTP {response.status_code}.")
        try:
            return response.json()
        except ValueError as exc:
            raise ModsUpstreamError(f"{platform_label} API returned invalid JSON.") from exc

    async def search(
        self,
        *,
        platform: ModPlatform,
        mc_version: str,
        loader: str,
        query: str = "",
        sort: ModSort = "downloads",
        include_client_only: bool = False,
        page: int = 1,
        page_size: int = 12,
        cf_api_key: str | None = None,
    ) -> ModSearchResponse:
        """Search mods compatible with a concrete Minecraft version and modloader."""
        clean_query = query.strip()
        clean_mc = mc_version.strip()
        clean_loader = loader.strip().lower()
        safe_page = max(1, page)
        safe_size = max(1, min(page_size, 24))

        if platform == "curseforge" and not cf_api_key:
            raise ModsApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (
            platform,
            clean_mc,
            clean_loader,
            clean_query,
            sort,
            include_client_only,
            safe_page,
            safe_size,
        )
        now = time.monotonic()
        cached = self._search_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        if platform == "modrinth":
            result = await self._search_modrinth(
                query=clean_query,
                mc_version=clean_mc,
                loader=clean_loader,
                sort=sort,
                include_client_only=include_client_only,
                page=safe_page,
                page_size=safe_size,
            )
        else:
            if not cf_api_key:
                raise ModsApiKeyMissingError("CurseForge API key is not configured.")
            result = await self._search_curseforge(
                api_key=cf_api_key,
                query=clean_query,
                mc_version=clean_mc,
                loader=clean_loader,
                sort=sort,
                include_client_only=include_client_only,
                page=safe_page,
                page_size=safe_size,
            )

        self._search_cache[cache_key] = (now + self._search_ttl, result)
        return result

    async def _search_modrinth(
        self,
        *,
        query: str,
        mc_version: str,
        loader: str,
        sort: ModSort,
        include_client_only: bool,
        page: int,
        page_size: int,
    ) -> ModSearchResponse:
        facets: list[list[str]] = [
            ["project_type:mod"],
            [f"versions:{mc_version}"],
            [f"categories:{loader}"],
        ]
        if not include_client_only:
            facets.append(["server_side:required", "server_side:optional"])

        params: dict[str, Any] = {
            "facets": json.dumps(facets),
            "index": sort,
            "offset": (page - 1) * page_size,
            "limit": page_size,
        }
        if query:
            params["query"] = query

        payload = await self._request_json(
            "GET",
            f"{MODRINTH_API_BASE}/search",
            params=params,
            platform_label="Modrinth",
        )
        hits = payload.get("hits") if isinstance(payload, dict) else []
        total = int(payload.get("total_hits") or 0) if isinstance(payload, dict) else 0

        items: list[ModSearchItem] = []
        for hit in hits if isinstance(hits, list) else []:
            if not isinstance(hit, dict):
                continue
            pid = str(hit.get("project_id") or "").strip()
            slug = str(hit.get("slug") or pid).strip()
            if not pid:
                continue
            items.append(
                ModSearchItem(
                    platform="modrinth",
                    project_id=pid,
                    slug=slug,
                    name=str(hit.get("title") or slug),
                    summary=str(hit.get("description") or ""),
                    author=str(hit.get("author")) if hit.get("author") else None,
                    icon_url=sanitize_https_url(hit.get("icon_url")),
                    website_url=f"https://modrinth.com/mod/{slug}",
                    downloads=int(hit.get("downloads") or 0),
                    environment_side=_map_modrinth_env(
                        hit.get("server_side"),
                        hit.get("client_side"),
                    ),
                    updated_at=_parse_datetime(hit.get("date_modified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return ModSearchResponse(
            platform="modrinth",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            curseforge_configured=True,
            client_side_filter_best_effort=False,
        )

    async def _search_curseforge(
        self,
        *,
        api_key: str,
        query: str,
        mc_version: str,
        loader: str,
        sort: ModSort,
        include_client_only: bool,
        page: int,
        page_size: int,
    ) -> ModSearchResponse:
        params: dict[str, Any] = {
            "gameId": _MINECRAFT_GAME_ID,
            "classId": _CF_MODS_CLASS_ID,
            "gameVersion": mc_version,
            "sortField": _CF_SORT_FIELD_MAP[sort],
            "sortOrder": "desc",
            "index": (page - 1) * page_size,
            "pageSize": page_size,
        }
        loader_id = _CF_MODLOADER_MAP.get(loader)
        if loader_id is not None:
            params["modLoaderType"] = loader_id
        if query:
            params["searchFilter"] = query

        payload = await self._request_json(
            "GET",
            f"{CURSEFORGE_API_BASE}/mods/search",
            params=params,
            headers={"x-api-key": api_key},
            platform_label="CurseForge",
        )
        data = payload.get("data") if isinstance(payload, dict) else []
        pagination = payload.get("pagination") if isinstance(payload, dict) else {}
        total = int((pagination or {}).get("totalCount") or 0)

        items: list[ModSearchItem] = []
        for mod in data if isinstance(data, list) else []:
            if not isinstance(mod, dict):
                continue
            pid = str(mod.get("id") or "").strip()
            slug = str(mod.get("slug") or pid).strip()
            if not pid:
                continue
            env_side = _infer_curseforge_env(mod)
            if not include_client_only and env_side == "client_only":
                continue
            authors = mod.get("authors") or []
            author_name = (
                str(authors[0].get("name"))
                if isinstance(authors, list) and authors and isinstance(authors[0], dict)
                else None
            )
            logo = mod.get("logo") if isinstance(mod.get("logo"), dict) else {}
            links = mod.get("links") if isinstance(mod.get("links"), dict) else {}
            items.append(
                ModSearchItem(
                    platform="curseforge",
                    project_id=pid,
                    slug=slug,
                    name=str(mod.get("name") or slug),
                    summary=str(mod.get("summary") or ""),
                    author=author_name,
                    icon_url=sanitize_https_url(
                        (logo or {}).get("thumbnailUrl") or (logo or {}).get("url")
                    ),
                    website_url=sanitize_https_url((links or {}).get("websiteUrl"))
                    or _cf_manual_url(slug, pid),
                    downloads=int(mod.get("downloadCount") or 0),
                    environment_side=env_side,
                    updated_at=_parse_datetime(mod.get("dateModified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return ModSearchResponse(
            platform="curseforge",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            curseforge_configured=True,
            client_side_filter_best_effort=True,
        )

    async def get_detail(
        self,
        *,
        platform: ModPlatform,
        project_id: str,
        mc_version: str,
        loader: str,
        cf_api_key: str | None = None,
    ) -> ModDetailResponse:
        """Fetch mod details and compatible versions for the server."""
        clean_id = validate_mod_project_id(platform, project_id)
        clean_mc = mc_version.strip()
        clean_loader = loader.strip().lower()
        if platform == "curseforge" and not cf_api_key:
            raise ModsApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (platform, clean_id, clean_mc, clean_loader)
        now = time.monotonic()
        cached = self._detail_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        project_meta, files = await self._fetch_project_and_files(
            platform=platform,
            project_id=clean_id,
            mc_version=clean_mc,
            loader=clean_loader,
            cf_api_key=cf_api_key,
        )
        detail = ModDetailResponse(
            platform=platform,
            project_id=project_meta["project_id"],
            slug=project_meta["slug"],
            name=project_meta["name"],
            summary=project_meta["summary"],
            author=project_meta["author"],
            icon_url=project_meta["icon_url"],
            website_url=project_meta["website_url"],
            downloads=project_meta["downloads"],
            environment_side=project_meta["environment_side"],
            versions=[
                ModVersionOut(
                    version_id=f.version_id,
                    version_name=f.version_name,
                    release_type=f.release_type,
                    published_at=f.published_at,
                    filename=f.filename,
                    file_size_bytes=f.file_size_bytes,
                    download_allowed=f.download_allowed,
                    mc_versions=[clean_mc],
                    loaders=[clean_loader],
                )
                for f in files
            ],
        )
        self._detail_cache[cache_key] = (now + self._detail_ttl, detail)
        return detail

    async def _fetch_project_and_files(
        self,
        *,
        platform: ModPlatform,
        project_id: str,
        mc_version: str,
        loader: str,
        cf_api_key: str | None,
    ) -> tuple[dict[str, Any], list[ResolvedModFile]]:
        if platform == "modrinth":
            return await self._fetch_modrinth_project_and_files(
                project_id=project_id,
                mc_version=mc_version,
                loader=loader,
            )
        if not cf_api_key:
            raise ModsApiKeyMissingError("CurseForge API key is not configured.")
        return await self._fetch_curseforge_project_and_files(
            project_id=project_id,
            mc_version=mc_version,
            loader=loader,
            api_key=cf_api_key,
        )

    async def _fetch_modrinth_project_and_files(
        self,
        *,
        project_id: str,
        mc_version: str,
        loader: str,
    ) -> tuple[dict[str, Any], list[ResolvedModFile]]:
        project_task = self._request_json(
            "GET",
            f"{MODRINTH_API_BASE}/project/{project_id}",
            platform_label="Modrinth",
        )
        versions_task = self._request_json(
            "GET",
            f"{MODRINTH_API_BASE}/project/{project_id}/version",
            params={
                "loaders": json.dumps([loader]),
                "game_versions": json.dumps([mc_version]),
                "include_changelog": "false",
            },
            platform_label="Modrinth",
        )
        project, raw_versions = await asyncio.gather(project_task, versions_task)
        if not isinstance(project, dict):
            raise ModsUpstreamError("Unexpected Modrinth project payload.")

        resolved_pid = str(project.get("id") or project_id).strip()
        slug = str(project.get("slug") or resolved_pid).strip()
        name = str(project.get("title") or slug)
        icon_url = sanitize_https_url(project.get("icon_url"))
        website_url = f"https://modrinth.com/mod/{slug}"
        env_side = _map_modrinth_env(project.get("server_side"), project.get("client_side"))

        resolved_files: list[ResolvedModFile] = []
        for entry in raw_versions if isinstance(raw_versions, list) else []:
            if not isinstance(entry, dict):
                continue
            resolved = self._parse_modrinth_version(
                entry=entry,
                project_id=resolved_pid,
                slug=slug,
                name=name,
                author=None,
                icon_url=icon_url,
                website_url=website_url,
            )
            if resolved is not None:
                resolved_files.append(resolved)

        meta = {
            "project_id": resolved_pid,
            "slug": slug,
            "name": name,
            "summary": str(project.get("description") or ""),
            "author": None,
            "icon_url": icon_url,
            "website_url": website_url,
            "downloads": int(project.get("downloads") or 0),
            "environment_side": env_side,
        }
        return meta, resolved_files

    def _parse_modrinth_version(
        self,
        *,
        entry: dict[str, Any],
        project_id: str,
        slug: str,
        name: str,
        author: str | None,
        icon_url: str | None,
        website_url: str | None,
    ) -> ResolvedModFile | None:
        vid = str(entry.get("id") or "").strip()
        if not vid:
            return None
        files_list = entry.get("files") or []
        if not isinstance(files_list, list) or not files_list:
            return None

        chosen_file: dict[str, Any] | None = None
        for item in files_list:
            if not isinstance(item, dict):
                continue
            fname = str(item.get("filename") or "")
            if not fname.lower().endswith(".jar"):
                continue
            if item.get("primary"):
                chosen_file = item
                break
            if chosen_file is None:
                chosen_file = item
        if chosen_file is None:
            return None

        try:
            safe_filename = sanitize_download_filename(
                str(chosen_file.get("filename") or ""),
                allowed_extensions=(".jar",),
            )
            raw_url = str(chosen_file.get("url") or "")
            dl_url = validate_cdn_download_url(raw_url, allowed_hosts=MODRINTH_CDN_HOSTS)
            raw_hashes = chosen_file.get("hashes")
            hashes = validate_expected_hashes(
                {str(k): str(v) for k, v in raw_hashes.items()}
                if isinstance(raw_hashes, dict)
                else {}
            )
        except DownloadSecurityError:
            return None

        req_deps: list[tuple[str, str | None]] = []
        opt_deps: list[str] = []
        inc_deps: list[str] = []
        for dep in entry.get("dependencies") or []:
            if not isinstance(dep, dict):
                continue
            dep_type = str(dep.get("dependency_type") or "").lower()
            dep_pid = str(dep.get("project_id") or "").strip()
            dep_vid = str(dep.get("version_id") or "").strip() or None
            if not dep_pid:
                continue
            if dep_type == "required":
                req_deps.append((dep_pid, dep_vid))
            elif dep_type == "optional":
                opt_deps.append(dep_pid)
            elif dep_type == "incompatible":
                inc_deps.append(dep_pid)

        raw_rel = str(entry.get("version_type") or "release").lower()
        rel_type: ModReleaseType = (
            raw_rel if raw_rel in ("release", "beta", "alpha") else "release"  # type: ignore[assignment]
        )

        return ResolvedModFile(
            platform="modrinth",
            project_id=project_id,
            slug=slug,
            name=name,
            author=author,
            icon_url=icon_url,
            website_url=website_url,
            version_id=vid,
            version_name=str(entry.get("version_number") or entry.get("name") or vid),
            release_type=rel_type,
            published_at=_parse_datetime(entry.get("date_published")),
            filename=safe_filename,
            file_size_bytes=int(chosen_file.get("size") or 0),
            download_url=dl_url,
            hashes=hashes,
            download_allowed=True,
            manual_download_url=None,
            required_deps=tuple(req_deps),
            optional_deps=tuple(dict.fromkeys(opt_deps)),
            incompatible_deps=tuple(dict.fromkeys(inc_deps)),
        )

    async def _fetch_curseforge_project_and_files(
        self,
        *,
        project_id: str,
        mc_version: str,
        loader: str,
        api_key: str,
    ) -> tuple[dict[str, Any], list[ResolvedModFile]]:
        headers = {"x-api-key": api_key}
        mod_task = self._request_json(
            "GET",
            f"{CURSEFORGE_API_BASE}/mods/{project_id}",
            headers=headers,
            platform_label="CurseForge",
        )
        params: dict[str, Any] = {"gameVersion": mc_version, "pageSize": 50}
        loader_id = _CF_MODLOADER_MAP.get(loader)
        if loader_id is not None:
            params["modLoaderType"] = loader_id
        files_task = self._request_json(
            "GET",
            f"{CURSEFORGE_API_BASE}/mods/{project_id}/files",
            params=params,
            headers=headers,
            platform_label="CurseForge",
        )
        mod_payload, files_payload = await asyncio.gather(mod_task, files_task)
        mod = mod_payload.get("data") if isinstance(mod_payload, dict) else None
        if not isinstance(mod, dict):
            raise ModsUpstreamError("Unexpected CurseForge mod payload.")

        resolved_pid = str(mod.get("id") or project_id).strip()
        slug = str(mod.get("slug") or resolved_pid).strip()
        name = str(mod.get("name") or slug)
        authors = mod.get("authors") or []
        author_name = (
            str(authors[0].get("name"))
            if isinstance(authors, list) and authors and isinstance(authors[0], dict)
            else None
        )
        logo = mod.get("logo") if isinstance(mod.get("logo"), dict) else {}
        links = mod.get("links") if isinstance(mod.get("links"), dict) else {}
        icon_url = sanitize_https_url((logo or {}).get("thumbnailUrl") or (logo or {}).get("url"))
        website_url = sanitize_https_url((links or {}).get("websiteUrl")) or _cf_manual_url(
            slug, resolved_pid
        )
        allow_dist = mod.get("allowModDistribution")
        project_allows_dl = True if allow_dist is None else bool(allow_dist)

        raw_files = files_payload.get("data") if isinstance(files_payload, dict) else []
        resolved_files: list[ResolvedModFile] = []
        for entry in raw_files if isinstance(raw_files, list) else []:
            if not isinstance(entry, dict):
                continue
            resolved = self._parse_curseforge_file(
                entry=entry,
                project_id=resolved_pid,
                slug=slug,
                name=name,
                author=author_name,
                icon_url=icon_url,
                website_url=website_url,
                project_allows_dl=project_allows_dl,
            )
            if resolved is not None:
                resolved_files.append(resolved)

        meta = {
            "project_id": resolved_pid,
            "slug": slug,
            "name": name,
            "summary": str(mod.get("summary") or ""),
            "author": author_name,
            "icon_url": icon_url,
            "website_url": website_url,
            "downloads": int(mod.get("downloadCount") or 0),
            "environment_side": _infer_curseforge_env(mod),
        }
        return meta, resolved_files

    def _parse_curseforge_file(
        self,
        *,
        entry: dict[str, Any],
        project_id: str,
        slug: str,
        name: str,
        author: str | None,
        icon_url: str | None,
        website_url: str | None,
        project_allows_dl: bool,
    ) -> ResolvedModFile | None:
        fid = str(entry.get("id") or "").strip()
        if not fid:
            return None
        raw_filename = str(entry.get("fileName") or "").strip()
        try:
            safe_filename = sanitize_download_filename(raw_filename, allowed_extensions=(".jar",))
        except DownloadSecurityError:
            return None

        hash_map: dict[str, str] = {}
        for h_entry in entry.get("hashes") or []:
            if not isinstance(h_entry, dict):
                continue
            algo_num = h_entry.get("algo")
            val = str(h_entry.get("value") or "").strip()
            if algo_num == 1 and val:
                hash_map["sha1"] = val
            elif algo_num == 2 and val:
                hash_map["md5"] = val
        try:
            hashes = validate_expected_hashes(hash_map)
        except DownloadSecurityError:
            return None

        raw_dl_url = entry.get("downloadUrl")
        dl_url: str | None = None
        if project_allows_dl and isinstance(raw_dl_url, str) and raw_dl_url.strip():
            try:
                dl_url = validate_cdn_download_url(raw_dl_url, allowed_hosts=CURSEFORGE_CDN_HOSTS)
            except DownloadSecurityError:
                dl_url = None

        download_allowed = project_allows_dl and dl_url is not None
        manual_url = None if download_allowed else _cf_manual_url(slug, project_id, fid)

        req_deps: list[tuple[str, str | None]] = []
        opt_deps: list[str] = []
        inc_deps: list[str] = []
        for dep in entry.get("dependencies") or []:
            if not isinstance(dep, dict):
                continue
            dep_pid = str(dep.get("modId") or "").strip()
            if not dep_pid:
                continue
            rel = dep.get("relationType")
            dep_fid_raw = dep.get("fileId")
            dep_fid = str(dep_fid_raw).strip() if dep_fid_raw else None
            if dep_fid == "0":
                dep_fid = None
            if rel == 3:  # RequiredDependency
                req_deps.append((dep_pid, dep_fid))
            elif rel == 2:  # OptionalDependency
                opt_deps.append(dep_pid)
            elif rel == 5:  # Incompatible
                inc_deps.append(dep_pid)

        rel_num = entry.get("releaseType")
        rel_type: ModReleaseType = (
            "beta" if rel_num == 2 else ("alpha" if rel_num == 3 else "release")
        )

        return ResolvedModFile(
            platform="curseforge",
            project_id=project_id,
            slug=slug,
            name=name,
            author=author,
            icon_url=icon_url,
            website_url=website_url,
            version_id=fid,
            version_name=str(entry.get("displayName") or safe_filename),
            release_type=rel_type,
            published_at=_parse_datetime(entry.get("fileDate")),
            filename=safe_filename,
            file_size_bytes=int(entry.get("fileLength") or 0),
            download_url=dl_url,
            hashes=hashes,
            download_allowed=download_allowed,
            manual_download_url=manual_url,
            required_deps=tuple(req_deps),
            optional_deps=tuple(dict.fromkeys(opt_deps)),
            incompatible_deps=tuple(dict.fromkeys(inc_deps)),
        )

    async def _resolve_version_file(
        self,
        *,
        platform: ModPlatform,
        project_id: str,
        version_id: str | None,
        mc_version: str,
        loader: str,
        cf_api_key: str | None,
    ) -> ResolvedModFile:
        _meta, files = await self._fetch_project_and_files(
            platform=platform,
            project_id=project_id,
            mc_version=mc_version,
            loader=loader,
            cf_api_key=cf_api_key,
        )
        if not files:
            raise ModsNotFoundError(
                f"No compatible {loader} {mc_version} files found for mod '{project_id}'."
            )
        if version_id:
            for item in files:
                if item.version_id == version_id:
                    return item
            raise ModsNotFoundError(
                f"Requested version '{version_id}' for mod '{project_id}' is not compatible."
            )
        # Prefer stable release over beta/alpha
        for item in files:
            if item.release_type == "release":
                return item
        return files[0]

    async def _resolve_hint_names(
        self,
        *,
        platform: ModPlatform,
        project_ids: list[str],
        cf_api_key: str | None,
    ) -> dict[str, tuple[str, str | None]]:
        """Batch-resolve display names and website URLs for optional/incompatible hints."""
        unique_ids = list(dict.fromkeys(pid for pid in project_ids if pid))[:25]
        if not unique_ids:
            return {}
        result: dict[str, tuple[str, str | None]] = {}
        try:
            if platform == "modrinth":
                payload = await self._request_json(
                    "GET",
                    f"{MODRINTH_API_BASE}/projects",
                    params={"ids": json.dumps(unique_ids)},
                    platform_label="Modrinth",
                )
                for item in payload if isinstance(payload, list) else []:
                    if not isinstance(item, dict):
                        continue
                    pid = str(item.get("id") or "").strip()
                    slug = str(item.get("slug") or pid).strip()
                    if pid:
                        result[pid] = (
                            str(item.get("title") or slug),
                            f"https://modrinth.com/mod/{slug}",
                        )
            elif cf_api_key:
                int_ids = [int(pid) for pid in unique_ids if pid.isdigit()]
                if int_ids:
                    payload = await self._request_json(
                        "POST",
                        f"{CURSEFORGE_API_BASE}/mods",
                        json_body={"modIds": int_ids},
                        headers={"x-api-key": cf_api_key},
                        platform_label="CurseForge",
                    )
                    data = payload.get("data") if isinstance(payload, dict) else []
                    for item in data if isinstance(data, list) else []:
                        if not isinstance(item, dict):
                            continue
                        pid = str(item.get("id") or "").strip()
                        slug = str(item.get("slug") or pid).strip()
                        links = item.get("links") if isinstance(item.get("links"), dict) else {}
                        if pid:
                            result[pid] = (
                                str(item.get("name") or slug),
                                sanitize_https_url((links or {}).get("websiteUrl"))
                                or _cf_manual_url(slug, pid),
                            )
        except ModsCatalogError:
            return result
        return result

    async def resolve_install_plan(
        self,
        *,
        platform: ModPlatform,
        project_id: str,
        version_id: str | None,
        mc_version: str,
        loader: str,
        installed_by_key: dict[tuple[str, str], ServerMod],
        cf_api_key: str | None = None,
    ) -> ResolvedInstallBatch:
        """Resolve a primary mod and its recursive required dependencies (BFS, depth <= 3)."""
        clean_id = validate_mod_project_id(platform, project_id)
        if platform == "curseforge" and not cf_api_key:
            raise ModsApiKeyMissingError("CurseForge API key is not configured.")

        primary_file = await self._resolve_version_file(
            platform=platform,
            project_id=clean_id,
            version_id=version_id,
            mc_version=mc_version,
            loader=loader,
            cf_api_key=cf_api_key,
        )

        existing_primary = installed_by_key.get((platform, primary_file.project_id))
        primary_plan = ModPlanItem(
            platform=platform,
            project_id=primary_file.project_id,
            slug=primary_file.slug,
            name=primary_file.name,
            version_id=primary_file.version_id,
            version_name=primary_file.version_name,
            filename=primary_file.filename,
            file_size_bytes=primary_file.file_size_bytes,
            icon_url=primary_file.icon_url,
            website_url=primary_file.website_url,
            download_allowed=primary_file.download_allowed,
            manual_download_url=primary_file.manual_download_url,
            already_installed=existing_primary is not None
            and existing_primary.version_id == primary_file.version_id,
            is_primary=True,
            is_update=existing_primary is not None
            and existing_primary.version_id != primary_file.version_id,
            current_version_name=existing_primary.version_name if existing_primary else None,
        )

        visited: set[tuple[str, str]] = {(platform, primary_file.project_id)}
        queue: deque[tuple[str, str | None, int]] = deque(
            (dep_pid, dep_vid, 1) for dep_pid, dep_vid in primary_file.required_deps
        )
        dep_plans: list[ModPlanItem] = []
        files_to_download: list[ResolvedModFile] = []
        if primary_file.download_allowed and not primary_plan.already_installed:
            files_to_download.append(primary_file)

        blocked_items: list[ModPlanItem] = []
        if not primary_file.download_allowed:
            blocked_items.append(primary_plan)

        while queue:
            dep_pid, dep_vid, depth = queue.popleft()
            if (platform, dep_pid) in visited:
                continue
            if depth > MAX_DEPENDENCY_DEPTH:
                raise ModsDependencyLimitError(
                    f"Dependency chain exceeds maximum depth of {MAX_DEPENDENCY_DEPTH}."
                )
            if len(dep_plans) >= MAX_DEPENDENCIES:
                raise ModsDependencyLimitError(
                    f"Dependency count exceeds maximum of {MAX_DEPENDENCIES}."
                )
            visited.add((platform, dep_pid))

            existing_dep = installed_by_key.get((platform, dep_pid))
            if existing_dep is not None:
                dep_plans.append(
                    ModPlanItem(
                        platform=platform,
                        project_id=existing_dep.project_id,
                        slug=existing_dep.slug,
                        name=existing_dep.name,
                        version_id=existing_dep.version_id,
                        version_name=existing_dep.version_name,
                        filename=existing_dep.filename,
                        file_size_bytes=existing_dep.file_size_bytes,
                        icon_url=existing_dep.icon_url,
                        website_url=existing_dep.website_url,
                        download_allowed=True,
                        manual_download_url=None,
                        already_installed=True,
                        is_primary=False,
                        is_update=False,
                        current_version_name=existing_dep.version_name,
                    )
                )
                continue

            dep_file = await self._resolve_version_file(
                platform=platform,
                project_id=dep_pid,
                version_id=dep_vid,
                mc_version=mc_version,
                loader=loader,
                cf_api_key=cf_api_key,
            )
            dep_item = ModPlanItem(
                platform=platform,
                project_id=dep_file.project_id,
                slug=dep_file.slug,
                name=dep_file.name,
                version_id=dep_file.version_id,
                version_name=dep_file.version_name,
                filename=dep_file.filename,
                file_size_bytes=dep_file.file_size_bytes,
                icon_url=dep_file.icon_url,
                website_url=dep_file.website_url,
                download_allowed=dep_file.download_allowed,
                manual_download_url=dep_file.manual_download_url,
                already_installed=False,
                is_primary=False,
                is_update=False,
            )
            dep_plans.append(dep_item)
            if dep_file.download_allowed:
                files_to_download.append(dep_file)
            else:
                blocked_items.append(dep_item)

            for nested_pid, nested_vid in dep_file.required_deps:
                if (platform, nested_pid) not in visited:
                    queue.append((nested_pid, nested_vid, depth + 1))

        hint_ids = list(primary_file.optional_deps) + list(primary_file.incompatible_deps)
        hint_names = await self._resolve_hint_names(
            platform=platform,
            project_ids=hint_ids,
            cf_api_key=cf_api_key,
        )
        optional_hints = [
            ModPlanHint(
                platform=platform,
                project_id=pid,
                name=hint_names.get(pid, (pid, None))[0],
                dependency_type="optional",
                website_url=hint_names.get(pid, (pid, None))[1],
                already_installed=(platform, pid) in installed_by_key,
            )
            for pid in primary_file.optional_deps
        ]
        incompatible_hints = [
            ModPlanHint(
                platform=platform,
                project_id=pid,
                name=hint_names.get(pid, (pid, None))[0],
                dependency_type="incompatible",
                website_url=hint_names.get(pid, (pid, None))[1],
                already_installed=(platform, pid) in installed_by_key,
            )
            for pid in primary_file.incompatible_deps
        ]

        plan = ModPlanResponse(
            primary=primary_plan,
            dependencies=dep_plans,
            optional_dependencies=optional_hints,
            incompatible_mods=incompatible_hints,
            blocked_items=blocked_items,
            can_install=len(blocked_items) == 0,
        )
        return ResolvedInstallBatch(plan=plan, files_to_download=files_to_download)

    async def check_updates(
        self,
        *,
        server_id: str,
        mods: list[ServerMod],
        mc_version: str,
        loader: str,
        cf_api_key: str | None = None,
    ) -> tuple[list[ModUpdateCandidate], list[str]]:
        """Check for newer compatible versions across installed managed mods."""
        if not mods:
            return [], []

        signature = tuple(sorted((m.id, m.version_id) for m in mods))
        cache_key = (server_id, mc_version, loader, signature)
        now = time.monotonic()
        cached = self._update_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1], []

        candidates: list[ModUpdateCandidate] = []
        warnings: list[str] = []

        mr_mods = [m for m in mods if m.platform == "modrinth"]
        cf_mods = [m for m in mods if m.platform == "curseforge"]

        if mr_mods:
            mr_updates, mr_warnings = await self._check_modrinth_updates(
                mr_mods,
                mc_version=mc_version,
                loader=loader,
            )
            candidates.extend(mr_updates)
            warnings.extend(mr_warnings)

        if cf_mods:
            if not cf_api_key:
                warnings.append("CurseForge API key is missing; CurseForge mods were skipped.")
            else:
                cf_updates, cf_warnings = await self._check_curseforge_updates(
                    cf_mods,
                    mc_version=mc_version,
                    loader=loader,
                    api_key=cf_api_key,
                )
                candidates.extend(cf_updates)
                warnings.extend(cf_warnings)

        if not warnings:
            self._update_cache[cache_key] = (now + self._update_ttl, candidates)
        return candidates, warnings

    async def _check_modrinth_updates(
        self,
        mods: list[ServerMod],
        *,
        mc_version: str,
        loader: str,
    ) -> tuple[list[ModUpdateCandidate], list[str]]:
        updates: list[ModUpdateCandidate] = []
        warnings: list[str] = []
        with_sha512 = [m for m in mods if m.file_sha512]
        without_sha512 = [m for m in mods if not m.file_sha512]

        for offset in range(0, len(with_sha512), 100):
            chunk = with_sha512[offset : offset + 100]
            try:
                payload = await self._request_json(
                    "POST",
                    f"{MODRINTH_API_BASE}/version_files/update",
                    params={"algorithm": "sha512"},
                    json_body={
                        "hashes": [m.file_sha512 for m in chunk],
                        "loaders": [loader],
                        "game_versions": [mc_version],
                    },
                    platform_label="Modrinth",
                )
            except ModsCatalogError as exc:
                warnings.append(str(exc))
                continue

            if not isinstance(payload, dict):
                continue
            for mod in chunk:
                entry = payload.get(mod.file_sha512 or "")
                if not isinstance(entry, dict):
                    continue
                resolved = self._parse_modrinth_version(
                    entry=entry,
                    project_id=mod.project_id,
                    slug=mod.slug,
                    name=mod.name,
                    author=mod.author,
                    icon_url=mod.icon_url,
                    website_url=mod.website_url,
                )
                if resolved and resolved.version_id != mod.version_id:
                    updates.append(
                        ModUpdateCandidate(
                            mod_id=mod.id,
                            name=mod.name,
                            platform="modrinth",
                            project_id=mod.project_id,
                            current_version_id=mod.version_id,
                            current_version_name=mod.version_name,
                            latest_version_id=resolved.version_id,
                            latest_version_name=resolved.version_name,
                            latest_filename=resolved.filename,
                            latest_file_size_bytes=resolved.file_size_bytes,
                            published_at=resolved.published_at,
                            download_allowed=True,
                            manual_download_url=None,
                        )
                    )

        for mod in without_sha512:
            try:
                latest = await self._resolve_version_file(
                    platform="modrinth",
                    project_id=mod.project_id,
                    version_id=None,
                    mc_version=mc_version,
                    loader=loader,
                    cf_api_key=None,
                )
            except ModsCatalogError:
                continue
            if latest.version_id != mod.version_id:
                updates.append(
                    ModUpdateCandidate(
                        mod_id=mod.id,
                        name=mod.name,
                        platform="modrinth",
                        project_id=mod.project_id,
                        current_version_id=mod.version_id,
                        current_version_name=mod.version_name,
                        latest_version_id=latest.version_id,
                        latest_version_name=latest.version_name,
                        latest_filename=latest.filename,
                        latest_file_size_bytes=latest.file_size_bytes,
                        published_at=latest.published_at,
                        download_allowed=True,
                        manual_download_url=None,
                    )
                )
        return updates, warnings

    async def _check_curseforge_updates(
        self,
        mods: list[ServerMod],
        *,
        mc_version: str,
        loader: str,
        api_key: str,
    ) -> tuple[list[ModUpdateCandidate], list[str]]:
        updates: list[ModUpdateCandidate] = []
        warnings: list[str] = []

        async def _check_one(mod: ServerMod) -> ModUpdateCandidate | str | None:
            async with self._cf_semaphore:
                try:
                    latest = await self._resolve_version_file(
                        platform="curseforge",
                        project_id=mod.project_id,
                        version_id=None,
                        mc_version=mc_version,
                        loader=loader,
                        cf_api_key=api_key,
                    )
                except ModsCatalogError as exc:
                    return f"{mod.name}: {exc}"
                if latest.version_id != mod.version_id:
                    return ModUpdateCandidate(
                        mod_id=mod.id,
                        name=mod.name,
                        platform="curseforge",
                        project_id=mod.project_id,
                        current_version_id=mod.version_id,
                        current_version_name=mod.version_name,
                        latest_version_id=latest.version_id,
                        latest_version_name=latest.version_name,
                        latest_filename=latest.filename,
                        latest_file_size_bytes=latest.file_size_bytes,
                        published_at=latest.published_at,
                        download_allowed=latest.download_allowed,
                        manual_download_url=latest.manual_download_url,
                    )
                return None

        results = await asyncio.gather(*(_check_one(m) for m in mods))
        for item in results:
            if isinstance(item, ModUpdateCandidate):
                updates.append(item)
            elif isinstance(item, str):
                warnings.append(item)
        return updates, warnings
