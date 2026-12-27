"""Tests for two-tier rate limiting (per IP and per normalized username)."""

from __future__ import annotations

import logging
import re

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.rate_limit import AuthRateLimiter


class FakeClock:
    def __init__(self, now: float = 1000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token not logged")


async def test_two_tier_login_rate_limiting_and_recovery(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    clock = FakeClock()
    limiter = AuthRateLimiter(clock=clock)
    app = create_app(settings=tmp_settings, provider=FakeServerProvider(), rate_limiter=limiter)

    with TestClient(app, base_url="http://localhost:8000") as client:
        token = _extract_setup_token(caplog)
        setup_resp = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": token,
                "username": "Admin",
                "password": "very-strong-password-123",
            },
        )
        assert setup_resp.status_code == 201

        # Username tier: 5 failed attempts for 'Admin' (case-insensitive) trigger 429 on the 6th.
        for _ in range(5):
            resp = client.post(
                "/api/auth/login",
                headers={"Origin": "http://localhost:8000"},
                json={"username": "admin", "password": "wrong-password-123"},
            )
            assert resp.status_code == 401

        blocked_user = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "ADMIN", "password": "very-strong-password-123"},
        )
        assert blocked_user.status_code == 429
        assert int(blocked_user.headers["retry-after"]) >= 1

        # Advance past 60s window and verify successful login clears failure bucket.
        clock.advance(61.0)
        ok_login = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "admin", "password": "very-strong-password-123"},
        )
        assert ok_login.status_code == 200

    # Unit-level check of rotating IPs hitting the same username (e.g. playit.gg/distributed).
    fresh_limiter = AuthRateLimiter(clock=clock)
    for idx in range(5):
        allowed, _ = await fresh_limiter.check_login(f"198.51.100.{idx}", "admin")
        assert allowed is True
        await fresh_limiter.record_login_failure("admin")

    allowed_6th, retry_6th = await fresh_limiter.check_login("198.51.100.99", "admin")
    assert allowed_6th is False
    assert retry_6th >= 1

    # Per-IP limit (10 attempts across distinct usernames).
    ip_limiter = AuthRateLimiter(clock=clock)
    for idx in range(10):
        allowed, _ = await ip_limiter.check_login("203.0.113.10", f"user{idx}")
        assert allowed is True
    allowed_11th, retry_11th = await ip_limiter.check_login("203.0.113.10", "user99")
    assert allowed_11th is False
    assert retry_11th >= 1


async def test_mfa_rate_limiting_buckets() -> None:
    clock = FakeClock()
    limiter = AuthRateLimiter(clock=clock)

    for _ in range(5):
        allowed, _ = await limiter.check_mfa("198.51.100.1", "admin")
        assert allowed is True
        await limiter.record_mfa_failure("admin")

    blocked, retry = await limiter.check_mfa("198.51.100.2", "admin")
    assert blocked is False
    assert retry >= 1

    await limiter.reset_mfa_failures("admin")
    allowed_after_reset, _ = await limiter.check_mfa("198.51.100.2", "admin")
    assert allowed_after_reset is True

    ip_limiter = AuthRateLimiter(clock=clock)
    for idx in range(10):
        allowed, _ = await ip_limiter.check_mfa("203.0.113.50", f"user{idx}")
        assert allowed is True
    ip_blocked, ip_retry = await ip_limiter.check_mfa("203.0.113.50", "user99")
    assert ip_blocked is False
    assert ip_retry >= 1
