"""RFC 6238 TOTP, QR matrix generation, and Argon2id recovery code helpers."""

from __future__ import annotations

import asyncio
import base64
import binascii
import hmac
import re
import secrets
import time

import segno
from argon2 import PasswordHasher, Type
from argon2.exceptions import InvalidHashError, VerifyMismatchError
from cryptography.hazmat.primitives.hashes import SHA1
from cryptography.hazmat.primitives.twofactor.totp import TOTP

TOTP_ISSUER = "VoxelPod"
TOTP_DIGITS = 6
TOTP_PERIOD_SECONDS = 30
TOTP_WINDOW_STEPS = 1
TOTP_SECRET_BYTES = 20

RECOVERY_CODE_COUNT = 8
RECOVERY_CODE_LENGTH = 10
RECOVERY_CODE_ALPHABET = "ABCDEFGHJKLMNPQRSTUVWXYZ23456789"

_TOTP_CODE_RE = re.compile(r"^\d{6}$")

# Dedicated Argon2id profile for 50-bit random recovery codes: memory-hard yet fast for 8 codes.
_RECOVERY_HASHER = PasswordHasher(
    time_cost=2,
    memory_cost=16384,
    parallelism=2,
    hash_len=32,
    salt_len=16,
    type=Type.ID,
)


def generate_totp_secret() -> str:
    """Generate a 160-bit Base32-encoded TOTP secret without padding."""
    return base64.b32encode(secrets.token_bytes(TOTP_SECRET_BYTES)).decode("ascii").rstrip("=")


def decode_totp_secret(secret_b32: str) -> bytes:
    """Decode a Base32-encoded TOTP secret (padding optional)."""
    cleaned = re.sub(r"[\s-]+", "", secret_b32).upper()
    if not cleaned:
        raise ValueError("TOTP secret cannot be empty.")
    remainder = len(cleaned) % 8
    if remainder:
        cleaned += "=" * (8 - remainder)
    try:
        raw = base64.b32decode(cleaned.encode("ascii"), casefold=True)
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise ValueError("Invalid Base32 TOTP secret.") from exc
    if len(raw) < 16:
        raise ValueError("TOTP secret must be at least 128 bits.")
    return raw


def _build_totp(secret_b32: str) -> TOTP:
    raw_key = decode_totp_secret(secret_b32)
    return TOTP(
        key=raw_key,
        length=TOTP_DIGITS,
        algorithm=SHA1(),  # noqa: S303 - SHA-1 required by RFC 6238 TOTP interoperability
        time_step=TOTP_PERIOD_SECONDS,
    )


def build_provisioning_uri(secret_b32: str, username: str, issuer: str = TOTP_ISSUER) -> str:
    """Build a standard otpauth://totp/... provisioning URI."""
    totp = _build_totp(secret_b32)
    return totp.get_provisioning_uri(account_name=username, issuer=issuer)


def generate_totp_code(secret_b32: str, *, timestamp: float | None = None) -> str:
    """Generate the 6-digit TOTP code for the given timestamp (default: now)."""
    totp = _build_totp(secret_b32)
    ts = int(timestamp if timestamp is not None else time.time())
    return totp.generate(ts).decode("ascii")


def verify_totp_code(
    secret_b32: str,
    code: str,
    *,
    timestamp: float | None = None,
    window: int = TOTP_WINDOW_STEPS,
) -> int | None:
    """Verify a 6-digit TOTP code within +/-window steps and return the matched time step."""
    cleaned = re.sub(r"[\s-]+", "", code)
    if not _TOTP_CODE_RE.fullmatch(cleaned):
        return None
    totp = _build_totp(secret_b32)
    ts = int(timestamp if timestamp is not None else time.time())
    current_step = ts // TOTP_PERIOD_SECONDS
    code_bytes = cleaned.encode("ascii")

    for offset in range(-window, window + 1):
        step = current_step + offset
        if step < 0:
            continue
        expected = totp.generate(step * TOTP_PERIOD_SECONDS)
        if hmac.compare_digest(expected, code_bytes):
            return step
    return None


def build_qr_matrix(uri: str) -> list[str]:
    """Generate a compact QR code matrix ('0'/'1' strings) locally via segno."""
    qr = segno.make(uri, error="m")
    return ["".join("1" if cell else "0" for cell in row) for row in qr.matrix]


def normalize_recovery_code(code: str) -> str:
    """Normalize a recovery code by stripping whitespace/hyphens and uppercasing."""
    return re.sub(r"[\s-]+", "", code).upper()


def looks_like_totp_code(code: str) -> bool:
    """Return True if the input looks like a 6-digit numeric TOTP code."""
    cleaned = re.sub(r"[\s-]+", "", code)
    return bool(_TOTP_CODE_RE.fullmatch(cleaned))


def generate_recovery_codes(count: int = RECOVERY_CODE_COUNT) -> list[str]:
    """Generate single-use recovery codes formatted as XXXXX-XXXXX."""
    codes: list[str] = []
    for _ in range(count):
        raw = "".join(secrets.choice(RECOVERY_CODE_ALPHABET) for _ in range(RECOVERY_CODE_LENGTH))
        codes.append(f"{raw[:5]}-{raw[5:]}")
    return codes


def hash_recovery_code_sync(code: str) -> str:
    """Hash a normalized recovery code with Argon2id."""
    normalized = normalize_recovery_code(code)
    return _RECOVERY_HASHER.hash(normalized)


def verify_recovery_code_sync(code_hash: str, code: str) -> bool:
    """Verify a recovery code against its Argon2id hash."""
    normalized = normalize_recovery_code(code)
    if len(normalized) < 8:
        return False
    try:
        return bool(_RECOVERY_HASHER.verify(code_hash, normalized))
    except (VerifyMismatchError, InvalidHashError):
        return False


async def hash_recovery_code(code: str) -> str:
    """Hash a recovery code off the asyncio event loop."""
    return await asyncio.to_thread(hash_recovery_code_sync, code)


async def verify_recovery_code(code_hash: str, code: str) -> bool:
    """Verify a recovery code off the asyncio event loop."""
    return await asyncio.to_thread(verify_recovery_code_sync, code_hash, code)
