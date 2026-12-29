"""SSRF-hardened CDN URL, redirect, filename, hash, and magic-byte guards for content downloads."""

from __future__ import annotations

import json
import re
import zipfile
from collections.abc import Mapping
from pathlib import Path
from urllib.parse import urlparse

MODRINTH_CDN_HOSTS: frozenset[str] = frozenset({"cdn.modrinth.com"})
CURSEFORGE_CDN_HOSTS: frozenset[str] = frozenset({"edge.forgecdn.net", "mediafilez.forgecdn.net"})
ALL_CONTENT_CDN_HOSTS: frozenset[str] = MODRINTH_CDN_HOSTS | CURSEFORGE_CDN_HOSTS

MAX_DOWNLOAD_REDIRECTS = 3
MAX_DOWNLOAD_URL_LENGTH = 2048
ZIP_MAGIC_PREFIX = b"PK\x03\x04"

_SAFE_DOWNLOAD_FILENAME_RE = re.compile(r"^[A-Za-z0-9._+()\[\] -]{1,180}$")
_HASH_HEX_LENGTHS: dict[str, int] = {
    "sha512": 128,
    "sha256": 64,
    "sha1": 40,
    "md5": 32,
}
_HEX_RE = re.compile(r"^[0-9a-f]+$")


class DownloadSecurityError(ValueError):
    """Base error raised when an external content download violates security policy."""


class DownloadSizeLimitError(DownloadSecurityError):
    """Raised when a remote file exceeds the configured maximum size."""


class DownloadInsufficientSpaceError(DownloadSecurityError):
    """Raised when the host filesystem lacks sufficient free space for the download."""


class DownloadHashMismatchError(DownloadSecurityError):
    """Raised when the downloaded file fails cryptographic hash verification."""


class DownloadFormatError(DownloadSecurityError):
    """Raised when the downloaded file does not match the expected binary format."""


def validate_cdn_download_url(raw_url: str, *, allowed_hosts: frozenset[str]) -> str:
    """Validate that a download URL uses HTTPS on an explicitly allowlisted CDN host."""
    cleaned = raw_url.strip()
    if not cleaned:
        raise DownloadSecurityError("Download URL must not be empty.")
    if len(cleaned) > MAX_DOWNLOAD_URL_LENGTH:
        raise DownloadSecurityError("Download URL exceeds maximum allowed length.")
    if any(ord(ch) < 32 or ord(ch) == 127 or ch.isspace() for ch in cleaned):
        raise DownloadSecurityError(
            "Download URL contains forbidden whitespace or control characters."
        )

    parsed = urlparse(cleaned)
    if parsed.scheme.lower() != "https":
        raise DownloadSecurityError("Download URL must use HTTPS.")
    if parsed.username is not None or parsed.password is not None:
        raise DownloadSecurityError("Download URL must not contain embedded credentials.")
    try:
        port = parsed.port
    except ValueError as exc:
        raise DownloadSecurityError("Download URL contains an invalid port.") from exc
    if port is not None:
        raise DownloadSecurityError("Download URL must not specify an explicit port.")
    if parsed.fragment:
        raise DownloadSecurityError("Download URL must not contain a fragment.")

    hostname = (parsed.hostname or "").lower()
    if not hostname or hostname not in allowed_hosts:
        raise DownloadSecurityError(f"Download host '{hostname or 'unknown'}' is not allowlisted.")
    if not parsed.path or parsed.path == "/":
        raise DownloadSecurityError("Download URL must point to a file path.")
    return cleaned


def sanitize_download_filename(
    raw_name: str,
    *,
    allowed_extensions: tuple[str, ...] = (".jar",),
) -> str:
    """Validate and normalize a target filename, preventing path traversal or hidden files."""
    if not raw_name or raw_name != raw_name.strip():
        raise DownloadSecurityError(
            "Filename must not be empty or have leading/trailing whitespace."
        )
    if "\x00" in raw_name or "/" in raw_name or "\\" in raw_name or ":" in raw_name:
        raise DownloadSecurityError("Filename contains forbidden path characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_name):
        raise DownloadSecurityError("Filename contains forbidden control characters.")
    if ".." in raw_name or raw_name.startswith("."):
        raise DownloadSecurityError("Filename must not be hidden or contain '..'.")
    if Path(raw_name).name != raw_name:
        raise DownloadSecurityError("Filename must be a single path segment.")
    if not _SAFE_DOWNLOAD_FILENAME_RE.fullmatch(raw_name):
        raise DownloadSecurityError(
            "Filename contains unsupported characters or exceeds length limit."
        )

    lowered = raw_name.lower()
    if not any(lowered.endswith(ext.lower()) for ext in allowed_extensions):
        raise DownloadSecurityError(
            f"Filename must end with one of: {', '.join(allowed_extensions)}."
        )
    return raw_name


def validate_expected_hashes(hashes: Mapping[str, str]) -> dict[str, str]:
    """Validate and normalize expected cryptographic hashes (at least one required)."""
    normalized: dict[str, str] = {}
    for raw_algo, raw_digest in hashes.items():
        algo = raw_algo.strip().lower()
        expected_len = _HASH_HEX_LENGTHS.get(algo)
        if expected_len is None:
            continue
        digest = raw_digest.strip().lower()
        if len(digest) != expected_len or not _HEX_RE.fullmatch(digest):
            raise DownloadSecurityError(f"Invalid {algo} hash format.")
        normalized[algo] = digest

    if not normalized:
        raise DownloadSecurityError("At least one valid cryptographic hash is required.")
    return normalized


def verify_zip_magic(first_bytes: bytes) -> None:
    """Verify that the downloaded file starts with a ZIP/JAR local file header."""
    if len(first_bytes) < len(ZIP_MAGIC_PREFIX) or not first_bytes.startswith(ZIP_MAGIC_PREFIX):
        raise DownloadFormatError("Downloaded file is not a valid JAR/ZIP archive.")


MAX_DATAPACK_ZIP_ENTRIES = 50_000
MAX_PACK_MCMETA_BYTES = 256 * 1024


def verify_datapack_zip_structure(path: Path) -> None:
    """Verify without extracting that a datapack ZIP contains a valid root pack.mcmeta."""
    try:
        with zipfile.ZipFile(path, "r") as zf:
            infos = zf.infolist()
            if len(infos) > MAX_DATAPACK_ZIP_ENTRIES:
                raise DownloadFormatError(
                    f"Datapack archive exceeds maximum entry count ({MAX_DATAPACK_ZIP_ENTRIES})."
                )
            pack_info = next(
                (info for info in infos if info.filename == "pack.mcmeta" and not info.is_dir()),
                None,
            )
            if pack_info is None:
                raise DownloadFormatError("Datapack archive is missing a root pack.mcmeta file.")
            if pack_info.file_size > MAX_PACK_MCMETA_BYTES:
                raise DownloadFormatError("Datapack pack.mcmeta exceeds maximum allowed size.")
            with zf.open(pack_info, "r") as handle:
                raw = handle.read(MAX_PACK_MCMETA_BYTES + 1)
    except DownloadFormatError:
        raise
    except (zipfile.BadZipFile, OSError, ValueError) as exc:
        raise DownloadFormatError("Downloaded datapack is not a valid ZIP archive.") from exc

    if len(raw) > MAX_PACK_MCMETA_BYTES:
        raise DownloadFormatError("Datapack pack.mcmeta exceeds maximum allowed size.")

    try:
        parsed = json.loads(raw.decode("utf-8-sig"))
    except (UnicodeDecodeError, json.JSONDecodeError) as exc:
        raise DownloadFormatError("Datapack pack.mcmeta is not valid UTF-8 JSON.") from exc

    if not isinstance(parsed, dict) or not isinstance(parsed.get("pack"), dict):
        raise DownloadFormatError("Datapack pack.mcmeta must contain a 'pack' object.")
