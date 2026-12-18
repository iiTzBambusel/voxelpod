"""Minecraft version catalog fetching, TTL caching, and log version detection."""

from __future__ import annotations

import logging
import re
import time
from typing import Any, Literal

import httpx

from app import __version__
from app.schemas.server import ServerType, VersionCatalogResponse

logger = logging.getLogger("voxelpod.versions")

_VERSION_URLS: dict[ServerType, str] = {
    "VANILLA": "https://piston-meta.mojang.com/mc/game/version_manifest_v2.json",
    "PAPER": "https://fill.papermc.io/v3/projects/paper",
    "FABRIC": "https://meta.fabricmc.net/v2/versions/game",
    "NEOFORGE": "https://maven.neoforged.net/api/maven/versions/releases/net/neoforged/neoforge",
    "FORGE": "https://files.minecraftforge.net/net/minecraftforge/forge/promotions_slim.json",
}

_LOG_MC_VERSION_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"Starting minecraft server version\s+([A-Za-z0-9._-]+)", re.IGNORECASE),
    re.compile(r"Resolved version\s+([A-Za-z0-9._-]+)", re.IGNORECASE),
)

_MC_NUM_RE = re.compile(r"\d+")


def extract_mc_version_from_log(line: str) -> str | None:
    """Extract the actual Minecraft version from a server startup log line."""
    for pattern in _LOG_MC_VERSION_PATTERNS:
        match = pattern.search(line)
        if match:
            candidate = match.group(1).strip().rstrip(".,;:")
            if candidate and len(candidate) <= 32:
                return candidate
    return None


def _version_sort_key(version: str) -> tuple[int, ...]:
    nums = [int(part) for part in _MC_NUM_RE.findall(version)]
    while len(nums) < 4:
        nums.append(0)
    return tuple(nums[:4])


def parse_vanilla_manifest(data: Any) -> tuple[str | None, list[str]]:
    """Parse Mojang version_manifest_v2.json into (latest_release, release_versions)."""
    if not isinstance(data, dict):
        return None, []
    latest_obj = data.get("latest") or {}
    latest = latest_obj.get("release") if isinstance(latest_obj, dict) else None
    versions: list[str] = []
    for entry in data.get("versions") or []:
        if isinstance(entry, dict) and entry.get("type") == "release":
            vid = entry.get("id")
            if isinstance(vid, str) and vid:
                versions.append(vid)
    if not isinstance(latest, str) or not latest:
        latest = versions[0] if versions else None
    return latest, versions


def parse_paper_project(data: Any) -> tuple[str | None, list[str]]:
    """Parse PaperMC Fill v3 project JSON into (latest_stable, versions_newest_first)."""
    if not isinstance(data, dict):
        return None, []
    versions_map = data.get("versions")
    if not isinstance(versions_map, dict):
        return None, []

    versions: list[str] = []
    seen: set[str] = set()
    for group_list in versions_map.values():
        if not isinstance(group_list, list):
            continue
        for item in group_list:
            if not isinstance(item, str) or not item:
                continue
            lowered = item.lower()
            if any(tag in lowered for tag in ("-rc", "-pre", "-snapshot")):
                continue
            if item not in seen:
                seen.add(item)
                versions.append(item)

    latest = versions[0] if versions else None
    return latest, versions


def parse_fabric_game_versions(data: Any) -> tuple[str | None, list[str]]:
    """Parse Fabric Meta /v2/versions/game JSON into (latest_stable, stable_versions)."""
    if not isinstance(data, list):
        return None, []
    versions: list[str] = []
    for entry in data:
        if isinstance(entry, dict) and entry.get("stable") is True:
            vid = entry.get("version")
            if isinstance(vid, str) and vid:
                versions.append(vid)
    latest = versions[0] if versions else None
    return latest, versions


def _neoforge_to_mc_version(raw: str) -> tuple[str, bool] | None:
    is_beta = "-beta" in raw.lower() or "-alpha" in raw.lower()
    numeric_part = raw.split("-", maxsplit=1)[0]
    parts = numeric_part.split(".")
    if len(parts) < 3 or not all(p.isdigit() for p in parts[:3]):
        return None
    major, minor, patch = int(parts[0]), int(parts[1]), int(parts[2])
    if major >= 26:
        mc_ver = f"{major}.{minor}" if patch == 0 else f"{major}.{minor}.{patch}"
        return mc_ver, not is_beta
    if 20 <= major <= 25:
        mc_ver = f"1.{major}" if minor == 0 else f"1.{major}.{minor}"
        return mc_ver, not is_beta
    return None


def parse_neoforge_versions(data: Any) -> tuple[str | None, list[str]]:
    """Parse NeoForge Maven versions JSON into (latest_stable_mc, mc_versions_newest_first)."""
    if not isinstance(data, dict):
        return None, []
    raw_list = data.get("versions")
    if not isinstance(raw_list, list):
        return None, []

    versions: list[str] = []
    seen: set[str] = set()
    latest_stable: str | None = None

    for raw in reversed(raw_list):
        if not isinstance(raw, str):
            continue
        mapped = _neoforge_to_mc_version(raw)
        if mapped is None:
            continue
        mc_ver, is_stable = mapped
        if is_stable and latest_stable is None:
            latest_stable = mc_ver
        if mc_ver not in seen:
            seen.add(mc_ver)
            versions.append(mc_ver)

    if latest_stable is None and versions:
        latest_stable = versions[0]
    return latest_stable, versions


def parse_forge_promotions(data: Any) -> tuple[str | None, list[str]]:
    """Parse Forge promotions_slim.json into (latest_mc, mc_versions_newest_first)."""
    if not isinstance(data, dict):
        return None, []
    promos = data.get("promos")
    if not isinstance(promos, dict):
        return None, []

    seen: set[str] = set()
    for key in promos:
        if not isinstance(key, str):
            continue
        for suffix in ("-recommended", "-latest"):
            if key.endswith(suffix):
                mc_ver = key[: -len(suffix)].strip()
                if mc_ver:
                    seen.add(mc_ver)
                break

    versions = sorted(seen, key=_version_sort_key, reverse=True)
    latest = versions[0] if versions else None
    return latest, versions


_PARSERS = {
    "VANILLA": parse_vanilla_manifest,
    "PAPER": parse_paper_project,
    "FABRIC": parse_fabric_game_versions,
    "NEOFORGE": parse_neoforge_versions,
    "FORGE": parse_forge_promotions,
}


class VersionCatalogService:
    """Fetches and caches official Minecraft version lists with safe offline fallback."""

    def __init__(
        self,
        *,
        ttl_seconds: float = 900.0,
        fallback_ttl_seconds: float = 30.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._ttl_seconds = ttl_seconds
        self._fallback_ttl_seconds = fallback_ttl_seconds
        self._cache: dict[
            ServerType, tuple[float, str | None, list[str], Literal["cache", "fallback"]]
        ] = {}
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0, connect=3.0),
            headers={"User-Agent": f"VoxelPod/{__version__}"},
            follow_redirects=True,
            transport=transport,
        )

    async def aclose(self) -> None:
        """Close the underlying HTTP client."""
        await self._client.aclose()

    async def get_versions(self, mc_type: ServerType) -> VersionCatalogResponse:
        """Return cached or freshly fetched Minecraft versions for mc_type."""
        now = time.monotonic()
        cached = self._cache.get(mc_type)
        if cached is not None:
            cached_at, latest, versions, cached_source = cached
            ttl = self._ttl_seconds if cached_source == "cache" else self._fallback_ttl_seconds
            if (now - cached_at) < ttl:
                return VersionCatalogResponse(
                    mc_type=mc_type,
                    latest=latest,
                    versions=list(versions),
                    source=cached_source,
                )

        url = _VERSION_URLS[mc_type]
        parser = _PARSERS[mc_type]
        try:
            response = await self._client.get(url)
            response.raise_for_status()
            payload = response.json()
            latest, versions = parser(payload)
            if versions:
                self._cache[mc_type] = (now, latest, versions, "cache")
                source: Literal["live", "cache", "fallback"] = "live"
                return VersionCatalogResponse(
                    mc_type=mc_type,
                    latest=latest,
                    versions=list(versions),
                    source=source,
                )
        except (httpx.HTTPError, ValueError) as exc:
            logger.warning("Failed to fetch version catalog for %s: %s", mc_type, exc)

        if cached is not None and cached[3] == "cache":
            _, latest, versions, _ = cached
            return VersionCatalogResponse(
                mc_type=mc_type,
                latest=latest,
                versions=list(versions),
                source="cache",
            )

        self._cache[mc_type] = (now, None, [], "fallback")
        return VersionCatalogResponse(
            mc_type=mc_type,
            latest=None,
            versions=[],
            source="fallback",
        )
