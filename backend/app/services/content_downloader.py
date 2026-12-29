"""Verified async streaming downloader with atomic staging for mods and datapacks."""

from __future__ import annotations

import asyncio
import hashlib
import hmac
import os
import secrets
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from pathlib import Path
from urllib.parse import urljoin

import httpx

from app.security.downloads import (
    MAX_DOWNLOAD_REDIRECTS,
    DownloadHashMismatchError,
    DownloadInsufficientSpaceError,
    DownloadSecurityError,
    DownloadSizeLimitError,
    sanitize_download_filename,
    validate_cdn_download_url,
    validate_expected_hashes,
    verify_datapack_zip_structure,
    verify_zip_magic,
)
from app.security.paths import PathSecurityError, resolve_within_root
from app.services.backup_archive import get_free_disk_bytes

_REDIRECT_STATUSES: frozenset[int] = frozenset({301, 302, 303, 307, 308})
_DEFAULT_MIN_FREE_RESERVE_BYTES = 128 * 1024 * 1024


@dataclass(frozen=True, slots=True)
class StagedDownload:
    """Verified temporary download ready for atomic placement."""

    temp_path: Path
    target_path: Path
    filename: str
    size_bytes: int
    sha256: str
    sha512: str
    sha1: str


class ContentDownloadError(RuntimeError):
    """Raised when an upstream HTTP request fails during content download."""


def _open_exclusive_temp_file(temp_path: Path) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return os.open(temp_path, flags, 0o644)


def _prepare_staging_paths(
    target_dir: Path,
    disk_name: str,
    temp_prefix: str,
) -> tuple[Path, Path]:
    if target_dir.is_symlink():
        raise DownloadSecurityError("Target directory must not be a symlink.")
    target_dir.mkdir(parents=True, exist_ok=True)
    try:
        target_path = resolve_within_root(target_dir, disk_name, allow_symlinks=False)
        temp_path = resolve_within_root(
            target_dir,
            f"{temp_prefix}{secrets.token_hex(8)}",
            allow_symlinks=False,
        )
    except PathSecurityError as exc:
        raise DownloadSecurityError(str(exc)) from exc
    return target_path, temp_path


def _unlink_if_exists(path: Path) -> None:
    path.unlink(missing_ok=True)


async def download_verified_file(
    *,
    client: httpx.AsyncClient,
    url: str,
    allowed_hosts: frozenset[str],
    target_dir: Path,
    filename: str,
    expected_hashes: Mapping[str, str],
    max_bytes: int,
    temp_prefix: str = ".voxelpod-mod.tmp.",
    min_free_reserve_bytes: int = _DEFAULT_MIN_FREE_RESERVE_BYTES,
    require_zip_magic: bool = True,
    verify_datapack_zip: bool = False,
    allowed_extensions: tuple[str, ...] = (".jar",),
    target_disk_filename: str | None = None,
) -> StagedDownload:
    """Stream a remote file to a temporary path, verifying CDN host, size, format, and hashes."""
    if max_bytes <= 0:
        raise ValueError("max_bytes must be positive.")

    current_url = validate_cdn_download_url(url, allowed_hosts=allowed_hosts)
    safe_filename = sanitize_download_filename(filename, allowed_extensions=allowed_extensions)
    disk_name = target_disk_filename or safe_filename
    if target_disk_filename is not None:
        allow_exts = tuple(
            dict.fromkeys([*allowed_extensions, *(f"{ext}.disabled" for ext in allowed_extensions)])
        )
        disk_name = sanitize_download_filename(target_disk_filename, allowed_extensions=allow_exts)

    normalized_hashes = validate_expected_hashes(expected_hashes)
    target_path, temp_path = await asyncio.to_thread(
        _prepare_staging_paths,
        target_dir,
        disk_name,
        temp_prefix,
    )

    for _hop in range(MAX_DOWNLOAD_REDIRECTS + 1):
        try:
            async with client.stream(
                "GET",
                current_url,
                follow_redirects=False,
            ) as response:
                if response.status_code in _REDIRECT_STATUSES:
                    location = response.headers.get("location")
                    if not location:
                        raise DownloadSecurityError("Redirect response is missing Location header.")
                    next_url = urljoin(current_url, location)
                    current_url = validate_cdn_download_url(
                        next_url,
                        allowed_hosts=allowed_hosts,
                    )
                    continue

                if response.status_code >= 400:
                    raise ContentDownloadError(
                        f"CDN returned HTTP {response.status_code} "
                        f"while downloading '{safe_filename}'."
                    )

                raw_length = response.headers.get("content-length")
                content_length: int | None = None
                if raw_length is not None:
                    try:
                        content_length = int(raw_length.strip())
                    except ValueError as exc:
                        raise DownloadSecurityError(
                            "Invalid Content-Length header from CDN."
                        ) from exc
                    if content_length < 0:
                        raise DownloadSecurityError("Negative Content-Length header from CDN.")
                    if content_length > max_bytes:
                        raise DownloadSizeLimitError(
                            f"File '{safe_filename}' ({content_length} bytes) "
                            f"exceeds limit ({max_bytes} bytes)."
                        )

                free_bytes = await asyncio.to_thread(get_free_disk_bytes, target_dir)
                required_free = (content_length or 0) + min_free_reserve_bytes
                if free_bytes < required_free:
                    raise DownloadInsufficientSpaceError(
                        f"Insufficient free disk space for '{safe_filename}'."
                    )

                sha256_h = hashlib.sha256()
                sha512_h = hashlib.sha512()
                # Used solely to verify CurseForge/Modrinth SHA-1/MD5 metadata
                sha1_h = hashlib.sha1(usedforsecurity=False)
                md5_h = hashlib.md5(usedforsecurity=False)
                total_bytes = 0
                magic_buf = bytearray()
                magic_checked = not require_zip_magic

                fd = await asyncio.to_thread(_open_exclusive_temp_file, temp_path)
                try:
                    with os.fdopen(fd, "wb") as handle:
                        async for chunk in response.aiter_bytes(chunk_size=65_536):
                            if not chunk:
                                continue
                            total_bytes += len(chunk)
                            if total_bytes > max_bytes:
                                raise DownloadSizeLimitError(
                                    f"File '{safe_filename}' exceeds maximum "
                                    f"size of {max_bytes} bytes."
                                )
                            if not magic_checked:
                                magic_buf.extend(chunk[:4])
                                if len(magic_buf) >= 4:
                                    verify_zip_magic(bytes(magic_buf[:4]))
                                    magic_checked = True
                            sha256_h.update(chunk)
                            sha512_h.update(chunk)
                            sha1_h.update(chunk)
                            md5_h.update(chunk)
                            handle.write(chunk)
                        handle.flush()
                        os.fsync(handle.fileno())
                except Exception:
                    await asyncio.to_thread(_unlink_if_exists, temp_path)
                    raise

                if total_bytes == 0 or (require_zip_magic and not magic_checked):
                    await asyncio.to_thread(_unlink_if_exists, temp_path)
                    verify_zip_magic(bytes(magic_buf))

                actual_hashes = {
                    "sha256": sha256_h.hexdigest(),
                    "sha512": sha512_h.hexdigest(),
                    "sha1": sha1_h.hexdigest(),
                    "md5": md5_h.hexdigest(),
                }
                for algo, expected in normalized_hashes.items():
                    actual = actual_hashes[algo]
                    if not hmac.compare_digest(actual, expected):
                        await asyncio.to_thread(_unlink_if_exists, temp_path)
                        raise DownloadHashMismatchError(
                            f"Hash mismatch ({algo}) for downloaded file '{safe_filename}'."
                        )

                if verify_datapack_zip:
                    try:
                        await asyncio.to_thread(verify_datapack_zip_structure, temp_path)
                    except Exception:
                        await asyncio.to_thread(_unlink_if_exists, temp_path)
                        raise

                return StagedDownload(
                    temp_path=temp_path,
                    target_path=target_path,
                    filename=safe_filename,
                    size_bytes=total_bytes,
                    sha256=actual_hashes["sha256"],
                    sha512=actual_hashes["sha512"],
                    sha1=actual_hashes["sha1"],
                )
        except httpx.HTTPError as exc:
            await asyncio.to_thread(_unlink_if_exists, temp_path)
            raise ContentDownloadError(f"CDN download failed for '{safe_filename}': {exc}") from exc

    raise DownloadSecurityError(
        f"Too many redirects (>{MAX_DOWNLOAD_REDIRECTS}) while downloading."
    )


def commit_staged_downloads(staged: Sequence[StagedDownload]) -> None:
    """Atomically move all staged downloads to their final target paths."""
    for item in staged:
        os.replace(item.temp_path, item.target_path)


def cleanup_staged_downloads(staged: Sequence[StagedDownload]) -> None:
    """Remove any leftover temporary staged download files."""
    for item in staged:
        item.temp_path.unlink(missing_ok=True)
