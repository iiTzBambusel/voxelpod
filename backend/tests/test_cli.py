"""Tests for voxelpod-cli subcommands (generate-key, rotate-key, reset-password)."""

from __future__ import annotations

import io
import logging
import re
import stat
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr

from app.cli import main as cli_main
from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.crypto import (
    DecryptionError,
    SecretCipher,
    decode_master_key,
    generate_master_key,
)
from app.security.paths import ensure_data_directories
from app.services.secrets import get_encrypted_secret, set_encrypted_secret


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token not logged")


def test_cli_generate_key_stdout_and_file_permissions(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    rc = cli_main(["generate-key"])
    assert rc == 0
    stdout = capsys.readouterr().out.strip()
    assert len(decode_master_key(stdout)) == 32

    key_file = tmp_path / "keys" / "master.key"
    assert cli_main(["generate-key", "--output", key_file.as_posix()]) == 0
    assert key_file.exists()
    mode = stat.S_IMODE(key_file.stat().st_mode)
    assert mode == 0o600

    # Refuses overwrite without --force.
    assert cli_main(["generate-key", "--output", key_file.as_posix()]) == 1
    assert cli_main(["generate-key", "--output", key_file.as_posix(), "--force"]) == 0


async def test_cli_rotate_key(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    ensure_data_directories(data_dir)
    old_key = generate_master_key()
    new_key = generate_master_key()

    old_file = tmp_path / "old.key"
    new_file = tmp_path / "new.key"
    old_file.write_text(f"{old_key}\n", encoding="utf-8")
    new_file.write_text(f"{new_key}\n", encoding="utf-8")

    settings = Settings(
        data_dir=data_dir,
        host_data_dir=data_dir.as_posix(),
        master_key=SecretStr(old_key),
    )
    run_migrations(settings.sync_database_url)

    old_cipher = SecretCipher(decode_master_key(old_key))
    new_cipher = SecretCipher(decode_master_key(new_key))

    engine = create_db_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            await set_encrypted_secret(db, old_cipher, "curseforge_api_key", "cf-api-key-xyz")
            await db.commit()
    finally:
        await engine.dispose()

    rc = cli_main(
        [
            "rotate-key",
            "--data-dir",
            data_dir.as_posix(),
            "--old-key-file",
            old_file.as_posix(),
            "--new-key-file",
            new_file.as_posix(),
        ]
    )
    assert rc == 0

    engine = create_db_engine(settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            assert (
                await get_encrypted_secret(db, new_cipher, "curseforge_api_key") == "cf-api-key-xyz"
            )
            with pytest.raises(DecryptionError):
                await get_encrypted_secret(db, old_cipher, "curseforge_api_key")
    finally:
        await engine.dispose()


def test_cli_reset_password_revokes_sessions(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        token = _extract_setup_token(caplog)
        setup_resp = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": token,
                "username": "admin",
                "password": "initial-password-1234",
            },
        )
        assert setup_resp.status_code == 201
        assert client.get("/api/auth/me").status_code == 200

        monkeypatch.setattr("sys.stdin", io.StringIO("brand-new-password-5678\n"))
        rc = cli_main(
            [
                "reset-password",
                "admin",
                "--data-dir",
                tmp_settings.data_dir.as_posix(),
                "--password-stdin",
            ]
        )
        assert rc == 0

        # Active session must be revoked.
        assert client.get("/api/auth/me").status_code == 401

        # Old password rejected, new password accepted.
        assert (
            client.post(
                "/api/auth/login",
                headers={"Origin": "http://localhost:8000"},
                json={"username": "admin", "password": "initial-password-1234"},
            ).status_code
            == 401
        )
        assert (
            client.post(
                "/api/auth/login",
                headers={"Origin": "http://localhost:8000"},
                json={"username": "admin", "password": "brand-new-password-5678"},
            ).status_code
            == 200
        )
