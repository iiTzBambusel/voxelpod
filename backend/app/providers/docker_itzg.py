"""Docker Engine provider for hardened itzg/minecraft-server sibling containers."""

from __future__ import annotations

import codecs
import json
import logging
import os
import re
import socket
import struct
from collections.abc import AsyncIterator
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, Literal

import httpx

from app.providers.base import (
    ContainerEvent,
    ContainerNotFoundError,
    ContainerStats,
    ContainerStatus,
    ManagedContainer,
    ProviderError,
    RconEndpoint,
    RuntimeState,
    ServerCreateSpec,
    calculate_container_headroom_mb,
    calculate_init_memory_mb,
    image_requires_cf_api_key,
    validate_allowed_image,
)
from app.security.paths import resolve_within_root, validate_host_data_dir, write_secret_file

RCON_SECRET_FILENAME = ".voxelpod-rcon-secret"  # noqa: S105 - filename, not a password
CF_API_KEY_SECRET_FILENAME = ".voxelpod-cf-api-key"  # noqa: S105 - filename, not a key
RCON_PORT = 25575
_MAX_DOCKER_LOG_FRAME_BYTES = 16 * 1024 * 1024
_SAFE_VOLUME_NAME_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_.-]{0,127}$")
_SAFE_CONTAINER_ID_RE = re.compile(r"^[A-Za-z0-9_.-]{1,128}$")
_SAFE_IMAGE_TAG_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")

logger = logging.getLogger("voxelpod.provider.docker")


def extract_image_tag(image: str | None) -> str | None:
    """Extract a validated Docker image tag from an image reference."""
    if not isinstance(image, str):
        return None
    cleaned = image.strip()
    if not cleaned:
        return None
    without_digest = cleaned.split("@", maxsplit=1)[0]
    last_colon = without_digest.rfind(":")
    last_slash = without_digest.rfind("/")
    if last_colon <= last_slash:
        return None
    tag = without_digest[last_colon + 1 :]
    if not _SAFE_IMAGE_TAG_RE.fullmatch(tag):
        return None
    return tag


def _is_docker_multiplex_header(header: bytes) -> bool:
    if len(header) < 8:
        return False
    if header[0] not in (0, 1, 2) or header[1:4] != b"\x00\x00\x00":
        return False
    (frame_size,) = struct.unpack(">I", header[4:8])
    return int(frame_size) <= _MAX_DOCKER_LOG_FRAME_BYTES


async def demux_docker_log_stream(chunks: AsyncIterator[bytes]) -> AsyncIterator[str]:
    """Decode Docker's 8-byte multiplexed stdout/stderr log stream into text lines.

    Falls back to raw UTF-8 line splitting when the container uses a TTY stream.
    """
    buffer = bytearray()
    decoder = codecs.getincrementaldecoder("utf-8")(errors="replace")
    line_buf = ""
    mode: Literal["unknown", "multiplex", "raw"] = "unknown"

    def _push_text(text: str) -> list[str]:
        nonlocal line_buf
        if not text:
            return []
        line_buf += text
        lines: list[str] = []
        while "\n" in line_buf:
            line, line_buf = line_buf.split("\n", 1)
            lines.append(line.rstrip("\r"))
        return lines

    async for chunk in chunks:
        if not chunk:
            continue
        buffer.extend(chunk)

        if mode == "unknown" and len(buffer) >= 8:
            mode = "multiplex" if _is_docker_multiplex_header(bytes(buffer[:8])) else "raw"

        if mode == "raw":
            text = decoder.decode(bytes(buffer), final=False)
            buffer.clear()
            for line in _push_text(text):
                yield line
            continue

        if mode == "multiplex":
            while len(buffer) >= 8:
                header = bytes(buffer[:8])
                if not _is_docker_multiplex_header(header):
                    # Unexpected non-header bytes; drain remainder as raw text.
                    mode = "raw"
                    text = decoder.decode(bytes(buffer), final=False)
                    buffer.clear()
                    for line in _push_text(text):
                        yield line
                    break
                (frame_size,) = struct.unpack(">I", header[4:8])
                if len(buffer) < 8 + frame_size:
                    break
                payload = bytes(buffer[8 : 8 + frame_size])
                del buffer[: 8 + frame_size]
                text = decoder.decode(payload, final=False)
                for line in _push_text(text):
                    yield line

    if buffer:
        text = decoder.decode(bytes(buffer), final=True)
        buffer.clear()
    else:
        text = decoder.decode(b"", final=True)
    for line in _push_text(text):
        yield line
    if line_buf:
        yield line_buf.rstrip("\r")


def parse_docker_event(raw_line: str) -> ContainerEvent | None:
    """Parse a single NDJSON line from Docker /events into a ContainerEvent."""
    cleaned = raw_line.strip()
    if not cleaned:
        return None
    try:
        data = json.loads(cleaned)
    except json.JSONDecodeError:
        return None
    if not isinstance(data, dict):
        return None

    action = data.get("Action") or data.get("status")
    actor = data.get("Actor") or {}
    if not isinstance(action, str) or not isinstance(actor, dict):
        return None

    container_id = actor.get("ID")
    attributes = actor.get("Attributes") or {}
    if not isinstance(container_id, str) or not container_id or not isinstance(attributes, dict):
        return None

    server_id = attributes.get("voxelpod.server_id")
    if not isinstance(server_id, str) or not server_id:
        return None

    health_status: str | None = None
    if action.startswith("health_status:"):
        health_status = action.split(":", maxsplit=1)[1].strip() or None

    exit_code: int | None = None
    raw_exit = attributes.get("exitCode")
    if isinstance(raw_exit, str) and raw_exit.lstrip("-").isdigit():
        exit_code = int(raw_exit)
    elif isinstance(raw_exit, int):
        exit_code = raw_exit

    return ContainerEvent(
        action=action,
        container_id=container_id,
        server_id=server_id,
        health_status=health_status,
        exit_code=exit_code,
    )


def parse_docker_stats(
    payload: dict[str, Any],
    *,
    recorded_at: datetime | None = None,
) -> ContainerStats:
    """Compute normalized CPU and memory stats from a Docker /stats?stream=false payload."""
    cpu_stats = payload.get("cpu_stats") or {}
    precpu_stats = payload.get("precpu_stats") or {}
    cpu_usage = cpu_stats.get("cpu_usage") or {}
    precpu_usage = precpu_stats.get("cpu_usage") or {}

    total_usage = int(cpu_usage.get("total_usage") or 0)
    pre_total_usage = int(precpu_usage.get("total_usage") or 0)
    system_usage = int(cpu_stats.get("system_cpu_usage") or 0)
    pre_system_usage = int(precpu_stats.get("system_cpu_usage") or 0)

    percpu = cpu_usage.get("percpu_usage")
    online_cpus_raw = cpu_stats.get("online_cpus")
    if isinstance(online_cpus_raw, int) and online_cpus_raw > 0:
        online_cpus = online_cpus_raw
    elif isinstance(percpu, list) and len(percpu) > 0:
        online_cpus = len(percpu)
    else:
        online_cpus = 1

    cpu_delta = total_usage - pre_total_usage
    system_delta = system_usage - pre_system_usage
    if system_delta > 0 and cpu_delta > 0:
        cpu_percent = round(max(0.0, min(100.0, (cpu_delta / system_delta) * 100.0)), 1)
    else:
        cpu_percent = 0.0

    mem_stats = payload.get("memory_stats") or {}
    raw_usage = int(mem_stats.get("usage") or 0)
    nested_stats = mem_stats.get("stats") or {}
    if isinstance(nested_stats, dict):
        if "inactive_file" in nested_stats:
            cache_bytes = int(nested_stats.get("inactive_file") or 0)
        else:
            cache_bytes = int(nested_stats.get("cache") or 0)
    else:
        cache_bytes = 0
    memory_usage_bytes = max(0, raw_usage - cache_bytes)
    memory_limit_bytes = max(0, int(mem_stats.get("limit") or 0))
    memory_percent = (
        round((memory_usage_bytes / memory_limit_bytes) * 100.0, 1)
        if memory_limit_bytes > 0
        else 0.0
    )

    return ContainerStats(
        cpu_percent=cpu_percent,
        memory_usage_bytes=memory_usage_bytes,
        memory_limit_bytes=memory_limit_bytes,
        memory_percent=memory_percent,
        online_cpus=online_cpus,
        recorded_at=recorded_at or datetime.now(UTC),
    )


class DockerItzgProvider:
    """Async Docker Engine API client speaking to wollomatic/socket-proxy."""

    def __init__(
        self,
        *,
        proxy_url: str,
        data_dir: Path,
        host_data_dir: str | None = None,
        data_volume: str | None = None,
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
        self._host_data_dir: str | None = (
            validate_host_data_dir(host_data_dir).as_posix() if host_data_dir else None
        )
        self._data_volume: str | None = (
            self._validate_volume_name(data_volume) if data_volume else None
        )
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
        self._self_image_tag: str | None = None
        self._self_image_tag_checked: bool = False

    @staticmethod
    def _validate_volume_name(volume_name: str) -> str:
        cleaned = volume_name.strip()
        if not _SAFE_VOLUME_NAME_RE.fullmatch(cleaned):
            raise ProviderError(f"Invalid Docker volume name: {volume_name!r}")
        return cleaned

    async def resolve_data_mount(self) -> None:
        """Auto-detect the host bind path or Docker volume backing data_dir."""
        if self._host_data_dir is not None or self._data_volume is not None:
            return

        self_id = os.environ.get("HOSTNAME", "").strip() or socket.gethostname().strip()
        if not _SAFE_CONTAINER_ID_RE.fullmatch(self_id):
            raise ProviderError(
                "Could not determine container ID for mount auto-detection. "
                "Set VOXELPOD_HOST_DATA_DIR explicitly."
            )

        try:
            response = await self._client.get(f"{self._api_prefix}/containers/{self_id}/json")
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"HTTP error while auto-detecting Docker mount for '{self._data_dir}': {exc}"
            ) from exc

        if response.status_code != 200:
            raise ProviderError(
                f"Could not inspect container '{self_id}' for mount auto-detection "
                f"(HTTP {response.status_code}). Set VOXELPOD_HOST_DATA_DIR explicitly."
            )

        try:
            payload = response.json()
        except ValueError as exc:
            raise ProviderError("Invalid JSON received while auto-detecting Docker mount.") from exc

        if isinstance(payload, dict):
            config_obj = payload.get("Config")
            if isinstance(config_obj, dict):
                self._self_image_tag = extract_image_tag(config_obj.get("Image"))
                self._self_image_tag_checked = True

        target_dest = self._data_dir.as_posix()
        mounts = payload.get("Mounts") if isinstance(payload, dict) else None
        if isinstance(mounts, list):
            for mount in mounts:
                if not isinstance(mount, dict):
                    continue
                if mount.get("Destination") != target_dest:
                    continue
                mount_type = mount.get("Type")
                if mount_type == "volume" and mount.get("Name"):
                    self._data_volume = self._validate_volume_name(str(mount["Name"]))
                    logger.info(
                        "Auto-detected Docker volume '%s' for %s (using VolumeOptions.Subpath).",
                        self._data_volume,
                        target_dest,
                    )
                    return
                if mount_type == "bind" and mount.get("Source"):
                    self._host_data_dir = validate_host_data_dir(str(mount["Source"])).as_posix()
                    logger.info(
                        "Auto-detected host bind path '%s' for %s.",
                        self._host_data_dir,
                        target_dest,
                    )
                    return

        raise ProviderError(
            f"Could not auto-detect Docker mount for '{target_dest}'. "
            "Set VOXELPOD_HOST_DATA_DIR explicitly."
        )

    async def detect_self_image_tag(self) -> str | None:
        """Best-effort detection of the running VoxelPod container's image tag."""
        if self._self_image_tag_checked:
            return self._self_image_tag

        self._self_image_tag_checked = True
        self_id = os.environ.get("HOSTNAME", "").strip() or socket.gethostname().strip()
        if not _SAFE_CONTAINER_ID_RE.fullmatch(self_id):
            return None

        try:
            response = await self._client.get(f"{self._api_prefix}/containers/{self_id}/json")
        except httpx.HTTPError:
            return None

        if response.status_code != 200:
            return None

        try:
            payload = response.json()
        except ValueError:
            return None

        if isinstance(payload, dict):
            config_obj = payload.get("Config")
            if isinstance(config_obj, dict):
                self._self_image_tag = extract_image_tag(config_obj.get("Image"))
        return self._self_image_tag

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

    async def ensure_image(self, image: str) -> None:
        """Pull the whitelisted image only when it is not already present locally."""
        validated = validate_allowed_image(image)
        try:
            response = await self._client.get(
                f"{self._api_prefix}/images/json",
                params={"filters": json.dumps({"reference": [validated]})},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while checking image '{validated}': {exc}") from exc

        if response.status_code == 200:
            items = response.json()
            if isinstance(items, list) and len(items) > 0:
                return
        elif response.status_code >= 400:
            raise ProviderError(
                f"Failed to list images for '{validated}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

        await self.pull_image(validated)

    async def create_server(self, spec: ServerCreateSpec) -> str:
        """Prepare server directory, secret file, and create hardened container."""
        servers_root = resolve_within_root(self._data_dir, "servers")
        server_dir = resolve_within_root(servers_root, spec.server_id)
        server_dir.mkdir(parents=True, exist_ok=True)
        write_secret_file(server_dir, RCON_SECRET_FILENAME, spec.rcon_password)

        cf_secret_path = resolve_within_root(
            server_dir,
            CF_API_KEY_SECRET_FILENAME,
            allow_symlinks=False,
        )
        needs_cf_key_file = (
            spec.modpack is not None
            and spec.modpack.platform == "curseforge"
            and image_requires_cf_api_key(spec.image)
        )
        if needs_cf_key_file:
            if not spec.cf_api_key:
                raise ProviderError(
                    "CurseForge API key is required for Java 8 AUTO_CURSEFORGE containers."
                )
            write_secret_file(server_dir, CF_API_KEY_SECRET_FILENAME, spec.cf_api_key)
        elif cf_secret_path.exists():
            cf_secret_path.unlink(missing_ok=True)

        if self._host_data_dir is None and self._data_volume is None:
            await self.resolve_data_mount()

        container_name = f"voxelpod-mc-{spec.server_id}"

        env_map: dict[str, str] = {
            **spec.extra_env,
            "EULA": "TRUE",
            "UID": str(self._uid),
            "GID": str(self._gid),
            "ENABLE_RCON": "true",
            "RCON_PORT": str(RCON_PORT),
            "RCON_PASSWORD_FILE": f"/data/{RCON_SECRET_FILENAME}",
            "OVERRIDE_SERVER_PROPERTIES": "false",
        }
        preset = spec.effective_jvm_flags_preset
        if preset == "aikar":
            env_map["MEMORY"] = f"{spec.memory_mb}M"
            env_map["USE_AIKAR_FLAGS"] = "true"
        elif preset == "meowice":
            env_map["MEMORY"] = f"{spec.memory_mb}M"
            env_map["USE_MEOWICE_FLAGS"] = "true"
            env_map["USE_MEOWICE_GRAALVM_FLAGS"] = "false"
        elif preset == "meowice_zgc":
            env_map["MEMORY"] = f"{spec.memory_mb}M"
            env_map["USE_MEOWICE_FLAGS"] = "true"
            env_map["USE_MEOWICE_ZGC_FLAGS"] = "true"
            env_map["USE_MEOWICE_GRAALVM_FLAGS"] = "false"
        else:
            env_map["INIT_MEMORY"] = f"{calculate_init_memory_mb(spec.memory_mb)}M"
            env_map["MAX_MEMORY"] = f"{spec.memory_mb}M"
        if spec.modpack is None:
            env_map["TYPE"] = spec.mc_type
            env_map["VERSION"] = spec.mc_version
        elif spec.modpack.platform == "modrinth":
            env_map["TYPE"] = "MODRINTH"
            env_map["MODRINTH_MODPACK"] = spec.modpack.project_id
            if spec.modpack.version_id:
                env_map["MODRINTH_VERSION"] = spec.modpack.version_id
            elif spec.mc_version:
                env_map["VERSION"] = spec.mc_version
        elif spec.modpack.platform == "curseforge":
            env_map["TYPE"] = "AUTO_CURSEFORGE"
            if not spec.modpack.slug:
                raise ProviderError("CurseForge modpack requires a valid slug.")
            env_map["CF_SLUG"] = spec.modpack.slug
            if spec.modpack.version_id:
                env_map["CF_FILE_ID"] = spec.modpack.version_id
            if needs_cf_key_file:
                env_map["CF_API_KEY_FILE"] = f"/data/{CF_API_KEY_SECRET_FILENAME}"
        elif spec.modpack.platform == "ftb":
            env_map["TYPE"] = "FTBA"
            env_map["FTB_MODPACK_ID"] = spec.modpack.project_id
            if spec.modpack.version_id:
                env_map["FTB_MODPACK_VERSION_ID"] = spec.modpack.version_id
        env_list = [f"{key}={value}" for key, value in env_map.items()]

        container_memory_bytes = (
            (spec.memory_mb + calculate_container_headroom_mb(spec.memory_mb)) * 1024 * 1024
        )
        host_config: dict[str, Any] = {
            "Privileged": False,
            "SecurityOpt": ["no-new-privileges:true"],
            "CapDrop": ["ALL"],
            "Memory": container_memory_bytes,
            "MemorySwap": container_memory_bytes,
            "PortBindings": {
                "25565/tcp": [
                    {
                        "HostIp": self._mc_bind_address,
                        "HostPort": str(spec.host_port),
                    }
                ]
            },
            "NetworkMode": self._mc_network,
            "LogConfig": {
                "Type": "json-file",
                "Config": {
                    "max-size": "10m",
                    "max-file": "3",
                },
            },
        }
        if self._data_volume is not None:
            host_config["Mounts"] = [
                {
                    "Type": "volume",
                    "Source": self._data_volume,
                    "Target": "/data",
                    "VolumeOptions": {"Subpath": f"servers/{spec.server_id}"},
                }
            ]
        else:
            host_config["Binds"] = [f"{self._host_data_dir}/servers/{spec.server_id}:/data"]

        payload: dict[str, Any] = {
            "Image": spec.image,
            "User": f"{self._uid}:{self._gid}",
            "Env": env_list,
            "Labels": {
                "voxelpod.managed": "true",
                "voxelpod.server_id": spec.server_id,
            },
            "ExposedPorts": {"25565/tcp": {}},
            "HostConfig": host_config,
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
            raise ContainerNotFoundError(f"Container '{container_id}' not found.")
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

    async def restart_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        """Gracefully restart a managed container."""
        await self.inspect_managed(container_id)
        try:
            response = await self._client.post(
                f"{self._api_prefix}/containers/{container_id}/restart",
                params={"t": timeout_seconds},
                timeout=httpx.Timeout(float(timeout_seconds) + 15.0, connect=5.0),
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while restarting '{container_id}': {exc}") from exc

        if response.status_code != 204:
            raise ProviderError(
                f"Failed to restart container '{container_id}' "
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

        raw_finished = state_obj.get("FinishedAt")
        finished_at = (
            raw_finished.strip()
            if isinstance(raw_finished, str)
            and raw_finished.strip()
            and not raw_finished.strip().startswith("0001-01-01")
            else None
        )

        return ContainerStatus(
            container_id=container_id,
            state=runtime_state,
            health=health_str,
            exit_code=exit_code,
            oom_killed=oom_killed,
            finished_at=finished_at,
        )

    async def get_stats(self, container_id: str) -> ContainerStats:
        """Fetch live CPU and memory usage stats for a managed container."""
        await self.inspect_managed(container_id)
        try:
            response = await self._client.get(
                f"{self._api_prefix}/containers/{container_id}/stats",
                params={"stream": "false"},
                timeout=httpx.Timeout(10.0, connect=5.0),
            )
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"HTTP error while fetching stats for '{container_id}': {exc}"
            ) from exc

        if response.status_code == 404:
            raise ContainerNotFoundError(f"Container '{container_id}' not found.")
        if response.status_code >= 400:
            raise ProviderError(
                f"Failed to fetch stats for '{container_id}' "
                f"(HTTP {response.status_code}): {response.text}"
            )

        data = response.json()
        if not isinstance(data, dict):
            raise ProviderError("Unexpected container stats payload.")
        return parse_docker_stats(data)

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

    async def list_managed_containers(self) -> list[ManagedContainer]:
        """List all containers labeled voxelpod.managed=true."""
        try:
            response = await self._client.get(
                f"{self._api_prefix}/containers/json",
                params={
                    "all": "true",
                    "filters": json.dumps({"label": ["voxelpod.managed=true"]}),
                },
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while listing managed containers: {exc}") from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"Failed to list managed containers (HTTP {response.status_code}): {response.text}"
            )

        payload = response.json()
        if not isinstance(payload, list):
            raise ProviderError("Unexpected container list payload.")

        results: list[ManagedContainer] = []
        for item in payload:
            if not isinstance(item, dict):
                continue
            cid = item.get("Id")
            labels = item.get("Labels") or {}
            server_id = labels.get("voxelpod.server_id") if isinstance(labels, dict) else None
            if not isinstance(cid, str) or not isinstance(server_id, str) or not server_id:
                continue
            names = item.get("Names") or []
            raw_name = names[0] if isinstance(names, list) and names else cid[:12]
            results.append(
                ManagedContainer(
                    container_id=cid,
                    server_id=server_id,
                    name=str(raw_name).lstrip("/"),
                    state=str(item.get("State", "unknown")),
                    status_text=str(item.get("Status")) if item.get("Status") else None,
                )
            )
        return results

    async def list_used_docker_ports(self) -> set[int]:
        """Return all host TCP ports currently bound by any Docker container."""
        try:
            response = await self._client.get(
                f"{self._api_prefix}/containers/json",
                params={"all": "true"},
            )
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while inspecting Docker ports: {exc}") from exc

        if response.status_code >= 400:
            raise ProviderError(
                f"Failed to list Docker ports (HTTP {response.status_code}): {response.text}"
            )

        payload = response.json()
        if not isinstance(payload, list):
            return set()

        ports: set[int] = set()
        for container in payload:
            if not isinstance(container, dict):
                continue
            for port_entry in container.get("Ports") or []:
                if not isinstance(port_entry, dict):
                    continue
                public_port = port_entry.get("PublicPort")
                if isinstance(public_port, int) and 1 <= public_port <= 65535:
                    ports.add(public_port)
        return ports

    async def stream_logs(
        self,
        container_id: str,
        *,
        tail: int = 200,
        follow: bool = True,
    ) -> AsyncIterator[str]:
        """Stream decoded log lines from a managed container."""
        await self.inspect_managed(container_id)
        timeout = httpx.Timeout(None if follow else 30.0, connect=5.0)
        try:
            async with self._client.stream(
                "GET",
                f"{self._api_prefix}/containers/{container_id}/logs",
                params={
                    "stdout": "true",
                    "stderr": "true",
                    "follow": "true" if follow else "false",
                    "tail": str(max(0, tail)),
                },
                timeout=timeout,
            ) as response:
                if response.status_code == 404:
                    raise ContainerNotFoundError(f"Container '{container_id}' not found.")
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise ProviderError(
                        f"Failed to stream logs for '{container_id}' "
                        f"(HTTP {response.status_code}): {body}"
                    )
                async for line in demux_docker_log_stream(response.aiter_bytes()):
                    yield line
        except httpx.HTTPError as exc:
            raise ProviderError(
                f"HTTP error while streaming logs for '{container_id}': {exc}"
            ) from exc

    async def watch_events(self) -> AsyncIterator[ContainerEvent]:
        """Stream Docker container events for voxelpod.managed=true containers."""
        timeout = httpx.Timeout(None, connect=5.0)
        filters = json.dumps({"type": ["container"], "label": ["voxelpod.managed=true"]})
        try:
            async with self._client.stream(
                "GET",
                f"{self._api_prefix}/events",
                params={"filters": filters},
                timeout=timeout,
            ) as response:
                if response.status_code >= 400:
                    body = (await response.aread()).decode("utf-8", errors="replace")
                    raise ProviderError(
                        f"Failed to watch Docker events (HTTP {response.status_code}): {body}"
                    )
                async for raw_line in response.aiter_lines():
                    event = parse_docker_event(raw_line)
                    if event is not None:
                        yield event
        except httpx.HTTPError as exc:
            raise ProviderError(f"HTTP error while watching Docker events: {exc}") from exc
