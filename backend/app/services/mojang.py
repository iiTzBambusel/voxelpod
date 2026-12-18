"""SSRF-hardened Mojang profile lookup and skin PNG proxy with bounded TTL caches."""

from __future__ import annotations

import base64
import binascii
import json
import re
import time
import uuid
from collections import OrderedDict
from typing import Any, TypeVar
from urllib.parse import urlparse

import httpx

from app import __version__
from app.schemas.player import normalize_mc_uuid, validate_mc_username

MOJANG_PROFILE_URL = "https://api.mojang.com/users/profiles/minecraft/{username}"
MOJANG_SESSION_URL = "https://sessionserver.mojang.com/session/minecraft/profile/{uuid_hex}"
ALLOWED_TEXTURE_HOST = "textures.minecraft.net"
_TEXTURE_PATH_RE = re.compile(r"^/texture/[0-9a-f]{32,128}$")
PNG_SIGNATURE = b"\x89PNG\r\n\x1a\n"
MAX_SKIN_BYTES = 64 * 1024
MAX_PROFILE_CACHE_ENTRIES = 1024
MAX_SKIN_CACHE_ENTRIES = 512
_SAFE_USER_AGENT = f"VoxelPod/{__version__} (+https://github.com/iiTzBambusel/voxelpod)"

_CacheT = TypeVar("_CacheT")


class MojangServiceError(RuntimeError):
    """Base error for Mojang profile/skin lookups."""


class MojangPlayerNotFoundError(MojangServiceError):
    """Raised when Mojang reports no profile for a username."""


class MojangUpstreamError(MojangServiceError):
    """Raised when Mojang APIs fail, time out, or return malformed data."""


def validate_mojang_texture_url(raw_url: str) -> str:
    """Validate and upgrade a Mojang skin texture URL to strict HTTPS."""
    parsed = urlparse(raw_url.strip())
    if parsed.scheme.lower() not in {"http", "https"}:
        raise ValueError("Unsupported texture URL scheme.")
    if parsed.username is not None or parsed.password is not None or parsed.port is not None:
        raise ValueError("Texture URL must not contain credentials or explicit port.")
    if (parsed.hostname or "").lower() != ALLOWED_TEXTURE_HOST:
        raise ValueError("Texture URL host is not on the Mojang allowlist.")
    if parsed.query or parsed.fragment:
        raise ValueError("Texture URL must not contain query or fragment.")
    if not _TEXTURE_PATH_RE.fullmatch(parsed.path):
        raise ValueError("Texture URL path does not match Mojang texture format.")
    return f"https://{ALLOWED_TEXTURE_HOST}{parsed.path}"


class _BoundedTTLCache[T]:
    """Bounded LRU+TTL in-memory cache."""

    def __init__(self, max_entries: int) -> None:
        self._max_entries = max_entries
        self._items: OrderedDict[str, tuple[float, T]] = OrderedDict()

    def get(self, key: str) -> tuple[bool, T | None]:
        entry = self._items.get(key)
        if entry is None:
            return False, None
        expires_at, value = entry
        if time.monotonic() >= expires_at:
            self._items.pop(key, None)
            return False, None
        self._items.move_to_end(key)
        return True, value

    def set(self, key: str, value: T, ttl_seconds: float) -> None:
        if ttl_seconds <= 0:
            return
        self._items[key] = (time.monotonic() + ttl_seconds, value)
        self._items.move_to_end(key)
        while len(self._items) > self._max_entries:
            self._items.popitem(last=False)


class MojangProfileService:
    """Async client for Mojang username-to-UUID resolution and skin PNG fetching."""

    def __init__(
        self,
        *,
        transport: httpx.AsyncBaseTransport | None = None,
        profile_ttl_seconds: float = 900.0,
        skin_ttl_seconds: float = 21600.0,
        negative_ttl_seconds: float = 300.0,
        transient_error_ttl_seconds: float = 60.0,
    ) -> None:
        self._profile_ttl = profile_ttl_seconds
        self._skin_ttl = skin_ttl_seconds
        self._negative_ttl = negative_ttl_seconds
        self._transient_error_ttl = transient_error_ttl_seconds
        self._profile_cache: _BoundedTTLCache[tuple[str, str] | None] = _BoundedTTLCache(
            MAX_PROFILE_CACHE_ENTRIES
        )
        self._skin_cache: _BoundedTTLCache[bytes | None] = _BoundedTTLCache(MAX_SKIN_CACHE_ENTRIES)
        self._client = httpx.AsyncClient(
            follow_redirects=False,
            timeout=httpx.Timeout(10.0, connect=6.0),
            headers={"User-Agent": _SAFE_USER_AGENT},
            transport=transport,
        )

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    async def resolve_username(self, username: str) -> tuple[str, str]:
        """Resolve a Minecraft Java username to (canonical_name, hyphenated_uuid)."""
        clean_name = validate_mc_username(username)
        cache_key = clean_name.lower()
        hit, cached = self._profile_cache.get(cache_key)
        if hit:
            if cached is None:
                raise MojangPlayerNotFoundError(f"Minecraft player '{clean_name}' was not found.")
            return cached

        url = MOJANG_PROFILE_URL.format(username=clean_name)
        try:
            response = await self._client.get(url)
        except httpx.HTTPError as exc:
            raise MojangUpstreamError(f"Failed to contact Mojang profile API: {exc}") from exc

        if response.status_code in (404, 204):
            self._profile_cache.set(cache_key, None, self._negative_ttl)
            raise MojangPlayerNotFoundError(f"Minecraft player '{clean_name}' was not found.")

        if response.status_code != 200:
            raise MojangUpstreamError(f"Mojang profile API returned HTTP {response.status_code}.")

        try:
            payload = response.json()
        except ValueError as exc:
            raise MojangUpstreamError("Mojang profile API returned invalid JSON.") from exc

        if not isinstance(payload, dict) or not isinstance(payload.get("id"), str):
            raise MojangUpstreamError("Mojang profile API response is missing player UUID.")

        try:
            dashed_uuid = normalize_mc_uuid(payload["id"])
        except ValueError as exc:
            raise MojangUpstreamError("Mojang profile API returned an invalid UUID.") from exc

        raw_name = payload.get("name")
        canonical_name = clean_name
        if isinstance(raw_name, str) and raw_name.strip():
            try:
                canonical_name = validate_mc_username(raw_name)
            except ValueError:
                canonical_name = clean_name

        result = (canonical_name, dashed_uuid)
        self._profile_cache.set(cache_key, result, self._profile_ttl)
        return result

    async def get_skin_png(self, player_uuid: str) -> bytes | None:
        """Fetch and cache the raw Mojang skin PNG for an online-mode player UUID."""
        canonical_uuid = normalize_mc_uuid(player_uuid)
        if uuid.UUID(canonical_uuid).version == 3:
            return None

        uuid_hex = canonical_uuid.replace("-", "")
        hit, cached = self._skin_cache.get(uuid_hex)
        if hit:
            return cached

        session_url = MOJANG_SESSION_URL.format(uuid_hex=uuid_hex)
        try:
            session_resp = await self._client.get(session_url)
        except httpx.HTTPError:
            self._skin_cache.set(uuid_hex, None, self._transient_error_ttl)
            return None

        if session_resp.status_code in (204, 404):
            self._skin_cache.set(uuid_hex, None, self._negative_ttl)
            return None
        if session_resp.status_code != 200:
            self._skin_cache.set(uuid_hex, None, self._transient_error_ttl)
            return None

        try:
            session_payload = session_resp.json()
        except ValueError:
            self._skin_cache.set(uuid_hex, None, self._transient_error_ttl)
            return None

        texture_url = _extract_skin_texture_url(session_payload)
        if texture_url is None:
            self._skin_cache.set(uuid_hex, None, self._negative_ttl)
            return None

        try:
            safe_url = validate_mojang_texture_url(texture_url)
        except ValueError:
            self._skin_cache.set(uuid_hex, None, self._negative_ttl)
            return None

        png_bytes = await self._download_png(safe_url)
        if png_bytes is None:
            self._skin_cache.set(uuid_hex, None, self._transient_error_ttl)
            return None

        self._skin_cache.set(uuid_hex, png_bytes, self._skin_ttl)
        return png_bytes

    async def _download_png(self, safe_url: str) -> bytes | None:
        try:
            async with self._client.stream("GET", safe_url, follow_redirects=False) as resp:
                if resp.status_code != 200:
                    return None
                chunks: list[bytes] = []
                total = 0
                async for chunk in resp.aiter_bytes():
                    total += len(chunk)
                    if total > MAX_SKIN_BYTES:
                        return None
                    chunks.append(chunk)
        except httpx.HTTPError:
            return None

        data = b"".join(chunks)
        if len(data) < len(PNG_SIGNATURE) or not data.startswith(PNG_SIGNATURE):
            return None
        return data


def _extract_skin_texture_url(session_payload: object) -> str | None:
    if not isinstance(session_payload, dict):
        return None
    properties = session_payload.get("properties")
    if not isinstance(properties, list):
        return None

    for prop in properties:
        if not isinstance(prop, dict) or prop.get("name") != "textures":
            continue
        raw_b64 = prop.get("value")
        if not isinstance(raw_b64, str) or not raw_b64:
            continue
        try:
            decoded = base64.b64decode(raw_b64, validate=True)
            tex_payload: Any = json.loads(decoded.decode("utf-8"))
        except (binascii.Error, UnicodeDecodeError, ValueError):
            return None
        if not isinstance(tex_payload, dict):
            return None
        textures = tex_payload.get("textures")
        if not isinstance(textures, dict):
            return None
        skin = textures.get("SKIN")
        if not isinstance(skin, dict):
            return None
        url = skin.get("url")
        if isinstance(url, str) and url.strip():
            return url.strip()
    return None
