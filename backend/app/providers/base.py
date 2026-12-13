"""Provider interfaces and data models for container orchestration."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from typing import Literal, Protocol

from app.security.paths import validate_server_id

_IMAGE_WHITELIST_RE = re.compile(r"^itzg/minecraft-server:[A-Za-z0-9_.-]{1,64}$")

MANAGED_ENV_KEYS: frozenset[str] = frozenset(
    {
        "EULA",
        "TYPE",
        "VERSION",
        "MEMORY",
        "UID",
        "GID",
        "ENABLE_RCON",
        "RCON_PORT",
        "RCON_PASSWORD",
        "RCON_PASSWORD_FILE",
        "SERVER_PORT",
    }
)

RuntimeState = Literal[
    "not_created",
    "stopped",
    "starting",
    "running",
    "stopping",
    "crashed",
    "error",
]

ActiveOperation = Literal[
    "none",
    "creating",
    "recreating",
    "backing_up",
    "restoring",
    "deleting",
]

SUPPORTED_MC_TYPES: tuple[str, ...] = ("VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC")


class ProviderError(RuntimeError):
    """Raised when a container provider operation fails."""


class ContainerNotFoundError(ProviderError):
    """Raised when a referenced managed container does not exist."""


def validate_allowed_image(image: str) -> str:
    """Ensure only whitelisted itzg/minecraft-server images are used."""
    if not _IMAGE_WHITELIST_RE.fullmatch(image):
        raise ProviderError(
            f"Image '{image}' is not allowed; must match 'itzg/minecraft-server:<tag>'."
        )
    return image


@dataclass(frozen=True, slots=True)
class ServerCreateSpec:
    """Validated specification for creating a Minecraft server container."""

    server_id: str
    host_port: int
    rcon_password: str
    accept_eula: Literal[True]
    image: str = "itzg/minecraft-server:latest"
    mc_type: str = "VANILLA"
    mc_version: str = "LATEST"
    memory_mb: int = 1024
    extra_env: dict[str, str] = field(default_factory=dict)

    def __post_init__(self) -> None:
        validate_server_id(self.server_id)
        validate_allowed_image(self.image)
        if self.accept_eula is not True:
            raise ValueError("Minecraft EULA must be explicitly accepted (accept_eula=True).")
        if not (1024 <= self.host_port <= 65535):
            raise ValueError("host_port must be between 1024 and 65535.")
        if not (512 <= self.memory_mb <= 65536):
            raise ValueError("memory_mb must be between 512 and 65536.")
        if len(self.rcon_password) < 16:
            raise ValueError("rcon_password must be at least 16 characters long.")
        for key in self.extra_env:
            if key.upper() in MANAGED_ENV_KEYS:
                raise ValueError(f"Environment key '{key}' is managed by VoxelPod.")


@dataclass(frozen=True, slots=True)
class ContainerStatus:
    """Normalized runtime status of a managed container."""

    container_id: str
    state: RuntimeState
    health: str | None = None
    exit_code: int | None = None


@dataclass(frozen=True, slots=True)
class RconEndpoint:
    """Internal RCON connection target for a managed server."""

    host: str
    port: int = 25575


@dataclass(frozen=True, slots=True)
class ManagedContainer:
    """Summary of a Docker container labeled with voxelpod.managed=true."""

    container_id: str
    server_id: str
    name: str
    state: str
    status_text: str | None = None


@dataclass(frozen=True, slots=True)
class ContainerEvent:
    """Normalized Docker container lifecycle/health event for a managed server."""

    action: str
    container_id: str
    server_id: str
    health_status: str | None = None
    exit_code: int | None = None


class ServerProvider(Protocol):
    """Abstract interface for Minecraft server container orchestration."""

    async def ping(self) -> bool:
        """Return True if the underlying container runtime is reachable."""
        ...

    async def pull_image(self, image: str) -> None:
        """Ensure the whitelisted container image is available locally."""
        ...

    async def ensure_image(self, image: str) -> None:
        """Pull the whitelisted container image only if not already present locally."""
        ...

    async def create_server(self, spec: ServerCreateSpec) -> str:
        """Create a hardened server container and return its container ID."""
        ...

    async def start_server(self, container_id: str) -> None:
        """Start an existing managed container."""
        ...

    async def stop_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        """Gracefully stop a managed container."""
        ...

    async def restart_server(self, container_id: str, timeout_seconds: int = 30) -> None:
        """Gracefully restart a managed container."""
        ...

    async def remove_server(self, container_id: str, force: bool = False) -> None:
        """Remove a managed container."""
        ...

    async def get_status(self, container_id: str) -> ContainerStatus:
        """Inspect and return normalized runtime state for a managed container."""
        ...

    async def get_rcon_endpoint(self, container_id: str) -> RconEndpoint:
        """Resolve the internal RCON host and port for a managed container."""
        ...

    async def list_managed_containers(self) -> list[ManagedContainer]:
        """List all containers carrying voxelpod.managed=true."""
        ...

    async def list_used_docker_ports(self) -> set[int]:
        """Return all host TCP ports currently bound by any Docker container."""
        ...

    def stream_logs(
        self,
        container_id: str,
        *,
        tail: int = 200,
        follow: bool = True,
    ) -> AsyncIterator[str]:
        """Stream decoded log lines from a managed container."""
        ...

    def watch_events(self) -> AsyncIterator[ContainerEvent]:
        """Stream Docker container events for voxelpod.managed=true containers."""
        ...

    async def aclose(self) -> None:
        """Release any underlying client resources."""
        ...
