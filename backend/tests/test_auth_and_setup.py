"""Tests for fail-fast startup, first-run setup wizard, login, and sessions."""

from __future__ import annotations

import logging
import re
from datetime import UTC, datetime, timedelta
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory
from app.main import create_app
from app.models.auth import User, UserSession
from app.providers.fake import FakeServerProvider
from app.security.crypto import MasterKeyError
from app.services.auth import hash_session_token, validate_and_touch_session


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token banner was not logged at startup")


def test_app_startup_fails_fast_without_master_key(tmp_path: Path) -> None:
    data_dir = tmp_path / "data"
    data_dir.mkdir(parents=True, exist_ok=True)
    settings = Settings(
        data_dir=data_dir,
        host_data_dir=data_dir.as_posix(),
        master_key=None,
        master_key_file=None,
    )
    app = create_app(settings=settings, provider=FakeServerProvider())
    with pytest.raises(MasterKeyError):
        with TestClient(app):
            pass


async def test_setup_login_session_hashes_and_logout_flow(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        setup_token = _extract_setup_token(caplog)

        status_resp = client.get("/api/setup/status")
        assert status_resp.status_code == 200
        assert status_resp.json() == {"setup_required": True}

        # Unauthenticated /api/auth/me must return 401.
        assert client.get("/api/auth/me").status_code == 401

        # Wrong setup token is rejected with 403.
        bad_setup = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": "wrong-token",
                "username": "AdminUser",
                "password": "correct-horse-battery-staple",
            },
        )
        assert bad_setup.status_code == 403

        # Weak password is rejected with 422.
        weak_setup = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": setup_token,
                "username": "AdminUser",
                "password": "short",
            },
        )
        assert weak_setup.status_code == 422

        # Valid setup succeeds, sets HttpOnly cookie, and locks setup permanently.
        ok_setup = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": setup_token,
                "username": "AdminUser",
                "password": "correct-horse-battery-staple",
            },
        )
        assert ok_setup.status_code == 201
        payload = ok_setup.json()
        assert payload["user"]["username"] == "AdminUser"
        assert payload["user"]["role"] == "admin"
        csrf_token = payload["csrf_token"]

        set_cookie = ok_setup.headers.get("set-cookie", "")
        assert "HttpOnly" in set_cookie
        assert "SameSite=lax" in set_cookie

        raw_cookie_token = client.cookies.get(tmp_settings.session_cookie_name)
        assert raw_cookie_token is not None

        assert client.get("/api/setup/status").json() == {"setup_required": False}
        locked_setup = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": setup_token,
                "username": "AnotherAdmin",
                "password": "correct-horse-battery-staple",
            },
        )
        assert locked_setup.status_code == 403

        # Verify database stores Argon2id hash and SHA-256 session hash (no plaintext secrets).
        engine = create_db_engine(tmp_settings.database_url)
        try:
            session_factory = create_session_factory(engine)
            async with session_factory() as db:
                db_user = (await db.execute(select(User))).scalar_one()
                assert db_user.password_hash.startswith("$argon2id$")
                assert "correct-horse-battery-staple" not in db_user.password_hash

                db_session = (await db.execute(select(UserSession))).scalar_one()
                assert db_session.token_hash != raw_cookie_token
                assert db_session.token_hash == hash_session_token(raw_cookie_token)
        finally:
            await engine.dispose()

        # Logout current session.
        logout_resp = client.post(
            "/api/auth/logout",
            headers={
                "Origin": "http://localhost:8000",
                "X-CSRF-Token": csrf_token,
            },
        )
        assert logout_resp.status_code == 200
        assert client.get("/api/auth/me").status_code == 401

        # Uniform 401 for wrong password and unknown username.
        wrong_pw = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "adminuser", "password": "wrong-password-12345"},
        )
        unknown_user = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "does-not-exist", "password": "wrong-password-12345"},
        )
        assert wrong_pw.status_code == 401
        assert unknown_user.status_code == 401
        assert wrong_pw.json() == unknown_user.json()

        # Login with case-insensitive username succeeds; logout-all revokes multiple sessions.
        login1 = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "adminuser", "password": "correct-horse-battery-staple"},
        )
        assert login1.status_code == 200
        csrf1 = login1.json()["csrf_token"]

        with TestClient(app, base_url="http://localhost:8000") as second_client:
            login2 = second_client.post(
                "/api/auth/login",
                headers={"Origin": "http://localhost:8000"},
                json={"username": "AdminUser", "password": "correct-horse-battery-staple"},
            )
            assert login2.status_code == 200
            assert second_client.get("/api/auth/me").status_code == 200

            logout_all = client.post(
                "/api/auth/logout-all",
                headers={
                    "Origin": "http://localhost:8000",
                    "X-CSRF-Token": csrf1,
                },
            )
            assert logout_all.status_code == 200
            assert client.get("/api/auth/me").status_code == 401
            assert second_client.get("/api/auth/me").status_code == 401


async def test_session_sliding_and_absolute_expiry(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        setup_token = _extract_setup_token(caplog)
        resp = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": setup_token,
                "username": "admin",
                "password": "very-strong-password-123",
            },
        )
        assert resp.status_code == 201
        raw_token = client.cookies.get(tmp_settings.session_cookie_name)
        assert raw_token is not None

    engine = create_db_engine(tmp_settings.database_url)
    try:
        session_factory = create_session_factory(engine)
        async with session_factory() as db:
            now = datetime.now(UTC)
            # Within sliding window: valid and slides forward.
            valid = await validate_and_touch_session(
                db,
                raw_token,
                tmp_settings,
                now=now + timedelta(days=3),
            )
            assert valid is not None
            await db.commit()

            # Past absolute expiration (30 days): rejected and deleted.
            expired = await validate_and_touch_session(
                db,
                raw_token,
                tmp_settings,
                now=now + timedelta(days=31),
            )
            assert expired is None
            await db.commit()
    finally:
        await engine.dispose()
