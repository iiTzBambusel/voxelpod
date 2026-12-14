"""Security and functional tests for encrypted CurseForge API key settings."""

from __future__ import annotations

import logging
import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.crypto import SecretCipher, decode_master_key, generate_master_key
from app.services.modpacks import ModpackHubService
from app.services.secrets import CURSEFORGE_API_KEY_SECRET, rotate_database_secrets


def _setup_and_login(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    token = ""
    for record in reversed(caplog.records):
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            token = match.group(1)
            break
    assert token
    resp = client.post(
        "/api/setup",
        headers={"Origin": "http://localhost:8000"},
        json={
            "setup_token": token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


async def test_curseforge_key_encrypted_storage_never_exposed_and_rotatable(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
    )

    def cf_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") == "$2a$10$validcurseforgeapikey":
            return httpx.Response(200, json={"data": {"id": 432}})
        return httpx.Response(403, json={"error": "Forbidden"})

    hub = ModpackHubService(transport=httpx.MockTransport(cf_handler))
    app = create_app(settings=settings, provider=FakeServerProvider(), modpack_hub=hub)

    try:
        with TestClient(app, base_url="http://localhost:8000") as client:
            unauth = client.get("/api/settings/curseforge")
            assert unauth.status_code == 401

            csrf = _setup_and_login(client, caplog)

            initial = client.get("/api/settings/curseforge")
            assert initial.status_code == 200
            assert initial.headers.get("cache-control") == "no-store"
            assert initial.json() == {"configured": False, "updated_at": None}

            # Missing CSRF token is rejected.
            no_csrf = client.put(
                "/api/settings/curseforge",
                headers={"Origin": "http://localhost:8000"},
                json={"api_key": "$2a$10$validcurseforgeapikey", "verify": True},
            )
            assert no_csrf.status_code == 403

            # Invalid CurseForge key fails verification with 400.
            bad_key = client.put(
                "/api/settings/curseforge",
                headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
                json={"api_key": "invalid-cf-key-999", "verify": True},
            )
            assert bad_key.status_code == 400

            # Valid key is saved encrypted and never echoed back.
            saved = client.put(
                "/api/settings/curseforge",
                headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
                json={"api_key": "$2a$10$validcurseforgeapikey", "verify": True},
            )
            assert saved.status_code == 200
            assert saved.headers.get("cache-control") == "no-store"
            assert saved.json()["configured"] is True
            assert "$2a$10$validcurseforgeapikey" not in saved.text

            status_resp = client.get("/api/settings/curseforge")
            assert status_resp.status_code == 200
            assert status_resp.json()["configured"] is True
            assert "$2a$10$validcurseforgeapikey" not in status_resp.text

            # Key rotation works transparently for the CurseForge secret.
            assert settings.master_key is not None
            old_cipher = SecretCipher(decode_master_key(settings.master_key.get_secret_value()))
            new_cipher = SecretCipher(decode_master_key(generate_master_key()))
            rotated_count = rotate_database_secrets(
                settings.sync_database_url,
                old_cipher,
                new_cipher,
            )
            assert rotated_count == 1
            # Verify encrypted row decrypts with new_cipher.
            from sqlalchemy import create_engine, select

            from app.models.secret import AppSecret

            eng = create_engine(settings.sync_database_url)
            try:
                with eng.connect() as conn:
                    val = conn.execute(
                        select(AppSecret.encrypted_value).where(
                            AppSecret.key == CURSEFORGE_API_KEY_SECRET
                        )
                    ).scalar_one()
                    assert val.startswith("v1:")
                    assert (
                        new_cipher.decrypt(
                            val, associated_data=CURSEFORGE_API_KEY_SECRET.encode("utf-8")
                        )
                        == "$2a$10$validcurseforgeapikey"
                    )
            finally:
                eng.dispose()

            deleted = client.delete(
                "/api/settings/curseforge",
                headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
            )
            assert deleted.status_code == 200
            assert deleted.json() == {"configured": False, "updated_at": None}
    finally:
        await hub.aclose()
