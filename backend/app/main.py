"""FastAPI application factory and lifespan management."""

from __future__ import annotations

import asyncio
import contextlib
import logging
from collections.abc import AsyncIterator, Awaitable, Callable
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any

from fastapi import FastAPI, Request, Response, status
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse

from app import __version__
from app.api.audit import router as audit_router
from app.api.auth import router as auth_router
from app.api.backups import router as backups_router
from app.api.datapacks import router as datapacks_router
from app.api.files import router as files_router
from app.api.health import router as health_router
from app.api.imports import router as imports_router
from app.api.modpacks import router as modpacks_router
from app.api.mods import router as mods_router
from app.api.players import router as players_router
from app.api.schedules import router as schedules_router
from app.api.servers import router as servers_router
from app.api.settings import router as settings_router
from app.api.setup import router as setup_router
from app.api.system_logs import router as system_logs_router
from app.api.updates import router as updates_router
from app.api.webhooks import server_webhooks_router, system_webhooks_router
from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.errors import AppHTTPException, ErrorCode, sanitize_validation_errors
from app.providers.base import ProviderError, ServerProvider
from app.providers.docker_itzg import DockerItzgProvider
from app.security.crypto import SecretCipher, load_master_key
from app.security.paths import PathSecurityError, ensure_data_directories, resolve_within_root
from app.security.rate_limit import AuthRateLimiter
from app.services.audit import AuditService
from app.services.backups import BackupManager
from app.services.datapacks_catalog import DatapacksCatalogService
from app.services.datapacks_manager import DatapacksManager
from app.services.modpacks import ModpackHubService
from app.services.mods_catalog import ModsCatalogService
from app.services.mods_manager import ModsManager
from app.services.mojang import MojangProfileService
from app.services.players import PlayerManager
from app.services.rcon import send_rcon_command
from app.services.reconciler import reconcile_servers, run_event_watcher
from app.services.resources import HostResourceMonitor
from app.services.schedules import ScheduleManager
from app.services.server_logs import prune_all_servers_mc_logs
from app.services.server_manager import RconSender, ServerManager
from app.services.server_metrics import ServerOverviewMetricsService
from app.services.setup import SetupManager
from app.services.system_logs import SystemLogManager, get_system_log_retention_config
from app.services.updates import UpdateCheckService
from app.services.versions import VersionCatalogService
from app.services.webhooks import WebhookService


def create_app(
    settings: Settings | None = None,
    provider: ServerProvider | None = None,
    rate_limiter: AuthRateLimiter | None = None,
    rcon_sender: RconSender = send_rcon_command,
    version_catalog: VersionCatalogService | None = None,
    modpack_hub: ModpackHubService | None = None,
    mods_catalog: ModsCatalogService | None = None,
    datapacks_catalog: DatapacksCatalogService | None = None,
    host_resources: HostResourceMonitor | None = None,
    mojang_service: MojangProfileService | None = None,
    update_service: UpdateCheckService | None = None,
    webhook_service: WebhookService | None = None,
) -> FastAPI:
    """Create and configure the FastAPI application instance."""
    resolved_settings = settings or Settings()

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        ensure_data_directories(resolved_settings.data_dir)
        system_logs = SystemLogManager(
            resolved_settings.data_dir,
            max_mb=resolved_settings.system_log_max_mb,
            backup_count=resolved_settings.system_log_backup_count,
        )
        system_logs.install()
        master_key = load_master_key(resolved_settings)
        cipher = SecretCipher(master_key)

        await asyncio.to_thread(run_migrations, resolved_settings.sync_database_url)

        engine = create_db_engine(resolved_settings.database_url)
        session_factory = create_session_factory(engine)

        setup_manager = SetupManager()
        await setup_manager.initialize(session_factory)

        active_limiter = rate_limiter or AuthRateLimiter()
        audit_service = AuditService(
            session_factory=session_factory,
            settings=resolved_settings,
        )
        await audit_service.prune_old_entries()

        active_provider: ServerProvider
        owns_provider = provider is None
        running_image_tag: str | None = None
        if provider is None:
            docker_provider = DockerItzgProvider(
                proxy_url=resolved_settings.docker_proxy_url,
                data_dir=resolved_settings.data_dir,
                host_data_dir=resolved_settings.host_data_dir,
                uid=resolved_settings.uid,
                gid=resolved_settings.gid,
                mc_network=resolved_settings.mc_network,
                mc_bind_address=resolved_settings.mc_bind_address,
                rcon_address_mode=resolved_settings.rcon_address_mode,
            )
            if resolved_settings.host_data_dir is None:
                try:
                    await docker_provider.resolve_data_mount()
                except ProviderError as exc:
                    logging.getLogger("voxelpod.startup").warning(
                        "Deferring Docker data mount auto-detection: %s", exc
                    )
            try:
                running_image_tag = await docker_provider.detect_self_image_tag()
            except Exception:
                running_image_tag = None
            active_provider = docker_provider
        else:
            active_provider = provider

        owns_catalog = version_catalog is None
        active_catalog = version_catalog or VersionCatalogService()

        owns_modpack_hub = modpack_hub is None
        active_modpack_hub = modpack_hub or ModpackHubService(version_catalog=active_catalog)
        owns_mods_catalog = mods_catalog is None
        active_mods_catalog = mods_catalog or ModsCatalogService()
        owns_datapacks_catalog = datapacks_catalog is None
        active_datapacks_catalog = datapacks_catalog or DatapacksCatalogService()
        owns_mojang = mojang_service is None
        active_mojang = mojang_service or MojangProfileService()
        owns_update_service = update_service is None
        active_update_service = update_service or UpdateCheckService(
            current_version=__version__,
            enabled=resolved_settings.update_check_enabled,
            running_image_tag=running_image_tag,
        )
        active_host_resources = host_resources or HostResourceMonitor(
            disk_path=resolved_settings.data_dir,
        )
        owns_webhook_service = webhook_service is None
        active_webhook_service = webhook_service or WebhookService(
            session_factory=session_factory,
            cipher=cipher,
            settings=resolved_settings,
        )

        server_manager = ServerManager(
            session_factory=session_factory,
            provider=active_provider,
            cipher=cipher,
            settings=resolved_settings,
            rcon_sender=rcon_sender,
            version_catalog=active_catalog,
            modpack_hub=active_modpack_hub,
            webhook_service=active_webhook_service,
        )
        backup_manager = BackupManager(
            session_factory=session_factory,
            provider=active_provider,
            cipher=cipher,
            settings=resolved_settings,
            broadcaster=server_manager.broadcaster,
            rcon_sender=rcon_sender,
            webhook_service=active_webhook_service,
        )
        server_metrics = ServerOverviewMetricsService(
            session_factory=session_factory,
            provider=active_provider,
            cipher=cipher,
            settings=resolved_settings,
            stats_cache=server_manager.stats_cache,
            rcon_sender=rcon_sender,
        )
        schedule_manager = ScheduleManager(
            session_factory=session_factory,
            server_manager=server_manager,
            backup_manager=backup_manager,
            settings=resolved_settings,
            audit_service=audit_service,
            on_server_logs_pruned=server_metrics.invalidate_disk_size,
            system_logs=system_logs,
            webhook_service=active_webhook_service,
            host_resources=active_host_resources,
            update_service=active_update_service,
        )
        backup_manager.set_on_config_deleted(schedule_manager.remove_schedule_jobs)
        backup_manager.set_on_restore_completed(server_metrics.invalidate_disk_size)
        backup_manager.set_recreate_server_fn(server_manager.recreate_container_for_restore)
        server_manager.set_pre_upgrade_backup_fn(
            lambda sid, note: backup_manager.create_pre_upgrade_backup_for_locked_server(
                sid, note=note
            )
        )
        server_manager.set_on_disk_mutated(server_metrics.invalidate_disk_size)

        async def _on_server_deleted(deleted_id: str) -> None:
            await schedule_manager.remove_server_jobs(deleted_id)
            server_metrics.remove_server(deleted_id)

        server_manager.set_on_server_deleted(_on_server_deleted)
        player_manager = PlayerManager(
            session_factory=session_factory,
            server_manager=server_manager,
            mojang_service=active_mojang,
            cipher=cipher,
            settings=resolved_settings,
        )
        mods_manager = ModsManager(
            session_factory=session_factory,
            catalog=active_mods_catalog,
            settings=resolved_settings,
            on_state_change=server_manager.broadcaster.publish,
            on_disk_mutated=server_metrics.invalidate_disk_size,
        )
        datapacks_manager = DatapacksManager(
            session_factory=session_factory,
            catalog=active_datapacks_catalog,
            settings=resolved_settings,
            on_state_change=server_manager.broadcaster.publish,
            on_disk_mutated=server_metrics.invalidate_disk_size,
        )

        application.state.settings = resolved_settings
        application.state.db_engine = engine
        application.state.session_factory = session_factory
        application.state.provider = active_provider
        application.state.cipher = cipher
        application.state.setup_manager = setup_manager
        application.state.rate_limiter = active_limiter
        application.state.audit_service = audit_service
        application.state.server_manager = server_manager
        application.state.server_metrics = server_metrics
        application.state.backup_manager = backup_manager
        application.state.schedule_manager = schedule_manager
        application.state.version_catalog = active_catalog
        application.state.modpack_hub = active_modpack_hub
        application.state.mods_catalog = active_mods_catalog
        application.state.mods_manager = mods_manager
        application.state.datapacks_catalog = active_datapacks_catalog
        application.state.datapacks_manager = datapacks_manager
        application.state.mojang_service = active_mojang
        application.state.update_service = active_update_service
        application.state.player_manager = player_manager
        application.state.host_resources = active_host_resources
        application.state.system_logs = system_logs
        application.state.webhook_service = active_webhook_service
        application.state.file_zip_semaphore = asyncio.Semaphore(
            resolved_settings.file_zip_max_concurrency
        )

        await reconcile_servers(
            session_factory,
            active_provider,
            cipher,
            resolved_settings,
            rcon_sender=rcon_sender,
            on_state_change=server_manager.broadcaster.publish,
            webhook_service=active_webhook_service,
            audit_service=audit_service,
        )
        try:
            await prune_all_servers_mc_logs(
                session_factory,
                resolved_settings.data_dir,
                on_server_pruned=server_metrics.invalidate_disk_size,
            )
            sys_retention_days, _ = await get_system_log_retention_config(
                session_factory,
                resolved_settings.system_log_retention_days,
            )
            await asyncio.to_thread(system_logs.prune_old_logs, sys_retention_days)
        except Exception as exc:
            logging.getLogger("voxelpod.startup").warning(
                "Initial server log pruning skipped: %s", exc
            )
        await schedule_manager.start()

        event_watcher_task: asyncio.Task[None] | None = None
        if resolved_settings.enable_docker_events:
            event_watcher_task = asyncio.create_task(
                run_event_watcher(
                    session_factory,
                    active_provider,
                    cipher,
                    resolved_settings,
                    on_state_change=server_manager.broadcaster.publish,
                    webhook_service=active_webhook_service,
                    audit_service=audit_service,
                )
            )

        try:
            yield
        finally:
            if event_watcher_task is not None:
                event_watcher_task.cancel()
                with contextlib.suppress(asyncio.CancelledError):
                    await event_watcher_task
            await schedule_manager.shutdown()
            await backup_manager.shutdown()
            await server_manager.shutdown()
            await active_webhook_service.shutdown()
            if owns_webhook_service:
                await active_webhook_service.aclose()
            if owns_update_service:
                await active_update_service.aclose()
            if owns_mojang:
                await active_mojang.aclose()
            if owns_modpack_hub:
                await active_modpack_hub.aclose()
            if owns_mods_catalog:
                await active_mods_catalog.aclose()
            if owns_datapacks_catalog:
                await active_datapacks_catalog.aclose()
            if owns_catalog:
                await active_catalog.aclose()
            if owns_provider:
                await active_provider.aclose()
            await engine.dispose()
            system_logs.uninstall()

    app = FastAPI(
        title="VoxelPod",
        version=__version__,
        lifespan=lifespan,
    )

    @app.exception_handler(AppHTTPException)
    async def app_http_exception_handler(
        _request: Request,
        exc: AppHTTPException,
    ) -> JSONResponse:
        content: dict[str, Any] = {
            "detail": exc.detail,
            "error_code": str(exc.error_code),
        }
        if exc.error_params:
            content["error_params"] = exc.error_params
        return JSONResponse(
            status_code=exc.status_code,
            content=content,
            headers=exc.headers,
        )

    @app.exception_handler(RequestValidationError)
    async def request_validation_exception_handler(
        _request: Request,
        exc: RequestValidationError,
    ) -> JSONResponse:
        return JSONResponse(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            content={
                "detail": sanitize_validation_errors(exc.errors()),
                "error_code": str(ErrorCode.VALIDATION_FAILED),
            },
        )

    @app.middleware("http")
    async def add_security_headers(
        request: Request,
        call_next: Callable[[Request], Awaitable[Response]],
    ) -> Response:
        response = await call_next(request)
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "same-origin")
        if (
            request.url.path.startswith("/api/auth/")
            or request.url.path.startswith("/api/setup")
            or request.url.path.startswith("/api/settings/")
            or request.url.path.startswith("/api/system/")
            or request.url.path.startswith("/api/audit")
            or request.url.path.startswith("/api/servers/import")
            or request.url.path == "/api/servers/metrics"
            or (
                request.url.path.startswith("/api/servers/")
                and (
                    request.url.path.endswith("/config")
                    or request.url.path.endswith("/players")
                    or "/players/" in request.url.path
                    or request.url.path.endswith("/files")
                    or "/files/" in request.url.path
                    or request.url.path.endswith("/datapacks")
                    or "/datapacks/" in request.url.path
                    or request.url.path.endswith("/webhooks")
                    or "/webhooks/" in request.url.path
                )
            )
        ):
            response.headers["Cache-Control"] = "no-store"
        return response

    app.include_router(health_router)
    app.include_router(setup_router)
    app.include_router(auth_router)
    app.include_router(imports_router)
    app.include_router(servers_router)
    app.include_router(players_router)
    app.include_router(files_router)
    app.include_router(mods_router)
    app.include_router(datapacks_router)
    app.include_router(backups_router)
    app.include_router(schedules_router)
    app.include_router(server_webhooks_router)
    app.include_router(system_webhooks_router)
    app.include_router(modpacks_router)
    app.include_router(settings_router)
    app.include_router(system_logs_router)
    app.include_router(updates_router)
    app.include_router(audit_router)

    static_dir = resolved_settings.static_dir
    if static_dir is not None and static_dir.is_dir():
        _mount_spa(app, static_dir.resolve())

    return app


def _mount_spa(app: FastAPI, static_root: Path) -> None:
    """Serve built frontend static assets with path-traversal protection."""
    index_file = static_root / "index.html"

    @app.get("/{full_path:path}", include_in_schema=False)
    async def serve_spa(full_path: str) -> FileResponse:
        if full_path.startswith("api/") or full_path == "api":
            raise AppHTTPException(
                404,
                detail="Not found",
                error_code=ErrorCode.COMMON_NOT_FOUND,
            )

        if full_path:
            try:
                candidate = resolve_within_root(static_root, full_path, allow_symlinks=False)
            except PathSecurityError as exc:
                raise AppHTTPException(
                    404,
                    detail="Not found",
                    error_code=ErrorCode.COMMON_NOT_FOUND,
                ) from exc
            if candidate.is_file():
                return FileResponse(candidate)

        if index_file.is_file():
            return FileResponse(index_file)
        raise AppHTTPException(
            404,
            detail="Frontend not built",
            error_code=ErrorCode.COMMON_FRONTEND_NOT_BUILT,
        )


app = create_app()
