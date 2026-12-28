"""Append-only audit log query and export endpoints."""

from __future__ import annotations

from datetime import UTC, datetime
from typing import Annotated, Literal

from fastapi import APIRouter, Depends, Query, Request, status
from fastapi.responses import StreamingResponse

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.schemas.audit import AuditCategory, AuditLogListResponse, AuditOutcome
from app.security.dependencies import AuthContext, require_auth
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService, sanitize_text

router = APIRouter(prefix="/api/audit", tags=["audit"])


def _validate_server_id_filter(server_id: str | None) -> str | None:
    if server_id is None or not server_id.strip():
        return None
    try:
        return validate_server_id(server_id.strip())
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail="Invalid server_id filter.",
            error_code=ErrorCode.AUDIT_INVALID_SERVER_FILTER,
        ) from exc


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
    clean_server_id = _validate_server_id_filter(server_id)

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


@router.get("/export")
async def export_audit_logs(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    format: Literal["json", "csv"] = Query(default="json"),
    category: AuditCategory | None = None,
    outcome: AuditOutcome | None = None,
    server_id: str | None = None,
    search: str | None = Query(default=None, max_length=120),
    from_date: datetime | None = None,
    to_date: datetime | None = None,
) -> StreamingResponse:
    """Stream filtered audit log entries as a downloadable JSON or CSV file."""
    clean_server_id = _validate_server_id_filter(server_id)
    cleaned_search = sanitize_text(search, max_length=120)
    audit_service: AuditService = request.app.state.audit_service

    total, max_id = await audit_service.prepare_export_snapshot(
        category=category,
        outcome=outcome,
        server_id=clean_server_id,
        search=cleaned_search,
        from_date=from_date,
        to_date=to_date,
    )

    exported_at = datetime.now(UTC)
    has_filters = any(
        val is not None
        for val in (category, outcome, clean_server_id, cleaned_search, from_date, to_date)
    )
    await audit_service.record_from_request(
        request,
        category="security",
        action="audit.exported",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="audit_log",
        summary=f"Exported {total} audit log entries as {format.upper()}",
        details={
            "format": format,
            "exported_rows": total,
            "filtered": has_filters,
        },
    )

    timestamp = exported_at.strftime("%Y%m%d-%H%M%S")
    filename = f"voxelpod-audit-{timestamp}.{format}"
    headers = {"Content-Disposition": f'attachment; filename="{filename}"'}

    if format == "csv":
        return StreamingResponse(
            audit_service.iter_export_csv(
                category=category,
                outcome=outcome,
                server_id=clean_server_id,
                search=cleaned_search,
                from_date=from_date,
                to_date=to_date,
                max_id=max_id,
            ),
            media_type="text/csv; charset=utf-8",
            headers=headers,
        )

    filters_meta = {
        "category": category,
        "outcome": outcome,
        "server_id": clean_server_id,
        "search": cleaned_search,
        "from_date": from_date.isoformat() if from_date else None,
        "to_date": to_date.isoformat() if to_date else None,
    }
    return StreamingResponse(
        audit_service.iter_export_json(
            exported_at=exported_at,
            total=total,
            filters_meta=filters_meta,
            category=category,
            outcome=outcome,
            server_id=clean_server_id,
            search=cleaned_search,
            from_date=from_date,
            to_date=to_date,
            max_id=max_id,
        ),
        media_type="application/json; charset=utf-8",
        headers=headers,
    )
