"""System log status and safe download API endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated

from fastapi import APIRouter, Depends, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel

from app.security.dependencies import AuthContext, require_auth
from app.services.audit import AuditService
from app.services.system_logs import SystemLogManager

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


@router.get("", response_model=SystemLogStatusResponse)
async def get_system_logs_status(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> SystemLogStatusResponse:
    """Return size and rotation metadata for VoxelPod system logs."""
    manager: SystemLogManager = request.app.state.system_logs
    status = manager.get_status()
    return SystemLogStatusResponse(
        available=status.available,
        file_count=status.file_count,
        total_bytes=status.total_bytes,
        max_bytes_per_file=status.max_bytes_per_file,
        backup_count=status.backup_count,
        max_total_bytes=status.max_total_bytes,
        updated_at=status.updated_at,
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
