"""General-purpose per-server schedule management endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.errors import AppHTTPException, ErrorCode
from app.schemas.backup import (
    ServerScheduleCreateRequest,
    ServerScheduleOut,
    ServerScheduleUpdateRequest,
)
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import (
    PathSecurityError,
    validate_backup_config_id,
    validate_schedule_id,
    validate_server_id,
)
from app.services.audit import AuditService
from app.services.schedules import ScheduleManager, ScheduleNotFoundError
from app.services.server_manager import ServerConflictError, ServerNotFoundError

router = APIRouter(prefix="/api/servers/{server_id}/schedules", tags=["schedules"])


def _get_schedule_manager(request: Request) -> ScheduleManager:
    return request.app.state.schedule_manager  # type: ignore[no-any-return]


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


def _validate_schedule_or_404(schedule_id: str) -> str:
    try:
        return validate_schedule_id(schedule_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Schedule not found.",
            error_code=ErrorCode.SCHEDULES_NOT_FOUND,
        ) from exc


@router.get("", response_model=list[ServerScheduleOut])
async def list_schedules(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> list[ServerScheduleOut]:
    """List all scheduled tasks for a server."""
    clean_server_id = _validate_server_or_404(server_id)
    manager = _get_schedule_manager(request)
    try:
        return await manager.list_schedules(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


@router.post("", response_model=ServerScheduleOut, status_code=status.HTTP_201_CREATED)
async def create_schedule(
    server_id: str,
    payload: ServerScheduleCreateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerScheduleOut:
    """Create a scheduled task for a server."""
    clean_server_id = _validate_server_or_404(server_id)
    if payload.backup_config_id is not None:
        try:
            validate_backup_config_id(payload.backup_config_id)
        except PathSecurityError as exc:
            raise AppHTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
                error_code=ErrorCode.SCHEDULES_INVALID_BACKUP_CONFIG,
            ) from exc

    manager = _get_schedule_manager(request)
    try:
        created = await manager.create_schedule(clean_server_id, payload)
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
            error_code=ErrorCode.SCHEDULES_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="schedule",
        action="schedule.created",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="schedule",
        target_id=created.id,
        target_label=created.name,
        summary=f"Created schedule '{created.name}' ({created.action})",
        details={"action": created.action, "schedule_type": created.schedule_type},
    )
    return created


@router.patch("/{schedule_id}", response_model=ServerScheduleOut)
async def update_schedule(
    server_id: str,
    schedule_id: str,
    payload: ServerScheduleUpdateRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerScheduleOut:
    """Update an existing scheduled task."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_schedule_id = _validate_schedule_or_404(schedule_id)
    if payload.backup_config_id is not None:
        try:
            validate_backup_config_id(payload.backup_config_id)
        except PathSecurityError as exc:
            raise AppHTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail=str(exc),
                error_code=ErrorCode.SCHEDULES_INVALID_BACKUP_CONFIG,
            ) from exc

    manager = _get_schedule_manager(request)
    try:
        updated = await manager.update_schedule(clean_server_id, clean_schedule_id, payload)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ScheduleNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SCHEDULES_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SCHEDULES_CONFLICT,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="schedule",
        action="schedule.updated",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="schedule",
        target_id=updated.id,
        target_label=updated.name,
        summary=f"Updated schedule '{updated.name}'",
        details={"changed_fields": sorted(payload.model_fields_set)},
    )
    return updated


@router.delete("/{schedule_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_schedule(
    server_id: str,
    schedule_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Delete a scheduled task."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_schedule_id = _validate_schedule_or_404(schedule_id)
    manager = _get_schedule_manager(request)
    try:
        await manager.delete_schedule(clean_server_id, clean_schedule_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except ScheduleNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SCHEDULES_NOT_FOUND,
        ) from exc
    await _get_audit(request).record_from_request(
        request,
        category="schedule",
        action="schedule.deleted",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=clean_server_id,
        target_type="schedule",
        target_id=clean_schedule_id,
        summary=f"Deleted schedule '{clean_schedule_id}'",
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
