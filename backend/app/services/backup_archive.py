"""Non-blocking, security-hardened .tar.zst backup and atomic rollback archive engine."""

from __future__ import annotations

import fnmatch
import hashlib
import io
import math
import os
import re
import secrets
import shutil
import stat
import tarfile
import time
from dataclasses import dataclass
from pathlib import Path, PurePosixPath
from typing import Any, BinaryIO

import zstandard as zstd

from app.security.paths import PathSecurityError, resolve_within_root, safe_remove_tree
from app.services.server_properties import is_secret_property_key

HARD_EXCLUDED_FILENAMES: frozenset[str] = frozenset(
    {
        ".voxelpod-rcon-secret",
        ".voxelpod-cf-api-key",
        ".voxelpod-meta.json",
        ".rcon-cli.env",
        ".rcon-cli.yaml",
        "session.lock",
    }
)
MAX_EXTRACT_FILES = 500_000
MAX_EXCLUDE_PATTERNS = 50
MAX_EXCLUDE_LENGTH = 200
_COPY_CHUNK_SIZE = 65536
_MIN_SAFE_MTIME = 315_532_800.0  # 1980-01-01T00:00:00Z
_MAX_FUTURE_MTIME_SKEW_SECONDS = 86_400.0
_RCON_PASSWORD_LINE_RE = re.compile(r"^([ \t]*rcon\.password[ \t]*[=:])([^\r\n]*)(\r?\n?)$")
_SECRET_PROPERTY_LINE_RE = re.compile(r"^([ \t]*([A-Za-z0-9._-]+)[ \t]*[=:])([^\r\n]*)(\r?\n?)$")


class ArchiveError(RuntimeError):
    """Raised when creating, verifying, or extracting a backup archive fails."""


class InsufficientSpaceError(ArchiveError):
    """Raised when the target filesystem lacks sufficient free disk space."""


class ArchiveIntegrityError(ArchiveError):
    """Raised when an archive fails checksum verification or tar-slip/symlink checks."""


@dataclass(frozen=True, slots=True)
class ArchiveResult:
    """Metadata produced after writing a .tar.zst archive."""

    size_bytes: int
    uncompressed_bytes: int
    sha256: str
    file_count: int


class _HashingWriter:
    """Stream wrapper that hashes compressed bytes written to disk."""

    def __init__(self, wrapped: BinaryIO) -> None:
        self._wrapped = wrapped
        self._hasher = hashlib.sha256()
        self.bytes_written = 0

    def write(self, data: bytes | bytearray | memoryview) -> int:
        chunk = bytes(data)
        self._hasher.update(chunk)
        written = self._wrapped.write(chunk)
        self.bytes_written += written
        return written

    def flush(self) -> None:
        self._wrapped.flush()

    def hexdigest(self) -> str:
        return self._hasher.hexdigest()


def apply_safe_mtime(path: Path, mtime: float | None) -> None:
    """Best-effort restore of a regular file's mtime within safe bounds."""
    if mtime is None or not math.isfinite(mtime):
        return
    max_mtime = time.time() + _MAX_FUTURE_MTIME_SKEW_SECONDS
    if mtime < _MIN_SAFE_MTIME or mtime > max_mtime:
        return
    try:
        if path.is_symlink() or not path.is_file():
            return
        os.utime(path, (mtime, mtime))
    except (OSError, ValueError, OverflowError):
        return


def validate_exclude_paths(patterns: list[str]) -> list[str]:
    """Validate and normalize user-provided relative exclude patterns."""
    if len(patterns) > MAX_EXCLUDE_PATTERNS:
        raise ValueError(f"At most {MAX_EXCLUDE_PATTERNS} exclude patterns are allowed.")

    normalized: list[str] = []
    seen: set[str] = set()
    for raw in patterns:
        cleaned = raw.strip()
        if not cleaned:
            continue
        if len(cleaned) > MAX_EXCLUDE_LENGTH:
            raise ValueError(f"Exclude pattern exceeds {MAX_EXCLUDE_LENGTH} characters.")
        if "\x00" in cleaned or "\\" in cleaned or ":" in cleaned:
            raise PathSecurityError(f"Unsafe exclude pattern: {cleaned}")
        if cleaned.startswith("/"):
            raise PathSecurityError(f"Exclude pattern must be relative: {cleaned}")

        trimmed = cleaned.rstrip("/")
        if not trimmed:
            raise PathSecurityError(f"Invalid exclude pattern: {cleaned}")
        segments = trimmed.split("/")
        if any(seg in ("", ".", "..") for seg in segments):
            raise PathSecurityError(f"Exclude pattern contains unsafe segment: {cleaned}")

        canonical = "/".join(segments)
        if canonical not in seen:
            seen.add(canonical)
            normalized.append(canonical)

    return normalized


def _is_hard_excluded(filename: str) -> bool:
    lowered = filename.lower()
    if filename in HARD_EXCLUDED_FILENAMES or lowered.startswith(".rcon-cli."):
        return True
    return filename.startswith(".voxelpod-") and ".tmp." in filename


def _matches_user_exclude(rel_posix: str, filename: str, patterns: list[str]) -> bool:
    for pattern in patterns:
        if rel_posix == pattern or rel_posix.startswith(f"{pattern}/"):
            return True
        if "/" in pattern:
            if fnmatch.fnmatchcase(rel_posix, pattern):
                return True
        elif fnmatch.fnmatchcase(filename, pattern):
            return True
    return False


def sanitize_server_properties_bytes(raw: bytes) -> bytes:
    """Blank out rcon.password and other secret/password keys in server.properties bytes."""
    text = raw.decode("utf-8", errors="surrogateescape")
    lines = text.splitlines(keepends=True)
    updated: list[str] = []
    for line in lines:
        match = _SECRET_PROPERTY_LINE_RE.match(line)
        if match and is_secret_property_key(match.group(2)):
            updated.append(f"{match.group(1)}{match.group(4)}")
        else:
            updated.append(line)
    return "".join(updated).encode("utf-8", errors="surrogateescape")


def inject_server_properties_rcon_password(server_dir: Path, rcon_password: str) -> None:
    """Restore rcon.password inside server.properties atomically if the file exists."""
    target = resolve_within_root(server_dir, "server.properties", allow_symlinks=False)
    if not target.is_file():
        return

    raw = target.read_bytes()
    text = raw.decode("utf-8", errors="surrogateescape")
    lines = text.splitlines(keepends=True)
    replaced = False
    out_lines: list[str] = []
    for line in lines:
        match = _RCON_PASSWORD_LINE_RE.match(line)
        if match:
            out_lines.append(f"{match.group(1)}{rcon_password}{match.group(3)}")
            replaced = True
        else:
            out_lines.append(line)

    if not replaced:
        return

    tmp_path = resolve_within_root(
        server_dir,
        f".server.properties.tmp.{os.getpid()}",
        allow_symlinks=False,
    )
    payload = "".join(out_lines).encode("utf-8", errors="surrogateescape")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    fd = os.open(tmp_path, flags, 0o600)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(payload)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def get_free_disk_bytes(path: Path) -> int:
    """Return available bytes on the filesystem containing path."""
    target = path if path.exists() else path.parent
    return int(shutil.disk_usage(target).free)


def check_free_space(target_dir: Path, required_bytes: int, min_free_bytes: int) -> int:
    """Verify target_dir has at least required_bytes + min_free_bytes free."""
    free_bytes = get_free_disk_bytes(target_dir)
    needed = max(0, required_bytes) + max(0, min_free_bytes)
    if free_bytes < needed:
        free_mb = free_bytes / (1024 * 1024)
        needed_mb = needed / (1024 * 1024)
        raise InsufficientSpaceError(
            f"Insufficient disk space: {free_mb:.1f} MiB free, {needed_mb:.1f} MiB required."
        )
    return free_bytes


def _add_directory_entry(tar: tarfile.TarFile, rel_posix: str, mode: int) -> None:
    info = tarfile.TarInfo(name=rel_posix)
    info.type = tarfile.DIRTYPE
    info.mode = (mode & 0o0777) | 0o700
    tar.addfile(info)


def create_tar_zst_archive(
    source_dir: Path,
    backup_dir: Path,
    filename: str,
    *,
    zstd_level: int = 3,
    exclude_paths: list[str] | None = None,
    min_free_bytes: int = 0,
    metadata_bytes: bytes | None = None,
) -> ArchiveResult:
    """Stream source_dir into a .tar.zst archive atomically with secret exclusions."""
    if source_dir.is_symlink() or not source_dir.is_dir():
        raise ArchiveError(f"Server directory is missing or invalid: {source_dir}")

    backup_dir.mkdir(parents=True, exist_ok=True)
    if backup_dir.is_symlink():
        raise PathSecurityError(f"Backup directory must not be a symlink: {backup_dir}")

    patterns = validate_exclude_paths(exclude_paths or [])
    check_free_space(backup_dir, 0, min_free_bytes)

    final_path = resolve_within_root(backup_dir, filename, allow_symlinks=False)
    tmp_path = resolve_within_root(backup_dir, f"{filename}.tmp", allow_symlinks=False)
    if tmp_path.exists():
        tmp_path.unlink(missing_ok=True)

    uncompressed_bytes = 0
    file_count = 0
    resolved_source = source_dir.resolve()

    try:
        with open(tmp_path, "wb") as raw_handle:
            hasher = _HashingWriter(raw_handle)
            compressor = zstd.ZstdCompressor(level=zstd_level)
            with compressor.stream_writer(hasher, closefd=False) as zst_stream:
                with tarfile.open(fileobj=zst_stream, mode="w|") as tar:
                    for dirpath, dirnames, filenames in os.walk(source_dir, followlinks=False):
                        current_dir = Path(dirpath)
                        rel_dir = current_dir.relative_to(source_dir)
                        rel_dir_posix = rel_dir.as_posix() if rel_dir != Path(".") else ""

                        kept_dirs: list[str] = []
                        for dname in sorted(dirnames):
                            sub_path = current_dir / dname
                            if sub_path.is_symlink():
                                continue
                            rel_sub = f"{rel_dir_posix}/{dname}" if rel_dir_posix else dname
                            if _matches_user_exclude(rel_sub, dname, patterns):
                                continue
                            kept_dirs.append(dname)
                            dir_stat = sub_path.lstat()
                            _add_directory_entry(tar, rel_sub, dir_stat.st_mode)
                        dirnames[:] = kept_dirs

                        for fname in sorted(filenames):
                            if _is_hard_excluded(fname):
                                continue
                            file_path = current_dir / fname
                            try:
                                st = file_path.lstat()
                            except OSError:
                                continue
                            if stat.S_ISLNK(st.st_mode) or not stat.S_ISREG(st.st_mode):
                                continue
                            if not file_path.resolve().is_relative_to(resolved_source):
                                continue

                            rel_file = f"{rel_dir_posix}/{fname}" if rel_dir_posix else fname
                            if _matches_user_exclude(rel_file, fname, patterns):
                                continue

                            if rel_file == "server.properties":
                                sanitized = sanitize_server_properties_bytes(file_path.read_bytes())
                                info = tarfile.TarInfo(name=rel_file)
                                info.size = len(sanitized)
                                info.mtime = int(st.st_mtime)
                                info.mode = (st.st_mode & 0o0777) | 0o600
                                tar.addfile(info, io.BytesIO(sanitized))
                                uncompressed_bytes += len(sanitized)
                                file_count += 1
                                continue

                            info = tarfile.TarInfo(name=rel_file)
                            info.size = st.st_size
                            info.mtime = int(st.st_mtime)
                            info.mode = (st.st_mode & 0o0777) | 0o600
                            with open(file_path, "rb") as src_file:
                                tar.addfile(info, src_file)
                            uncompressed_bytes += st.st_size
                            file_count += 1

                    if metadata_bytes:
                        meta_info = tarfile.TarInfo(name=".voxelpod-meta.json")
                        meta_info.size = len(metadata_bytes)
                        meta_info.mtime = int(time.time())
                        meta_info.mode = 0o600
                        tar.addfile(meta_info, io.BytesIO(metadata_bytes))
                        uncompressed_bytes += len(metadata_bytes)
                        file_count += 1

            hasher.flush()
            os.fsync(raw_handle.fileno())

        os.replace(tmp_path, final_path)
        size_bytes = final_path.stat().st_size
        return ArchiveResult(
            size_bytes=size_bytes,
            uncompressed_bytes=uncompressed_bytes,
            sha256=hasher.hexdigest(),
            file_count=file_count,
        )
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise


def _compute_file_sha256(path: Path) -> str:
    hasher = hashlib.sha256()
    with open(path, "rb") as handle:
        while chunk := handle.read(_COPY_CHUNK_SIZE):
            hasher.update(chunk)
    return hasher.hexdigest()


def _validate_archive_member_path(raw_name: str) -> str:
    if "\x00" in raw_name or "\\" in raw_name:
        raise ArchiveIntegrityError(f"Unsafe archive entry path: {raw_name}")
    if raw_name.startswith("/") or (len(raw_name) >= 2 and raw_name[1] == ":"):
        raise ArchiveIntegrityError(f"Absolute archive entry path is forbidden: {raw_name}")

    cleaned = raw_name.strip("/")
    if not cleaned or cleaned == ".":
        return ""
    posix_path = PurePosixPath(cleaned)
    for part in posix_path.parts:
        if part in ("", "."):
            continue
        if part == "..":
            raise ArchiveIntegrityError(f"Path traversal entry in archive: {raw_name}")
    return posix_path.as_posix()


def extract_tar_zst_archive(
    archive_path: Path,
    servers_root: Path,
    server_id: str,
    *,
    expected_sha256: str | None = None,
    max_extract_bytes: int | None = None,
) -> Path:
    """Safely extract a .tar.zst archive into an isolated staging directory."""
    if archive_path.is_symlink() or not archive_path.is_file():
        raise ArchiveError(f"Backup archive not found: {archive_path}")

    if expected_sha256:
        actual_sha256 = _compute_file_sha256(archive_path)
        if actual_sha256.lower() != expected_sha256.lower():
            raise ArchiveIntegrityError("Backup archive SHA-256 verification failed.")

    servers_root.mkdir(parents=True, exist_ok=True)
    if servers_root.is_symlink():
        raise PathSecurityError(f"Servers root must not be a symlink: {servers_root}")

    staging_name = f".staging-{server_id}-{secrets.token_hex(6)}"
    staging_dir = resolve_within_root(servers_root, staging_name, allow_symlinks=False)
    staging_dir.mkdir(mode=0o755, exist_ok=False)

    total_extracted_bytes = 0
    total_files = 0

    try:
        with open(archive_path, "rb") as raw_handle:
            decompressor = zstd.ZstdDecompressor()
            with decompressor.stream_reader(raw_handle, closefd=False) as zst_stream:
                with tarfile.open(fileobj=zst_stream, mode="r|") as tar:
                    for member in tar:
                        if member.issym() or member.islnk():
                            raise ArchiveIntegrityError(
                                f"Links are forbidden in backup archives: {member.name}"
                            )
                        if member.isfifo() or member.ischr() or member.isblk() or member.isdev():
                            raise ArchiveIntegrityError(
                                f"Special device entries are forbidden in archives: {member.name}"
                            )
                        if not (member.isdir() or member.isreg()):
                            raise ArchiveIntegrityError(
                                f"Unsupported tar entry type for: {member.name}"
                            )

                        rel_posix = _validate_archive_member_path(member.name)
                        if not rel_posix:
                            continue

                        basename = PurePosixPath(rel_posix).name
                        if _is_hard_excluded(basename):
                            continue

                        target_path = resolve_within_root(
                            staging_dir,
                            rel_posix,
                            allow_symlinks=False,
                        )

                        if member.isdir():
                            target_path.mkdir(parents=True, exist_ok=True)
                            os.chmod(target_path, (member.mode & 0o0777) | 0o700)
                            continue

                        total_files += 1
                        if total_files > MAX_EXTRACT_FILES:
                            raise ArchiveIntegrityError(
                                f"Archive exceeds maximum entry count ({MAX_EXTRACT_FILES})."
                            )

                        target_path.parent.mkdir(parents=True, exist_ok=True)
                        extracted_obj = tar.extractfile(member)
                        if extracted_obj is None:
                            continue

                        with extracted_obj, open(target_path, "wb") as out_handle:
                            while chunk := extracted_obj.read(_COPY_CHUNK_SIZE):
                                total_extracted_bytes += len(chunk)
                                if (
                                    max_extract_bytes is not None
                                    and total_extracted_bytes > max_extract_bytes
                                ):
                                    raise InsufficientSpaceError(
                                        "Extracted archive size exceeds available disk space."
                                    )
                                out_handle.write(chunk)
                        os.chmod(target_path, (member.mode & 0o0777) | 0o600)
                        apply_safe_mtime(target_path, member.mtime)
        return staging_dir
    except Exception:
        safe_remove_tree(servers_root, staging_name)
        raise


def atomic_directory_swap(servers_root: Path, server_id: str, staging_dir: Path) -> None:
    """Atomically swap staging_dir into servers/<server_id> using <server_id>.old."""
    live_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
    old_dir = resolve_within_root(servers_root, f"{server_id}.old", allow_symlinks=False)

    if old_dir.exists():
        safe_remove_tree(servers_root, old_dir.name)

    moved_live = False
    if live_dir.exists():
        os.replace(live_dir, old_dir)
        moved_live = True

    try:
        os.replace(staging_dir, live_dir)
    except Exception:
        if moved_live and old_dir.exists() and not live_dir.exists():
            os.replace(old_dir, live_dir)
        raise

    if old_dir.exists():
        safe_remove_tree(servers_root, old_dir.name)


def list_server_file_tree(
    servers_root: Path,
    server_id: str,
    *,
    rel_path: str = "",
    depth: int = 1,
    max_entries: int = 200,
) -> tuple[bool, list[dict[str, Any]], bool]:
    """List non-secret directories and files under servers/<server_id>/ safely."""
    server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
    if not server_dir.is_dir():
        return False, [], False

    cleaned_rel = rel_path.strip().strip("/")
    if "\x00" in cleaned_rel or "\\" in cleaned_rel or ":" in cleaned_rel:
        raise PathSecurityError(f"Unsafe relative path: {rel_path}")
    target_dir = (
        resolve_within_root(server_dir, cleaned_rel, allow_symlinks=False)
        if cleaned_rel
        else server_dir
    )
    if not target_dir.is_dir():
        return True, [], False

    bounded_depth = max(1, min(depth, 3))
    truncated_any = False

    def _scan_dir(current_dir: Path, prefix: str, current_depth: int) -> list[dict[str, Any]]:
        nonlocal truncated_any
        dirs: list[os.DirEntry[str]] = []
        files: list[os.DirEntry[str]] = []
        try:
            with os.scandir(current_dir) as it:
                for entry in it:
                    if _is_hard_excluded(entry.name):
                        continue
                    if entry.is_symlink():
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        dirs.append(entry)
                    elif entry.is_file(follow_symlinks=False):
                        files.append(entry)
        except OSError:
            return []

        dirs.sort(key=lambda e: e.name.lower())
        files.sort(key=lambda e: e.name.lower())
        combined = dirs + files
        if len(combined) > max_entries:
            truncated_any = True
            combined = combined[:max_entries]

        nodes: list[dict[str, Any]] = []
        for entry in combined:
            rel_item = f"{prefix}/{entry.name}" if prefix else entry.name
            is_dir = entry.is_dir(follow_symlinks=False)
            if is_dir:
                has_children = False
                try:
                    with os.scandir(entry.path) as child_it:
                        for child in child_it:
                            if not _is_hard_excluded(child.name) and not child.is_symlink():
                                has_children = True
                                break
                except OSError:
                    has_children = False

                children = (
                    _scan_dir(Path(entry.path), rel_item, current_depth - 1)
                    if current_depth > 1 and has_children
                    else None
                )
                nodes.append(
                    {
                        "name": entry.name,
                        "path": rel_item,
                        "is_dir": True,
                        "has_children": has_children,
                        "size_bytes": None,
                        "children": children,
                    }
                )
            else:
                try:
                    size_bytes = entry.stat(follow_symlinks=False).st_size
                except OSError:
                    size_bytes = None
                nodes.append(
                    {
                        "name": entry.name,
                        "path": rel_item,
                        "is_dir": False,
                        "has_children": False,
                        "size_bytes": size_bytes,
                        "children": None,
                    }
                )
        return nodes

    entries = _scan_dir(target_dir, cleaned_rel, bounded_depth)
    return True, entries, truncated_any
