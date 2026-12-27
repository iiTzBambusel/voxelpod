"""Tests for Stage 4a features: Aikar's flags, 2-step wizard, live stats, and host resources."""

from __future__ import annotations

import json
import logging
import re
from datetime import UTC, datetime
from pathlib import Path

import httpx
import pytest
from fastapi.testclient import TestClient

from app.config import Settings
from app.main import create_app
from app.providers.base import (
    ContainerStats,
    ProviderError,
    ServerCreateSpec,
    calculate_container_headroom_mb,
)
from app.providers.docker_itzg import DockerItzgProvider, parse_docker_stats
from app.providers.fake import FakeServerProvider
from app.services.resources import (
    HostResourceMonitor,
    compute_cpu_percent,
    compute_host_memory_summary,
    parse_proc_meminfo,
    parse_proc_stat_cpu,
)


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


def test_parse_docker_stats_cgroup_v2_and_v1() -> None:
    v2_payload = {
        "cpu_stats": {
            "cpu_usage": {"total_usage": 300_000_000},
            "system_cpu_usage": 1_000_000_000,
            "online_cpus": 4,
        },
        "precpu_stats": {
            "cpu_usage": {"total_usage": 100_000_000},
            "system_cpu_usage": 200_000_000,
        },
        "memory_stats": {
            "usage": 1_500_000_000,
            "limit": 3_000_000_000,
            "stats": {"inactive_file": 300_000_000},
        },
    }
    stats_v2 = parse_docker_stats(v2_payload)
    assert stats_v2.cpu_percent == 25.0
    assert stats_v2.memory_usage_bytes == 1_200_000_000
    assert stats_v2.memory_limit_bytes == 3_000_000_000
    assert stats_v2.memory_percent == 40.0
    assert stats_v2.online_cpus == 4

    v1_payload = {
        "cpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 100},
        "precpu_stats": {"cpu_usage": {"total_usage": 100}, "system_cpu_usage": 100},
        "memory_stats": {
            "usage": 1024,
            "limit": 2048,
            "stats": {"cache": 256},
        },
    }
    stats_v1 = parse_docker_stats(v1_payload)
    assert stats_v1.cpu_percent == 0.0
    assert stats_v1.memory_usage_bytes == 768
    assert stats_v1.memory_percent == 37.5


def test_dynamic_container_headroom_scaling() -> None:
    assert calculate_container_headroom_mb(1024) == 512
    assert calculate_container_headroom_mb(2048) == 512
    assert calculate_container_headroom_mb(4096) == 1024
    assert calculate_container_headroom_mb(6144) == 1536
    assert calculate_container_headroom_mb(8192) == 2048
    assert calculate_container_headroom_mb(12288) == 3072
    assert calculate_container_headroom_mb(16384) == 4096
    assert calculate_container_headroom_mb(24576) == 4096


def test_managed_env_keys_reject_aikar_and_override() -> None:
    for key in ("USE_AIKAR_FLAGS", "OVERRIDE_SERVER_PROPERTIES"):
        with pytest.raises(ValueError):
            ServerCreateSpec(
                server_id="srv_01",
                host_port=25565,
                rcon_password="a" * 32,
                accept_eula=True,
                extra_env={key: "true"},
            )


async def test_docker_provider_aikar_override_and_stats(tmp_path: Path) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            captured["create"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(201, json={"Id": "cid-4a"})
        if request.url.path == "/v1.47/containers/cid-4a/json":
            return httpx.Response(200, json={"Config": {"Labels": {"voxelpod.managed": "true"}}})
        if request.url.path == "/v1.47/containers/cid-4a/stats":
            return httpx.Response(
                200,
                json={
                    "cpu_stats": {
                        "cpu_usage": {"total_usage": 250_000_000},
                        "system_cpu_usage": 1_000_000_000,
                        "online_cpus": 2,
                    },
                    "precpu_stats": {
                        "cpu_usage": {"total_usage": 50_000_000},
                        "system_cpu_usage": 200_000_000,
                    },
                    "memory_stats": {"usage": 1000, "limit": 2000, "stats": {"inactive_file": 200}},
                },
            )
        if request.url.path == "/v1.47/containers/foreign/json":
            return httpx.Response(200, json={"Config": {"Labels": {}}})
        return httpx.Response(404)

    data_dir = tmp_path / "data"
    (data_dir / "servers").mkdir(parents=True)
    provider = DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=data_dir,
        host_data_dir="/srv/voxelpod",
        transport=httpx.MockTransport(handler),
    )
    try:
        spec = ServerCreateSpec(
            server_id="srv_aikar",
            host_port=25565,
            rcon_password="super-secure-password-32-chars!!",
            accept_eula=True,
            use_aikar_flags=True,
        )
        cid = await provider.create_server(spec)
        assert cid == "cid-4a"
        payload = captured["create"]
        assert isinstance(payload, dict)
        env_list = payload["Env"]
        assert "OVERRIDE_SERVER_PROPERTIES=false" in env_list
        assert "USE_AIKAR_FLAGS=true" in env_list

        stats = await provider.get_stats("cid-4a")
        assert stats.cpu_percent == 25.0
        assert stats.memory_usage_bytes == 800

        with pytest.raises(ProviderError, match="unmanaged"):
            await provider.get_stats("foreign")
    finally:
        await provider.aclose()


def test_proc_parsers_and_overcommit_summary() -> None:
    mem_raw = (
        "MemTotal:       16384000 kB\nMemFree:         2000000 kB\nMemAvailable:    8192000 kB\n"
    )
    parsed_mem = parse_proc_meminfo(mem_raw)
    assert parsed_mem == (16000, 8000, 8000)

    stat_1 = "cpu  100 0 50 850 0 0 0 0 0 0\n"
    stat_2 = "cpu  200 0 100 1000 0 0 0 0 0 0\n"
    p1 = parse_proc_stat_cpu(stat_1)
    p2 = parse_proc_stat_cpu(stat_2)
    assert p1 == (1000, 850)
    assert p2 == (1300, 1000)
    assert compute_cpu_percent(p1, p2) == 50.0

    summary_ok = compute_host_memory_summary(
        host_total_memory_mb=16000,
        allocated_running_memory_mb=8000,
        allocated_total_memory_mb=12000,
        warning_threshold_percent=80,
        confirm_threshold_percent=95,
    )
    assert summary_ok.running_allocated_percent == 50.0
    assert summary_ok.overcommit_warning is False

    summary_warn = compute_host_memory_summary(
        host_total_memory_mb=16000,
        allocated_running_memory_mb=13600,
        allocated_total_memory_mb=16000,
        warning_threshold_percent=80,
        confirm_threshold_percent=95,
    )
    assert summary_warn.running_allocated_percent == 85.0
    assert summary_warn.overcommit_warning is True


async def test_stage_4a_api_wizard_aikar_stats_and_host_resources(
    tmp_path: Path,
    tmp_settings: Settings,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.WARNING, logger="voxelpod.setup")
    meminfo_file = tmp_path / "meminfo"
    stat_file = tmp_path / "stat"
    meminfo_file.write_text("MemTotal: 8192000 kB\nMemAvailable: 4096000 kB\n", encoding="utf-8")
    stat_file.write_text("cpu  100 0 50 850 0 0 0 0 0 0\n", encoding="utf-8")

    monitor = HostResourceMonitor(
        meminfo_path=meminfo_file,
        stat_path=stat_file,
        sample_delay_seconds=0.0,
        cache_ttl_seconds=0.0,
    )
    settings = Settings(
        data_dir=tmp_settings.data_dir,
        host_data_dir=tmp_settings.host_data_dir,
        master_key=tmp_settings.master_key,
        enable_docker_events=False,
    )
    provider = FakeServerProvider()
    app = create_app(settings=settings, provider=provider, host_resources=monitor)

    with TestClient(app, base_url="http://localhost:8000") as client:
        csrf = _bootstrap_client(client, caplog)
        headers = {"Origin": "http://localhost:8000", "X-CSRF-Token": csrf}

        # Create Base Server with Step-2 game_settings and Aikar's flags
        base_resp = client.post(
            "/api/servers",
            headers=headers,
            json={
                "name": "WizardBase",
                "mc_type": "PAPER",
                "mc_version": "1.21.4",
                "memory_mb": 4096,
                "use_aikar_flags": True,
                "accept_eula": True,
                "auto_start": True,
                "game_settings": {
                    "max_players": 42,
                    "gamemode": "adventure",
                    "difficulty": "hard",
                    "pvp": False,
                    "motd": "Stage 4a MOTD",
                    "level_seed": "12345",
                    "view_distance": 12,
                },
            },
        )
        assert base_resp.status_code == 201
        base_id = base_resp.json()["id"]
        assert base_resp.json()["use_aikar_flags"] is True
        await app.state.server_manager.wait_for_tasks()

        # Verify server.properties was created with Step-2 settings + RCON secret
        cfg = client.get(f"/api/servers/{base_id}/config").json()
        assert cfg["exists"] is True
        assert cfg["properties"]["max-players"] == "42"
        assert cfg["properties"]["gamemode"] == "adventure"
        assert cfg["properties"]["difficulty"] == "hard"
        assert cfg["properties"]["pvp"] == "false"
        assert cfg["properties"]["motd"] == "Stage 4a MOTD"
        assert cfg["properties"]["level-seed"] == "12345"
        assert cfg["properties"]["view-distance"] == "12"
        assert "rcon.password" not in cfg["properties"]

        # Create Modpack Server with game_settings + Aikar's flags
        mp_resp = client.post(
            "/api/modpacks/deploy",
            headers=headers,
            json={
                "platform": "modrinth",
                "project_id": "testpack1",
                "modpack_name": "Test Pack",
                "server_name": "WizardModpack",
                "memory_mb": 4096,
                "use_aikar_flags": True,
                "accept_eula": True,
                "auto_start": False,
                "game_settings": {"max_players": 16, "motd": "Modpack MOTD"},
            },
        )
        assert mp_resp.status_code == 201
        mp_id = mp_resp.json()["id"]
        await app.state.server_manager.wait_for_tasks()
        mp_cfg = client.get(f"/api/servers/{mp_id}/config").json()
        assert mp_cfg["properties"]["max-players"] == "16"

        # Per-server stats: running vs stopped
        provider.set_stats(
            f"fake-{base_id}",
            ContainerStats(
                cpu_percent=37.5,
                memory_usage_bytes=1_073_741_824,
                memory_limit_bytes=4_831_838_208,
                memory_percent=22.2,
                online_cpus=4,
                recorded_at=datetime.now(UTC),
            ),
        )
        running_stats = client.get(f"/api/servers/{base_id}/stats")
        assert running_stats.status_code == 200
        assert running_stats.json()["available"] is True
        assert running_stats.json()["cpu_percent"] == 37.5

        stopped_stats = client.get(f"/api/servers/{mp_id}/stats")
        assert stopped_stats.status_code == 200
        assert stopped_stats.json()["available"] is False

        # Host resources & meta overcommit check (4096 running / 8000 total = 51.2%)
        res_resp = client.get("/api/servers/resources")
        assert res_resp.status_code == 200
        res_json = res_resp.json()
        assert res_json["available"] is True
        assert res_json["memory_total_mb"] == 8000
        assert res_json["allocated_running_memory_mb"] == 4096
        assert res_json["allocated_total_memory_mb"] == 8192
        assert res_json["overcommit_warning"] is False

        # Toggle Aikar's flags via PATCH triggers recreate
        patch_resp = client.patch(
            f"/api/servers/{mp_id}",
            headers=headers,
            json={"use_aikar_flags": False},
        )
        assert patch_resp.status_code == 200
        assert patch_resp.json()["use_aikar_flags"] is False
        await app.state.server_manager.wait_for_tasks()
