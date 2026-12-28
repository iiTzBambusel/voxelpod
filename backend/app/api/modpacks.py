"""Modpack Hub search, detail, and deployment API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Query, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.errors import AppHTTPException, ErrorCode
from app.providers.base import ModpackPlatform
from app.schemas.modpack import (
    ModpackDeployRequest,
    ModpackDetailResponse,
    ModpackSearchResponse,
    ModpackSort,
)
from app.schemas.server import ServerOut
from app.security.crypto import SecretCipher
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.services.audit import AuditService
from app.services.modpacks import (
    ModpackApiKeyMissingError,
    ModpackAuthError,
    ModpackHubService,
    ModpackNotFoundError,
    ModpackUpstreamError,
    ModpackValidationError,
)
from app.services.ports import PortConflictError
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, get_encrypted_secret
from app.services.server_manager import (
    ServerConflictError,
    ServerManager,
    ServerOperationError,
)

router = APIRouter(prefix="/api/modpacks", tags=["modpacks"])


async def _get_cf_api_key(request: Request) -> str | None:
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    async with session_factory() as db:
        return await get_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET)


@router.get("/search", response_model=ModpackSearchResponse)
async def search_modpacks(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    platform: ModpackPlatform = "modrinth",
    query: Annotated[str, Query(max_length=120)] = "",
    mc_version: Annotated[str | None, Query(max_length=32)] = None,
    loader: Annotated[str | None, Query(max_length=32)] = None,
    sort: ModpackSort = "downloads",
    page: Annotated[int, Query(ge=1, le=500)] = 1,
    page_size: Annotated[int, Query(ge=1, le=24)] = 12,
) -> ModpackSearchResponse:
    """Search modpacks across Modrinth, CurseForge, or FTB."""
    hub: ModpackHubService = request.app.state.modpack_hub
    cf_api_key: str | None = None
    if platform == "curseforge":
        cf_api_key = await _get_cf_api_key(request)
        if not cf_api_key:
            return ModpackSearchResponse(
                platform="curseforge",
                items=[],
                total=0,
                page=page,
                page_size=page_size,
                total_pages=1,
                curseforge_configured=False,
            )

    try:
        return await hub.search(
            platform=platform,
            query=query,
            mc_version=mc_version,
            loader=loader,
            sort=sort,
            page=page,
            page_size=page_size,
            cf_api_key=cf_api_key,
        )
    except ModpackAuthError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_AUTH_FAILED,
        ) from exc
    except ModpackValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_VALIDATION_ERROR,
        ) from exc
    except ModpackUpstreamError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_UPSTREAM_ERROR,
        ) from exc


@router.get("/{platform}/{project_id}", response_model=ModpackDetailResponse)
async def get_modpack_detail(
    request: Request,
    platform: ModpackPlatform,
    project_id: str,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ModpackDetailResponse:
    """Fetch modpack metadata and available versions for deployment or updating."""
    hub: ModpackHubService = request.app.state.modpack_hub
    cf_api_key: str | None = None
    if platform == "curseforge":
        cf_api_key = await _get_cf_api_key(request)

    try:
        return await hub.get_detail(platform, project_id, cf_api_key=cf_api_key)
    except ModpackApiKeyMissingError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_API_KEY_MISSING,
        ) from exc
    except ModpackAuthError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_AUTH_FAILED,
        ) from exc
    except ModpackValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_VALIDATION_ERROR,
        ) from exc
    except ModpackNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_NOT_FOUND,
        ) from exc
    except ModpackUpstreamError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_502_BAD_GATEWAY,
            detail=str(exc),
            error_code=ErrorCode.MODPACKS_UPSTREAM_ERROR,
        ) from exc


@router.post(
    "/deploy",
    response_model=ServerOut,
    status_code=status.HTTP_201_CREATED,
    dependencies=[Depends(require_csrf)],
)
async def deploy_modpack(
    request: Request,
    payload: ModpackDeployRequest,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerOut:
    """Create and provision an isolated Minecraft server container from a modpack."""
    manager: ServerManager = request.app.state.server_manager
    try:
        server = await manager.create_modpack_server(payload)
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
    except ServerOperationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_400_BAD_REQUEST,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_OPERATION_FAILED,
        ) from exc
    audit_service: AuditService = request.app.state.audit_service
    await audit_service.record_from_request(
        request,
        category="server",
        action="modpack.deployed",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server.id,
        target_type="server",
        target_id=server.id,
        target_label=server.name,
        summary=f"Deployed modpack server '{server.name}' ({payload.platform})",
        details={
            "platform": payload.platform,
            "project_id": payload.project_id,
            "version_id": payload.version_id,
        },
    )
    return ServerOut.model_validate(server)
