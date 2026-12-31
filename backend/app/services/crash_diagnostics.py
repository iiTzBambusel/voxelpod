"""Persistent server crash diagnostics, secret redaction, classification, and log snapshots."""

from __future__ import annotations

import asyncio
import logging
import os
import re
import uuid
from collections.abc import Sequence
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import TYPE_CHECKING

from sqlalchemy import delete, func, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.models.crash import ServerCrash
from app.models.server import Server
from app.providers.base import ProviderError, ServerProvider
from app.schemas.crash import CrashCauseCode, ServerCrashDetailOut, ServerCrashOut
from app.security.crypto import SecretCipher
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    safe_remove_tree,
    validate_server_id,
)
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, get_encrypted_secret

if TYPE_CHECKING:
    from app.services.audit import AuditService

logger = logging.getLogger("voxelpod.crash_diagnostics")

_CRASH_LOG_FILENAME_RE = re.compile(r"^[0-9]{8}T[0-9]{6}Z-[a-f0-9]{8}\.log$")
_ANSI_RE = re.compile(r"\x1B(?:[@-Z\\-_]|\[[0-?]*[ -/]*[@-~])")
_CONTROL_CHAR_RE = re.compile(r"[\x00-\x08\x0b-\x1f\x7f]")
_DISCORD_WEBHOOK_RE = re.compile(
    r"https://(?:ptb\.|canary\.)?discord(?:app)?\.com/api/webhooks/[^\s\"'<>]+",
    re.IGNORECASE,
)
_AUTH_HEADER_RE = re.compile(
    r"(Authorization\s*:\s*)(?:Bearer|Basic)\s+\S+",
    re.IGNORECASE,
)
_SENSITIVE_KV_RE = re.compile(
    r"(?i)\b(rcon[._-]?password|cf_api_key|api[_-]?key|password|passwd|secret|token|master_key|webhook_url)"
    r"(\s*[=:]\s*)([^\s,;'\")\}\]]+)"
)

_CAUSE_RULES: tuple[tuple[CrashCauseCode, tuple[re.Pattern[str], ...]], ...] = (
    (
        "java_heap_oom",
        (
            re.compile(r"java\.lang\.OutOfMemoryError", re.IGNORECASE),
            re.compile(r"\bOutOfMemoryError\b"),
        ),
    ),
    (
        "java_version_mismatch",
        (
            re.compile(r"UnsupportedClassVersionError", re.IGNORECASE),
            re.compile(r"compiled by a more recent version of the Java Runtime", re.IGNORECASE),
            re.compile(r"requires Java \d+", re.IGNORECASE),
        ),
    ),
    (
        "eula_not_accepted",
        (
            re.compile(r"You need to agree to the EULA", re.IGNORECASE),
            re.compile(r"Failed to load eula\.txt", re.IGNORECASE),
        ),
    ),
    (
        "port_in_use",
        (
            re.compile(r"FAILED TO BIND TO PORT", re.IGNORECASE),
            re.compile(r"Address already in use", re.IGNORECASE),
            re.compile(r"\bBindException\b"),
        ),
    ),
    (
        "world_corrupt",
        (
            re.compile(r"Failed to load level\.dat", re.IGNORECASE),
            re.compile(r"\bSessionLock\b", re.IGNORECASE),
            re.compile(r"already locked\s*\(possibly by another", re.IGNORECASE),
            re.compile(r"Exception reading .*level\.dat", re.IGNORECASE),
            re.compile(r"corrupt(?:ed)? chunk", re.IGNORECASE),
        ),
    ),
    (
        "mod_or_plugin_error",
        (
            re.compile(r"\bModResolutionException\b"),
            re.compile(r"\bModLoadingException\b"),
            re.compile(r"Incompatible mods found", re.IGNORECASE),
            re.compile(r"Missing or unsupported mandatory dependencies", re.IGNORECASE),
            re.compile(r"Failed to load mod\b", re.IGNORECASE),
            re.compile(r"\bInvalidPluginException\b"),
            re.compile(r"Could not load 'plugins/", re.IGNORECASE),
            re.compile(r"\bMixinApplyError\b|\bMixinTransformerError\b"),
            re.compile(r"Critical injection failure", re.IGNORECASE),
        ),
    ),
    (
        "startup_failed",
        (
            re.compile(r"\[init\]\s*\[ERROR\]", re.IGNORECASE),
            re.compile(r"Unable to download|Failed to download", re.IGNORECASE),
            re.compile(r"Invalid API key", re.IGNORECASE),
            re.compile(r"\b403 Forbidden\b|\b401 Unauthorized\b", re.IGNORECASE),
            re.compile(r"^\s*ERROR:\s+", re.IGNORECASE),
        ),
    ),
)

_FALLBACK_ERROR_LINE_RE = re.compile(
    r"(?:\bERROR\b|\bFATAL\b|\bException\b|Caused by:|\[init\]\s*\[ERROR\])",
    re.IGNORECASE,
)


def _strip_ansi_and_controls(text: str) -> str:
    no_ansi = _ANSI_RE.sub("", text)
    return _CONTROL_CHAR_RE.sub("", no_ansi).rstrip("\r\n")


def redact_crash_text(
    text: str,
    *,
    known_secrets: Sequence[str] = (),
    max_length: int | None = None,
) -> str:
    """Redact known secrets, webhook URLs, auth headers, and sensitive key=value pairs."""
    cleaned = _strip_ansi_and_controls(text)
    for secret in known_secrets:
        if secret and len(secret) >= 6:
            cleaned = cleaned.replace(secret, "[REDACTED]")
    cleaned = _DISCORD_WEBHOOK_RE.sub("https://discord.com/api/webhooks/[REDACTED]", cleaned)
    cleaned = _AUTH_HEADER_RE.sub(r"\1[REDACTED]", cleaned)
    cleaned = _SENSITIVE_KV_RE.sub(r"\1\2[REDACTED]", cleaned)
    if max_length is not None and len(cleaned) > max_length:
        if max_length <= 3:
            return cleaned[:max_length]
        return f"{cleaned[: max_length - 3].rstrip()}..."
    return cleaned


def redact_crash_log_lines(
    lines: Sequence[str],
    *,
    known_secrets: Sequence[str] = (),
    max_lines: int = 200,
    max_bytes: int = 131072,
) -> tuple[list[str], bool]:
    """Redact lines and keep the newest tail within max_lines and max_bytes."""
    redacted = [redact_crash_text(line, known_secrets=known_secrets) for line in lines]
    truncated = False
    if len(redacted) > max_lines:
        redacted = redacted[-max_lines:]
        truncated = True

    kept_reversed: list[str] = []
    total_bytes = 0
    for line in reversed(redacted):
        encoded_len = len(line.encode("utf-8")) + 1
        if kept_reversed and total_bytes + encoded_len > max_bytes:
            truncated = True
            break
        if not kept_reversed and encoded_len > max_bytes:
            # Truncate single oversized line so at least the tail error remains visible.
            clipped = line.encode("utf-8")[: max(16, max_bytes - 16)].decode(
                "utf-8", errors="ignore"
            )
            kept_reversed.append(f"{clipped}...")
            truncated = True
            break
        kept_reversed.append(line)
        total_bytes += encoded_len

    kept_reversed.reverse()
    return kept_reversed, truncated


def classify_crash(
    exit_code: int | None,
    oom_killed: bool,
    lines: Sequence[str],
    *,
    known_secrets: Sequence[str] = (),
) -> tuple[CrashCauseCode, str | None]:
    """Classify a server crash into a structured cause code and redacted summary line."""
    if oom_killed:
        summary: str | None = None
        for line in reversed(lines):
            if "OutOfMemoryError" in line or "Killed" in line:
                summary = redact_crash_text(line, known_secrets=known_secrets, max_length=240)
                break
        if summary is None:
            summary = "Container terminated by Out of Memory (OOMKilled)."
        return "container_oom", summary

    for cause_code, patterns in _CAUSE_RULES:
        for line in reversed(lines):
            if any(pat.search(line) for pat in patterns):
                return cause_code, redact_crash_text(
                    line, known_secrets=known_secrets, max_length=240
                )

    for line in reversed(lines):
        if _FALLBACK_ERROR_LINE_RE.search(line):
            return "unknown", redact_crash_text(line, known_secrets=known_secrets, max_length=240)

    if exit_code == 137:
        return "unknown", "Process received SIGKILL (exit code 137)."
    if exit_code is not None:
        return "unknown", f"Container exited with code {exit_code}."
    return "unknown", None


def fallback_last_error_text(cause_code: CrashCauseCode, cause_summary: str | None) -> str:
    """Build a concise English fallback error string for Server.last_error."""
    if cause_code == "container_oom":
        return (
            "Container terminated by Out of Memory (OOMKilled). "
            "Increase server RAM or check memory usage."
        )
    if cause_summary:
        return cause_summary
    return "Server container exited unexpectedly."


def _get_server_crash_dir(data_dir: Path, server_id: str, *, create: bool = False) -> Path:
    clean_id = validate_server_id(server_id)
    crashes_root = resolve_within_root(data_dir, "crashes", allow_symlinks=False)
    if create:
        crashes_root.mkdir(parents=True, exist_ok=True)
    server_dir = resolve_within_root(crashes_root, clean_id, allow_symlinks=False)
    if create:
        server_dir.mkdir(parents=True, exist_ok=True)
    return server_dir


def _write_crash_log_file(
    data_dir: Path,
    server_id: str,
    occurred_at: datetime,
    lines: Sequence[str],
) -> str | None:
    if not lines:
        return None
    server_dir = _get_server_crash_dir(data_dir, server_id, create=True)
    filename = f"{occurred_at.strftime('%Y%m%dT%H%M%SZ')}-{uuid.uuid4().hex[:8]}.log"
    if not _CRASH_LOG_FILENAME_RE.fullmatch(filename):
        raise ValueError("Generated invalid crash log filename.")
    target = resolve_within_root(server_dir, filename, allow_symlinks=False)
    content = ("\n".join(lines) + "\n").encode("utf-8")
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    fd = os.open(target, flags, 0o640)
    try:
        os.write(fd, content)
    finally:
        os.close(fd)
    return filename


def _read_crash_log_file(
    data_dir: Path,
    server_id: str,
    filename: str,
    *,
    max_bytes: int,
) -> str | None:
    if not _CRASH_LOG_FILENAME_RE.fullmatch(filename):
        return None
    try:
        server_dir = _get_server_crash_dir(data_dir, server_id, create=False)
        if not server_dir.is_dir():
            return None
        target = resolve_within_root(server_dir, filename, allow_symlinks=False)
        if not target.is_file() or target.is_symlink():
            return None
        flags = os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
        fd = os.open(target, flags)
        try:
            raw = os.read(fd, max_bytes + 4096)
        finally:
            os.close(fd)
        return raw.decode("utf-8", errors="replace")
    except (PathSecurityError, OSError):
        return None


def _unlink_crash_log_file(data_dir: Path, server_id: str, filename: str | None) -> None:
    if not filename or not _CRASH_LOG_FILENAME_RE.fullmatch(filename):
        return
    try:
        server_dir = _get_server_crash_dir(data_dir, server_id, create=False)
        if not server_dir.is_dir():
            return
        target = resolve_within_root(server_dir, filename, allow_symlinks=False)
        if target.is_file() and not target.is_symlink():
            target.unlink(missing_ok=True)
    except (PathSecurityError, OSError):
        return


def delete_server_crash_dir(data_dir: Path, server_id: str) -> None:
    """Remove all persisted crash log snapshots for a deleted server."""
    try:
        clean_id = validate_server_id(server_id)
        crashes_root = resolve_within_root(data_dir, "crashes", allow_symlinks=False)
        if not crashes_root.is_dir():
            return
        safe_remove_tree(crashes_root, clean_id)
    except (PathSecurityError, OSError) as exc:
        logger.warning("Failed to remove crash directory for '%s': %s", server_id, exc)


def _crash_log_exists(data_dir: Path, server_id: str, filename: str | None) -> bool:
    if not filename or not _CRASH_LOG_FILENAME_RE.fullmatch(filename):
        return False
    try:
        server_dir = _get_server_crash_dir(data_dir, server_id, create=False)
        target = resolve_within_root(server_dir, filename, allow_symlinks=False)
        return target.is_file() and not target.is_symlink()
    except (PathSecurityError, OSError):
        return False


def _to_crash_out(crash: ServerCrash, data_dir: Path) -> ServerCrashOut:
    return ServerCrashOut(
        id=crash.id,
        server_id=crash.server_id,
        container_id=crash.container_id,
        occurred_at=crash.occurred_at,
        exit_code=crash.exit_code,
        oom_killed=crash.oom_killed,
        cause_code=crash.cause_code,  # type: ignore[arg-type]
        cause_summary=crash.cause_summary,
        log_available=_crash_log_exists(data_dir, crash.server_id, crash.log_file),
        log_line_count=crash.log_line_count,
        log_truncated=crash.log_truncated,
    )


async def _collect_known_secrets(
    db: AsyncSession,
    cipher: SecretCipher | None,
    server_id: str,
) -> list[str]:
    if cipher is None:
        return []
    secrets: list[str] = []
    for key in (f"server:{server_id}:rcon_password", CURSEFORGE_API_KEY_SECRET):
        try:
            val = await get_encrypted_secret(db, cipher, key)
            if val:
                secrets.append(val)
        except Exception as exc:
            logger.debug("Skipped secret lookup '%s' during crash redaction: %s", key, exc)
    return secrets


async def _capture_container_tail(
    provider: ServerProvider,
    container_id: str,
    tail_lines: int,
) -> list[str]:
    lines: list[str] = []

    async def _drain() -> None:
        async for line in provider.stream_logs(container_id, tail=tail_lines, follow=False):
            lines.append(line)

    try:
        await asyncio.wait_for(_drain(), timeout=5.0)
    except (ProviderError, TimeoutError, OSError) as exc:
        logger.debug("Crash log capture incomplete for '%s': %s", container_id, exc)
    return lines


async def record_server_crash(
    db: AsyncSession,
    server: Server,
    *,
    provider: ServerProvider,
    cipher: SecretCipher | None,
    settings: Settings | None,
    exit_code: int | None,
    oom_killed: bool,
    finished_at: str | None = None,
    audit_service: AuditService | None = None,
) -> ServerCrash | None:
    """Persist a crash report and redacted container log snapshot with deduplication."""
    now = datetime.now(UTC)

    # Deduplicate same container exit across event watcher & startup reconciliation.
    if server.container_id and finished_at:
        existing = (
            await db.execute(
                select(ServerCrash.id).where(
                    ServerCrash.server_id == server.id,
                    ServerCrash.container_id == server.container_id,
                    ServerCrash.container_finished_at == finished_at,
                )
            )
        ).scalar_one_or_none()
        if existing is not None:
            return None
    elif server.container_id:
        recent_cutoff = now - timedelta(seconds=5)
        recent = (
            await db.execute(
                select(ServerCrash.id).where(
                    ServerCrash.server_id == server.id,
                    ServerCrash.container_id == server.container_id,
                    ServerCrash.occurred_at >= recent_cutoff,
                )
            )
        ).scalar_one_or_none()
        if recent is not None:
            return None

    active_settings = settings or Settings()
    known_secrets = await _collect_known_secrets(db, cipher, server.id)

    raw_lines: list[str] = []
    if server.container_id:
        raw_lines = await _capture_container_tail(
            provider,
            server.container_id,
            active_settings.crash_log_max_lines,
        )

    redacted_lines, truncated = redact_crash_log_lines(
        raw_lines,
        known_secrets=known_secrets,
        max_lines=active_settings.crash_log_max_lines,
        max_bytes=active_settings.crash_log_max_bytes,
    )
    cause_code, cause_summary = classify_crash(
        exit_code,
        oom_killed,
        redacted_lines,
        known_secrets=known_secrets,
    )

    log_filename: str | None = None
    if redacted_lines:
        try:
            log_filename = await asyncio.to_thread(
                _write_crash_log_file,
                active_settings.data_dir,
                server.id,
                now,
                redacted_lines,
            )
        except (PathSecurityError, OSError) as exc:
            logger.warning("Failed to write crash snapshot for '%s': %s", server.id, exc)

    crash = ServerCrash(
        id=str(uuid.uuid4()),
        server_id=server.id,
        container_id=server.container_id,
        container_finished_at=finished_at,
        occurred_at=now,
        exit_code=exit_code,
        oom_killed=oom_killed,
        cause_code=cause_code,
        cause_summary=cause_summary,
        log_file=log_filename,
        log_line_count=len(redacted_lines),
        log_truncated=truncated,
    )
    db.add(crash)

    server.last_crash_cause = cause_code
    server.last_crash_at = now
    server.last_error = fallback_last_error_text(cause_code, cause_summary)

    # Rotate older crash reports beyond per-server retention cap.
    await db.flush()
    all_crashes = list(
        (
            await db.execute(
                select(ServerCrash)
                .where(ServerCrash.server_id == server.id)
                .order_by(ServerCrash.occurred_at.desc())
            )
        )
        .scalars()
        .all()
    )
    max_keep = active_settings.crash_history_max_per_server
    if len(all_crashes) > max_keep:
        for old in all_crashes[max_keep:]:
            await asyncio.to_thread(
                _unlink_crash_log_file,
                active_settings.data_dir,
                server.id,
                old.log_file,
            )
            await db.delete(old)

    if audit_service is not None:
        await audit_service.record(
            category="server",
            action="server.crashed",
            actor_type="system",
            outcome="failure",
            server_id=server.id,
            target_type="server",
            target_id=server.id,
            target_label=server.name,
            summary=(f"Server '{server.name}' crashed ({cause_code}, exit_code={exit_code})."),
            details={
                "crash_id": crash.id,
                "exit_code": exit_code,
                "oom_killed": oom_killed,
                "cause_code": cause_code,
                "cause_summary": cause_summary,
            },
            db=db,
        )

    return crash


async def list_server_crashes(
    db: AsyncSession,
    data_dir: Path,
    server_id: str,
) -> list[ServerCrashOut]:
    """Return all recorded crashes for a server ordered newest-first."""
    rows = list(
        (
            await db.execute(
                select(ServerCrash)
                .where(ServerCrash.server_id == server_id)
                .order_by(ServerCrash.occurred_at.desc())
            )
        )
        .scalars()
        .all()
    )
    return [_to_crash_out(row, data_dir) for row in rows]


async def get_crash_counts_by_server(
    db: AsyncSession,
    server_ids: Sequence[str],
) -> dict[str, int]:
    """Return crash report counts keyed by server_id."""
    if not server_ids:
        return {}
    rows = (
        await db.execute(
            select(ServerCrash.server_id, func.count(ServerCrash.id))
            .where(ServerCrash.server_id.in_(list(server_ids)))
            .group_by(ServerCrash.server_id)
        )
    ).all()
    return {str(sid): int(cnt) for sid, cnt in rows}


async def get_server_crash_detail(
    db: AsyncSession,
    data_dir: Path,
    server_id: str,
    crash_id: str,
    settings: Settings,
) -> ServerCrashDetailOut | None:
    """Return a single crash report along with its persisted redacted log snapshot."""
    row = (
        await db.execute(
            select(ServerCrash).where(
                ServerCrash.id == crash_id,
                ServerCrash.server_id == server_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return None

    log_content = ""
    if row.log_file:
        loaded = await asyncio.to_thread(
            _read_crash_log_file,
            data_dir,
            server_id,
            row.log_file,
            max_bytes=settings.crash_log_max_bytes,
        )
        if loaded is not None:
            log_content = loaded

    summary = _to_crash_out(row, data_dir)
    return ServerCrashDetailOut(
        **summary.model_dump(),
        log_content=log_content,
    )


async def delete_server_crash(
    db: AsyncSession,
    data_dir: Path,
    server_id: str,
    crash_id: str,
) -> bool:
    """Delete a single crash report and its log snapshot."""
    row = (
        await db.execute(
            select(ServerCrash).where(
                ServerCrash.id == crash_id,
                ServerCrash.server_id == server_id,
            )
        )
    ).scalar_one_or_none()
    if row is None:
        return False

    log_file = row.log_file
    await db.delete(row)
    await asyncio.to_thread(_unlink_crash_log_file, data_dir, server_id, log_file)
    return True


async def clear_server_crashes(
    db: AsyncSession,
    data_dir: Path,
    server_id: str,
) -> int:
    """Delete all crash reports and log snapshots for a server."""
    rows = list(
        (
            await db.execute(
                select(ServerCrash.id, ServerCrash.log_file).where(
                    ServerCrash.server_id == server_id
                )
            )
        ).all()
    )
    if not rows:
        return 0
    await db.execute(delete(ServerCrash).where(ServerCrash.server_id == server_id))
    await asyncio.to_thread(delete_server_crash_dir, data_dir, server_id)
    return len(rows)
