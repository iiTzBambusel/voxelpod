"""Unit and API tests for GitHub release update checks."""

from __future__ import annotations

import re

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.updates import UpdateCheckService, parse_stable_semver, sanitize_release_url

BASE_URL = "http://localhost:8000"
ORIGIN = {"Origin": BASE_URL}


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> None:
    setup_token = ""
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            setup_token = match.group(1)
            break
    assert setup_token

    resp = client.post(
        "/api/setup",
        headers=ORIGIN,
        json={
            "setup_token": setup_token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201


def test_parse_stable_semver_and_url_sanitizer() -> None:
    assert parse_stable_semver("v0.2.1") == (0, 2, 1)
    assert parse_stable_semver("1.4.0") == (1, 4, 0)
    assert parse_stable_semver("v0.3.0-rc1") is None
    assert parse_stable_semver("invalid") is None

    valid_url = "https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.2.2"
    assert sanitize_release_url(valid_url, "0.2.2") == valid_url
    assert (
        sanitize_release_url("https://evil.example/phish", "0.2.2")
        == "https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.2.2"
    )
    assert (
        sanitize_release_url("javascript:alert(1)", "0.2.2")
        == "https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.2.2"
    )


def test_updates_endpoint_requires_auth_and_reports_newer_release(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    calls = 0

    def handler(_request: httpx.Request) -> httpx.Response:
        nonlocal calls
        calls += 1
        return httpx.Response(
            200,
            headers={"ETag": '"v99.1.0"'},
            json={
                "tag_name": "v99.1.0",
                "name": "VoxelPod v99.1.0",
                "html_url": "https://evil.example/redirect",
                "body": "### Added\n- Great feature\x00\n",
                "published_at": "2026-12-19T12:00:00Z",
                "draft": False,
                "prerelease": False,
            },
        )

    service = UpdateCheckService(
        current_version="0.2.1",
        enabled=True,
        ttl_seconds=3600.0,
        refresh_cooldown_seconds=60.0,
        transport=httpx.MockTransport(handler),
    )
    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        update_service=service,
    )

    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/system/updates").status_code == 401

        _bootstrap_client(client, caplog)

        first = client.get("/api/system/updates")
        assert first.status_code == 200
        assert first.headers.get("Cache-Control") == "no-store"
        data = first.json()
        assert data["enabled"] is True
        assert data["current_version"] == "0.2.1"
        assert data["deployment_mode"] in ("docker", "native")
        assert data["latest_version"] == "99.1.0"
        assert data["update_available"] is True
        assert data["release_name"] == "VoxelPod v99.1.0"
        assert (
            data["release_url"] == "https://github.com/iiTzBambusel/voxelpod/releases/tag/v99.1.0"
        )
        assert data["release_notes"] == "### Added\n- Great feature"
        assert data["check_failed"] is False
        assert calls == 1

        # Second call uses TTL cache; refresh=true within cooldown also uses cache.
        second = client.get("/api/system/updates")
        third = client.get("/api/system/updates", params={"refresh": "true"})
        assert second.status_code == 200
        assert third.status_code == 200
        assert calls == 1


@pytest.mark.asyncio
async def test_update_service_same_version_prerelease_offline_disabled_and_cooldown() -> None:
    # 1. Same version & prerelease -> update_available=False
    mode = "same"

    def handler(request: httpx.Request) -> httpx.Response:
        if mode == "same":
            return httpx.Response(
                200,
                headers={"ETag": '"same-etag"'},
                json={"tag_name": "v0.2.1", "draft": False, "prerelease": False},
            )
        if mode == "304":
            assert request.headers.get("If-None-Match") == '"same-etag"'
            return httpx.Response(304)
        if mode == "prerelease":
            return httpx.Response(
                200,
                json={"tag_name": "v9.0.0", "draft": False, "prerelease": True},
            )
        if mode == "error":
            return httpx.Response(503)
        raise httpx.ConnectError("offline")

    svc = UpdateCheckService(
        current_version="0.2.1",
        enabled=True,
        deployment_mode="native",
        ttl_seconds=3600.0,
        refresh_cooldown_seconds=0.0,
        transport=httpx.MockTransport(handler),
    )
    try:
        res_same = await svc.check()
        assert res_same.deployment_mode == "native"
        assert res_same.update_available is False
        assert res_same.latest_version == "0.2.1"
        assert res_same.check_failed is False

        mode = "304"
        res_304 = await svc.check(force_refresh=True)
        assert res_304.latest_version == "0.2.1"
        assert res_304.check_failed is False

        mode = "prerelease"
        res_pre = await svc.check(force_refresh=True)
        assert res_pre.update_available is False
        assert res_pre.check_failed is False

        mode = "error"
        res_err = await svc.check(force_refresh=True)
        assert res_err.update_available is False
        assert res_err.check_failed is True

        mode = "offline"
        res_off = await svc.check(force_refresh=True)
        assert res_off.update_available is False
        assert res_off.check_failed is True
    finally:
        await svc.aclose()

    # 2. Disabled update check -> zero upstream calls
    called = False

    def fail_if_called(_request: httpx.Request) -> httpx.Response:
        nonlocal called
        called = True
        return httpx.Response(200)

    disabled_svc = UpdateCheckService(
        current_version="0.2.1",
        enabled=False,
        transport=httpx.MockTransport(fail_if_called),
    )
    try:
        res_disabled = await disabled_svc.check(force_refresh=True)
        assert res_disabled.enabled is False
        assert res_disabled.update_available is False
        assert res_disabled.check_failed is False
        assert called is False
    finally:
        await disabled_svc.aclose()
