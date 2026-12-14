"""Pydantic schemas for server lifecycle, port management, and RCON commands."""

from __future__ import annotations

import re
from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.base import ProviderError, validate_allowed_image

ServerType = Literal["VANILLA", "PAPER", "FORGE", "NEOFORGE", "FABRIC"]
SortField = Literal["created_at", "name", "host_port", "runtime_state", "memory_mb"]
SortOrder = Literal["asc", "desc"]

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


class ServerCreateRequest(BaseModel):
    """Request payload for creating a new Minecraft server."""

    name: str = Field(min_length=1, max_length=100)
    mc_type: ServerType = "VANILLA"
    mc_version: str = Field(default="LATEST", min_length=1, max_length=32)
    memory_mb: int = Field(default=2048, ge=512, le=65536)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str = Field(default="itzg/minecraft-server:latest", min_length=1, max_length=128)
    accept_eula: Literal[True]
    auto_start: bool = False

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


class ServerUpdateRequest(BaseModel):
    """Request payload for updating server name or runtime configuration."""

    name: str | None = Field(default=None, min_length=1, max_length=100)
    mc_type: ServerType | None = None
    mc_version: str | None = Field(default=None, min_length=1, max_length=32)
    memory_mb: int | None = Field(default=None, ge=512, le=65536)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str | None = Field(default=None, min_length=1, max_length=128)
    modpack_version_id: str | None = Field(default=None, max_length=128)
    modpack_version_name: str | None = Field(default=None, max_length=128)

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
    host_port: int
    container_id: str | None
    runtime_state: str
    runtime_health: str | None
    last_exit_code: int | None
    last_error: str | None
    active_operation: str
    operation_started_at: datetime | None
    eula_accepted_at: datetime
    created_at: datetime
    updated_at: datetime

    model_config = {"from_attributes": True}


class ServerListResponse(BaseModel):
    """Paginated list of servers with state counts for dashboard filters."""

    items: list[ServerOut]
    total: int
    page: int
    page_size: int
    total_pages: int
    counts_by_state: dict[str, int]


class ServerMetaResponse(BaseModel):
    """Server creation defaults and port allocation metadata."""

    port_range: str
    next_available_port: int | None
    supported_types: list[str]
    default_image: str
    mc_bind_address: str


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
