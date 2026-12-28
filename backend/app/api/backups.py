"""Backup configuration, backup archive, download, and one-click rollback endpoints."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import FileResponse

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.schemas.backup import (
    BackupConfigCreateRequest,
    BackupConfigOut,
    BackupConfigUpdateRequest,
    BackupCreateRequest,
    BackupListResponse,
    BackupOut,
    BackupRestoreRequest,
    FileTreeNode,
    ServerFileTreeResponse,
)
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import (
    PathSecurityError,
    resolve_within_root,
    validate_backup_config_id,
    validate_backup_id,
    validate_server_id,
)
from app.services.audit import AuditService
from app.services.backup_archive import list_server_file_tree
from app.services.backups import BackupManager, BackupNotFoundError
from app.services.server_manager import ServerConflictError, ServerNotFoundError

router = APIRouter(prefix="/api/servers/{server_id}", tags=["backups"])


def _get_backup_manager(request: Request) -> BackupManager:
    return request.app.state.backup_manager  # type: ignore[no-any-return]


def _get_audit(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


def _validate_server_or_404(server_id: str) -> str:
    try:
        return validate_server_id(server_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Server not found.",
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


def _validate_config_or_404(config_id: str) -> str:
    try:
        return validate_backup_config_id(config_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Backup configuration not found.",
            error_code=ErrorCode.BACKUPS_CONFIG_NOT_FOUND,
        ) from exc


def _validate_backup_or_404(backup_id: str) -> str:
    try:
        return validate_backup_id(backup_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Backup not found.",
            error_code=ErrorCode.BACKUPS_NOT_FOUND,
        ) from exc


@router.get("/backup-configs", response_model=list[BackupConfigOut])
async def list_backup_configs(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> list[BackupConfigOut]:
    """List all named backup configurations for a server."""
    clean_server_id = _validate_server_or_404(server_id)
    manager = _get_backup_manager(request)
    try:
        configs = await manager.list_configs(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    return [BackupConfigOut.from_orm_model(cfg) for cfg in configs]


@router.post(
    "/backup-configs",
    response_model=BackupConfigOut,
    status_code=status.HTTP_201_CREATED,
)
async def create_backup_config(
    server_id: str,
    payload: BackupConfigCreateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> BackupConfigOut:
    """Create a named backup configuration for a server."""
    clean_server_id = _validate_server_or_404(server_id)
    manager = _get_backup_manager(request)
    try:
        cfg = await manager.create_config(clean_server_id, payload)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup_config.created",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup_config",
        target_id=cfg.id,
        target_label=cfg.name,
        summary=f"Created backup profile '{cfg.name}' ({cfg.mode})",
        details={"mode": cfg.mode, "max_backups": cfg.max_backups},
    )
    return BackupConfigOut.from_orm_model(cfg)


@router.patch("/backup-configs/{config_id}", response_model=BackupConfigOut)
async def update_backup_config(
    server_id: str,
    config_id: str,
    payload: BackupConfigUpdateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> BackupConfigOut:
    """Update an existing backup configuration."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_config_id = _validate_config_or_404(config_id)
    manager = _get_backup_manager(request)
    try:
        cfg = await manager.update_config(clean_server_id, clean_config_id, payload)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFIG_NOT_FOUND,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup_config.updated",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup_config",
        target_id=cfg.id,
        target_label=cfg.name,
        summary=f"Updated backup profile '{cfg.name}'",
        details={"changed_fields": sorted(payload.model_fields_set)},
    )
    return BackupConfigOut.from_orm_model(cfg)


@router.delete("/backup-configs/{config_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_backup_config(
    server_id: str,
    config_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Delete a backup configuration and disable schedules referencing it."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_config_id = _validate_config_or_404(config_id)
    manager = _get_backup_manager(request)
    try:
        await manager.delete_config(clean_server_id, clean_config_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFIG_NOT_FOUND,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup_config.deleted",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup_config",
        target_id=clean_config_id,
        summary=f"Deleted backup profile '{clean_config_id}'",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/backups", response_model=BackupListResponse)
async def list_backups(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> BackupListResponse:
    """List backup archive history and free backup disk space for a server."""
    clean_server_id = _validate_server_or_404(server_id)
    manager = _get_backup_manager(request)
    try:
        items, free_bytes = await manager.list_backups(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    return BackupListResponse(
        items=[BackupOut.from_orm_model(item) for item in items],
        free_disk_bytes=free_bytes,
    )


@router.post("/backups", response_model=BackupOut, status_code=status.HTTP_202_ACCEPTED)
async def create_backup(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
    payload: BackupCreateRequest | None = None,
) -> BackupOut:
    """Trigger a manual backup (one-off or using a named BackupConfig)."""
    clean_server_id = _validate_server_or_404(server_id)
    req = payload or BackupCreateRequest()
    if req.config_id is not None:
        _validate_config_or_404(req.config_id)

    manager = _get_backup_manager(request)
    try:
        backup = await manager.trigger_backup(
            clean_server_id,
            config_id=req.config_id,
            trigger="manual",
            note=req.note,
            skip_countdown=req.skip_countdown,
        )
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup.started",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup",
        target_id=backup.id,
        target_label=backup.filename,
        summary=f"Started manual {backup.mode} backup '{backup.filename}'",
        details={
            "mode": backup.mode,
            "config_id": req.config_id,
            "skip_countdown": req.skip_countdown,
        },
    )
    return BackupOut.from_orm_model(backup)


@router.post(
    "/backups/{backup_id}/restore",
    response_model=BackupOut,
    status_code=status.HTTP_202_ACCEPTED,
)
async def restore_backup(
    server_id: str,
    backup_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
    payload: BackupRestoreRequest | None = None,
) -> BackupOut:
    """Trigger an atomic one-click rollback to a completed backup archive."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_backup_id = _validate_backup_or_404(backup_id)
    req = payload or BackupRestoreRequest()

    manager = _get_backup_manager(request)
    try:
        backup = await manager.trigger_restore(
            clean_server_id,
            clean_backup_id,
            create_pre_rollback_backup=req.create_pre_rollback_backup,
            restart_after_restore=req.restart_after_restore,
        )
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup.restored",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup",
        target_id=clean_backup_id,
        target_label=backup.filename,
        summary=f"Started rollback to backup '{backup.filename}'",
        details={
            "create_pre_rollback_backup": req.create_pre_rollback_backup,
            "restart_after_restore": req.restart_after_restore,
        },
    )
    return BackupOut.from_orm_model(backup)


@router.get("/backups/{backup_id}/download")
async def download_backup(
    server_id: str,
    backup_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> FileResponse:
    """Download a completed .tar.zst backup archive (secrets excluded)."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_backup_id = _validate_backup_or_404(backup_id)
    manager = _get_backup_manager(request)
    try:
        backup, archive_path = await manager.get_backup_file_path(clean_server_id, clean_backup_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup.downloaded",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup",
        target_id=clean_backup_id,
        target_label=backup.filename,
        summary=f"Downloaded backup archive '{backup.filename}'",
    )
    return FileResponse(
        path=archive_path,
        media_type="application/zstd",
        filename=backup.filename,
        headers={"Cache-Control": "no-store"},
    )


@router.delete("/backups/{backup_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_backup(
    server_id: str,
    backup_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Delete a backup record and its archive file from disk."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_backup_id = _validate_backup_or_404(backup_id)
    manager = _get_backup_manager(request)
    try:
        await manager.delete_backup(clean_server_id, clean_backup_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except BackupNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="backup",
        action="backup.deleted",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="backup",
        target_id=clean_backup_id,
        summary=f"Deleted backup '{clean_backup_id}'",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.get("/files/tree", response_model=ServerFileTreeResponse)
async def get_server_files_tree(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    path: Annotated[str, Query(max_length=500)] = "",
    depth: Annotated[int, Query(ge=1, le=3)] = 1,
) -> ServerFileTreeResponse:
    """List directories and files inside a server data directory for backup exclusions."""
    clean_server_id = _validate_server_or_404(server_id)
    manager = _get_backup_manager(request)
    try:
        await manager.list_configs(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc

    settings: Settings = request.app.state.settings
    servers_root = resolve_within_root(settings.data_dir, "servers")
    try:
        exists, entries, truncated = await asyncio.to_thread(
            list_server_file_tree,
            servers_root,
            clean_server_id,
            rel_path=path,
            depth=depth,
        )
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.BACKUPS_INVALID_PATH,
        ) from exc

    return ServerFileTreeResponse(
        exists=exists,
        base_path=path.strip().strip("/"),
        entries=[FileTreeNode.model_validate(item) for item in entries],
        truncated=truncated,
    )
