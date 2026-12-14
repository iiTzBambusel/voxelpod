"""Encrypted application secret storage and atomic key rotation."""

from __future__ import annotations

from datetime import UTC, datetime

from sqlalchemy import create_engine, event, select, update
from sqlalchemy.ext.asyncio import AsyncSession

from app.db.session import _apply_sqlite_pragmas
from app.models.secret import AppSecret
from app.security.crypto import SecretCipher


def _aad_for_key(key: str) -> bytes:
    return key.encode("utf-8")


CURSEFORGE_API_KEY_SECRET = "integration:curseforge:api_key"  # noqa: S105 - app_secrets key name


async def set_encrypted_secret(
    db: AsyncSession,
    cipher: SecretCipher,
    key: str,
    plaintext: str,
) -> None:
    """Encrypt and upsert an application secret in SQLite."""
    encrypted = cipher.encrypt(plaintext, associated_data=_aad_for_key(key))
    existing = await db.get(AppSecret, key)
    now = datetime.now(UTC)
    if existing is None:
        db.add(AppSecret(key=key, encrypted_value=encrypted, updated_at=now))
    else:
        existing.encrypted_value = encrypted
        existing.updated_at = now
    await db.flush()


async def get_encrypted_secret(
    db: AsyncSession,
    cipher: SecretCipher,
    key: str,
) -> str | None:
    """Fetch and decrypt an application secret from SQLite."""
    row = await db.get(AppSecret, key)
    if row is None:
        return None
    return cipher.decrypt(row.encrypted_value, associated_data=_aad_for_key(key))


async def delete_encrypted_secret(db: AsyncSession, key: str) -> bool:
    """Delete an application secret if present."""
    row = await db.get(AppSecret, key)
    if row is None:
        return False
    await db.delete(row)
    await db.flush()
    return True


def rotate_database_secrets(
    sync_database_url: str,
    old_cipher: SecretCipher,
    new_cipher: SecretCipher,
) -> int:
    """Atomically re-encrypt all rows in app_secrets from old_cipher to new_cipher."""
    engine = create_engine(sync_database_url, echo=False)
    event.listen(engine, "connect", _apply_sqlite_pragmas)
    try:
        now = datetime.now(UTC)
        with engine.begin() as conn:
            rows = conn.execute(select(AppSecret.key, AppSecret.encrypted_value)).all()
            for key, encrypted_value in rows:
                reencrypted = old_cipher.reencrypt(
                    encrypted_value,
                    new_cipher,
                    associated_data=_aad_for_key(key),
                )
                conn.execute(
                    update(AppSecret)
                    .where(AppSecret.key == key)
                    .values(encrypted_value=reencrypted, updated_at=now)
                )
            return len(rows)
    finally:
        engine.dispose()
