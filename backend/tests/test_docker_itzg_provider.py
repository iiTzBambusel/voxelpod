"""Unit tests for DockerItzgProvider using httpx.MockTransport."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import httpx
import pytest

from app.providers.base import ProviderError, ServerCreateSpec
from app.providers.docker_itzg import DockerItzgProvider


def _make_provider(
    tmp_path: Path,
    handler: object,
    *,
    rcon_mode: str = "dns",
) -> DockerItzgProvider:
    data_dir = tmp_path / "data"
    (data_dir / "servers").mkdir(parents=True, exist_ok=True)
    transport = httpx.MockTransport(handler)  # type: ignore[arg-type]
    return DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=data_dir,
        host_data_dir="/srv/voxelpod",
        uid=1000,
        gid=1000,
        mc_network="voxelpod-mc",
        mc_bind_address="127.0.0.1",
        rcon_address_mode=rcon_mode,  # type: ignore[arg-type]
        transport=transport,
    )


def test_spec_rejects_disallowed_image_and_managed_env() -> None:
    with pytest.raises(ProviderError):
        ServerCreateSpec(
            server_id="srv_01",
            host_port=25565,
            rcon_password="a" * 32,
            accept_eula=True,
            image="alpine:latest",
        )

    with pytest.raises(ValueError):
        ServerCreateSpec(
            server_id="srv_01",
            host_port=25565,
            rcon_password="a" * 32,
            accept_eula=True,
            extra_env={"RCON_PASSWORD": "leak"},
        )


async def test_create_server_builds_hardened_payload_and_secret_file(tmp_path: Path) -> None:
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            captured["query"] = dict(request.url.params)
            captured["json"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(201, json={"Id": "cid-123"})
        return httpx.Response(404)

    provider = _make_provider(tmp_path, handler)
    try:
        spec = ServerCreateSpec(
            server_id="srv-alpha",
            host_port=25565,
            rcon_password="very-secure-rcon-password-32chars",
            accept_eula=True,
            mc_type="VANILLA",
            mc_version="LATEST",
            memory_mb=1024,
        )
        cid = await provider.create_server(spec)
        assert cid == "cid-123"
    finally:
        await provider.aclose()

    payload = captured["json"]
    assert isinstance(payload, dict)
    assert payload["Image"] == "itzg/minecraft-server:latest"
    assert payload["User"] == "1000:1000"
    assert payload["Labels"] == {"voxelpod.managed": "true", "voxelpod.server_id": "srv-alpha"}
    assert "25575/tcp" not in payload["ExposedPorts"]

    env_list = payload["Env"]
    assert "RCON_PASSWORD_FILE=/data/.voxelpod-rcon-secret" in env_list
    assert not any(item.startswith("RCON_PASSWORD=") for item in env_list)
    assert "UID=1000" in env_list
    assert "GID=1000" in env_list

    host_cfg = payload["HostConfig"]
    assert host_cfg["Privileged"] is False
    assert host_cfg["SecurityOpt"] == ["no-new-privileges:true"]
    assert host_cfg["CapDrop"] == ["ALL"]
    assert host_cfg["Binds"] == ["/srv/voxelpod/servers/srv-alpha:/data"]
    assert host_cfg["NetworkMode"] == "voxelpod-mc"
    assert host_cfg["PortBindings"] == {"25565/tcp": [{"HostIp": "127.0.0.1", "HostPort": "25565"}]}

    secret_file = tmp_path / "data" / "servers" / "srv-alpha" / ".voxelpod-rcon-secret"
    assert secret_file.read_text(encoding="utf-8") == "very-secure-rcon-password-32chars"
    assert stat.S_IMODE(os.stat(secret_file).st_mode) == 0o600


async def test_unmanaged_container_is_rejected(tmp_path: Path) -> None:
    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1.47/containers/foreign/json":
            return httpx.Response(200, json={"Config": {"Labels": {}}})
        return httpx.Response(500)

    provider = _make_provider(tmp_path, handler)
    try:
        with pytest.raises(ProviderError, match="unmanaged"):
            await provider.stop_server("foreign")
    finally:
        await provider.aclose()


async def test_rcon_endpoint_dns_and_bridge_ip(tmp_path: Path) -> None:
    inspect_payload = {
        "Name": "/voxelpod-mc-srv-01",
        "Config": {"Labels": {"voxelpod.managed": "true"}},
        "NetworkSettings": {"Networks": {"voxelpod-mc": {"IPAddress": "172.22.0.5"}}},
    }

    def handler(request: httpx.Request) -> httpx.Response:
        if request.url.path == "/v1.47/containers/cid-1/json":
            return httpx.Response(200, json=inspect_payload)
        return httpx.Response(404)

    dns_provider = _make_provider(tmp_path, handler, rcon_mode="dns")
    ip_provider = _make_provider(tmp_path, handler, rcon_mode="bridge_ip")
    try:
        dns_ep = await dns_provider.get_rcon_endpoint("cid-1")
        ip_ep = await ip_provider.get_rcon_endpoint("cid-1")
        assert dns_ep.host == "voxelpod-mc-srv-01"
        assert dns_ep.port == 25575
        assert ip_ep.host == "172.22.0.5"
        assert ip_ep.port == 25575
    finally:
        await dns_provider.aclose()
        await ip_provider.aclose()
