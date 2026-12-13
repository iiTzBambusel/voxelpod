"""Live Docker integration test for Stage 1c server lifecycle, logs, and RCON."""

from __future__ import annotations

import asyncio
import contextlib
import os
import secrets
import shutil
import time
from pathlib import Path
from typing import Literal

import pytest

from app.providers.base import ServerCreateSpec
from app.providers.docker_itzg import DockerItzgProvider
from app.services.rcon import RconError, send_rcon_command

pytestmark = pytest.mark.integration


def _test_config() -> tuple[str, Literal["dns", "bridge_ip"], Path, str]:
    proxy_url = os.environ.get("VOXELPOD_TEST_PROXY_URL", "http://127.0.0.1:2375")
    rcon_mode_raw = os.environ.get("VOXELPOD_TEST_RCON_MODE", "bridge_ip")
    rcon_mode: Literal["dns", "bridge_ip"] = "dns" if rcon_mode_raw == "dns" else "bridge_ip"
    data_dir = Path(os.environ.get("VOXELPOD_TEST_DATA_DIR", "/tmp/voxelpod-stage1c-it"))
    data_dir.mkdir(parents=True, exist_ok=True)
    host_data_dir = os.environ.get("VOXELPOD_TEST_HOST_DATA_DIR", data_dir.as_posix())
    return proxy_url, rcon_mode, data_dir, host_data_dir


async def test_stage_1c_live_lifecycle_logs_and_rcon() -> None:
    proxy_url, rcon_mode, data_dir, host_data_dir = _test_config()
    uid = os.getuid()
    gid = os.getgid()
    server_id = f"it1c-{secrets.token_hex(4)}"
    rcon_password = secrets.token_urlsafe(24)

    provider = DockerItzgProvider(
        proxy_url=proxy_url,
        data_dir=data_dir,
        host_data_dir=host_data_dir,
        uid=uid,
        gid=gid,
        mc_network="voxelpod-mc",
        mc_bind_address="127.0.0.1",
        rcon_address_mode=rcon_mode,
    )

    container_id: str | None = None
    try:
        assert await provider.ping() is True
        await provider.ensure_image("itzg/minecraft-server:latest")

        spec = ServerCreateSpec(
            server_id=server_id,
            host_port=25598,
            rcon_password=rcon_password,
            accept_eula=True,
            image="itzg/minecraft-server:latest",
            mc_type="VANILLA",
            mc_version="LATEST",
            memory_mb=1024,
        )
        container_id = await provider.create_server(spec)
        await provider.start_server(container_id)

        managed = await provider.list_managed_containers()
        assert any(item.server_id == server_id for item in managed)
        assert 25598 in await provider.list_used_docker_ports()

        deadline = time.monotonic() + 240.0
        rcon_reply: str | None = None
        while time.monotonic() < deadline:
            status = await provider.get_status(container_id)
            if status.state == "crashed":
                raise AssertionError(f"Container crashed with exit_code={status.exit_code}")
            if status.state == "running":
                endpoint = await provider.get_rcon_endpoint(container_id)
                try:
                    rcon_reply = await send_rcon_command(
                        endpoint.host,
                        endpoint.port,
                        rcon_password,
                        "list",
                    )
                    break
                except RconError:
                    pass
            await asyncio.sleep(3.0)

        assert rcon_reply is not None
        assert "players online" in rcon_reply.lower()

        logs = [line async for line in provider.stream_logs(container_id, tail=50, follow=False)]
        assert len(logs) > 0

        await provider.stop_server(container_id, timeout_seconds=30)
        stopped = await provider.get_status(container_id)
        assert stopped.state == "stopped"
    finally:
        if container_id is not None:
            with contextlib.suppress(Exception):
                await provider.remove_server(container_id, force=True)
        await provider.aclose()
        shutil.rmtree(data_dir / "servers" / server_id, ignore_errors=True)
