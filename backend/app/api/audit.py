"""Append-only audit log query endpoints."""

from __future__ import annotations

from datetime import datetime
from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Query, Request, status

from app.config import Settings
from app.schemas.audit import AuditCategory, AuditLogListResponse, AuditOutcome
from app.security.dependencies import AuthContext, require_auth
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService

router = APIRouter(prefix="/api/audit", tags=["audit"])


@router.get("", response_model=AuditLogListResponse)
async def list_audit_logs(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    category: AuditCategory | None = None,
    outcome: AuditOutcome | None = None,
    server_id: str | None = None,
    search: str | None = Query(default=None, max_length=120),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
    page: int = Query(default=1, ge=1, le=10000),
    page_size: int = Query(default=50, ge=1, le=100),
) -> AuditLogListResponse:
    """Return paginated, filtered security and administrative audit log entries."""
    clean_server_id: str | None = None
    if server_id is not None and server_id.strip():
        try:
            clean_server_id = validate_server_id(server_id.strip())
        except PathSecurityError as exc:
            raise HTTPException(
                status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
                detail="Invalid server_id filter.",
            ) from exc

    audit_service: AuditService = request.app.state.audit_service
    settings: Settings = request.app.state.settings
    items, total, retention_days, is_override = await audit_service.list_logs(
        category=category,
        outcome=outcome,
        server_id=clean_server_id,
        search=search,
        from_date=from_date,
        to_date=to_date,
        page=page,
        page_size=page_size,
    )
    return AuditLogListResponse(
        items=items,
        total=total,
        page=page,
        page_size=page_size,
        retention_days=retention_days,
        retention_override=is_override,
        default_retention_days=settings.audit_retention_days,
        max_rows=settings.audit_max_rows,
    )
