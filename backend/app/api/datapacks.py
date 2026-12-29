"""REST API endpoints for per-server world datapack browsing, dependencies, and management."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import AppHTTPException, ErrorCode
from app.models.secret import AppSecret
from app.models.server import Server
from app.schemas.datapacks import (
    DatapackDetailResponse,
    DatapackInstallRequest,
    DatapackInstallResponse,
    DatapackPlanRequest,
    DatapackPlanResponse,
    DatapackPlatform,
    DatapackSearchResponse,
    DatapackSort,
    DatapackToggleRequest,
    DatapackUpdateCheckResponse,
    DatapackUpdateRequest,
    InstalledDatapackOut,
    ServerDatapacksListResponse,
)
from app.security.crypto import SecretCipher
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService
from app.services.datapacks_catalog import (
    DatapacksApiKeyMissingError,
    DatapacksAuthError,
    DatapacksDependencyLimitError,
    DatapacksNotFoundError,
    DatapacksUpstreamError,
    DatapacksValidationError,
)
from app.services.datapacks_manager import (
    DatapacksConflictError,
    DatapacksDependentsError,
    DatapacksDistributionBlockedError,
    DatapacksDownloadFailedError,
    DatapacksInsufficientSpaceError,
    DatapacksInvalidWorldError,
    DatapacksManager,
    DatapacksNotFoundOnServerError,
    DatapacksServerBusyError,
    DatapacksServerMustBeStoppedError,
    DatapacksValidationRequestError,
    DatapacksVersionUnresolvedError,
)
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, get_encrypted_secret
from app.services.server_manager import ServerManager, ServerNotFoundError

router = APIRouter(prefix="/api/servers/{server_id}/datapacks", tags=["datapacks"])


def _get_server_manager(request: Request) -> ServerManager:
    return request.app.state.server_manager  # type: ignore[no-any-return]


def _get_datapacks_manager(request: Request) -> DatapacksManager:
    return request.app.state.datapacks_manager  # type: ignore[no-any-return]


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
        category="datapacks",
        action=action,
        outcome="denied",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=server_id,
        target_type="datapack",
        target_id=target_id,
        summary=detail,
    )


def _raise_http_for_error(exc: Exception) -> AppHTTPException:
    if isinstance(exc, DatapacksVersionUnresolvedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_VERSION_UNRESOLVED,
        )
    if isinstance(exc, DatapacksInvalidWorldError):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_INVALID_WORLD,
        )
    if isinstance(exc, DatapacksServerBusyError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_SERVER_BUSY,
        )
    if isinstance(exc, DatapacksServerMustBeStoppedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_SERVER_MUST_BE_STOPPED,
        )
    if isinstance(exc, DatapacksConflictError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_CONFLICT,
        )
    if isinstance(exc, DatapacksDependentsError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_DEPENDENTS_PRESENT,
            error_params={"count": len(exc.dependents)},
        )
    if isinstance(exc, DatapacksDistributionBlockedError):
        return AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_DISTRIBUTION_BLOCKED,
        )
    if isinstance(exc, DatapacksInsufficientSpaceError):
        return AppHTTPException(
            status_code=status.HTTP_507_INSUFFICIENT_STORAGE,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_INSUFFICIENT_SPACE,
        )
    if isinstance(exc, DatapacksDownloadFailedError):
        return AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_DOWNLOAD_FAILED,
        )
    if isinstance(exc, DatapacksApiKeyMissingError):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_API_KEY_MISSING,
        )
    if isinstance(exc, DatapacksAuthError):
        return AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_AUTH_FAILED,
        )
    if isinstance(exc, DatapacksDependencyLimitError):
        return AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_DEPENDENCY_LIMIT,
        )
    if isinstance(exc, (DatapacksValidationError, DatapacksValidationRequestError)):
        return AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_VALIDATION_ERROR,
        )
    if isinstance(exc, (DatapacksNotFoundError, DatapacksNotFoundOnServerError)):
        return AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_NOT_FOUND,
        )
    if isinstance(exc, DatapacksUpstreamError):
        return AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.DATAPACKS_UPSTREAM_ERROR,
        )
    return AppHTTPException(
        status_code=status.HTTP_500_INTERNAL_SERVER_ERROR,
        detail="Unexpected datapack operation failure.",
        error_code=ErrorCode.DATAPACKS_UPSTREAM_ERROR,
    )


@router.get("", response_model=ServerDatapacksListResponse)
async def list_server_datapacks(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerDatapacksListResponse:
    """List installed managed and unmanaged datapacks for the server's active world."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_configured = await _has_cf_api_key(request)
    try:
        return await _get_datapacks_manager(request).list_datapacks(
            server,
            curseforge_configured=cf_configured,
        )
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc


@router.get("/search", response_model=DatapackSearchResponse)
async def search_server_datapacks(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    platform: Annotated[DatapackPlatform, Query()] = "modrinth",
    query: Annotated[str, Query(max_length=120)] = "",
    sort: Annotated[DatapackSort, Query()] = "downloads",
    page: Annotated[int, Query(ge=1, le=50)] = 1,
    page_size: Annotated[int, Query(ge=1, le=24)] = 12,
) -> DatapackSearchResponse:
    """Search compatible datapacks for the server's resolved Minecraft version."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request)
    try:
        return await _get_datapacks_manager(request).search_datapacks(
            server,
            platform=platform,
            query=query,
            sort=sort,
            page=page,
            page_size=page_size,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc


@router.get("/{platform}/{project_id}", response_model=DatapackDetailResponse)
async def get_server_datapack_detail(
    server_id: str,
    platform: DatapackPlatform,
    project_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> DatapackDetailResponse:
    """Fetch datapack metadata and compatible versions for this server."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if platform == "curseforge" else None
    try:
        return await _get_datapacks_manager(request).get_datapack_detail(
            server,
            platform=platform,
            project_id=project_id,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc


@router.post("/plan", response_model=DatapackPlanResponse)
async def plan_server_datapack_install(
    server_id: str,
    body: DatapackPlanRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> DatapackPlanResponse:
    """Preview an install/update plan including required datapack dependencies."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if body.platform == "curseforge" else None
    try:
        return await _get_datapacks_manager(request).plan_install(
            server,
            platform=body.platform,
            project_id=body.project_id,
            version_id=body.version_id,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc


@router.post(
    "/install",
    response_model=DatapackInstallResponse,
    status_code=status.HTTP_201_CREATED,
)
async def install_server_datapack(
    server_id: str,
    body: DatapackInstallRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> DatapackInstallResponse:
    """Install a datapack and its required datapack dependencies into <level-name>/datapacks/."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request) if body.platform == "curseforge" else None
    try:
        result = await _get_datapacks_manager(request).install_datapack(
            clean_id,
            platform=body.platform,
            project_id=body.project_id,
            version_id=body.version_id,
            cf_api_key=cf_key,
        )
    except (
        DatapacksServerMustBeStoppedError,
        DatapacksServerBusyError,
        DatapacksDistributionBlockedError,
    ) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="datapacks.action_denied",
            target_id=body.project_id,
            detail=str(exc),
        )
        raise _raise_http_for_error(exc) from exc
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc

    names = ", ".join(item.name for item in result.installed)
    await _get_audit(request).record_from_request(
        request,
        category="datapacks",
        action="datapacks.installed",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="datapack",
        target_id=result.installed[0].id if result.installed else body.project_id,
        target_label=names or body.project_id,
        summary=f"Installed datapack(s): {names or body.project_id}.",
        details={
            "platform": body.platform,
            "project_id": body.project_id,
            "count": len(result.installed),
        },
    )
    return result


@router.post("/check-updates", response_model=DatapackUpdateCheckResponse)
async def check_server_datapack_updates(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> DatapackUpdateCheckResponse:
    """Manually check for compatible updates of managed datapacks in the active world."""
    clean_id = _validate_server_or_404(server_id)
    server = await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request)
    try:
        return await _get_datapacks_manager(request).check_updates(
            server,
            cf_api_key=cf_key,
        )
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc


@router.post("/{datapack_id}/update", response_model=InstalledDatapackOut)
async def update_server_datapack(
    server_id: str,
    datapack_id: str,
    body: DatapackUpdateRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> InstalledDatapackOut:
    """Update a single managed datapack."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    cf_key = await _get_cf_api_key(request)
    try:
        updated = await _get_datapacks_manager(request).update_datapack(
            clean_id,
            datapack_id=datapack_id,
            version_id=body.version_id,
            cf_api_key=cf_key,
        )
    except (
        DatapacksServerMustBeStoppedError,
        DatapacksServerBusyError,
        DatapacksDistributionBlockedError,
    ) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="datapacks.action_denied",
            target_id=datapack_id,
            detail=str(exc),
        )
        raise _raise_http_for_error(exc) from exc
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc

    await _get_audit(request).record_from_request(
        request,
        category="datapacks",
        action="datapacks.updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="datapack",
        target_id=updated.id,
        target_label=updated.name,
        summary=f"Updated datapack '{updated.name}' to {updated.version_name}.",
    )
    return updated


@router.patch("/toggle", response_model=InstalledDatapackOut)
async def toggle_server_datapack(
    server_id: str,
    body: DatapackToggleRequest,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
) -> InstalledDatapackOut:
    """Enable or disable a managed or unmanaged .zip datapack."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    try:
        toggled = await _get_datapacks_manager(request).toggle_datapack(
            clean_id,
            datapack_id=body.datapack_id,
            filename=body.filename,
            enabled=body.enabled,
            force=body.force,
        )
    except (DatapacksServerMustBeStoppedError, DatapacksServerBusyError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="datapacks.action_denied",
            target_id=body.datapack_id or body.filename,
            detail=str(exc),
        )
        raise _raise_http_for_error(exc) from exc
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc

    state_label = "enabled" if toggled.enabled else "disabled"
    await _get_audit(request).record_from_request(
        request,
        category="datapacks",
        action="datapacks.toggled",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="datapack",
        target_id=toggled.id or toggled.filename,
        target_label=toggled.name,
        summary=f"Datapack '{toggled.name}' {state_label}.",
    )
    return toggled


@router.delete("", status_code=status.HTTP_204_NO_CONTENT)
async def remove_server_datapack(
    server_id: str,
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
    _csrf: Annotated[None, Depends(require_csrf)],
    datapack_id: Annotated[str | None, Query()] = None,
    filename: Annotated[str | None, Query()] = None,
    force: Annotated[bool, Query()] = False,
) -> None:
    """Remove a managed datapack, unmanaged .zip archive, or unmanaged directory."""
    clean_id = _validate_server_or_404(server_id)
    await _load_server_or_404(request, clean_id)
    try:
        removed_label = await _get_datapacks_manager(request).remove_datapack(
            clean_id,
            datapack_id=datapack_id,
            filename=filename,
            force=force,
        )
    except (DatapacksServerMustBeStoppedError, DatapacksServerBusyError) as exc:
        await _record_denied(
            request,
            auth,
            clean_id,
            action="datapacks.action_denied",
            target_id=datapack_id or filename,
            detail=str(exc),
        )
        raise _raise_http_for_error(exc) from exc
    except Exception as exc:
        raise _raise_http_for_error(exc) from exc

    await _get_audit(request).record_from_request(
        request,
        category="datapacks",
        action="datapacks.removed",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        server_id=clean_id,
        target_type="datapack",
        target_id=datapack_id or filename,
        target_label=removed_label,
        summary=f"Removed datapack '{removed_label}'.",
    )
