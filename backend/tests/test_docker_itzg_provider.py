"""Unit tests for DockerItzgProvider using httpx.MockTransport."""

from __future__ import annotations

import json
import os
import stat
from pathlib import Path

import httpx
import pytest

from app.providers.base import (
    ModpackSpec,
    ProviderError,
    ServerCreateSpec,
    calculate_init_memory_mb,
)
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


def test_modpack_spec_and_managed_env_validation() -> None:
    with pytest.raises(ValueError):
        ModpackSpec(platform="curseforge", project_id="123", slug=None)
    with pytest.raises(ValueError):
        ModpackSpec(platform="modrinth", project_id="../bad")
    with pytest.raises(ValueError):
        ServerCreateSpec(
            server_id="srv_01",
            host_port=25565,
            rcon_password="a" * 32,
            accept_eula=True,
            extra_env={"CF_API_KEY": "leak"},
        )


async def test_create_server_modpack_envs_and_java8_cf_key_file(tmp_path: Path) -> None:
    captured_envs: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            body = json.loads(request.content.decode("utf-8"))
            captured_envs.append(body["Env"])
            return httpx.Response(201, json={"Id": f"cid-{len(captured_envs)}"})
        return httpx.Response(404)

    provider = _make_provider(tmp_path, handler)
    try:
        # 1. Modrinth
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-mr",
                host_port=25565,
                rcon_password="r" * 32,
                accept_eula=True,
                mc_type="MODRINTH",
                modpack=ModpackSpec(platform="modrinth", project_id="abc123", version_id="v1"),
            )
        )
        assert "TYPE=MODRINTH" in captured_envs[-1]
        assert "MODRINTH_MODPACK=abc123" in captured_envs[-1]
        assert "MODRINTH_VERSION=v1" in captured_envs[-1]

        # 2. FTB
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-ftb",
                host_port=25566,
                rcon_password="r" * 32,
                accept_eula=True,
                mc_type="FTBA",
                modpack=ModpackSpec(platform="ftb", project_id="125", version_id="100653"),
            )
        )
        assert "TYPE=FTBA" in captured_envs[-1]
        assert "FTB_MODPACK_ID=125" in captured_envs[-1]
        assert "FTB_MODPACK_VERSION_ID=100653" in captured_envs[-1]

        # 3. CurseForge on Java 21: NEVER writes .voxelpod-cf-api-key
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-cf",
                host_port=25567,
                rcon_password="r" * 32,
                accept_eula=True,
                image="itzg/minecraft-server:java21",
                mc_type="AUTO_CURSEFORGE",
                modpack=ModpackSpec(
                    platform="curseforge",
                    project_id="925200",
                    slug="all-the-mods-10",
                    version_id="5990001",
                ),
            )
        )
        assert "TYPE=AUTO_CURSEFORGE" in captured_envs[-1]
        assert "CF_SLUG=all-the-mods-10" in captured_envs[-1]
        assert "CF_FILE_ID=5990001" in captured_envs[-1]
        assert not any(e.startswith("CF_API_KEY") for e in captured_envs[-1])
        cf_secret_file = tmp_path / "data" / "servers" / "srv-cf" / ".voxelpod-cf-api-key"
        assert not cf_secret_file.exists()

        # 4. CurseForge on Java 8: writes 0600 .voxelpod-cf-api-key and sets CF_API_KEY_FILE
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-cf",
                host_port=25567,
                rcon_password="r" * 32,
                accept_eula=True,
                image="itzg/minecraft-server:java8",
                mc_type="AUTO_CURSEFORGE",
                modpack=ModpackSpec(
                    platform="curseforge",
                    project_id="238222",
                    slug="skyfactory-4",
                ),
                cf_api_key="my-cf-secret-key",
            )
        )
        assert "CF_API_KEY_FILE=/data/.voxelpod-cf-api-key" in captured_envs[-1]
        assert not any(e.startswith("CF_API_KEY=") for e in captured_envs[-1])
        assert cf_secret_file.read_text(encoding="utf-8") == "my-cf-secret-key"
        assert stat.S_IMODE(os.stat(cf_secret_file).st_mode) == 0o600

        # 5. Recreating back to Java 21 deletes stale .voxelpod-cf-api-key
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-cf",
                host_port=25567,
                rcon_password="r" * 32,
                accept_eula=True,
                image="itzg/minecraft-server:java21",
                mc_type="AUTO_CURSEFORGE",
                modpack=ModpackSpec(
                    platform="curseforge",
                    project_id="925200",
                    slug="all-the-mods-10",
                ),
            )
        )
        assert not cf_secret_file.exists()
    finally:
        await provider.aclose()


async def test_create_server_auto_detects_named_volume_subpath(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOSTNAME", "voxelpod-ctrl-1")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1.47/containers/voxelpod-ctrl-1/json":
            return httpx.Response(
                200,
                json={
                    "Mounts": [
                        {
                            "Type": "volume",
                            "Name": "voxelpod_data",
                            "Destination": (tmp_path / "data").resolve().as_posix(),
                        }
                    ]
                },
            )
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            captured["json"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(201, json={"Id": "cid-vol-1"})
        return httpx.Response(404)

    data_dir = tmp_path / "data"
    (data_dir / "servers").mkdir(parents=True, exist_ok=True)
    provider = DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=data_dir,
        host_data_dir=None,
        transport=httpx.MockTransport(handler),
    )
    try:
        cid = await provider.create_server(
            ServerCreateSpec(
                server_id="srv-vol",
                host_port=25565,
                rcon_password="v" * 32,
                accept_eula=True,
            )
        )
        assert cid == "cid-vol-1"
    finally:
        await provider.aclose()

    payload = captured["json"]
    assert isinstance(payload, dict)
    host_cfg = payload["HostConfig"]
    assert "Binds" not in host_cfg
    assert host_cfg["Mounts"] == [
        {
            "Type": "volume",
            "Source": "voxelpod_data",
            "Target": "/data",
            "VolumeOptions": {"Subpath": "servers/srv-vol"},
        }
    ]


async def test_create_server_auto_detects_bind_mount(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    monkeypatch.setenv("HOSTNAME", "voxelpod-ctrl-2")
    captured: dict[str, object] = {}

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "GET" and request.url.path == "/v1.47/containers/voxelpod-ctrl-2/json":
            return httpx.Response(
                200,
                json={
                    "Mounts": [
                        {
                            "Type": "bind",
                            "Source": "/srv/voxelpod",
                            "Destination": (tmp_path / "data").resolve().as_posix(),
                        }
                    ]
                },
            )
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            captured["json"] = json.loads(request.content.decode("utf-8"))
            return httpx.Response(201, json={"Id": "cid-bind-1"})
        return httpx.Response(404)

    data_dir = tmp_path / "data"
    (data_dir / "servers").mkdir(parents=True, exist_ok=True)
    provider = DockerItzgProvider(
        proxy_url="http://socket-proxy:2375",
        data_dir=data_dir,
        host_data_dir=None,
        transport=httpx.MockTransport(handler),
    )
    try:
        cid = await provider.create_server(
            ServerCreateSpec(
                server_id="srv-bind",
                host_port=25566,
                rcon_password="b" * 32,
                accept_eula=True,
            )
        )
        assert cid == "cid-bind-1"
    finally:
        await provider.aclose()

    payload = captured["json"]
    assert isinstance(payload, dict)
    host_cfg = payload["HostConfig"]
    assert "Mounts" not in host_cfg
    assert host_cfg["Binds"] == ["/srv/voxelpod/servers/srv-bind:/data"]


def test_calculate_init_memory_mb_scales_and_clamps() -> None:
    assert calculate_init_memory_mb(256) == 256
    assert calculate_init_memory_mb(512) == 512
    assert calculate_init_memory_mb(1024) == 512
    assert calculate_init_memory_mb(2048) == 512
    assert calculate_init_memory_mb(4096) == 1024
    assert calculate_init_memory_mb(8192) == 2048
    assert calculate_init_memory_mb(12288) == 2048

    for key in ("INIT_MEMORY", "MAX_MEMORY"):
        with pytest.raises(ValueError):
            ServerCreateSpec(
                server_id="srv_01",
                host_port=25565,
                rcon_password="a" * 32,
                accept_eula=True,
                extra_env={key: "512M"},
            )


async def test_create_server_sets_init_and_max_memory_for_non_aikar_and_memory_for_aikar(
    tmp_path: Path,
) -> None:
    captured_envs: list[list[str]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            body = json.loads(request.content.decode("utf-8"))
            captured_envs.append(body["Env"])
            return httpx.Response(201, json={"Id": f"cid-{len(captured_envs)}"})
        return httpx.Response(404)

    provider = _make_provider(tmp_path, handler)
    try:
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-non-aikar",
                host_port=25565,
                rcon_password="a" * 32,
                accept_eula=True,
                memory_mb=4096,
                use_aikar_flags=False,
            )
        )
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-aikar",
                host_port=25566,
                rcon_password="b" * 32,
                accept_eula=True,
                memory_mb=4096,
                use_aikar_flags=True,
            )
        )
    finally:
        await provider.aclose()

    non_aikar_env = captured_envs[0]
    assert "INIT_MEMORY=1024M" in non_aikar_env
    assert "MAX_MEMORY=4096M" in non_aikar_env
    assert not any(item.startswith("MEMORY=") for item in non_aikar_env)
    assert "USE_AIKAR_FLAGS=true" not in non_aikar_env

    aikar_env = captured_envs[1]
    assert "MEMORY=4096M" in aikar_env
    assert "USE_AIKAR_FLAGS=true" in aikar_env
    assert not any(item.startswith("INIT_MEMORY=") for item in aikar_env)
    assert not any(item.startswith("MAX_MEMORY=") for item in aikar_env)


async def test_create_server_jvm_presets_swap_disabled_and_image_validation(
    tmp_path: Path,
) -> None:
    captured_payloads: list[dict[str, object]] = []

    def handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path == "/v1.47/containers/create":
            body = json.loads(request.content.decode("utf-8"))
            captured_payloads.append(body)
            return httpx.Response(201, json={"Id": f"cid-{len(captured_payloads)}"})
        if request.url.path == "/v1.47/containers/cid-oom/json":
            return httpx.Response(
                200,
                json={
                    "Config": {"Labels": {"voxelpod.managed": "true"}},
                    "State": {"Running": False, "OOMKilled": True, "ExitCode": 137},
                },
            )
        return httpx.Response(404)

    with pytest.raises(ValueError, match="Java 17"):
        ServerCreateSpec(
            server_id="srv-bad-meowice",
            host_port=25565,
            rcon_password="a" * 32,
            accept_eula=True,
            image="itzg/minecraft-server:java8",
            jvm_flags_preset="meowice",
        )

    with pytest.raises(ValueError, match="Java 21"):
        ServerCreateSpec(
            server_id="srv-bad-zgc",
            host_port=25566,
            rcon_password="a" * 32,
            accept_eula=True,
            image="itzg/minecraft-server:java17",
            jvm_flags_preset="meowice_zgc",
        )

    provider = _make_provider(tmp_path, handler)
    try:
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-meowice",
                host_port=25567,
                rcon_password="c" * 32,
                accept_eula=True,
                memory_mb=16384,
                image="itzg/minecraft-server:java21",
                jvm_flags_preset="meowice",
            )
        )
        await provider.create_server(
            ServerCreateSpec(
                server_id="srv-zgc",
                host_port=25568,
                rcon_password="d" * 32,
                accept_eula=True,
                memory_mb=16384,
                image="itzg/minecraft-server:latest",
                jvm_flags_preset="meowice_zgc",
            )
        )
        oom_status = await provider.get_status("cid-oom")
    finally:
        await provider.aclose()

    assert oom_status.state == "crashed"
    assert oom_status.oom_killed is True
    assert oom_status.exit_code == 137

    meowice_payload = captured_payloads[0]
    meowice_env = meowice_payload["Env"]
    assert isinstance(meowice_env, list)
    assert "MEMORY=16384M" in meowice_env
    assert "USE_MEOWICE_FLAGS=true" in meowice_env
    assert "USE_MEOWICE_GRAALVM_FLAGS=false" in meowice_env
    assert "USE_MEOWICE_ZGC_FLAGS=true" not in meowice_env
    host_cfg = meowice_payload["HostConfig"]
    assert isinstance(host_cfg, dict)
    expected_bytes = (16384 + 4096) * 1024 * 1024
    assert host_cfg["Memory"] == expected_bytes
    assert host_cfg["MemorySwap"] == expected_bytes

    zgc_payload = captured_payloads[1]
    zgc_env = zgc_payload["Env"]
    assert isinstance(zgc_env, list)
    assert "USE_MEOWICE_FLAGS=true" in zgc_env
    assert "USE_MEOWICE_ZGC_FLAGS=true" in zgc_env
    assert "USE_MEOWICE_GRAALVM_FLAGS=false" in zgc_env
