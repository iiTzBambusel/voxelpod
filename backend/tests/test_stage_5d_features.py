"""Unit, API, and security tests for Stage 5d features (v0.2.3)."""

from __future__ import annotations

import json
import os
import re
import subprocess
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.base import ServerCreateSpec
from app.providers.docker_itzg import DockerItzgProvider, extract_image_tag
from app.providers.fake import FakeServerProvider
from app.services.server_logs import prune_server_mc_logs
from app.services.server_metrics import compute_server_disk_usage_bytes
from app.services.system_logs import SystemLogManager
from app.services.updates import UpdateCheckService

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


def _create_server(
    client: TestClient,
    csrf_token: str,
    name: str,
    **extra: Any,
) -> dict[str, Any]:
    resp = client.post(
        "/api/servers",
        headers={**ORIGIN, "X-CSRF-Token": csrf_token},
        json={
            "name": name,
            "mc_type": "VANILLA",
            "mc_version": "1.21.4",
            "memory_mb": 1024,
            "accept_eula": True,
            **extra,
        },
    )
    assert resp.status_code == 201, resp.text
    return dict(resp.json())


def test_custom_order_new_servers_at_top_and_reorder_api(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider)

    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)
        s1 = _create_server(client, csrf, "First")
        s2 = _create_server(client, csrf, "Second")
        s3 = _create_server(client, csrf, "Third")

        # New servers appear at the top in custom order
        listed = client.get("/api/servers?sort=custom&order=asc&page_size=500")
        assert listed.status_code == 200
        assert [item["id"] for item in listed.json()["items"]] == [s3["id"], s2["id"], s1["id"]]

        # CSRF required
        no_csrf = client.put(
            "/api/servers/order",
            headers=ORIGIN,
            json={"server_ids": [s1["id"], s2["id"], s3["id"]]},
        )
        assert no_csrf.status_code == 403

        # Duplicate IDs rejected
        dup = client.put(
            "/api/servers/order",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"server_ids": [s1["id"], s1["id"], s3["id"]]},
        )
        assert dup.status_code == 422

        # Missing/incomplete IDs rejected
        incomplete = client.put(
            "/api/servers/order",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"server_ids": [s1["id"], s2["id"]]},
        )
        assert incomplete.status_code == 409

        # Unknown IDs rejected
        unknown = client.put(
            "/api/servers/order",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"server_ids": [s1["id"], s2["id"], "srv_doesnotexist"]},
        )
        assert unknown.status_code == 409

        # Valid reorder persists and logs audit event
        reordered = client.put(
            "/api/servers/order",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"server_ids": [s2["id"], s3["id"], s1["id"]]},
        )
        assert reordered.status_code == 200
        assert reordered.json()["server_ids"] == [s2["id"], s3["id"], s1["id"]]

        listed_after = client.get("/api/servers?sort=custom&order=asc&page_size=500")
        assert [item["id"] for item in listed_after.json()["items"]] == [
            s2["id"],
            s3["id"],
            s1["id"],
        ]

        audit = client.get("/api/audit?action=server.reordered")
        assert audit.status_code == 200
        assert audit.json()["total"] >= 1


def test_overview_metrics_endpoint_and_symlink_safe_disk_size(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()

    async def fake_rcon(host: str, port: int, password: str, command: str) -> str:
        _ = (host, port, password)
        if command == "list":
            return "There are 2 of a max of 20 players online: Steve, Alex"
        return ""

    app = create_app(settings=tmp_settings, provider=provider, rcon_sender=fake_rcon)

    with TestClient(app, base_url=BASE_URL) as client:
        assert client.get("/api/servers/metrics").status_code == 401
        csrf = _bootstrap_client(client, caplog)

        stopped_srv = _create_server(client, csrf, "StoppedWorld")
        running_srv = _create_server(client, csrf, "RunningWorld")
        client.portal.call(app.state.server_manager.wait_for_tasks)
        client.post(
            f"/api/servers/{running_srv['id']}/start",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
        )

        # Create files inside server dir + outside secret + symlink trap + backup dir
        srv_dir = tmp_settings.data_dir / "servers" / stopped_srv["id"]
        srv_dir.mkdir(parents=True, exist_ok=True)
        (srv_dir / "world.bin").write_bytes(b"a" * 4096)

        outside_secret = tmp_settings.data_dir / "outside_huge.bin"
        outside_secret.write_bytes(b"x" * 100_000)
        os.symlink(outside_secret, srv_dir / "symlink_escape.bin")

        bkp_dir = tmp_settings.data_dir / "backups" / stopped_srv["id"]
        bkp_dir.mkdir(parents=True, exist_ok=True)
        (bkp_dir / "snapshot.tar.zst").write_bytes(b"b" * 50_000)

        # Direct unit check: symlink ignored, backups excluded
        assert compute_server_disk_usage_bytes(tmp_settings.data_dir, stopped_srv["id"]) == 4096

        res = client.get("/api/servers/metrics")
        assert res.status_code == 200
        assert res.headers.get("cache-control") == "no-store"
        items = res.json()["items"]

        m_stopped = items[stopped_srv["id"]]
        assert m_stopped["memory_usage_bytes"] == 0
        assert m_stopped["memory_percent"] == 0.0
        assert m_stopped["players_online"] is None
        assert m_stopped["online_players"] == []
        assert m_stopped["disk_usage_bytes"] == 4096

        m_running = items[running_srv["id"]]
        assert m_running["memory_usage_bytes"] > 0
        assert m_running["players_online"] == 2
        assert m_running["players_max"] == 20
        assert m_running["online_players"] == ["Steve", "Alex"]

        # Cache invalidation reflects newly written files
        (srv_dir / "extra.bin").write_bytes(b"c" * 1024)
        # Still cached before invalidation
        res_cached = client.get("/api/servers/metrics").json()["items"][stopped_srv["id"]]
        assert res_cached["disk_usage_bytes"] == 4096

        app.state.server_metrics.invalidate_disk_size(stopped_srv["id"])
        res_fresh = client.get("/api/servers/metrics").json()["items"][stopped_srv["id"]]
        assert res_fresh["disk_usage_bytes"] == 5120


@pytest.mark.asyncio
async def test_docker_provider_sends_log_config_and_extracts_image_tag(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    captured_create: dict[str, Any] = {}
    monkeypatch.setenv("HOSTNAME", "selfbox")

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path.endswith("/containers/create"):
            captured_create.update(json.loads(request.content.decode("utf-8")))
            return httpx.Response(201, json={"Id": "cid-log-test"})
        if request.url.path.endswith("/containers/selfbox/json"):
            return httpx.Response(
                200,
                json={"Config": {"Image": "ghcr.io/iitzbambusel/voxelpod:latest"}},
            )
        return httpx.Response(404)

    provider = DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=tmp_path,
        host_data_dir="/srv/voxelpod",
        transport=httpx.MockTransport(handler),
    )
    try:
        spec = ServerCreateSpec(
            server_id="srv_logcfg01",
            host_port=25565,
            rcon_password="super-secret-rcon-password-1234",
            accept_eula=True,
        )
        cid = await provider.create_server(spec)
        assert cid == "cid-log-test"
        assert captured_create["HostConfig"]["LogConfig"] == {
            "Type": "json-file",
            "Config": {"max-size": "10m", "max-file": "3"},
        }
        assert await provider.detect_self_image_tag() == "latest"
    finally:
        await provider.aclose()

    assert extract_image_tag("ghcr.io/iitzbambusel/voxelpod:latest") == "latest"
    assert extract_image_tag("ghcr.io/iitzbambusel/voxelpod:0.2.3@sha256:abc123") == "0.2.3"
    assert extract_image_tag("localhost:5000/voxelpod") is None
    assert extract_image_tag(None) is None


def test_log_retention_validation_and_recreate_behavior(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider)

    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        # Invalid bounds rejected
        bad = client.post(
            "/api/servers",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={
                "name": "BadLog",
                "mc_type": "VANILLA",
                "mc_version": "1.21.4",
                "memory_mb": 1024,
                "mc_log_retention_days": -1,
                "accept_eula": True,
            },
        )
        assert bad.status_code == 422

        srv = _create_server(
            client,
            csrf,
            "LogSrv",
            mc_log_retention_days=14,
        )
        assert srv["mc_log_retention_days"] == 14
        client.portal.call(app.state.server_manager.wait_for_tasks)

        # Updating mc_log_retention_days must NOT recreate container
        patch_days = client.patch(
            f"/api/servers/{srv['id']}",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"mc_log_retention_days": 0},
        )
        assert patch_days.status_code == 200
        assert patch_days.json()["mc_log_retention_days"] == 0
        assert patch_days.json()["active_operation"] == "none"


def test_system_log_retention_pruning_and_api(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    mgr = SystemLogManager(tmp_settings.data_dir, max_mb=1, backup_count=3)
    mgr.logs_dir.mkdir(parents=True, exist_ok=True)
    active_log = mgr.logs_dir / "voxelpod.log"
    old_rotated = mgr.logs_dir / "voxelpod.log.2"
    fresh_rotated = mgr.logs_dir / "voxelpod.log.1"
    active_log.write_text("active\n", encoding="utf-8")
    old_rotated.write_text("old\n", encoding="utf-8")
    fresh_rotated.write_text("fresh\n", encoding="utf-8")

    now = datetime.now(UTC)
    old_ts = (now - timedelta(days=45)).timestamp()
    fresh_ts = (now - timedelta(days=3)).timestamp()
    os.utime(active_log, (old_ts, old_ts))
    os.utime(old_rotated, (old_ts, old_ts))
    os.utime(fresh_rotated, (fresh_ts, fresh_ts))

    outside_target = tmp_settings.data_dir / "outside_system.log"
    outside_target.write_text("keep-me\n", encoding="utf-8")
    os.utime(outside_target, (old_ts, old_ts))
    os.symlink(outside_target, mgr.logs_dir / "voxelpod.log.3")

    assert mgr.prune_old_logs(0, now=now) == 0
    assert old_rotated.exists()

    assert mgr.prune_old_logs(30, now=now) == 1
    assert not old_rotated.exists()
    assert fresh_rotated.exists()
    assert active_log.exists()
    assert outside_target.exists()

    app = create_app(settings=tmp_settings, provider=FakeServerProvider())
    with TestClient(app, base_url=BASE_URL) as client:
        csrf = _bootstrap_client(client, caplog)

        initial = client.get("/api/system/logs")
        assert initial.status_code == 200
        assert initial.json()["retention_days"] == 30
        assert initial.json()["default_retention_days"] == 30
        assert initial.json()["is_override"] is False

        no_csrf = client.put(
            "/api/system/logs/retention",
            headers=ORIGIN,
            json={"retention_days": 14},
        )
        assert no_csrf.status_code == 403

        bad = client.put(
            "/api/system/logs/retention",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"retention_days": 9999},
        )
        assert bad.status_code == 422

        updated = client.put(
            "/api/system/logs/retention",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"retention_days": 0},
        )
        assert updated.status_code == 200
        assert updated.json()["retention_days"] == 0
        assert updated.json()["is_override"] is True

        reset = client.put(
            "/api/system/logs/retention",
            headers={**ORIGIN, "X-CSRF-Token": csrf},
            json={"retention_days": None},
        )
        assert reset.status_code == 200
        assert reset.json()["retention_days"] == 30
        assert reset.json()["is_override"] is False

        audit = client.get("/api/audit?action=system.logs_retention_updated")
        assert audit.status_code == 200
        assert audit.json()["total"] >= 2


def test_prune_server_mc_logs_protects_latest_log_and_symlinks(tmp_path: Path) -> None:
    server_id = "srv_logprune01"
    logs_dir = tmp_path / "servers" / server_id / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)

    old_gz = logs_dir / "2026-01-01-1.log.gz"
    new_gz = logs_dir / "2026-12-21-1.log.gz"
    latest_log = logs_dir / "latest.log"
    old_gz.write_bytes(b"old")
    new_gz.write_bytes(b"new")
    latest_log.write_text("active", encoding="utf-8")

    now = datetime.now(UTC)
    old_ts = (now - timedelta(days=45)).timestamp()
    new_ts = (now - timedelta(days=5)).timestamp()
    os.utime(old_gz, (old_ts, old_ts))
    os.utime(latest_log, (old_ts, old_ts))
    os.utime(new_gz, (new_ts, new_ts))

    # Symlink trap inside logs/
    outside_target = tmp_path / "outside.log.gz"
    outside_target.write_bytes(b"keep-me")
    os.utime(outside_target, (old_ts, old_ts))
    os.symlink(outside_target, logs_dir / "evil.log.gz")

    # retention_days == 0 disables pruning
    assert prune_server_mc_logs(tmp_path, server_id, 0, now=now) == 0
    assert old_gz.exists()

    # retention_days == 30 deletes only expired regular *.log.gz
    deleted = prune_server_mc_logs(tmp_path, server_id, 30, now=now)
    assert deleted == 1
    assert not old_gz.exists()
    assert new_gz.exists()
    assert latest_log.exists()
    assert outside_target.exists()

    # Symlinked logs/ directory must be skipped safely
    symlink_srv = "srv_logprune02"
    srv2_dir = tmp_path / "servers" / symlink_srv
    srv2_dir.mkdir(parents=True, exist_ok=True)
    outside_dir = tmp_path / "outside_logs"
    outside_dir.mkdir()
    outside_gz = outside_dir / "victim.log.gz"
    outside_gz.write_bytes(b"victim")
    os.utime(outside_gz, (old_ts, old_ts))
    os.symlink(outside_dir, srv2_dir / "logs")

    assert prune_server_mc_logs(tmp_path, symlink_srv, 30, now=now) == 0
    assert outside_gz.exists()


@pytest.mark.asyncio
async def test_update_check_service_exposes_running_image_tag() -> None:
    def handler(_request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "tag_name": "v0.3.0",
                "name": "v0.3.0",
                "html_url": "https://github.com/iiTzBambusel/voxelpod/releases/tag/v0.3.0",
                "body": "Release notes",
                "published_at": "2026-12-22T12:00:00Z",
                "draft": False,
                "prerelease": False,
            },
        )

    svc = UpdateCheckService(
        current_version="0.2.3",
        deployment_mode="docker",
        running_image_tag="latest",
        transport=httpx.MockTransport(handler),
    )
    try:
        res = await svc.check()
        assert res.running_image_tag == "latest"
        assert res.update_available is True
        assert time.monotonic() > 0
    finally:
        await svc.aclose()


def test_bump_version_and_install_scripts_syntax() -> None:
    repo_root = Path(__file__).resolve().parents[2]
    bump_script = repo_root / "scripts" / "bump-version.sh"
    install_script = repo_root / "scripts" / "install.sh"
    if not bump_script.is_file():
        pytest.skip("scripts/ not present inside minimal container test context")

    subprocess.run(["/usr/bin/env", "bash", "-n", str(bump_script)], check=True)  # noqa: S603
    subprocess.run(["/usr/bin/env", "bash", "-n", str(install_script)], check=True)  # noqa: S603
    subprocess.run([str(bump_script), "--check"], check=True)  # noqa: S603
