"""Backup configuration, live/cold backup execution, retention, and atomic rollback."""

from __future__ import annotations

import asyncio
import contextlib
import json
import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from sqlalchemy import select, update
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.backup import Backup, BackupConfig, ServerSchedule
from app.models.server import Server
from app.providers.base import (
    ActiveOperation,
    ProviderError,
    ServerProvider,
    image_requires_cf_api_key,
)
from app.providers.docker_itzg import CF_API_KEY_SECRET_FILENAME, RCON_SECRET_FILENAME
from app.schemas.backup import (
    BackupConfigCreateRequest,
    BackupConfigUpdateRequest,
)
from app.security.crypto import SecretCipher
from app.security.paths import resolve_within_root, safe_remove_tree, write_secret_file
from app.services.backup_archive import (
    ArchiveError,
    atomic_directory_swap,
    check_free_space,
    create_tar_zst_archive,
    extract_tar_zst_archive,
    get_free_disk_bytes,
    inject_server_properties_rcon_password,
)
from app.services.backup_metadata import (
    BackupServerMetadata,
    build_backup_metadata_from_server,
    extract_backup_metadata_from_tar_zst,
    parse_backup_metadata_json,
    serialize_backup_metadata,
)
from app.services.rcon import RconError, send_rcon_command
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, get_encrypted_secret
from app.services.server_manager import (
    RconSender,
    ServerConflictError,
    ServerNotFoundError,
    ServerOperationError,
    StatusBroadcaster,
    rcon_secret_key,
)
from app.services.webhooks import WebhookService

logger = logging.getLogger("voxelpod.backups")

COLD_BACKUP_COUNTDOWN_STEPS: tuple[int, ...] = (300, 60, 30, 15, 10, 5, 4, 3, 2, 1)
_RCON_ERROR_HINTS = ("unknown", "incorrect", "invalid", "syntax", "usage", "error")

ConfigDeletedHook = Callable[[list[str]], Awaitable[None]]
RecreateServerHook = Callable[[str, bool], Awaitable[None]]


class BackupNotFoundError(LookupError):
    """Raised when a requested backup or backup configuration does not exist."""


def _server_status_event(server: Server) -> dict[str, Any]:
    return {
        "type": "status",
        "server_id": server.id,
        "container_id": server.container_id,
        "runtime_state": server.runtime_state,
        "runtime_health": server.runtime_health,
        "last_exit_code": server.last_exit_code,
        "last_error": server.last_error,
        "active_operation": server.active_operation,
        "detected_mc_version": server.detected_mc_version,
        "jvm_flags_preset": server.jvm_flags_preset,
        "use_aikar_flags": server.use_aikar_flags,
        "pre_upgrade_backup_failed": server.pre_upgrade_backup_failed,
        "last_oom_killed": server.last_oom_killed,
        "last_crash_cause": server.last_crash_cause,
        "last_crash_at": server.last_crash_at.isoformat() if server.last_crash_at else None,
    }


def _looks_like_rcon_error(response: str) -> bool:
    lowered = response.strip().lower()
    return any(hint in lowered for hint in _RCON_ERROR_HINTS)


def _format_countdown_label(seconds: int) -> str:
    if seconds >= 60 and seconds % 60 == 0:
        minutes = seconds // 60
        unit = "minute" if minutes == 1 else "minutes"
        return f"{minutes} {unit}"
    unit = "second" if seconds == 1 else "seconds"
    return f"{seconds} {unit}"


async def _send_red_chat_warning(
    rcon_call: Callable[[str], Awaitable[str]],
    message: str,
) -> None:
    payload = json.dumps({"text": f"[VoxelPod] {message}", "color": "red"})
    response = await rcon_call(f"tellraw @a {payload}")
    if _looks_like_rcon_error(response):
        await rcon_call(f"say [VoxelPod] {message}")


async def _send_save_all_flush(rcon_call: Callable[[str], Awaitable[str]]) -> None:
    response = await rcon_call("save-all flush")
    if _looks_like_rcon_error(response):
        await rcon_call("save-all")


class BackupManager:
    """Coordinates BackupConfig profiles, non-blocking .tar.zst backups, and rollbacks."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        provider: ServerProvider,
        cipher: SecretCipher,
        settings: Settings,
        broadcaster: StatusBroadcaster,
        rcon_sender: RconSender = send_rcon_command,
        on_config_deleted: ConfigDeletedHook | None = None,
        on_restore_completed: Callable[[str], None] | None = None,
        recreate_server_fn: RecreateServerHook | None = None,
        webhook_service: WebhookService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._cipher = cipher
        self._settings = settings
        self._broadcaster = broadcaster
        self._rcon_sender = rcon_sender
        self._on_config_deleted = on_config_deleted
        self._on_restore_completed = on_restore_completed
        self._recreate_server_fn = recreate_server_fn
        self._webhook_service = webhook_service
        self._semaphore = asyncio.Semaphore(settings.backup_max_concurrency)
        self._tasks: set[asyncio.Task[None]] = set()

    def set_on_config_deleted(self, hook: ConfigDeletedHook) -> None:
        """Register a callback invoked when a BackupConfig is deleted."""
        self._on_config_deleted = hook

    def set_on_restore_completed(self, hook: Callable[[str], None]) -> None:
        """Register a callback invoked after a server restore finishes."""
        self._on_restore_completed = hook

    def set_recreate_server_fn(self, hook: RecreateServerHook) -> None:
        """Register a callback to recreate a container when restore reverts server metadata."""
        self._recreate_server_fn = hook

    def _track_task(self, coro: Awaitable[None]) -> asyncio.Task[None]:
        task = asyncio.create_task(self._run_tracked(coro))
        self._tasks.add(task)
        task.add_done_callback(self._tasks.discard)
        return task

    async def _run_tracked(self, coro: Awaitable[None]) -> None:
        try:
            await coro
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception("Unhandled exception in background backup/restore task.")

    async def wait_for_tasks(self, timeout_seconds: float = 10.0) -> None:
        """Wait for active background backup or restore tasks to complete."""
        pending = [task for task in self._tasks if not task.done()]
        if pending:
            await asyncio.wait(pending, timeout=timeout_seconds)

    async def shutdown(self) -> None:
        """Cancel and await any pending background backup/restore tasks."""
        pending = [task for task in self._tasks if not task.done()]
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.gather(*pending, return_exceptions=True)

    async def _require_server(self, db: AsyncSession, server_id: str) -> Server:
        server = await db.get(Server, server_id)
        if server is None:
            raise ServerNotFoundError(f"Server '{server_id}' not found.")
        return server

    async def _acquire_operation(
        self,
        db: AsyncSession,
        server_id: str,
        operation: ActiveOperation,
    ) -> Server:
        now = datetime.now(UTC)
        stmt = (
            update(Server)
            .where(Server.id == server_id, Server.active_operation == "none")
            .values(
                active_operation=operation,
                operation_started_at=now,
                last_error=None,
                updated_at=now,
            )
        )
        result = await db.execute(stmt)
        if result.rowcount == 0:  # type: ignore[attr-defined]
            existing = await db.get(Server, server_id)
            if existing is None:
                raise ServerNotFoundError(f"Server '{server_id}' not found.")
            raise ServerConflictError(
                f"Server '{server_id}' is busy with operation '{existing.active_operation}'."
            )
        await db.commit()
        server = await db.get(Server, server_id)
        if server is None:
            raise ServerNotFoundError(f"Server '{server_id}' not found.")
        await self._broadcaster.publish(server_id, _server_status_event(server))
        return server

    async def _release_operation(
        self,
        server_id: str,
        *,
        error_message: str | None = None,
    ) -> None:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            server.active_operation = "none"
            server.operation_started_at = None
            if error_message is not None:
                server.last_error = error_message
            await db.commit()
            await db.refresh(server)
            payload = _server_status_event(server)
        await self._broadcaster.publish(server_id, payload)

    async def _send_rcon(
        self,
        container_id: str,
        rcon_password: str,
        command: str,
    ) -> str:
        endpoint = await self._provider.get_rcon_endpoint(container_id)
        return await self._rcon_sender(endpoint.host, endpoint.port, rcon_password, command)

    async def _run_rcon_commands(
        self,
        container_id: str,
        rcon_password: str,
        commands: list[str],
    ) -> None:
        for cmd in commands:
            await self._send_rcon(container_id, rcon_password, cmd)

    async def _wait_for_rcon_ready(self, container_id: str, rcon_password: str) -> None:
        deadline = (
            asyncio.get_running_loop().time() + self._settings.backup_rcon_ready_timeout_seconds
        )
        poll_interval = self._settings.backup_rcon_ready_poll_seconds
        while True:
            try:
                status = await self._provider.get_status(container_id)
                if status.state in ("stopped", "crashed", "error"):
                    raise ServerOperationError(
                        f"Server entered '{status.state}' while waiting for RCON readiness."
                    )
                await self._send_rcon(container_id, rcon_password, "list")
                return
            except (ProviderError, RconError):
                if asyncio.get_running_loop().time() >= deadline:
                    raise ServerOperationError(
                        "Timed out waiting for RCON readiness after server restart."
                    ) from None
                await asyncio.sleep(poll_interval)

    # --- BackupConfig CRUD ---

    async def list_configs(self, server_id: str) -> list[BackupConfig]:
        """List all backup configurations for a server."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            stmt = (
                select(BackupConfig)
                .where(BackupConfig.server_id == server_id)
                .order_by(BackupConfig.created_at.asc())
            )
            return list((await db.execute(stmt)).scalars().all())

    async def get_config(self, server_id: str, config_id: str) -> BackupConfig:
        """Fetch a single backup configuration belonging to server_id."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            config = await db.get(BackupConfig, config_id)
            if config is None or config.server_id != server_id:
                raise BackupNotFoundError(f"Backup configuration '{config_id}' not found.")
            return config

    async def create_config(
        self,
        server_id: str,
        payload: BackupConfigCreateRequest,
    ) -> BackupConfig:
        """Create a named backup configuration for a server."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            config = BackupConfig(
                id=f"bcfg_{secrets.token_hex(6)}",
                server_id=server_id,
                name=payload.name,
                mode=payload.mode,
                max_backups=payload.max_backups,
                exclude_paths_json=json.dumps(payload.exclude_paths),
                before_commands_json=json.dumps(payload.before_commands),
                after_commands_json=json.dumps(payload.after_commands),
            )
            db.add(config)
            await db.commit()
            await db.refresh(config)
            return config

    async def update_config(
        self,
        server_id: str,
        config_id: str,
        payload: BackupConfigUpdateRequest,
    ) -> BackupConfig:
        """Update an existing backup configuration."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            config = await db.get(BackupConfig, config_id)
            if config is None or config.server_id != server_id:
                raise BackupNotFoundError(f"Backup configuration '{config_id}' not found.")

            if payload.name is not None:
                config.name = payload.name
            if payload.mode is not None:
                config.mode = payload.mode
            if payload.max_backups is not None:
                config.max_backups = payload.max_backups
            if payload.exclude_paths is not None:
                config.exclude_paths_json = json.dumps(payload.exclude_paths)
            if payload.before_commands is not None:
                config.before_commands_json = json.dumps(payload.before_commands)
            if payload.after_commands is not None:
                config.after_commands_json = json.dumps(payload.after_commands)

            await db.commit()
            await db.refresh(config)
            return config

    async def delete_config(self, server_id: str, config_id: str) -> None:
        """Delete a backup configuration and disable any schedules referencing it."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            config = await db.get(BackupConfig, config_id)
            if config is None or config.server_id != server_id:
                raise BackupNotFoundError(f"Backup configuration '{config_id}' not found.")

            affected_schedule_ids = list(
                (
                    await db.execute(
                        select(ServerSchedule.id).where(
                            ServerSchedule.backup_config_id == config_id
                        )
                    )
                )
                .scalars()
                .all()
            )
            await db.execute(
                update(ServerSchedule)
                .where(ServerSchedule.backup_config_id == config_id)
                .values(
                    enabled=False,
                    backup_config_id=None,
                    last_error="Backup configuration was deleted.",
                    updated_at=datetime.now(UTC),
                )
            )
            await db.delete(config)
            await db.commit()

        if self._on_config_deleted is not None and affected_schedule_ids:
            await self._on_config_deleted(affected_schedule_ids)

    # --- Backup listing, download & deletion ---

    async def list_backups(self, server_id: str) -> tuple[list[Backup], int]:
        """List backups for a server along with free bytes on the backup filesystem."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            stmt = (
                select(Backup)
                .where(Backup.server_id == server_id)
                .order_by(Backup.created_at.desc())
            )
            items = list((await db.execute(stmt)).scalars().all())

        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        free_bytes = await asyncio.to_thread(get_free_disk_bytes, backups_root)
        return items, free_bytes

    async def get_backup_file_path(self, server_id: str, backup_id: str) -> tuple[Backup, Path]:
        """Return a completed backup record and its validated archive path."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            backup = await db.get(Backup, backup_id)
            if backup is None or backup.server_id != server_id:
                raise BackupNotFoundError(f"Backup '{backup_id}' not found.")
            if backup.status != "completed":
                raise ServerConflictError("Only completed backups can be downloaded.")

        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)
        archive_path = resolve_within_root(server_backup_dir, backup.filename, allow_symlinks=False)
        if not archive_path.is_file():
            raise BackupNotFoundError("Backup archive file is missing on disk.")
        return backup, archive_path

    async def delete_backup(self, server_id: str, backup_id: str) -> None:
        """Delete a backup record and its archive file from disk."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation == "restoring":
                raise ServerConflictError("Cannot delete backups while a restore is in progress.")
            backup = await db.get(Backup, backup_id)
            if backup is None or backup.server_id != server_id:
                raise BackupNotFoundError(f"Backup '{backup_id}' not found.")
            if backup.status == "running":
                raise ServerConflictError("Cannot delete an in-progress backup.")
            filename = backup.filename
            await db.delete(backup)
            await db.commit()

        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)
        if server_backup_dir.is_dir():
            archive_path = resolve_within_root(server_backup_dir, filename, allow_symlinks=False)
            archive_path.unlink(missing_ok=True)
            tmp_path = resolve_within_root(
                server_backup_dir,
                f"{filename}.tmp",
                allow_symlinks=False,
            )
            tmp_path.unlink(missing_ok=True)

    # --- Backup execution ---

    async def trigger_backup(
        self,
        server_id: str,
        *,
        config_id: str | None = None,
        trigger: str = "manual",
        note: str | None = None,
        skip_countdown: bool = False,
        wait: bool = False,
    ) -> Backup:
        """Acquire exclusive lock, persist running backup row, and start backup execution."""
        servers_root = resolve_within_root(self._settings.data_dir, "servers")
        server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
        if not server_dir.is_dir():
            raise ServerConflictError("Server data directory does not exist yet.")

        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            config: BackupConfig | None = None
            if config_id is not None:
                config = await db.get(BackupConfig, config_id)
                if config is None or config.server_id != server_id:
                    raise BackupNotFoundError(f"Backup configuration '{config_id}' not found.")

            server = await self._acquire_operation(db, server_id, "backing_up")

            was_running = (
                server.runtime_state in ("running", "starting") and server.container_id is not None
            )
            if config is not None:
                effective_mode = config.mode if was_running or config.mode == "cold" else "offline"
                exclude_paths = list(json.loads(config.exclude_paths_json))
                before_commands = list(json.loads(config.before_commands_json))
                after_commands = list(json.loads(config.after_commands_json))
                config_name = config.name
            else:
                effective_mode = "live" if was_running else "offline"
                exclude_paths = []
                before_commands = []
                after_commands = []
                config_name = None

            restart_after = effective_mode == "cold" and was_running
            backup_id = f"bkp_{secrets.token_hex(6)}"
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            filename = f"{timestamp}_{backup_id}.tar.zst"
            server_meta = build_backup_metadata_from_server(server)
            metadata_bytes = serialize_backup_metadata(server_meta)

            backup = Backup(
                id=backup_id,
                server_id=server_id,
                config_id=config.id if config is not None else None,
                config_name=config_name,
                filename=filename,
                trigger=trigger,
                mode=effective_mode,
                status="running",
                restart_after=restart_after,
                note=note,
                server_metadata_json=server_meta.model_dump_json(),
            )
            db.add(backup)
            await db.commit()
            await db.refresh(backup)

        coro = self._run_backup_task(
            server_id=server_id,
            backup_id=backup.id,
            config_id=backup.config_id,
            trigger=trigger,
            effective_mode=effective_mode,
            was_running=was_running,
            restart_after=restart_after,
            filename=filename,
            exclude_paths=exclude_paths,
            before_commands=before_commands,
            after_commands=after_commands,
            skip_countdown=skip_countdown,
            metadata_bytes=metadata_bytes,
        )
        if wait:
            await coro
            async with self._session_factory() as db:
                refreshed = await db.get(Backup, backup.id)
                return refreshed or backup

        self._track_task(coro)
        return backup

    async def _run_cold_countdown(self, container_id: str, rcon_password: str) -> None:
        async def rcon_call(cmd: str) -> str:
            return await self._send_rcon(container_id, rcon_password, cmd)

        tick = self._settings.backup_countdown_tick_seconds
        for idx, seconds in enumerate(COLD_BACKUP_COUNTDOWN_STEPS):
            label = _format_countdown_label(seconds)
            await _send_red_chat_warning(
                rcon_call,
                f"Server stopping for backup in {label}.",
            )
            next_step = (
                COLD_BACKUP_COUNTDOWN_STEPS[idx + 1]
                if idx + 1 < len(COLD_BACKUP_COUNTDOWN_STEPS)
                else 0
            )
            delay = (seconds - next_step) * tick
            if delay > 0:
                await asyncio.sleep(delay)

        await _send_red_chat_warning(rcon_call, "Server is stopping for backup now.")

    async def _sync_container_state(self, server_id: str, container_id: str) -> None:
        try:
            status = await self._provider.get_status(container_id)
        except ProviderError:
            return
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            server.runtime_state = status.state
            server.runtime_health = status.health
            server.last_exit_code = status.exit_code
            await db.commit()
            await db.refresh(server)
            payload = _server_status_event(server)
        await self._broadcaster.publish(server_id, payload)

    async def create_pre_upgrade_backup_for_locked_server(
        self,
        server_id: str,
        *,
        note: str,
    ) -> Backup:
        """Create a synchronous offline pre_upgrade backup while caller holds server lock."""
        servers_root = resolve_within_root(self._settings.data_dir, "servers")
        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)

        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            server_meta = build_backup_metadata_from_server(server)
            metadata_bytes = serialize_backup_metadata(server_meta)
            backup_id = f"bkp_{secrets.token_hex(6)}"
            timestamp = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
            filename = f"{timestamp}_{backup_id}.tar.zst"
            backup = Backup(
                id=backup_id,
                server_id=server_id,
                config_id=None,
                config_name=None,
                filename=filename,
                trigger="pre_upgrade",
                mode="offline",
                status="running",
                restart_after=False,
                note=note[:200],
                server_metadata_json=server_meta.model_dump_json(),
            )
            db.add(backup)
            await db.commit()
            await db.refresh(backup)

        try:
            async with self._semaphore:
                archive_result = await asyncio.to_thread(
                    create_tar_zst_archive,
                    server_dir,
                    server_backup_dir,
                    filename,
                    zstd_level=self._settings.backup_zstd_level,
                    min_free_bytes=self._settings.backup_min_free_bytes,
                    metadata_bytes=metadata_bytes,
                )
        except Exception as exc:
            async with self._session_factory() as db:
                row = await db.get(Backup, backup_id)
                if row is not None:
                    row.status = "failed"
                    row.error_message = str(exc)
                    row.completed_at = datetime.now(UTC)
                    await db.commit()
            raise

        async with self._session_factory() as db:
            row = await db.get(Backup, backup_id)
            if row is not None:
                row.status = "completed"
                row.size_bytes = archive_result.size_bytes
                row.uncompressed_bytes = archive_result.uncompressed_bytes
                row.sha256 = archive_result.sha256
                row.completed_at = datetime.now(UTC)
                await db.commit()
                await db.refresh(row)
                completed_backup = row
            else:
                completed_backup = backup

        await self._apply_retention(
            server_id,
            config_id=None,
            trigger="pre_upgrade",
        )
        return completed_backup

    async def _run_backup_task(
        self,
        *,
        server_id: str,
        backup_id: str,
        config_id: str | None,
        trigger: str,
        effective_mode: str,
        was_running: bool,
        restart_after: bool,
        filename: str,
        exclude_paths: list[str],
        before_commands: list[str],
        after_commands: list[str],
        skip_countdown: bool,
        metadata_bytes: bytes | None = None,
    ) -> None:
        servers_root = resolve_within_root(self._settings.data_dir, "servers")
        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)

        container_id: str | None = None
        server_name: str = server_id
        rcon_password: str | None = None
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is not None:
                container_id = server.container_id
                server_name = server.name
            rcon_password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )

        archive_result = None
        error_message: str | None = None
        stopped_for_cold = False

        try:
            if effective_mode == "cold" and was_running:
                if not container_id or not rcon_password:
                    raise ServerOperationError("Missing container or RCON secret for cold backup.")
                if not skip_countdown:
                    await self._run_cold_countdown(container_id, rcon_password)
                if before_commands:
                    await self._run_rcon_commands(container_id, rcon_password, before_commands)
                with contextlib.suppress(RconError):
                    await self._send_rcon(container_id, rcon_password, "stop")
                await self._provider.stop_server(
                    container_id,
                    timeout_seconds=self._settings.stop_timeout_seconds,
                )
                stopped_for_cold = True
                await self._sync_container_state(server_id, container_id)

                try:
                    async with self._semaphore:
                        archive_result = await asyncio.to_thread(
                            create_tar_zst_archive,
                            server_dir,
                            server_backup_dir,
                            filename,
                            zstd_level=self._settings.backup_zstd_level,
                            exclude_paths=exclude_paths,
                            min_free_bytes=self._settings.backup_min_free_bytes,
                            metadata_bytes=metadata_bytes,
                        )
                finally:
                    if stopped_for_cold and restart_after:
                        await self._provider.start_server(container_id)
                        await self._sync_container_state(server_id, container_id)

                if archive_result is not None and after_commands:
                    await self._wait_for_rcon_ready(container_id, rcon_password)
                    await self._run_rcon_commands(container_id, rcon_password, after_commands)

            elif effective_mode == "live" and was_running:
                if not container_id or not rcon_password:
                    raise ServerOperationError("Missing container or RCON secret for live backup.")

                live_cid = container_id
                live_rcon_pw = rcon_password

                async def rcon_call(cmd: str) -> str:
                    return await self._send_rcon(live_cid, live_rcon_pw, cmd)

                async with self._semaphore:
                    save_disabled = False
                    try:
                        if before_commands:
                            await self._run_rcon_commands(
                                container_id,
                                rcon_password,
                                before_commands,
                            )
                        await rcon_call("save-off")
                        save_disabled = True
                        await _send_save_all_flush(rcon_call)
                        if self._settings.backup_rcon_flush_delay_seconds > 0:
                            await asyncio.sleep(self._settings.backup_rcon_flush_delay_seconds)
                        archive_result = await asyncio.to_thread(
                            create_tar_zst_archive,
                            server_dir,
                            server_backup_dir,
                            filename,
                            zstd_level=self._settings.backup_zstd_level,
                            exclude_paths=exclude_paths,
                            min_free_bytes=self._settings.backup_min_free_bytes,
                            metadata_bytes=metadata_bytes,
                        )
                    finally:
                        if save_disabled:
                            try:
                                await rcon_call("save-on")
                            except (ProviderError, RconError) as exc:
                                logger.warning(
                                    "Failed to re-enable auto-save for '%s': %s",
                                    server_id,
                                    exc,
                                )
                    if archive_result is not None and after_commands:
                        await self._run_rcon_commands(container_id, rcon_password, after_commands)
            else:
                async with self._semaphore:
                    archive_result = await asyncio.to_thread(
                        create_tar_zst_archive,
                        server_dir,
                        server_backup_dir,
                        filename,
                        zstd_level=self._settings.backup_zstd_level,
                        exclude_paths=exclude_paths,
                        min_free_bytes=self._settings.backup_min_free_bytes,
                    )
        except asyncio.CancelledError:
            error_message = "Backup cancelled during shutdown."
            raise
        except Exception as exc:
            error_message = str(exc)
        finally:
            now = datetime.now(UTC)
            backup_config_name: str | None = None
            backup_size_bytes: int | None = None
            async with self._session_factory() as db:
                backup = await db.get(Backup, backup_id)
                if backup is not None:
                    backup_config_name = backup.config_name
                    if archive_result is not None and error_message is None:
                        backup.status = "completed"
                        backup.size_bytes = archive_result.size_bytes
                        backup.uncompressed_bytes = archive_result.uncompressed_bytes
                        backup.sha256 = archive_result.sha256
                        backup.error_message = None
                        backup_size_bytes = archive_result.size_bytes
                    else:
                        backup.status = "failed"
                        backup.error_message = error_message or "Backup failed."
                    backup.completed_at = now
                    await db.commit()

            if archive_result is not None and error_message is None:
                await self._apply_retention(
                    server_id,
                    config_id=config_id,
                    trigger=trigger,
                )

            if self._webhook_service is not None and trigger in ("manual", "scheduled"):
                if archive_result is not None and error_message is None:
                    self._webhook_service.notify_backup_succeeded(
                        server_id=server_id,
                        server_name=server_name,
                        config_name=backup_config_name,
                        trigger=trigger,
                        size_bytes=backup_size_bytes,
                    )
                else:
                    self._webhook_service.notify_backup_failed(
                        server_id=server_id,
                        server_name=server_name,
                        operation_label="Backup",
                        config_name=backup_config_name,
                        trigger=trigger,
                        error_message=error_message or "Backup failed.",
                    )

            await self._release_operation(
                server_id,
                error_message=error_message,
            )

    async def _apply_retention(
        self,
        server_id: str,
        *,
        config_id: str | None,
        trigger: str,
    ) -> None:
        """Enforce retention per BackupConfig or separately for pre_rollback backups."""
        async with self._session_factory() as db:
            if config_id is not None:
                config = await db.get(BackupConfig, config_id)
                if config is None:
                    return
                keep_count = config.max_backups
                stmt = (
                    select(Backup)
                    .where(
                        Backup.server_id == server_id,
                        Backup.config_id == config_id,
                        Backup.status == "completed",
                    )
                    .order_by(Backup.created_at.desc())
                )
            elif trigger == "pre_rollback":
                keep_count = self._settings.backup_pre_rollback_retention
                stmt = (
                    select(Backup)
                    .where(
                        Backup.server_id == server_id,
                        Backup.trigger == "pre_rollback",
                        Backup.status == "completed",
                    )
                    .order_by(Backup.created_at.desc())
                )
            elif trigger == "pre_upgrade":
                keep_count = self._settings.backup_pre_upgrade_retention
                stmt = (
                    select(Backup)
                    .where(
                        Backup.server_id == server_id,
                        Backup.trigger == "pre_upgrade",
                        Backup.status == "completed",
                    )
                    .order_by(Backup.created_at.desc())
                )
            else:
                # One-off manual backups without a BackupConfig are never auto-pruned.
                return

            completed = list((await db.execute(stmt)).scalars().all())
            to_remove = completed[keep_count:]
            if not to_remove:
                return

            filenames = [item.filename for item in to_remove]
            for item in to_remove:
                await db.delete(item)
            await db.commit()

        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)
        if server_backup_dir.is_dir():
            for fname in filenames:
                archive_path = resolve_within_root(server_backup_dir, fname, allow_symlinks=False)
                archive_path.unlink(missing_ok=True)

    # --- Atomic one-click rollback ---

    async def trigger_restore(
        self,
        server_id: str,
        backup_id: str,
        *,
        create_pre_rollback_backup: bool = True,
        restart_after_restore: bool = True,
    ) -> Backup:
        """Start an atomic staging rollback for a completed backup archive."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)
            backup = await db.get(Backup, backup_id)
            if backup is None or backup.server_id != server_id:
                raise BackupNotFoundError(f"Backup '{backup_id}' not found.")
            if backup.status != "completed":
                raise ServerConflictError("Only completed backups can be restored.")

            backups_root = resolve_within_root(self._settings.data_dir, "backups")
            server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)
            archive_path = resolve_within_root(
                server_backup_dir,
                backup.filename,
                allow_symlinks=False,
            )
            if not archive_path.is_file():
                raise BackupNotFoundError("Backup archive file is missing on disk.")

            await self._acquire_operation(db, server_id, "restoring")
            await db.refresh(backup)

        self._track_task(
            self._run_restore_task(
                server_id=server_id,
                backup_id=backup_id,
                archive_filename=backup.filename,
                expected_sha256=backup.sha256,
                uncompressed_bytes=backup.uncompressed_bytes,
                size_bytes=backup.size_bytes,
                create_pre_rollback_backup=create_pre_rollback_backup,
                restart_after_restore=restart_after_restore,
            )
        )
        return backup

    async def _restore_server_secrets(
        self,
        staging_dir: Path,
        server: Server,
        rcon_password: str,
        cf_api_key: str | None,
    ) -> None:
        await asyncio.to_thread(
            write_secret_file,
            staging_dir,
            RCON_SECRET_FILENAME,
            rcon_password,
        )
        if (
            server.modpack_platform == "curseforge"
            and image_requires_cf_api_key(server.image)
            and cf_api_key
        ):
            await asyncio.to_thread(
                write_secret_file,
                staging_dir,
                CF_API_KEY_SECRET_FILENAME,
                cf_api_key,
            )
        await asyncio.to_thread(
            inject_server_properties_rcon_password,
            staging_dir,
            rcon_password,
        )

    @staticmethod
    def _is_metadata_compatible_for_restore(
        server: Server,
        target_meta: BackupServerMetadata,
    ) -> bool:
        if server.modpack_platform is not None:
            return (
                target_meta.modpack_platform == server.modpack_platform
                and target_meta.modpack_project_id == server.modpack_project_id
            )
        return target_meta.modpack_platform is None

    @staticmethod
    def _metadata_differs_from_server(
        server: Server,
        target_meta: BackupServerMetadata,
    ) -> bool:
        return (
            server.mc_type != target_meta.mc_type
            or server.mc_version != target_meta.mc_version
            or server.image != target_meta.image
            or server.modpack_version_id != target_meta.modpack_version_id
            or server.modpack_version_name != target_meta.modpack_version_name
        )

    async def _run_restore_task(
        self,
        *,
        server_id: str,
        backup_id: str,
        archive_filename: str,
        expected_sha256: str | None,
        uncompressed_bytes: int | None,
        size_bytes: int | None,
        create_pre_rollback_backup: bool,
        restart_after_restore: bool,
    ) -> None:
        servers_root = resolve_within_root(self._settings.data_dir, "servers")
        backups_root = resolve_within_root(self._settings.data_dir, "backups")
        server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
        server_backup_dir = resolve_within_root(backups_root, server_id, allow_symlinks=False)
        archive_path = resolve_within_root(
            server_backup_dir,
            archive_filename,
            allow_symlinks=False,
        )

        error_message: str | None = None
        was_running = False
        container_id: str | None = None
        server_name: str = server_id
        restore_config_name: str | None = None
        restore_trigger: str = "restore"

        try:
            async with self._semaphore:
                target_meta: BackupServerMetadata | None = None
                async with self._session_factory() as db:
                    server = await self._require_server(db, server_id)
                    server_name = server.name
                    backup_row = await db.get(Backup, backup_id)
                    if backup_row is not None:
                        restore_config_name = backup_row.config_name
                        restore_trigger = backup_row.trigger
                        if backup_row.server_metadata_json:
                            target_meta = parse_backup_metadata_json(
                                backup_row.server_metadata_json
                            )
                    container_id = server.container_id
                    was_running = (
                        server.runtime_state in ("running", "starting") and container_id is not None
                    )
                    rcon_password = await get_encrypted_secret(
                        db,
                        self._cipher,
                        rcon_secret_key(server_id),
                    )
                    if not rcon_password:
                        raise ServerOperationError("Missing encrypted RCON secret.")
                    cf_api_key = await get_encrypted_secret(
                        db,
                        self._cipher,
                        CURSEFORGE_API_KEY_SECRET,
                    )

                if target_meta is None:
                    target_meta = await asyncio.to_thread(
                        extract_backup_metadata_from_tar_zst,
                        archive_path,
                    )

                effective_target_meta: BackupServerMetadata | None = None
                if target_meta is not None and self._is_metadata_compatible_for_restore(
                    server, target_meta
                ):
                    effective_target_meta = target_meta

                effective_image = (
                    effective_target_meta.image if effective_target_meta else server.image
                )
                if (
                    server.modpack_platform == "curseforge"
                    and image_requires_cf_api_key(effective_image)
                    and not cf_api_key
                ):
                    raise ServerOperationError(
                        "A CurseForge API key must be configured in Settings "
                        "to restore this Java 8 CurseForge backup."
                    )

                if was_running and container_id is not None:
                    await self._provider.stop_server(
                        container_id,
                        timeout_seconds=self._settings.stop_timeout_seconds,
                    )
                    await self._sync_container_state(server_id, container_id)

                if create_pre_rollback_backup and server_dir.is_dir() and any(server_dir.iterdir()):
                    pre_id = f"bkp_{secrets.token_hex(6)}"
                    pre_ts = datetime.now(UTC).strftime("%Y%m%dT%H%M%SZ")
                    pre_filename = f"{pre_ts}_{pre_id}.tar.zst"
                    pre_meta = build_backup_metadata_from_server(server)
                    pre_meta_bytes = serialize_backup_metadata(pre_meta)
                    async with self._session_factory() as db:
                        pre_backup = Backup(
                            id=pre_id,
                            server_id=server_id,
                            config_id=None,
                            config_name=None,
                            filename=pre_filename,
                            trigger="pre_rollback",
                            mode="offline",
                            status="running",
                            restart_after=False,
                            note=f"Safety backup before restoring {backup_id}",
                            server_metadata_json=pre_meta.model_dump_json(),
                        )
                        db.add(pre_backup)
                        await db.commit()

                    try:
                        pre_result = await asyncio.to_thread(
                            create_tar_zst_archive,
                            server_dir,
                            server_backup_dir,
                            pre_filename,
                            zstd_level=self._settings.backup_zstd_level,
                            min_free_bytes=self._settings.backup_min_free_bytes,
                            metadata_bytes=pre_meta_bytes,
                        )
                    except Exception as exc:
                        async with self._session_factory() as db:
                            row = await db.get(Backup, pre_id)
                            if row is not None:
                                row.status = "failed"
                                row.error_message = str(exc)
                                row.completed_at = datetime.now(UTC)
                                await db.commit()
                        raise

                    async with self._session_factory() as db:
                        row = await db.get(Backup, pre_id)
                        if row is not None:
                            row.status = "completed"
                            row.size_bytes = pre_result.size_bytes
                            row.uncompressed_bytes = pre_result.uncompressed_bytes
                            row.sha256 = pre_result.sha256
                            row.completed_at = datetime.now(UTC)
                            await db.commit()
                    await self._apply_retention(
                        server_id,
                        config_id=None,
                        trigger="pre_rollback",
                    )

                required_bytes = uncompressed_bytes or ((size_bytes or 0) * 3)
                free_bytes = await asyncio.to_thread(
                    check_free_space,
                    servers_root,
                    required_bytes,
                    self._settings.backup_min_free_bytes,
                )
                max_extract_bytes = max(free_bytes - self._settings.backup_min_free_bytes, 1)

                staging_dir = await asyncio.to_thread(
                    extract_tar_zst_archive,
                    archive_path,
                    servers_root,
                    server_id,
                    expected_sha256=expected_sha256,
                    max_extract_bytes=max_extract_bytes,
                )
                metadata_changed = (
                    effective_target_meta is not None
                    and self._metadata_differs_from_server(server, effective_target_meta)
                )
                try:
                    # Ensure secret files match the target image before swap.
                    if effective_target_meta is not None:
                        server.image = effective_target_meta.image
                    await self._restore_server_secrets(
                        staging_dir, server, rcon_password, cf_api_key
                    )
                    await asyncio.to_thread(
                        atomic_directory_swap,
                        servers_root,
                        server_id,
                        staging_dir,
                    )
                finally:
                    if staging_dir.exists():
                        await asyncio.to_thread(safe_remove_tree, servers_root, staging_dir.name)

                if metadata_changed and effective_target_meta is not None:
                    async with self._session_factory() as db:
                        srv_row = await db.get(Server, server_id)
                        if srv_row is not None:
                            srv_row.mc_type = effective_target_meta.mc_type
                            srv_row.mc_version = effective_target_meta.mc_version
                            srv_row.detected_mc_version = effective_target_meta.detected_mc_version
                            srv_row.image = effective_target_meta.image
                            srv_row.modpack_version_id = effective_target_meta.modpack_version_id
                            srv_row.modpack_version_name = (
                                effective_target_meta.modpack_version_name
                            )
                            srv_row.pre_upgrade_backup_failed = False
                            await db.commit()
                    if self._recreate_server_fn is not None:
                        await self._recreate_server_fn(
                            server_id,
                            restart_after_restore and was_running,
                        )
                else:
                    async with self._session_factory() as db:
                        srv_row = await db.get(Server, server_id)
                        if srv_row is not None and srv_row.pre_upgrade_backup_failed:
                            srv_row.pre_upgrade_backup_failed = False
                            await db.commit()
                    if restart_after_restore and was_running and container_id is not None:
                        await self._provider.start_server(container_id)
                        await self._sync_container_state(server_id, container_id)
                if self._on_restore_completed is not None:
                    self._on_restore_completed(server_id)
        except asyncio.CancelledError:
            error_message = "Restore cancelled during shutdown."
            raise
        except (ArchiveError, ProviderError, ServerOperationError, OSError) as exc:
            error_message = str(exc)
        except Exception as exc:
            error_message = str(exc)
        finally:
            await self._release_operation(server_id, error_message=error_message)
            if self._webhook_service is not None and error_message is not None:
                self._webhook_service.notify_backup_failed(
                    server_id=server_id,
                    server_name=server_name,
                    operation_label="Rollback",
                    config_name=restore_config_name,
                    trigger=restore_trigger,
                    error_message=error_message,
                )
