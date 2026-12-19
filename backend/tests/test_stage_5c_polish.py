"""Unit, API, and security tests for Stage 5c polish features (v0.2.2)."""

from __future__ import annotations

import logging
import os
import re
from pathlib import Path

import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.fake import FakeServerProvider
from app.services.resources import HostResourceMonitor
from app.services.server_properties import read_server_motd
from app.services.system_logs import SystemLogManager, redact_log_line

BASE_URL = "http://localhost:8000"
ORIGIN = {"Origin": BASE_URL}


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token was not logged.")


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    setup_token = _extract_setup_token(caplog)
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
    return str(resp.json()["csrf_token"])


@pytest.mark.asyncio
async def test_host_resource_monitor_reports_disk_and_handles_missing_path(tmp_path: Path) -> None:
    monitor = HostResourceMonitor(
        meminfo_path=tmp_path / "missing-meminfo",
        stat_path=tmp_path / "missing-stat",
        disk_path=tmp_path,
        sample_delay_seconds=0.0,
        cache_ttl_seconds=0.0,
    )
    snapshot = await monitor.sample()
    assert snapshot.available is True
    assert snapshot.disk_total_bytes is not None and snapshot.disk_total_bytes > 0
    assert snapshot.disk_used_bytes is not None and snapshot.disk_free_bytes is not None
    assert snapshot.disk_used_bytes + snapshot.disk_free_bytes == snapshot.disk_total_bytes
    assert 0.0 <= snapshot.disk_percent <= 100.0

    missing_monitor = HostResourceMonitor(
        meminfo_path=tmp_path / "missing-meminfo",
        stat_path=tmp_path / "missing-stat",
        disk_path=tmp_path / "does-not-exist",
        sample_delay_seconds=0.0,
        cache_ttl_seconds=0.0,
    )
    missing_snap = await missing_monitor.sample()
    assert missing_snap.disk_total_bytes is None
    assert missing_snap.disk_used_bytes is None
    assert missing_snap.disk_free_bytes is None
    assert missing_snap.disk_percent == 0.0


def test_read_server_motd_parses_safely_and_blocks_symlinks(tmp_path: Path) -> None:
    assert read_server_motd(tmp_path, "srv_alpha") is None

    server_dir = tmp_path / "servers" / "srv_alpha"
    server_dir.mkdir(parents=True)
    props = server_dir / "server.properties"
    props.write_text(
        "rcon.password=super-secret-value\n"
        "motd=\\u00A76\\u00A7lVoxelPod\\u00A7r \\uD83D\\uDE80\\n\\u00A7aOnline\n"
        "max-players=20\n",
        encoding="utf-8",
    )
    motd = read_server_motd(tmp_path, "srv_alpha")
    assert motd == "\\u00A76\\u00A7lVoxelPod\\u00A7r \\uD83D\\uDE80\\n\\u00A7aOnline"
    assert "super-secret-value" not in (motd or "")

    # Invalid server ID is rejected safely.
    assert read_server_motd(tmp_path, "../escape") is None

    # Symlinked server.properties must never be followed.
    outside = tmp_path / "outside.properties"
    outside.write_text("motd=LEAKED\n", encoding="utf-8")
    symlink_dir = tmp_path / "servers" / "srv_sym"
    symlink_dir.mkdir(parents=True)
    os.symlink(outside, symlink_dir / "server.properties")
    assert read_server_motd(tmp_path, "srv_sym") is None


def test_resources_and_server_detail_motd_endpoints(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        resources_resp = client.get("/api/servers/resources")
        assert resources_resp.status_code == 200
        resources = resources_resp.json()
        assert resources["disk_total_bytes"] > 0
        assert (
            resources["disk_used_bytes"] + resources["disk_free_bytes"]
            == resources["disk_total_bytes"]
        )
        assert 0.0 <= resources["disk_percent"] <= 100.0
        assert "overcommit_warning" in resources
        assert "allocated_running_memory_mb" in resources

        create_resp = client.post(
            "/api/servers",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "MOTD Test Server",
                "mc_type": "VANILLA",
                "mc_version": "LATEST",
                "memory_mb": 2048,
                "accept_eula": True,
                "auto_start": False,
                "game_settings": {
                    "motd": "§6§lHello §rWorld",
                },
            },
        )
        assert create_resp.status_code == 201
        server_id = create_resp.json()["id"]

        # List endpoint does not read server.properties per server.
        list_resp = client.get("/api/servers")
        assert list_resp.status_code == 200
        listed = next(item for item in list_resp.json()["items"] if item["id"] == server_id)
        assert listed["motd"] is None

        # Detail endpoint returns the server's MOTD.
        detail_resp = client.get(f"/api/servers/{server_id}")
        assert detail_resp.status_code == 200
        assert detail_resp.json()["motd"] == "§6§lHello §rWorld"


def test_redact_log_line_masks_sensitive_values() -> None:
    raw = (
        "One-Time Setup Token: abcdef123456\n"
        "Authorization: Bearer eyJhbGciOiJIUzI1NiJ9.payload.sig\n"
        "Cookie: voxelpod_session=sess-secret-token; x-csrf-token=csrf-secret\n"
        "rcon.password=myRconSecret cf_api_key=cf-secret-key master_key=mk-secret\n"
        "stored=v1:ABCDEFGHIJKLMNOPQRSTUVWXYZ012345\n"
        "hash=$argon2id$v=19$m=65536,t=3,p=4$salt$digest\n"
    )
    redacted = redact_log_line(raw)
    for secret in (
        "abcdef123456",
        "eyJhbGciOiJIUzI1NiJ9.payload.sig",
        "sess-secret-token",
        "csrf-secret",
        "myRconSecret",
        "cf-secret-key",
        "mk-secret",
        "ABCDEFGHIJKLMNOPQRSTUVWXYZ012345",
        "$salt$digest",
    ):
        assert secret not in redacted
    assert "One-Time Setup Token: [REDACTED]" in redacted
    assert "[REDACTED_CIPHERTEXT]" in redacted
    assert "[REDACTED_HASH]" in redacted


def test_system_log_manager_rotation_order_and_symlink_guard(tmp_path: Path) -> None:
    manager = SystemLogManager(tmp_path, max_mb=1, backup_count=2)
    manager.logs_dir.mkdir(parents=True, exist_ok=True)
    (manager.logs_dir / "voxelpod.log.2").write_text("line-oldest\n", encoding="utf-8")
    (manager.logs_dir / "voxelpod.log.1").write_text("line-middle\n", encoding="utf-8")
    (manager.logs_dir / "voxelpod.log").write_text(
        "line-newest Authorization: Bearer topsecret\n",
        encoding="utf-8",
    )

    # Replace .1 with a symlink and verify it is skipped cleanly.
    outside = tmp_path / "secret.log"
    outside.write_text("EXTERNAL_SECRET\n", encoding="utf-8")
    (manager.logs_dir / "voxelpod.log.1").unlink()
    os.symlink(outside, manager.logs_dir / "voxelpod.log.1")

    status = manager.get_status()
    assert status.available is True
    assert status.file_count == 2

    downloaded = b"".join(manager.iter_download_chunks()).decode("utf-8")
    assert "EXTERNAL_SECRET" not in downloaded
    assert "topsecret" not in downloaded
    assert downloaded.index("line-oldest") < downloaded.index("line-newest")


def test_system_logs_endpoints_auth_redaction_and_audit(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/system/logs").status_code == 401
        assert client.get("/api/system/logs/download").status_code == 401

        setup_token = _extract_setup_token(caplog)
        csrf = _bootstrap_client(client, caplog)
        assert csrf

        logging.getLogger("voxelpod.test").info(
            "Diagnostic event voxelpod_session=secret-session-value"
        )

        status_resp = client.get("/api/system/logs")
        assert status_resp.status_code == 200
        assert status_resp.headers.get("Cache-Control") == "no-store"
        status_data = status_resp.json()
        assert status_data["available"] is True
        assert status_data["file_count"] >= 1
        assert status_data["total_bytes"] > 0

        download_resp = client.get("/api/system/logs/download")
        assert download_resp.status_code == 200
        assert download_resp.headers.get("Cache-Control") == "no-store"
        assert "attachment;" in download_resp.headers.get("Content-Disposition", "")
        assert "text/plain" in download_resp.headers.get("Content-Type", "")

        body = download_resp.text
        assert "Diagnostic event" in body
        assert "secret-session-value" not in body
        assert setup_token not in body

        audit_resp = client.get("/api/audit", params={"search": "system.logs_downloaded"})
        assert audit_resp.status_code == 200
        items = audit_resp.json()["items"]
        assert any(item["action"] == "system.logs_downloaded" for item in items)


def test_system_log_manager_preserves_stderr_for_setup_token(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    root_logger = logging.getLogger()
    saved_handlers = list(root_logger.handlers)
    for existing in saved_handlers:
        root_logger.removeHandler(existing)

    manager = SystemLogManager(tmp_path)
    try:
        manager.install()
        logging.getLogger("voxelpod.setup").warning("One-Time Setup Token: tok_live_12345")
        manager.flush()

        captured = capsys.readouterr()
        assert "One-Time Setup Token: tok_live_12345" in captured.err

        log_text = manager.log_file.read_text(encoding="utf-8")
        assert "One-Time Setup Token: [REDACTED]" in log_text
        assert "tok_live_12345" not in log_text

        manager.uninstall()
        assert root_logger.handlers == []
    finally:
        manager.uninstall()
        for existing in saved_handlers:
            root_logger.addHandler(existing)
