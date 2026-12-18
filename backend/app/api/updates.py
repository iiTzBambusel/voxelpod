"""System update notification API endpoint."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, Request

from app.schemas.updates import UpdateCheckResponse
from app.security.dependencies import AuthContext, require_auth
from app.services.updates import UpdateCheckService

router = APIRouter(prefix="/api/system", tags=["system"])


@router.get("/updates", response_model=UpdateCheckResponse)
async def get_system_updates(
    request: Request,
    _auth: Annotated[AuthContext, Depends(require_auth)],
    refresh: bool = False,
) -> UpdateCheckResponse:
    """Return cached GitHub release status compared against the running VoxelPod version."""
    update_service: UpdateCheckService = request.app.state.update_service
    return await update_service.check(force_refresh=refresh)
