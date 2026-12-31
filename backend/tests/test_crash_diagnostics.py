"""Tests for persistent server crash diagnostics, redaction, classification, and API."""

from __future__ import annotations

import asyncio
import logging
import os
import re
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from app.config import Settings
from app.db.session import create_db_engine, create_session_factory, run_migrations
from app.main import create_app
from app.models.audit import AuditLog
from app.models.crash import ServerCrash
from app.models.server import Server
from app.providers.base import ContainerEvent, ContainerStatus
from app.providers.fake import FakeServerProvider
from app.security.crypto import SecretCipher
from app.security.paths import ensure_data_directories
from app.services.audit import AuditService
from app.services.crash_diagnostics import (
    _read_crash_log_file,
    classify_crash,
    delete_server_crash_dir,
    record_server_crash,
    redact_crash_log_lines,
)
from app.services.reconciler import handle_container_event
from app.services.secrets import set_encrypted_secret
from app.services.webhooks import WebhookService


def _bootstrap_client(client: TestClient, caplog: pytest.LogCaptureFixture) -> str:
    setup_token = ""
    for record in caplog.records:
        match = re.search(r"One-Time Setup Token:\s*([A-Za-z0-9_-]+)", record.getMessage())
        if match:
            setup_token = match.group(1)
            break
    assert setup_token

    resp = client.post(
        "/api/setup",
        headers={"Origin": "http://localhost:8000"},
        json={
            "setup_token": setup_token,
            "username": "AdminUser",
            "password": "correct-horse-battery-staple",
        },
    )
    assert resp.status_code == 201
    return str(resp.json()["csrf_token"])


def test_redact_crash_log_lines_strips_secrets_and_truncates() -> None:
    lines = [
        "\x1b[31m[init] Starting with RCON_PASSWORD=supersecretvalue123\x1b[0m",
        "Authorization: Bearer top-secret-jwt-token",
        "Webhook https://discord.com/api/webhooks/123456/abcdef_secret_token",
        "CF_API_KEY=my-curseforge-key-9999",
        "Line 5",
        "Line 6",
    ]
    redacted, truncated = redact_crash_log_lines(
        lines,
        known_secrets=("known-rcon-pass-xyz",),
        max_lines=4,
        max_bytes=4096,
    )
    assert truncated is True
    assert len(redacted) == 4
    joined = "\n".join(redacted)
    assert "abcdef_secret_token" not in joined
    assert "my-curseforge-key-9999" not in joined
    assert "[REDACTED]" in joined
    assert "\x1b[" not in joined

    redacted_all, truncated_all = redact_crash_log_lines(
        lines,
        known_secrets=("supersecretvalue123",),
        max_lines=50,
        max_bytes=4096,
    )
    assert truncated_all is False
    all_joined = "\n".join(redacted_all)
    assert "supersecretvalue123" not in all_joined
    assert "top-secret-jwt-token" not in all_joined


@pytest.mark.parametrize(
    ("exit_code", "oom_killed", "lines", "expected_cause"),
    [
        (137, True, ["Killed"], "container_oom"),
        (
            1,
            False,
            ["[Server thread/ERROR]: java.lang.OutOfMemoryError: Java heap space"],
            "java_heap_oom",
        ),
        (
            1,
            False,
            [
                "java.lang.UnsupportedClassVersionError: net/minecraft/Main "
                "has been compiled by a more recent version of the Java Runtime (version 65.0)"
            ],
            "java_version_mismatch",
        ),
        (
            1,
            False,
            ["You need to agree to the EULA in order to run the server."],
            "eula_not_accepted",
        ),
        (
            1,
            False,
            ["**** FAILED TO BIND TO PORT!", "java.net.BindException: Address already in use"],
            "port_in_use",
        ),
        (
            1,
            False,
            [
                "SessionLock$ExceptionWorldConflict: "
                "already locked (possibly by another Minecraft instance)"
            ],
            "world_corrupt",
        ),
        (
            1,
            False,
            ["net.minecraftforge.fml.ModLoadingException: Mod testmod failed"],
            "mod_or_plugin_error",
        ),
        (1, False, ["[init] [ERROR] Unable to download modpack archive"], "startup_failed"),
        (2, False, ["Some completely unrecognized exit message"], "unknown"),
    ],
)
def test_classify_crash_causes(
    exit_code: int | None,
    oom_killed: bool,
    lines: list[str],
    expected_cause: str,
) -> None:
    cause, summary = classify_crash(exit_code, oom_killed, lines)
    assert cause == expected_cause
    assert summary is not None


class _CrashLogProvider(FakeServerProvider):
    def __init__(
        self, log_lines: list[str], *, exit_code: int = 1, oom_killed: bool = False
    ) -> None:
        super().__init__()
        self._log_lines = log_lines
        self._exit_code = exit_code
        self._oom_killed = oom_killed

    async def get_status(self, container_id: str) -> ContainerStatus:
        return ContainerStatus(
            container_id=container_id,
            state="crashed",
            health=None,
            exit_code=self._exit_code,
            oom_killed=self._oom_killed,
            finished_at="2026-12-31T15:00:00.123456Z",
        )

    async def stream_logs(
        self,
        container_id: str,
        *,
        tail: int = 200,
        follow: bool = True,
    ) -> AsyncIterator[str]:
        for line in self._log_lines[-tail:]:
            yield line


async def test_record_crash_dedup_rotation_audit_and_symlink_guard(tmp_path: Path) -> None:
    settings = Settings(
        data_dir=tmp_path,
        crash_log_max_lines=50,
        crash_log_max_kb=64,
        crash_history_max_per_server=3,
    )
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    session_factory: async_sessionmaker[AsyncSession] = create_session_factory(engine)
    cipher = SecretCipher(os.urandom(32))
    audit = AuditService(session_factory=session_factory, settings=settings)

    provider = _CrashLogProvider(
        [
            "Starting server...",
            "RCON secret=my-very-secret-rcon-pass-1234",
            "java.lang.OutOfMemoryError: Java heap space",
        ],
        exit_code=1,
        oom_killed=False,
    )

    async with session_factory() as db:
        srv = Server(
            id="srv-crash-test",
            name="Crash Test",
            mc_type="PAPER",
            mc_version="1.21.4",
            image="itzg/minecraft-server:latest",
            memory_mb=2048,
            host_port=25565,
            container_id="cid-1",
            runtime_state="running",
            active_operation="none",
            eula_accepted_at=datetime.now(UTC),
        )
        db.add(srv)
        await db.flush()
        await set_encrypted_secret(
            db,
            cipher,
            "server:srv-crash-test:rcon_password",
            "my-very-secret-rcon-pass-1234",
        )

        crash1 = await record_server_crash(
            db,
            srv,
            provider=provider,
            cipher=cipher,
            settings=settings,
            exit_code=1,
            oom_killed=False,
            finished_at="2026-12-31T15:00:00Z",
            audit_service=audit,
        )
        assert crash1 is not None
        assert crash1.cause_code == "java_heap_oom"
        assert crash1.log_file is not None
        assert srv.last_crash_cause == "java_heap_oom"

        # Deduplicate same container_id + finished_at
        dup = await record_server_crash(
            db,
            srv,
            provider=provider,
            cipher=cipher,
            settings=settings,
            exit_code=1,
            oom_killed=False,
            finished_at="2026-12-31T15:00:00Z",
            audit_service=audit,
        )
        assert dup is None

        # Verify persisted log has secret redacted and rejects path traversal
        content = _read_crash_log_file(tmp_path, "srv-crash-test", crash1.log_file, max_bytes=65536)
        assert content is not None
        assert "my-very-secret-rcon-pass-1234" not in content
        assert "[REDACTED]" in content
        assert (
            _read_crash_log_file(tmp_path, "srv-crash-test", "../secret.log", max_bytes=65536)
            is None
        )

        # Trigger rotation beyond max_per_server=3
        for idx in range(3):
            await record_server_crash(
                db,
                srv,
                provider=provider,
                cipher=cipher,
                settings=settings,
                exit_code=1,
                oom_killed=False,
                finished_at=f"2026-12-31T15:0{idx + 1}:00Z",
                audit_service=audit,
            )
        await db.commit()

        rows = list(
            (await db.execute(select(ServerCrash).where(ServerCrash.server_id == "srv-crash-test")))
            .scalars()
            .all()
        )
        assert len(rows) == 3

        audit_rows = list(
            (await db.execute(select(AuditLog).where(AuditLog.action == "server.crashed")))
            .scalars()
            .all()
        )
        assert len(audit_rows) == 4

    delete_server_crash_dir(tmp_path, "srv-crash-test")
    assert not (tmp_path / "crashes" / "srv-crash-test").exists()
    await engine.dispose()


async def test_handle_container_event_records_crash_and_notifies_webhook(tmp_path: Path) -> None:
    settings = Settings(data_dir=tmp_path)
    ensure_data_directories(settings.data_dir)
    run_migrations(settings.sync_database_url)
    engine = create_db_engine(settings.database_url)
    session_factory = create_session_factory(engine)
    cipher = SecretCipher(os.urandom(32))
    audit = AuditService(session_factory=session_factory, settings=settings)

    captured_webhooks: list[dict[str, object]] = []

    class _StubWebhook(WebhookService):
        def notify_server_crashed(
            self,
            server: Server,
            *,
            exit_code: int | None,
            cause_code: str | None = None,
            oom_killed: bool = False,
            cause_summary: str | None = None,
        ) -> None:
            captured_webhooks.append(
                {
                    "server_id": server.id,
                    "exit_code": exit_code,
                    "cause_code": cause_code,
                    "oom_killed": oom_killed,
                    "cause_summary": cause_summary,
                }
            )

    provider = _CrashLogProvider(
        ["[Server thread/ERROR]: FAILED TO BIND TO PORT!"],
        exit_code=1,
        oom_killed=False,
    )
    async with session_factory() as db:
        db.add(
            Server(
                id="srv-ev",
                name="Event Server",
                mc_type="VANILLA",
                mc_version="1.21.4",
                image="itzg/minecraft-server:latest",
                memory_mb=2048,
                host_port=25565,
                container_id="cid-ev",
                runtime_state="running",
                active_operation="none",
                eula_accepted_at=datetime.now(UTC),
            )
        )
        await db.commit()

    webhook_svc = _StubWebhook(session_factory=session_factory, cipher=cipher, settings=settings)
    await handle_container_event(
        ContainerEvent(action="die", container_id="cid-ev", server_id="srv-ev", exit_code=1),
        session_factory,
        provider,
        cipher=cipher,
        settings=settings,
        webhook_service=webhook_svc,
        audit_service=audit,
    )

    assert len(captured_webhooks) == 1
    assert captured_webhooks[0]["cause_code"] == "port_in_use"
    assert captured_webhooks[0]["exit_code"] == 1
    await engine.dispose()


def test_crash_diagnostics_api_endpoints(
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    provider = FakeServerProvider()
    app = create_app(settings=tmp_settings, provider=provider)
    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)

        create_resp = client.post(
            "/api/servers",
            json={
                "name": "Crash API Server",
                "mc_type": "VANILLA",
                "mc_version": "1.21.4",
                "memory_mb": 2048,
                "accept_eula": True,
                "auto_start": False,
            },
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
        )
        assert create_resp.status_code == 201
        server_id = create_resp.json()["id"]

        async def _seed_crash() -> str:
            sf = app.state.session_factory
            settings = app.state.settings
            cipher = app.state.cipher
            audit = app.state.audit_service
            async with sf() as db:
                srv = await db.get(Server, server_id)
                assert srv is not None
                srv.container_id = "cid-api"
                crash_provider = _CrashLogProvider(
                    ["[init] [ERROR] Unable to download server jar"],
                    exit_code=1,
                )
                crash = await record_server_crash(
                    db,
                    srv,
                    provider=crash_provider,
                    cipher=cipher,
                    settings=settings,
                    exit_code=1,
                    oom_killed=False,
                    finished_at="2026-12-31T16:00:00Z",
                    audit_service=audit,
                )
                await db.commit()
                assert crash is not None
                return crash.id

        crash_id = asyncio.run(_seed_crash())

        srv_resp = client.get(f"/api/servers/{server_id}")
        assert srv_resp.status_code == 200
        assert srv_resp.json()["last_crash_cause"] == "startup_failed"
        assert srv_resp.json()["crash_count"] == 1

        list_resp = client.get(f"/api/servers/{server_id}/crashes")
        assert list_resp.status_code == 200
        data = list_resp.json()
        assert data["total"] == 1
        assert data["items"][0]["cause_code"] == "startup_failed"
        assert data["items"][0]["log_available"] is True

        detail_resp = client.get(f"/api/servers/{server_id}/crashes/{crash_id}")
        assert detail_resp.status_code == 200
        assert "Unable to download server jar" in detail_resp.json()["log_content"]

        # CSRF required for delete
        no_csrf = client.delete(
            f"/api/servers/{server_id}/crashes/{crash_id}",
            headers={"Origin": "http://localhost:8000"},
        )
        assert no_csrf.status_code == 403

        del_resp = client.delete(
            f"/api/servers/{server_id}/crashes/{crash_id}",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
        )
        assert del_resp.status_code == 204

        missing = client.get(f"/api/servers/{server_id}/crashes/{crash_id}")
        assert missing.status_code == 404
        assert missing.json()["error_code"] == "servers.crash_not_found"

        # Clear all
        crash_id_2 = asyncio.run(_seed_crash())
        assert crash_id_2
        clear_resp = client.delete(
            f"/api/servers/{server_id}/crashes",
            headers={"Origin": "http://localhost:8000", "X-CSRF-Token": csrf},
        )
        assert clear_resp.status_code == 204
        assert client.get(f"/api/servers/{server_id}/crashes").json()["total"] == 0
