"""Cached GitHub Releases update checker for VoxelPod."""

from __future__ import annotations

import asyncio
import re
import time
from datetime import UTC, datetime
from pathlib import Path
from urllib.parse import urlparse

import httpx

from app import __version__
from app.schemas.updates import DeploymentMode, UpdateCheckResponse

GITHUB_LATEST_RELEASE_URL = "https://api.github.com/repos/iiTzBambusel/voxelpod/releases/latest"
ALLOWED_RELEASE_URL_PREFIX = "https://github.com/iiTzBambusel/voxelpod/"
_SEMVER_RE = re.compile(r"^v?(\d+)\.(\d+)\.(\d+)$")
_SAFE_USER_AGENT = f"VoxelPod/{__version__} (+https://github.com/iiTzBambusel/voxelpod)"


def parse_stable_semver(raw: str | None) -> tuple[int, int, int] | None:
    """Parse a stable X.Y.Z or vX.Y.Z semantic version tuple, ignoring prereleases."""
    if not raw:
        return None
    match = _SEMVER_RE.fullmatch(raw.strip())
    if not match:
        return None
    return (int(match.group(1)), int(match.group(2)), int(match.group(3)))


def sanitize_release_url(raw: object, fallback_version: str | None) -> str | None:
    """Allow only clean https://github.com/iiTzBambusel/voxelpod/ URLs."""
    if isinstance(raw, str):
        cleaned = raw.strip()
        if (
            cleaned
            and len(cleaned) <= 512
            and not any(ord(ch) < 32 or ch.isspace() for ch in cleaned)
        ):
            parsed = urlparse(cleaned)
            if (
                parsed.scheme.lower() == "https"
                and parsed.netloc.lower() == "github.com"
                and cleaned.startswith(ALLOWED_RELEASE_URL_PREFIX)
            ):
                return cleaned

    if fallback_version and parse_stable_semver(fallback_version) is not None:
        normalized = fallback_version.strip().lstrip("v")
        return f"{ALLOWED_RELEASE_URL_PREFIX}releases/tag/v{normalized}"
    return None


def sanitize_release_notes(raw: object, max_chars: int = 8000) -> str | None:
    """Normalize line endings and strip unsafe control characters from release notes."""
    if not isinstance(raw, str):
        return None
    normalized = raw.replace("\r\n", "\n").replace("\r", "\n")
    cleaned = "".join(ch for ch in normalized if ch in ("\n", "\t") or ord(ch) >= 32).strip()
    if not cleaned:
        return None
    if len(cleaned) > max_chars:
        return f"{cleaned[:max_chars].rstrip()}\n..."
    return cleaned


def detect_deployment_mode() -> DeploymentMode:
    """Detect whether VoxelPod is running inside a container or natively on Linux."""
    if Path("/.dockerenv").exists() or Path("/run/.containerenv").exists():
        return "docker"
    return "native"


def _parse_datetime(raw: object) -> datetime | None:
    if not isinstance(raw, str) or not raw.strip():
        return None
    try:
        parsed = datetime.fromisoformat(raw.strip().replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed


class UpdateCheckService:
    """Backend-cached GitHub Releases client with offline fallback and ETag support."""

    def __init__(
        self,
        *,
        current_version: str = __version__,
        enabled: bool = True,
        deployment_mode: DeploymentMode | None = None,
        running_image_tag: str | None = None,
        ttl_seconds: float = 600.0,
        refresh_cooldown_seconds: float = 60.0,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._current_version = current_version
        self._enabled = enabled
        self._deployment_mode: DeploymentMode = deployment_mode or detect_deployment_mode()
        self._running_image_tag = running_image_tag
        self._ttl_seconds = ttl_seconds
        self._refresh_cooldown_seconds = refresh_cooldown_seconds
        self._client = httpx.AsyncClient(
            timeout=httpx.Timeout(5.0, connect=3.0),
            headers={
                "User-Agent": _SAFE_USER_AGENT,
                "Accept": "application/vnd.github+json",
                "X-GitHub-Api-Version": "2022-11-28",
            },
            transport=transport,
        )
        self._lock = asyncio.Lock()
        self._cached: UpdateCheckResponse | None = None
        self._cached_at_mono: float = 0.0
        self._last_fetch_mono: float = 0.0
        self._etag: str | None = None

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    async def check(self, *, force_refresh: bool = False) -> UpdateCheckResponse:
        """Return cached or freshly fetched update availability status."""
        if not self._enabled:
            return UpdateCheckResponse(
                enabled=False,
                current_version=self._current_version,
                deployment_mode=self._deployment_mode,
                running_image_tag=self._running_image_tag,
            )

        async with self._lock:
            now = time.monotonic()
            if self._cached is not None:
                if not force_refresh and (now - self._cached_at_mono) < self._ttl_seconds:
                    return self._cached
                if force_refresh and (now - self._last_fetch_mono) < self._refresh_cooldown_seconds:
                    return self._cached

            headers: dict[str, str] = {}
            if self._etag:
                headers["If-None-Match"] = self._etag

            self._last_fetch_mono = now
            checked_at = datetime.now(UTC)

            try:
                response = await self._client.get(GITHUB_LATEST_RELEASE_URL, headers=headers)
            except httpx.HTTPError:
                return self._failure_response(checked_at)

            if response.status_code == 304 and self._cached is not None:
                updated = self._cached.model_copy(update={"checked_at": checked_at})
                self._cached = updated
                self._cached_at_mono = now
                return updated

            if response.status_code != 200:
                return self._failure_response(checked_at)

            try:
                payload = response.json()
            except ValueError:
                return self._failure_response(checked_at)

            if not isinstance(payload, dict):
                return self._failure_response(checked_at)

            etag = response.headers.get("etag")
            if isinstance(etag, str) and etag.strip():
                self._etag = etag.strip()

            result = self._build_response(payload, checked_at)
            self._cached = result
            self._cached_at_mono = now
            return result

    def _failure_response(self, checked_at: datetime) -> UpdateCheckResponse:
        return UpdateCheckResponse(
            enabled=True,
            current_version=self._current_version,
            deployment_mode=self._deployment_mode,
            running_image_tag=self._running_image_tag,
            checked_at=checked_at,
            check_failed=True,
        )

    def _build_response(
        self,
        payload: dict[str, object],
        checked_at: datetime,
    ) -> UpdateCheckResponse:
        is_draft = bool(payload.get("draft"))
        is_prerelease = bool(payload.get("prerelease"))
        if is_draft or is_prerelease:
            return UpdateCheckResponse(
                enabled=True,
                current_version=self._current_version,
                deployment_mode=self._deployment_mode,
                running_image_tag=self._running_image_tag,
                update_available=False,
                checked_at=checked_at,
                check_failed=False,
            )

        raw_tag = payload.get("tag_name")
        latest_tuple = parse_stable_semver(raw_tag if isinstance(raw_tag, str) else None)
        current_tuple = parse_stable_semver(self._current_version)

        if latest_tuple is None:
            return UpdateCheckResponse(
                enabled=True,
                current_version=self._current_version,
                deployment_mode=self._deployment_mode,
                running_image_tag=self._running_image_tag,
                update_available=False,
                checked_at=checked_at,
                check_failed=False,
            )

        latest_version = f"{latest_tuple[0]}.{latest_tuple[1]}.{latest_tuple[2]}"
        update_available = current_tuple is not None and latest_tuple > current_tuple

        raw_name = payload.get("name")
        release_name = (
            raw_name.strip()[:128] if isinstance(raw_name, str) and raw_name.strip() else None
        )

        return UpdateCheckResponse(
            enabled=True,
            current_version=self._current_version,
            deployment_mode=self._deployment_mode,
            running_image_tag=self._running_image_tag,
            latest_version=latest_version,
            update_available=update_available,
            release_name=release_name,
            release_url=sanitize_release_url(payload.get("html_url"), latest_version),
            release_notes=sanitize_release_notes(payload.get("body")),
            published_at=_parse_datetime(payload.get("published_at")),
            checked_at=checked_at,
            check_failed=False,
        )
