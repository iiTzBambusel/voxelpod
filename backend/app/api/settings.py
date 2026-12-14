"""Application settings API endpoints (encrypted CurseForge API key management)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.models.secret import AppSecret
from app.schemas.modpack import CurseForgeKeyUpdateRequest, CurseForgeSettingsStatus
from app.security.crypto import SecretCipher
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.services.modpacks import ModpackAuthError, ModpackHubService, ModpackUpstreamError
from app.services.secrets import (
    CURSEFORGE_API_KEY_SECRET,
    delete_encrypted_secret,
    set_encrypted_secret,
)

router = APIRouter(prefix="/api/settings", tags=["settings"])


@router.get("/curseforge", response_model=CurseForgeSettingsStatus)
async def get_curseforge_settings(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> CurseForgeSettingsStatus:
    """Return whether a CurseForge API key is stored without ever exposing the key."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        row = await db.get(AppSecret, CURSEFORGE_API_KEY_SECRET)
        if row is None:
            return CurseForgeSettingsStatus(configured=False, updated_at=None)
        return CurseForgeSettingsStatus(configured=True, updated_at=row.updated_at)


@router.put(
    "/curseforge",
    response_model=CurseForgeSettingsStatus,
    dependencies=[Depends(require_csrf)],
)
async def update_curseforge_settings(
    request: Request,
    payload: CurseForgeKeyUpdateRequest,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> CurseForgeSettingsStatus:
    """Validate (optional) and store the CurseForge API key encrypted with AES-256-GCM."""
    modpack_hub: ModpackHubService = request.app.state.modpack_hub
    if payload.verify:
        try:
            await modpack_hub.validate_curseforge_key(payload.api_key)
        except ModpackAuthError as exc:
            raise HTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
            ) from exc
        except ModpackUpstreamError as exc:
            raise HTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
            ) from exc

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    async with session_factory() as db:
        await set_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET, payload.api_key)
        await db.commit()
        row = await db.get(AppSecret, CURSEFORGE_API_KEY_SECRET)
        updated_at = row.updated_at if row is not None else None

    modpack_hub.invalidate_platform("curseforge")
    return CurseForgeSettingsStatus(configured=True, updated_at=updated_at)


@router.delete(
    "/curseforge",
    response_model=CurseForgeSettingsStatus,
    dependencies=[Depends(require_csrf)],
)
async def delete_curseforge_settings(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> CurseForgeSettingsStatus:
    """Delete the stored CurseForge API key."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    modpack_hub: ModpackHubService = request.app.state.modpack_hub
    async with session_factory() as db:
        await delete_encrypted_secret(db, CURSEFORGE_API_KEY_SECRET)
        await db.commit()

    modpack_hub.invalidate_platform("curseforge")
    return CurseForgeSettingsStatus(configured=False, updated_at=None)
