"""Two-factor authentication (TOTP + single-use recovery codes) services."""

from __future__ import annotations

import json
import secrets
from dataclasses import dataclass
from datetime import UTC, datetime, timedelta
from typing import Any, Literal, cast

from sqlalchemy import CursorResult, delete, func, or_, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import normalize_utc
from app.errors import ErrorCode
from app.models.auth import MfaLoginChallenge, MfaRecoveryCode, User
from app.security.crypto import SecretCipher
from app.security.totp import (
    build_provisioning_uri,
    build_qr_matrix,
    generate_recovery_codes,
    generate_totp_secret,
    hash_recovery_code,
    looks_like_totp_code,
    normalize_recovery_code,
    verify_recovery_code,
    verify_totp_code,
)
from app.services.auth import (
    hash_session_token,
    revoke_all_user_sessions,
    revoke_other_user_sessions,
)
from app.services.secrets import (
    delete_encrypted_secret,
    get_encrypted_secret,
    set_encrypted_secret,
)

MFA_CHALLENGE_TTL_SECONDS = 300
MFA_CHALLENGE_MAX_ATTEMPTS = 5
MFA_PENDING_SETUP_TTL_SECONDS = 900


class MfaError(ValueError):
    """Domain error raised for invalid MFA operations."""

    def __init__(
        self,
        message: str,
        *,
        status_code: int = 400,
        error_code: ErrorCode = ErrorCode.AUTH_MFA_INVALID_CODE,
    ) -> None:
        super().__init__(message)
        self.status_code = status_code
        self.error_code = error_code


@dataclass(frozen=True, slots=True)
class MfaStatusData:
    """Current MFA status for a user."""

    enabled: bool
    enabled_at: datetime | None
    recovery_codes_remaining: int


@dataclass(frozen=True, slots=True)
class MfaSetupData:
    """Pending TOTP setup data returned before verification."""

    secret: str
    otpauth_uri: str
    qr_matrix: list[str]
    expires_in_seconds: int


@dataclass(frozen=True, slots=True)
class MfaFactorCheckResult:
    """Result of verifying a TOTP or recovery code."""

    outcome: Literal["totp", "recovery_code", "replay", "invalid"]
    remaining_recovery_codes: int | None = None


def totp_secret_key(user_id: int) -> str:
    """Return the app_secrets key for a user's active TOTP secret."""
    return f"mfa:user:{user_id}:totp_secret"  # noqa: S105 - app_secrets key name


def totp_pending_key(user_id: int) -> str:
    """Return the app_secrets key for a user's pending TOTP setup."""
    return f"mfa:user:{user_id}:totp_pending"  # noqa: S105 - app_secrets key name


async def count_unused_recovery_codes(db: AsyncSession, user_id: int) -> int:
    """Return the number of unused recovery codes for a user."""
    result = await db.execute(
        select(func.count(MfaRecoveryCode.id)).where(
            MfaRecoveryCode.user_id == user_id,
            MfaRecoveryCode.used_at.is_(None),
        )
    )
    return int(result.scalar_one())


async def get_mfa_status(db: AsyncSession, user: User) -> MfaStatusData:
    """Return the current MFA enrollment status and remaining recovery code count."""
    remaining = await count_unused_recovery_codes(db, user.id) if user.mfa_enabled else 0
    return MfaStatusData(
        enabled=user.mfa_enabled,
        enabled_at=user.mfa_enabled_at,
        recovery_codes_remaining=remaining,
    )


async def start_mfa_setup(
    db: AsyncSession,
    cipher: SecretCipher,
    user: User,
    *,
    now: datetime | None = None,
) -> MfaSetupData:
    """Generate and persist an encrypted pending TOTP secret for enrollment."""
    if user.mfa_enabled:
        raise MfaError(
            "Two-factor authentication is already enabled.",
            status_code=409,
            error_code=ErrorCode.AUTH_MFA_ALREADY_ENABLED,
        )

    current = now or datetime.now(UTC)
    secret_b32 = generate_totp_secret()
    expires_at = current + timedelta(seconds=MFA_PENDING_SETUP_TTL_SECONDS)
    payload = json.dumps({"secret": secret_b32, "expires_at": expires_at.isoformat()})
    await set_encrypted_secret(db, cipher, totp_pending_key(user.id), payload)

    otpauth_uri = build_provisioning_uri(secret_b32, user.username)
    qr_matrix = build_qr_matrix(otpauth_uri)
    return MfaSetupData(
        secret=secret_b32,
        otpauth_uri=otpauth_uri,
        qr_matrix=qr_matrix,
        expires_in_seconds=MFA_PENDING_SETUP_TTL_SECONDS,
    )


async def _replace_recovery_codes(
    db: AsyncSession,
    user_id: int,
    *,
    now: datetime,
) -> list[str]:
    await db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user_id))
    codes = generate_recovery_codes()
    for code in codes:
        db.add(
            MfaRecoveryCode(
                user_id=user_id,
                code_hash=await hash_recovery_code(code),
                used_at=None,
                created_at=now,
            )
        )
    await db.flush()
    return codes


async def verify_and_enable_mfa(
    db: AsyncSession,
    cipher: SecretCipher,
    user: User,
    code: str,
    *,
    current_session_id: int,
    now: datetime | None = None,
) -> tuple[list[str], int]:
    """Verify the first TOTP code, activate 2FA, issue recovery codes, and revoke other sessions."""
    if user.mfa_enabled:
        raise MfaError(
            "Two-factor authentication is already enabled.",
            status_code=409,
            error_code=ErrorCode.AUTH_MFA_ALREADY_ENABLED,
        )

    raw_pending = await get_encrypted_secret(db, cipher, totp_pending_key(user.id))
    if not raw_pending:
        raise MfaError(
            "No active 2FA setup found. Please start setup again.",
            status_code=400,
            error_code=ErrorCode.AUTH_MFA_NO_ACTIVE_SETUP,
        )

    try:
        pending_data = json.loads(raw_pending)
        secret_b32 = str(pending_data["secret"])
        expires_at = normalize_utc(datetime.fromisoformat(str(pending_data["expires_at"])))
    except (ValueError, KeyError, TypeError) as exc:
        await delete_encrypted_secret(db, totp_pending_key(user.id))
        raise MfaError(
            "Invalid pending 2FA setup state. Please start again.",
            status_code=400,
            error_code=ErrorCode.AUTH_MFA_INVALID_PENDING_SETUP,
        ) from exc

    current = now or datetime.now(UTC)
    if current >= expires_at:
        await delete_encrypted_secret(db, totp_pending_key(user.id))
        raise MfaError(
            "2FA setup expired. Please start setup again.",
            status_code=400,
            error_code=ErrorCode.AUTH_MFA_SETUP_EXPIRED,
        )

    matched_step = verify_totp_code(secret_b32, code, timestamp=current.timestamp())
    if matched_step is None:
        raise MfaError(
            "Invalid verification code. Please check your authenticator app.",
            status_code=400,
            error_code=ErrorCode.AUTH_MFA_SETUP_INVALID_CODE,
        )

    await set_encrypted_secret(db, cipher, totp_secret_key(user.id), secret_b32)
    await delete_encrypted_secret(db, totp_pending_key(user.id))

    user.mfa_enabled = True
    user.mfa_enabled_at = current
    user.mfa_last_used_step = matched_step
    user.updated_at = current
    await db.flush()

    recovery_codes = await _replace_recovery_codes(db, user.id, now=current)
    await db.execute(delete(MfaLoginChallenge).where(MfaLoginChallenge.user_id == user.id))
    revoked_other = await revoke_other_user_sessions(
        db,
        user.id,
        keep_session_id=current_session_id,
    )
    return recovery_codes, revoked_other


async def prune_expired_challenges(db: AsyncSession, *, now: datetime | None = None) -> None:
    """Remove expired MFA login challenges."""
    current = now or datetime.now(UTC)
    await db.execute(delete(MfaLoginChallenge).where(MfaLoginChallenge.expires_at <= current))
    await db.flush()


async def create_login_challenge(
    db: AsyncSession,
    user: User,
    *,
    ip_address: str | None = None,
    now: datetime | None = None,
) -> tuple[str, int]:
    """Create a short-lived two-step login challenge for an MFA-enabled user."""
    current = now or datetime.now(UTC)
    await prune_expired_challenges(db, now=current)

    raw_token = secrets.token_urlsafe(32)
    challenge = MfaLoginChallenge(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        expires_at=current + timedelta(seconds=MFA_CHALLENGE_TTL_SECONDS),
        attempts=0,
        ip_address=ip_address[:64] if ip_address else None,
        created_at=current,
    )
    db.add(challenge)
    await db.flush()
    return raw_token, MFA_CHALLENGE_TTL_SECONDS


async def lookup_login_challenge(
    db: AsyncSession,
    raw_token: str,
    *,
    now: datetime | None = None,
) -> tuple[MfaLoginChallenge, User] | None:
    """Look up an active, non-expired MFA login challenge and its user."""
    if not raw_token:
        return None
    current = now or datetime.now(UTC)
    await prune_expired_challenges(db, now=current)

    token_hash = hash_session_token(raw_token)
    result = await db.execute(
        select(MfaLoginChallenge, User)
        .join(User, MfaLoginChallenge.user_id == User.id)
        .where(MfaLoginChallenge.token_hash == token_hash)
    )
    row = result.first()
    if row is None:
        return None

    challenge, user = row
    if (
        current >= normalize_utc(challenge.expires_at)
        or challenge.attempts >= MFA_CHALLENGE_MAX_ATTEMPTS
        or not user.is_active
        or not user.mfa_enabled
    ):
        await db.delete(challenge)
        await db.flush()
        return None

    return challenge, user


async def verify_user_mfa_factor(
    db: AsyncSession,
    cipher: SecretCipher,
    user: User,
    code: str,
    *,
    allow_recovery: bool = True,
    now: datetime | None = None,
) -> MfaFactorCheckResult:
    """Verify a TOTP code (with atomic replay protection) or single-use recovery code."""
    current = now or datetime.now(UTC)

    if looks_like_totp_code(code):
        secret_b32 = await get_encrypted_secret(db, cipher, totp_secret_key(user.id))
        if secret_b32:
            matched_step = verify_totp_code(secret_b32, code, timestamp=current.timestamp())
            if matched_step is not None:
                stmt = (
                    update(User)
                    .where(
                        User.id == user.id,
                        or_(
                            User.mfa_last_used_step.is_(None),
                            User.mfa_last_used_step < matched_step,
                        ),
                    )
                    .values(mfa_last_used_step=matched_step, updated_at=current)
                )
                result = cast(CursorResult[Any], await db.execute(stmt))
                if int(result.rowcount or 0) == 1:
                    user.mfa_last_used_step = matched_step
                    user.updated_at = current
                    await db.flush()
                    return MfaFactorCheckResult(outcome="totp")
                return MfaFactorCheckResult(outcome="replay")

    if allow_recovery and len(normalize_recovery_code(code)) >= 8:
        rows = list(
            (
                await db.execute(
                    select(MfaRecoveryCode)
                    .where(
                        MfaRecoveryCode.user_id == user.id,
                        MfaRecoveryCode.used_at.is_(None),
                    )
                    .order_by(MfaRecoveryCode.id.asc())
                )
            )
            .scalars()
            .all()
        )
        for row in rows:
            if await verify_recovery_code(row.code_hash, code):
                stmt = (
                    update(MfaRecoveryCode)
                    .where(
                        MfaRecoveryCode.id == row.id,
                        MfaRecoveryCode.used_at.is_(None),
                    )
                    .values(used_at=current)
                )
                result = cast(CursorResult[Any], await db.execute(stmt))
                if int(result.rowcount or 0) == 1:
                    await db.flush()
                    remaining = await count_unused_recovery_codes(db, user.id)
                    return MfaFactorCheckResult(
                        outcome="recovery_code",
                        remaining_recovery_codes=remaining,
                    )
                return MfaFactorCheckResult(outcome="invalid")

    return MfaFactorCheckResult(outcome="invalid")


async def regenerate_recovery_codes(
    db: AsyncSession,
    user: User,
    *,
    now: datetime | None = None,
) -> list[str]:
    """Replace all existing recovery codes with 8 freshly generated codes."""
    current = now or datetime.now(UTC)
    return await _replace_recovery_codes(db, user.id, now=current)


async def disable_user_mfa(
    db: AsyncSession,
    user: User,
    *,
    revoke_sessions: bool = False,
    now: datetime | None = None,
) -> tuple[bool, int]:
    """Disable 2FA for a user and remove all TOTP secrets, recovery codes, and challenges."""
    current = now or datetime.now(UTC)
    was_enabled = bool(user.mfa_enabled)

    await delete_encrypted_secret(db, totp_secret_key(user.id))
    await delete_encrypted_secret(db, totp_pending_key(user.id))
    await db.execute(delete(MfaRecoveryCode).where(MfaRecoveryCode.user_id == user.id))
    await db.execute(delete(MfaLoginChallenge).where(MfaLoginChallenge.user_id == user.id))

    user.mfa_enabled = False
    user.mfa_enabled_at = None
    user.mfa_last_used_step = None
    user.updated_at = current
    await db.flush()

    revoked_count = 0
    if revoke_sessions:
        revoked_count = await revoke_all_user_sessions(db, user.id)

    return was_enabled, revoked_count
