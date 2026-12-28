"""FastAPI authentication, CSRF, and session cookie helpers."""

from __future__ import annotations

import hmac
from dataclasses import dataclass
from typing import Annotated

from fastapi import Depends, Request, Response, WebSocket, status
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.errors import AppHTTPException, ErrorCode
from app.models.auth import User, UserSession
from app.security.network import (
    should_set_secure_cookie,
    verify_request_origin,
    verify_websocket_origin,
)
from app.services.auth import validate_and_touch_session


@dataclass(frozen=True, slots=True)
class AuthContext:
    """Authenticated user and active session attached to the current request."""

    user: User
    session: UserSession


def set_session_cookie(
    response: Response,
    raw_token: str,
    request: Request,
    settings: Settings,
) -> None:
    """Attach the HttpOnly session cookie to an HTTP response."""
    response.set_cookie(
        key=settings.session_cookie_name,
        value=raw_token,
        max_age=settings.session_sliding_days * 86400,
        path="/",
        httponly=True,
        samesite="lax",
        secure=should_set_secure_cookie(request, settings),
    )


def clear_session_cookie(response: Response, request: Request, settings: Settings) -> None:
    """Expire the session cookie on the client."""
    response.delete_cookie(
        key=settings.session_cookie_name,
        path="/",
        httponly=True,
        samesite="lax",
        secure=should_set_secure_cookie(request, settings),
    )


async def require_auth(request: Request) -> AuthContext:
    """Validate the session cookie and return the authenticated user and session."""
    settings: Settings = request.app.state.settings
    raw_token = request.cookies.get(settings.session_cookie_name)
    if not raw_token:
        raise AppHTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            error_code=ErrorCode.AUTH_REQUIRED,
        )

    session_factory: async_sessionmaker[AsyncSession] = request.app.state.session_factory
    async with session_factory() as db:
        validated = await validate_and_touch_session(db, raw_token, settings)
        await db.commit()

    if validated is None:
        raise AppHTTPException(
            status_code=status.HTTP_401_UNAUTHORIZED,
            detail="Authentication required.",
            error_code=ErrorCode.AUTH_REQUIRED,
        )

    user, session_obj = validated
    return AuthContext(user=user, session=session_obj)


async def require_csrf(
    request: Request,
    auth: Annotated[AuthContext, Depends(require_auth)],
) -> AuthContext:
    """Enforce Origin verification and session-bound X-CSRF-Token on mutations."""
    settings: Settings = request.app.state.settings
    if not verify_request_origin(request, settings):
        raise AppHTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid request origin.",
            error_code=ErrorCode.AUTH_INVALID_ORIGIN,
        )

    provided_csrf = request.headers.get("x-csrf-token", "")
    if not provided_csrf or not hmac.compare_digest(provided_csrf, auth.session.csrf_token):
        raise AppHTTPException(
            status_code=status.HTTP_403_FORBIDDEN,
            detail="Invalid CSRF token.",
            error_code=ErrorCode.AUTH_INVALID_CSRF,
        )
    return auth


async def authenticate_websocket(websocket: WebSocket) -> AuthContext | None:
    """Validate Origin and HttpOnly session cookie for a WebSocket handshake."""
    settings: Settings = websocket.app.state.settings
    if not verify_websocket_origin(websocket, settings):
        return None

    raw_token = websocket.cookies.get(settings.session_cookie_name)
    if not raw_token:
        return None

    session_factory: async_sessionmaker[AsyncSession] = websocket.app.state.session_factory
    async with session_factory() as db:
        validated = await validate_and_touch_session(db, raw_token, settings)
        await db.commit()

    if validated is None:
        return None

    user, session_obj = validated
    return AuthContext(user=user, session=session_obj)
