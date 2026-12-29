"""REST API endpoints for per-server mod browsing, dependencies, updates, and management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import AppHTTPException, ErrorCode
from app.models.secret import AppSecret
from app.models.server import Server
from app.schemas.mods import (
    InstalledModOut,
    ModDetailResponse,
    ModInstallRequest,
    ModInstallResponse,
    ModPlanRequest,
    ModPlanResponse,
    ModPlatform,
    ModSearchResponse,
    ModSort,
    ModToggleRequest,
    ModUpdateCheckResponse,
    ModUpdateRequest,
    ServerModsListResponse,
)
from app.security.crypto import SecretCipher
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService
from app.services.mods_catalog import (
    ModsApiKeyMissingError,
    ModsAuthError,
    ModsDependencyLimitError,
    ModsNotFoundError,
    ModsUpstreamError,
    ModsValidationError,
)
from app.services.mods_manager import (
    ModsConflictError,
    ModsDependentsError,
    ModsDistributionBlockedError,
    ModsDownloadFailedError,
    ModsIneligibleError,
    ModsInsufficientSpaceError,
    ModsManager,
    ModsNotFoundOnServerError,
    ModsServerBusyError,
    ModsServerMustBeStoppedError,
    ModsVersionUnresolvedError,
)
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, get_encrypted_secret
from app.services.server_manager import ServerManager, ServerNotFoundError

router = APIRouter(prefix="/api/servers/{server_id}/mods", tags=["mods"])


def _get_server_manager(request: Request) -> ServerManager:
    return request.app.state.server_manager  # type: ignore[no-any-return]


def _get_mods_manager(request: Request) -> ModsManager:
    return request.app.state.mods_manager  # type: ignore[no-any-return]


def _get_audit(request: Request) -> AuditService:
    return request.app.state.audit_service  # type: ignore[no-any-return]


async def _get_cf_api_key(request: Request) -> str | None:
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    async with session_factory() as db:
        return await get_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET)


async def _has_cf_api_key(request: Request) -> bool:
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        return (await db.get(AppSecret, CURSEFORGE_API_KEY_SECRET)) is not None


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
    try:
        return await _get_server_manager(request).get_server(clean_server_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc


async def _record_denied(
    request: Request,
    auth: AuthContext,
    server_id: str,
    *,
    action: str,
    target_id: str | None,
    detail: str,
) -> None:
    await _get_audit(request).record_from_request(
        request,
        category="mods",
        action=action,
        outcome="denied",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=server_id,
        target_type="mod",
        target_id=target_id,
        target_label=target_id,
        summary=f"Denied mod action ({action}): {detail}",
    )


def _http_exception_from_error(exc: Exception) -> AppHTTPException:
    if isinstance(exc, ModsIneligibleError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_INELIGIBLE_SERVER,
        )
    if isinstance(exc, ModsVersionUnresolvedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_VERSION_UNRESOLVED,
        )
    if isinstance(exc, ModsServerBusyError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_SERVER_BUSY,
        )
    if isinstance(exc, ModsServerMustBeStoppedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_SERVER_MUST_BE_STOPPED,
        )
    if isinstance(exc, ModsDependentsError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_DEPENDENTS_PRESENT,
            error_params={"count": len(exc.dependents)},
        )
    if isinstance(exc, ModsConflictError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_CONFLICT,
        )
    if isinstance(exc, ModsNotFoundOnServerError | ModsNotFoundError):
        return AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.MODS_NOT_FOUND,
        )
    if isinstance(exc, ModsApiKeyMissingError):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.MODS_API_KEY_MISSING,
        )
    if isinstance(exc, ModsAuthError):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.MODS_AUTH_FAILED,
        )
    if isinstance(exc, ModsDistributionBlockedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.MODS_DISTRIBUTION_BLOCKED,
        )
    if isinstance(exc, ModsDependencyLimitError):
        return AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.MODS_DEPENDENCY_LIMIT,
        )
    if isinstance(exc, ModsInsufficientSpaceError):
        return AppHTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=str(exc),
            error_code=ErrorCode.MODS_INSUFFICIENT_SPACE,
        )
    if isinstance(exc, ModsDownloadFailedError):
        return AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.MODS_DOWNLOAD_FAILED,
        )
    if isinstance(exc, ModsValidationError):
        return AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.MODS_VALIDATION_ERROR,
        )
    if isinstance(exc, ModsUpstreamError):
        return AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.MODS_UPSTREAM_ERROR,
        )
    return AppHTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail=str(exc),
        error_code=ErrorCode.MODS_UPSTREAM_ERROR,
    )


@router.get("", response_model=ServerModsListResponse)
async def list_server_mods(
    request: Request,
    server_id: str,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerModsListResponse:
    """List managed and unmanaged mods for a server after live disk reconciliation."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_configured = await _has_cf_api_key(request)
    return await _get_mods_manager(request).list_mods(
        server,
        curseforge_configured=cf_configured,
    )


@router.get("/search", response_model=ModSearchResponse)
async def search_server_mods(
    request: Request,
    server_id: str,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    platform: ModPlatform = "modrinth",
    query: Annotated[str, Query(max_length=120)] = "",
    sort: ModSort = "downloads",
    include_client_only: bool = False,
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=24)] = 12,
) -> ModSearchResponse:
    """Search compatible mods for this server's loader and resolved Minecraft version."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if platform == "curseforge" else None
    try:
        return await _get_mods_manager(request).search_for_server(
            server,
            platform=platform,
            query=query,
            sort=sort,
            include_client_only=include_client_only,
            page=page,
            page_size=page_size,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc


@router.get("/{platform}/{project_id}", response_model=ModDetailResponse)
async def get_server_mod_detail(
    request: Request,
    server_id: str,
    platform: ModPlatform,
    project_id: str,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ModDetailResponse:
    """Fetch mod details and compatible versions for this server."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if platform == "curseforge" else None
    try:
        return await _get_mods_manager(request).get_detail_for_server(
            server,
            platform=platform,
            project_id=project_id,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc


@router.post(
    "/plan",
    response_model=ModPlanResponse,
    dependencies=[Depends(require_csrf)],
)
async def plan_server_mod_install(
    request: Request,
    server_id: str,
    payload: ModPlanRequest,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ModPlanResponse:
    """Resolve required dependencies and optional/incompatible hints before install/update."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if payload.platform == "curseforge" else None
    try:
        return await _get_mods_manager(request).plan_install(
            server,
            platform=payload.platform,
            project_id=payload.project_id,
            version_id=payload.version_id,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc


@router.post(
    "/install",
    response_model=ModInstallResponse,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def install_server_mod(
    request: Request,
    server_id: str,
    payload: ModInstallRequest,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> ModInstallResponse:
    """Download, verify, and atomically install a mod and its missing required dependencies."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if payload.platform == "curseforge" else None
    try:
        result = await _get_mods_manager(request).install_mod(
            server,
            platform=payload.platform,
            project_id=payload.project_id,
            version_id=payload.version_id,
            cf_api_key=cf_key,
        )
    except (ModsServerBusyError, ModsServerMustBeStoppedError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="mods.action_denied",
            target_id=f"{payload.platform}:{payload.project_id}",
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc

    primary = result.installed[0] if result.installed else None
    await _get_audit(request).record_from_request(
        request,
        category="mods",
        action="mods.installed",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="mod",
        target_id=primary.id if primary else payload.project_id,
        target_label=primary.name if primary else payload.project_id,
        summary=f"Installed {len(result.installed)} mod file(s) from {payload.platform}",
        details={
            "platform": payload.platform,
            "project_id": payload.project_id,
            "installed_count": len(result.installed),
            "skipped_dependencies": len(result.skipped_dependencies),
        },
    )
    return result


@router.post(
    "/check-updates",
    response_model=ModUpdateCheckResponse,
    dependencies=[Depends(require_csrf)],
)
async def check_server_mod_updates(
    request: Request,
    server_id: str,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ModUpdateCheckResponse:
    """Check for available updates across all managed mods of this server."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request)
    try:
        return await _get_mods_manager(request).check_updates(
            server,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc


@router.post(
    "/{mod_id}/update",
    response_model=InstalledModOut,
    dependencies=[Depends(require_csrf)],
)
async def update_server_mod(
    request: Request,
    server_id: str,
    mod_id: str,
    payload: ModUpdateRequest,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> InstalledModOut:
    """Update a single managed mod (and any new required dependencies)."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request)
    try:
        updated = await _get_mods_manager(request).update_mod(
            server,
            mod_id=mod_id,
            version_id=payload.version_id,
            cf_api_key=cf_key,
        )
    except (ModsServerBusyError, ModsServerMustBeStoppedError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="mods.action_denied",
            target_id=mod_id,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc

    await _get_audit(request).record_from_request(
        request,
        category="mods",
        action="mods.updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="mod",
        target_id=updated.id,
        target_label=updated.name,
        summary=f"Updated mod '{updated.name}' to {updated.version_name}",
        details={
            "platform": updated.platform,
            "version_id": updated.version_id,
            "version_name": updated.version_name,
        },
    )
    return updated


@router.patch(
    "/toggle",
    response_model=InstalledModOut,
    dependencies=[Depends(require_csrf)],
)
async def toggle_server_mod(
    request: Request,
    server_id: str,
    payload: ModToggleRequest,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> InstalledModOut:
    """Enable or disable a managed or unmanaged mod (.jar <-> .jar.disabled)."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    try:
        updated = await _get_mods_manager(request).toggle_mod(
            server,
            mod_id=payload.mod_id,
            filename=payload.filename,
            enabled=payload.enabled,
            force=payload.force,
        )
    except (ModsServerBusyError, ModsServerMustBeStoppedError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="mods.action_denied",
            target_id=payload.mod_id or payload.filename,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc

    await _get_audit(request).record_from_request(
        request,
        category="mods",
        action="mods.toggled",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="mod",
        target_id=updated.id or updated.filename,
        target_label=updated.name,
        summary=f"{'Enabled' if payload.enabled else 'Disabled'} mod '{updated.name}'",
        details={"enabled": payload.enabled, "kind": updated.kind, "force": payload.force},
    )
    return updated


@router.delete(
    "",
    status_code=status.HTTP_204_NO_CONTENT,
    dependencies=[Depends(require_csrf)],
)
async def remove_server_mod(
    request: Request,
    server_id: str,
    auth: Annotated[AuthContext, Depends(require_auth)],
    mod_id: Annotated[str | None, Query(max_length=48)] = None,
    filename: Annotated[str | None, Query(max_length=255)] = None,
    force: bool = False,
) -> None:
    """Delete a managed or unmanaged mod file from servers/<id>/mods/."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    try:
        removed_name = await _get_mods_manager(request).remove_mod(
            server,
            mod_id=mod_id,
            filename=filename,
            force=force,
        )
    except (ModsServerBusyError, ModsServerMustBeStoppedError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="mods.action_denied",
            target_id=mod_id or filename,
            detail=str(exc),
        )
        raise _http_exception_from_error(exc) from exc
    except Exception as exc:
        raise _http_exception_from_error(exc) from exc

    await _get_audit(request).record_from_request(
        request,
        category="mods",
        action="mods.removed",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="mod",
        target_id=mod_id or filename,
        target_label=removed_name,
        summary=f"Removed mod '{removed_name}'",
        details={"force": force},
    )
