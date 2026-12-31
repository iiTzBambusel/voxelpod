"""Provider interfaces and data models for container orchestration."""

from __future__ import annotations

import re
from collections.abc import AsyncIterator
from dataclasses import dataclass, field
from datetime import datetime
from typing import Literal, Protocol

from app.security.paths import validate_server_id

_IMAGE_WHITELIST_RE = re.compile(r"^itzg/minecraft-server:[A-Za-z0-9_.-]{1,64}$")
_IMAGE_JAVA_TAG_RE = re.compile(r"^java(\d+)(?:$|-)")
MIN_JVM_HEADROOM_MB = 512
MAX_JVM_HEADROOM_MB = 4096
MIN_INIT_MEMORY_MB = 512
MAX_INIT_MEMORY_MB = 2048

JvmFlagsPreset = Literal["none", "aikar", "meowice", "meowice_zgc"]
JVM_FLAGS_PRESETS: tuple[str, ...] = ("none", "aikar", "meowice", "meowice_zgc")


def calculate_container_headroom_mb(memory_mb: int) -> int:
    """Return scaled container memory headroom (25% of heap, clamped to 512..4096 MB)."""
    return min(MAX_JVM_HEADROOM_MB, max(MIN_JVM_HEADROOM_MB, memory_mb // 4))


def calculate_init_memory_mb(memory_mb: int) -> int:
    """Return scaled initial JVM heap (-Xms) for non-Aikar servers (25%, 512..2048 MB)."""
    scaled = min(MAX_INIT_MEMORY_MB, max(MIN_INIT_MEMORY_MB, memory_mb // 4))
    return min(memory_mb, scaled)


MANAGED_ENV_KEYS: frozenset[str] = frozenset(
    {
        "EULA",
        "TYPE",
        "VERSION",
        "MEMORY",
        "INIT_MEMORY",
        "MAX_MEMORY",
        "UID",
        "GID",
        "ENABLE_RCON",
        "RCON_PORT",
        "RCON_PASSWORD",
        "RCON_PASSWORD_FILE",
        "SERVER_PORT",
        "MODPACK_PLATFORM",
        "MOD_PLATFORM",
        "MODRINTH_MODPACK",
        "MODRINTH_VERSION",
        "MODRINTH_MODPACK_VERSION_TYPE",
        "CF_SLUG",
        "CF_FILE_ID",
        "CF_PAGE_URL",
        "CF_API_KEY",
        "CF_API_KEY_FILE",
        "FTB_MODPACK_ID",
        "FTB_MODPACK_VERSION_ID",
        "USE_AIKAR_FLAGS",
        "USE_MEOWICE_FLAGS",
        "USE_MEOWICE_ZGC_FLAGS",
        "USE_MEOWICE_GRAALVM_FLAGS",
        "USE_SIMD_FLAGS",
        "USE_FLARE_FLAGS",
        "JVM_OPTS",
        "JVM_XX_OPTS",
        "OVERRIDE_SERVER_PROPERTIES",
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
    "managing_mods",
    "managing_datapacks",
]

ModpackPlatform = Literal["modrinth", "curseforge", "ftb"]

SUPPORTED_MC_TYPES: tuple[str, ...] = ("VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC")
MODPACK_MC_TYPES: tuple[str, ...] = ("MODRINTH", "AUTO_CURSEFORGE", "FTBA")
ALL_MC_TYPES: tuple[str, ...] = (*SUPPORTED_MC_TYPES, *MODPACK_MC_TYPES)

_MODRINTH_ID_RE = re.compile(r"^[A-Za-z0-9_-]{3,64}$")
_MODRINTH_VERSION_RE = re.compile(r"^[A-Za-z0-9._-]{1,64}$")
_NUMERIC_ID_RE = re.compile(r"^[1-9][0-9]{0,11}$")
_CF_SLUG_RE = re.compile(r"^[a-z0-9][a-z0-9_-]{0,127}$")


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


def image_requires_cf_api_key(image: str) -> bool:
    """Return True if the itzg image lacks an embedded CurseForge API key (Java 8 tags)."""
    validated = validate_allowed_image(image)
    _, tag = validated.split(":", maxsplit=1)
    return tag.lower().startswith("java8")


def image_java_major(image: str) -> int | None:
    """Infer Java major version from a whitelisted itzg/minecraft-server image tag."""
    validated = validate_allowed_image(image)
    _, tag = validated.split(":", maxsplit=1)
    lowered = tag.lower()
    if lowered == "latest":
        return 25
    match = _IMAGE_JAVA_TAG_RE.match(lowered)
    if match:
        return int(match.group(1))
    return None


def validate_jvm_preset_for_image(preset: JvmFlagsPreset, image: str) -> None:
    """Ensure the selected JVM preset is compatible with the target Java runtime image."""
    major = image_java_major(image)
    if major is None:
        return
    if preset == "meowice" and major < 17:
        raise ValueError("MeowIce Flags require Java 17 or newer (not compatible with Java 8).")
    if preset == "meowice_zgc" and major < 21:
        raise ValueError(
            "Generational ZGC (MeowIce) requires Java 21 or newer (not compatible with Java 8/17)."
        )


@dataclass(frozen=True, slots=True)
class ModpackSpec:
    """Validated modpack coordinates for Modrinth, CurseForge, or FTB."""

    platform: ModpackPlatform
    project_id: str
    slug: str | None = None
    version_id: str | None = None

    def __post_init__(self) -> None:
        if self.platform == "modrinth":
            if not _MODRINTH_ID_RE.fullmatch(self.project_id):
                raise ValueError("Invalid Modrinth project_id.")
            if self.version_id is not None and not _MODRINTH_VERSION_RE.fullmatch(self.version_id):
                raise ValueError("Invalid Modrinth version_id.")
        elif self.platform == "curseforge":
            if not _NUMERIC_ID_RE.fullmatch(self.project_id):
                raise ValueError("Invalid CurseForge project_id.")
            if not self.slug or not _CF_SLUG_RE.fullmatch(self.slug):
                raise ValueError("Invalid CurseForge slug.")
            if self.version_id is not None and not _NUMERIC_ID_RE.fullmatch(self.version_id):
                raise ValueError("Invalid CurseForge file version_id.")
        elif self.platform == "ftb":
            if not _NUMERIC_ID_RE.fullmatch(self.project_id):
                raise ValueError("Invalid FTB modpack project_id.")
            if self.version_id is not None and not _NUMERIC_ID_RE.fullmatch(self.version_id):
                raise ValueError("Invalid FTB modpack version_id.")
        else:  # pragma: no cover - guarded by Literal typing
            raise ValueError(f"Unsupported modpack platform: {self.platform}")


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
    use_aikar_flags: bool = False
    jvm_flags_preset: JvmFlagsPreset = "none"
    modpack: ModpackSpec | None = None
    cf_api_key: str | None = None
    extra_env: dict[str, str] = field(default_factory=dict)

    @property
    def effective_jvm_flags_preset(self) -> JvmFlagsPreset:
        """Resolve effective JVM flags preset with backward compatibility for use_aikar_flags."""
        if self.jvm_flags_preset == "none" and self.use_aikar_flags:
            return "aikar"
        return self.jvm_flags_preset

    def __post_init__(self) -> None:
        validate_server_id(self.server_id)
        validate_allowed_image(self.image)
        if self.jvm_flags_preset not in JVM_FLAGS_PRESETS:
            raise ValueError(f"Unsupported jvm_flags_preset: {self.jvm_flags_preset}")
        validate_jvm_preset_for_image(self.effective_jvm_flags_preset, self.image)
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
    oom_killed: bool = False
    finished_at: str | None = None


@dataclass(frozen=True, slots=True)
class ContainerStats:
    """Normalized live CPU and memory statistics for a managed container."""

    cpu_percent: float
    memory_usage_bytes: int
    memory_limit_bytes: int
    memory_percent: float
    online_cpus: int
    recorded_at: datetime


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

    async def get_stats(self, container_id: str) -> ContainerStats:
        """Fetch live CPU and memory usage stats for a managed container."""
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
