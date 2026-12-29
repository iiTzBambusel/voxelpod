"""Path-traversal, symlink, and secret-file security guards."""

from __future__ import annotations

import os
import posixpath
import re
from pathlib import Path, PurePosixPath

FORBIDDEN_HOST_DATA_DIRS: frozenset[str] = frozenset(
    {
        "/",
        "/etc",
        "/var",
        "/usr",
        "/root",
        "/proc",
        "/sys",
        "/bin",
        "/sbin",
        "/lib",
        "/dev",
        "/boot",
    }
)

_SERVER_ID_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{2,47}$")
_IMPORT_ID_RE = re.compile(r"^imp_[a-f0-9]{16}$")
_WEBHOOK_ID_RE = re.compile(r"^whk_[a-f0-9]{12}$")
_MOD_RECORD_ID_RE = re.compile(r"^mod_[a-f0-9]{12}$")
_DATAPACK_RECORD_ID_RE = re.compile(r"^dpk_[a-f0-9]{12}$")
_SAFE_FILENAME_RE = re.compile(r"^[A-Za-z0-9._-]{1,128}$")


class PathSecurityError(ValueError):
    """Raised when a path fails traversal, symlink, or boundary validation."""


def validate_host_data_dir(raw_path: str) -> PurePosixPath:
    """Validate VOXELPOD_HOST_DATA_DIR at startup (Stage 1 plausibility check).

    Rejects empty paths, null bytes, relative paths, '..' traversal segments,
    and critical host system directories.
    """
    if not raw_path or not raw_path.strip():
        raise PathSecurityError("VOXELPOD_HOST_DATA_DIR must not be empty.")
    if "\x00" in raw_path:
        raise PathSecurityError("VOXELPOD_HOST_DATA_DIR contains a null byte.")
    if not raw_path.startswith("/"):
        raise PathSecurityError("VOXELPOD_HOST_DATA_DIR must be an absolute POSIX path.")

    raw_parts = [part for part in raw_path.split("/") if part not in ("", ".")]
    if ".." in raw_parts:
        raise PathSecurityError("VOXELPOD_HOST_DATA_DIR must not contain '..' segments.")

    normalized = posixpath.normpath(raw_path)
    if normalized in FORBIDDEN_HOST_DATA_DIRS:
        raise PathSecurityError(
            f"VOXELPOD_HOST_DATA_DIR cannot point to system directory '{normalized}'."
        )

    return PurePosixPath(normalized)


def validate_server_id(server_id: str) -> str:
    """Validate an immutable server identifier safe for folder and container names."""
    if not _SERVER_ID_RE.fullmatch(server_id):
        raise PathSecurityError(
            "Invalid server_id: must be 3-48 lowercase alphanumeric, '_' or '-' characters."
        )
    return server_id


def validate_backup_id(backup_id: str) -> str:
    """Validate an immutable backup identifier."""
    if not _SERVER_ID_RE.fullmatch(backup_id):
        raise PathSecurityError(
            "Invalid backup_id: must be 3-48 lowercase alphanumeric, '_' or '-' characters."
        )
    return backup_id


def validate_backup_config_id(config_id: str) -> str:
    """Validate an immutable backup configuration identifier."""
    if not _SERVER_ID_RE.fullmatch(config_id):
        raise PathSecurityError(
            "Invalid config_id: must be 3-48 lowercase alphanumeric, '_' or '-' characters."
        )
    return config_id


def validate_schedule_id(schedule_id: str) -> str:
    """Validate an immutable server schedule identifier."""
    if not _SERVER_ID_RE.fullmatch(schedule_id):
        raise PathSecurityError(
            "Invalid schedule_id: must be 3-48 lowercase alphanumeric, '_' or '-' characters."
        )
    return schedule_id


def validate_import_id(import_id: str) -> str:
    """Validate a staging import identifier."""
    if not _IMPORT_ID_RE.fullmatch(import_id):
        raise PathSecurityError("Invalid import_id format.")
    return import_id


def validate_webhook_id(webhook_id: str) -> str:
    """Validate a Discord webhook identifier."""
    if not _WEBHOOK_ID_RE.fullmatch(webhook_id):
        raise PathSecurityError("Invalid webhook_id format.")
    return webhook_id


def validate_mod_record_id(mod_id: str) -> str:
    """Validate a managed server mod record identifier."""
    if not _MOD_RECORD_ID_RE.fullmatch(mod_id):
        raise PathSecurityError("Invalid mod_id format.")
    return mod_id


def validate_datapack_record_id(datapack_id: str) -> str:
    """Validate a managed server datapack record identifier."""
    if not _DATAPACK_RECORD_ID_RE.fullmatch(datapack_id):
        raise PathSecurityError("Invalid datapack_id format.")
    return datapack_id


def resolve_within_root(
    root: Path,
    *parts: str | Path,
    allow_symlinks: bool = False,
) -> Path:
    """Resolve a relative path under root, blocking traversal and symlink escapes."""
    resolved_root = root.resolve()
    current = root

    for part in parts:
        part_str = str(part)
        if "\x00" in part_str:
            raise PathSecurityError("Path segment contains a null byte.")
        part_path = Path(part_str)
        if part_path.is_absolute():
            raise PathSecurityError(f"Absolute path segment is not allowed: {part_str}")

        for segment in part_path.parts:
            if segment in ("", "."):
                continue
            if segment == "..":
                raise PathSecurityError("Path traversal ('..') is not allowed.")
            current = current / segment
            if not allow_symlinks and current.is_symlink():
                raise PathSecurityError(f"Symlink detected in path: {current}")

    resolved_target = current.resolve()
    if not resolved_target.is_relative_to(resolved_root):
        raise PathSecurityError(
            f"Resolved path '{resolved_target}' escapes root '{resolved_root}'."
        )
    return resolved_target


def ensure_data_directories(data_dir: Path) -> dict[str, Path]:
    """Ensure required VoxelPod data directories exist and are writable."""
    resolved_root = data_dir.resolve()
    if resolved_root.as_posix() in FORBIDDEN_HOST_DATA_DIRS:
        raise PathSecurityError(
            f"VOXELPOD_DATA_DIR cannot point to system directory '{resolved_root}'."
        )

    subdirs = {
        "root": resolved_root,
        "app": resolved_root / "app",
        "logs": resolved_root / "app" / "logs",
        "servers": resolved_root / "servers",
        "backups": resolved_root / "backups",
        "imports": resolved_root / "imports",
    }

    for directory in subdirs.values():
        directory.mkdir(parents=True, exist_ok=True)
        if directory.is_symlink():
            raise PathSecurityError(f"Data directory must not be a symlink: {directory}")
        if not os.access(directory, os.R_OK | os.W_OK | os.X_OK):
            raise PathSecurityError(
                f"Data directory '{directory}' is not readable/writable by current user."
            )

    return subdirs


def write_secret_file(server_dir: Path, filename: str, secret_value: str) -> Path:
    """Atomically write a secret file inside server_dir with 0o600 permissions."""
    if not _SAFE_FILENAME_RE.fullmatch(filename) or filename in (".", ".."):
        raise PathSecurityError(f"Unsafe secret filename: {filename}")
    if not secret_value:
        raise ValueError("Secret value must not be empty.")

    target = resolve_within_root(server_dir, filename, allow_symlinks=False)
    tmp_name = f".{filename}.tmp.{os.getpid()}"
    tmp_path = resolve_within_root(server_dir, tmp_name, allow_symlinks=False)

    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL
    if hasattr(os, "O_NOFOLLOW"):
        flags |= os.O_NOFOLLOW

    fd = os.open(tmp_path, flags, 0o600)
    try:
        os.chmod(tmp_path, 0o600)
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(secret_value)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(tmp_path, target)
        os.chmod(target, 0o600)
    except Exception:
        if tmp_path.exists():
            tmp_path.unlink(missing_ok=True)
        raise

    return target


def safe_remove_tree(root: Path, relative_dir: str) -> bool:
    """Safely remove a directory inside root without ever following symlinks.

    Returns True if the directory existed and was removed, False if it did not exist.
    """
    resolved_root = root.resolve()
    target = resolve_within_root(resolved_root, relative_dir, allow_symlinks=False)
    if target == resolved_root:
        raise PathSecurityError("Refusing to remove root directory itself.")
    if not target.exists():
        return False
    if not target.is_dir():
        raise PathSecurityError(f"Expected directory to remove, got file: {target}")

    for dirpath, dirnames, filenames in os.walk(target, topdown=False, followlinks=False):
        current_dir = Path(dirpath)
        for name in filenames:
            entry = current_dir / name
            entry.unlink(missing_ok=True)
        for name in dirnames:
            subdir = current_dir / name
            if subdir.is_symlink():
                subdir.unlink(missing_ok=True)
            else:
                subdir.rmdir()

    target.rmdir()
    return True
