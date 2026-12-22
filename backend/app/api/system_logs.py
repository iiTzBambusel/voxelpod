"""System log status and safe download API endpoints."""

from __future__ import annotations

import asyncio
from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.services.audit import AuditService
from app.services.system_logs import (
    SystemLogManager,
    get_system_log_retention_config,
    set_system_log_retention_days,
)

router = APIRouter(prefix="/api/system/logs", tags=["system"])


class SystemLogStatusResponse(BaseModel):
    """Metadata describing persisted VoxelPod system log files."""

    available: bool
    file_count: int
    total_bytes: int
    max_bytes_per_file: int
    backup_count: int
    max_total_bytes: int
    updated_at: datetime | None
    retention_days: int
    default_retention_days: int
    is_override: bool


class SystemLogRetentionUpdateRequest(BaseModel):
    """Update or reset the system log retention period in days (0 = disable pruning)."""

    retention_days: int | None = Field(default=None, ge=0, le=3650)


@router.get("", response_model=SystemLogStatusResponse)
async def get_system_logs_status(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> SystemLogStatusResponse:
    """Return size, rotation, and retention metadata for VoxelPod system logs."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    manager: SystemLogManager = request.app.state.system_logs
    status = manager.get_status()
    retention_days, is_override = await get_system_log_retention_config(
        session_factory,
        settings.system_log_retention_days,
    )
    return SystemLogStatusResponse(
        available=status.available,
        file_count=status.file_count,
        total_bytes=status.total_bytes,
        max_bytes_per_file=status.max_bytes_per_file,
        backup_count=status.backup_count,
        max_total_bytes=status.max_total_bytes,
        updated_at=status.updated_at,
        retention_days=retention_days,
        default_retention_days=settings.system_log_retention_days,
        is_override=is_override,
    )


@router.put(
    "/retention",
    response_model=SystemLogStatusResponse,
    dependencies=[Depends(require_csrf)],
)
async def update_system_logs_retention(
    request: Request,
    payload: SystemLogRetentionUpdateRequest,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> SystemLogStatusResponse:
    """Update or reset VoxelPod system log retention in days and prune expired rotated files."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    manager: SystemLogManager = request.app.state.system_logs
    audit_service: AuditService = request.app.state.audit_service

    previous_days, effective_days, is_override = await set_system_log_retention_days(
        session_factory,
        settings.system_log_retention_days,
        payload.retention_days,
    )
    await asyncio.to_thread(manager.prune_old_logs, effective_days)
    status = manager.get_status()

    await audit_service.record_from_request(
        request,
        category="settings",
        action="system.logs_retention_updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="settings",
        target_id="system_log_retention",
        target_label="System Log Retention",
        summary=(
            f"Reset system log retention to default ({effective_days} days)"
            if payload.retention_days is None
            else f"Updated system log retention to {effective_days} days"
        ),
        details={
            "previous_days": previous_days,
            "retention_days": effective_days,
            "is_override": is_override,
        },
    )

    return SystemLogStatusResponse(
        available=status.available,
        file_count=status.file_count,
        total_bytes=status.total_bytes,
        max_bytes_per_file=status.max_bytes_per_file,
        backup_count=status.backup_count,
        max_total_bytes=status.max_total_bytes,
        updated_at=status.updated_at,
        retention_days=effective_days,
        default_retention_days=settings.system_log_retention_days,
        is_override=is_override,
    )


@router.get("/download")
async def download_system_logs(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> StreamingResponse:
    """Stream redacted VoxelPod system logs as a downloadable plain-text file."""
    manager: SystemLogManager = request.app.state.system_logs
    audit_service: AuditService = request.app.state.audit_service
    status = manager.get_status()
    timestamp = datetime.now(UTC).strftime("%Y%m%d-%H%M%S")
    filename = f"voxelpod-system-logs-{timestamp}.log"

    await audit_service.record_from_request(
        request,
        category="settings",
        action="system.logs_downloaded",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="system",
        target_label="system-logs",
        summary="Downloaded VoxelPod system logs",
        details={
            "file_count": status.file_count,
            "total_bytes": status.total_bytes,
        },
    )

    return StreamingResponse(
        manager.iter_download_chunks(),
        media_type="text/plain; charset=utf-8",
        headers={
            "Content-Disposition": f'attachment; filename="{filename}"',
        },
    )
