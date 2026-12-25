"""Authentication, session, and CSRF API endpoints."""

from __future__ import annotations

from typing import Annotated

from fastapi import APIRouter, Depends, HTTPException, Request, Response, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.schemas.auth import (
    AuthResponse,
    CsrfTokenResponse,
    LoginRequest,
    MessageResponse,
    UserOut,
)
from app.security.dependencies import (
    AuthContext,
    clear_session_cookie,
    require_auth,
    require_csrf,
    set_session_cookie,
)
from app.security.network import get_client_ip, verify_request_origin
from app.security.rate_limit import AuthRateLimiter
from app.services.audit import AuditService
from app.services.auth import (
    authenticate_user,
    create_session,
    normalize_username,
    revoke_all_user_sessions,
    revoke_session,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])


@router.post("/login", response_model=AuthResponse)
async def login(
    payload: LoginRequest,
    request: Request,
    response: Response,
) -> AuthResponse:
    """Authenticate a dashboard user and issue an HttpOnly session cookie."""
    settings: Settings = request.app.state.settings
    if not verify_request_origin(request, settings):
        raise HTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid request origin.",
        )

    rate_limiter: AuthRateLimiter = request.app.state.rate_limiter
    audit_service: AuditService = request.app.state.audit_service
    client_ip = get_client_ip(request, settings)
    normalized_user = normalize_username(payload.username)

    allowed, retry_after = await rate_limiter.check_login(client_ip, normalized_user)
    if not allowed:
        await audit_service.record_from_request(
            request,
            category="security",
            action="auth.login.rate_limited",
            outcome="denied",
            actor_type="anonymous",
            actor_name=normalized_user or None,
            target_type="user",
            target_label=normalized_user or None,
            summary=f"Rate-limited login attempt for '{normalized_user or 'unknown'}'",
            details={"retry_after": retry_after},
        )
        webhook_service = getattr(request.app.state, "webhook_service", None)
        if webhook_service is not None:
            webhook_service.notify_security_alert(
                event_label="Login rate limit triggered",
                username=normalized_user or "unknown",
                ip_address=client_ip,
                retry_after=retry_after,
            )
        raise HTTPException(
            status_code=status.HTTP_429_TOO_MANY_REQUESTS,
            detail="Too many login attempts. Please try again later.",
            headers={"Retry-After": str(retry_after)},
        )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        user = await authenticate_user(db, username=payload.username, password=payload.password)
        if user is None:
            await audit_service.record_from_request(
                request,
                category="auth",
                action="auth.login.failed",
                outcome="failure",
                actor_type="anonymous",
                actor_name=normalized_user or None,
                target_type="user",
                target_label=normalized_user or None,
                summary=f"Failed login attempt for '{normalized_user or 'unknown'}'",
                db=db,
            )
            await db.commit()
            await rate_limiter.record_login_failure(normalized_user)
            raise HTTPException(
                status_code=status.HTTP_401_UNAUTHORIZED,
                detail="Invalid credentials.",
            )

        raw_token, session_obj = await create_session(
            db,
            user,
            settings,
            ip_address=client_ip,
            user_agent=request.headers.get("user-agent"),
        )
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.login.succeeded",
            outcome="success",
            actor_type="user",
            actor_id=user.id,
            actor_name=user.username,
            target_type="user",
            target_id=user.id,
            target_label=user.username,
            summary=f"Signed in as '{user.username}'",
            db=db,
        )
        await db.commit()

    await rate_limiter.reset_login_failures(normalized_user)
    set_session_cookie(response, raw_token, request, settings)
    return AuthResponse(
        user=UserOut(id=user.id, username=user.username, role=user.role),
        csrf_token=session_obj.csrf_token,
    )


@router.get("/me", response_model=AuthResponse)
async def get_current_user(auth: Annotated[AuthContext, Depends(require_auth)]) -> AuthResponse:
    """Return the authenticated user and current session CSRF token."""
    return AuthResponse(
        user=UserOut(id=auth.user.id, username=auth.user.username, role=auth.user.role),
        csrf_token=auth.session.csrf_token,
    )


@router.get("/csrf", response_model=CsrfTokenResponse)
async def get_csrf_token(auth: Annotated[AuthContext, Depends(require_auth)]) -> CsrfTokenResponse:
    """Return the session-bound CSRF token."""
    return CsrfTokenResponse(csrf_token=auth.session.csrf_token)


@router.post("/logout", response_model=MessageResponse)
async def logout(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MessageResponse:
    """Revoke the active session and clear the session cookie."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        await revoke_session(db, auth.session.id)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.logout",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="user",
            target_id=auth.user.id,
            target_label=auth.user.username,
            summary=f"Signed out '{auth.user.username}'",
            db=db,
        )
        await db.commit()

    clear_session_cookie(response, request, settings)
    return MessageResponse(detail="Signed out.")


@router.post("/logout-all", response_model=MessageResponse)
async def logout_all(
    request: Request,
    response: Response,
    auth: Annotated[AuthContext, Depends(require_csrf)],
) -> MessageResponse:
    """Revoke all active sessions for the authenticated user."""
    settings: Settings = request.app.state.settings
    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    audit_service: AuditService = request.app.state.audit_service
    async with session_factory() as db:
        await revoke_all_user_sessions(db, auth.user.id)
        await audit_service.record_from_request(
            request,
            category="auth",
            action="auth.logout_all",
            outcome="success",
            actor_type="user",
            actor_id=auth.user.id,
            actor_name=auth.user.username,
            target_type="user",
            target_id=auth.user.id,
            target_label=auth.user.username,
            summary=f"Revoked all sessions for '{auth.user.username}'",
            db=db,
        )
        await db.commit()

    clear_session_cookie(response, request, settings)
    return MessageResponse(detail="All sessions revoked.")
