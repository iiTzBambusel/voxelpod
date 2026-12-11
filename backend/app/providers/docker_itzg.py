"""Docker Engine provider for hardened itzg/minecraft-server sibling containers."""

from __future__ import annotations

import json
from pathlib import Path
from typing import Any, Literal

import httpx

from app.providers.base import (
    ContainerStatus,
    ProviderError,
    RconEndpoint,
    RuntimeState,
    ServerCreateSpec,
    validate_allowed_image,
)
from app.security.paths import resolve_within_root, validate_host_data_dir, write_secret_file

RCON_SECRET_FILENAME = ".voxelpod-rcon-secret"  # noqa: S105 - filename, not a password
RCON_PORT = 25575
JVM_HEADROOM_MB = 512


class DockerItzgProvider:
    """Async Docker Engine API client speaking to wollomatic/socket-proxy."""

    def __init__(
        self,
        *,
        proxy_url: str,
        data_dir: Path,
        host_data_dir: str,
        uid: int = 1000,
        gid: int = 1000,
        mc_network: str = "voxelpod-mc",
        mc_bind_address: str = "0.0.0.0",  # noqa: S104
        rcon_address_mode: Literal["dns", "bridge_ip"] = "dns",
        api_version: str = "v1.47",
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        self._proxy_url = proxy_url.rstrip("/")
        self._data_dir = data_dir.resolve()
        self._host_data_dir = validate_host_data_dir(host_data_dir).as_posix()
        self._uid = uid
        self._gid = gid
        self._mc_network = mc_network
        self._mc_bind_address = mc_bind_address
        self._rcon_address_mode = rcon_address_mode
        self._api_prefix = f"/{api_version.lstrip('/')}"
        self._client = httpx.AsyncClient(
            base_url=self._proxy_url,
            timeout=httpx.Timeout(30.0, connect=5.0),
            transport=transport,
        )

    async def aclose(self) -> None:
        """Close the underlying httpx client."""
        await self._client.aclose()

    async def ping(self) -> bool:
        """Check whether the Docker socket proxy responds to /_ping."""
        try:
            response = await self._client.get("/_ping")
        except httpx.HTTPError:
            return False
        return response.status_code == 200 and response.text.strip() == "OK"

    async def pull_image(self, image: str) -> None:
        """Pull a whitelisted itzg/minecraft-server image through the socket proxy."""
        validated = validate_allowed_image(image)
        repo, tag = validated.split(":", maxsplit=1)

        try:
            async with self._client.stream(
                "POST",
                f"{self._api_prefix}/images/create",
                params={"fromImage": repo, "tag": tag},
                timeout=httpx.Timeout(300.0, connect=5.0),
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise ProviderError(
                        f"Failed to pull image '{validated}' (HTTP {response.status_code}): {body}"
                    )
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        event = json.loads(line)
                    except json.JSONDecodeError:
                        continue
                    if isinstance(event, dict) and "error" in event:
                        raise ProviderError(f"Image pull error: {event['error']}")
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while pulling image '{validated}': {exc}") from exc

    async def create_server(self, spec: ServerCreateSpec) -> str:
        """Prepare server directory, secret file, and create hardened container."""
        servers_root = resolve_within_root(self._data_dir, "servers")
        server_dir = resolve_within_root(servers_root, spec.server_id)
        server_dir.mkdir(parents=True, exist_ok=True)
        write_secret_file(server_dir, RCON_SECRET_FILENAME, spec.rcon_password)

        host_server_dir = f"{self._host_data_dir}/servers/{spec.server_id}"
        container_name = f"voxelpod-mc-{spec.server_id}"

        env_map: dict[str, str] = {
            **spec.extra_env,
            "EULA": "TRUE",
            "TYPE": spec.mc_type,
            "VERSION": spec.mc_version,
            "MEMORY": f"{spec.memory_mb}M",
            "UID": str(self._uid),
            "GID": str(self._gid),
            "ENABLE_RCON": "true",
            "RCON_PORT": str(RCON_PORT),
            "RCON_PASSWORD_FILE": f"/data/{RCON_SECRET_FILENAME}",
        }
        env_list = [f"{key}={value}" for key, value in env_map.items()]

        payload: dict[str, Any] = {
            "Image": spec.image,
            "User": f"{self._uid}:{self._gid}",
            "Env": env_list,
            "Labels": {
                "voxelpod.managed": "true",
                "voxelpod.server_id": spec.server_id,
            },
            "ExposedPorts": {"25565/tcp": {}},
            "HostConfig": {
                "Binds": [f"{host_server_dir}:/data"],
                "Privileged": False,
                "SecurityOpt": ["no-new-privileges:true"],
                "CapDrop": ["ALL"],
                "Memory": (spec.memory_mb + JVM_HEADROOM_MB) * 1024 * 1024,
                "PortBindings": {
                    "25565/tcp": [
                        {
                            "HostIp": self._mc_bind_address,
                            "HostPort": str(spec.host_port),
                        }
                    ]
                },
                "NetworkMode": self._mc_network,
            },
        }

        try:
            response = await self._client.post(
                f"{self._api_prefix}/containers/create",
                params={"name": container_name},
                json=payload,
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while creating container: {exc}") from exc

        if response.status_code not in (200, 201):
            raise ProviderError(
                f"Failed to create container '{container_name}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

        data = response.json()
        container_id = data.get("Id")
        if not isinstance(container_id, str) or not container_id:
            raise ProviderError("Docker create response did not include a container Id.")
        return container_id

    async def inspect_managed(self, container_id: str) -> dict[str, Any]:
        """Inspect container and verify it carries voxelpod.managed=true."""
        try:
            response = await self._client.get(f"{self._api_prefix}/containers/{container_id}/json")
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"HTTP error while inspecting container '{container_id}': {exc}"
            ) from exc

        if response.status_code == 404:
            raise ProviderError(f"Container '{container_id}' not found.")
        if response.status_code >= 400:
            raise ProviderError(
                f"Failed to inspect container '{container_id}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

        data = response.json()
        if not isinstance(data, dict):
            raise ProviderError("Unexpected container inspect payload.")

        labels = (data.get("Config") or {}).get("Labels") or {}
        if labels.get("voxelpod.managed") != "true":
            raise ProviderError(f"Refusing operation on unmanaged container '{container_id}'.")
        return data

    async def start_server(self, container_id: str) -> None:
        """Start a managed container."""
        await self.inspect_managed(container_id)
        try:
            response = await self._client.post(
                f"{self._api_prefix}/containers/{container_id}/start"
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while starting '{container_id}': {exc}") from exc

        if response.status_code not in (204, 304):
            raise ProviderError(
                f"Failed to start container '{container_id}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

    async def stop_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        """Gracefully stop a managed container."""
        await self.inspect_managed(container_id)
        try:
            response = await self._client.post(
                f"{self._api_prefix}/containers/{container_id}/stop",
                params={"t": timeout_seconds},
                timeout=httpx.Timeout(float(timeout_seconds) + 15.0, connect=5.0),
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while stopping '{container_id}': {exc}") from exc

        if response.status_code not in (204, 304):
            raise ProviderError(
                f"Failed to stop container '{container_id}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

    async def remove_server(self, container_id: str, force: bool = False) -> None:
        """Remove a managed container."""
        await self.inspect_managed(container_id)
        try:
            response = await self._client.delete(
                f"{self._api_prefix}/containers/{container_id}",
                params={"force": "true" if force else "false"},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while removing '{container_id}': {exc}") from exc

        if response.status_code != 204:
            raise ProviderError(
                f"Failed to remove container '{container_id}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

    async def get_status(self, container_id: str) -> ContainerStatus:
        """Return normalized runtime state and health status for a managed container."""
        data = await self.inspect_managed(container_id)
        state_obj = data.get("State") or {}
        running = bool(state_obj.get("Running", False))
        restarting = bool(state_obj.get("Restarting", False))
        oom_killed = bool(state_obj.get("OOMKilled", False))
        exit_code_raw = state_obj.get("ExitCode")
        exit_code = int(exit_code_raw) if isinstance(exit_code_raw, int) else None

        health_obj = state_obj.get("Health") or {}
        health = health_obj.get("Status")
        health_str = str(health) if isinstance(health, str) else None

        runtime_state: RuntimeState
        if running:
            runtime_state = "running" if health_str in (None, "healthy") else "starting"
        elif restarting:
            runtime_state = "starting"
        elif oom_killed or (exit_code is not None and exit_code != 0):
            runtime_state = "crashed"
        else:
            runtime_state = "stopped"

        return ContainerStatus(
            container_id=container_id,
            state=runtime_state,
            health=health_str,
            exit_code=exit_code,
        )

    async def get_rcon_endpoint(self, container_id: str) -> RconEndpoint:
        """Resolve the internal RCON host and port according to VOXELPOD_RCON_ADDRESS_MODE."""
        data = await self.inspect_managed(container_id)

        if self._rcon_address_mode == "dns":
            name = str(data.get("Name", "")).lstrip("/")
            if not name:
                raise ProviderError(f"Container '{container_id}' has no DNS name.")
            return RconEndpoint(host=name, port=RCON_PORT)

        networks = (data.get("NetworkSettings") or {}).get("Networks") or {}
        mc_net = networks.get(self._mc_network) or {}
        ip_address = mc_net.get("IPAddress")
        if not isinstance(ip_address, str) or not ip_address:
            raise ProviderError(
                f"Container '{container_id}' has no IP address in network '{self._mc_network}'."
            )
        return RconEndpoint(host=ip_address, port=RCON_PORT)
