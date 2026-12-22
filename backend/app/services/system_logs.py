"""Rotating system log writer with secret redaction and safe streaming download."""

from __future__ import annotations

import logging
import os
import re
import sys
from collections.abc import Iterator
from dataclasses import dataclass
from datetime import UTC, datetime
from logging.handlers import RotatingFileHandler
from pathlib import Path

from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.db.base import AppMeta
from app.security.paths import PathSecurityError, resolve_within_root

SYSTEM_LOG_FILENAME = "voxelpod.log"
SYSTEM_LOG_RETENTION_META_KEY = "system_log_retention_days"
_LOG_FORMAT = "%(asctime)s %(levelname)s [%(name)s] %(message)s"

_SETUP_TOKEN_RE = re.compile(r"(One-Time Setup Token:\s*)\S+")
_AUTH_HEADER_RE = re.compile(r"(Authorization\s*:\s*)(?:Bearer|Basic)\s+\S+", re.IGNORECASE)
_KV_SECRET_RE = re.compile(
    r"((?:voxelpod_session|session_id|csrf_token|x-csrf-token|rcon\.password|master_key|cf_api_key|api_key)\s*[=:]\s*)[^\s;,&\"']+",
    re.IGNORECASE,
)
_CIPHERTEXT_RE = re.compile(r"\bv1:[A-Za-z0-9+/=_-]{20,}")
_ARGON2_HASH_RE = re.compile(r"\$argon2[id]{1,2}\$[^\s]+")


def redact_log_line(text: str) -> str:
    """Mask tokens, credentials, ciphertexts, and password hashes in log output."""
    redacted = _SETUP_TOKEN_RE.sub(r"\1[REDACTED]", text)
    redacted = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _KV_SECRET_RE.sub(r"\1[REDACTED]", redacted)
    redacted = _CIPHERTEXT_RE.sub("[REDACTED_CIPHERTEXT]", redacted)
    redacted = _ARGON2_HASH_RE.sub("[REDACTED_HASH]", redacted)
    return redacted


class RedactingFormatter(logging.Formatter):
    """Formats log records with secret redaction without mutating the LogRecord itself."""

    def format(self, record: logging.LogRecord) -> str:
        return redact_log_line(super().format(record))


@dataclass(frozen=True, slots=True)
class SystemLogStatus:
    """Metadata describing the persisted VoxelPod system log files."""

    available: bool
    file_count: int
    total_bytes: int
    max_bytes_per_file: int
    backup_count: int
    max_total_bytes: int
    updated_at: datetime | None


class SystemLogManager:
    """Manages a secret-redacting rotating log file under data_dir/app/logs."""

    def __init__(
        self,
        data_dir: Path,
        *,
        max_mb: int = 5,
        backup_count: int = 3,
    ) -> None:
        self._data_dir = data_dir
        self._max_bytes_per_file = max(1, max_mb) * 1024 * 1024
        self._backup_count = max(1, backup_count)
        self._logs_dir = resolve_within_root(data_dir, "app/logs", allow_symlinks=False)
        self._log_file = resolve_within_root(
            self._logs_dir,
            SYSTEM_LOG_FILENAME,
            allow_symlinks=False,
        )
        self._handler: RotatingFileHandler | None = None
        self._console_handler: logging.Handler | None = None
        self._attached_loggers: list[logging.Logger] = []

    @property
    def logs_dir(self) -> Path:
        return self._logs_dir

    @property
    def log_file(self) -> Path:
        return self._log_file

    def install(self) -> None:
        """Attach the rotating file handler to root and non-propagating uvicorn loggers."""
        if self._handler is not None:
            return
        self._logs_dir.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            self._log_file,
            maxBytes=self._max_bytes_per_file,
            backupCount=self._backup_count,
            encoding="utf-8",
            delay=False,
        )
        handler.setLevel(logging.INFO)
        handler.setFormatter(RedactingFormatter(_LOG_FORMAT))
        self._handler = handler

        root_logger = logging.getLogger()
        if root_logger.level == logging.NOTSET or root_logger.level > logging.INFO:
            root_logger.setLevel(logging.INFO)
        has_console_handler = any(
            isinstance(existing, logging.StreamHandler)
            and not isinstance(existing, logging.FileHandler)
            for existing in root_logger.handlers
        )
        if not has_console_handler:
            console_handler = logging.StreamHandler(sys.stderr)
            console_handler.setLevel(logging.INFO)
            console_handler.setFormatter(logging.Formatter(_LOG_FORMAT))
            root_logger.addHandler(console_handler)
            self._console_handler = console_handler
        root_logger.addHandler(handler)
        self._attached_loggers.append(root_logger)

        for logger_name in ("uvicorn", "uvicorn.access"):
            sub_logger = logging.getLogger(logger_name)
            if not sub_logger.propagate:
                sub_logger.addHandler(handler)
                self._attached_loggers.append(sub_logger)

    def uninstall(self) -> None:
        """Detach, flush, and close the rotating file handler."""
        handler = self._handler
        if handler is None:
            return
        for target_logger in self._attached_loggers:
            target_logger.removeHandler(handler)
        self._attached_loggers.clear()
        if self._console_handler is not None:
            root_logger = logging.getLogger()
            root_logger.removeHandler(self._console_handler)
            try:
                self._console_handler.flush()
            finally:
                self._console_handler.close()
            self._console_handler = None
        try:
            handler.flush()
        finally:
            handler.close()
        self._handler = None

    def flush(self) -> None:
        """Flush buffered records to disk if the handler is active."""
        if self._handler is not None:
            self._handler.flush()

    def list_log_files(self) -> list[Path]:
        """Return existing non-symlink log files in chronological order (oldest first)."""
        if not self._logs_dir.exists() or not self._logs_dir.is_dir():
            return []

        candidate_names = [
            f"{SYSTEM_LOG_FILENAME}.{idx}" for idx in range(self._backup_count, 0, -1)
        ]
        candidate_names.append(SYSTEM_LOG_FILENAME)

        files: list[Path] = []
        for name in candidate_names:
            try:
                candidate = resolve_within_root(self._logs_dir, name, allow_symlinks=False)
            except PathSecurityError:
                continue
            if candidate.exists() and candidate.is_file():
                files.append(candidate)
        return files

    def get_status(self) -> SystemLogStatus:
        """Return current metadata for the persisted system logs."""
        self.flush()
        files = self.list_log_files()
        total_bytes = 0
        newest_mtime: float | None = None
        for path in files:
            try:
                stat = path.stat()
            except OSError:
                continue
            total_bytes += stat.st_size
            if newest_mtime is None or stat.st_mtime > newest_mtime:
                newest_mtime = stat.st_mtime

        updated_at = (
            datetime.fromtimestamp(newest_mtime, tz=UTC) if newest_mtime is not None else None
        )
        max_total_bytes = self._max_bytes_per_file * (self._backup_count + 1)
        return SystemLogStatus(
            available=len(files) > 0,
            file_count=len(files),
            total_bytes=total_bytes,
            max_bytes_per_file=self._max_bytes_per_file,
            backup_count=self._backup_count,
            max_total_bytes=max_total_bytes,
            updated_at=updated_at,
        )

    def iter_download_chunks(self) -> Iterator[bytes]:
        """Yield redacted UTF-8 log lines chronologically across all rotated files."""
        self.flush()
        files = self.list_log_files()
        wrote_any = False
        for path in files:
            try:
                with path.open("r", encoding="utf-8", errors="replace") as handle:
                    for line in handle:
                        wrote_any = True
                        yield redact_log_line(line).encode("utf-8")
            except OSError:
                continue
        if not wrote_any:
            yield b"# No VoxelPod system log entries recorded yet.\n"

    def rotate_if_previous_day(self, *, now: datetime | None = None) -> bool:
        """Roll over the active system log file if it was last modified on an earlier UTC day."""
        if self._handler is None or self._log_file.is_symlink() or not self._log_file.is_file():
            return False
        self.flush()
        try:
            stat_result = self._log_file.stat(follow_symlinks=False)
        except OSError:
            return False
        if stat_result.st_size <= 0:
            return False
        current_day = (now or datetime.now(UTC)).date()
        file_day = datetime.fromtimestamp(stat_result.st_mtime, tz=UTC).date()
        if file_day < current_day:
            self._handler.doRollover()
            return True
        return False

    def prune_old_logs(self, retention_days: int, *, now: datetime | None = None) -> int:
        """Delete rotated system log files older than retention_days.

        Never deletes the active voxelpod.log file or symlinks. Returns deleted file count.
        """
        if retention_days <= 0:
            return 0
        if self._logs_dir.is_symlink() or not self._logs_dir.is_dir():
            return 0

        cutoff_ts = (now or datetime.now(UTC)).timestamp() - (retention_days * 86400)
        deleted = 0
        rotated_prefix = f"{SYSTEM_LOG_FILENAME}."

        with os.scandir(self._logs_dir) as entries:
            for entry in entries:
                if entry.is_symlink():
                    continue
                if entry.name == SYSTEM_LOG_FILENAME or not entry.name.startswith(rotated_prefix):
                    continue
                try:
                    if not entry.is_file(follow_symlinks=False):
                        continue
                    target = resolve_within_root(self._logs_dir, entry.name, allow_symlinks=False)
                    stat_result = entry.stat(follow_symlinks=False)
                except (OSError, PathSecurityError):
                    continue

                if stat_result.st_mtime < cutoff_ts:
                    try:
                        target.unlink(missing_ok=True)
                        deleted += 1
                    except OSError:
                        continue

        return deleted


async def get_system_log_retention_config(
    session_factory: async_sessionmaker[AsyncSession],
    default_days: int,
) -> tuple[int, bool]:
    """Return (effective_retention_days, is_override) for system logs."""
    async with session_factory() as db:
        row = await db.get(AppMeta, SYSTEM_LOG_RETENTION_META_KEY)
        if row is not None:
            try:
                parsed = int(row.value)
                if 0 <= parsed <= 3650:
                    return parsed, True
            except ValueError:
                pass
    return default_days, False


async def set_system_log_retention_days(
    session_factory: async_sessionmaker[AsyncSession],
    default_days: int,
    days: int | None,
) -> tuple[int, int, bool]:
    """Persist or reset the runtime system log retention override in days."""
    previous_days, _ = await get_system_log_retention_config(session_factory, default_days)
    async with session_factory() as db:
        existing = await db.get(AppMeta, SYSTEM_LOG_RETENTION_META_KEY)
        if days is None:
            if existing is not None:
                await db.delete(existing)
            effective_days = default_days
            is_override = False
        else:
            if existing is None:
                db.add(AppMeta(key=SYSTEM_LOG_RETENTION_META_KEY, value=str(days)))
            else:
                existing.value = str(days)
            effective_days = days
            is_override = True
        await db.commit()
    return previous_days, effective_days, is_override
