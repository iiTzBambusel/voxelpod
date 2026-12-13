"""Pydantic schemas for setup and authentication endpoints."""

from __future__ import annotations

from pydantic import BaseModel, Field


class UserOut(BaseModel):
    """Public user representation."""

    id: int
    username: str
    role: str


class AuthResponse(BaseModel):
    """Authenticated session response including the session-bound CSRF token."""

    user: UserOut
    csrf_token: str


class CsrfTokenResponse(BaseModel):
    """Response returning the current session CSRF token."""

    csrf_token: str


class SetupStatusResponse(BaseModel):
    """Indicates whether first-run admin setup is required."""

    setup_required: bool


class SetupRequest(BaseModel):
    """First-run admin account creation payload."""

    setup_token: str = Field(min_length=1, max_length=256)
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=12, max_length=128)


class LoginRequest(BaseModel):
    """Dashboard login credentials."""

    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=256)


class MessageResponse(BaseModel):
    """Simple status message response."""

    detail: str
