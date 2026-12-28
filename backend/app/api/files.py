"""REST API endpoints for the per-server file explorer and inline text editor."""

from __future__ import annotations

import asyncio
from pathlib import Path
from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, Response, status
from fastapi.responses import FileResponse, StreamingResponse

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.models.server import Server
from app.schemas.files import (
    FileBulkDeleteResponse,
    FileBulkPathsRequest,
    FileContentResponse,
    FileContentUpdateRequest,
    FileEntryOut,
    FileListResponse,
    FileMkdirRequest,
    FileRenameRequest,
    ReadOnlyReason,
)
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService
from app.services.backup_archive import sanitize_server_properties_bytes
from app.services.file_explorer import (
    FileConflictError,
    FileExplorerError,
    FileForbiddenError,
    FileNotFoundOnDiskError,
    FileTooLargeError,
    FileUnsupportedMediaError,
    FileValidationError,
    build_content_disposition,
    bulk_delete_entries,
    create_directory,
    delete_entry,
    is_protected_server_properties,
    iter_zip_chunks,
    list_directory,
    read_text_file,
    rename_entry,
    resolve_download_target,
    resolve_server_root,
    save_uploaded_stream,
    validate_bulk_zip_targets,
    write_text_file,
)
from app.services.server_manager import ServerManager, ServerNotFoundError

router = APIRouter(prefix="/api/servers/{server_id}/files", tags=["files"])


def _get_settings(request: Request) -> Settings:
    return request.app.state.settings  # type: ignore[no-any-return]


def _get_server_manager(request: Request) -> ServerManager:
    return request.app.state.server_manager  # type: ignore[no-any-return]


def _get_audit(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


def _invalidate_disk_cache(request: Request, server_id: str) -> None:
    metrics = getattr(request.app.state, "server_metrics", None)
    if metrics is not None:
        metrics.invalidate_disk_size(server_id)


def _get_zip_semaphore(request: Request) -> asyncio.Semaphore:
    return request.app.state.file_zip_semaphore  # type: ignore[no-any-return]


def _validate_server_or_404(server_id: str) -> str:
    try:
        return validate_server_id(server_id)
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Server not found.",
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


async def _load_server_or_404(request: Request, clean_server_id: str) -> Server:
    manager = _get_server_manager(request)
    try:
        return await manager.get_server(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


def _resolve_read_only_state(server: Server) -> tuple[bool, ReadOnlyReason | None]:
    if server.active_operation != "none":
        return True, "server_busy"
    if server.runtime_state not in ("stopped", "crashed"):
        return True, "server_running"
    return False, None


def _require_stopped_for_write(server: Server) -> None:
    if server.active_operation != "none":
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=(
                f"Server is busy ({server.active_operation}). Wait until the operation finishes."
            ),
            error_code=ErrorCode.FILES_SERVER_BUSY,
            error_params={"operation": server.active_operation},
        )
    if server.runtime_state not in ("stopped", "crashed"):
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail="Files can only be modified while the server is stopped or crashed.",
            error_code=ErrorCode.FILES_SERVER_MUST_BE_STOPPED,
        )


async def _record_denied(
    request: Request,
    auth: AuthContext,
    server_id: str,
    *,
    action: str,
    target_path: str | None,
    detail: str,
) -> None:
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action=action,
        outcome="denied",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=server_id,
        target_type="file",
        target_id=target_path,
        target_label=target_path,
        summary=f"Denied file action ({action}): {detail}",
    )


def _http_exception_from_error(exc: Exception) -> AppHTTPException:
    if isinstance(exc, FileForbiddenError):
        return AppHTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail=str(exc),
            error_code=ErrorCode.FILES_FORBIDDEN,
        )
    if isinstance(exc, FileNotFoundOnDiskError):
        return AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.FILES_NOT_FOUND,
        )
    if isinstance(exc, FileConflictError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.FILES_CONFLICT,
        )
    if isinstance(exc, FileTooLargeError):
        return AppHTTPException(
            status_code=status.HTTP_413_CONTENT_TOO_LARGE,
            detail=str(exc),
            error_code=ErrorCode.FILES_TOO_LARGE,
        )
    if isinstance(exc, FileUnsupportedMediaError):
        return AppHTTPException(
            status_code=status.HTTP_415_UNSUPPORTED_MEDIA_TYPE,
            detail=str(exc),
            error_code=ErrorCode.FILES_UNSUPPORTED_MEDIA,
        )
    if isinstance(exc, (FileValidationError, PathSecurityError, FileExplorerError)):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.FILES_VALIDATION_ERROR,
        )
    return AppHTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unexpected file error.",
        error_code=ErrorCode.FILES_UNEXPECTED_ERROR,
    )


@router.get("", response_model=FileListResponse)
async def list_server_files(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    path: Annotated[str, Query(max_length=500)] = "",
) -> FileListResponse:
    """List files and subdirectories in a server folder."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    settings = _get_settings(request)
    read_only_mode, _ = _resolve_read_only_state(server)

    try:
        return await asyncio.to_thread(
            list_directory,
            settings.data_dir,
            clean_id,
            path,
            max_upload_bytes=settings.file_max_upload_bytes,
            read_only_mode=read_only_mode,
            runtime_state=server.runtime_state,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.list",
            target_path=path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc


@router.get("/content", response_model=FileContentResponse)
async def get_server_file_content(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    path: Annotated[str, Query(min_length=1, max_length=500)],
) -> FileContentResponse:
    """Read a UTF-8 text file (<= 1 MiB) for inline viewing or editing."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    settings = _get_settings(request)
    read_only_mode, read_only_reason = _resolve_read_only_state(server)

    try:
        return await asyncio.to_thread(
            read_text_file,
            settings.data_dir,
            clean_id,
            path,
            read_only_mode=read_only_mode,
            read_only_reason=read_only_reason,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.read",
            target_path=path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc


@router.put("/content", response_model=FileEntryOut)
async def update_server_file_content(
    server_id: str,
    payload: FileContentUpdateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> FileEntryOut:
    """Save edited UTF-8 text content (<= 1 MiB) while the server is stopped."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        entry = await asyncio.to_thread(
            write_text_file,
            settings.data_dir,
            clean_id,
            payload.path,
            payload.content,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.edited",
            target_path=payload.path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.edited",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="file",
        target_id=entry.path,
        target_label=entry.path,
        summary=f"Edited file '{entry.path}'",
        details={"path": entry.path, "size_bytes": entry.size_bytes},
    )
    return entry


@router.get("/download")
async def download_server_file_or_folder(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    path: Annotated[str, Query(max_length=500)] = "",
) -> Response:
    """Download a single file or stream a directory as a ZIP64 archive."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    settings = _get_settings(request)

    try:
        target, rel_posix, is_dir = await asyncio.to_thread(
            resolve_download_target,
            settings.data_dir,
            clean_id,
            path,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.downloaded",
            target_path=path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    if not is_dir:
        disposition = build_content_disposition(target.name)
        await _get_audit(request).record_from_request(
            request,
            category="files",
            action="file.downloaded",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            server_id=clean_id,
            target_type="file",
            target_id=rel_posix,
            target_label=rel_posix,
            summary=f"Downloaded file '{rel_posix}'",
            details={"path": rel_posix, "is_dir": False},
        )
        if is_protected_server_properties(rel_posix):
            sanitized = await asyncio.to_thread(
                lambda: sanitize_server_properties_bytes(target.read_bytes())
            )
            return Response(
                content=sanitized,
                media_type="application/octet-stream",
                headers={
                    "Content-Disposition": disposition,
                    "X-Content-Type-Options": "nosniff",
                    "Cache-Control": "no-store",
                },
            )
        return FileResponse(
            path=target,
            media_type="application/octet-stream",
            headers={
                "Content-Disposition": disposition,
                "X-Content-Type-Options": "nosniff",
                "Cache-Control": "no-store",
            },
        )

    zip_name = f"{Path(rel_posix).name}.zip" if rel_posix else f"{clean_id}-files.zip"
    disposition = build_content_disposition(zip_name)
    server_root = resolve_server_root(settings.data_dir, clean_id, create=False)

    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.downloaded",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="directory",
        target_id=rel_posix or "/",
        target_label=rel_posix or "Server Root",
        summary=f"Downloaded folder '{rel_posix or 'Server Root'}' as ZIP",
        details={"path": rel_posix, "is_dir": True},
    )

    stream = iter_zip_chunks(
        server_root,
        [(target, rel_posix, True)],
        strip_prefix=rel_posix,
        max_zip_bytes=settings.file_max_zip_download_bytes,
        semaphore=_get_zip_semaphore(request),
    )
    return StreamingResponse(
        stream,
        media_type="application/zip",
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/download-zip")
async def download_selected_as_zip(
    server_id: str,
    payload: FileBulkPathsRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> StreamingResponse:
    """Stream multiple selected files or directories as a single ZIP64 archive."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    settings = _get_settings(request)

    try:
        items = await asyncio.to_thread(
            validate_bulk_zip_targets,
            settings.data_dir,
            clean_id,
            payload.paths,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.downloaded",
            target_path=", ".join(payload.paths[:5]),
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    server_root = resolve_server_root(settings.data_dir, clean_id, create=False)
    disposition = build_content_disposition(f"{clean_id}-selection.zip")

    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.downloaded",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="selection",
        target_label=f"{len(items)} item(s)",
        summary=f"Downloaded {len(items)} selected item(s) as ZIP",
        details={"count": len(items), "paths": [rel for _, rel, _ in items[:20]]},
    )

    stream = iter_zip_chunks(
        server_root,
        items,
        strip_prefix="",
        max_zip_bytes=settings.file_max_zip_download_bytes,
        semaphore=_get_zip_semaphore(request),
    )
    return StreamingResponse(
        stream,
        media_type="application/zip",
        headers={
            "Content-Disposition": disposition,
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "no-store",
        },
    )


@router.post("/upload", response_model=FileEntryOut, status_code=status.HTTP_201_CREATED)
async def upload_server_file(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
    filename: Annotated[str, Query(min_length=1, max_length=255)],
    path: Annotated[str, Query(max_length=500)] = "",
    relative_path: Annotated[str | None, Query(max_length=500)] = None,
    overwrite: bool = False,
) -> FileEntryOut:
    """Stream a raw file upload atomically into a stopped server's directory."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        entry = await save_uploaded_stream(
            request,
            settings.data_dir,
            clean_id,
            parent_path=path,
            filename=filename,
            relative_path=relative_path,
            overwrite=overwrite,
            max_upload_bytes=settings.file_max_upload_bytes,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.uploaded",
            target_path=relative_path or filename,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.uploaded",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="file",
        target_id=entry.path,
        target_label=entry.path,
        summary=f"Uploaded file '{entry.path}'",
        details={"path": entry.path, "size_bytes": entry.size_bytes, "overwrite": overwrite},
    )
    return entry


@router.post("/mkdir", response_model=FileEntryOut, status_code=status.HTTP_201_CREATED)
async def create_server_directory(
    server_id: str,
    payload: FileMkdirRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> FileEntryOut:
    """Create a new subdirectory while the server is stopped."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        entry = await asyncio.to_thread(
            create_directory,
            settings.data_dir,
            clean_id,
            payload.path,
            payload.name,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.directory_created",
            target_path=f"{payload.path}/{payload.name}".strip("/"),
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.directory_created",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="directory",
        target_id=entry.path,
        target_label=entry.path,
        summary=f"Created directory '{entry.path}'",
        details={"path": entry.path},
    )
    return entry


@router.post("/rename", response_model=FileEntryOut)
async def rename_server_file_or_folder(
    server_id: str,
    payload: FileRenameRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> FileEntryOut:
    """Rename a file or directory within its parent folder while the server is stopped."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        entry = await asyncio.to_thread(
            rename_entry,
            settings.data_dir,
            clean_id,
            payload.path,
            payload.new_name,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.renamed",
            target_path=payload.path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.renamed",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="directory" if entry.is_dir else "file",
        target_id=entry.path,
        target_label=entry.path,
        summary=f"Renamed '{payload.path}' to '{entry.path}'",
        details={"from_path": payload.path, "to_path": entry.path},
    )
    return entry


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def delete_server_file_or_folder(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
    path: Annotated[str, Query(min_length=1, max_length=500)],
) -> Response:
    """Delete a file or directory while the server is stopped."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        deleted_path = await asyncio.to_thread(
            delete_entry,
            settings.data_dir,
            clean_id,
            path,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.deleted",
            target_path=path,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.deleted",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="file",
        target_id=deleted_path,
        target_label=deleted_path,
        summary=f"Deleted '{deleted_path}'",
        details={"path": deleted_path},
    )
    return Response(status_code=status.HTTP_204_NO_CONTENT)


@router.post("/bulk-delete", response_model=FileBulkDeleteResponse)
async def bulk_delete_server_files(
    server_id: str,
    payload: FileBulkPathsRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> FileBulkDeleteResponse:
    """Delete multiple selected files or directories while the server is stopped."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    _require_stopped_for_write(server)
    settings = _get_settings(request)

    try:
        deleted_paths = await asyncio.to_thread(
            bulk_delete_entries,
            settings.data_dir,
            clean_id,
            payload.paths,
        )
    except (FileForbiddenError, PathSecurityError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="file.bulk_deleted",
            target_path=", ".join(payload.paths[:5]),
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except FileExplorerError as exc:
        raise _http_exception_from_error(exc) from exc

    _invalidate_disk_cache(request, clean_id)
    await _get_audit(request).record_from_request(
        request,
        category="files",
        action="file.bulk_deleted",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="selection",
        target_label=f"{len(deleted_paths)} item(s)",
        summary=f"Bulk deleted {len(deleted_paths)} item(s)",
        details={"count": len(deleted_paths), "paths": deleted_paths[:20]},
    )
    return FileBulkDeleteResponse(deleted_count=len(deleted_paths), deleted_paths=deleted_paths)
