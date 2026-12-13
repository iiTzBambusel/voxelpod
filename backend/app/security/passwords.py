"""Argon2id password hashing and policy validation."""

from __future__ import annotations

import asyncio

from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError

MIN_PASSWORD_LENGTH = 12
MAX_PASSWORD_LENGTH = 128

_PASSWORD_HASHER = PasswordHasher(
    time_cost=3,
    memory_cost=65536,
    parallelism=4,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)

# Precomputed lazily to equalize timing when a username does not exist.
_DUMMY_HASH: str | None = None


def validate_password_policy(password: str) -> None:
    """Enforce baseline password length constraints."""
    if len(password) < MIN_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at least {MIN_PASSWORD_LENGTH} characters long.")
    if len(password) > MAX_PASSWORD_LENGTH:
        raise ValueError(f"Password must be at most {MAX_PASSWORD_LENGTH} characters long.")


def hash_password_sync(password: str) -> str:
    """Hash a password synchronously using Argon2id."""
    return _PASSWORD_HASHER.hash(password)


def verify_password_sync(password_hash: str, password: str) -> bool:
    """Verify a password against an Argon2id hash synchronously."""
    try:
        return bool(_PASSWORD_HASHER.verify(password_hash, password))
    except (VerifyMismatchError, InvalidHashError):
        return False


def needs_rehash(password_hash: str) -> bool:
    """Return True if the stored Argon2id hash parameters should be upgraded."""
    return bool(_PASSWORD_HASHER.check_needs_rehash(password_hash))


async def hash_password(password: str) -> str:
    """Hash a password off the asyncio event loop."""
    return await asyncio.to_thread(hash_password_sync, password)


async def verify_password(password_hash: str, password: str) -> bool:
    """Verify a password off the asyncio event loop."""
    return await asyncio.to_thread(verify_password_sync, password_hash, password)


async def verify_dummy_password(password: str) -> None:
    """Run an Argon2id verification against a dummy hash to prevent timing side-channels."""
    global _DUMMY_HASH
    if _DUMMY_HASH is None:
        _DUMMY_HASH = await asyncio.to_thread(hash_password_sync, "voxelpod-dummy-timing-guard")
    await verify_password(_DUMMY_HASH, password)
