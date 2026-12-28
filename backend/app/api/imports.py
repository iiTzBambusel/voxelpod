"""REST API endpoints for server and world archive imports."""

from __future__ import annotations

import asyncio
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.schemas.imports import ImportAnalysisResponse, ImportFinalizeRequest
from app.schemas.server import ServerOut
from app.security.dependencies import AuthContext, require_csrf
from app.security.paths import PathSecurityError, validate_import_id
from app.services.audit import AuditService
from app.services.ports import PortConflictError
from app.services.server_import import (
    ImportErrorBase,
    ImportInsufficientSpaceError,
    ImportNotFoundError,
    ImportSecurityError,
    ImportTooLargeError,
    ImportValidationError,
    discard_import,
    save_and_extract_import_upload,
)
from app.services.server_manager import (
    ServerConflictError,
    ServerManager,
    ServerOperationError,
)

router = APIRouter(prefix="/api/servers/import", tags=["imports"])


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def _get_server_manager(request: Request) -> ServerManager:
    return request.app.state.server_manager  # type: ignore[no-any-return]


def _get_audit(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


def _validate_import_or_404(import_id: str) -> str:
    try:
        return validate_import_id(import_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Staged import not found.",
            error_code=ErrorCode.IMPORTS_NOT_FOUND,
        ) from exc


@router.post("/upload", response_model=ImportAnalysisResponse, status_code=status.HTTP_201_CREATED)
async def upload_import_archive(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
) -> ImportAnalysisResponse:
    """Stream an archive upload into isolated staging, extract safely, and analyze contents."""
    settings = _get_settings(request)
    audit = _get_audit(request)
    try:
        analysis = await save_and_extract_import_upload(
            request,
            settings.data_dir,
            filename=filename,
            max_upload_bytes=settings.import_max_upload_bytes,
            max_extract_bytes=settings.import_max_extract_bytes,
            min_free_bytes=settings.backup_min_free_bytes,
        )
    except (ImportSecurityError, PathSecurityError) as exc:
        await audit.record_from_request(
            request,
            category="server",
            action="server.import_uploaded",
            outcome="denied",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="import",
            target_label=filename,
            summary=f"Rejected unsafe import archive '{filename}': {exc}",
        )
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_SECURITY_REJECTED,
        ) from exc
    except ImportInsufficientSpaceError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_INSUFFICIENT_SPACE,
        ) from exc
    except ImportTooLargeError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_TOO_LARGE,
        ) from exc
    except ImportValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_VALIDATION_ERROR,
        ) from exc

    await audit.record_from_request(
        request,
        category="server",
        action="server.import_uploaded",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="import",
        target_id=analysis.import_id,
        target_label=filename,
        summary=f"Uploaded and analyzed import archive '{filename}' ({analysis.import_kind})",
        details={
            "import_kind": analysis.import_kind,
            "world_name": analysis.world_name,
            "source_world_layout": analysis.source_world_layout,
            "mods_count": analysis.mods_count,
            "plugins_count": analysis.plugins_count,
        },
    )
    return analysis


@router.post(
    "/{import_id}/finalize",
    response_model=ServerOut,
    status_code=status.HTTP_201_CREATED,
)
async def finalize_server_import(
    import_id: str,
    payload: ImportFinalizeRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> ServerOut:
    """Convert and finalize a staged archive into a new managed VoxelPod server."""
    clean_import_id = _validate_import_or_404(import_id)
    manager = _get_server_manager(request)
    try:
        server = await manager.create_imported_server(clean_import_id, payload)
    except ImportNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_NOT_FOUND,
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
    except ImportInsufficientSpaceError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_INSUFFICIENT_SPACE,
        ) from exc
    except ImportTooLargeError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_TOO_LARGE,
        ) from exc
    except (ImportErrorBase, PathSecurityError, ServerOperationError) as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.IMPORTS_FAILED,
        ) from exc

    await _get_audit(request).record_from_request(
        request,
        category="server",
        action="server.imported",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Imported server '{server.name}' ({payload.target_mode})",
        details={
            "import_id": clean_import_id,
            "target_mode": payload.target_mode,
            "mc_type": server.mc_type,
            "modpack_platform": server.modpack_platform,
            "modpack_project_id": server.modpack_project_id,
        },
    )
    return ServerOut.model_validate(server)


@router.delete("/{import_id}", status_code=status.HTTP_204_NO_CONTENT)
async def discard_staged_import(
    import_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> Response:
    """Discard a staged import archive and clean up its temporary directory."""
    clean_import_id = _validate_import_or_404(import_id)
    settings = _get_settings(request)
    removed = await asyncio.to_thread(discard_import, settings.data_dir, clean_import_id)
    if removed:
        await _get_audit(request).record_from_request(
            request,
            category="server",
            action="server.import_discarded",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="import",
            target_id=clean_import_id,
            summary=f"Discarded staged import '{clean_import_id}'",
        )
    return Response(status_code=status.HTTP_204_NO_CONTENT)
