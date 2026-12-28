"""Tests for structured API error codes and hardened 422 validation responses."""

from __future__ import annotations

import ast
import json
import logging
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.errors import ErrorCode, sanitize_validation_errors
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.security.rate_limit import AuthRateLimiter

ERROR_CODE_RE = re.compile(r"^[a-z0-9_]+(\.[a-z0-9_]+)+$")


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token banner was not logged at startup")


def test_no_raw_http_exception_calls_in_app() -> None:
    app_root = Path(__file__).resolve().parents[1] / "app"
    offenders: list[str] = []
    for path in sorted(app_root.rglob("*.py")):
        if path.name == "errors.py":
            continue
        tree = ast.parse(path.read_text(encoding="utf-8"), filename=str(path))
        for node in ast.walk(tree):
            if isinstance(node, ast.Name) and node.id == "HTTPException":
                offenders.append(f"{path.relative_to(app_root)}:{node.lineno}")
    assert offenders == []


def test_error_code_enum_format_and_uniqueness() -> None:
    values = [str(code) for code in ErrorCode]
    assert len(values) == len(set(values))
    for value in values:
        assert not value.startswith("errors.")
        assert ERROR_CODE_RE.match(value), f"Invalid ErrorCode format: {value}"


def test_sanitize_validation_errors_strips_input_and_handles_bad_values() -> None:
    raw_errors = [
        {
            "type": "value_error",
            "loc": ("body", "password"),
            "msg": "Invalid value",
            "input": b"\xff\xfeSecretPassword123!",
            "ctx": {
                "error": ValueError("boom"),
                "bad_nan": float("nan"),
                "bad_inf": float("inf"),
                "raw": b"\x80\xff",
            },
        }
    ]
    sanitized = sanitize_validation_errors(raw_errors)
    dumped = json.dumps(sanitized, allow_nan=False)
    assert "SecretPassword123!" not in dumped
    assert len(sanitized) == 1
    item = sanitized[0]
    assert "input" not in item
    assert item["loc"] == ["body", "password"]
    assert item["ctx"]["error"] == "boom"
    assert item["ctx"]["bad_nan"] == "nan"
    assert item["ctx"]["bad_inf"] == "inf"
    assert isinstance(item["ctx"]["raw"], str)


def test_app_http_exception_and_validation_endpoints(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    limiter = AuthRateLimiter()
    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        rate_limiter=limiter,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        setup_token = _extract_setup_token(caplog)

        # 1. Unauthenticated /api/auth/me -> 401 with auth.required and no error_params.
        me_resp = client.get("/api/auth/me")
        assert me_resp.status_code == 401
        me_data = me_resp.json()
        assert me_data["detail"] == "Authentication required."
        assert me_data["error_code"] == ErrorCode.AUTH_REQUIRED
        assert "error_params" not in me_data

        # 2. Validation error (422) strips raw input (including secrets).
        secret_pw = "TopSecretPassword123!"
        val_resp = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"password": secret_pw},
        )
        assert val_resp.status_code == 422
        assert secret_pw not in val_resp.text
        val_data = val_resp.json()
        assert val_data["error_code"] == ErrorCode.VALIDATION_FAILED
        assert isinstance(val_data["detail"], list)
        assert len(val_data["detail"]) > 0
        for item in val_data["detail"]:
            assert "input" not in item

        # 3. Invalid raw UTF-8 bytes in JSON body -> clean 400 (never 500).
        raw_resp = client.post(
            "/api/auth/login",
            headers={
                "Origin": "http://localhost:8000",
                "Content-Type": "application/json",
            },
            content=b"\xff\xfe\xfd",
        )
        assert raw_resp.status_code == 400

        # Complete setup to test authenticated and login endpoints.
        setup_resp = client.post(
            "/api/setup",
            headers={"Origin": "http://localhost:8000"},
            json={
                "setup_token": setup_token,
                "username": "AdminUser",
                "password": "correct-horse-battery-staple",
            },
        )
        assert setup_resp.status_code == 201

        # 4. Authenticated nonexistent server -> 404 with servers.not_found.
        missing_srv = client.get("/api/servers/nonexistent-srv")
        assert missing_srv.status_code == 404
        assert missing_srv.json()["error_code"] == ErrorCode.SERVERS_NOT_FOUND

        # 5. Wrong password -> 401, then rate limit -> 429 auth.rate_limited.
        for _ in range(AuthRateLimiter.LOGIN_USER_FAILURE_LIMIT):
            bad_login = client.post(
                "/api/auth/login",
                headers={"Origin": "http://localhost:8000"},
                json={"username": "AdminUser", "password": "wrong-password-1"},
            )
            assert bad_login.status_code == 401
            bad_data = bad_login.json()
            assert bad_data["detail"] == "Invalid credentials."
            assert bad_data["error_code"] == ErrorCode.AUTH_INVALID_CREDENTIALS

        limited = client.post(
            "/api/auth/login",
            headers={"Origin": "http://localhost:8000"},
            json={"username": "AdminUser", "password": "wrong-password-1"},
        )
        assert limited.status_code == 429
        assert "Retry-After" in limited.headers
        limited_data = limited.json()
        assert limited_data["error_code"] == ErrorCode.AUTH_RATE_LIMITED
        assert isinstance(limited_data["error_params"]["seconds"], int)
        assert limited_data["error_params"]["seconds"] > 0


def test_all_backend_error_codes_exist_in_frontend_locales() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    expected_codes = {str(code) for code in ErrorCode}

    for locale in ("en", "de"):
        errors_path = repo_root / "frontend" / "src" / "i18n" / "locales" / locale / "errors.json"
        assert errors_path.is_file(), f"Missing locale file: {errors_path}"
        data = json.loads(errors_path.read_text(encoding="utf-8"))
        assert isinstance(data, dict)
        assert not any(key.startswith("errors.") for key in data)

        missing = sorted(expected_codes - set(data.keys()))
        assert missing == [], f"Missing backend ErrorCode translations in {locale}: {missing}"
        for code in expected_codes:
            value = data[code]
            assert isinstance(value, str) and value.strip(), (
                f"Empty translation for '{code}' in {locale}"
            )
