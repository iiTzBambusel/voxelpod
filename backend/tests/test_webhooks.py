"""Unit, API, and security tests for Stage 6a Discord webhooks."""

from __future__ import annotations

import asyncio
import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient
from pydantic import SecretStr
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.main import create_app
from app.models.secret import AppSecret
from app.models.server import Server
from app.models.webhook import Webhook
from app.providers.base import ContainerEvent
from app.providers.fake import FakeServerProvider
from app.security.crypto import SecretCipher, generate_master_key, load_master_key
from app.security.paths import ensure_data_directories
from app.security.rate_limit import AuthRateLimiter
from app.security.webhooks import WebhookUrlError, normalize_discord_webhook_url
from app.services.reconciler import handle_container_event
from app.services.resources import HostResourceSnapshot
from app.services.secrets import rotate_database_secrets
from app.services.updates import UpdateCheckService
from app.services.webhooks import (
    MAX_WEBHOOKS_PER_SCOPE,
    WebhookService,
    webhook_secret_key,
)

BASE_URL = "http://localhost:8000"
ORIGIN = {"Origin": BASE_URL}
_TOKEN_A = "AbCdEfGhIjKlMnOpQrStUvWxYz0123456789_abcd"
_TOKEN_B = "ZyXwVuTsRqPoNmLkJiHgFeDcBa9876543210-wxyz"
VALID_DISCORD_URL = f"https://discord.com/api/webhooks/123456789012345678/{_TOKEN_A}"
VALID_LEGACY_URL = f"https://discordapp.com/api/v10/webhooks/123456789012345678/{_TOKEN_B}"


def _extract_setup_token(caplog: pytest.LogCaptureFixture) -> str:
    for record in reversed(caplog.records):
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            return match.group(1)
    raise AssertionError("Setup token not found in logs")


def _complete_setup(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    token = _extract_setup_token(caplog)
    resp = client.post(
        "/api/setup",
        headers=ORIGIN,
        json={
            "setup_token": token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def _csrf_headers(csrf_token: str) -> dict[str, str]:
    return {**ORIGIN, "X-CSRF-Token": csrf_token}


def _create_server(client: TestClient, csrf_token: str, name: str = "Survival") -> str:
    resp = client.post(
        "/api/servers",
        headers=_csrf_headers(csrf_token),
        json={
            "name": name,
            "mc_type": "PAPER",
            "mc_version": "1.21.4",
            "memory_mb": 2048,
            "accept_eula": True,
            "auto_start": False,
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["id"])


def test_webhook_url_validation_and_ssrf_allowlist() -> None:
    normalized, masked = normalize_discord_webhook_url(VALID_DISCORD_URL)
    assert normalized == VALID_DISCORD_URL
    assert _TOKEN_A not in masked
    assert masked.endswith(_TOKEN_A[-4:])

    # Legacy discordapp.com + API version prefix normalized to discord.com
    legacy_norm, legacy_masked = normalize_discord_webhook_url(VALID_LEGACY_URL)
    assert legacy_norm == f"https://discord.com/api/webhooks/123456789012345678/{_TOKEN_B}"
    assert legacy_masked.startswith("https://discord.com/api/webhooks/123456789012345678/••••••")
    assert _TOKEN_B not in legacy_masked

    # Optional thread_id allowed
    with_thread, with_thread_masked = normalize_discord_webhook_url(
        f"{VALID_DISCORD_URL}?thread_id=987654321098765432"
    )
    assert with_thread == f"{VALID_DISCORD_URL}?thread_id=987654321098765432"
    assert with_thread_masked.endswith("?thread_id=987654321098765432")

    rejected_urls = [
        "",
        f"http://discord.com/api/webhooks/123456789012345678/{_TOKEN_A}",
        "https://127.0.0.1/api/webhooks/123456789012345678/" + _TOKEN_A,
        "https://169.254.169.254/latest/meta-data/",
        "https://socket-proxy:2375/containers/json",
        "https://evil.example/api/webhooks/123456789012345678/" + _TOKEN_A,
        "https://discord.com.evil.example/api/webhooks/123456789012345678/" + _TOKEN_A,
        "https://ptb.discord.com/api/webhooks/123456789012345678/" + _TOKEN_A,
        "https://canary.discord.com/api/webhooks/123456789012345678/" + _TOKEN_A,
        f"https://user:pass@discord.com/api/webhooks/123456789012345678/{_TOKEN_A}",
        f"https://discord.com:443/api/webhooks/123456789012345678/{_TOKEN_A}",
        f"{VALID_DISCORD_URL}#frag",
        f"{VALID_DISCORD_URL}?wait=true",
        f"{VALID_DISCORD_URL}?thread_id=notdigits",
        f"{VALID_DISCORD_URL}?thread_id=987654321098765432&extra=1",
        "https://discord.com/api/webhooks/123456789012345678/short",
        f"https://discord.com/api/webhooks/123456789012345678/../../{_TOKEN_A}",
        VALID_DISCORD_URL.replace("/webhooks/", "/web\nhooks/"),
    ]
    for bad in rejected_urls:
        with pytest.raises(WebhookUrlError):
            normalize_discord_webhook_url(bad)


def test_webhook_crud_csrf_encryption_key_rotation_and_leak_protection(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    sent_requests: list[tuple[str, dict[str, object]]] = []
    mode = {"behavior": "ok"}

    def handler(request: httpx.Request) -> httpx.Response:
        if mode["behavior"] == "redirect":
            return httpx.Response(302, headers={"Location": "http://127.0.0.1/secret"})
        if mode["behavior"] == "connect_error":
            raise httpx.ConnectError(f"Failed connecting to {request.url}", request=request)
        if mode["behavior"] == "rate_limit":
            return httpx.Response(429, json={"message": "You are being rate limited."})
        body = json.loads(request.content.decode("utf-8"))
        sent_requests.append((str(request.url), body))
        return httpx.Response(204)

    settings = tmp_settings.model_copy(
        update={
            "enable_docker_events": False,
            "enable_backup_scheduler": False,
        }
    )
    app = create_app(settings=settings, provider=FakeServerProvider())

    with TestClient(app, base_url=BASE_URL) as client:
        # Inject mock transport into lifespan-created WebhookService
        ws: WebhookService = app.state.webhook_service
        original_client = ws._client
        ws._client = httpx.AsyncClient(
            follow_redirects=False,
            transport=httpx.MockTransport(handler),
        )

        try:
            # Unauthenticated access rejected
            assert client.get("/api/system/webhooks").status_code == 401
            assert client.post("/api/system/webhooks", json={}).status_code == 401

            csrf = _complete_setup(client, caplog)
            server_a = _create_server(client, csrf, "Alpha")
            server_b = _create_server(client, csrf, "Beta")

            # Missing CSRF rejected
            assert (
                client.post(
                    "/api/system/webhooks",
                    headers=ORIGIN,
                    json={
                        "name": "No CSRF",
                        "url": VALID_DISCORD_URL,
                        "events": ["security_alert"],
                    },
                ).status_code
                == 403
            )

            # Create server webhook with legacy discordapp.com URL
            create_resp = client.post(
                f"/api/servers/{server_a}/webhooks",
                headers=_csrf_headers(csrf),
                json={
                    "name": "Alpha Alerts",
                    "url": VALID_LEGACY_URL,
                    "events": ["backup_failed", "server_crashed"],
                    "cooldown_seconds": 60,
                    "enabled": True,
                },
            )
            assert create_resp.status_code == 201
            assert create_resp.headers.get("Cache-Control") == "no-store"
            created = create_resp.json()
            wh_id = str(created["id"])
            assert _TOKEN_B not in json.dumps(created)
            assert created["url_masked"].startswith("https://discord.com/api/webhooks/")

            # Wrong scope event rejected
            bad_event = client.post(
                f"/api/servers/{server_a}/webhooks",
                headers=_csrf_headers(csrf),
                json={
                    "name": "Bad Event",
                    "url": VALID_DISCORD_URL,
                    "events": ["security_alert"],
                },
            )
            assert bad_event.status_code == 422

            # Cross-server isolation: server B cannot edit or delete server A's webhook
            assert (
                client.put(
                    f"/api/servers/{server_b}/webhooks/{wh_id}",
                    headers=_csrf_headers(csrf),
                    json={"name": "Hijack"},
                ).status_code
                == 404
            )
            assert (
                client.delete(
                    f"/api/servers/{server_b}/webhooks/{wh_id}",
                    headers=_csrf_headers(csrf),
                ).status_code
                == 404
            )

            # Edit without URL preserves existing masked URL & encrypted secret
            upd_resp = client.put(
                f"/api/servers/{server_a}/webhooks/{wh_id}",
                headers=_csrf_headers(csrf),
                json={"name": "Alpha Ops", "cooldown_seconds": 120},
            )
            assert upd_resp.status_code == 200
            assert upd_resp.json()["name"] == "Alpha Ops"
            assert upd_resp.json()["url_masked"] == created["url_masked"]

            # Test delivery succeeds and sends safe payload
            test_ok = client.post(
                f"/api/servers/{server_a}/webhooks/{wh_id}/test",
                headers=_csrf_headers(csrf),
            )
            assert test_ok.status_code == 200
            assert test_ok.json()["ok"] is True
            assert test_ok.json()["http_status"] == 204
            assert (
                sent_requests[0][0]
                == f"https://discord.com/api/webhooks/123456789012345678/{_TOKEN_B}"
            )
            assert sent_requests[0][1]["allowed_mentions"] == {"parse": []}

            # Redirect must be blocked
            mode["behavior"] = "redirect"
            test_redir = client.post(
                f"/api/servers/{server_a}/webhooks/{wh_id}/test",
                headers=_csrf_headers(csrf),
            )
            assert test_redir.status_code == 200
            assert test_redir.json()["ok"] is False
            assert "redirect" in test_redir.json()["detail"].lower()
            assert "127.0.0.1" not in test_redir.json()["detail"]

            # ConnectError containing raw token must NOT leak token
            mode["behavior"] = "connect_error"
            test_err = client.post(
                f"/api/servers/{server_a}/webhooks/{wh_id}/test",
                headers=_csrf_headers(csrf),
            )
            assert test_err.status_code == 200
            assert test_err.json()["ok"] is False
            assert _TOKEN_B not in test_err.json()["detail"]

            # Rate-limit status mapped cleanly
            mode["behavior"] = "rate_limit"
            test_rl = client.post(
                f"/api/servers/{server_a}/webhooks/{wh_id}/test",
                headers=_csrf_headers(csrf),
            )
            assert test_rl.status_code == 200
            assert test_rl.json()["status"] == "rate_limited"

            # Verify plaintext token never appears in webhooks table or audit log
            audit_resp = client.get("/api/audit?category=webhook")
            assert audit_resp.status_code == 200
            assert _TOKEN_B not in audit_resp.text
            assert audit_resp.json()["total"] >= 3

            # Verify key rotation re-encrypts webhook secret cleanly
            old_cipher = SecretCipher(load_master_key(settings))
            new_settings = settings.model_copy(
                update={"master_key": SecretStr(generate_master_key())}
            )
            new_cipher = SecretCipher(load_master_key(new_settings))
            rotated = rotate_database_secrets(settings.sync_database_url, old_cipher, new_cipher)
            assert rotated >= 2

            # Enforce max webhook limit per scope
            for idx in range(MAX_WEBHOOKS_PER_SCOPE):
                r = client.post(
                    "/api/system/webhooks",
                    headers=_csrf_headers(csrf),
                    json={
                        "name": f"Sys {idx}",
                        "url": VALID_DISCORD_URL,
                        "events": ["security_alert"],
                    },
                )
                assert r.status_code == 201
            over_limit = client.post(
                "/api/system/webhooks",
                headers=_csrf_headers(csrf),
                json={
                    "name": "Sys Overflow",
                    "url": VALID_DISCORD_URL,
                    "events": ["security_alert"],
                },
            )
            assert over_limit.status_code == 409

            # Deleting server A cleans up webhook secret in app_secrets
            del_srv = client.delete(
                f"/api/servers/{server_a}",
                headers=_csrf_headers(csrf),
            )
            assert del_srv.status_code == 204
            engine = create_db_engine(settings.database_url)
            try:

                async def _check_deleted() -> tuple[Webhook | None, AppSecret | None]:
                    factory = create_session_factory(engine)
                    async with factory() as db:
                        return (
                            await db.get(Webhook, wh_id),
                            await db.get(AppSecret, webhook_secret_key(wh_id)),
                        )

                wh_row, secret_row = asyncio.run(_check_deleted())
                assert wh_row is None
                assert secret_row is None
            finally:
                asyncio.run(engine.dispose())
        finally:
            asyncio.run(ws._client.aclose())
            ws._client = original_client


@pytest.mark.asyncio
async def test_webhook_events_cooldown_and_system_monitors(tmp_settings: Settings) -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(204)

    settings = tmp_settings.model_copy(
        update={
            "enable_docker_events": False,
            "enable_backup_scheduler": False,
            "webhook_disk_critical_percent": 90,
            "webhook_ram_critical_percent": 90,
        }
    )
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    cipher = SecretCipher(load_master_key(settings))
    ws = WebhookService(
        session_factory=factory,
        cipher=cipher,
        settings=settings,
        transport=httpx.MockTransport(handler),
    )

    try:
        # Seed server + server webhook + system webhook
        async with factory() as db:
            srv = Server(
                id="srv_wh_test",
                name="TestSMP",
                mc_type="PAPER",
                mc_version="1.21.4",
                image="itzg/minecraft-server:latest",
                memory_mb=2048,
                host_port=25580,
                runtime_state="running",
                active_operation="none",
                eula_accepted_at=datetime.now(UTC),
            )
            db.add(srv)
            await db.commit()

        from app.schemas.webhook import WebhookCreateRequest

        await ws.create_webhook(
            "server",
            WebhookCreateRequest(
                name="Server Events",
                url=VALID_DISCORD_URL,
                events=[
                    "server_started",
                    "server_stopped",
                    "server_restarted",
                    "server_crashed",
                    "backup_succeeded",
                    "backup_failed",
                ],
                cooldown_seconds=60,
            ),
            server_id="srv_wh_test",
        )
        await ws.create_webhook(
            "system",
            WebhookCreateRequest(
                name="System Events",
                url=VALID_DISCORD_URL,
                events=[
                    "system_resources_critical",
                    "system_update_available",
                    "security_alert",
                ],
                cooldown_seconds=3600,
            ),
        )

        # Server started sent once; second call within cooldown suppressed
        ws.notify_server_started(srv)
        await ws.wait_for_tasks()
        assert len(sent) == 1
        assert "Server Started: TestSMP" in str(sent[-1]["embeds"])

        ws.notify_server_started(srv)
        await ws.wait_for_tasks()
        assert len(sent) == 1

        # Different event key is NOT blocked by server_started cooldown
        ws.notify_server_crashed(srv, exit_code=137)
        await ws.wait_for_tasks()
        assert len(sent) == 2
        assert "137" in json.dumps(sent[-1])
        assert "out-of-memory" in json.dumps(sent[-1]).lower()

        # Reconciler deduplicates duplicate crashed events
        provider = FakeServerProvider()
        from app.providers.base import ServerCreateSpec

        await provider.create_server(
            ServerCreateSpec(
                server_id="srv_wh_test",
                mc_type="PAPER",
                mc_version="1.21.4",
                image="itzg/minecraft-server:latest",
                memory_mb=2048,
                host_port=25580,
                rcon_password="a-valid-test-rcon-password-1234",
                accept_eula=True,
            )
        )
        c_id = list(provider._containers.keys())[0]
        provider.set_state(c_id, "crashed")
        async with factory() as db:
            srv_row = await db.get(Server, "srv_wh_test")
            assert srv_row is not None
            srv_row.container_id = c_id
            srv_row.runtime_state = "running"
            await db.commit()

        # Clear cooldowns to test reconciler transition guard independently
        ws._cooldowns.clear()
        ev = ContainerEvent(
            action="die",
            container_id=c_id,
            server_id="srv_wh_test",
            exit_code=137,
        )
        await handle_container_event(ev, factory, provider, webhook_service=ws)
        await ws.wait_for_tasks()
        assert len(sent) == 3
        await handle_container_event(ev, factory, provider, webhook_service=ws)
        await ws.wait_for_tasks()
        assert len(sent) == 3  # no duplicate alert while already crashed

        # Host resource alerts use separate disk/ram dedupe keys
        class _FakeMonitor:
            async def sample(self) -> HostResourceSnapshot:
                return HostResourceSnapshot(
                    available=True,
                    cpu_percent=50.0,
                    cpu_cores=4,
                    memory_total_mb=16384,
                    memory_used_mb=15500,
                    memory_available_mb=884,
                    memory_percent=94.6,
                    recorded_at=datetime.now(UTC),
                    disk_total_bytes=100_000_000_000,
                    disk_used_bytes=93_000_000_000,
                    disk_free_bytes=7_000_000_000,
                    disk_percent=93.0,
                )

        await ws.check_and_notify_host_resources(_FakeMonitor())  # type: ignore[arg-type]
        assert len(sent) == 5  # both disk AND ram sent
        await ws.check_and_notify_host_resources(_FakeMonitor())  # type: ignore[arg-type]
        assert len(sent) == 5  # both suppressed by cooldown

        # Update notification fires exactly once per release version
        def gh_handler(_req: httpx.Request) -> httpx.Response:
            return httpx.Response(
                200,
                json={
                    "tag_name": "v99.9.9",
                    "name": "VoxelPod v99.9.9",
                    "html_url": "https://github.com/iiTzBambusel/voxelpod/releases/tag/v99.9.9",
                    "draft": False,
                    "prerelease": False,
                },
            )

        update_svc = UpdateCheckService(
            current_version="0.2.6",
            enabled=True,
            transport=httpx.MockTransport(gh_handler),
        )
        try:
            await ws.check_and_notify_update(update_svc)
            assert len(sent) == 6
            assert "v99.9.9" in json.dumps(sent[-1])
            ws._cooldowns.clear()
            await ws.check_and_notify_update(update_svc)
            assert len(sent) == 6  # AppMeta prevents re-notifying same release
        finally:
            await update_svc.aclose()

        # Verify all payloads forbid mentions
        for payload in sent:
            assert payload["allowed_mentions"] == {"parse": []}

        # Verify DB stores only masked URL, never plaintext token
        async with factory() as db:
            rows = list((await db.execute(select(Webhook))).scalars().all())
            for row in rows:
                assert _TOKEN_A not in row.url_masked
                assert row.last_status == "success"
    finally:
        await ws.shutdown()
        await ws.aclose()
        await engine.dispose()


def test_security_alert_on_login_rate_limit_and_no_pre_upgrade_webhook(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(204)

    settings = tmp_settings.model_copy(
        update={
            "enable_docker_events": False,
            "enable_backup_scheduler": False,
        }
    )
    limiter = AuthRateLimiter()
    limiter.LOGIN_IP_LIMIT = 1
    app = create_app(settings=settings, provider=FakeServerProvider(), rate_limiter=limiter)

    with TestClient(app, base_url=BASE_URL) as client:
        ws: WebhookService = app.state.webhook_service
        original_client = ws._client
        ws._client = httpx.AsyncClient(
            follow_redirects=False,
            transport=httpx.MockTransport(handler),
        )
        try:
            csrf = _complete_setup(client, caplog)
            client.post(
                "/api/system/webhooks",
                headers=_csrf_headers(csrf),
                json={
                    "name": "Security Alerts",
                    "url": VALID_DISCORD_URL,
                    "events": ["security_alert"],
                    "cooldown_seconds": 3600,
                },
            )
            # First login allowed (consumes ip limit), second triggers 429 + webhook
            r1 = client.post(
                "/api/auth/login",
                headers=ORIGIN,
                json={"username": "AdminUser", "password": "wrong-password-here"},
            )
            assert r1.status_code == 401
            r2 = client.post(
                "/api/auth/login",
                headers=ORIGIN,
                json={"username": "AdminUser", "password": "wrong-password-here"},
            )
            assert r2.status_code == 429
            asyncio.run(ws.wait_for_tasks())
            assert len(sent) == 1
            dump = json.dumps(sent[0])
            assert "Security Alert" in dump
            assert "wrong-password-here" not in dump
        finally:
            asyncio.run(ws._client.aclose())
            ws._client = original_client


@pytest.mark.asyncio
async def test_backup_webhook_skips_pre_upgrade_and_fires_for_regular_and_rollback(
    tmp_settings: Settings,
) -> None:
    sent: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        sent.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(204)

    settings = tmp_settings.model_copy(
        update={
            "enable_docker_events": False,
            "enable_backup_scheduler": False,
            "backup_min_free_bytes": 0,
        }
    )
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    cipher = SecretCipher(load_master_key(settings))
    ws = WebhookService(
        session_factory=factory,
        cipher=cipher,
        settings=settings,
        transport=httpx.MockTransport(handler),
    )
    provider = FakeServerProvider()

    from app.schemas.webhook import WebhookCreateRequest
    from app.services.backups import BackupManager
    from app.services.server_manager import StatusBroadcaster

    bm = BackupManager(
        session_factory=factory,
        provider=provider,
        cipher=cipher,
        settings=settings,
        broadcaster=StatusBroadcaster(),
        webhook_service=ws,
    )

    try:
        server_dir: Path = settings.data_dir / "servers" / "srv_bkp_wh"
        await asyncio.to_thread(server_dir.mkdir, parents=True, exist_ok=True)
        await asyncio.to_thread(
            (server_dir / "server.properties").write_text,
            "motd=Hello\n",
            encoding="utf-8",
        )

        async with factory() as db:
            srv = Server(
                id="srv_bkp_wh",
                name="BackupSMP",
                mc_type="PAPER",
                mc_version="1.21.4",
                image="itzg/minecraft-server:latest",
                memory_mb=2048,
                host_port=25581,
                runtime_state="stopped",
                active_operation="none",
                eula_accepted_at=datetime.now(UTC),
            )
            db.add(srv)
            await db.commit()

        await ws.create_webhook(
            "server",
            WebhookCreateRequest(
                name="Backup Hooks",
                url=VALID_DISCORD_URL,
                events=["backup_succeeded", "backup_failed"],
                cooldown_seconds=0,
            ),
            server_id="srv_bkp_wh",
        )

        # pre_upgrade backup must NOT trigger backup_succeeded or backup_failed
        await bm.create_pre_upgrade_backup_for_locked_server("srv_bkp_wh", note="Upgrade test")
        await ws.wait_for_tasks()
        assert len(sent) == 0

        # Regular manual backup triggers backup_succeeded
        bkp = await bm.trigger_backup("srv_bkp_wh", trigger="manual", wait=True)
        await ws.wait_for_tasks()
        assert bkp.status == "completed"
        assert len(sent) == 1
        assert "Backup Completed: BackupSMP" in json.dumps(sent[-1])

        # Corrupt archive causes rollback failure -> backup_failed webhook
        archive_path = settings.data_dir / "backups" / "srv_bkp_wh" / bkp.filename
        archive_path.write_bytes(b"corrupt")
        await bm.trigger_restore("srv_bkp_wh", bkp.id, create_pre_rollback_backup=False)
        await bm.wait_for_tasks()
        await ws.wait_for_tasks()
        assert len(sent) == 2
        assert "Rollback Failed: BackupSMP" in json.dumps(sent[-1])
    finally:
        await bm.shutdown()
        await ws.shutdown()
        await ws.aclose()
        await engine.dispose()
