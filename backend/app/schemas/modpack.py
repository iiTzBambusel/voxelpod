"""Pydantic schemas for Modpack Hub search, details, deployment, and CurseForge settings."""

from __future__ import annotations

from datetime import datetime
from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.base import (
    JvmFlagsPreset,
    ModpackPlatform,
    ProviderError,
    validate_allowed_image,
    validate_jvm_preset_for_image,
)
from app.schemas.server import InitialGameSettings, resolve_create_jvm_flags

ModpackSort = Literal["downloads", "updated", "newest", "relevance"]
MemoryRecommendationSource = Literal["platform", "default"]
DEFAULT_MODPACK_MEMORY_MB = 6144


class CurseForgeSettingsStatus(BaseModel):
    """Non-secret status of the encrypted CurseForge API key."""

    configured: bool
    updated_at: datetime | None = None


class CurseForgeKeyUpdateRequest(BaseModel):
    """Request payload for storing or replacing the CurseForge API key."""

    api_key: str = Field(min_length=8, max_length=512)
    verify: bool = True

    @field_validator("api_key")
    @classmethod
    def _clean_api_key(cls, value: str) -> str:
        cleaned = value.strip()
        if len(cleaned) < 8:
            raise ValueError("API key must be at least 8 characters long.")
        if any(ord(ch) < 32 or ord(ch) == 127 for ch in cleaned):
            raise ValueError("API key must not contain control characters.")
        return cleaned


class ModpackSummary(BaseModel):
    """Normalized modpack card returned across Modrinth, CurseForge, and FTB."""

    platform: ModpackPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int = 0
    mc_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)
    updated_at: datetime | None = None


class ModpackSearchResponse(BaseModel):
    """Paginated normalized modpack search response."""

    platform: ModpackPlatform
    items: list[ModpackSummary]
    total: int
    page: int
    page_size: int
    total_pages: int
    curseforge_configured: bool = True
    resolved_mc_versions: list[str] = Field(default_factory=list)
    version_filter_truncated: bool = False


class ModpackVersion(BaseModel):
    """Selectable modpack release/version entry."""

    version_id: str
    version_name: str
    mc_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)
    release_type: Literal["release", "beta", "alpha"] = "release"
    published_at: datetime | None = None
    recommended_java_image: str | None = None
    recommended_memory_mb: int | None = None
    minimum_memory_mb: int | None = None


class ModpackDetailResponse(BaseModel):
    """Detailed modpack metadata with selectable versions and runtime defaults."""

    platform: ModpackPlatform
    project_id: str
    slug: str
    name: str
    summary: str
    author: str | None = None
    icon_url: str | None = None
    website_url: str | None = None
    downloads: int = 0
    mc_versions: list[str] = Field(default_factory=list)
    loaders: list[str] = Field(default_factory=list)
    latest_version: ModpackVersion | None = None
    versions: list[ModpackVersion] = Field(default_factory=list)
    recommended_java_image: str = "itzg/minecraft-server:latest"
    recommended_memory_mb: int = DEFAULT_MODPACK_MEMORY_MB
    minimum_memory_mb: int | None = None
    memory_recommendation_source: MemoryRecommendationSource = "default"


class ModpackDeployRequest(BaseModel):
    """Validated request to deploy a modpack as an isolated Minecraft server container."""

    platform: ModpackPlatform
    project_id: str = Field(min_length=1, max_length=128)
    slug: str | None = Field(default=None, max_length=128)
    modpack_name: str = Field(min_length=1, max_length=160)
    version_id: str | None = Field(default=None, max_length=128)
    version_name: str | None = Field(default=None, max_length=128)
    mc_version: str | None = Field(default=None, max_length=32)
    server_name: str = Field(min_length=1, max_length=100)
    memory_mb: int = Field(default=DEFAULT_MODPACK_MEMORY_MB, ge=512, le=65536)
    use_aikar_flags: bool = False
    jvm_flags_preset: JvmFlagsPreset | None = None
    mc_log_retention_days: int = Field(default=30, ge=0, le=3650)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str = Field(default="itzg/minecraft-server:latest", min_length=1, max_length=128)
    accept_eula: Literal[True]
    auto_start: bool = False
    game_settings: InitialGameSettings | None = None

    @field_validator("project_id", "modpack_name", "server_name")
    @classmethod
    def _clean_required(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Field must not be empty.")
        return cleaned

    @field_validator("slug", "version_id", "version_name", "mc_version")
    @classmethod
    def _clean_optional(cls, value: str | None) -> str | None:
        if value is None:
            return None
        cleaned = value.strip()
        return cleaned or None

    @field_validator("image")
    @classmethod
    def _clean_image(cls, value: str) -> str:
        cleaned = value.strip()
        try:
            return validate_allowed_image(cleaned)
        except ProviderError as exc:
            raise ValueError(str(exc)) from exc

    @model_validator(mode="after")
    def _validate_jvm_preset(self) -> ModpackDeployRequest:
        preset, _ = resolve_create_jvm_flags(
            self.jvm_flags_preset,
            self.use_aikar_flags,
            self.model_fields_set,
        )
        validate_jvm_preset_for_image(preset, self.image)
        return self
