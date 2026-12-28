"""API endpoints for server-scoped and system-scoped Discord webhooks."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.errors import AppHTTPException, ErrorCode
from app.schemas.webhook import (
    WebhookCreateRequest,
    WebhookListResponse,
    WebhookOut,
    WebhookTestResponse,
    WebhookUpdateRequest,
)
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import PathSecurityError, validate_server_id, validate_webhook_id
from app.services.audit import AuditService
from app.services.webhooks import (
    WebhookLimitError,
    WebhookNotFoundError,
    WebhookServerNotFoundError,
    WebhookService,
    WebhookValidationError,
)

server_webhooks_router = APIRouter(
    prefix="/api/servers/{server_id}/webhooks",
    tags=["webhooks"],
)
system_webhooks_router = APIRouter(
    prefix="/api/system/webhooks",
    tags=["webhooks"],
)


def _get_service(request: Request) -> WebhookService:
    return request.app.state.webhook_service  # type: ignore[no-any-return]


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


def _validate_webhook_or_404(webhook_id: str) -> str:
    try:
        return validate_webhook_id(webhook_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Webhook not found.",
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc


# --- Server-scoped webhooks ---


@server_webhooks_router.get("", response_model=WebhookListResponse)
async def list_server_webhooks(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> WebhookListResponse:
    """List Discord webhooks configured for a specific server."""
    clean_server_id = _validate_server_or_404(server_id)
    try:
        return await _get_service(request).list_webhooks("server", server_id=clean_server_id)
    except WebhookServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


@server_webhooks_router.post("", response_model=WebhookOut, status_code=status.HTTP_201_CREATED)
async def create_server_webhook(
    server_id: str,
    payload: WebhookCreateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookOut:
    """Create a Discord webhook for a specific server."""
    clean_server_id = _validate_server_or_404(server_id)
    try:
        created = await _get_service(request).create_webhook(
            "server",
            payload,
            server_id=clean_server_id,
        )
    except WebhookServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except WebhookValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_VALIDATION_ERROR,
        ) from exc
    except WebhookLimitError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_LIMIT_REACHED,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.created",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_server_id,
        target_type="webhook",
        target_id=created.id,
        target_label=created.name,
        summary=f"Created server webhook '{created.name}'",
        details={
            "scope": "server",
            "url_masked": created.url_masked,
            "events": created.events,
            "cooldown_seconds": created.cooldown_seconds,
            "enabled": created.enabled,
        },
    )
    return created


@server_webhooks_router.put("/{webhook_id}", response_model=WebhookOut)
async def update_server_webhook(
    server_id: str,
    webhook_id: str,
    payload: WebhookUpdateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookOut:
    """Update a server Discord webhook."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        updated = await _get_service(request).update_webhook(
            "server",
            clean_webhook_id,
            payload,
            server_id=clean_server_id,
        )
    except WebhookServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc
    except WebhookValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_VALIDATION_ERROR,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_server_id,
        target_type="webhook",
        target_id=updated.id,
        target_label=updated.name,
        summary=f"Updated server webhook '{updated.name}'",
        details={
            "scope": "server",
            "url_masked": updated.url_masked,
            "changed_fields": sorted(payload.model_fields_set),
            "enabled": updated.enabled,
        },
    )
    return updated


@server_webhooks_router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server_webhook(
    server_id: str,
    webhook_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Delete a server Discord webhook and its encrypted URL secret."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        deleted = await _get_service(request).delete_webhook(
            "server",
            clean_webhook_id,
            server_id=clean_server_id,
        )
    except WebhookServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.deleted",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_server_id,
        target_type="webhook",
        target_id=deleted.id,
        target_label=deleted.name,
        summary=f"Deleted server webhook '{deleted.name}'",
        details={"scope": "server"},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@server_webhooks_router.post("/{webhook_id}/test", response_model=WebhookTestResponse)
async def test_server_webhook(
    server_id: str,
    webhook_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookTestResponse:
    """Send a test Discord embed for a server webhook."""
    clean_server_id = _validate_server_or_404(server_id)
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        result = await _get_service(request).test_webhook(
            "server",
            clean_webhook_id,
            server_id=clean_server_id,
        )
    except WebhookServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.tested",
        outcome="success" if result.ok else "failure",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_server_id,
        target_type="webhook",
        target_id=clean_webhook_id,
        summary=f"Tested server webhook '{clean_webhook_id}' ({result.status})",
        details={"scope": "server", "http_status": result.http_status},
    )
    return result


# --- System-scoped webhooks ---


@system_webhooks_router.get("", response_model=WebhookListResponse)
async def list_system_webhooks(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> WebhookListResponse:
    """List global system Discord webhooks."""
    return await _get_service(request).list_webhooks("system")


@system_webhooks_router.post("", response_model=WebhookOut, status_code=status.HTTP_201_CREATED)
async def create_system_webhook(
    payload: WebhookCreateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookOut:
    """Create a global system Discord webhook."""
    try:
        created = await _get_service(request).create_webhook("system", payload)
    except WebhookValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_VALIDATION_ERROR,
        ) from exc
    except WebhookLimitError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_LIMIT_REACHED,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.created",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="webhook",
        target_id=created.id,
        target_label=created.name,
        summary=f"Created system webhook '{created.name}'",
        details={
            "scope": "system",
            "url_masked": created.url_masked,
            "events": created.events,
            "cooldown_seconds": created.cooldown_seconds,
            "enabled": created.enabled,
        },
    )
    return created


@system_webhooks_router.put("/{webhook_id}", response_model=WebhookOut)
async def update_system_webhook(
    webhook_id: str,
    payload: WebhookUpdateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookOut:
    """Update a global system Discord webhook."""
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        updated = await _get_service(request).update_webhook("system", clean_webhook_id, payload)
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc
    except WebhookValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_VALIDATION_ERROR,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="webhook",
        target_id=updated.id,
        target_label=updated.name,
        summary=f"Updated system webhook '{updated.name}'",
        details={
            "scope": "system",
            "url_masked": updated.url_masked,
            "changed_fields": sorted(payload.model_fields_set),
            "enabled": updated.enabled,
        },
    )
    return updated


@system_webhooks_router.delete("/{webhook_id}", status_code=status.HTTP_204_NO_CONTENT)
async def delete_system_webhook(
    webhook_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Delete a global system Discord webhook and its encrypted URL secret."""
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        deleted = await _get_service(request).delete_webhook("system", clean_webhook_id)
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.deleted",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="webhook",
        target_id=deleted.id,
        target_label=deleted.name,
        summary=f"Deleted system webhook '{deleted.name}'",
        details={"scope": "system"},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@system_webhooks_router.post("/{webhook_id}/test", response_model=WebhookTestResponse)
async def test_system_webhook(
    webhook_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> WebhookTestResponse:
    """Send a test Discord embed for a global system webhook."""
    clean_webhook_id = _validate_webhook_or_404(webhook_id)
    try:
        result = await _get_service(request).test_webhook("system", clean_webhook_id)
    except WebhookNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.WEBHOOKS_NOT_FOUND,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="webhook",
        action="webhook.tested",
        outcome="success" if result.ok else "failure",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="webhook",
        target_id=clean_webhook_id,
        summary=f"Tested system webhook '{clean_webhook_id}' ({result.status})",
        details={"scope": "system", "http_status": result.http_status},
    )
    return result
