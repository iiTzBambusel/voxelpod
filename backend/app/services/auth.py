"""Authentication, session management, and password reset services."""

from __future__ import annotations

import hashlib
import re
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any, cast

from sqlalchemy import CursorResult, delete, select
from sqlalchemy.ext.asyncio import AsyncSession

from app.config import Settings
from app.db.session import normalize_utc
from app.models.auth import User, UserSession
from app.security.passwords import (
    hash_password,
    needs_rehash,
    validate_password_policy,
    verify_dummy_password,
    verify_password,
)

USERNAME_PATTERN = re.compile(r"^[a-zA-Z0-9_.-]{3,32}$")


def validate_username(username: str) -> str:
    """Validate and trim a dashboard username."""
    cleaned = username.strip()
    if not USERNAME_PATTERN.fullmatch(cleaned):
        raise ValueError(
            "Username must be 3-32 characters using only letters, digits, '.', '_', or '-'."
        )
    return cleaned


def normalize_username(username: str) -> str:
    """Normalize a username for case-insensitive lookup and rate-limiting."""
    return username.strip().lower()


def hash_session_token(raw_token: str) -> str:
    """Return the SHA-256 hex digest of a raw session token."""
    return hashlib.sha256(raw_token.encode("utf-8")).hexdigest()


def generate_session_token() -> str:
    """Generate a cryptographically random 256-bit session token."""
    return secrets.token_urlsafe(32)


def generate_csrf_token() -> str:
    """Generate a cryptographically random 256-bit CSRF token."""
    return secrets.token_hex(32)


async def create_user(
    db: AsyncSession,
    *,
    username: str,
    password: str,
    role: str = "admin",
) -> User:
    """Validate credentials, hash password with Argon2id, and persist a new user."""
    cleaned_username = validate_username(username)
    validate_password_policy(password)
    now = datetime.now(UTC)
    user = User(
        username=cleaned_username,
        username_normalized=normalize_username(cleaned_username),
        password_hash=await hash_password(password),
        role=role,
        is_active=True,
        created_at=now,
        updated_at=now,
    )
    db.add(user)
    await db.flush()
    return user


async def create_session(
    db: AsyncSession,
    user: User,
    settings: Settings,
    *,
    ip_address: str | None = None,
    user_agent: str | None = None,
    now: datetime | None = None,
) -> tuple[str, UserSession]:
    """Create a server-side session storing only the SHA-256 token hash."""
    current = now or datetime.now(UTC)
    raw_token = generate_session_token()
    session_obj = UserSession(
        user_id=user.id,
        token_hash=hash_session_token(raw_token),
        csrf_token=generate_csrf_token(),
        created_at=current,
        last_seen_at=current,
        expires_at=current + timedelta(days=settings.session_sliding_days),
        absolute_expires_at=current + timedelta(days=settings.session_absolute_days),
        ip_address=ip_address[:64] if ip_address else None,
        user_agent=user_agent[:255] if user_agent else None,
    )
    db.add(session_obj)
    await db.flush()
    return raw_token, session_obj


async def authenticate_user(
    db: AsyncSession,
    *,
    username: str,
    password: str,
) -> User | None:
    """Authenticate a user by username and Argon2id password with constant-time dummy check."""
    normalized = normalize_username(username)
    if not normalized:
        await verify_dummy_password(password)
        return None

    result = await db.execute(select(User).where(User.username_normalized == normalized))
    user = result.scalar_one_or_none()
    if user is None or not user.is_active:
        await verify_dummy_password(password)
        return None

    if not await verify_password(user.password_hash, password):
        return None

    if needs_rehash(user.password_hash):
        user.password_hash = await hash_password(password)
        user.updated_at = datetime.now(UTC)
        await db.flush()

    return user


async def validate_and_touch_session(
    db: AsyncSession,
    raw_token: str,
    settings: Settings,
    *,
    now: datetime | None = None,
) -> tuple[User, UserSession] | None:
    """Validate a raw session token, enforce expiry, and extend sliding expiration."""
    if not raw_token:
        return None
    token_hash = hash_session_token(raw_token)
    result = await db.execute(
        select(UserSession, User)
        .join(User, UserSession.user_id == User.id)
        .where(UserSession.token_hash == token_hash)
    )
    row = result.first()
    if row is None:
        return None

    session_obj, user = row
    current = now or datetime.now(UTC)
    sliding_exp = normalize_utc(session_obj.expires_at)
    absolute_exp = normalize_utc(session_obj.absolute_expires_at)
    effective_exp = min(sliding_exp, absolute_exp)

    if not user.is_active or current >= effective_exp:
        await db.delete(session_obj)
        await db.flush()
        return None

    session_obj.last_seen_at = current
    new_sliding = current + timedelta(days=settings.session_sliding_days)
    session_obj.expires_at = min(new_sliding, absolute_exp)
    await db.flush()
    return user, session_obj


async def revoke_session(db: AsyncSession, session_id: int) -> None:
    """Delete a single session record."""
    await db.execute(delete(UserSession).where(UserSession.id == session_id))
    await db.flush()


async def revoke_all_user_sessions(db: AsyncSession, user_id: int) -> int:
    """Delete all active sessions belonging to a user."""
    result = cast(
        CursorResult[Any],
        await db.execute(delete(UserSession).where(UserSession.user_id == user_id)),
    )
    await db.flush()
    return int(result.rowcount or 0)


async def revoke_other_user_sessions(
    db: AsyncSession,
    user_id: int,
    *,
    keep_session_id: int,
) -> int:
    """Delete all active sessions for a user except the current session."""
    result = cast(
        CursorResult[Any],
        await db.execute(
            delete(UserSession).where(
                UserSession.user_id == user_id,
                UserSession.id != keep_session_id,
            )
        ),
    )
    await db.flush()
    return int(result.rowcount or 0)


async def reset_user_password(
    db: AsyncSession,
    *,
    username: str,
    new_password: str,
) -> bool:
    """Update a user's password and revoke all of their active sessions."""
    validate_password_policy(new_password)
    normalized = normalize_username(username)
    result = await db.execute(select(User).where(User.username_normalized == normalized))
    user = result.scalar_one_or_none()
    if user is None:
        return False

    user.password_hash = await hash_password(new_password)
    user.updated_at = datetime.now(UTC)
    await db.flush()
    await revoke_all_user_sessions(db, user.id)
    return True
