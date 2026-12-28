"""Server CRUD, lifecycle, RCON command, and WebSocket live-console endpoints."""

from __future__ import annotations

import asyncio
import contextlib
import json
import math
import os
import platform
from pathlib import Path
from typing import Annotated, Any

from fastapi import (
    APIRouter,
    Depends,
    Query,
    Request,
    Response,
    WebSocket,
    WebSocketDisconnect,
    status,
)
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.models.server import Server
from app.providers.base import SUPPORTED_MC_TYPES, ProviderError, ServerProvider
from app.schemas.server import (
    CommandRequest,
    CommandResponse,
    HostResourcesResponse,
    ServerConfigResponse,
    ServerConfigUpdateRequest,
    ServerCreateRequest,
    ServerListResponse,
    ServerMetaResponse,
    ServerOrderUpdateRequest,
    ServerOut,
    ServerOverviewMetricsResponse,
    ServerStatsResponse,
    ServerType,
    ServerUpdateRequest,
    SortField,
    SortOrder,
    VersionCatalogResponse,
)
from app.security.dependencies import (
    AuthContext,
    authenticate_websocket,
    require_auth,
    require_csrf,
)
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService, sanitize_rcon_command
from app.services.auth import validate_and_touch_session
from app.services.ports import PortConflictError, find_next_available_port, get_occupied_ports
from app.services.resources import HostResourceMonitor, compute_host_memory_summary
from app.services.server_manager import (
    ServerConflictError,
    ServerManager,
    ServerNotFoundError,
    ServerOperationError,
)
from app.services.server_metrics import ServerOverviewMetricsService
from app.services.server_properties import (
    ConfigValidationError,
    ManagedPropertyError,
    read_server_motd,
)
from app.services.server_upgrades import ServerUpgradeValidationError
from app.services.versions import VersionCatalogService, extract_mc_version_from_log

router = APIRouter(prefix="/api/servers", tags=["servers"])


def _get_manager(request: Request) -> ServerManager:
    return request.app.state.server_manager  # type: ignore[no-any-return]


def _get_audit(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


def _serialize_server_detail(server: Server, data_dir: Path) -> ServerOut:
    """Serialize a single server including its safely read MOTD."""
    out = ServerOut.model_validate(server)
    return out.model_copy(update={"motd": read_server_motd(data_dir, server.id)})


def _validate_id_or_404(server_id: str) -> str:
    try:
        return validate_server_id(server_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Server not found.",
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


@router.get("/meta", response_model=ServerMetaResponse)
async def get_server_meta(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerMetaResponse:
    """Return port allocation defaults and supported server types for the UI."""
    settings: Settings = request.app.state.settings
    provider: ServerProvider = request.app.state.provider
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    manager = _get_manager(request)
    host_resources: HostResourceMonitor = request.app.state.host_resources

    async with session_factory() as db:
        occupied = await get_occupied_ports(db, provider)

    running_mb, total_mb = await manager.get_allocated_memory_totals()
    host_total_mb = host_resources.get_host_memory_mb()
    host_memory = compute_host_memory_summary(
        host_total_memory_mb=host_total_mb,
        allocated_running_memory_mb=running_mb,
        allocated_total_memory_mb=total_mb,
        warning_threshold_percent=settings.ram_warning_threshold_percent,
        confirm_threshold_percent=settings.ram_confirm_threshold_percent,
    )

    start, end = settings.port_range_bounds
    next_port = find_next_available_port(occupied, start, end)
    return ServerMetaResponse(
        port_range=settings.port_range,
        next_available_port=next_port,
        supported_types=list(SUPPORTED_MC_TYPES),
        default_image=settings.default_mc_image,
        mc_bind_address=settings.mc_bind_address,
        host_memory=host_memory,
        host_cpu_cores=os.cpu_count() or 1,
        host_arch=platform.machine() or "unknown",
        disk_free_bytes=host_resources.get_disk_free_bytes(),
    )


@router.get("/resources", response_model=HostResourcesResponse)
async def get_host_resources(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> HostResourcesResponse:
    """Return live host-wide CPU/RAM utilization and Minecraft memory allocation."""
    settings: Settings = request.app.state.settings
    manager = _get_manager(request)
    host_resources: HostResourceMonitor = request.app.state.host_resources

    snapshot = await host_resources.sample()
    running_mb, total_mb = await manager.get_allocated_memory_totals()
    summary = compute_host_memory_summary(
        host_total_memory_mb=snapshot.memory_total_mb,
        allocated_running_memory_mb=running_mb,
        allocated_total_memory_mb=total_mb,
        warning_threshold_percent=settings.ram_warning_threshold_percent,
        confirm_threshold_percent=settings.ram_confirm_threshold_percent,
    )
    return HostResourcesResponse(
        available=snapshot.available,
        cpu_percent=snapshot.cpu_percent,
        cpu_cores=snapshot.cpu_cores,
        memory_total_mb=snapshot.memory_total_mb,
        memory_used_mb=snapshot.memory_used_mb,
        memory_available_mb=snapshot.memory_available_mb,
        memory_percent=snapshot.memory_percent,
        disk_total_bytes=snapshot.disk_total_bytes,
        disk_used_bytes=snapshot.disk_used_bytes,
        disk_free_bytes=snapshot.disk_free_bytes,
        disk_percent=snapshot.disk_percent,
        allocated_running_memory_mb=summary.allocated_running_memory_mb,
        allocated_total_memory_mb=summary.allocated_total_memory_mb,
        warning_threshold_percent=summary.warning_threshold_percent,
        confirm_threshold_percent=summary.confirm_threshold_percent,
        running_allocated_percent=summary.running_allocated_percent,
        overcommit_warning=summary.overcommit_warning,
        recorded_at=snapshot.recorded_at,
    )


@router.get("/versions", response_model=VersionCatalogResponse)
async def get_server_versions(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    mc_type: Annotated[ServerType, Query()] = "VANILLA",
) -> VersionCatalogResponse:
    """Return available Minecraft versions for the given server type."""
    catalog: VersionCatalogService = request.app.state.version_catalog
    return await catalog.get_versions(mc_type)


@router.get("", response_model=ServerListResponse)
async def list_servers(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    search: Annotated[str | None, Query(max_length=100)] = None,
    status_filter: Annotated[str | None, Query(alias="status", max_length=32)] = None,
    mc_type: Annotated[str | None, Query(max_length=32)] = None,
    sort: Annotated[SortField, Query()] = "created_at",
    order: Annotated[SortOrder, Query()] = "desc",
    page: Annotated[int, Query(ge=1, le=1000)] = 1,
    page_size: Annotated[int, Query(ge=1, le=500)] = 20,
) -> ServerListResponse:
    """List managed Minecraft servers with search, filtering, sorting, and pagination."""
    manager = _get_manager(request)
    items, total, counts = await manager.list_servers(
        search=search,
        status=status_filter,
        mc_type=mc_type,
        sort=sort,
        order=order,
        page=page,
        page_size=page_size,
    )
    total_pages = max(1, math.ceil(total / page_size)) if total > 0 else 1
    return ServerListResponse(
        items=[ServerOut.model_validate(item) for item in items],
        total=total,
        page=page,
        page_size=page_size,
        total_pages=total_pages,
        counts_by_state=counts,
    )


@router.post("", response_model=ServerOut, status_code=status.HTTP_201_CREATED)
async def create_server(
    payload: ServerCreateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Create a new Minecraft server (requires explicit EULA acceptance)."""
    manager = _get_manager(request)
    try:
        server = await manager.create_server(payload)
    except PortConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_PORT_CONFLICT,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.created",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Created server '{server.name}' ({server.mc_type})",
        details={
            "mc_type": server.mc_type,
            "mc_version": server.mc_version,
            "memory_mb": server.memory_mb,
            "host_port": server.host_port,
        },
    )
    return ServerOut.model_validate(server)


@router.get("/metrics", response_model=ServerOverviewMetricsResponse)
async def get_servers_overview_metrics(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    server_ids: Annotated[str | None, Query(max_length=4000)] = None,
) -> ServerOverviewMetricsResponse:
    """Return cached live RAM, player counts, and directory sizes for overview."""
    parsed_ids: list[str] | None = None
    if server_ids is not None and server_ids.strip():
        parsed_ids = []
        for raw_id in server_ids.split(","):
            cleaned = raw_id.strip()
            if not cleaned:
                continue
            try:
                parsed_ids.append(validate_server_id(cleaned))
            except PathSecurityError as exc:
                raise AppHTTPException(
                    status_code=status.HTTP_400_BAD_REQUEST,
                    detail="Invalid server ID in server_ids filter.",
                    error_code=ErrorCode.SERVERS_INVALID_ID_FILTER,
                ) from exc
    metrics_service: ServerOverviewMetricsService = request.app.state.server_metrics
    return await metrics_service.get_overview_metrics(parsed_ids)


@router.put("/order")
async def reorder_servers(
    payload: ServerOrderUpdateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> dict[str, list[str]]:
    """Persist custom dashboard server order."""
    manager = _get_manager(request)
    try:
        ordered = await manager.reorder_servers(payload.server_ids)
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.reordered",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        target_type="server_list",
        summary=f"Reordered {len(ordered)} servers",
        details={"count": len(ordered)},
    )
    return {"server_ids": ordered}


@router.get("/{server_id}", response_model=ServerOut)
async def get_server(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerOut:
    """Return details for a single managed server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        server = await manager.get_server(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    return _serialize_server_detail(server, request.app.state.settings.data_dir)


@router.patch("/{server_id}", response_model=ServerOut)
async def update_server(
    server_id: str,
    payload: ServerUpdateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Update server metadata or recreate container when runtime settings change."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        server = await manager.update_server(clean_id, payload)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerUpgradeValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_UPGRADE_VALIDATION,
        ) from exc
    except PortConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_PORT_CONFLICT,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    summary = f"Updated server '{server.name}'"
    details: dict[str, Any] = {"changed_fields": sorted(payload.model_fields_set)}
    if payload.skip_pre_upgrade_backup:
        summary += " (skipped pre-upgrade safety backup)"
        details["skip_pre_upgrade_backup"] = True
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.updated",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=summary,
        details=details,
    )
    return _serialize_server_detail(server, request.app.state.settings.data_dir)


@router.delete("/{server_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
    delete_data: bool = Query(default=False),
) -> Response:
    """Delete a server container and DB record (and optionally its disk data)."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        existing = await manager.get_server(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    try:
        await manager.delete_server(clean_id, delete_data=delete_data)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.deleted",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_id,
        target_type="server",
        target_id=clean_id,
        target_label=existing.name,
        summary=f"Deleted server '{existing.name}' (delete_data={delete_data})",
        details={"delete_data": delete_data},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/{server_id}/start", response_model=ServerOut)
async def start_server(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Start a managed Minecraft server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        server = await manager.start_server(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.started",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Started server '{server.name}'",
    )
    return _serialize_server_detail(server, request.app.state.settings.data_dir)


@router.post("/{server_id}/stop", response_model=ServerOut)
async def stop_server(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Gracefully stop a managed Minecraft server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        server = await manager.stop_server(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.stopped",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Stopped server '{server.name}'",
    )
    return _serialize_server_detail(server, request.app.state.settings.data_dir)


@router.post("/{server_id}/restart", response_model=ServerOut)
async def restart_server(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Gracefully restart a managed Minecraft server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        server = await manager.restart_server(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.restarted",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Restarted server '{server.name}'",
    )
    return _serialize_server_detail(server, request.app.state.settings.data_dir)


@router.post("/{server_id}/command", response_model=CommandResponse)
async def send_command(
    server_id: str,
    payload: CommandRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> CommandResponse:
    """Execute a single RCON command against a running server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        output, executed_at = await manager.execute_rcon_command(clean_id, payload.command)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    safe_command = sanitize_rcon_command(payload.command)
    await _get_audit(request).record_from_request(
        request,
        category="console",
        action="console.command",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_id,
        target_type="server",
        target_id=clean_id,
        summary=f"Executed RCON command '{safe_command}'",
        details={"command": safe_command},
    )
    return CommandResponse(command=payload.command, output=output, executed_at=executed_at)


@router.get("/{server_id}/stats", response_model=ServerStatsResponse)
async def get_server_stats(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerStatsResponse:
    """Return live CPU and RAM usage stats for a managed server container."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        return await manager.get_server_stats(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


@router.get("/{server_id}/config", response_model=ServerConfigResponse)
async def get_server_config(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerConfigResponse:
    """Return sanitized server.properties for a server."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        return await manager.get_server_config(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except (ConfigValidationError, PathSecurityError) as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFIG_INVALID,
        ) from exc


@router.put("/{server_id}/config", response_model=ServerConfigResponse)
async def update_server_config(
    server_id: str,
    payload: ServerConfigUpdateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerConfigResponse:
    """Validate and update server.properties while protecting VoxelPod-managed keys."""
    clean_id = _validate_id_or_404(server_id)
    manager = _get_manager(request)
    try:
        result = await manager.update_server_config(clean_id, payload)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except ManagedPropertyError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_MANAGED_PROPERTY_LOCKED,
        ) from exc
    except (ConfigValidationError, PathSecurityError) as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFIG_INVALID,
        ) from exc
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    changed_keys = sorted(payload.properties.keys())
    await _get_audit(request).record_from_request(
        request,
        category="config",
        action="config.updated",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_id,
        target_type="server",
        target_id=clean_id,
        summary=f"Updated {len(changed_keys)} server.properties key(s)",
        details={"changed_keys": changed_keys[:30], "count": len(changed_keys)},
    )
    return result


@router.websocket("/{server_id}/console/ws")
async def console_websocket(websocket: WebSocket, server_id: str) -> None:
    """Stream live Docker console logs and status updates over an authenticated WebSocket."""
    auth = await authenticate_websocket(websocket)
    if auth is None:
        await websocket.close(code=1008)
        return

    try:
        clean_id = validate_server_id(server_id)
    except PathSecurityError:
        await websocket.close(code=4404)
        return

    session_factory: async_sessionmaker[AsyncSession] = websocket.app.state.session_factory
    provider: ServerProvider = websocket.app.state.provider
    manager: ServerManager = websocket.app.state.server_manager
    settings: Settings = websocket.app.state.settings
    raw_cookie_token = websocket.cookies.get(settings.session_cookie_name, "")

    async with session_factory() as db:
        server = await db.get(Server, clean_id)
        if server is None:
            await websocket.close(code=4404)
            return
        initial_state: dict[str, Any] = {
            "type": "status",
            "server_id": server.id,
            "container_id": server.container_id,
            "runtime_state": server.runtime_state,
            "runtime_health": server.runtime_health,
            "last_exit_code": server.last_exit_code,
            "last_error": server.last_error,
            "active_operation": server.active_operation,
            "detected_mc_version": server.detected_mc_version,
        }

    await websocket.accept()
    await websocket.send_json(initial_state)

    status_queue = manager.broadcaster.subscribe(clean_id)
    state_changed_event = asyncio.Event()
    current_state: dict[str, Any] = dict(initial_state)
    send_lock = asyncio.Lock()

    async def safe_send(payload: dict[str, Any]) -> None:
        async with send_lock:
            await websocket.send_json(payload)

    async def forward_logs() -> None:
        streamed_container: str | None = None
        while True:
            cid = current_state.get("container_id")
            runtime_state = current_state.get("runtime_state")
            if not isinstance(cid, str) or not cid:
                state_changed_event.clear()
                await state_changed_event.wait()
                continue

            follow = runtime_state in ("running", "starting", "stopping")
            if not follow and streamed_container == cid:
                state_changed_event.clear()
                await state_changed_event.wait()
                continue

            streamed_container = cid
            state_changed_event.clear()
            try:
                async for line in provider.stream_logs(cid, tail=200, follow=follow):
                    detected = extract_mc_version_from_log(line)
                    if detected and detected != current_state.get("detected_mc_version"):
                        current_state["detected_mc_version"] = detected
                        await manager.update_detected_mc_version(clean_id, detected)
                    await safe_send({"type": "log", "line": line})
            except asyncio.CancelledError:
                raise
            except ProviderError as exc:
                await safe_send({"type": "info", "message": str(exc)})
                await asyncio.sleep(2.0)

            if not follow:
                await state_changed_event.wait()
            else:
                await asyncio.sleep(0.5)

    async def forward_status() -> None:
        while True:
            event = await status_queue.get()
            if event.get("type") == "deleted":
                await safe_send(event)
                await websocket.close(code=4404)
                return
            prev_cid = current_state.get("container_id")
            prev_state = current_state.get("runtime_state")
            current_state.update(event)
            await safe_send(event)
            if event.get("container_id") != prev_cid or event.get("runtime_state") != prev_state:
                state_changed_event.set()

    async def verify_session_periodically() -> None:
        while True:
            await asyncio.sleep(60.0)
            async with session_factory() as db:
                validated = await validate_and_touch_session(db, raw_cookie_token, settings)
                await db.commit()
            if validated is None:
                await websocket.close(code=4401)
                return

    async def receive_client() -> None:
        try:
            while True:
                raw_msg = await websocket.receive_text()
                with contextlib.suppress(json.JSONDecodeError):
                    parsed = json.loads(raw_msg)
                    if isinstance(parsed, dict) and parsed.get("type") == "ping":
                        await safe_send({"type": "pong"})
        except WebSocketDisconnect:
            return

    tasks = [
        asyncio.create_task(forward_logs()),
        asyncio.create_task(forward_status()),
        asyncio.create_task(verify_session_periodically()),
        asyncio.create_task(receive_client()),
    ]
    try:
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        for task in pending:
            task.cancel()
        if pending:
            await asyncio.wait(pending)
        for task in done:
            if task.cancelled():
                continue
            exc = task.exception()
            if exc is not None and not isinstance(
                exc,
                (WebSocketDisconnect, asyncio.CancelledError),
            ):
                raise exc
    except WebSocketDisconnect:
        pass
    finally:
        for task in tasks:
            if not task.done():
                task.cancel()
        unfinished = [task for task in tasks if not task.done()]
        if unfinished:
            await asyncio.wait(unfinished)
        for task in tasks:
            if task.done() and not task.cancelled():
                _ = task.exception()
        manager.broadcaster.unsubscribe(clean_id, status_queue)
