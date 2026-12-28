"""Minecraft player management and avatar proxy API endpoints."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Annotated

from fastapi import APIRouter, Depends, Request, Response, status

from app.errors import AppHTTPException, ErrorCode
from app.schemas.player import (
    PlayerActionResponse,
    PlayerReasonRequest,
    PlayerTargetRequest,
    ServerPlayersResponse,
    WhitelistToggleRequest,
    normalize_mc_uuid,
)
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.security.paths import PathSecurityError, validate_server_id
from app.services.audit import AuditService
from app.services.mojang import MojangProfileService
from app.services.players import (
    PlayerManager,
    PlayerNotFoundError,
    PlayerUpstreamError,
    PlayerValidationError,
)
from app.services.server_manager import (
    ServerConflictError,
    ServerNotFoundError,
    ServerOperationError,
)

router = APIRouter(tags=["players"])


def _get_player_manager(request: Request) -> PlayerManager:
    return request.app.state.player_manager  # type: ignore[no-any-return]


def _get_mojang_service(request: Request) -> MojangProfileService:
    return request.app.state.mojang_service  # type: ignore[no-any-return]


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


async def _run_player_action(
    server_id: str,
    action: Callable[[str], Awaitable[PlayerActionResponse]],
) -> PlayerActionResponse:
    clean_id = _validate_server_or_404(server_id)
    try:
        return await action(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except (PlayerNotFoundError, PathSecurityError) as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.PLAYERS_NOT_FOUND,
        ) from exc
    except ServerConflictError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_409_CONFLICT,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_CONFLICT,
        ) from exc
    except PlayerValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.PLAYERS_VALIDATION_ERROR,
        ) from exc
    except (ServerOperationError, PlayerUpstreamError) as exc:
        raise AppHTTPException(
            status_code=status.HTTP_503_SERVICE_UNAVAILABLE,
            detail=str(exc),
            error_code=ErrorCode.PLAYERS_UPSTREAM_ERROR,
        ) from exc


@router.get("/api/servers/{server_id}/players", response_model=ServerPlayersResponse)
async def get_server_players(
    server_id: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> ServerPlayersResponse:
    """Return merged online/saved player list and whitelist status for a server."""
    clean_id = _validate_server_or_404(server_id)
    manager = _get_player_manager(request)
    try:
        return await manager.get_players(clean_id)
    except ServerNotFoundError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.SERVERS_NOT_FOUND,
        ) from exc
    except PathSecurityError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail=str(exc),
            error_code=ErrorCode.PLAYERS_NOT_FOUND,
        ) from exc
    except PlayerValidationError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
            error_code=ErrorCode.PLAYERS_VALIDATION_ERROR,
        ) from exc


@router.post("/api/servers/{server_id}/players/kick", response_model=PlayerActionResponse)
async def kick_player(
    server_id: str,
    payload: PlayerReasonRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Kick an online player via live RCON."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.kick_player(sid, payload.username, payload.reason),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.kick",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_label=payload.username,
        summary=f"Kicked player '{payload.username}'",
        details={"mode": result.mode, "has_reason": bool(payload.reason)},
    )
    return result


@router.post("/api/servers/{server_id}/players/ban", response_model=PlayerActionResponse)
async def ban_player(
    server_id: str,
    payload: PlayerReasonRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Ban a player via live RCON or offline banned-players.json."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.ban_player(sid, payload.username, payload.reason),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.ban",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_label=payload.username,
        summary=f"Banned player '{payload.username}'",
        details={"mode": result.mode, "has_reason": bool(payload.reason)},
    )
    return result


@router.post("/api/servers/{server_id}/players/unban", response_model=PlayerActionResponse)
async def unban_player(
    server_id: str,
    payload: PlayerTargetRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Unban a player via live RCON or offline banned-players.json."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.unban_player(sid, payload.username, payload.uuid),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.unban",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_id=payload.uuid,
        target_label=payload.username,
        summary=f"Unbanned player '{payload.username}'",
        details={"mode": result.mode},
    )
    return result


@router.post("/api/servers/{server_id}/players/op", response_model=PlayerActionResponse)
async def op_player(
    server_id: str,
    payload: PlayerTargetRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Grant operator status via live RCON or offline ops.json."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.op_player(sid, payload.username),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.op",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_label=payload.username,
        summary=f"Granted operator status to '{payload.username}'",
        details={"mode": result.mode},
    )
    return result


@router.post("/api/servers/{server_id}/players/deop", response_model=PlayerActionResponse)
async def deop_player(
    server_id: str,
    payload: PlayerTargetRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Revoke operator status via live RCON or offline ops.json."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.deop_player(sid, payload.username, payload.uuid),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.deop",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_id=payload.uuid,
        target_label=payload.username,
        summary=f"Revoked operator status from '{payload.username}'",
        details={"mode": result.mode},
    )
    return result


@router.post(
    "/api/servers/{server_id}/players/whitelist/add",
    response_model=PlayerActionResponse,
)
async def whitelist_add_player(
    server_id: str,
    payload: PlayerTargetRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Add a player to the server whitelist."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.whitelist_add(sid, payload.username),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.whitelist_add",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_label=payload.username,
        summary=f"Added '{payload.username}' to whitelist",
        details={"mode": result.mode},
    )
    return result


@router.post(
    "/api/servers/{server_id}/players/whitelist/remove",
    response_model=PlayerActionResponse,
)
async def whitelist_remove_player(
    server_id: str,
    payload: PlayerTargetRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Remove a player from the server whitelist."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.whitelist_remove(sid, payload.username, payload.uuid),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.whitelist_remove",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_id=payload.uuid,
        target_label=payload.username,
        summary=f"Removed '{payload.username}' from whitelist",
        details={"mode": result.mode},
    )
    return result


@router.put("/api/servers/{server_id}/players/whitelist", response_model=PlayerActionResponse)
async def toggle_whitelist(
    server_id: str,
    payload: WhitelistToggleRequest,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_csrf)],
) -> PlayerActionResponse:
    """Enable or disable the server whitelist."""
    manager = _get_player_manager(request)
    result = await _run_player_action(
        server_id,
        lambda sid: manager.set_whitelist_enabled(sid, payload.enabled),
    )
    await _get_audit(request).record_from_request(
        request,
        category="player",
        action="player.whitelist_toggle",
        outcome="success",
        actor_type="user",
        actor_id=_auth.user.id,
        actor_name=_auth.user.username,
        server_id=server_id,
        target_type="player",
        target_label="whitelist",
        summary=f"{'Enabled' if payload.enabled else 'Disabled'} server whitelist",
        details={"enabled": payload.enabled, "mode": result.mode},
    )
    return result


@router.get("/api/players/avatar/{player_uuid}")
async def get_player_avatar(
    player_uuid: str,
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> Response:
    """Proxy and cache a player's official Mojang skin PNG for client-side head cropping."""
    try:
        clean_uuid = normalize_mc_uuid(player_uuid)
    except ValueError as exc:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Player avatar not found.",
            error_code=ErrorCode.PLAYERS_AVATAR_NOT_FOUND,
        ) from exc

    mojang = _get_mojang_service(request)
    png_bytes = await mojang.get_skin_png(clean_uuid)
    if png_bytes is None:
        raise AppHTTPException(
            status_code=status.HTTP_404_NOT_FOUND,
            detail="Player avatar not found.",
            error_code=ErrorCode.PLAYERS_AVATAR_NOT_FOUND,
        )

    return Response(
        content=png_bytes,
        media_type="image/png",
        headers={
            "Cache-Control": "private, max-age=3600",
            "X-Content-Type-Options": "nosniff",
        },
    )
