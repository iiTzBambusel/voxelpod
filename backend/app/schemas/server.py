"""Pydantic schemas for server lifecycle, port management, and RCON commands."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.base import (
    JvmFlagsPreset,
    ProviderError,
    validate_allowed_image,
    validate_jvm_preset_for_image,
)
from app.schemas.crash import CrashCauseCode
from app.security.paths import validate_server_id

ServerType = Literal["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"]
GamemodeType = Literal["survival", "creative", "adventure", "spectator"]
DifficultyType = Literal["peaceful", "easy", "normal", "hard"]
SortField = Literal["custom", "created_at", "name", "host_port", "runtime_state", "memory_mb"]
SortOrder = Literal["asc", "desc"]


def resolve_create_jvm_flags(
    preset: JvmFlagsPreset | None,
    use_aikar_flags: bool,
    fields_set: set[str],
) -> tuple[JvmFlagsPreset, bool]:
    """Resolve (jvm_flags_preset, use_aikar_flags) for create/import/modpack payloads."""
    if "jvm_flags_preset" in fields_set and preset is not None:
        return preset, preset == "aikar"
    if use_aikar_flags:
        return "aikar", True
    return "none", False


_MC_VERSION_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,31}$")


def _validate_mc_version(value: str) -> str:
    cleaned = value.strip()
    if not _MC_VERSION_RE.fullmatch(cleaned):
        raise ValueError("Invalid Minecraft version format.")
    return cleaned


def _validate_image(value: str) -> str:
    cleaned = value.strip()
    try:
        return validate_allowed_image(cleaned)
    except ProviderError as exc:
        raise ValueError(str(exc)) from exc


def _clean_single_line_text(value: str, field_name: str) -> str:
    if any(ch in value for ch in ("\r", "\n", "\x00")):
        raise ValueError(f"{field_name} must not contain line breaks or control characters.")
    return value.strip()


class InitialGameSettings(BaseModel):
    """Optional Step-2 initial server.properties settings for newly created servers."""

    max_players: int = Field(default=20, ge=1, le=10000)
    gamemode: GamemodeType = "survival"
    difficulty: DifficultyType = "easy"
    pvp: bool = True
    motd: str = Field(default="A Minecraft Server", max_length=256)
    level_seed: str = Field(default="", max_length=128)
    view_distance: int = Field(default=10, ge=3, le=32)

    @field_validator("motd")
    @classmethod
    def _clean_motd(cls, value: str) -> str:
        cleaned = _clean_single_line_text(value, "motd")
        return cleaned or "A Minecraft Server"

    @field_validator("level_seed")
    @classmethod
    def _clean_seed(cls, value: str) -> str:
        return _clean_single_line_text(value, "level_seed")


class ServerCreateRequest(BaseModel):
    """Request payload for creating a new Minecraft server."""

    name: str = Field(min_length=1, max_length=100)
    mc_type: ServerType = "VANILLA"
    mc_version: str = Field(default="LATEST", min_length=1, max_length=32)
    memory_mb: int = Field(default=2048, ge=512, le=65536)
    use_aikar_flags: bool = False
    jvm_flags_preset: JvmFlagsPreset | None = None
    mc_log_retention_days: int = Field(default=30, ge=0, le=3650)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str = Field(default="itzg/minecraft-server:latest", min_length=1, max_length=128)
    accept_eula: Literal[True]
    auto_start: bool = False
    game_settings: InitialGameSettings | None = None

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Server name must not be empty.")
        return cleaned

    @field_validator("mc_version")
    @classmethod
    def _clean_version(cls, value: str) -> str:
        return _validate_mc_version(value)

    @field_validator("image")
    @classmethod
    def _clean_image(cls, value: str) -> str:
        return _validate_image(value)

    @model_validator(mode="after")
    def _validate_jvm_preset(self) -> ServerCreateRequest:
        preset, _ = resolve_create_jvm_flags(
            self.jvm_flags_preset,
            self.use_aikar_flags,
            self.model_fields_set,
        )
        validate_jvm_preset_for_image(preset, self.image)
        return self


class ServerUpdateRequest(BaseModel):
    """Request payload for updating server name or runtime configuration."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    mc_type: ServerType | None = None
    mc_version: str | None = Field(default=None, min_length=1, max_length=32)
    memory_mb: int | None = Field(default=None, ge=512, le=65536)
    use_aikar_flags: bool | None = None
    jvm_flags_preset: JvmFlagsPreset | None = None
    mc_log_retention_days: int | None = Field(default=None, ge=0, le=3650)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str | None = Field(default=None, min_length=1, max_length=128)
    modpack_version_id: str | None = Field(default=None, max_length=128)
    modpack_version_name: str | None = Field(default=None, max_length=128)
    confirm_upgrade: bool = False
    skip_pre_upgrade_backup: bool = False

    @field_validator("name")
    @classmethod
    def _clean_name(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Server name must not be empty.")
        return cleaned

    @field_validator("mc_version")
    @classmethod
    def _clean_version(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_mc_version(value)

    @field_validator("image")
    @classmethod
    def _clean_image(cls, value: str | None) -> str | None:
        if value is None:
            return None
        return _validate_image(value)

    @field_validator("modpack_version_id", "modpack_version_name")
    @classmethod
    def _clean_modpack_field(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @model_validator(mode="after")
    def _require_any_field(self) -> ServerUpdateRequest:
        editable = {
            "name",
            "mc_type",
            "mc_version",
            "memory_mb",
            "use_aikar_flags",
            "jvm_flags_preset",
            "mc_log_retention_days",
            "host_port",
            "image",
            "modpack_version_id",
        }
        if not (self.model_fields_set & editable):
            raise ValueError("At least one field must be provided for update.")
        return self


class ServerOut(BaseModel):
    """Serialized server representation returned by the API."""

    id: str
    name: str
    mc_type: str
    mc_version: str
    detected_mc_version: str | None = None
    modpack_platform: str | None = None
    modpack_project_id: str | None = None
    modpack_slug: str | None = None
    modpack_name: str | None = None
    modpack_version_id: str | None = None
    modpack_version_name: str | None = None
    image: str
    memory_mb: int
    use_aikar_flags: bool = False
    jvm_flags_preset: JvmFlagsPreset = "none"
    pre_upgrade_backup_failed: bool = False
    last_oom_killed: bool = False
    sort_order: int = 0
    mc_log_retention_days: int = 30
    host_port: int
    container_id: str | None
    runtime_state: str
    runtime_health: str | None
    last_exit_code: int | None
    last_error: str | None
    last_crash_cause: CrashCauseCode | None = None
    last_crash_at: datetime | None = None
    crash_count: int = 0
    active_operation: str
    operation_started_at: datetime | None
    eula_accepted_at: datetime
    created_at: datetime
    updated_at: datetime
    motd: str | None = None

    model_config = {"from_attributes": True}


class ServerListResponse(BaseModel):
    """Paginated list of servers with state counts for dashboard filters."""

    items: list[ServerOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    counts_by_state: dict[str, int]


class ServerOrderUpdateRequest(BaseModel):
    """Validated complete list of server IDs defining the custom dashboard order."""

    server_ids: list[str] = Field(min_length=1, max_length=1000)

    @field_validator("server_ids")
    @classmethod
    def _validate_server_ids(cls, value: list[str]) -> list[str]:
        cleaned = [validate_server_id(item) for item in value]
        if len(set(cleaned)) != len(cleaned):
            raise ValueError("Duplicate server IDs are not allowed.")
        return cleaned


class ServerOverviewMetrics(BaseModel):
    """Cached live RAM, player count, and disk usage metrics for dashboard overview."""

    memory_usage_bytes: int = 0
    memory_limit_bytes: int = 0
    memory_percent: float = 0.0
    configured_memory_mb: int
    players_online: int | None = None
    players_max: int | None = None
    online_players: list[str] = Field(default_factory=list)
    disk_usage_bytes: int | None = None


class ServerOverviewMetricsResponse(BaseModel):
    """Map of server_id to overview metrics."""

    items: dict[str, ServerOverviewMetrics]
    recorded_at: datetime


class HostMemorySummary(BaseModel):
    """Host RAM capacity and server allocation summary for overcommit warnings."""

    host_total_memory_mb: int | None
    allocated_running_memory_mb: int
    allocated_total_memory_mb: int
    warning_threshold_percent: int
    confirm_threshold_percent: int
    running_allocated_percent: float | None
    overcommit_warning: bool


class HostResourcesResponse(BaseModel):
    """Live host-wide CPU, RAM, and disk utilization plus Minecraft memory allocation."""

    available: bool
    cpu_percent: float
    cpu_cores: int
    memory_total_mb: int | None
    memory_used_mb: int | None
    memory_available_mb: int | None
    memory_percent: float
    disk_total_bytes: int | None = None
    disk_used_bytes: int | None = None
    disk_free_bytes: int | None = None
    disk_percent: float = 0.0
    allocated_running_memory_mb: int
    allocated_total_memory_mb: int
    warning_threshold_percent: int
    confirm_threshold_percent: int
    running_allocated_percent: float | None
    overcommit_warning: bool
    recorded_at: datetime


class ServerStatsResponse(BaseModel):
    """Per-server live CPU and memory usage from Docker container stats."""

    available: bool
    runtime_state: str
    cpu_percent: float = 0.0
    memory_usage_bytes: int = 0
    memory_limit_bytes: int = 0
    memory_percent: float = 0.0
    configured_memory_mb: int
    online_cpus: int = 1
    recorded_at: datetime | None = None


class ServerConfigResponse(BaseModel):
    """Sanitized server.properties representation without secret keys."""

    exists: bool
    properties: dict[str, str]
    locked_keys: list[str]
    locked_values: dict[str, str]
    hidden_keys: list[str]
    restart_required: bool = False


class ServerConfigUpdateRequest(BaseModel):
    """Validated update payload for server.properties."""

    properties: dict[str, str]
    remove_keys: list[str] = Field(default_factory=list)


class ServerMetaResponse(BaseModel):
    """Server creation defaults and port allocation metadata."""

    port_range: str
    next_available_port: int | None
    supported_types: list[str]
    default_image: str
    mc_bind_address: str
    host_memory: HostMemorySummary
    host_cpu_cores: int = 1
    host_arch: str = "x86_64"
    disk_free_bytes: int | None = None


class VersionCatalogResponse(BaseModel):
    """Cached list of available Minecraft versions for a server type."""

    mc_type: ServerType
    latest: str | None
    versions: list[str]
    source: Literal["live", "cache", "fallback"]


class CommandRequest(BaseModel):
    """Validated RCON command request."""

    command: str = Field(min_length=1, max_length=1024)

    @field_validator("command")
    @classmethod
    def _clean_command(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Command must not be empty.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            raise ValueError("Command must not contain control characters.")
        return cleaned


class CommandResponse(BaseModel):
    """Structured RCON execution response."""

    command: str
    output: str
    executed_at: datetime
