"""Master-key loading and AES-256-GCM encryption at rest."""

from __future__ import annotations

import base64
import binascii
import os
import secrets
from pathlib import Path
from typing import TYPE_CHECKING

from cryptography.exceptions import InvalidTag
from cryptography.hazmat.primitives.ciphers.aead import AESGCM

if TYPE_CHECKING:
    from app.config import Settings

KEY_BYTE_LENGTH = 32
NONCE_BYTE_LENGTH = 12
GCM_TAG_BYTE_LENGTH = 16
CIPHER_VERSION_PREFIX = "v1:"


class MasterKeyError(RuntimeError):
    """Raised when the master encryption key is missing, misplaced, or invalid."""


class DecryptionError(ValueError):
    """Raised when ciphertext cannot be authenticated or decrypted."""


def generate_master_key() -> str:
    """Generate a URL-safe base64-encoded 256-bit master key."""
    return base64.urlsafe_b64encode(secrets.token_bytes(KEY_BYTE_LENGTH)).decode("ascii")


def decode_master_key(encoded: str) -> bytes:
    """Decode and validate a base64-encoded 32-byte master key."""
    cleaned = encoded.strip()
    if not cleaned:
        raise MasterKeyError("Master key value is empty.")
    try:
        raw = base64.urlsafe_b64decode(cleaned.encode("ascii"))
    except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
        raise MasterKeyError("Master key is not valid URL-safe base64.") from exc
    if len(raw) != KEY_BYTE_LENGTH:
        raise MasterKeyError(
            f"Master key must decode to exactly {KEY_BYTE_LENGTH} bytes (got {len(raw)})."
        )
    return raw


def load_master_key_from_file(key_file: Path, *, db_dir: Path | None = None) -> bytes:
    """Load and validate a master key from a file outside the SQLite database directory."""
    resolved = key_file.expanduser().resolve()
    if db_dir is not None:
        resolved_db_dir = db_dir.resolve()
        if resolved == resolved_db_dir or resolved.is_relative_to(resolved_db_dir):
            raise MasterKeyError(
                "VOXELPOD_MASTER_KEY_FILE must not reside inside the SQLite app directory "
                f"({resolved_db_dir}). Keep the master key separate from the database."
            )
    if not resolved.exists():
        raise MasterKeyError(f"Master key file does not exist: {resolved}")
    if not resolved.is_file():
        raise MasterKeyError(f"Master key path is not a regular file: {resolved}")
    try:
        content = resolved.read_text(encoding="utf-8")
    except OSError as exc:
        raise MasterKeyError(f"Unable to read master key file {resolved}: {exc}") from exc
    return decode_master_key(content)


def load_master_key(settings: Settings) -> bytes:
    """Load the master key with fail-fast validation (file takes precedence over env)."""
    db_dir = settings.data_dir.resolve() / "app"
    if settings.master_key_file is not None:
        return load_master_key_from_file(settings.master_key_file, db_dir=db_dir)

    if settings.master_key is not None:
        raw_env = settings.master_key.get_secret_value().strip()
        if raw_env:
            return decode_master_key(raw_env)

    raise MasterKeyError(
        "No master encryption key configured. Set VOXELPOD_MASTER_KEY_FILE (recommended) "
        "or VOXELPOD_MASTER_KEY. Generate one with: voxelpod-cli generate-key"
    )


class SecretCipher:
    """Versioned AES-256-GCM cipher for database secrets."""

    def __init__(self, key: bytes) -> None:
        if len(key) != KEY_BYTE_LENGTH:
            raise MasterKeyError(f"Cipher key must be {KEY_BYTE_LENGTH} bytes.")
        self._aesgcm = AESGCM(key)

    def encrypt(self, plaintext: str, *, associated_data: bytes | None = None) -> str:
        """Encrypt a UTF-8 string and return a versioned 'v1:' token."""
        nonce = os.urandom(NONCE_BYTE_LENGTH)
        ciphertext = self._aesgcm.encrypt(nonce, plaintext.encode("utf-8"), associated_data)
        payload = base64.urlsafe_b64encode(nonce + ciphertext).decode("ascii")
        return f"{CIPHER_VERSION_PREFIX}{payload}"

    def decrypt(self, token: str, *, associated_data: bytes | None = None) -> str:
        """Decrypt and authenticate a 'v1:' ciphertext token."""
        if not token.startswith(CIPHER_VERSION_PREFIX):
            raise DecryptionError("Unsupported or missing ciphertext version prefix.")
        encoded = token[len(CIPHER_VERSION_PREFIX) :]
        try:
            raw = base64.urlsafe_b64decode(encoded.encode("ascii"))
        except (binascii.Error, UnicodeEncodeError, ValueError) as exc:
            raise DecryptionError("Ciphertext is not valid URL-safe base64.") from exc

        if len(raw) < NONCE_BYTE_LENGTH + GCM_TAG_BYTE_LENGTH:
            raise DecryptionError("Ciphertext payload is truncated.")

        nonce = raw[:NONCE_BYTE_LENGTH]
        ciphertext = raw[NONCE_BYTE_LENGTH:]
        try:
            plaintext_bytes = self._aesgcm.decrypt(nonce, ciphertext, associated_data)
        except InvalidTag as exc:
            raise DecryptionError("Ciphertext authentication failed.") from exc

        try:
            return plaintext_bytes.decode("utf-8")
        except UnicodeDecodeError as exc:
            raise DecryptionError("Decrypted payload is not valid UTF-8.") from exc

    def reencrypt(
        self,
        token: str,
        new_cipher: SecretCipher,
        *,
        associated_data: bytes | None = None,
    ) -> str:
        """Decrypt with this cipher and re-encrypt with a new cipher."""
        plaintext = self.decrypt(token, associated_data=associated_data)
        return new_cipher.encrypt(plaintext, associated_data=associated_data)
