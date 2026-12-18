"""Security-hardened per-server file explorer, inline editor, and ZIP64 streaming service."""

from __future__ import annotations

import asyncio
import contextlib
import errno
import os
import queue
import re
import secrets
import threading
import zipfile
from collections.abc import AsyncIterator, Iterable
from datetime import UTC, datetime
from pathlib import Path
from typing import IO, cast
from urllib.parse import quote

from fastapi import Request

from app.schemas.files import (
    FileBreadcrumb,
    FileContentResponse,
    FileEntryOut,
    FileListResponse,
    ReadOnlyReason,
)
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    safe_remove_tree,
    validate_server_id,
)
from app.services.backup_archive import (
    get_free_disk_bytes,
    sanitize_server_properties_bytes,
)

MAX_PATH_LENGTH = 500
MAX_SEGMENT_BYTES = 255
MAX_LIST_ENTRIES = 2000
MAX_EDIT_BYTES = 1_048_576  # 1 MiB
MAX_ZIP_FILES = 250_000
STREAM_CHUNK_SIZE = 65_536

_BINARY_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".jar",
        ".zip",
        ".tar",
        ".gz",
        ".zst",
        ".xz",
        ".bz2",
        ".7z",
        ".rar",
        ".mca",
        ".mcr",
        ".dat",
        ".dat_old",
        ".nbt",
        ".png",
        ".jpg",
        ".jpeg",
        ".gif",
        ".webp",
        ".ico",
        ".bmp",
        ".ogg",
        ".mp3",
        ".wav",
        ".mp4",
        ".webm",
        ".exe",
        ".dll",
        ".so",
        ".bin",
        ".class",
        ".db",
        ".sqlite",
        ".lock",
    }
)

_TEXT_EXTENSIONS: frozenset[str] = frozenset(
    {
        ".yml",
        ".yaml",
        ".toml",
        ".json",
        ".json5",
        ".cfg",
        ".conf",
        ".ini",
        ".properties",
        ".txt",
        ".log",
        ".md",
        ".mcmeta",
        ".xml",
        ".csv",
        ".tsv",
        ".sh",
        ".bat",
        ".cmd",
        ".env",
        ".list",
    }
)

_LEVEL_NAME_RE = re.compile(r"^[ \t]*level-name[ \t]*[=:]([^\r\n]*)$")


class FileExplorerError(RuntimeError):
    """Base error for per-server file explorer operations."""


class FileValidationError(FileExplorerError):
    """Raised when a path, filename, or request parameter is invalid."""


class FileForbiddenError(FileExplorerError):
    """Raised when a caller attempts to access or modify a protected file."""


class FileNotFoundOnDiskError(FileExplorerError):
    """Raised when a requested file or directory does not exist."""


class FileConflictError(FileExplorerError):
    """Raised when a target already exists or the server state prevents mutation."""


class FileTooLargeError(FileExplorerError):
    """Raised when an upload, edit, or ZIP stream exceeds configured size limits."""


class FileUnsupportedMediaError(FileExplorerError):
    """Raised when attempting to open a binary or non-UTF-8 file in the text editor."""


class _ZipStreamCancelled(RuntimeError):
    """Internal signal raised when the ZIP download client disconnects."""


class _StreamingQueueWriter:
    """Unseekable binary writer feeding compressed ZIP64 chunks into a bounded queue."""

    def __init__(
        self,
        chunk_queue: queue.Queue[bytes | BaseException | None],
        cancel_event: threading.Event,
    ) -> None:
        self._queue = chunk_queue
        self._cancel = cancel_event
        self._bytes_written = 0

    def writable(self) -> bool:
        return True

    def seekable(self) -> bool:
        return False

    def tell(self) -> int:
        return self._bytes_written

    def flush(self) -> None:
        return None

    def write(self, data: bytes | bytearray | memoryview) -> int:
        chunk = bytes(data)
        if not chunk:
            return 0
        while not self._cancel.is_set():
            try:
                self._queue.put(chunk, timeout=0.2)
                self._bytes_written += len(chunk)
                return len(chunk)
            except queue.Full:
                continue
        raise _ZipStreamCancelled("Client disconnected during ZIP download.")


def is_hidden_internal_name(name: str) -> bool:
    """Return True for VoxelPod or container internal secret or temporary files."""
    lowered = name.lower()
    return (
        lowered.startswith(".voxelpod-")
        or lowered.startswith(".server.properties.tmp.")
        or lowered.startswith(".rcon-cli.")
    )


def is_protected_server_properties(rel_posix: str) -> bool:
    """Return True if rel_posix refers to the root server.properties file."""
    return rel_posix.lower() == "server.properties"


def validate_entry_name(raw_name: str) -> str:
    """Validate a single file or directory name segment."""
    if not raw_name or raw_name != raw_name.strip():
        raise FileValidationError("Name must not be empty or have leading/trailing whitespace.")
    if raw_name in (".", ".."):
        raise FileValidationError("Name must not be '.' or '..'.")
    if "/" in raw_name or "\\" in raw_name or ":" in raw_name or "\x00" in raw_name:
        raise FileValidationError("Name contains forbidden path characters.")
    if any(ord(ch) < 32 or ord(ch) == 127 for ch in raw_name):
        raise FileValidationError("Name contains forbidden control characters.")
    if len(raw_name.encode("utf-8")) > MAX_SEGMENT_BYTES:
        raise FileValidationError(f"Name exceeds {MAX_SEGMENT_BYTES} bytes.")
    return raw_name


def normalize_rel_path(raw_path: str, *, allow_empty: bool = True) -> str:
    """Normalize and validate a relative POSIX path inside a server directory."""
    if len(raw_path) > MAX_PATH_LENGTH:
        raise FileValidationError(f"Path exceeds {MAX_PATH_LENGTH} characters.")
    if "\x00" in raw_path or "\\" in raw_path or ":" in raw_path:
        raise PathSecurityError("Path contains forbidden characters.")

    stripped = raw_path.strip()
    if stripped.startswith("/"):
        raise PathSecurityError("Path must be relative.")

    trimmed = stripped.strip("/")
    if not trimmed:
        if allow_empty:
            return ""
        raise FileValidationError("Path must not be empty.")

    segments = trimmed.split("/")
    validated: list[str] = []
    for segment in segments:
        if not segment or segment in (".", ".."):
            raise PathSecurityError("Path contains unsafe segment.")
        validated.append(validate_entry_name(segment))

    return "/".join(validated)


def assert_not_hidden_path(rel_posix: str, *, for_write: bool) -> None:
    """Reject access to hidden internal VoxelPod files at any depth."""
    if not rel_posix:
        return
    for segment in rel_posix.split("/"):
        if is_hidden_internal_name(segment):
            if for_write:
                raise FileForbiddenError("Internal VoxelPod files cannot be modified or created.")
            raise FileNotFoundOnDiskError("File or directory not found.")


def resolve_server_root(data_dir: Path, server_id: str, *, create: bool = False) -> Path:
    """Resolve and validate the server data root directory."""
    clean_id = validate_server_id(server_id)
    servers_root = resolve_within_root(data_dir, "servers", allow_symlinks=False)
    if create:
        servers_root.mkdir(parents=True, exist_ok=True)
    server_root = resolve_within_root(servers_root, clean_id, allow_symlinks=False)
    if create:
        server_root.mkdir(parents=True, exist_ok=True)
    return server_root


def resolve_target_path(server_root: Path, rel_posix: str) -> Path:
    """Resolve a normalized relative path within server_root without following symlinks."""
    if not rel_posix:
        if server_root.is_symlink():
            raise PathSecurityError("Server root must not be a symlink.")
        return server_root.resolve()
    target = resolve_within_root(server_root, rel_posix, allow_symlinks=False)
    if target.is_symlink():
        raise PathSecurityError("Symlinks are not allowed.")
    return target


def detect_world_name(server_root: Path) -> str:
    """Detect the configured Minecraft level-name from server.properties, defaulting to 'world'."""
    try:
        props_path = resolve_within_root(server_root, "server.properties", allow_symlinks=False)
    except PathSecurityError:
        return "world"
    if not props_path.is_file():
        return "world"
    try:
        text = props_path.read_text(encoding="utf-8", errors="replace")
    except OSError:
        return "world"

    for line in text.splitlines():
        match = _LEVEL_NAME_RE.match(line)
        if match:
            candidate = match.group(1).strip()
            if (
                candidate
                and "/" not in candidate
                and "\\" not in candidate
                and ".." not in candidate
            ):
                return candidate
    return "world"


def is_world_related_path(rel_posix: str, world_name: str) -> bool:
    """Return True if rel_posix is or resides inside the active world directories."""
    if not rel_posix:
        return False
    top = rel_posix.split("/", maxsplit=1)[0]
    return top in {world_name, f"{world_name}_nether", f"{world_name}_the_end"}


def is_likely_editable(name: str, size_bytes: int | None, *, read_only: bool) -> bool:
    """Return True if a file is a good candidate for the inline text editor."""
    if read_only or size_bytes is None or size_bytes > MAX_EDIT_BYTES:
        return False
    lowered = name.lower()
    suffix = Path(lowered).suffix
    if suffix in _BINARY_EXTENSIONS:
        return False
    if suffix in _TEXT_EXTENSIONS:
        return True
    return lowered in {
        "eula.txt",
        "ops.json",
        "whitelist.json",
        "banned-players.json",
        "banned-ips.json",
        "usercache.json",
    }


def build_breadcrumbs(rel_posix: str) -> list[FileBreadcrumb]:
    """Build breadcrumb trail for the given normalized relative path."""
    crumbs = [FileBreadcrumb(name="Server Root", path="")]
    if not rel_posix:
        return crumbs
    acc: list[str] = []
    for segment in rel_posix.split("/"):
        acc.append(segment)
        crumbs.append(FileBreadcrumb(name=segment, path="/".join(acc)))
    return crumbs


def deduplicate_paths(paths: Iterable[str]) -> list[str]:
    """Normalize, deduplicate, and collapse child paths covered by selected parent directories."""
    normalized: list[str] = []
    seen: set[str] = set()
    for raw in paths:
        rel = normalize_rel_path(raw, allow_empty=False)
        assert_not_hidden_path(rel, for_write=False)
        if rel not in seen:
            seen.add(rel)
            normalized.append(rel)

    # Sort shortest paths first so parent directories precede children.
    ordered = sorted(normalized, key=lambda item: (item.count("/"), len(item), item))
    kept: list[str] = []
    for item in ordered:
        if any(item == parent or item.startswith(f"{parent}/") for parent in kept):
            continue
        kept.append(item)
    return kept


def sanitize_download_filename(name: str, *, fallback: str = "download") -> str:
    """Sanitize a filename for Content-Disposition headers."""
    cleaned = re.sub(r"[\x00-\x1f\x7f\"\\;/]", "_", name).strip()
    return cleaned or fallback


def build_content_disposition(filename: str) -> str:
    """Build an RFC 6266 Content-Disposition attachment header value safely."""
    safe_utf8 = sanitize_download_filename(filename)
    ascii_fallback = safe_utf8.encode("ascii", errors="ignore").decode("ascii")
    ascii_fallback = re.sub(r"[^A-Za-z0-9._ -]", "_", ascii_fallback).strip() or "download"
    encoded = quote(safe_utf8, safe="")
    return f"attachment; filename=\"{ascii_fallback}\"; filename*=UTF-8''{encoded}"


def _entry_from_path(
    target: Path,
    rel_posix: str,
    *,
    world_name: str,
    read_only_mode: bool,
) -> FileEntryOut:
    stat_result = target.stat(follow_symlinks=False)
    is_dir = target.is_dir()
    protected_props = (not is_dir) and is_protected_server_properties(rel_posix)
    size_bytes = None if is_dir else int(stat_result.st_size)
    modified_at = datetime.fromtimestamp(stat_result.st_mtime, tz=UTC)
    read_only = read_only_mode or protected_props
    return FileEntryOut(
        name=target.name,
        path=rel_posix,
        is_dir=is_dir,
        size_bytes=size_bytes,
        modified_at=modified_at,
        read_only=read_only,
        managed_hint="config_editor" if protected_props else None,
        is_world_path=is_world_related_path(rel_posix, world_name),
        editable=(not is_dir) and is_likely_editable(target.name, size_bytes, read_only=read_only),
    )


def list_directory(
    data_dir: Path,
    server_id: str,
    raw_path: str,
    *,
    max_upload_bytes: int,
    read_only_mode: bool,
    runtime_state: str,
) -> FileListResponse:
    """List entries in a server directory safely without following symlinks."""
    rel_posix = normalize_rel_path(raw_path, allow_empty=True)
    assert_not_hidden_path(rel_posix, for_write=False)

    server_root = resolve_server_root(data_dir, server_id, create=False)
    free_bytes = get_free_disk_bytes(server_root if server_root.exists() else data_dir)

    if not server_root.exists():
        if rel_posix:
            raise FileNotFoundOnDiskError("Directory not found.")
        return FileListResponse(
            exists=False,
            current_path="",
            breadcrumbs=build_breadcrumbs(""),
            entries=[],
            truncated=False,
            max_upload_bytes=max_upload_bytes,
            max_edit_bytes=MAX_EDIT_BYTES,
            world_name="world",
            free_disk_bytes=free_bytes,
            read_only_mode=read_only_mode,
            runtime_state=runtime_state,
        )

    target_dir = resolve_target_path(server_root, rel_posix)
    if not target_dir.exists():
        raise FileNotFoundOnDiskError("Directory not found.")
    if not target_dir.is_dir():
        raise FileValidationError("Requested path is not a directory.")

    world_name = detect_world_name(server_root)
    dirs: list[os.DirEntry[str]] = []
    files: list[os.DirEntry[str]] = []

    with os.scandir(target_dir) as iterator:
        for entry in iterator:
            if is_hidden_internal_name(entry.name):
                continue
            if entry.is_symlink():
                continue
            if entry.is_dir(follow_symlinks=False):
                dirs.append(entry)
            elif entry.is_file(follow_symlinks=False):
                files.append(entry)

    dirs.sort(key=lambda item: item.name.lower())
    files.sort(key=lambda item: item.name.lower())
    combined = dirs + files
    truncated = len(combined) > MAX_LIST_ENTRIES
    if truncated:
        combined = combined[:MAX_LIST_ENTRIES]

    entries: list[FileEntryOut] = []
    for entry in combined:
        entry_rel = f"{rel_posix}/{entry.name}" if rel_posix else entry.name
        is_dir = entry.is_dir(follow_symlinks=False)
        try:
            stat_result = entry.stat(follow_symlinks=False)
        except OSError:
            continue
        protected_props = (not is_dir) and is_protected_server_properties(entry_rel)
        size_bytes = None if is_dir else int(stat_result.st_size)
        modified_at = datetime.fromtimestamp(stat_result.st_mtime, tz=UTC)
        read_only = read_only_mode or protected_props
        entries.append(
            FileEntryOut(
                name=entry.name,
                path=entry_rel,
                is_dir=is_dir,
                size_bytes=size_bytes,
                modified_at=modified_at,
                read_only=read_only,
                managed_hint="config_editor" if protected_props else None,
                is_world_path=is_world_related_path(entry_rel, world_name),
                editable=(not is_dir)
                and is_likely_editable(entry.name, size_bytes, read_only=read_only),
            )
        )

    return FileListResponse(
        exists=True,
        current_path=rel_posix,
        breadcrumbs=build_breadcrumbs(rel_posix),
        entries=entries,
        truncated=truncated,
        max_upload_bytes=max_upload_bytes,
        max_edit_bytes=MAX_EDIT_BYTES,
        world_name=world_name,
        free_disk_bytes=free_bytes,
        read_only_mode=read_only_mode,
        runtime_state=runtime_state,
    )


def read_text_file(
    data_dir: Path,
    server_id: str,
    raw_path: str,
    *,
    read_only_mode: bool,
    read_only_reason: ReadOnlyReason | None,
) -> FileContentResponse:
    """Read a UTF-8 text file (<= 1 MiB) safely, sanitizing root server.properties."""
    rel_posix = normalize_rel_path(raw_path, allow_empty=False)
    assert_not_hidden_path(rel_posix, for_write=False)

    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("File not found.")

    target = resolve_target_path(server_root, rel_posix)
    if not target.exists():
        raise FileNotFoundOnDiskError("File not found.")
    if not target.is_file():
        raise FileValidationError("Target path is not a regular file.")

    stat_result = target.stat(follow_symlinks=False)
    size_bytes = int(stat_result.st_size)
    if size_bytes > MAX_EDIT_BYTES:
        raise FileTooLargeError(
            "File exceeds the 1 MiB inline viewer/editor limit. Please download it instead."
        )

    raw = target.read_bytes()
    if b"\x00" in raw:
        raise FileUnsupportedMediaError("Binary files cannot be opened in the text editor.")

    protected_props = is_protected_server_properties(rel_posix)
    if protected_props:
        sanitized_bytes = sanitize_server_properties_bytes(raw)
        content = sanitized_bytes.decode("utf-8", errors="replace")
        return FileContentResponse(
            path=rel_posix,
            name=target.name,
            content=content,
            size_bytes=len(sanitized_bytes),
            modified_at=datetime.fromtimestamp(stat_result.st_mtime, tz=UTC),
            writable=False,
            read_only_reason="managed_config_editor",
            managed_hint="config_editor",
        )

    try:
        content = raw.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise FileUnsupportedMediaError(
            "Only UTF-8 text files can be opened in the text editor."
        ) from exc

    return FileContentResponse(
        path=rel_posix,
        name=target.name,
        content=content,
        size_bytes=size_bytes,
        modified_at=datetime.fromtimestamp(stat_result.st_mtime, tz=UTC),
        writable=not read_only_mode,
        read_only_reason=read_only_reason if read_only_mode else None,
        managed_hint=None,
    )


def write_text_file(
    data_dir: Path,
    server_id: str,
    raw_path: str,
    content: str,
) -> FileEntryOut:
    """Atomically write UTF-8 text content (<= 1 MiB) to an existing file."""
    rel_posix = normalize_rel_path(raw_path, allow_empty=False)
    assert_not_hidden_path(rel_posix, for_write=True)
    if is_protected_server_properties(rel_posix):
        raise FileForbiddenError(
            "server.properties is managed by the Config tab and cannot be edited here."
        )
    if "\x00" in content:
        raise FileValidationError("File content must not contain null bytes.")

    encoded = content.encode("utf-8")
    if len(encoded) > MAX_EDIT_BYTES:
        raise FileTooLargeError("Edited file content exceeds the 1 MiB limit.")

    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("File not found.")
    target = resolve_target_path(server_root, rel_posix)
    if not target.exists():
        raise FileNotFoundOnDiskError("File not found.")
    if not target.is_file():
        raise FileValidationError("Target path is not a regular file.")

    parent_dir = target.parent
    tmp_name = f".voxelpod-edit.tmp.{secrets.token_hex(6)}"
    tmp_path = resolve_within_root(parent_dir, tmp_name, allow_symlinks=False)
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    fd = os.open(tmp_path, flags, 0o644)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(encoded)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise

    world_name = detect_world_name(server_root)
    return _entry_from_path(target, rel_posix, world_name=world_name, read_only_mode=False)


def create_directory(
    data_dir: Path,
    server_id: str,
    raw_parent_path: str,
    raw_name: str,
) -> FileEntryOut:
    """Create a new subdirectory safely."""
    parent_rel = normalize_rel_path(raw_parent_path, allow_empty=True)
    assert_not_hidden_path(parent_rel, for_write=True)
    folder_name = validate_entry_name(raw_name)
    if is_hidden_internal_name(folder_name):
        raise FileForbiddenError("Internal VoxelPod names are reserved.")

    new_rel = f"{parent_rel}/{folder_name}" if parent_rel else folder_name
    server_root = resolve_server_root(data_dir, server_id, create=True)
    parent_dir = resolve_target_path(server_root, parent_rel)
    if not parent_dir.exists() or not parent_dir.is_dir():
        raise FileNotFoundOnDiskError("Parent directory not found.")

    target = resolve_target_path(server_root, new_rel)
    if target.exists():
        raise FileConflictError(f"'{folder_name}' already exists.")

    target.mkdir(exist_ok=False)
    world_name = detect_world_name(server_root)
    return _entry_from_path(target, new_rel, world_name=world_name, read_only_mode=False)


def rename_entry(
    data_dir: Path,
    server_id: str,
    raw_path: str,
    raw_new_name: str,
) -> FileEntryOut:
    """Rename a file or directory within the same parent folder."""
    rel_posix = normalize_rel_path(raw_path, allow_empty=False)
    assert_not_hidden_path(rel_posix, for_write=True)
    if is_protected_server_properties(rel_posix):
        raise FileForbiddenError(
            "server.properties is managed by the Config tab and cannot be renamed."
        )

    new_name = validate_entry_name(raw_new_name)
    if is_hidden_internal_name(new_name):
        raise FileForbiddenError("Internal VoxelPod names are reserved.")

    parent_rel = rel_posix.rsplit("/", maxsplit=1)[0] if "/" in rel_posix else ""
    new_rel = f"{parent_rel}/{new_name}" if parent_rel else new_name
    if is_protected_server_properties(new_rel):
        raise FileForbiddenError(
            "server.properties is managed by VoxelPod and cannot be overwritten."
        )

    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")

    source = resolve_target_path(server_root, rel_posix)
    if not source.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")
    if new_rel == rel_posix:
        world_name = detect_world_name(server_root)
        return _entry_from_path(source, rel_posix, world_name=world_name, read_only_mode=False)

    dest = resolve_target_path(server_root, new_rel)
    if dest.exists():
        raise FileConflictError(f"'{new_name}' already exists.")

    os.rename(source, dest)
    world_name = detect_world_name(server_root)
    return _entry_from_path(dest, new_rel, world_name=world_name, read_only_mode=False)


def delete_entry(data_dir: Path, server_id: str, raw_path: str) -> str:
    """Delete a file or directory safely without following symlinks."""
    rel_posix = normalize_rel_path(raw_path, allow_empty=False)
    assert_not_hidden_path(rel_posix, for_write=True)
    if is_protected_server_properties(rel_posix):
        raise FileForbiddenError(
            "server.properties is managed by the Config tab and cannot be deleted."
        )

    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")

    target = resolve_target_path(server_root, rel_posix)
    if not target.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")

    if target.is_dir():
        safe_remove_tree(server_root, rel_posix)
    else:
        target.unlink()
    return rel_posix


def bulk_delete_entries(data_dir: Path, server_id: str, raw_paths: list[str]) -> list[str]:
    """Validate all selected paths first, then delete them safely."""
    deduped = deduplicate_paths(raw_paths)
    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("Server directory not found.")

    validated_targets: list[tuple[str, Path]] = []
    for rel_posix in deduped:
        assert_not_hidden_path(rel_posix, for_write=True)
        if is_protected_server_properties(rel_posix):
            raise FileForbiddenError(
                "server.properties is managed by the Config tab and cannot be deleted."
            )
        target = resolve_target_path(server_root, rel_posix)
        if not target.exists():
            raise FileNotFoundOnDiskError(f"Path not found: {rel_posix}")
        validated_targets.append((rel_posix, target))

    deleted: list[str] = []
    for rel_posix, target in validated_targets:
        if target.is_dir():
            safe_remove_tree(server_root, rel_posix)
        elif target.exists():
            target.unlink()
        deleted.append(rel_posix)
    return deleted


def prepare_upload_target(
    data_dir: Path,
    server_id: str,
    raw_parent_path: str,
    raw_filename: str,
    raw_relative_path: str | None,
    *,
    overwrite: bool,
    content_length: int | None,
    max_upload_bytes: int,
) -> tuple[Path, Path, str]:
    """Validate upload target paths, space, and conflicts, returning (target, tmp, rel_posix)."""
    parent_rel = normalize_rel_path(raw_parent_path, allow_empty=True)
    assert_not_hidden_path(parent_rel, for_write=True)

    if raw_relative_path is not None and raw_relative_path.strip():
        nested_rel = normalize_rel_path(raw_relative_path, allow_empty=False)
        final_rel = f"{parent_rel}/{nested_rel}" if parent_rel else nested_rel
    else:
        clean_filename = validate_entry_name(raw_filename)
        final_rel = f"{parent_rel}/{clean_filename}" if parent_rel else clean_filename

    assert_not_hidden_path(final_rel, for_write=True)
    if is_protected_server_properties(final_rel):
        raise FileForbiddenError(
            "server.properties is managed by the Config tab and cannot be overwritten."
        )

    if content_length is not None and content_length > max_upload_bytes:
        limit_mb = max_upload_bytes // (1024 * 1024)
        raise FileTooLargeError(f"File exceeds the maximum upload size of {limit_mb} MB.")

    server_root = resolve_server_root(data_dir, server_id, create=True)
    target_path = resolve_target_path(server_root, final_rel)
    target_parent = target_path.parent

    # Ensure intermediate directories are created safely without traversing symlinks.
    if not target_parent.exists():
        current = server_root
        rel_dir = target_parent.relative_to(server_root.resolve())
        for part in rel_dir.parts:
            current = current / part
            if current.is_symlink():
                raise PathSecurityError(f"Symlink detected in upload path: {current}")
            if current.exists() and not current.is_dir():
                raise FileConflictError(f"Path '{current.name}' already exists as a file.")
            current.mkdir(exist_ok=True)
    elif target_parent.is_symlink() or not target_parent.is_dir():
        raise FileValidationError("Upload destination parent is not a valid directory.")

    if target_path.exists():
        if target_path.is_dir():
            raise FileConflictError("Cannot overwrite a directory with a file.")
        if not overwrite:
            raise FileConflictError(f"File '{final_rel}' already exists.")

    free_bytes = get_free_disk_bytes(target_parent)
    if content_length is not None and content_length > free_bytes:
        raise FileTooLargeError("Insufficient free disk space for this upload.")

    tmp_name = f".voxelpod-upload.tmp.{secrets.token_hex(6)}"
    tmp_path = resolve_within_root(target_parent, tmp_name, allow_symlinks=False)
    return target_path, tmp_path, final_rel


def _open_temp_upload_fd(tmp_path: Path) -> int:
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW
    return os.open(tmp_path, flags, 0o644)


async def save_uploaded_stream(
    request: Request,
    data_dir: Path,
    server_id: str,
    *,
    parent_path: str,
    filename: str,
    relative_path: str | None,
    overwrite: bool,
    max_upload_bytes: int,
) -> FileEntryOut:
    """Stream raw request body into an atomic temp file with hard byte-limit enforcement."""
    raw_content_length = request.headers.get("content-length")
    content_length: int | None = None
    if raw_content_length is not None:
        try:
            content_length = int(raw_content_length)
            if content_length < 0:
                content_length = None
        except ValueError:
            content_length = None

    target_path, tmp_path, final_rel = await asyncio.to_thread(
        prepare_upload_target,
        data_dir,
        server_id,
        parent_path,
        filename,
        relative_path,
        overwrite=overwrite,
        content_length=content_length,
        max_upload_bytes=max_upload_bytes,
    )

    total_written = 0
    replaced = False
    fd = await asyncio.to_thread(_open_temp_upload_fd, tmp_path)
    try:
        with os.fdopen(fd, "wb") as handle:
            async for chunk in request.stream():
                if not chunk:
                    continue
                total_written += len(chunk)
                if total_written > max_upload_bytes:
                    limit_mb = max_upload_bytes // (1024 * 1024)
                    raise FileTooLargeError(
                        f"File exceeds the maximum upload size of {limit_mb} MB."
                    )
                await asyncio.to_thread(handle.write, chunk)

            await asyncio.to_thread(handle.flush)
            await asyncio.to_thread(os.fsync, handle.fileno())

        await asyncio.to_thread(os.replace, tmp_path, target_path)
        replaced = True
    finally:
        if not replaced:
            with contextlib.suppress(OSError):
                tmp_path.unlink(missing_ok=True)

    server_root = resolve_server_root(data_dir, server_id, create=False)
    world_name = await asyncio.to_thread(detect_world_name, server_root)
    return await asyncio.to_thread(
        _entry_from_path,
        target_path,
        final_rel,
        world_name=world_name,
        read_only_mode=False,
    )


def resolve_download_target(
    data_dir: Path,
    server_id: str,
    raw_path: str,
) -> tuple[Path, str, bool]:
    """Validate and resolve a file or folder download target.

    Returns (absolute_path, rel_posix, is_dir).
    """
    rel_posix = normalize_rel_path(raw_path, allow_empty=True)
    assert_not_hidden_path(rel_posix, for_write=False)

    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")

    target = resolve_target_path(server_root, rel_posix)
    if not target.exists():
        raise FileNotFoundOnDiskError("File or directory not found.")
    return target, rel_posix, target.is_dir()


def validate_bulk_zip_targets(
    data_dir: Path,
    server_id: str,
    raw_paths: list[str],
) -> list[tuple[Path, str, bool]]:
    """Validate and deduplicate multiple paths for a ZIP64 download."""
    deduped = deduplicate_paths(raw_paths)
    server_root = resolve_server_root(data_dir, server_id, create=False)
    if not server_root.exists():
        raise FileNotFoundOnDiskError("Server directory not found.")

    targets: list[tuple[Path, str, bool]] = []
    for rel_posix in deduped:
        target = resolve_target_path(server_root, rel_posix)
        if not target.exists():
            raise FileNotFoundOnDiskError(f"Path not found: {rel_posix}")
        targets.append((target, rel_posix, target.is_dir()))
    return targets


def _write_single_file_to_zip(
    zf: zipfile.ZipFile,
    abs_path: Path,
    rel_posix: str,
    arc_posix: str,
    *,
    file_count: int,
    raw_bytes: int,
    max_zip_bytes: int | None,
) -> tuple[int, int]:
    if file_count >= MAX_ZIP_FILES:
        raise FileTooLargeError(f"ZIP download exceeds {MAX_ZIP_FILES} files.")
    try:
        stat_result = abs_path.stat(follow_symlinks=False)
    except OSError:
        return file_count, raw_bytes

    next_raw = raw_bytes + int(stat_result.st_size)
    if max_zip_bytes is not None and next_raw > max_zip_bytes:
        raise FileTooLargeError("ZIP download exceeds the configured maximum download size.")

    if is_protected_server_properties(rel_posix):
        try:
            sanitized = sanitize_server_properties_bytes(abs_path.read_bytes())
        except OSError:
            return file_count, raw_bytes
        zi = zipfile.ZipInfo(filename=arc_posix)
        zi.date_time = datetime.fromtimestamp(stat_result.st_mtime, tz=UTC).timetuple()[:6]
        zi.compress_type = zipfile.ZIP_DEFLATED
        zf.writestr(zi, sanitized)
        return file_count + 1, next_raw

    try:
        zf.write(abs_path, arcname=arc_posix)
        return file_count + 1, next_raw
    except OSError as exc:
        if exc.errno in (errno.EACCES, errno.EPERM, errno.EBUSY, errno.ENOENT):
            return file_count, raw_bytes
        raise


def _produce_zip_stream(
    server_root: Path,
    items: list[tuple[Path, str, bool]],
    *,
    strip_prefix: str,
    max_zip_bytes: int | None,
    chunk_queue: queue.Queue[bytes | BaseException | None],
    cancel_event: threading.Event,
) -> None:
    writer = _StreamingQueueWriter(chunk_queue, cancel_event)
    resolved_root = server_root.resolve()
    file_count = 0
    raw_bytes = 0

    try:
        with zipfile.ZipFile(
            cast(IO[bytes], writer),
            mode="w",
            compression=zipfile.ZIP_DEFLATED,
            compresslevel=1,
            allowZip64=True,
        ) as zf:
            for abs_item, rel_posix, is_dir in items:
                if cancel_event.is_set():
                    break

                if not is_dir:
                    arc_name = rel_posix
                    if strip_prefix and rel_posix.startswith(f"{strip_prefix}/"):
                        arc_name = rel_posix[len(strip_prefix) + 1 :]
                    file_count, raw_bytes = _write_single_file_to_zip(
                        zf,
                        abs_item,
                        rel_posix,
                        arc_name,
                        file_count=file_count,
                        raw_bytes=raw_bytes,
                        max_zip_bytes=max_zip_bytes,
                    )
                    continue

                for dirpath, dirnames, filenames in os.walk(
                    abs_item, topdown=True, followlinks=False
                ):
                    if cancel_event.is_set():
                        break
                    current_dir = Path(dirpath)
                    if current_dir.is_symlink() or not current_dir.resolve().is_relative_to(
                        resolved_root
                    ):
                        dirnames[:] = []
                        continue

                    dirnames[:] = sorted(
                        d
                        for d in dirnames
                        if not is_hidden_internal_name(d) and not (current_dir / d).is_symlink()
                    )
                    for fname in sorted(filenames):
                        if cancel_event.is_set():
                            break
                        if is_hidden_internal_name(fname):
                            continue
                        file_path = current_dir / fname
                        if file_path.is_symlink():
                            continue
                        file_rel = file_path.relative_to(resolved_root).as_posix()
                        arc_name = file_rel
                        if strip_prefix and file_rel.startswith(f"{strip_prefix}/"):
                            arc_name = file_rel[len(strip_prefix) + 1 :]
                        file_count, raw_bytes = _write_single_file_to_zip(
                            zf,
                            file_path,
                            file_rel,
                            arc_name,
                            file_count=file_count,
                            raw_bytes=raw_bytes,
                            max_zip_bytes=max_zip_bytes,
                        )
    except _ZipStreamCancelled:
        pass
    except BaseException as exc:
        if not cancel_event.is_set():
            with contextlib.suppress(queue.Full):
                chunk_queue.put(exc, timeout=1.0)
    finally:
        with contextlib.suppress(queue.Full):
            chunk_queue.put(None, timeout=1.0)


async def iter_zip_chunks(
    server_root: Path,
    items: list[tuple[Path, str, bool]],
    *,
    strip_prefix: str,
    max_zip_bytes: int | None,
    semaphore: asyncio.Semaphore,
) -> AsyncIterator[bytes]:
    """Stream ZIP64 archive bytes asynchronously with concurrency throttling."""
    async with semaphore:
        chunk_queue: queue.Queue[bytes | BaseException | None] = queue.Queue(maxsize=16)
        cancel_event = threading.Event()
        worker = threading.Thread(
            target=_produce_zip_stream,
            args=(server_root, items),
            kwargs={
                "strip_prefix": strip_prefix,
                "max_zip_bytes": max_zip_bytes,
                "chunk_queue": chunk_queue,
                "cancel_event": cancel_event,
            },
            daemon=True,
        )
        worker.start()

        try:
            while True:
                try:
                    item = await asyncio.to_thread(chunk_queue.get, True, 0.5)
                except queue.Empty:
                    if not worker.is_alive():
                        break
                    continue

                if item is None:
                    break
                if isinstance(item, BaseException):
                    raise item
                yield item
        finally:
            cancel_event.set()
            await asyncio.to_thread(worker.join, 5.0)
