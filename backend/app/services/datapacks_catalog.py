"""Async Modrinth and CurseForge client for world datapacks, dependencies, and updates."""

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
from app.models.datapack import ServerDatapack
from app.schemas.datapacks import (
    DatapackDetailResponse,
    DatapackPlanHint,
    DatapackPlanItem,
    DatapackPlanResponse,
    DatapackPlatform,
    DatapackReleaseType,
    DatapackSearchItem,
    DatapackSearchResponse,
    DatapackSort,
    DatapackUpdateCandidate,
    DatapackVersionOut,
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
_CF_DATAPACKS_CLASS_ID = 6945
_CF_SORT_FIELD_MAP: dict[DatapackSort, int] = {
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


class DatapacksCatalogError(RuntimeError):
    """Base error for datapack catalog lookups."""


class DatapacksValidationError(DatapacksCatalogError):
    """Raised when datapack identifiers or query parameters are invalid."""


class DatapacksApiKeyMissingError(DatapacksCatalogError):
    """Raised when CurseForge is queried without a configured API key."""


class DatapacksAuthError(DatapacksCatalogError):
    """Raised when CurseForge rejects the configured API key."""


class DatapacksNotFoundError(DatapacksCatalogError):
    """Raised when a datapack project or compatible version is not found."""


class DatapacksUpstreamError(DatapacksCatalogError):
    """Raised when Modrinth or CurseForge API fails or times out."""


class DatapacksDependencyLimitError(DatapacksCatalogError):
    """Raised when dependency resolution exceeds depth or count limits."""


@dataclass(frozen=True, slots=True)
class ResolvedDatapackFile:
    """Downloadable file metadata for a specific datapack version."""

    platform: DatapackPlatform
    project_id: str
    slug: str
    name: str
    author: str | None
    icon_url: str | None
    website_url: str | None
    version_id: str
    version_name: str
    release_type: DatapackReleaseType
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
class ResolvedDatapackBatch:
    """Complete verified plan + downloadable file descriptors for installation/update."""

    plan: DatapackPlanResponse
    files_to_download: list[ResolvedDatapackFile]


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


def validate_datapack_project_id(platform: DatapackPlatform, project_id: str) -> str:
    """Validate a Modrinth or CurseForge datapack project identifier."""
    cleaned = project_id.strip()
    if platform == "curseforge":
        if not _CURSEFORGE_ID_RE.fullmatch(cleaned):
            raise DatapacksValidationError("CurseForge datapack project_id must be numeric.")
    elif not _MODRINTH_ID_RE.fullmatch(cleaned):
        raise DatapacksValidationError("Modrinth datapack project_id contains invalid characters.")
    return cleaned


def _cf_manual_url(slug: str, project_id: str, file_id: str | None = None) -> str:
    base = f"https://www.curseforge.com/minecraft/data-packs/{slug or project_id}"
    if file_id:
        return f"{base}/files/{file_id}"
    return base


class DatapacksCatalogService:
    """Async Modrinth and CurseForge client for world datapacks, dependencies, and updates."""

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
        self._search_cache: dict[tuple[Any, ...], tuple[float, DatapackSearchResponse]] = {}
        self._detail_cache: dict[tuple[Any, ...], tuple[float, DatapackDetailResponse]] = {}
        self._update_cache: dict[tuple[Any, ...], tuple[float, list[DatapackUpdateCandidate]]] = {}
        self._cf_semaphore = asyncio.Semaphore(4)

    @property
    def http_client(self) -> httpx.AsyncClient:
        """Expose underlying AsyncClient for verified CDN downloads."""
        return self._client

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    def invalidate_platform(self, platform: DatapackPlatform) -> None:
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
            raise DatapacksUpstreamError(f"{platform_label} API request failed: {exc}") from exc

        if response.status_code in (401, 403):
            raise DatapacksAuthError(f"{platform_label} API rejected authentication credentials.")
        if response.status_code == 404:
            raise DatapacksNotFoundError(f"Requested datapack was not found on {platform_label}.")
        if response.status_code == 429:
            raise DatapacksUpstreamError(
                f"{platform_label} API rate limit exceeded. Try again shortly."
            )
        if response.status_code >= 400:
            raise DatapacksUpstreamError(
                f"{platform_label} API returned HTTP {response.status_code}."
            )
        try:
            return response.json()
        except ValueError as exc:
            raise DatapacksUpstreamError(f"{platform_label} API returned invalid JSON.") from exc

    async def search(
        self,
        *,
        platform: DatapackPlatform,
        mc_version: str,
        query: str = "",
        sort: DatapackSort = "downloads",
        page: int = 1,
        page_size: int = 12,
        cf_api_key: str | None = None,
    ) -> DatapackSearchResponse:
        """Search datapacks compatible with a concrete Minecraft version."""
        clean_query = query.strip()
        clean_mc = mc_version.strip()
        safe_page = max(1, page)
        safe_size = max(1, min(page_size, 24))

        if platform == "curseforge" and not cf_api_key:
            raise DatapacksApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (platform, clean_mc, clean_query, sort, safe_page, safe_size)
        now = time.monotonic()
        cached = self._search_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        if platform == "modrinth":
            result = await self._search_modrinth(
                query=clean_query,
                mc_version=clean_mc,
                sort=sort,
                page=safe_page,
                page_size=safe_size,
            )
        else:
            if not cf_api_key:
                raise DatapacksApiKeyMissingError("CurseForge API key is not configured.")
            result = await self._search_curseforge(
                api_key=cf_api_key,
                query=clean_query,
                mc_version=clean_mc,
                sort=sort,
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
        sort: DatapackSort,
        page: int,
        page_size: int,
    ) -> DatapackSearchResponse:
        facets: list[list[str]] = [
            ["project_type:datapack"],
            [f"versions:{mc_version}"],
        ]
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

        items: list[DatapackSearchItem] = []
        for hit in hits if isinstance(hits, list) else []:
            if not isinstance(hit, dict):
                continue
            pid = str(hit.get("project_id") or "").strip()
            slug = str(hit.get("slug") or pid).strip()
            if not pid:
                continue
            items.append(
                DatapackSearchItem(
                    platform="modrinth",
                    project_id=pid,
                    slug=slug,
                    name=str(hit.get("title") or slug),
                    summary=str(hit.get("description") or ""),
                    author=str(hit.get("author")) if hit.get("author") else None,
                    icon_url=sanitize_https_url(hit.get("icon_url")),
                    website_url=f"https://modrinth.com/datapack/{slug}",
                    downloads=int(hit.get("downloads") or 0),
                    updated_at=_parse_datetime(hit.get("date_modified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return DatapackSearchResponse(
            platform="modrinth",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            curseforge_configured=True,
        )

    async def _search_curseforge(
        self,
        *,
        api_key: str,
        query: str,
        mc_version: str,
        sort: DatapackSort,
        page: int,
        page_size: int,
    ) -> DatapackSearchResponse:
        params: dict[str, Any] = {
            "gameId": _MINECRAFT_GAME_ID,
            "classId": _CF_DATAPACKS_CLASS_ID,
            "gameVersion": mc_version,
            "sortField": _CF_SORT_FIELD_MAP[sort],
            "sortOrder": "desc",
            "index": (page - 1) * page_size,
            "pageSize": page_size,
        }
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

        items: list[DatapackSearchItem] = []
        for pack in data if isinstance(data, list) else []:
            if not isinstance(pack, dict):
                continue
            pid = str(pack.get("id") or "").strip()
            slug = str(pack.get("slug") or pid).strip()
            if not pid:
                continue
            authors = pack.get("authors") or []
            author_name = (
                str(authors[0].get("name"))
                if isinstance(authors, list) and authors and isinstance(authors[0], dict)
                else None
            )
            logo = pack.get("logo") if isinstance(pack.get("logo"), dict) else {}
            links = pack.get("links") if isinstance(pack.get("links"), dict) else {}
            items.append(
                DatapackSearchItem(
                    platform="curseforge",
                    project_id=pid,
                    slug=slug,
                    name=str(pack.get("name") or slug),
                    summary=str(pack.get("summary") or ""),
                    author=author_name,
                    icon_url=sanitize_https_url(
                        (logo or {}).get("thumbnailUrl") or (logo or {}).get("url")
                    ),
                    website_url=sanitize_https_url((links or {}).get("websiteUrl"))
                    or _cf_manual_url(slug, pid),
                    downloads=int(pack.get("downloadCount") or 0),
                    updated_at=_parse_datetime(pack.get("dateModified")),
                )
            )

        total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
        return DatapackSearchResponse(
            platform="curseforge",
            items=items,
            total=total,
            page=page,
            page_size=page_size,
            total_pages=total_pages,
            curseforge_configured=True,
        )

    async def get_detail(
        self,
        *,
        platform: DatapackPlatform,
        project_id: str,
        mc_version: str,
        cf_api_key: str | None = None,
    ) -> DatapackDetailResponse:
        """Fetch datapack metadata and compatible versions for a concrete MC version."""
        clean_id = validate_datapack_project_id(platform, project_id)
        clean_mc = mc_version.strip()

        if platform == "curseforge" and not cf_api_key:
            raise DatapacksApiKeyMissingError("CurseForge API key is not configured.")

        cache_key = (platform, clean_id, clean_mc)
        now = time.monotonic()
        cached = self._detail_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        if platform == "modrinth":
            detail, _ = await self._fetch_modrinth_project_and_versions(clean_id, clean_mc)
        else:
            if not cf_api_key:
                raise DatapacksApiKeyMissingError("CurseForge API key is not configured.")
            detail, _ = await self._fetch_curseforge_project_and_versions(
                cf_api_key, clean_id, clean_mc
            )

        self._detail_cache[cache_key] = (now + self._detail_ttl, detail)
        return detail

    async def _fetch_modrinth_project_and_versions(
        self,
        project_id: str,
        mc_version: str,
    ) -> tuple[DatapackDetailResponse, list[ResolvedDatapackFile]]:
        project_payload, versions_payload = await asyncio.gather(
            self._request_json(
                "GET",
                f"{MODRINTH_API_BASE}/project/{project_id}",
                platform_label="Modrinth",
            ),
            self._request_json(
                "GET",
                f"{MODRINTH_API_BASE}/project/{project_id}/version",
                params={
                    "loaders": json.dumps(["datapack"]),
                    "game_versions": json.dumps([mc_version]),
                },
                platform_label="Modrinth",
            ),
        )
        if not isinstance(project_payload, dict):
            raise DatapacksUpstreamError("Modrinth returned invalid project payload.")
        project_type = str(project_payload.get("project_type") or "").lower()
        if project_type not in ("datapack", "mod"):
            raise DatapacksValidationError(
                f"Modrinth project '{project_id}' is not a datapack project."
            )

        pid = str(project_payload.get("id") or project_id)
        slug = str(project_payload.get("slug") or pid)
        name = str(project_payload.get("title") or slug)
        icon_url = sanitize_https_url(project_payload.get("icon_url"))
        website_url = f"https://modrinth.com/datapack/{slug}"

        resolved_files: list[ResolvedDatapackFile] = []
        versions_out: list[DatapackVersionOut] = []

        for ver in versions_payload if isinstance(versions_payload, list) else []:
            if not isinstance(ver, dict):
                continue
            ver_loaders = [str(item).lower() for item in (ver.get("loaders") or [])]
            if "datapack" not in ver_loaders:
                continue
            parsed = self._parse_modrinth_version(
                ver=ver,
                pid=pid,
                slug=slug,
                name=name,
                icon_url=icon_url,
                website_url=website_url,
            )
            if parsed is None:
                continue
            resolved_files.append(parsed)
            versions_out.append(
                DatapackVersionOut(
                    version_id=parsed.version_id,
                    version_name=parsed.version_name,
                    release_type=parsed.release_type,
                    published_at=parsed.published_at,
                    filename=parsed.filename,
                    file_size_bytes=parsed.file_size_bytes,
                    download_allowed=True,
                    mc_versions=[str(item) for item in (ver.get("game_versions") or [])],
                )
            )

        detail = DatapackDetailResponse(
            platform="modrinth",
            project_id=pid,
            slug=slug,
            name=name,
            summary=str(project_payload.get("description") or ""),
            author=None,
            icon_url=icon_url,
            website_url=website_url,
            downloads=int(project_payload.get("downloads") or 0),
            versions=versions_out,
        )
        return detail, resolved_files

    def _parse_modrinth_version(
        self,
        *,
        ver: dict[str, Any],
        pid: str,
        slug: str,
        name: str,
        icon_url: str | None,
        website_url: str,
    ) -> ResolvedDatapackFile | None:
        files = ver.get("files") or []
        if not isinstance(files, list) or not files:
            return None
        zip_files = [
            f
            for f in files
            if isinstance(f, dict) and str(f.get("filename") or "").lower().endswith(".zip")
        ]
        if not zip_files:
            return None
        chosen = next((f for f in zip_files if f.get("primary")), zip_files[0])
        try:
            filename = sanitize_download_filename(
                str(chosen.get("filename") or ""),
                allowed_extensions=(".zip",),
            )
            download_url = validate_cdn_download_url(
                str(chosen.get("url") or ""),
                allowed_hosts=MODRINTH_CDN_HOSTS,
            )
            raw_hashes = chosen.get("hashes")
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
        for dep in ver.get("dependencies") or []:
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

        raw_rel = str(ver.get("version_type") or "release").lower()
        release_type: DatapackReleaseType = (
            raw_rel if raw_rel in ("release", "beta", "alpha") else "release"  # type: ignore[assignment]
        )
        ver_id = str(ver.get("id") or "")
        ver_name = str(ver.get("version_number") or ver.get("name") or ver_id)
        return ResolvedDatapackFile(
            platform="modrinth",
            project_id=pid,
            slug=slug,
            name=name,
            author=None,
            icon_url=icon_url,
            website_url=website_url,
            version_id=ver_id,
            version_name=ver_name,
            release_type=release_type,
            published_at=_parse_datetime(ver.get("date_published")),
            filename=filename,
            file_size_bytes=int(chosen.get("size") or 0),
            download_url=download_url,
            hashes=hashes,
            download_allowed=True,
            manual_download_url=website_url,
            required_deps=tuple(req_deps),
            optional_deps=tuple(opt_deps),
            incompatible_deps=tuple(inc_deps),
        )

    async def _fetch_curseforge_project_and_versions(
        self,
        api_key: str,
        project_id: str,
        mc_version: str,
    ) -> tuple[DatapackDetailResponse, list[ResolvedDatapackFile]]:
        async with self._cf_semaphore:
            pack_payload, files_payload = await asyncio.gather(
                self._request_json(
                    "GET",
                    f"{CURSEFORGE_API_BASE}/mods/{project_id}",
                    headers={"x-api-key": api_key},
                    platform_label="CurseForge",
                ),
                self._request_json(
                    "GET",
                    f"{CURSEFORGE_API_BASE}/mods/{project_id}/files",
                    params={"gameVersion": mc_version, "pageSize": 50},
                    headers={"x-api-key": api_key},
                    platform_label="CurseForge",
                ),
            )
        pack = pack_payload.get("data") if isinstance(pack_payload, dict) else None
        if not isinstance(pack, dict):
            raise DatapacksUpstreamError("CurseForge returned invalid datapack metadata.")
        if int(pack.get("classId") or 0) != _CF_DATAPACKS_CLASS_ID:
            raise DatapacksValidationError(
                f"CurseForge project '{project_id}' is not a datapack project."
            )

        pid = str(pack.get("id") or project_id)
        slug = str(pack.get("slug") or pid)
        name = str(pack.get("name") or slug)
        authors = pack.get("authors") or []
        author_name = (
            str(authors[0].get("name"))
            if isinstance(authors, list) and authors and isinstance(authors[0], dict)
            else None
        )
        logo = pack.get("logo") if isinstance(pack.get("logo"), dict) else {}
        links = pack.get("links") if isinstance(pack.get("links"), dict) else {}
        icon_url = sanitize_https_url((logo or {}).get("thumbnailUrl") or (logo or {}).get("url"))
        website_url = sanitize_https_url((links or {}).get("websiteUrl")) or _cf_manual_url(
            slug, pid
        )

        files_data = files_payload.get("data") if isinstance(files_payload, dict) else []
        resolved_files: list[ResolvedDatapackFile] = []
        versions_out: list[DatapackVersionOut] = []

        for file_obj in files_data if isinstance(files_data, list) else []:
            if not isinstance(file_obj, dict):
                continue
            parsed = self._parse_curseforge_file(
                file_obj=file_obj,
                pid=pid,
                slug=slug,
                name=name,
                author=author_name,
                icon_url=icon_url,
                website_url=website_url,
            )
            if parsed is None:
                continue
            resolved_files.append(parsed)
            versions_out.append(
                DatapackVersionOut(
                    version_id=parsed.version_id,
                    version_name=parsed.version_name,
                    release_type=parsed.release_type,
                    published_at=parsed.published_at,
                    filename=parsed.filename,
                    file_size_bytes=parsed.file_size_bytes,
                    download_allowed=parsed.download_allowed,
                    mc_versions=[str(item) for item in (file_obj.get("gameVersions") or [])],
                )
            )

        detail = DatapackDetailResponse(
            platform="curseforge",
            project_id=pid,
            slug=slug,
            name=name,
            summary=str(pack.get("summary") or ""),
            author=author_name,
            icon_url=icon_url,
            website_url=website_url,
            downloads=int(pack.get("downloadCount") or 0),
            versions=versions_out,
        )
        return detail, resolved_files

    def _parse_curseforge_file(
        self,
        *,
        file_obj: dict[str, Any],
        pid: str,
        slug: str,
        name: str,
        author: str | None,
        icon_url: str | None,
        website_url: str,
    ) -> ResolvedDatapackFile | None:
        raw_filename = str(file_obj.get("fileName") or "").strip()
        try:
            filename = sanitize_download_filename(raw_filename, allowed_extensions=(".zip",))
        except DownloadSecurityError:
            return None

        file_id = str(file_obj.get("id") or "").strip()
        if not file_id:
            return None

        raw_url = file_obj.get("downloadUrl")
        is_available = file_obj.get("isAvailable", True) is not False
        download_url: str | None = None
        if isinstance(raw_url, str) and raw_url.strip():
            try:
                download_url = validate_cdn_download_url(
                    raw_url,
                    allowed_hosts=CURSEFORGE_CDN_HOSTS,
                )
            except DownloadSecurityError:
                download_url = None

        raw_hashes: dict[str, str] = {}
        for hash_entry in file_obj.get("hashes") or []:
            if not isinstance(hash_entry, dict):
                continue
            algo = hash_entry.get("algo")
            digest = str(hash_entry.get("value") or "").strip()
            if algo == 1 and digest:
                raw_hashes["sha1"] = digest
            elif algo == 2 and digest:
                raw_hashes["md5"] = digest

        hashes: dict[str, str] = {}
        if raw_hashes:
            try:
                hashes = validate_expected_hashes(raw_hashes)
            except DownloadSecurityError:
                hashes = {}

        download_allowed = bool(is_available and download_url and hashes)

        req_deps: list[tuple[str, str | None]] = []
        opt_deps: list[str] = []
        inc_deps: list[str] = []
        for dep in file_obj.get("dependencies") or []:
            if not isinstance(dep, dict):
                continue
            dep_pid = str(dep.get("modId") or "").strip()
            rel_type = dep.get("relationType")
            if not dep_pid:
                continue
            if rel_type == 3:
                req_deps.append((dep_pid, None))
            elif rel_type == 2:
                opt_deps.append(dep_pid)
            elif rel_type == 5:
                inc_deps.append(dep_pid)

        rel_map: dict[int, DatapackReleaseType] = {1: "release", 2: "beta", 3: "alpha"}
        release_type = rel_map.get(int(file_obj.get("releaseType") or 1), "release")
        ver_name = str(file_obj.get("displayName") or filename)
        return ResolvedDatapackFile(
            platform="curseforge",
            project_id=pid,
            slug=slug,
            name=name,
            author=author,
            icon_url=icon_url,
            website_url=website_url,
            version_id=file_id,
            version_name=ver_name,
            release_type=release_type,
            published_at=_parse_datetime(file_obj.get("fileDate")),
            filename=filename,
            file_size_bytes=int(file_obj.get("fileLength") or 0),
            download_url=download_url,
            hashes=hashes,
            download_allowed=download_allowed,
            manual_download_url=_cf_manual_url(slug, pid, file_id),
            required_deps=tuple(req_deps),
            optional_deps=tuple(opt_deps),
            incompatible_deps=tuple(inc_deps),
        )

    async def _resolve_project_version(
        self,
        *,
        platform: DatapackPlatform,
        project_id: str,
        mc_version: str,
        version_id: str | None = None,
        cf_api_key: str | None = None,
    ) -> ResolvedDatapackFile:
        clean_id = validate_datapack_project_id(platform, project_id)
        if platform == "modrinth":
            _, files = await self._fetch_modrinth_project_and_versions(clean_id, mc_version)
        else:
            if not cf_api_key:
                raise DatapacksApiKeyMissingError("CurseForge API key is not configured.")
            _, files = await self._fetch_curseforge_project_and_versions(
                cf_api_key, clean_id, mc_version
            )

        if not files:
            raise DatapacksNotFoundError(
                f"No compatible datapack version found for '{clean_id}' on Minecraft {mc_version}."
            )
        if version_id:
            chosen = next((item for item in files if item.version_id == version_id), None)
            if chosen is None:
                raise DatapacksNotFoundError(
                    f"Version '{version_id}' is not available for datapack '{clean_id}'."
                )
            return chosen
        return next((item for item in files if item.release_type == "release"), files[0])

    async def resolve_install_batch(
        self,
        *,
        platform: DatapackPlatform,
        project_id: str,
        mc_version: str,
        installed_by_project: dict[tuple[str, str], ServerDatapack],
        version_id: str | None = None,
        cf_api_key: str | None = None,
    ) -> ResolvedDatapackBatch:
        """Resolve primary datapack and recursive required datapack dependencies (BFS)."""
        primary_file = await self._resolve_project_version(
            platform=platform,
            project_id=project_id,
            mc_version=mc_version,
            version_id=version_id,
            cf_api_key=cf_api_key,
        )

        existing_primary = installed_by_project.get((platform, primary_file.project_id))
        primary_item = DatapackPlanItem(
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
            already_installed=existing_primary is not None,
            is_primary=True,
            is_update=existing_primary is not None
            and existing_primary.version_id != primary_file.version_id,
            current_version_name=existing_primary.version_name if existing_primary else None,
        )

        files_to_download: list[ResolvedDatapackFile] = []
        if primary_file.download_allowed and (
            existing_primary is None or existing_primary.version_id != primary_file.version_id
        ):
            files_to_download.append(primary_file)

        blocked_items: list[DatapackPlanItem] = []
        if not primary_file.download_allowed:
            blocked_items.append(primary_item)

        visited: set[str] = {primary_file.project_id}
        queue: deque[tuple[str, str | None, int]] = deque()
        for dep_pid, dep_vid in primary_file.required_deps:
            queue.append((dep_pid, dep_vid, 1))

        dep_items: list[DatapackPlanItem] = []
        optional_ids: list[str] = list(primary_file.optional_deps)
        incompatible_ids: list[str] = list(primary_file.incompatible_deps)
        non_datapack_req_ids: list[str] = []

        while queue:
            dep_pid, dep_vid, depth = queue.popleft()
            if dep_pid in visited:
                continue
            if depth > MAX_DEPENDENCY_DEPTH:
                raise DatapacksDependencyLimitError(
                    f"Dependency chain exceeds maximum depth of {MAX_DEPENDENCY_DEPTH}."
                )
            if len(dep_items) >= MAX_DEPENDENCIES:
                raise DatapacksDependencyLimitError(
                    f"Dependency count exceeds maximum limit of {MAX_DEPENDENCIES}."
                )
            visited.add(dep_pid)

            try:
                dep_file = await self._resolve_project_version(
                    platform=platform,
                    project_id=dep_pid,
                    mc_version=mc_version,
                    version_id=dep_vid,
                    cf_api_key=cf_api_key,
                )
            except DatapacksValidationError:
                # e.g. a CurseForge datapack referencing a regular mod (classId != 6945)
                non_datapack_req_ids.append(dep_pid)
                continue

            existing_dep = installed_by_project.get((platform, dep_file.project_id))
            item = DatapackPlanItem(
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
                already_installed=existing_dep is not None,
                is_primary=False,
                is_update=False,
                current_version_name=existing_dep.version_name if existing_dep else None,
            )
            dep_items.append(item)

            if existing_dep is None:
                if dep_file.download_allowed:
                    files_to_download.append(dep_file)
                else:
                    blocked_items.append(item)

            for nested_pid, nested_vid in dep_file.required_deps:
                if nested_pid not in visited:
                    queue.append((nested_pid, nested_vid, depth + 1))
            optional_ids.extend(dep_file.optional_deps)
            incompatible_ids.extend(dep_file.incompatible_deps)

        optional_hints: list[DatapackPlanHint] = []
        seen_opt: set[str] = set()
        for opt_pid in [*non_datapack_req_ids, *optional_ids]:
            if opt_pid in visited or opt_pid in seen_opt:
                continue
            seen_opt.add(opt_pid)
            installed_opt = installed_by_project.get((platform, opt_pid))
            optional_hints.append(
                DatapackPlanHint(
                    platform=platform,
                    project_id=opt_pid,
                    name=installed_opt.name if installed_opt else opt_pid,
                    dependency_type="optional",
                    website_url=(
                        installed_opt.website_url
                        if installed_opt
                        else (
                            f"https://modrinth.com/datapack/{opt_pid}"
                            if platform == "modrinth"
                            else _cf_manual_url(opt_pid, opt_pid)
                        )
                    ),
                    already_installed=installed_opt is not None,
                )
            )

        incompatible_hints: list[DatapackPlanHint] = []
        seen_inc: set[str] = set()
        for inc_pid in incompatible_ids:
            if inc_pid in seen_inc:
                continue
            seen_inc.add(inc_pid)
            installed_inc = installed_by_project.get((platform, inc_pid))
            if installed_inc is not None:
                incompatible_hints.append(
                    DatapackPlanHint(
                        platform=platform,
                        project_id=inc_pid,
                        name=installed_inc.name,
                        dependency_type="incompatible",
                        website_url=installed_inc.website_url,
                        already_installed=True,
                    )
                )

        plan = DatapackPlanResponse(
            primary=primary_item,
            dependencies=dep_items,
            optional_dependencies=optional_hints[:10],
            incompatible_datapacks=incompatible_hints,
            blocked_items=blocked_items,
            can_install=len(blocked_items) == 0,
        )
        return ResolvedDatapackBatch(plan=plan, files_to_download=files_to_download)

    async def check_updates(
        self,
        *,
        server_id: str,
        world_name: str,
        mc_version: str,
        installed_datapacks: list[ServerDatapack],
        cf_api_key: str | None = None,
    ) -> list[DatapackUpdateCandidate]:
        """Check for newer compatible versions of managed datapacks (cached for 5 min)."""
        if not installed_datapacks:
            return []

        fingerprint = tuple(
            sorted((dp.id, dp.version_id, dp.platform) for dp in installed_datapacks)
        )
        cache_key = (server_id, world_name, mc_version, fingerprint)
        now = time.monotonic()
        cached = self._update_cache.get(cache_key)
        if cached is not None and cached[0] > now:
            return cached[1]

        candidates: list[DatapackUpdateCandidate] = []
        for dp in installed_datapacks:
            if dp.platform == "curseforge" and not cf_api_key:
                continue
            try:
                latest = await self._resolve_project_version(
                    platform=dp.platform,  # type: ignore[arg-type]
                    project_id=dp.project_id,
                    mc_version=mc_version,
                    cf_api_key=cf_api_key,
                )
            except (DatapacksNotFoundError, DatapacksUpstreamError, DatapacksValidationError):
                continue

            if latest.version_id != dp.version_id:
                candidates.append(
                    DatapackUpdateCandidate(
                        datapack_id=dp.id,
                        name=dp.name,
                        platform=dp.platform,  # type: ignore[arg-type]
                        project_id=dp.project_id,
                        current_version_id=dp.version_id,
                        current_version_name=dp.version_name,
                        latest_version_id=latest.version_id,
                        latest_version_name=latest.version_name,
                        latest_filename=latest.filename,
                        latest_file_size_bytes=latest.file_size_bytes,
                        published_at=latest.published_at,
                        download_allowed=latest.download_allowed,
                        manual_download_url=latest.manual_download_url,
                    )
                )

        self._update_cache[cache_key] = (now + self._update_ttl, candidates)
        return candidates
