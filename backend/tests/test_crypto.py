"""Tests for master-key loading, AES-256-GCM encryption, and atomic key rotation."""

from __future__ import annotations

import base64
import os
import stat
from pathlib import Path

import pytest
from pydantic import SecretStr

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.security.crypto import (
    DecryptionError,
    MasterKeyError,
    SecretCipher,
    decode_master_key,
    generate_master_key,
    load_master_key,
)
from app.security.paths import ensure_data_directories
from app.services.secrets import (
    get_encrypted_secret,
    rotate_database_secrets,
    set_encrypted_secret,
)


def test_generate_and_decode_master_key() -> None:
    encoded = generate_master_key()
    raw = decode_master_key(encoded)
    assert len(raw) == 32


@pytest.mark.parametrize(
    "bad_value",
    [
        "",
        "   ",
        "not-valid-base64!!!",
        base64.urlsafe_b64encode(b"too-short").decode("ascii"),
        base64.urlsafe_b64encode(b"x" * 64).decode("ascii"),
    ],
)
def test_decode_master_key_rejects_invalid(bad_value: str) -> None:
    with pytest.raises(MasterKeyError):
        decode_master_key(bad_value)


def test_load_master_key_fail_fast_when_missing(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path / "data",
        host_data_dir=(tmp_path / "data").as_posix(),
        master_key=None,
        master_key_file=None,
    )
    with pytest.raises(MasterKeyError, match="voxelpod-cli generate-key"):
        load_master_key(settings)


def test_load_master_key_file_precedence_and_db_dir_guard(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_data_directories(data_dir)

    file_key = generate_master_key()
    env_key = generate_master_key()
    key_file = tmp_path / "secrets" / "master.key"
    key_file.parent.mkdir(parents=True, exist_ok=True)
    key_file.write_text(f"{file_key}\n", encoding="utf-8")

    settings = Settings(
        data_dir=data_dir,
        host_data_dir=data_dir.as_posix(),
        master_key_file=key_file,
        master_key=SecretStr(env_key),
    )
    assert load_master_key(settings) == decode_master_key(file_key)

    # Reject a key file placed inside the SQLite app directory (ADR 0007).
    forbidden_file = data_dir / "app" / "master.key"
    forbidden_file.write_text(f"{file_key}\n", encoding="utf-8")
    bad_settings = Settings(
        data_dir=data_dir,
        host_data_dir=data_dir.as_posix(),
        master_key_file=forbidden_file,
    )
    with pytest.raises(MasterKeyError, match="SQLite app directory"):
        load_master_key(bad_settings)


def test_secret_cipher_roundtrip_and_tamper_detection() -> None:
    key1 = decode_master_key(generate_master_key())
    key2 = decode_master_key(generate_master_key())
    cipher1 = SecretCipher(key1)
    cipher2 = SecretCipher(key2)

    token_a = cipher1.encrypt("super-secret-value", associated_data=b"curseforge_api_key")
    token_b = cipher1.encrypt("super-secret-value", associated_data=b"curseforge_api_key")

    assert token_a.startswith("v1:")
    assert token_a != token_b  # Unique 96-bit nonces per encryption.
    assert cipher1.decrypt(token_a, associated_data=b"curseforge_api_key") == "super-secret-value"

    # Wrong key, wrong AAD, tampered payload, or missing version prefix must fail.
    with pytest.raises(DecryptionError):
        cipher2.decrypt(token_a, associated_data=b"curseforge_api_key")
    with pytest.raises(DecryptionError):
        cipher1.decrypt(token_a, associated_data=b"other_key")
    with pytest.raises(DecryptionError):
        cipher1.decrypt("v2:" + token_a[3:], associated_data=b"curseforge_api_key")

    tampered = token_a[:-4] + ("AAAA" if not token_a.endswith("AAAA") else "BBBB")
    with pytest.raises(DecryptionError):
        cipher1.decrypt(tampered, associated_data=b"curseforge_api_key")


async def test_rotate_database_secrets_is_atomic(tmp_settings: Settings) -> None:
    ensure_data_directories(tmp_settings.data_dir)
    run_migrations(tmp_settings.sync_database_url)

    old_cipher = SecretCipher(decode_master_key(generate_master_key()))
    new_cipher = SecretCipher(decode_master_key(generate_master_key()))

    engine = create_db_engine(tmp_settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            await set_encrypted_secret(db, old_cipher, "curseforge_api_key", "cf-secret-123")
            await set_encrypted_secret(db, old_cipher, "server:1:rcon", "rcon-secret-456")
            await db.commit()
    finally:
        await engine.dispose()

    rotated = rotate_database_secrets(tmp_settings.sync_database_url, old_cipher, new_cipher)
    assert rotated == 2

    engine = create_db_engine(tmp_settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            assert (
                await get_encrypted_secret(db, new_cipher, "curseforge_api_key") == "cf-secret-123"
            )
            assert await get_encrypted_secret(db, new_cipher, "server:1:rcon") == "rcon-secret-456"
            with pytest.raises(DecryptionError):
                await get_encrypted_secret(db, old_cipher, "curseforge_api_key")
    finally:
        await engine.dispose()


def test_load_master_key_auto_generates_on_fresh_db(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_data_directories(data_dir)
    key_file = tmp_path / "secrets" / "master.key"

    settings = Settings(
        data_dir=data_dir,
        master_key_file=key_file,
        master_key=None,
    )
    first_key = load_master_key(settings)
    assert len(first_key) == 32
    assert key_file.is_file()
    assert stat.S_IMODE(os.stat(key_file).st_mode) == 0o600
    assert load_master_key(settings) == first_key


def test_load_master_key_fails_fast_if_db_exists_and_key_missing(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_data_directories(data_dir)
    (data_dir / "app" / "voxelpod.db").write_bytes(b"sqlite-placeholder")
    key_file = tmp_path / "secrets" / "master.key"

    settings = Settings(
        data_dir=data_dir,
        master_key_file=key_file,
        master_key=None,
    )
    with pytest.raises(MasterKeyError, match="existing database"):
        load_master_key(settings)
    assert not key_file.exists()


def test_load_master_key_env_fallback_when_default_file_missing(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_data_directories(data_dir)
    key_file = tmp_path / "secrets" / "master.key"
    env_key = generate_master_key()

    settings = Settings(
        data_dir=data_dir,
        master_key_file=key_file,
        master_key=SecretStr(env_key),
    )
    assert load_master_key(settings) == decode_master_key(env_key)
    assert not key_file.exists()
