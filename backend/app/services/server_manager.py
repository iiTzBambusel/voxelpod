"""Server lifecycle orchestration, operation locking, RCON, and status broadcasting."""

from __future__ import annotations

import asyncio
import logging
import secrets
from collections.abc import Awaitable, Callable
from datetime import UTC, datetime
from typing import Any, cast

from sqlalchemy import func, or_, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.models.server import Server
from app.providers.base import (
    ActiveOperation,
    ContainerNotFoundError,
    ContainerStatus,
    JvmFlagsPreset,
    ModpackPlatform,
    ModpackSpec,
    ProviderError,
    ServerCreateSpec,
    ServerProvider,
    image_requires_cf_api_key,
    validate_jvm_preset_for_image,
)
from app.schemas.imports import ImportFinalizeRequest
from app.schemas.modpack import ModpackDeployRequest
from app.schemas.server import (
    ServerConfigResponse,
    ServerConfigUpdateRequest,
    ServerCreateRequest,
    ServerStatsResponse,
    ServerType,
    ServerUpdateRequest,
    resolve_create_jvm_flags,
)
from app.security.crypto import SecretCipher
from app.security.paths import PathSecurityError, resolve_within_root, safe_remove_tree
from app.services.crash_diagnostics import delete_server_crash_dir
from app.services.modpacks import ModpackHubService, ModpackServiceError
from app.services.ports import allocate_port
from app.services.rcon import RconError, send_rcon_command
from app.services.resources import ServerStatsCache
from app.services.secrets import (
    CURSEFORGE_API_KEY_SECRET,
    delete_encrypted_secret,
    get_encrypted_secret,
    set_encrypted_secret,
)
from app.services.server_import import finalize_staging_to_server_dir
from app.services.server_properties import (
    HIDDEN_MANAGED_KEYS,
    LOCKED_MANAGED_KEYS,
    read_server_properties,
    write_initial_game_settings,
    write_server_properties,
)
from app.services.server_upgrades import (
    ServerUpgradeValidationError,
    UpgradePlan,
    validate_base_upgrade,
    validate_modpack_upgrade,
)
from app.services.versions import VersionCatalogService
from app.services.webhooks import WebhookService, delete_server_webhook_secrets
from app.services.world_layout import (
    WorldLayoutTarget,
    convert_world_layout,
    read_world_name_from_properties,
)

logger = logging.getLogger("voxelpod.servers")

RconSender = Callable[[str, int, str, str], Awaitable[str]]


class ServerNotFoundError(LookupError):
    """Raised when a requested server does not exist."""


class ServerConflictError(RuntimeError):
    """Raised when an operation conflicts with the server's lock or state."""


class ServerOperationError(RuntimeError):
    """Raised when a container/RCON operation fails."""


def rcon_secret_key(server_id: str) -> str:
    """Return the app_secrets key for a server's RCON password."""
    return f"server:{server_id}:rcon_password"


class StatusBroadcaster:
    """In-memory pub/sub for pushing server status updates to active WebSockets."""

    def __init__(self) -> None:
        self._subscribers: dict[str, set[asyncio.Queue[dict[str, Any]]]] = {}

    def subscribe(self, server_id: str) -> asyncio.Queue[dict[str, Any]]:
        queue: asyncio.Queue[dict[str, Any]] = asyncio.Queue(maxsize=64)
        self._subscribers.setdefault(server_id, set()).add(queue)
        return queue

    def unsubscribe(self, server_id: str, queue: asyncio.Queue[dict[str, Any]]) -> None:
        subs = self._subscribers.get(server_id)
        if subs is None:
            return
        subs.discard(queue)
        if not subs:
            self._subscribers.pop(server_id, None)

    async def publish(self, server_id: str, payload: dict[str, Any]) -> None:
        for queue in list(self._subscribers.get(server_id, ())):
            if queue.full():
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
            queue.put_nowait(payload)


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
        "mc_type": server.mc_type,
        "mc_version": server.mc_version,
        "modpack_version_id": server.modpack_version_id,
        "modpack_version_name": server.modpack_version_name,
        "image": server.image,
        "jvm_flags_preset": server.jvm_flags_preset,
        "use_aikar_flags": server.use_aikar_flags,
        "pre_upgrade_backup_failed": server.pre_upgrade_backup_failed,
        "last_oom_killed": server.last_oom_killed,
        "last_crash_cause": server.last_crash_cause,
        "last_crash_at": server.last_crash_at.isoformat() if server.last_crash_at else None,
    }


def _apply_container_status(server: Server, status: ContainerStatus) -> None:
    """Apply container status and OOMKilled diagnostics onto a Server row."""
    server.runtime_state = status.state
    server.runtime_health = status.health
    server.last_exit_code = status.exit_code
    server.last_oom_killed = status.oom_killed
    if status.state == "crashed" and status.oom_killed:
        server.last_error = (
            "Container terminated by Out of Memory (OOMKilled). "
            "Increase server RAM or check memory usage."
        )
    elif status.state in ("running", "starting"):
        server.last_oom_killed = False
        if server.last_error and server.last_error.startswith(
            "Container terminated by Out of Memory"
        ):
            server.last_error = None


PreUpgradeBackupHook = Callable[[str, str], Awaitable[Any]]


class ServerManager:
    """Coordinates SQLite server state, operation locks, Docker provider, and RCON."""

    def __init__(
        self,
        *,
        session_factory: async_sessionmaker[AsyncSession],
        provider: ServerProvider,
        cipher: SecretCipher,
        settings: Settings,
        broadcaster: StatusBroadcaster | None = None,
        rcon_sender: RconSender = send_rcon_command,
        version_catalog: VersionCatalogService | None = None,
        modpack_hub: ModpackHubService | None = None,
        webhook_service: WebhookService | None = None,
    ) -> None:
        self._session_factory = session_factory
        self._provider = provider
        self._cipher = cipher
        self._settings = settings
        self.broadcaster = broadcaster or StatusBroadcaster()
        self._rcon_sender = rcon_sender
        self._version_catalog = version_catalog
        self._modpack_hub = modpack_hub
        self._webhook_service = webhook_service
        self._stats_cache = ServerStatsCache(ttl_seconds=2.0)
        self._tasks: set[asyncio.Task[None]] = set()
        self._on_server_deleted: Callable[[str], Awaitable[None]] | None = None
        self._on_disk_mutated: Callable[[str], None] | None = None
        self._pre_upgrade_backup_fn: PreUpgradeBackupHook | None = None

    @property
    def stats_cache(self) -> ServerStatsCache:
        """Expose the shared container stats cache."""
        return self._stats_cache

    def set_on_server_deleted(self, hook: Callable[[str], Awaitable[None]]) -> None:
        """Register a callback invoked before a server record is deleted."""
        self._on_server_deleted = hook

    def set_on_disk_mutated(self, hook: Callable[[str], None]) -> None:
        """Register a callback invoked when a server's disk footprint changes."""
        self._on_disk_mutated = hook

    def set_pre_upgrade_backup_fn(self, hook: PreUpgradeBackupHook) -> None:
        """Register a callback to create a synchronous pre_upgrade safety backup."""
        self._pre_upgrade_backup_fn = hook

    def _notify_disk_mutated(self, server_id: str) -> None:
        if self._on_disk_mutated is not None:
            self._on_disk_mutated(server_id)

    @staticmethod
    async def _next_top_sort_order(db: AsyncSession) -> int:
        min_order = (await db.execute(select(func.min(Server.sort_order)))).scalar_one_or_none()
        return 0 if min_order is None else int(min_order) - 1

    async def _resolve_initial_version(self, mc_type: str, mc_version: str) -> str | None:
        upper = mc_version.strip().upper()
        if upper == "LATEST":
            if self._version_catalog is None:
                return None
            if mc_type in ("VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"):
                catalog = await self._version_catalog.get_versions(cast(ServerType, mc_type))
                return catalog.latest
            return None
        if upper == "SNAPSHOT":
            return None
        return mc_version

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
            logger.exception("Unhandled exception in background server task.")

    async def wait_for_tasks(self, timeout_seconds: float = 5.0) -> None:
        """Wait for all active background provisioning/recreate tasks to finish."""
        pending = [task for task in self._tasks if not task.done()]
        if not pending:
            return
        await asyncio.wait(pending, timeout=timeout_seconds)

    async def shutdown(self) -> None:
        """Cancel and await any pending background tasks on application shutdown."""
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
        await self.broadcaster.publish(server_id, _server_status_event(server))
        return server

    async def list_servers(
        self,
        *,
        search: str | None = None,
        status: str | None = None,
        mc_type: str | None = None,
        sort: str = "created_at",
        order: str = "desc",
        page: int = 1,
        page_size: int = 20,
    ) -> tuple[list[Server], int, dict[str, int]]:
        """Query servers with search, filtering, sorting, pagination, and state counts."""
        async with self._session_factory() as db:
            counts_rows = (
                await db.execute(
                    select(Server.runtime_state, func.count(Server.id)).group_by(
                        Server.runtime_state
                    )
                )
            ).all()
            counts_by_state = {str(state): int(cnt) for state, cnt in counts_rows}

            stmt = select(Server)
            count_stmt = select(func.count(Server.id))

            filters = []
            if search and search.strip():
                term = f"%{search.strip()}%"
                filters.append(or_(Server.name.ilike(term), Server.id.ilike(term)))
            if status and status.strip():
                filters.append(Server.runtime_state == status.strip().lower())
            if mc_type and mc_type.strip():
                filters.append(Server.mc_type == mc_type.strip().upper())

            for flt in filters:
                stmt = stmt.where(flt)
                count_stmt = count_stmt.where(flt)

            total = int((await db.execute(count_stmt)).scalar_one())

            sort_columns = {
                "name": Server.name,
                "host_port": Server.host_port,
                "runtime_state": Server.runtime_state,
                "created_at": Server.created_at,
                "memory_mb": Server.memory_mb,
            }
            if sort == "custom":
                if order == "asc":
                    stmt = stmt.order_by(Server.sort_order.asc(), Server.created_at.desc())
                else:
                    stmt = stmt.order_by(Server.sort_order.desc(), Server.created_at.asc())
            else:
                sort_col = sort_columns.get(sort, Server.created_at)
                stmt = stmt.order_by(sort_col.asc() if order == "asc" else sort_col.desc())
            stmt = stmt.offset((page - 1) * page_size).limit(page_size)

            items = list((await db.execute(stmt)).scalars().all())
            return items, total, counts_by_state

    async def get_server(self, server_id: str) -> Server:
        """Return a single server record or raise ServerNotFoundError."""
        async with self._session_factory() as db:
            return await self._require_server(db, server_id)

    async def create_server(self, payload: ServerCreateRequest) -> Server:
        """Persist a new server with encrypted RCON secret and provision its container."""
        server_id = f"srv_{secrets.token_hex(6)}"
        rcon_password = secrets.token_urlsafe(24)
        initial_detected = await self._resolve_initial_version(
            payload.mc_type,
            payload.mc_version,
        )
        preset, use_aikar = resolve_create_jvm_flags(
            payload.jvm_flags_preset,
            payload.use_aikar_flags,
            payload.model_fields_set,
        )
        now = datetime.now(UTC)

        for attempt in range(2):
            async with self._session_factory() as db:
                host_port = await allocate_port(
                    db,
                    self._provider,
                    self._settings,
                    payload.host_port,
                )
                top_order = await self._next_top_sort_order(db)
                server = Server(
                    id=server_id,
                    name=payload.name,
                    mc_type=payload.mc_type,
                    mc_version=payload.mc_version,
                    detected_mc_version=initial_detected,
                    image=payload.image,
                    memory_mb=payload.memory_mb,
                    use_aikar_flags=use_aikar,
                    jvm_flags_preset=preset,
                    sort_order=top_order,
                    mc_log_retention_days=payload.mc_log_retention_days,
                    host_port=host_port,
                    container_id=None,
                    runtime_state="not_created",
                    runtime_health=None,
                    last_exit_code=None,
                    last_error=None,
                    active_operation="creating",
                    operation_started_at=now,
                    eula_accepted_at=now,
                )
                db.add(server)
                await set_encrypted_secret(
                    db,
                    self._cipher,
                    rcon_secret_key(server_id),
                    rcon_password,
                )
                try:
                    await db.commit()
                    await db.refresh(server)
                    break
                except IntegrityError as exc:
                    await db.rollback()
                    if payload.host_port is None and attempt == 0:
                        continue
                    raise ServerConflictError("Host port is already allocated.") from exc

        if payload.game_settings is not None:
            await asyncio.to_thread(
                write_initial_game_settings,
                self._settings.data_dir,
                server_id,
                payload.game_settings,
                rcon_password=rcon_password,
            )

        self._track_task(self._provision_container(server_id, auto_start=payload.auto_start))
        return server

    async def _build_create_spec(
        self,
        db: AsyncSession,
        server: Server,
        rcon_password: str,
    ) -> ServerCreateSpec:
        modpack: ModpackSpec | None = None
        cf_api_key: str | None = None
        if server.modpack_platform is not None:
            modpack = ModpackSpec(
                platform=cast(ModpackPlatform, server.modpack_platform),
                project_id=server.modpack_project_id or "",
                slug=server.modpack_slug,
                version_id=server.modpack_version_id,
            )
            if modpack.platform == "curseforge" and image_requires_cf_api_key(server.image):
                cf_api_key = await get_encrypted_secret(
                    db,
                    self._cipher,
                    CURSEFORGE_API_KEY_SECRET,
                )
                if not cf_api_key:
                    raise ServerOperationError(
                        "A CurseForge API key must be configured in Settings "
                        "to run Java 8 CurseForge modpacks."
                    )

        return ServerCreateSpec(
            server_id=server.id,
            host_port=server.host_port,
            rcon_password=rcon_password,
            accept_eula=True,
            image=server.image,
            mc_type=server.mc_type,
            mc_version=server.mc_version,
            memory_mb=server.memory_mb,
            use_aikar_flags=server.use_aikar_flags,
            jvm_flags_preset=cast(JvmFlagsPreset, server.jvm_flags_preset),
            modpack=modpack,
            cf_api_key=cf_api_key,
        )

    async def create_modpack_server(self, payload: ModpackDeployRequest) -> Server:
        """Persist a new modpack-backed server and provision its sibling container."""
        try:
            modpack_spec = ModpackSpec(
                platform=payload.platform,
                project_id=payload.project_id,
                slug=payload.slug,
                version_id=payload.version_id,
            )
        except ValueError as exc:
            raise ServerOperationError(str(exc)) from exc

        mc_type_map: dict[ModpackPlatform, str] = {
            "modrinth": "MODRINTH",
            "curseforge": "AUTO_CURSEFORGE",
            "ftb": "FTBA",
        }
        preset, use_aikar = resolve_create_jvm_flags(
            payload.jvm_flags_preset,
            payload.use_aikar_flags,
            payload.model_fields_set,
        )
        mc_type = mc_type_map[payload.platform]
        server_id = f"srv_{secrets.token_hex(6)}"
        rcon_password = secrets.token_urlsafe(24)
        now = datetime.now(UTC)

        for attempt in range(2):
            async with self._session_factory() as db:
                if modpack_spec.platform == "curseforge" and image_requires_cf_api_key(
                    payload.image
                ):
                    cf_key = await get_encrypted_secret(
                        db,
                        self._cipher,
                        CURSEFORGE_API_KEY_SECRET,
                    )
                    if not cf_key:
                        raise ServerOperationError(
                            "A CurseForge API key must be configured in Settings "
                            "to run Java 8 CurseForge modpacks."
                        )

                host_port = await allocate_port(
                    db,
                    self._provider,
                    self._settings,
                    payload.host_port,
                )
                top_order = await self._next_top_sort_order(db)
                server = Server(
                    id=server_id,
                    name=payload.server_name,
                    mc_type=mc_type,
                    mc_version=payload.mc_version or "LATEST",
                    detected_mc_version=payload.mc_version,
                    modpack_platform=modpack_spec.platform,
                    modpack_project_id=modpack_spec.project_id,
                    modpack_slug=modpack_spec.slug,
                    modpack_name=payload.modpack_name,
                    modpack_version_id=modpack_spec.version_id,
                    modpack_version_name=payload.version_name,
                    image=payload.image,
                    memory_mb=payload.memory_mb,
                    use_aikar_flags=use_aikar,
                    jvm_flags_preset=preset,
                    sort_order=top_order,
                    mc_log_retention_days=payload.mc_log_retention_days,
                    host_port=host_port,
                    container_id=None,
                    runtime_state="not_created",
                    runtime_health=None,
                    last_exit_code=None,
                    last_error=None,
                    active_operation="creating",
                    operation_started_at=now,
                    eula_accepted_at=now,
                )
                db.add(server)
                await set_encrypted_secret(
                    db,
                    self._cipher,
                    rcon_secret_key(server_id),
                    rcon_password,
                )
                try:
                    await db.commit()
                    await db.refresh(server)
                    break
                except IntegrityError as exc:
                    await db.rollback()
                    if payload.host_port is None and attempt == 0:
                        continue
                    raise ServerConflictError("Host port is already allocated.") from exc

        if payload.game_settings is not None:
            await asyncio.to_thread(
                write_initial_game_settings,
                self._settings.data_dir,
                server_id,
                payload.game_settings,
                rcon_password=rcon_password,
            )

        self._track_task(self._provision_container(server_id, auto_start=payload.auto_start))
        return server

    async def create_imported_server(
        self,
        import_id: str,
        payload: ImportFinalizeRequest,
    ) -> Server:
        """Finalize a staged import directory into a new managed server and provision it."""
        modpack_spec: ModpackSpec | None = None
        mc_type: str = payload.mc_type
        mc_version = payload.mc_version
        detected_mc_version: str | None = None

        if payload.target_mode == "modpack":
            if payload.modpack_platform is None or payload.modpack_project_id is None:
                raise ServerOperationError(
                    "Modpack platform and project_id are required in modpack mode."
                )
            try:
                modpack_spec = ModpackSpec(
                    platform=payload.modpack_platform,
                    project_id=payload.modpack_project_id,
                    slug=payload.modpack_slug,
                    version_id=payload.modpack_version_id,
                )
            except ValueError as exc:
                raise ServerOperationError(str(exc)) from exc
            mc_type_map: dict[ModpackPlatform, str] = {
                "modrinth": "MODRINTH",
                "curseforge": "AUTO_CURSEFORGE",
                "ftb": "FTBA",
            }
            mc_type = mc_type_map[payload.modpack_platform]
            mc_version = payload.mc_version or "LATEST"
            detected_mc_version = payload.mc_version
        else:
            detected_mc_version = await self._resolve_initial_version(mc_type, mc_version)

        preset, use_aikar = resolve_create_jvm_flags(
            payload.jvm_flags_preset,
            payload.use_aikar_flags,
            payload.model_fields_set,
        )
        server_id = f"srv_{secrets.token_hex(6)}"
        rcon_password = secrets.token_urlsafe(24)
        now = datetime.now(UTC)

        for attempt in range(2):
            async with self._session_factory() as db:
                if (
                    modpack_spec is not None
                    and modpack_spec.platform == "curseforge"
                    and image_requires_cf_api_key(payload.image)
                ):
                    cf_key = await get_encrypted_secret(
                        db,
                        self._cipher,
                        CURSEFORGE_API_KEY_SECRET,
                    )
                    if not cf_key:
                        raise ServerOperationError(
                            "A CurseForge API key must be configured in Settings "
                            "to run Java 8 CurseForge modpacks."
                        )

                host_port = await allocate_port(
                    db,
                    self._provider,
                    self._settings,
                    payload.host_port,
                )
                top_order = await self._next_top_sort_order(db)
                server = Server(
                    id=server_id,
                    name=payload.name,
                    mc_type=mc_type,
                    mc_version=mc_version,
                    detected_mc_version=detected_mc_version,
                    modpack_platform=modpack_spec.platform if modpack_spec else None,
                    modpack_project_id=modpack_spec.project_id if modpack_spec else None,
                    modpack_slug=modpack_spec.slug if modpack_spec else None,
                    modpack_name=payload.modpack_name if modpack_spec else None,
                    modpack_version_id=modpack_spec.version_id if modpack_spec else None,
                    modpack_version_name=payload.modpack_version_name if modpack_spec else None,
                    image=payload.image,
                    memory_mb=payload.memory_mb,
                    use_aikar_flags=use_aikar,
                    jvm_flags_preset=preset,
                    sort_order=top_order,
                    mc_log_retention_days=payload.mc_log_retention_days,
                    host_port=host_port,
                    container_id=None,
                    runtime_state="not_created",
                    runtime_health=None,
                    last_exit_code=None,
                    last_error=None,
                    active_operation="creating",
                    operation_started_at=now,
                    eula_accepted_at=now,
                )
                db.add(server)
                await set_encrypted_secret(
                    db,
                    self._cipher,
                    rcon_secret_key(server_id),
                    rcon_password,
                )
                try:
                    await db.commit()
                    await db.refresh(server)
                    break
                except IntegrityError as exc:
                    await db.rollback()
                    if payload.host_port is None and attempt == 0:
                        continue
                    raise ServerConflictError("Host port is already allocated.") from exc

        try:
            await asyncio.to_thread(
                finalize_staging_to_server_dir,
                self._settings.data_dir,
                import_id=import_id,
                server_id=server_id,
                target_mode=payload.target_mode,
                mc_type=payload.mc_type,
                keep_config_overrides=payload.keep_config_overrides,
                rcon_password=rcon_password,
            )
        except Exception:
            async with self._session_factory() as db:
                row = await db.get(Server, server_id)
                if row is not None:
                    await db.delete(row)
                await delete_encrypted_secret(db, rcon_secret_key(server_id))
                await db.commit()
            try:
                servers_root = self._settings.data_dir.resolve() / "servers"
                if servers_root.is_dir():
                    safe_remove_tree(servers_root, server_id)
            except (OSError, PathSecurityError):
                pass
            raise

        self._track_task(self._provision_container(server_id, auto_start=payload.auto_start))
        return server

    async def _provision_container(self, server_id: str, *, auto_start: bool) -> None:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            rcon_password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )
            if not rcon_password:
                server.runtime_state = "error"
                server.last_error = "Missing encrypted RCON secret."
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                return

            try:
                spec = await self._build_create_spec(db, server, rcon_password)
            except ServerOperationError as exc:
                server.runtime_state = "error"
                server.last_error = str(exc)
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))
                return

        try:
            await self._provider.ensure_image(spec.image)
            container_id = await self._provider.create_server(spec)
            if auto_start:
                await self._provider.start_server(container_id)
            status = await self._provider.get_status(container_id)
        except Exception as exc:
            async with self._session_factory() as db:
                server = await db.get(Server, server_id)
                if server is not None:
                    server.runtime_state = "error"
                    server.last_error = str(exc)
                    server.active_operation = "none"
                    server.operation_started_at = None
                    await db.commit()
                    await self.broadcaster.publish(server_id, _server_status_event(server))
            return

        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is not None:
                server.container_id = container_id
                server.runtime_state = status.state
                server.runtime_health = status.health
                server.last_exit_code = status.exit_code
                server.last_error = None
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))

    async def update_server(self, server_id: str, payload: ServerUpdateRequest) -> Server:
        """Update server metadata or recreate/upgrade its container safely."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )

            recreate_needed = False
            upgrade_plan: UpgradePlan | None = None
            modpack_version_changed = False
            pending_updates: dict[str, Any] = {}

            if server.modpack_platform is not None:
                if payload.mc_type is not None and payload.mc_type != server.mc_type:
                    raise ServerConflictError("Cannot change server type on a modpack server.")
                if "modpack_version_id" in payload.model_fields_set:
                    new_ver_id = payload.modpack_version_id
                    if new_ver_id != server.modpack_version_id:
                        try:
                            ModpackSpec(
                                platform=cast(ModpackPlatform, server.modpack_platform),
                                project_id=server.modpack_project_id or "",
                                slug=server.modpack_slug,
                                version_id=new_ver_id,
                            )
                        except ValueError as exc:
                            raise ServerOperationError(str(exc)) from exc

                        detail = None
                        if self._modpack_hub is not None and server.modpack_project_id:
                            cf_key: str | None = None
                            if server.modpack_platform == "curseforge":
                                cf_key = await get_encrypted_secret(
                                    db,
                                    self._cipher,
                                    CURSEFORGE_API_KEY_SECRET,
                                )
                            try:
                                detail = await self._modpack_hub.get_detail(
                                    platform=cast(ModpackPlatform, server.modpack_platform),
                                    project_id=server.modpack_project_id,
                                    cf_api_key=cf_key,
                                )
                            except ModpackServiceError:
                                detail = None

                        validate_modpack_upgrade(
                            current_version_id=server.modpack_version_id,
                            target_version_id=new_ver_id,
                            detail=detail,
                        )
                        if not payload.confirm_upgrade:
                            raise ServerUpgradeValidationError(
                                "Modpack version upgrades require explicit confirmation."
                            )
                        modpack_version_changed = True
                        recreate_needed = True
                        pending_updates["modpack_version_id"] = new_ver_id
                        pending_updates["modpack_version_name"] = (
                            payload.modpack_version_name if new_ver_id is not None else None
                        )
                    elif (
                        "modpack_version_name" in payload.model_fields_set
                        and payload.modpack_version_name != server.modpack_version_name
                    ):
                        server.modpack_version_name = payload.modpack_version_name
            else:
                target_type = payload.mc_type or server.mc_type
                target_version = (
                    payload.mc_version.strip()
                    if payload.mc_version is not None
                    else server.mc_version
                )
                if target_version.upper() == "LATEST":
                    target_version = "LATEST"
                catalog_versions: list[str] | None = None
                if (
                    target_type != server.mc_type or target_version != server.mc_version
                ) and self._version_catalog is not None:
                    if target_type in ("VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"):
                        cat = await self._version_catalog.get_versions(
                            cast(ServerType, target_type)
                        )
                        catalog_versions = cat.versions or None

                upgrade_plan = validate_base_upgrade(
                    current_type=server.mc_type,
                    current_version=server.mc_version,
                    current_detected_version=server.detected_mc_version,
                    target_type=target_type,
                    target_version=target_version,
                    catalog_versions=catalog_versions,
                )
                if upgrade_plan.requires_backup:
                    if not payload.confirm_upgrade:
                        raise ServerUpgradeValidationError(
                            "Type or version upgrades require explicit confirmation."
                        )
                    recreate_needed = True
                    pending_updates["mc_type"] = target_type
                    pending_updates["mc_version"] = target_version
                    pending_updates["detected_mc_version"] = await self._resolve_initial_version(
                        target_type,
                        target_version,
                    )

            is_upgrade_flow = bool(
                (upgrade_plan is not None and upgrade_plan.requires_backup)
                or modpack_version_changed
            )

            if payload.skip_pre_upgrade_backup:
                if not is_upgrade_flow:
                    raise ServerUpgradeValidationError(
                        "Skipping the pre-upgrade backup is only valid during a "
                        "type or version upgrade."
                    )
                if not server.pre_upgrade_backup_failed:
                    raise ServerUpgradeValidationError(
                        "Skipping the pre-upgrade safety backup is only allowed after a previous "
                        "pre-upgrade backup failed."
                    )

            if payload.memory_mb is not None and payload.memory_mb != server.memory_mb:
                recreate_needed = True
                if is_upgrade_flow:
                    pending_updates["memory_mb"] = payload.memory_mb
                else:
                    server.memory_mb = payload.memory_mb

            if (
                "jvm_flags_preset" in payload.model_fields_set
                and payload.jvm_flags_preset is not None
            ):
                target_preset: JvmFlagsPreset = payload.jvm_flags_preset
            elif (
                "use_aikar_flags" in payload.model_fields_set
                and payload.use_aikar_flags is not None
            ):
                target_preset = "aikar" if payload.use_aikar_flags else "none"
            else:
                target_preset = cast(JvmFlagsPreset, server.jvm_flags_preset)

            target_image = payload.image if payload.image is not None else server.image
            try:
                validate_jvm_preset_for_image(target_preset, target_image)
            except ValueError as exc:
                raise ServerUpgradeValidationError(str(exc)) from exc

            target_use_aikar = target_preset == "aikar"
            if (
                target_preset != server.jvm_flags_preset
                or target_use_aikar != server.use_aikar_flags
            ):
                recreate_needed = True
                if is_upgrade_flow:
                    pending_updates["jvm_flags_preset"] = target_preset
                    pending_updates["use_aikar_flags"] = target_use_aikar
                else:
                    server.jvm_flags_preset = target_preset
                    server.use_aikar_flags = target_use_aikar
            if (
                payload.mc_log_retention_days is not None
                and payload.mc_log_retention_days != server.mc_log_retention_days
            ):
                server.mc_log_retention_days = payload.mc_log_retention_days
            if payload.image is not None and payload.image != server.image:
                if server.modpack_platform == "curseforge" and image_requires_cf_api_key(
                    payload.image
                ):
                    cf_key = await get_encrypted_secret(
                        db,
                        self._cipher,
                        CURSEFORGE_API_KEY_SECRET,
                    )
                    if not cf_key:
                        raise ServerOperationError(
                            "A CurseForge API key must be configured in Settings "
                            "to run Java 8 CurseForge modpacks."
                        )
                recreate_needed = True
                if is_upgrade_flow:
                    pending_updates["image"] = payload.image
                else:
                    server.image = payload.image
            if payload.host_port is not None and payload.host_port != server.host_port:
                allocated = await allocate_port(
                    db,
                    self._provider,
                    self._settings,
                    payload.host_port,
                    exclude_server_id=server_id,
                )
                recreate_needed = True
                if is_upgrade_flow:
                    pending_updates["host_port"] = allocated
                else:
                    server.host_port = allocated

            if payload.name is not None:
                server.name = payload.name

            if not recreate_needed:
                await db.commit()
                await db.refresh(server)
                return server

            was_running = server.runtime_state in ("running", "starting")
            old_container_id = server.container_id
            server.active_operation = "recreating"
            server.operation_started_at = datetime.now(UTC)
            server.last_error = None
            await db.commit()
            await db.refresh(server)
            await self.broadcaster.publish(server_id, _server_status_event(server))

        if is_upgrade_flow:
            backup_note = self._build_upgrade_backup_note(server, pending_updates)
            self._track_task(
                self._upgrade_and_recreate_container(
                    server_id,
                    old_container_id=old_container_id,
                    was_running=was_running,
                    pending_updates=pending_updates,
                    target_world_layout=(
                        upgrade_plan.target_world_layout if upgrade_plan is not None else None
                    ),
                    backup_note=backup_note,
                    skip_pre_upgrade_backup=bool(payload.skip_pre_upgrade_backup),
                )
            )
            return server

        self._track_task(
            self._recreate_container(
                server_id,
                old_container_id=old_container_id,
                was_running=was_running,
            )
        )
        return server

    @staticmethod
    def _build_upgrade_backup_note(server: Server, pending_updates: dict[str, Any]) -> str:
        if server.modpack_platform is not None:
            new_ver = pending_updates.get("modpack_version_name") or pending_updates.get(
                "modpack_version_id"
            )
            return f"Safety backup before modpack upgrade to {new_ver or 'Latest'}"[:200]
        new_type = pending_updates.get("mc_type", server.mc_type)
        new_ver = pending_updates.get("mc_version", server.mc_version)
        return f"Safety backup before upgrade to {new_type} {new_ver}"[:200]

    async def reorder_servers(self, server_ids: list[str]) -> list[str]:
        """Persist a complete custom ordering of all existing servers."""
        async with self._session_factory() as db:
            rows = list((await db.execute(select(Server))).scalars().all())
            servers_by_id = {row.id: row for row in rows}
            if len(server_ids) != len(servers_by_id) or set(server_ids) != set(servers_by_id):
                raise ServerConflictError("Server order list must match all existing servers.")
            for idx, sid in enumerate(server_ids):
                servers_by_id[sid].sort_order = idx
            await db.commit()
        return list(server_ids)

    async def _recreate_container(
        self,
        server_id: str,
        *,
        old_container_id: str | None,
        was_running: bool,
    ) -> None:
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            rcon_password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )
            if not rcon_password:
                server.runtime_state = "error"
                server.last_error = "Missing encrypted RCON secret."
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                return

            try:
                spec = await self._build_create_spec(db, server, rcon_password)
            except ServerOperationError as exc:
                server.runtime_state = "error"
                server.last_error = str(exc)
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))
                return

        try:
            if old_container_id:
                try:
                    status = await self._provider.get_status(old_container_id)
                    if status.state in ("running", "starting"):
                        await self._provider.stop_server(
                            old_container_id,
                            timeout_seconds=self._settings.stop_timeout_seconds,
                        )
                    await self._provider.remove_server(old_container_id, force=True)
                except ContainerNotFoundError:
                    pass

            await self._provider.ensure_image(spec.image)
            new_container_id = await self._provider.create_server(spec)
            if was_running:
                await self._provider.start_server(new_container_id)
            status = await self._provider.get_status(new_container_id)
        except Exception as exc:
            async with self._session_factory() as db:
                server = await db.get(Server, server_id)
                if server is not None:
                    server.runtime_state = "error"
                    server.last_error = str(exc)
                    server.active_operation = "none"
                    server.operation_started_at = None
                    await db.commit()
                    await self.broadcaster.publish(server_id, _server_status_event(server))
            return

        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is not None:
                server.container_id = new_container_id
                server.runtime_state = status.state
                server.runtime_health = status.health
                server.last_exit_code = status.exit_code
                server.last_error = None
                server.active_operation = "none"
                server.operation_started_at = None
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))

    async def _upgrade_and_recreate_container(
        self,
        server_id: str,
        *,
        old_container_id: str | None,
        was_running: bool,
        pending_updates: dict[str, Any],
        target_world_layout: WorldLayoutTarget | None,
        backup_note: str,
        skip_pre_upgrade_backup: bool = False,
    ) -> None:
        try:
            if old_container_id:
                try:
                    status = await self._provider.get_status(old_container_id)
                    if status.state in ("running", "starting"):
                        await self._provider.stop_server(
                            old_container_id,
                            timeout_seconds=self._settings.stop_timeout_seconds,
                        )
                        async with self._session_factory() as db:
                            srv = await db.get(Server, server_id)
                            if srv is not None:
                                srv.runtime_state = "stopped"
                                await db.commit()
                                await self.broadcaster.publish(server_id, _server_status_event(srv))
                except ContainerNotFoundError:
                    pass

            servers_root = resolve_within_root(self._settings.data_dir, "servers")
            server_dir = resolve_within_root(servers_root, server_id, allow_symlinks=False)
            if (
                not skip_pre_upgrade_backup
                and self._pre_upgrade_backup_fn is not None
                and server_dir.is_dir()
                and any(server_dir.iterdir())
            ):
                try:
                    await self._pre_upgrade_backup_fn(server_id, backup_note)
                except Exception as exc:
                    async with self._session_factory() as db:
                        server = await db.get(Server, server_id)
                        if server is not None:
                            server.pre_upgrade_backup_failed = True
                            server.last_error = f"Pre-upgrade safety backup failed: {exc}"
                            server.active_operation = "none"
                            server.operation_started_at = None
                            await db.commit()
                            await self.broadcaster.publish(server_id, _server_status_event(server))
                    return

            if target_world_layout is not None and server_dir.is_dir():
                world_name = await asyncio.to_thread(read_world_name_from_properties, server_dir)
                await asyncio.to_thread(
                    convert_world_layout,
                    server_dir,
                    world_name,
                    target_layout=target_world_layout,
                )
                self._notify_disk_mutated(server_id)

            async with self._session_factory() as db:
                server = await db.get(Server, server_id)
                if server is None:
                    return
                for field_name, field_value in pending_updates.items():
                    setattr(server, field_name, field_value)
                await db.commit()
                await db.refresh(server)

                rcon_password = await get_encrypted_secret(
                    db,
                    self._cipher,
                    rcon_secret_key(server_id),
                )
                if not rcon_password:
                    raise ServerOperationError("Missing encrypted RCON secret.")
                spec = await self._build_create_spec(db, server, rcon_password)

            if old_container_id:
                try:
                    await self._provider.remove_server(old_container_id, force=True)
                except ContainerNotFoundError:
                    pass

            await self._provider.ensure_image(spec.image)
            new_container_id = await self._provider.create_server(spec)
            if was_running:
                await self._provider.start_server(new_container_id)
            status = await self._provider.get_status(new_container_id)
        except Exception as exc:
            async with self._session_factory() as db:
                server = await db.get(Server, server_id)
                if server is not None:
                    server.last_error = str(exc)
                    server.active_operation = "none"
                    server.operation_started_at = None
                    await db.commit()
                    await self.broadcaster.publish(server_id, _server_status_event(server))
            return

        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is not None:
                server.container_id = new_container_id
                server.last_error = None
                server.pre_upgrade_backup_failed = False
                server.active_operation = "none"
                server.operation_started_at = None
                _apply_container_status(server, status)
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))

    async def recreate_container_for_restore(self, server_id: str, start_after: bool) -> None:
        """Recreate container during a metadata-reverting backup restore (lock held by caller)."""
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None:
                return
            old_container_id = server.container_id
            rcon_password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )
            if not rcon_password:
                raise ServerOperationError("Missing encrypted RCON secret.")
            spec = await self._build_create_spec(db, server, rcon_password)

        if old_container_id:
            try:
                status = await self._provider.get_status(old_container_id)
                if status.state in ("running", "starting"):
                    await self._provider.stop_server(
                        old_container_id,
                        timeout_seconds=self._settings.stop_timeout_seconds,
                    )
                await self._provider.remove_server(old_container_id, force=True)
            except ContainerNotFoundError:
                pass

        await self._provider.ensure_image(spec.image)
        new_container_id = await self._provider.create_server(spec)
        if start_after:
            await self._provider.start_server(new_container_id)
        status = await self._provider.get_status(new_container_id)

        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is not None:
                server.container_id = new_container_id
                server.runtime_state = status.state
                server.runtime_health = status.health
                server.last_exit_code = status.exit_code
                await db.commit()

    async def start_server(self, server_id: str) -> Server:
        """Start a server container (creating it first if not yet created)."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )
            container_id = server.container_id
            if container_id is None:
                rcon_password = await get_encrypted_secret(
                    db,
                    self._cipher,
                    rcon_secret_key(server_id),
                )
                if not rcon_password:
                    raise ServerOperationError("Missing encrypted RCON secret.")
                spec = await self._build_create_spec(db, server, rcon_password)
                await self._provider.ensure_image(spec.image)
                container_id = await self._provider.create_server(spec)
                server.container_id = container_id

            server.runtime_state = "starting"
            server.last_error = None
            await db.commit()

        try:
            await self._provider.start_server(container_id)
            status = await self._provider.get_status(container_id)
        except ProviderError as exc:
            async with self._session_factory() as db:
                server = await self._require_server(db, server_id)
                server.runtime_state = "error"
                server.last_error = str(exc)
                await db.commit()
                await self.broadcaster.publish(server_id, _server_status_event(server))
            raise ServerOperationError(str(exc)) from exc

        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            server.container_id = container_id
            _apply_container_status(server, status)
            await db.commit()
            await db.refresh(server)
            await self.broadcaster.publish(server_id, _server_status_event(server))
            if self._webhook_service is not None:
                self._webhook_service.notify_server_started(server)
            return server

    async def stop_server(self, server_id: str) -> Server:
        """Gracefully stop a running server container."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )
            if not server.container_id:
                raise ServerConflictError("Server container has not been created yet.")
            container_id = server.container_id
            server.runtime_state = "stopping"
            server.last_error = None
            await db.commit()

        try:
            await self._provider.stop_server(
                container_id,
                timeout_seconds=self._settings.stop_timeout_seconds,
            )
            status = await self._provider.get_status(container_id)
        except ProviderError as exc:
            raise ServerOperationError(str(exc)) from exc

        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            server.runtime_state = status.state
            server.runtime_health = status.health
            server.last_exit_code = status.exit_code
            await db.commit()
            await db.refresh(server)
            self._notify_disk_mutated(server_id)
            await self.broadcaster.publish(server_id, _server_status_event(server))
            if self._webhook_service is not None:
                self._webhook_service.notify_server_stopped(server)
            return server

    async def restart_server(self, server_id: str) -> Server:
        """Gracefully restart a server container."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )
            if not server.container_id:
                raise ServerConflictError("Server container has not been created yet.")
            container_id = server.container_id
            server.runtime_state = "stopping"
            server.last_error = None
            await db.commit()

        try:
            await self._provider.restart_server(
                container_id,
                timeout_seconds=self._settings.stop_timeout_seconds,
            )
            status = await self._provider.get_status(container_id)
        except ProviderError as exc:
            raise ServerOperationError(str(exc)) from exc

        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            server.runtime_state = status.state
            server.runtime_health = status.health
            server.last_exit_code = status.exit_code
            await db.commit()
            await db.refresh(server)
            await self.broadcaster.publish(server_id, _server_status_event(server))
            if self._webhook_service is not None:
                self._webhook_service.notify_server_restarted(server)
            return server

    async def delete_server(self, server_id: str, *, delete_data: bool = False) -> None:
        """Remove a server's container, DB record, RCON secret, and optionally its disk data."""
        async with self._session_factory() as db:
            server = await self._acquire_operation(db, server_id, "deleting")
            container_id = server.container_id

        if container_id:
            try:
                status = await self._provider.get_status(container_id)
                if status.state in ("running", "starting"):
                    await self._provider.stop_server(
                        container_id,
                        timeout_seconds=self._settings.stop_timeout_seconds,
                    )
                await self._provider.remove_server(container_id, force=True)
            except ContainerNotFoundError:
                pass
            except ProviderError as exc:
                logger.warning(
                    "Container cleanup during delete failed for '%s': %s",
                    server_id,
                    exc,
                )

        if self._on_server_deleted is not None:
            await self._on_server_deleted(server_id)

        deleted_webhook_ids: list[str] = []
        async with self._session_factory() as db:
            await delete_encrypted_secret(db, rcon_secret_key(server_id))
            deleted_webhook_ids = await delete_server_webhook_secrets(db, server_id)
            existing = await db.get(Server, server_id)
            if existing is not None:
                await db.delete(existing)
            await db.commit()
        if self._webhook_service is not None and deleted_webhook_ids:
            self._webhook_service.clear_cooldowns_for_webhooks(deleted_webhook_ids)

        await asyncio.to_thread(delete_server_crash_dir, self._settings.data_dir, server_id)

        if delete_data:
            servers_root = self._settings.data_dir / "servers"
            try:
                await asyncio.to_thread(safe_remove_tree, servers_root, server_id)
            except PathSecurityError as exc:
                raise ServerOperationError(f"Refused unsafe data deletion: {exc}") from exc

        await self.broadcaster.publish(server_id, {"type": "deleted", "server_id": server_id})

    async def update_detected_mc_version(self, server_id: str, version: str) -> None:
        """Persist a newly detected Minecraft version and broadcast updated status."""
        async with self._session_factory() as db:
            server = await db.get(Server, server_id)
            if server is None or server.detected_mc_version == version:
                return
            server.detected_mc_version = version
            await db.commit()
            await db.refresh(server)
            payload = _server_status_event(server)
        await self.broadcaster.publish(server_id, payload)

    async def execute_rcon_command(self, server_id: str, command: str) -> tuple[str, datetime]:
        """Decrypt the server RCON secret in memory and send a single RCON command."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )
            if server.runtime_state not in ("running", "starting") or not server.container_id:
                raise ServerConflictError(
                    "Server must be running or starting to accept RCON commands."
                )
            container_id = server.container_id
            password = await get_encrypted_secret(db, self._cipher, rcon_secret_key(server_id))
            if not password:
                raise ServerOperationError("Missing encrypted RCON secret.")

        try:
            endpoint = await self._provider.get_rcon_endpoint(container_id)
            output = await self._rcon_sender(endpoint.host, endpoint.port, password, command)
        except (ProviderError, RconError) as exc:
            raise ServerOperationError(str(exc)) from exc

        return output, datetime.now(UTC)

    async def get_allocated_memory_totals(self) -> tuple[int, int]:
        """Return (running_allocated_mb, total_allocated_mb) across all managed servers."""
        async with self._session_factory() as db:
            rows = (await db.execute(select(Server.runtime_state, Server.memory_mb))).all()
        running_mb = 0
        total_mb = 0
        for state, mem_mb in rows:
            val = int(mem_mb or 0)
            total_mb += val
            if state in ("running", "starting"):
                running_mb += val
        return running_mb, total_mb

    async def get_server_stats(self, server_id: str) -> ServerStatsResponse:
        """Return live CPU/memory stats for a running server, or available=False if stopped."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            runtime_state = server.runtime_state
            container_id = server.container_id
            configured_memory_mb = server.memory_mb

        if runtime_state not in ("running", "starting") or not container_id:
            return ServerStatsResponse(
                available=False,
                runtime_state=runtime_state,
                configured_memory_mb=configured_memory_mb,
            )

        try:
            stats = await self._stats_cache.get_stats(server_id, container_id, self._provider)
        except (ContainerNotFoundError, ProviderError):
            return ServerStatsResponse(
                available=False,
                runtime_state=runtime_state,
                configured_memory_mb=configured_memory_mb,
            )

        return ServerStatsResponse(
            available=True,
            runtime_state=runtime_state,
            cpu_percent=stats.cpu_percent,
            memory_usage_bytes=stats.memory_usage_bytes,
            memory_limit_bytes=stats.memory_limit_bytes,
            memory_percent=stats.memory_percent,
            configured_memory_mb=configured_memory_mb,
            online_cpus=stats.online_cpus,
            recorded_at=stats.recorded_at,
        )

    async def get_server_config(self, server_id: str) -> ServerConfigResponse:
        """Return sanitized server.properties for a server without secret keys."""
        async with self._session_factory() as db:
            await self._require_server(db, server_id)

        data = await asyncio.to_thread(
            read_server_properties,
            self._settings.data_dir,
            server_id,
        )
        return ServerConfigResponse(
            exists=data.exists,
            properties=data.properties,
            locked_keys=sorted(LOCKED_MANAGED_KEYS),
            locked_values=data.locked_values,
            hidden_keys=sorted(HIDDEN_MANAGED_KEYS),
            restart_required=False,
        )

    async def update_server_config(
        self,
        server_id: str,
        payload: ServerConfigUpdateRequest,
    ) -> ServerConfigResponse:
        """Validate and atomically update server.properties while protecting managed keys."""
        async with self._session_factory() as db:
            server = await self._require_server(db, server_id)
            if server.active_operation != "none":
                raise ServerConflictError(
                    f"Server '{server_id}' is busy with operation '{server.active_operation}'."
                )
            rcon_password = await get_encrypted_secret(
                db,
                self._cipher,
                rcon_secret_key(server_id),
            )
            if not rcon_password:
                raise ServerOperationError("Missing encrypted RCON secret.")
            restart_required = server.runtime_state in ("running", "starting")

        data = await asyncio.to_thread(
            write_server_properties,
            self._settings.data_dir,
            server_id,
            payload.properties,
            rcon_password=rcon_password,
            remove_keys=set(payload.remove_keys),
        )
        return ServerConfigResponse(
            exists=data.exists,
            properties=data.properties,
            locked_keys=sorted(LOCKED_MANAGED_KEYS),
            locked_values=data.locked_values,
            hidden_keys=sorted(HIDDEN_MANAGED_KEYS),
            restart_required=restart_required,
        )
