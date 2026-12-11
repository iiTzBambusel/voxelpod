"""Live Docker integration test for the Stage 1a technical risk spike."""

from __future__ import annotations

import asyncio
import os
import secrets
import shutil
import time
from pathlib import Path
from typing import Literal

import httpx
import pytest

from app.providers.base import ProviderError, ServerCreateSpec
from app.providers.docker_itzg import DockerItzgProvider
from app.services.rcon import RconError, send_rcon_command

pytestmark = pytest.mark.integration


def _test_config() -> tuple[str, Literal["dns", "bridge_ip"], Path, str]:
    proxy_url = os.environ.get("VOXELPOD_TEST_PROXY_URL", "http://127.0.0.1:2375")
    rcon_mode_raw = os.environ.get("VOXELPOD_TEST_RCON_MODE", "bridge_ip")
    rcon_mode: Literal["dns", "bridge_ip"] = "dns" if rcon_mode_raw == "dns" else "bridge_ip"
    data_dir_env = os.environ.get("VOXELPOD_TEST_DATA_DIR")
    if data_dir_env:
        data_dir = Path(data_dir_env)
    else:
        data_dir = Path("/tmp/voxelpod-risk-spike")
    data_dir.mkdir(parents=True, exist_ok=True)
    host_data_dir = os.environ.get("VOXELPOD_TEST_HOST_DATA_DIR", data_dir.as_posix())
    return proxy_url, rcon_mode, data_dir, host_data_dir


async def test_socket_proxy_allowlist_enforced() -> None:
    proxy_url, _, _, _ = _test_config()
    async with httpx.AsyncClient(base_url=proxy_url, timeout=10.0) as client:
        ping_resp = await client.get("/_ping")
        assert ping_resp.status_code == 200
        assert ping_resp.text.strip() == "OK"

        version_resp = await client.get("/v1.47/version")
        assert version_resp.status_code == 200

        for method, path in [
            ("GET", "/v1.47/volumes"),
            ("GET", "/v1.47/networks"),
            ("POST", "/v1.47/containers/nonexistent/exec"),
            ("DELETE", "/v1.47/images/alpine:latest"),
        ]:
            resp = await client.request(method, path)
            msg = f"Expected 403 for {method} {path}, got {resp.status_code}"
            assert resp.status_code == 403, msg


async def test_hardened_itzg_container_bind_mount_and_rcon() -> None:
    proxy_url, rcon_mode, data_dir, host_data_dir = _test_config()
    uid = os.getuid()
    gid = os.getgid()
    server_id = f"spike-{secrets.token_hex(4)}"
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
        # Note: wollomatic/socket-proxy matches URL.Path only (not query params),
        # so image restriction is enforced by DockerItzgProvider's server-side whitelist.
        with pytest.raises(ProviderError, match="not allowed"):
            await provider.pull_image("alpine:latest")
        await provider.pull_image("itzg/minecraft-server:latest")

        spec = ServerCreateSpec(
            server_id=server_id,
            host_port=25599,
            rcon_password=rcon_password,
            accept_eula=True,
            image="itzg/minecraft-server:latest",
            mc_type="VANILLA",
            mc_version="LATEST",
            memory_mb=1024,
        )
        container_id = await provider.create_server(spec)
        await provider.start_server(container_id)

        inspect_data = await provider.inspect_managed(container_id)
        assert inspect_data["Config"]["User"] == f"{uid}:{gid}"
        assert inspect_data["HostConfig"]["Privileged"] is False
        assert inspect_data["HostConfig"]["CapDrop"] == ["ALL"]
        assert "no-new-privileges:true" in (inspect_data["HostConfig"]["SecurityOpt"] or [])

        env_list: list[str] = inspect_data["Config"]["Env"] or []
        assert "RCON_PASSWORD_FILE=/data/.voxelpod-rcon-secret" in env_list
        assert not any(item.startswith("RCON_PASSWORD=") for item in env_list)

        port_bindings = inspect_data["HostConfig"].get("PortBindings") or {}
        assert "25575/tcp" not in port_bindings

        deadline = time.monotonic() + 240.0
        rcon_reply: str | None = None
        last_error: str = ""
        while time.monotonic() < deadline:
            status = await provider.get_status(container_id)
            if status.state == "crashed":
                raise AssertionError(
                    f"Minecraft container crashed early with exit_code={status.exit_code}"
                )
            if status.state == "running":
                endpoint = await provider.get_rcon_endpoint(container_id)
                try:
                    rcon_reply = await send_rcon_command(
                        endpoint.host,
                        endpoint.port,
                        rcon_password,
                        "list",
                        timeout_seconds=5.0,
                    )
                    break
                except RconError as exc:
                    last_error = str(exc)
            await asyncio.sleep(3.0)

        assert rcon_reply is not None, f"RCON did not become ready in time: {last_error}"
        assert "players" in rcon_reply.lower()

        server_dir = data_dir / "servers" / server_id
        props_file = server_dir / "server.properties"
        assert props_file.is_file(), "server.properties missing on host bind mount"
        stat_result = props_file.stat()
        assert stat_result.st_uid == uid
        assert stat_result.st_gid == gid
    finally:
        if container_id is not None:
            try:
                await provider.stop_server(container_id, timeout_seconds=20)
            except ProviderError:
                pass
            try:
                await provider.remove_server(container_id, force=True)
            except ProviderError:
                pass
        await provider.aclose()
        server_dir_cleanup = data_dir / "servers" / server_id
        if server_dir_cleanup.exists():
            shutil.rmtree(server_dir_cleanup, ignore_errors=True)
