"""First-run setup wizard API endpoints."""

from __future__ import annotations

from fastapi import APIRouter, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.schemas.auth import AuthResponse, SetupRequest, SetupStatusResponse, UserOut
from app.security.dependencies import set_session_cookie
from app.security.network import get_client_ip, verify_request_origin
from app.security.rate_limit import AuthRateLimiter
from app.services.setup import (
    InvalidSetupTokenError,
    SetupAlreadyCompletedError,
    SetupManager,
)

router = APIRouter(prefix="/api/setup", tags=["setup"])


@router.get("/status", response_model=SetupStatusResponse)
async def get_setup_status(request: Request) -> SetupStatusResponse:
    """Return whether initial administrator setup is still required."""
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    setup_manager: SetupManager = request.app.state.setup_manager
    async with session_factory() as db:
        required = await setup_manager.is_setup_required(db)
    return SetupStatusResponse(setup_required=required)


@router.post("", response_model=AuthResponse, status_code=status.HTTP_201_CREATED)
async def complete_initial_setup(
    payload: SetupRequest,
    request: Request,
    response: Response,
) -> AuthResponse:
    """Verify the one-time setup token and create the initial administrator account."""
    settings: Settings = request.app.state.settings
    if not verify_request_origin(request, settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid request origin.",
        )

    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter
    client_ip = get_client_ip(request, settings)
    allowed, retry_after = await rate_limiter.check_setup(client_ip)
    if not allowed:
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many setup attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    setup_manager: SetupManager = request.app.state.setup_manager
    user_agent = request.headers.get("user-agent")

    try:
        async with session_factory() as db:
            user, raw_token, session_obj = await setup_manager.complete_setup(
                db,
                setup_token=payload.setup_token,
                username=payload.username,
                password=payload.password,
                settings=settings,
                ip_address=client_ip,
                user_agent=user_agent,
            )
            await db.commit()
    except SetupAlreadyCompletedError as exc:
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Initial setup has already been completed.",
        ) from exc
    except InvalidSetupTokenError as exc:
        await rate_limiter.record_setup_failure()
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid setup token.",
        ) from exc
    except ValueError as exc:
        raise HTTPException(
            status_code=status.HTTP_422_UNPROCESSABLE_CONTENT,
            detail=str(exc),
        ) from exc

    set_session_cookie(response, raw_token, request, settings)
    return AuthResponse(
        user=UserOut(id=user.id, username=user.username, role=user.role),
        csrf_token=session_obj.csrf_token,
    )
