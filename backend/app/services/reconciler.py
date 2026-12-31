"""Startup reconciliation, ADR 0003 crash-recovery, and live Docker event watcher."""

from __future__ import annotations

import asyncio
import logging
import os
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import TYPE_CHECKING, Any

from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.backup import Backup
from app.models.server import Server
from app.providers.base import (
    ContainerEvent,
    ContainerNotFoundError,
    ManagedContainer,
    ProviderError,
    ServerProvider,
    image_requires_cf_api_key,
)
from app.providers.docker_itzg import CF_API_KEY_SECRET_FILENAME, RCON_SECRET_FILENAME
from app.security.crypto import SecretCipher
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    safe_remove_tree,
    write_secret_file,
)
from app.services.backup_archive import inject_server_properties_rcon_password
from app.services.crash_diagnostics import (
    delete_server_crash_dir,
    record_server_crash,
)
from app.services.rcon import RconError, send_rcon_command
from app.services.secrets import (
    CURSEFORGE_API_KEY_SECRET,
    delete_encrypted_secret,
    get_encrypted_secret,
)
from app.services.server_import import cleanup_expired_imports
from app.services.versions import extract_mc_version_from_log
from app.services.webhooks import WebhookService, delete_server_webhook_secrets
from app.services.world_layout import read_world_name_from_properties

if TYPE_CHECKING:
    from app.services.audit import AuditService

logger = logging.getLogger("voxelpod.reconciler")

RconSender = Callable[[str, int, str, str], Awaitable[str]]
StateChangeCallback = Callable[[str, dict[str, Any]], Awaitable[None]]


def _rcon_secret_key(server_id: str) -> str:
    return f"server:{server_id}:rcon_password"


def _status_payload(server: Server) -> dict[str, Any]:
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


def _select_primary_container(
    containers: list[ManagedContainer],
    preferred_id: str | None,
) -> ManagedContainer:
    if preferred_id:
        for item in containers:
            if item.container_id == preferred_id:
                return item
    for item in containers:
        if item.state == "running":
            return item
    return containers[0]


async def _recover_backing_up(
    server: Server,
    provider: ServerProvider,
    cipher: SecretCipher,
    db: AsyncSession,
    settings: Settings,
    rcon_sender: RconSender,
) -> None:
    """Recover an interrupted backing_up operation per ADR 0003."""
    running_backups = list(
        (
            await db.execute(
                select(Backup).where(
                    Backup.server_id == server.id,
                    Backup.status == "running",
                )
            )
        )
        .scalars()
        .all()
    )
    should_restart = any(item.restart_after for item in running_backups)
    now = datetime.now(UTC)
    for item in running_backups:
        item.status = "failed"
        item.error_message = "Interrupted by VoxelPod restart."
        item.completed_at = now

    if server.container_id:
        try:
            status = await provider.get_status(server.container_id)
            if status.state in ("running", "starting"):
                password = await get_encrypted_secret(db, cipher, _rcon_secret_key(server.id))
                if password:
                    endpoint = await provider.get_rcon_endpoint(server.container_id)
                    await rcon_sender(endpoint.host, endpoint.port, password, "save-on")
            elif should_restart:
                await provider.start_server(server.container_id)
        except (ProviderError, RconError) as exc:
            logger.warning("Backup recovery failed for '%s': %s", server.id, exc)

    try:
        backups_root = resolve_within_root(settings.data_dir, "backups")
        server_backup_dir = resolve_within_root(backups_root, server.id)
        if server_backup_dir.is_dir():
            for tmp_file in server_backup_dir.glob("*.tar.zst.tmp"):
                if not tmp_file.is_symlink():
                    tmp_file.unlink(missing_ok=True)
    except (PathSecurityError, OSError) as exc:
        logger.warning("Backup temp cleanup failed for '%s': %s", server.id, exc)

    server.active_operation = "none"
    server.operation_started_at = None


async def _recover_restoring(
    server: Server,
    settings: Settings,
    cipher: SecretCipher,
    db: AsyncSession,
) -> None:
    """Recover an interrupted atomic restore swap per ADR 0003."""
    running_backups = list(
        (
            await db.execute(
                select(Backup).where(
                    Backup.server_id == server.id,
                    Backup.status == "running",
                )
            )
        )
        .scalars()
        .all()
    )
    now = datetime.now(UTC)
    for item in running_backups:
        item.status = "failed"
        item.error_message = "Interrupted by VoxelPod restart."
        item.completed_at = now

    try:
        backups_root = resolve_within_root(settings.data_dir, "backups")
        server_backup_dir = resolve_within_root(backups_root, server.id)
        if server_backup_dir.is_dir():
            for tmp_file in server_backup_dir.glob("*.tar.zst.tmp"):
                if not tmp_file.is_symlink():
                    tmp_file.unlink(missing_ok=True)

        servers_root = resolve_within_root(settings.data_dir, "servers")
        for staging in servers_root.glob(f".staging-{server.id}-*"):
            if staging.is_symlink():
                staging.unlink(missing_ok=True)
            elif staging.is_dir():
                await asyncio.to_thread(safe_remove_tree, servers_root, staging.name)

        live_dir = resolve_within_root(servers_root, server.id)
        old_dir = resolve_within_root(servers_root, f"{server.id}.old")

        live_exists = live_dir.exists()
        old_exists = old_dir.exists()

        if old_exists and not live_exists:
            os.replace(old_dir, live_dir)
            server.last_error = "Interrupted restore rolled back to previous world directory."
        elif old_exists and live_exists:
            await asyncio.to_thread(safe_remove_tree, servers_root, old_dir.name)
        elif not old_exists and not live_exists:
            server.runtime_state = "error"
            server.last_error = (
                "Restore interrupted with missing world directory; manual check needed."
            )

        if live_dir.is_dir():
            rcon_password = await get_encrypted_secret(db, cipher, _rcon_secret_key(server.id))
            if rcon_password:
                await asyncio.to_thread(
                    write_secret_file,
                    live_dir,
                    RCON_SECRET_FILENAME,
                    rcon_password,
                )
                await asyncio.to_thread(
                    inject_server_properties_rcon_password,
                    live_dir,
                    rcon_password,
                )
            if server.modpack_platform == "curseforge" and image_requires_cf_api_key(server.image):
                cf_key = await get_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET)
                if cf_key:
                    await asyncio.to_thread(
                        write_secret_file,
                        live_dir,
                        CF_API_KEY_SECRET_FILENAME,
                        cf_key,
                    )
    except (PathSecurityError, OSError) as exc:
        server.runtime_state = "error"
        server.last_error = f"Restore recovery failed: {exc}"

    server.active_operation = "none"
    server.operation_started_at = None


def _cleanup_mod_temp_files(server_id: str, settings: Settings) -> None:
    """Remove leftover staged mod download files from servers/<id>/mods/."""
    servers_root = settings.data_dir.resolve() / "servers"
    try:
        mods_dir = resolve_within_root(servers_root, server_id, "mods", allow_symlinks=False)
    except PathSecurityError:
        return
    if not mods_dir.exists() or not mods_dir.is_dir():
        return
    for entry in mods_dir.iterdir():
        if entry.is_symlink():
            continue
        if entry.name.startswith(".voxelpod-mod.tmp.") and entry.is_file():
            entry.unlink(missing_ok=True)


async def _recover_managing_mods(server: Server, settings: Settings) -> None:
    """Recover an interrupted managing_mods operation by cleaning up staged temp files."""
    await asyncio.to_thread(_cleanup_mod_temp_files, server.id, settings)
    server.active_operation = "none"
    server.operation_started_at = None


def _cleanup_datapack_temp_files(server_id: str, settings: Settings) -> None:
    try:
        servers_root = settings.data_dir.resolve() / "servers"
        server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
        world_name = read_world_name_from_properties(server_dir)
        world_dir = resolve_within_root(server_dir, world_name, allow_symlinks=False)
        datapacks_dir = resolve_within_root(world_dir, "datapacks", allow_symlinks=False)
    except PathSecurityError:
        return
    if not datapacks_dir.exists() or not datapacks_dir.is_dir():
        return
    for entry in datapacks_dir.iterdir():
        if entry.is_symlink():
            continue
        if entry.name.startswith(".voxelpod-datapack.tmp.") and entry.is_file():
            entry.unlink(missing_ok=True)


async def _recover_managing_datapacks(server: Server, settings: Settings) -> None:
    """Recover an interrupted managing_datapacks operation by cleaning up staged temp files."""
    await asyncio.to_thread(_cleanup_datapack_temp_files, server.id, settings)
    server.active_operation = "none"
    server.operation_started_at = None


async def _sync_server_from_docker(
    server: Server,
    containers: list[ManagedContainer],
    provider: ServerProvider,
    *,
    db: AsyncSession,
    cipher: SecretCipher,
    settings: Settings,
    audit_service: AuditService | None = None,
) -> None:
    """Adopt matching container, clean up duplicates, and sync runtime status."""
    if not containers:
        server.container_id = None
        if server.runtime_state != "error":
            server.runtime_state = "not_created"
        server.runtime_health = None
        return

    primary = _select_primary_container(containers, server.container_id)
    server.container_id = primary.container_id

    for extra in containers:
        if extra.container_id != primary.container_id and extra.state != "running":
            try:
                await provider.remove_server(extra.container_id, force=False)
            except ProviderError as exc:
                logger.warning(
                    "Failed to remove duplicate container '%s': %s",
                    extra.container_id,
                    exc,
                )

    try:
        status = await provider.get_status(primary.container_id)
    except ContainerNotFoundError:
        server.container_id = None
        server.runtime_state = "not_created"
        server.runtime_health = None
        return
    except ProviderError as exc:
        logger.warning("Failed to inspect container '%s': %s", primary.container_id, exc)
        return

    server.runtime_state = status.state
    server.runtime_health = status.health
    server.last_exit_code = status.exit_code
    server.last_oom_killed = status.oom_killed
    if status.state == "crashed":
        await record_server_crash(
            db,
            server,
            provider=provider,
            cipher=cipher,
            settings=settings,
            exit_code=status.exit_code,
            oom_killed=status.oom_killed,
            finished_at=status.finished_at,
            audit_service=audit_service,
        )
    elif status.state in ("running", "starting"):
        server.last_oom_killed = False
        if server.last_error and server.last_error.startswith(
            "Container terminated by Out of Memory"
        ):
            server.last_error = None
    if status.state in ("running", "starting") or (
        status.state == "stopped" and server.detected_mc_version is None
    ):
        await _detect_version_from_logs(server, primary.container_id, provider)


async def _detect_version_from_logs(
    server: Server,
    container_id: str,
    provider: ServerProvider,
) -> None:
    try:
        async for line in provider.stream_logs(container_id, tail=400, follow=False):
            detected = extract_mc_version_from_log(line)
            if detected:
                server.detected_mc_version = detected
    except ProviderError:
        pass


async def reconcile_servers(
    session_factory: async_sessionmaker[AsyncSession],
    provider: ServerProvider,
    cipher: SecretCipher,
    settings: Settings,
    *,
    rcon_sender: RconSender = send_rcon_command,
    on_state_change: StateChangeCallback | None = None,
    webhook_service: WebhookService | None = None,
    audit_service: AuditService | None = None,
) -> dict[str, int]:
    """Synchronize SQLite server records with Docker and recover interrupted operations."""
    if not await provider.ping():
        logger.warning("Docker socket proxy unreachable during reconciliation; skipping.")
        return {"reconciled": 0, "recovered": 0, "orphaned": 0}

    managed = await provider.list_managed_containers()
    by_server_id: dict[str, list[ManagedContainer]] = {}
    for container in managed:
        by_server_id.setdefault(container.server_id, []).append(container)

    reconciled_count = 0
    recovered_count = 0
    updates: list[tuple[str, dict[str, Any]]] = []

    async with session_factory() as db:
        servers = list((await db.execute(select(Server))).scalars().all())
        known_ids = {srv.id for srv in servers}

        for server in servers:
            containers = by_server_id.get(server.id, [])
            op = server.active_operation

            if op == "deleting":
                for item in containers:
                    try:
                        await provider.remove_server(item.container_id, force=True)
                    except ProviderError as exc:
                        logger.warning(
                            "Delete recovery failed for '%s': %s",
                            item.container_id,
                            exc,
                        )
                await delete_encrypted_secret(db, _rcon_secret_key(server.id))
                deleted_webhook_ids = await delete_server_webhook_secrets(db, server.id)
                if webhook_service is not None and deleted_webhook_ids:
                    webhook_service.clear_cooldowns_for_webhooks(deleted_webhook_ids)
                await asyncio.to_thread(delete_server_crash_dir, settings.data_dir, server.id)
                await db.delete(server)
                recovered_count += 1
                updates.append((server.id, {"type": "deleted", "server_id": server.id}))
                continue

            if op == "backing_up":
                await _recover_backing_up(server, provider, cipher, db, settings, rcon_sender)
                recovered_count += 1
            elif op == "restoring":
                await _recover_restoring(server, settings, cipher, db)
                recovered_count += 1
            elif op == "managing_mods":
                await _recover_managing_mods(server, settings)
                recovered_count += 1
            elif op == "managing_datapacks":
                await _recover_managing_datapacks(server, settings)
                recovered_count += 1
            elif op in ("creating", "recreating"):
                server.active_operation = "none"
                server.operation_started_at = None
                if not containers:
                    server.runtime_state = "not_created"
                    server.last_error = f"Interrupted during '{op}' operation."
                recovered_count += 1

            await _sync_server_from_docker(
                server,
                containers,
                provider,
                db=db,
                cipher=cipher,
                settings=settings,
                audit_service=audit_service,
            )
            reconciled_count += 1
            updates.append((server.id, _status_payload(server)))

        await db.commit()

    orphaned_count = 0
    for server_id, containers in by_server_id.items():
        if server_id not in known_ids:
            orphaned_count += len(containers)
            logger.warning(
                "Orphaned managed container(s) found for unknown server_id '%s': %s",
                server_id,
                [c.container_id for c in containers],
            )

    if on_state_change is not None:
        for server_id, payload in updates:
            await on_state_change(server_id, payload)

    await asyncio.to_thread(
        cleanup_expired_imports,
        settings.data_dir,
        settings.import_staging_ttl_minutes,
    )

    return {
        "reconciled": reconciled_count,
        "recovered": recovered_count,
        "orphaned": orphaned_count,
    }


async def handle_container_event(
    event: ContainerEvent,
    session_factory: async_sessionmaker[AsyncSession],
    provider: ServerProvider,
    *,
    cipher: SecretCipher | None = None,
    settings: Settings | None = None,
    on_state_change: StateChangeCallback | None = None,
    webhook_service: WebhookService | None = None,
    audit_service: AuditService | None = None,
) -> None:
    """Update a single server's runtime state from a Docker container event."""
    payload: dict[str, Any] | None = None
    crashed_info: tuple[Server, int | None, str | None, bool, str | None] | None = None

    async with session_factory() as db:
        server = await db.get(Server, event.server_id)
        if server is None:
            return

        # Avoid racing with an active deleting or recreating lock.
        if server.active_operation in ("deleting", "recreating"):
            return

        previous_state = server.runtime_state
        if event.action == "destroy":
            if server.container_id == event.container_id:
                server.container_id = None
                server.runtime_state = "not_created"
                server.runtime_health = None
        else:
            try:
                status = await provider.get_status(event.container_id)
            except ContainerNotFoundError:
                if server.container_id == event.container_id:
                    server.container_id = None
                    server.runtime_state = "not_created"
                    server.runtime_health = None
            except ProviderError as exc:
                logger.debug("Event status refresh failed for '%s': %s", event.server_id, exc)
                return
            else:
                server.container_id = event.container_id
                server.runtime_state = status.state
                server.runtime_health = status.health
                server.last_exit_code = status.exit_code
                server.last_oom_killed = status.oom_killed
                recorded_crash = None
                if status.state == "crashed":
                    if server.active_operation not in ("deleting", "recreating", "restoring"):
                        recorded_crash = await record_server_crash(
                            db,
                            server,
                            provider=provider,
                            cipher=cipher,
                            settings=settings,
                            exit_code=status.exit_code,
                            oom_killed=status.oom_killed,
                            finished_at=status.finished_at,
                            audit_service=audit_service,
                        )
                elif status.state in ("running", "starting"):
                    server.last_oom_killed = False
                    if server.last_error and server.last_error.startswith(
                        "Container terminated by Out of Memory"
                    ):
                        server.last_error = None
                if status.state in ("running", "starting") or (
                    status.state == "stopped" and server.detected_mc_version is None
                ):
                    await _detect_version_from_logs(server, event.container_id, provider)
                if (
                    previous_state != "crashed"
                    and status.state == "crashed"
                    and server.active_operation not in ("deleting", "recreating", "restoring")
                ):
                    crashed_info = (
                        server,
                        status.exit_code,
                        recorded_crash.cause_code if recorded_crash else server.last_crash_cause,
                        status.oom_killed,
                        recorded_crash.cause_summary if recorded_crash else None,
                    )

        await db.commit()
        payload = _status_payload(server)

    if crashed_info is not None and webhook_service is not None:
        srv, exit_code, cause_code, oom_killed, cause_summary = crashed_info
        webhook_service.notify_server_crashed(
            srv,
            exit_code=exit_code,
            cause_code=cause_code,
            oom_killed=oom_killed,
            cause_summary=cause_summary,
        )

    if payload is not None and on_state_change is not None:
        await on_state_change(event.server_id, payload)


async def run_event_watcher(
    session_factory: async_sessionmaker[AsyncSession],
    provider: ServerProvider,
    cipher: SecretCipher,
    settings: Settings,
    *,
    on_state_change: StateChangeCallback | None = None,
    webhook_service: WebhookService | None = None,
    audit_service: AuditService | None = None,
) -> None:
    """Continuously watch Docker events with exponential backoff and reconnect reconciliation."""
    backoff_seconds = 1.0
    first_connect = True

    while True:
        try:
            if not await provider.ping():
                raise ProviderError("Docker socket proxy unreachable.")

            if not first_connect:
                await reconcile_servers(
                    session_factory,
                    provider,
                    cipher,
                    settings,
                    on_state_change=on_state_change,
                    webhook_service=webhook_service,
                    audit_service=audit_service,
                )
            first_connect = False
            backoff_seconds = 1.0

            async for event in provider.watch_events():
                await handle_container_event(
                    event,
                    session_factory,
                    provider,
                    cipher=cipher,
                    settings=settings,
                    on_state_change=on_state_change,
                    webhook_service=webhook_service,
                    audit_service=audit_service,
                )
        except asyncio.CancelledError:
            raise
        except (ProviderError, OSError) as exc:
            logger.debug(
                "Docker event watcher disconnected (%s); retrying in %.1fs.",
                exc,
                backoff_seconds,
            )
            await asyncio.sleep(backoff_seconds)
            backoff_seconds = min(backoff_seconds * 2.0, 30.0)
        except Exception:
            logger.exception(
                "Unexpected error in Docker event watcher; retrying in %.1fs.",
                backoff_seconds,
            )
            await asyncio.sleep(backoff_seconds)
            backoff_seconds = min(backoff_seconds * 2.0, 30.0)
