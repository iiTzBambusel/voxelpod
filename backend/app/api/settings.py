"""Application settings API endpoints (encrypted CurseForge API key management)."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.models.secret import AppSecret
from app.schemas.audit import AuditSettingsOut, AuditSettingsUpdateRequest
from app.schemas.modpack import CurseForgeKeyUpdateRequest, CurseForgeSettingsStatus
from app.security.crypto import SecretCipher
from app.security.dependencies import AuthContext, require_auth, require_csrf
from app.services.audit import AuditService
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
            raise AppHTTPException(
                status_code=status.HTTP_400_BAD_REQUEST,
                detail=str(exc),
                error_code=ErrorCode.MODPACKS_AUTH_FAILED,
            ) from exc
        except ModpackUpstreamError as exc:
            raise AppHTTPException(
                status_code=status.HTTP_502_BAD_GATEWAY,
                detail=str(exc),
                error_code=ErrorCode.MODPACKS_UPSTREAM_ERROR,
            ) from exc

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    cipher: SecretCipher = request.app.state.cipher
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        await set_encrypted_secret(db, cipher, CURSEFORGE_API_KEY_SECRET, payload.api_key)
        await audit_service.record_from_request(
            request,
            category="settings",
            action="settings.curseforge_updated",
            outcome="success",
            actor_type="user",
            actor_id=_auth.user.id,
            actor_name=_auth.user.username,
            target_type="settings",
            target_id="curseforge",
            target_label="CurseForge API Key",
            summary="Updated encrypted CurseForge API key",
            details={"verified": payload.verify},
            db=db,
        )
        await db.commit()
        row = await db.get(AppSecret, CURSEFORGE_API_KEY_SECRET)
        updated_at = row.updated_at if row is not None else None

    modpack_hub.invalidate_platform("curseforge")
    mods_catalog = getattr(request.app.state, "mods_catalog", None)
    if mods_catalog is not None:
        mods_catalog.invalidate_platform("curseforge")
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
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        deleted = await delete_encrypted_secret(db, CURSEFORGE_API_KEY_SECRET)
        if deleted:
            await audit_service.record_from_request(
                request,
                category="settings",
                action="settings.curseforge_deleted",
                outcome="success",
                actor_type="user",
                actor_id=_auth.user.id,
                actor_name=_auth.user.username,
                target_type="settings",
                target_id="curseforge",
                target_label="CurseForge API Key",
                summary="Deleted stored CurseForge API key",
                db=db,
            )
        await db.commit()

    modpack_hub.invalidate_platform("curseforge")
    mods_catalog = getattr(request.app.state, "mods_catalog", None)
    if mods_catalog is not None:
        mods_catalog.invalidate_platform("curseforge")
    return CurseForgeSettingsStatus(configured=False, updated_at=None)


@router.get("/audit", response_model=AuditSettingsOut)
async def get_audit_settings(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
) -> AuditSettingsOut:
    """Return current audit log retention configuration."""
    settings: Settings = request.app.state.settings
    audit_service: AuditService = request.app.state.audit_service
    retention_days, is_override = await audit_service.get_retention_config()
    return AuditSettingsOut(
        retention_days=retention_days,
        default_retention_days=settings.audit_retention_days,
        is_override=is_override,
        max_rows=settings.audit_max_rows,
    )


@router.put(
    "/audit",
    response_model=AuditSettingsOut,
    dependencies=[Depends(require_csrf)],
)
async def update_audit_settings(
    request: Request,
    payload: AuditSettingsUpdateRequest,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> AuditSettingsOut:
    """Update or reset the runtime audit log retention period in days."""
    settings: Settings = request.app.state.settings
    audit_service: AuditService = request.app.state.audit_service
    previous_days, effective_days, is_override = await audit_service.set_retention_days(
        payload.retention_days
    )
    await audit_service.record_from_request(
        request,
        category="settings",
        action="audit.retention_updated",
        outcome="success",
        actor_type="user",
        actor_id=auth.user.id,
        actor_name=auth.user.username,
        target_type="settings",
        target_id="audit_retention",
        target_label="Audit Log Retention",
        summary=(
            f"Reset audit log retention to default ({effective_days} days)"
            if payload.retention_days is None
            else f"Updated audit log retention to {effective_days} days"
        ),
        details={
            "previous_days": previous_days,
            "retention_days": effective_days,
            "is_override": is_override,
        },
    )
    return AuditSettingsOut(
        retention_days=effective_days,
        default_retention_days=settings.audit_retention_days,
        is_override=is_override,
        max_rows=settings.audit_max_rows,
    )
