"""Comprehensive tests for optional TOTP 2FA, recovery codes, replay protection, and rate limits."""

from __future__ import annotations

import logging
import re
import time
from typing import Any

import pytest
from fastapi.testclient import TestClient

from app.cli import main as cli_main
from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.crypto import generate_master_key
from app.security.rate_limit import AuthRateLimiter
from app.security.totp import (
    build_provisioning_uri,
    build_qr_matrix,
    decode_totp_secret,
    generate_totp_code,
    generate_totp_secret,
    verify_totp_code,
)
from app.services.audit import sanitize_details

_ORIGIN = {"Origin": "http://localhost:8000"}
_PASSWORD = "correct-horse-battery-staple"  # noqa: S105 - test fixture password


class _FakeClock:
    def __init__(self, now: float = 2000.0) -> None:
        self.now = now

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


class _SpyWebhookService:
    def __init__(self) -> None:
        self.security_alerts: list[dict[str, Any]] = []

    def notify_security_alert(
        self,
        *,
        event_label: str,
        username: str | None,
        ip_address: str | None,
        retry_after: int | None = None,
    ) -> None:
        self.security_alerts.append(
            {
                "event_label": event_label,
                "username": username,
                "ip_address": ip_address,
                "retry_after": retry_after,
            }
        )

    async def shutdown(self) -> None:
        return None

    async def aclose(self) -> None:
        return None


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in reversed(caplog.records):
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token banner not found")


def _setup_admin(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    *,
    username: str = "AdminUser",
    password: str = _PASSWORD,
) -> str:
    token = _extract_setup_token(caplog)
    resp = client.post(
        "/api/setup",
        headers=_ORIGIN,
        json={"setup_token": token, "username": username, "password": password},
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def _fresh_totp_code(secret: str, *, min_step: int | None = None) -> str:
    now = time.time()
    step = int(now) // 30
    if min_step is not None and step <= min_step:
        ts = float((min_step + 1) * 30)
    else:
        ts = now
    return generate_totp_code(secret, timestamp=ts)


def test_totp_primitives_and_qr_matrix() -> None:
    secret = generate_totp_secret()
    assert len(decode_totp_secret(secret)) == 20

    uri = build_provisioning_uri(secret, "admin")
    assert uri.startswith("otpauth://totp/VoxelPod:admin?")
    assert "issuer=VoxelPod" in uri
    assert "digits=6" in uri
    assert "period=30" in uri

    base_ts = 1_700_000_010.0  # step 56_666_667
    code = generate_totp_code(secret, timestamp=base_ts)
    assert re.fullmatch(r"\d{6}", code)
    assert verify_totp_code(secret, code, timestamp=base_ts) == int(base_ts) // 30
    # +/- 1 step window accepted, +/- 2 steps rejected.
    assert verify_totp_code(secret, code, timestamp=base_ts + 30.0) == int(base_ts) // 30
    assert verify_totp_code(secret, code, timestamp=base_ts - 30.0) == int(base_ts) // 30
    assert verify_totp_code(secret, code, timestamp=base_ts + 60.0) is None
    assert verify_totp_code(secret, code, timestamp=base_ts - 60.0) is None

    matrix = build_qr_matrix(uri)
    assert len(matrix) >= 21
    assert all(len(row) == len(matrix) for row in matrix)
    assert all(set(row) <= {"0", "1"} for row in matrix)


def test_audit_redacts_mfa_keys() -> None:
    encoded = sanitize_details(
        {
            "totp": "123456",
            "recovery_code": "ABCDE-FGHIJ",
            "mfa_code": "654321",
            "otpauth": "otpauth://totp/VoxelPod:admin?secret=XYZ",
            "safe": "ok",
        }
    )
    assert encoded is not None
    assert "123456" not in encoded
    assert "ABCDE-FGHIJ" not in encoded
    assert "654321" not in encoded
    assert "secret=XYZ" not in encoded
    assert '"safe":"ok"' in encoded


def test_mfa_full_lifecycle_replay_recovery_and_disable(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    clock = _FakeClock()
    limiter = AuthRateLimiter(clock=clock)
    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        rate_limiter=limiter,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_admin(client, caplog)

        # Initial MFA status is disabled and sets Cache-Control: no-store.
        status_resp = client.get("/api/auth/mfa/status")
        assert status_resp.status_code == 200
        assert status_resp.headers.get("cache-control") == "no-store"
        assert status_resp.json() == {
            "enabled": False,
            "enabled_at": None,
            "recovery_codes_remaining": 0,
        }

        # Open a second session to verify verify-setup revokes other sessions.
        with TestClient(app, base_url="http://localhost:8000") as other_client:
            other_login = other_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "AdminUser", "password": _PASSWORD},
            )
            assert other_login.status_code == 200
            assert other_login.json()["mfa_required"] is False
            assert other_client.get("/api/auth/me").status_code == 200

            # Wrong password rejected with 403 on setup start.
            bad_setup = client.post(
                "/api/auth/mfa/setup",
                headers={**_ORIGIN, "X-CSRF-Token": csrf},
                json={"current_password": "wrong-password-1234"},
            )
            assert bad_setup.status_code == 403

            # Start setup with valid password.
            setup_resp = client.post(
                "/api/auth/mfa/setup",
                headers={**_ORIGIN, "X-CSRF-Token": csrf},
                json={"current_password": _PASSWORD},
            )
            assert setup_resp.status_code == 200
            setup_data = setup_resp.json()
            secret = setup_data["secret"]
            assert setup_data["otpauth_uri"].startswith("otpauth://totp/")
            assert len(setup_data["qr_matrix"]) >= 21

            # Wrong verification code fails.
            bad_verify = client.post(
                "/api/auth/mfa/verify-setup",
                headers={**_ORIGIN, "X-CSRF-Token": csrf},
                json={"code": "000000"},
            )
            assert bad_verify.status_code == 400

            # Valid code enables MFA, returns 8 recovery codes, and revokes other_client.
            step0 = int(time.time()) // 30
            code0 = generate_totp_code(secret, timestamp=float(step0 * 30))
            ok_verify = client.post(
                "/api/auth/mfa/verify-setup",
                headers={**_ORIGIN, "X-CSRF-Token": csrf},
                json={"code": code0},
            )
            assert ok_verify.status_code == 200
            recovery_codes = ok_verify.json()["recovery_codes"]
            assert len(recovery_codes) == 8
            assert all(re.fullmatch(r"[A-Z2-9]{5}-[A-Z2-9]{5}", c) for c in recovery_codes)

            # Current session stays active; other session was revoked.
            assert client.get("/api/auth/me").status_code == 200
            assert client.get("/api/auth/me").json()["user"]["mfa_enabled"] is True
            assert other_client.get("/api/auth/me").status_code == 401

        # Status reflects enabled MFA and 8 recovery codes.
        status_after = client.get("/api/auth/mfa/status").json()
        assert status_after["enabled"] is True
        assert status_after["recovery_codes_remaining"] == 8

        # Two-step login in a fresh client.
        with TestClient(app, base_url="http://localhost:8000") as login_client:
            step1 = login_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "adminuser", "password": _PASSWORD},
            )
            assert step1.status_code == 200
            step1_data = step1.json()
            assert step1_data["mfa_required"] is True
            mfa_token = step1_data["mfa_token"]
            assert login_client.get("/api/auth/me").status_code == 401

            # Replay of code0 (same step as setup) must be rejected!
            replay_resp = login_client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={"mfa_token": mfa_token, "code": code0},
            )
            assert replay_resp.status_code == 401
            assert replay_resp.headers.get("cache-control") == "no-store"

            # Next step TOTP code succeeds (use +1 step via verify_totp_code tolerance window).
            code1 = generate_totp_code(secret, timestamp=float((step0 + 1) * 30))
            step2 = login_client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={"mfa_token": mfa_token, "code": code1},
            )
            assert step2.status_code == 200
            assert step2.json()["mfa_required"] is False
            assert step2.json()["user"]["mfa_enabled"] is True
            assert login_client.get("/api/auth/me").status_code == 200

        # Recovery code login (tolerant of lowercase + missing dash), single-use.
        with TestClient(app, base_url="http://localhost:8000") as rec_client:
            s1 = rec_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "AdminUser", "password": _PASSWORD},
            ).json()
            used_code = recovery_codes[0]
            s2 = rec_client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={
                    "mfa_token": s1["mfa_token"],
                    "code": used_code.lower().replace("-", " "),
                },
            )
            assert s2.status_code == 200
            assert client.get("/api/auth/mfa/status").json()["recovery_codes_remaining"] == 7

            # Reusing the same recovery code fails.
            s1_again = rec_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "AdminUser", "password": _PASSWORD},
            ).json()
            reuse = rec_client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={"mfa_token": s1_again["mfa_token"], "code": used_code},
            )
            assert reuse.status_code == 401

        # Regenerating recovery codes requires TOTP (not a recovery code).
        bad_regen = client.post(
            "/api/auth/mfa/recovery-codes/regenerate",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"current_password": _PASSWORD, "code": recovery_codes[1]},
        )
        assert bad_regen.status_code == 401

        # Advance clock past 5-minute MFA rate-limit window before testing challenge exhaustion.
        clock.advance(301.0)
        # Challenge exhaustion: 5 wrong attempts destroy the challenge.
        with TestClient(app, base_url="http://localhost:8000") as brute_client:
            ch = brute_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "AdminUser", "password": _PASSWORD},
            ).json()
            for _ in range(5):
                fail = brute_client.post(
                    "/api/auth/login/mfa",
                    headers=_ORIGIN,
                    json={"mfa_token": ch["mfa_token"], "code": "000000"},
                )
                assert fail.status_code == 401
            after_exhaust = brute_client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={"mfa_token": ch["mfa_token"], "code": recovery_codes[2]},
            )
            assert after_exhaust.status_code == 401

        # Advance clock past 5-minute MFA rate-limit window, then disable 2FA via recovery code.
        clock.advance(301.0)
        disable_resp = client.post(
            "/api/auth/mfa/disable",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"current_password": _PASSWORD, "code": recovery_codes[3]},
        )
        assert disable_resp.status_code == 200
        assert client.get("/api/auth/mfa/status").json()["enabled"] is False

        # Login is single-step again.
        final_login = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": _PASSWORD},
        )
        assert final_login.status_code == 200
        assert final_login.json()["mfa_required"] is False

        # Verify key MFA audit actions were recorded.
        audit_actions = [
            item["action"] for item in client.get("/api/audit?page_size=50").json()["items"]
        ]
        for expected in (
            "auth.mfa.setup_started",
            "auth.mfa.enabled",
            "auth.login.mfa_required",
            "auth.mfa.replay_rejected",
            "auth.mfa.recovery_used",
            "auth.mfa.disabled",
        ):
            assert expected in audit_actions


def test_mfa_rate_limit_triggers_security_webhook_and_rotate_key(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    clock = _FakeClock()
    limiter = AuthRateLimiter(clock=clock)
    spy_webhook = _SpyWebhookService()

    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        rate_limiter=limiter,
        webhook_service=spy_webhook,  # type: ignore[arg-type]
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_admin(client, caplog)
        setup_data = client.post(
            "/api/auth/mfa/setup",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"current_password": _PASSWORD},
        ).json()
        secret = setup_data["secret"]
        step0 = int(time.time()) // 30
        code0 = generate_totp_code(secret, timestamp=float(step0 * 30))
        client.post(
            "/api/auth/mfa/verify-setup",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"code": code0},
        )

        # Trigger 5 failed MFA attempts across two challenges -> 6th hits 429 + webhook.
        ch1 = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": _PASSWORD},
        ).json()["mfa_token"]
        for _ in range(5):
            r = client.post(
                "/api/auth/login/mfa",
                headers=_ORIGIN,
                json={"mfa_token": ch1, "code": "000000"},
            )
            assert r.status_code == 401

        ch2 = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": _PASSWORD},
        ).json()["mfa_token"]
        blocked = client.post(
            "/api/auth/login/mfa",
            headers=_ORIGIN,
            json={"mfa_token": ch2, "code": "000000"},
        )
        assert blocked.status_code == 429
        assert int(blocked.headers["retry-after"]) >= 1
        assert len(spy_webhook.security_alerts) == 1
        assert spy_webhook.security_alerts[0]["event_label"] == "2FA rate limit triggered"
        assert spy_webhook.security_alerts[0]["username"] == "AdminUser"

    # Rotate master key and verify TOTP secret in app_secrets still decrypts cleanly.
    old_key = tmp_settings.master_key.get_secret_value() if tmp_settings.master_key else ""
    new_key = generate_master_key()
    monkeypatch.setenv("VOXELPOD_OLD_MFA_KEY", old_key)
    monkeypatch.setenv("VOXELPOD_NEW_MFA_KEY", new_key)
    rc = cli_main(
        [
            "rotate-key",
            "--data-dir",
            str(tmp_settings.data_dir),
            "--old-key-env",
            "VOXELPOD_OLD_MFA_KEY",
            "--new-key-env",
            "VOXELPOD_NEW_MFA_KEY",
        ]
    )
    assert rc == 0

    clock.advance(301.0)
    app_rotated = create_app(
        settings=Settings(
            data_dir=tmp_settings.data_dir,
            host_data_dir=tmp_settings.host_data_dir,
            master_key=new_key,  # type: ignore[arg-type]
            enable_docker_events=False,
        ),
        provider=FakeServerProvider(),
        rate_limiter=limiter,
    )
    with TestClient(app_rotated, base_url="http://localhost:8000") as rotated_client:
        s1 = rotated_client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": _PASSWORD},
        ).json()
        next_code = generate_totp_code(secret, timestamp=float((step0 + 1) * 30))
        s2 = rotated_client.post(
            "/api/auth/login/mfa",
            headers=_ORIGIN,
            json={"mfa_token": s1["mfa_token"], "code": next_code},
        )
        assert s2.status_code == 200


def test_mfa_regenerate_recovery_codes_deterministic(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _setup_admin(client, caplog)
        setup_data = client.post(
            "/api/auth/mfa/setup",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"current_password": _PASSWORD},
        ).json()
        secret = setup_data["secret"]
        step0 = int(time.time()) // 30
        code0 = generate_totp_code(secret, timestamp=float(step0 * 30))
        old_codes = client.post(
            "/api/auth/mfa/verify-setup",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"code": code0},
        ).json()["recovery_codes"]

        # Regenerate with step0 + 1 (within +/-1 window, strictly > mfa_last_used_step).
        code1 = generate_totp_code(secret, timestamp=float((step0 + 1) * 30))
        regen = client.post(
            "/api/auth/mfa/recovery-codes/regenerate",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
            json={"current_password": _PASSWORD, "code": code1},
        )
        assert regen.status_code == 200
        new_codes = regen.json()["recovery_codes"]
        assert len(new_codes) == 8
        assert set(new_codes).isdisjoint(set(old_codes))

        # Old recovery code is rejected, new recovery code works for login.
        with TestClient(app, base_url="http://localhost:8000") as login_client:
            s1 = login_client.post(
                "/api/auth/login",
                headers=_ORIGIN,
                json={"username": "AdminUser", "password": _PASSWORD},
            ).json()
            assert (
                login_client.post(
                    "/api/auth/login/mfa",
                    headers=_ORIGIN,
                    json={"mfa_token": s1["mfa_token"], "code": old_codes[0]},
                ).status_code
                == 401
            )
            assert (
                login_client.post(
                    "/api/auth/login/mfa",
                    headers=_ORIGIN,
                    json={"mfa_token": s1["mfa_token"], "code": new_codes[0]},
                ).status_code
                == 200
            )
