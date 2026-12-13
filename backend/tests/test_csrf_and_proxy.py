"""Tests for CSRF tokens, Origin checks, Trusted Proxies, and security headers."""

from __future__ import annotations

import logging
import re
from types import SimpleNamespace

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.network import get_client_ip, is_https_request, should_set_secure_cookie


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token not logged")


def test_csrf_and_origin_enforcement(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = tmp_settings.model_copy(update={"public_url": "https://panel.example.com"})
    app = create_app(settings=settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        token = _extract_setup_token(caplog)
        setup_resp = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": token,
                "username": "admin",
                "password": "very-strong-password-123",
            },
        )
        assert setup_resp.status_code == 201
        csrf_token = setup_resp.json()["csrf_token"]

        # Security headers present on auth endpoints.
        assert setup_resp.headers["x-content-type-options"] == "nosniff"
        assert setup_resp.headers["x-frame-options"] == "DENY"
        assert setup_resp.headers["referrer-policy"] == "same-origin"
        assert setup_resp.headers["cache-control"] == "no-store"

        # Missing CSRF header -> 403.
        no_csrf = client.post(
            "/api/auth/logout",
            headers={"Origin": "http://localhost:8000"},
        )
        assert no_csrf.status_code == 403

        # Wrong CSRF header -> 403.
        bad_csrf = client.post(
            "/api/auth/logout",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": "wrong"},
        )
        assert bad_csrf.status_code == 403

        # Cross-site Origin -> 403 even with valid CSRF token.
        bad_origin = client.post(
            "/api/auth/logout",
            headers={"Origin": "https://evil.example", "X-CSRF-Token": csrf_token},
        )
        assert bad_origin.status_code == 403

        # Configured VOXELPOD_PUBLIC_URL origin is accepted.
        ok_public_origin = client.post(
            "/api/auth/logout",
            headers={"Origin": "https://panel.example.com", "X-CSRF-Token": csrf_token},
        )
        assert ok_public_origin.status_code == 200


def test_trusted_proxy_headers_ignored_from_untrusted_peer(tmp_settings: Settings) -> None:
    untrusted_settings = tmp_settings.model_copy(update={"trusted_proxies": "10.0.0.0/8"})
    fake_request = SimpleNamespace(
        client=SimpleNamespace(host="203.0.113.50"),
        headers={
            "x-forwarded-for": "198.51.100.99",
            "x-forwarded-proto": "https",
        },
        url=SimpleNamespace(scheme="http"),
    )
    assert get_client_ip(fake_request, untrusted_settings) == "203.0.113.50"  # type: ignore[arg-type]
    assert is_https_request(fake_request, untrusted_settings) is False  # type: ignore[arg-type]
    assert should_set_secure_cookie(fake_request, untrusted_settings) is False  # type: ignore[arg-type]


def test_trusted_proxy_headers_honored_from_configured_cidr(tmp_settings: Settings) -> None:
    trusted_settings = tmp_settings.model_copy(
        update={"trusted_proxies": "10.0.0.0/8,172.18.0.0/16"}
    )
    fake_request = SimpleNamespace(
        client=SimpleNamespace(host="172.18.0.5"),
        headers={
            "x-forwarded-for": "198.51.100.42, 10.0.0.2",
            "x-forwarded-proto": "https",
        },
        url=SimpleNamespace(scheme="http"),
    )
    assert get_client_ip(fake_request, trusted_settings) == "198.51.100.42"  # type: ignore[arg-type]
    assert is_https_request(fake_request, trusted_settings) is True  # type: ignore[arg-type]
    assert should_set_secure_cookie(fake_request, trusted_settings) is True  # type: ignore[arg-type]
