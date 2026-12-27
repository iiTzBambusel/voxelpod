"""Pydantic schemas for setup, authentication, and TOTP two-factor auth."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field


class UserOut(BaseModel):
    """Public user representation."""

    id: int
    username: str
    role: str
    mfa_enabled: bool = False


class AuthResponse(BaseModel):
    """Authenticated session response including the session-bound CSRF token."""

    mfa_required: Literal[False] = False
    user: UserOut
    csrf_token: str


class MfaChallengeResponse(BaseModel):
    """First-step login response when two-factor verification is required."""

    mfa_required: Literal[True] = True
    mfa_token: str
    expires_in_seconds: int


LoginResponse = AuthResponse | MfaChallengeResponse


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


class MfaLoginVerifyRequest(BaseModel):
    """Second-step login verification payload using TOTP or recovery code."""

    mfa_token: str = Field(min_length=16, max_length=256)
    code: str = Field(min_length=6, max_length=64)


class MfaStatusResponse(BaseModel):
    """Current 2FA status for the authenticated user."""

    enabled: bool
    enabled_at: datetime | None
    recovery_codes_remaining: int


class MfaSetupStartRequest(BaseModel):
    """Password confirmation required before starting 2FA enrollment."""

    current_password: str = Field(min_length=1, max_length=256)


class MfaSetupStartResponse(BaseModel):
    """Pending TOTP setup details with local QR matrix and manual setup key."""

    secret: str
    otpauth_uri: str
    qr_matrix: list[str]
    expires_in_seconds: int


class MfaSetupVerifyRequest(BaseModel):
    """Verification code to confirm TOTP setup."""

    code: str = Field(min_length=6, max_length=32)


class MfaRecoveryCodesResponse(BaseModel):
    """One-time display of generated recovery codes."""

    enabled: bool = True
    recovery_codes: list[str]


class MfaRegenerateRecoveryRequest(BaseModel):
    """Password and current TOTP code required to regenerate recovery codes."""

    current_password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=32)


class MfaDisableRequest(BaseModel):
    """Password and TOTP or recovery code required to disable 2FA."""

    current_password: str = Field(min_length=1, max_length=256)
    code: str = Field(min_length=6, max_length=64)


class MessageResponse(BaseModel):
    """Simple status message response."""

    detail: str
