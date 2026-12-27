"""Security and functional tests for the append-only audit log and retention."""

from __future__ import annotations

import csv
import io
import json
import logging
import re
from datetime import UTC, datetime, timedelta

import httpx
import pytest
from fastapi.testclient import TestClient
from sqlalchemy import update

from app.cli import main as cli_main
from app.config import Settings
from app.main import create_app
from app.models.audit import AuditLog
from app.providers.fake import FakeServerProvider
from app.security.crypto import generate_master_key
from app.services.audit import sanitize_details, sanitize_rcon_command, sanitize_text
from app.services.modpacks import ModpackHubService

_ORIGIN = {"Origin": "http://localhost:8000"}


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in reversed(caplog.records):
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token not found in logs")


def _complete_setup(
    client: TestClient,
    caplog: pytest.LogCaptureFixture,
    *,
    username: str = "AdminUser",
    password: str = "correct-horse-battery-staple",  # noqa: S107 - test fixture password
) -> tuple[str, str]:
    token = _extract_setup_token(caplog)
    resp = client.post(
        "/api/setup",
        headers=_ORIGIN,
        json={"setup_token": token, "username": username, "password": password},
    )
    assert resp.status_code == 201
    return token, str(resp.json()["csrf_token"])


def test_sanitizer_redacts_secrets_and_enforces_limits() -> None:
    assert sanitize_text("hello\n\r\x00world\t!", max_length=20) == "hello world !"
    assert sanitize_text("a" * 30, max_length=10) == "aaaaaaa..."

    assert sanitize_rcon_command("/login my-secret-pw") == "login [REDACTED]"
    assert sanitize_rcon_command("auth token=abc123") == "auth [REDACTED]"
    assert sanitize_rcon_command("say api_key=xyz123 hello") == "say api_key=[REDACTED] hello"
    assert sanitize_rcon_command("kick Steve password mypass") == "kick Steve password [REDACTED]"
    long_cmd = "say " + ("x" * 250)
    sanitized_long = sanitize_rcon_command(long_cmd)
    assert len(sanitized_long) <= 200
    assert sanitized_long.endswith("...")

    raw_details = {
        "password": "leaked-password",
        "nested": {"curseforge_api_key": "secret-key", "safe": "ok\nline2"},
        "big": "y" * 2500,
    }
    encoded = sanitize_details(raw_details)
    assert encoded is not None
    assert len(encoded.encode("utf-8")) <= 2048
    assert "leaked-password" not in encoded
    assert "secret-key" not in encoded
    assert "[REDACTED]" in encoded


def test_audit_auth_setup_and_access_control(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        assert client.get("/api/audit").status_code == 401
        assert client.get("/api/settings/audit").status_code == 401

        bad_setup = client.post(
            "/api/setup",
            headers=_ORIGIN,
            json={
                "setup_token": "wrong-setup-token-1234",
                "username": "AdminUser",
                "password": "correct-horse-battery-staple",
            },
        )
        assert bad_setup.status_code == 403

        setup_token, csrf = _complete_setup(client, caplog)

        # Logout and test failed login + successful login
        logout_resp = client.post(
            "/api/auth/logout",
            headers={**_ORIGIN, "X-CSRF-Token": csrf},
        )
        assert logout_resp.status_code == 200
        bad_login = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": "wrong-login-password-999"},
        )
        assert bad_login.status_code == 401

        good_login = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": "correct-horse-battery-staple"},
        )
        assert good_login.status_code == 200
        new_csrf = str(good_login.json()["csrf_token"])

        audit_resp = client.get("/api/audit")
        assert audit_resp.status_code == 200
        assert audit_resp.headers.get("cache-control") == "no-store"
        raw_text = audit_resp.text
        assert "correct-horse-battery-staple" not in raw_text
        assert "wrong-login-password-999" not in raw_text
        assert "wrong-setup-token-1234" not in raw_text
        assert setup_token not in raw_text
        assert new_csrf not in raw_text

        actions = [item["action"] for item in audit_resp.json()["items"]]
        assert "setup.failed" in actions
        assert "setup.completed" in actions
        assert "auth.logout" in actions
        assert "auth.login.failed" in actions
        assert "auth.login.succeeded" in actions

        # Append-only checks: no delete/modify endpoints exist (404 without SPA, 405 with SPA)
        auth_headers = {**_ORIGIN, "X-CSRF-Token": new_csrf}
        assert client.delete("/api/audit", headers=auth_headers).status_code == 405
        assert client.delete("/api/audit/1", headers=auth_headers).status_code in {404, 405}
        assert client.patch("/api/audit/1", headers=auth_headers).status_code in {404, 405}
        assert client.put("/api/audit/1", headers=auth_headers).status_code in {404, 405}


async def test_audit_records_server_config_rcon_backup_player_settings_without_secrets(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")

    def cf_handler(request: httpx.Request) -> httpx.Response:
        if request.headers.get("x-api-key") == "$2a$10$secretcurseforgekey":
            return httpx.Response(200, json={"data": {"id": 432}})
        return httpx.Response(403, json={"error": "Forbidden"})

    async def fake_rcon(host: str, port: int, password: str, command: str) -> str:
        return f"ran:{command}"

    hub = ModpackHubService(transport=httpx.MockTransport(cf_handler))
    app = create_app(
        settings=tmp_settings,
        provider=FakeServerProvider(),
        rcon_sender=fake_rcon,
        modpack_hub=hub,
    )

    with TestClient(app, base_url="http://localhost:8000") as client:
        _, csrf = _complete_setup(client, caplog)
        headers = {**_ORIGIN, "X-CSRF-Token": csrf}

        # Create & start server
        srv_resp = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "AuditSMP",
                "mc_type": "PAPER",
                "mc_version": "1.21.4",
                "memory_mb": 2048,
                "accept_eula": True,
            },
        )
        assert srv_resp.status_code == 201
        server_id = srv_resp.json()["id"]
        await app.state.server_manager.wait_for_tasks()
        assert client.post(f"/api/servers/{server_id}/start", headers=headers).status_code == 200

        # RCON command with sensitive argument
        cmd_resp = client.post(
            f"/api/servers/{server_id}/command",
            headers=headers,
            json={"command": "login SuperSecretPlayerPassword"},
        )
        assert cmd_resp.status_code == 200

        # Update server.properties (only keys logged, never values)
        cfg_resp = client.put(
            f"/api/servers/{server_id}/config",
            headers=headers,
            json={"properties": {"motd": "SecretMotdValueNeverLogged"}},
        )
        assert cfg_resp.status_code == 200

        # Backup config + schedule + player whitelist
        bc_resp = client.post(
            f"/api/servers/{server_id}/backup-configs",
            headers=headers,
            json={"name": "Daily", "mode": "live", "max_backups": 3},
        )
        assert bc_resp.status_code == 201

        sched_resp = client.post(
            f"/api/servers/{server_id}/schedules",
            headers=headers,
            json={
                "name": "Restart",
                "action": "restart_server",
                "schedule_type": "daily",
                "time_of_day": "04:00",
                "enabled": True,
            },
        )
        assert sched_resp.status_code == 201

        wl_resp = client.put(
            f"/api/servers/{server_id}/players/whitelist",
            headers=headers,
            json={"enabled": True},
        )
        assert wl_resp.status_code == 200

        # Save CurseForge key
        cf_resp = client.put(
            "/api/settings/curseforge",
            headers=headers,
            json={"api_key": "$2a$10$secretcurseforgekey", "verify": True},
        )
        assert cf_resp.status_code == 200

        # Verify audit log contents & filters
        all_resp = client.get("/api/audit?page_size=100")
        assert all_resp.status_code == 200
        body_text = all_resp.text
        assert "SuperSecretPlayerPassword" not in body_text
        assert "SecretMotdValueNeverLogged" not in body_text
        assert "$2a$10$secretcurseforgekey" not in body_text

        actions = {item["action"]: item for item in all_resp.json()["items"]}
        assert "server.created" in actions
        assert "server.started" in actions
        assert actions["console.command"]["details"]["command"] == "login [REDACTED]"
        assert actions["config.updated"]["details"]["changed_keys"] == ["motd"]
        assert "backup_config.created" in actions
        assert "schedule.created" in actions
        assert "player.whitelist_toggle" in actions
        assert "settings.curseforge_updated" in actions

        # Server filter & LIKE wildcard escaping
        srv_filtered = client.get(f"/api/audit?server_id={server_id}")
        assert srv_filtered.status_code == 200
        assert all(item["server_id"] == server_id for item in srv_filtered.json()["items"])

        wildcard_search = client.get("/api/audit?search=%25_unlikely_match")
        assert wildcard_search.status_code == 200
        assert wildcard_search.json()["total"] == 0

        invalid_srv = client.get("/api/audit?server_id=../bad")
        assert invalid_srv.status_code == 422


async def test_audit_retention_settings_and_pruning(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
        audit_retention_days=90,
        audit_max_rows=1000,
    )
    app = create_app(settings=settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        _, csrf = _complete_setup(client, caplog)
        headers = {**_ORIGIN, "X-CSRF-Token": csrf}

        # CSRF required on PUT /api/settings/audit
        no_csrf_resp = client.put(
            "/api/settings/audit",
            headers=_ORIGIN,
            json={"retention_days": 30},
        )
        assert no_csrf_resp.status_code == 403

        # Insert an aged entry (45 days old)
        audit_service = app.state.audit_service
        await audit_service.record(
            category="server",
            action="server.started",
            outcome="success",
            actor_type="user",
            actor_name="AdminUser",
            summary="Aged event",
        )
        async with app.state.session_factory() as db:
            await db.execute(
                update(AuditLog)
                .where(AuditLog.summary == "Aged event")
                .values(created_at=datetime.now(UTC) - timedelta(days=45))
            )
            await db.commit()

        # Lower retention to 30 days -> prunes the 45-day-old entry immediately
        upd = client.put("/api/settings/audit", headers=headers, json={"retention_days": 30})
        assert upd.status_code == 200
        assert upd.json()["retention_days"] == 30
        assert upd.json()["is_override"] is True

        logs = client.get("/api/audit?search=Aged%20event").json()
        assert logs["total"] == 0

        all_logs = client.get("/api/audit").json()
        assert any(item["action"] == "audit.retention_updated" for item in all_logs["items"])

        # Reset to .env default (null)
        reset = client.put("/api/settings/audit", headers=headers, json={"retention_days": None})
        assert reset.status_code == 200
        assert reset.json()["retention_days"] == 90
        assert reset.json()["is_override"] is False

        # Verify max_rows capping keeps newest entries
        audit_service._settings.audit_max_rows = 3
        for idx in range(4):
            await audit_service.record(
                category="server",
                action="server.started",
                outcome="success",
                actor_type="user",
                actor_name="AdminUser",
                summary=f"Cap event {idx}",
            )
        await audit_service.prune_old_entries()
        capped = client.get("/api/audit?page_size=10").json()
        assert capped["total"] == 3
        assert capped["items"][0]["summary"] == "Cap event 3"


def test_cli_audit_events_rotate_key_and_reset_password(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url="http://localhost:8000") as client:
        _complete_setup(client, caplog)

    new_key = generate_master_key()
    old_key = tmp_settings.master_key.get_secret_value() if tmp_settings.master_key else ""
    monkeypatch.setenv("VOXELPOD_OLD_KEY_TEST", old_key)
    monkeypatch.setenv("VOXELPOD_NEW_KEY_TEST", new_key)

    rc_rotate = cli_main(
        [
            "rotate-key",
            "--data-dir",
            str(tmp_settings.data_dir),
            "--old-key-env",
            "VOXELPOD_OLD_KEY_TEST",
            "--new-key-env",
            "VOXELPOD_NEW_KEY_TEST",
        ]
    )
    assert rc_rotate == 0

    monkeypatch.setenv("VOXELPOD_MASTER_KEY", new_key)
    monkeypatch.setattr("sys.stdin", io.StringIO("new-super-secret-password-99\n"))
    rc_reset = cli_main(
        [
            "reset-password",
            "AdminUser",
            "--data-dir",
            str(tmp_settings.data_dir),
            "--password-stdin",
        ]
    )
    assert rc_reset == 0

    app_after = create_app(
        settings=Settings(
            data_dir=tmp_settings.data_dir,
            host_data_dir=tmp_settings.host_data_dir,
            master_key=new_key,  # type: ignore[arg-type]
            enable_docker_events=False,
        ),
        provider=FakeServerProvider(),
    )
    with TestClient(app_after, base_url="http://localhost:8000") as client:
        login = client.post(
            "/api/auth/login",
            headers=_ORIGIN,
            json={"username": "AdminUser", "password": "new-super-secret-password-99"},
        )
        assert login.status_code == 200
        audit_resp = client.get("/api/audit")
        assert audit_resp.status_code == 200
        assert old_key not in audit_resp.text
        assert new_key not in audit_resp.text
        assert "new-super-secret-password-99" not in audit_resp.text
        actions = [item["action"] for item in audit_resp.json()["items"]]
        assert "cli.rotate_key" in actions
        assert "cli.reset_password" in actions


async def test_audit_export_json_and_csv_with_filters_and_formula_guard(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())

    with TestClient(app, base_url="http://localhost:8000") as client:
        assert client.get("/api/audit/export").status_code == 401
        _complete_setup(client, caplog)

        audit_service = app.state.audit_service
        await audit_service.record(
            category="server",
            action="server.created",
            outcome="success",
            actor_type="user",
            actor_name="=cmd|' /C calc'!A0",
            server_id="srv-alpha",
            target_label="+SUM(1,2)",
            summary="-2+3@evil",
            details={"note": "\t=1+1", "spaced": '  =HYPERLINK("http://evil")'},
        )
        await audit_service.record(
            category="backup",
            action="backup.failed",
            outcome="failure",
            actor_type="scheduler",
            actor_name="@malicious",
            server_id="srv-beta",
            summary="\r=cmd|calc",
        )

        # Filtered JSON export.
        json_resp = client.get("/api/audit/export?format=json&category=server&server_id=srv-alpha")
        assert json_resp.status_code == 200
        assert json_resp.headers.get("cache-control") == "no-store"
        assert 'attachment; filename="voxelpod-audit-' in json_resp.headers["content-disposition"]
        assert json_resp.headers["content-disposition"].endswith('.json"')
        payload = json.loads(json_resp.text)
        assert payload["total"] == 1
        assert len(payload["items"]) == 1
        assert payload["items"][0]["action"] == "server.created"
        assert payload["filters"]["category"] == "server"
        assert payload["filters"]["server_id"] == "srv-alpha"

        # Unfiltered CSV export with OWASP formula-injection protection.
        csv_resp = client.get("/api/audit/export?format=csv")
        assert csv_resp.status_code == 200
        assert csv_resp.headers.get("cache-control") == "no-store"
        assert csv_resp.headers["content-disposition"].endswith('.csv"')
        rows = list(csv.DictReader(io.StringIO(csv_resp.text)))
        assert len(rows) >= 3

        by_action = {row["action"]: row for row in rows}
        srv_row = by_action["server.created"]
        assert srv_row["actor_name"].startswith("'")
        assert srv_row["target_label"].startswith("'")
        assert srv_row["summary"].startswith("'")

        bkp_row = by_action["backup.failed"]
        assert bkp_row["actor_name"].startswith("'")
        assert bkp_row["summary"].startswith("'")

        # Audit log records export events.
        actions = [item["action"] for item in client.get("/api/audit").json()["items"]]
        assert "audit.exported" in actions
