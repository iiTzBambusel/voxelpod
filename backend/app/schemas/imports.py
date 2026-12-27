"""Pydantic v2 schemas for server and world archive imports."""

from __future__ import annotations

from typing import Literal

from pydantic import BaseModel, Field, field_validator, model_validator

from app.providers.base import (
    JvmFlagsPreset,
    ModpackPlatform,
    validate_allowed_image,
    validate_jvm_preset_for_image,
)
from app.schemas.server import ServerType, resolve_create_jvm_flags

ImportKind = Literal["world_only", "full_server"]
WorldLayout = Literal["vanilla_integrated", "paper_split", "single_dimension", "mixed"]
ImportTargetMode = Literal["base", "modpack"]
ImportSuggestionSource = Literal[
    "voxelpod_backup",
    "modpack_manifest",
    "world_and_loader",
    "heuristics",
]
ImportSuggestionConfidence = Literal["high", "medium", "low"]


class ImportSuggestion(BaseModel):
    """Non-binding detected server/modpack configuration suggestion for an import archive."""

    target_mode: ImportTargetMode = "base"
    mc_type: ServerType | None = None
    mc_version: str | None = None
    image: str | None = None
    modpack_platform: ModpackPlatform | None = None
    modpack_project_id: str | None = None
    modpack_slug: str | None = None
    modpack_name: str | None = None
    modpack_version_id: str | None = None
    modpack_version_name: str | None = None
    source: ImportSuggestionSource
    source_label: str
    confidence: ImportSuggestionConfidence = "medium"


class ImportAnalysisResponse(BaseModel):
    """Inspection summary returned after safely extracting an uploaded archive to staging."""

    import_id: str
    filename: str
    import_kind: ImportKind
    world_name: str
    source_world_layout: WorldLayout
    file_count: int
    extracted_bytes: int
    has_server_properties: bool
    mods_count: int
    plugins_count: int
    datapacks_count: int
    has_kubejs: bool
    has_player_lists: bool
    ignored_files: list[str]
    detected_properties: dict[str, str]
    suggested_name: str
    suggestion: ImportSuggestion | None = None
    warnings: list[str]


class ImportFinalizeRequest(BaseModel):
    """Configuration payload to finalize a staged archive into a new VoxelPod server."""

    name: str = Field(min_length=1, max_length=64)
    target_mode: ImportTargetMode = "base"
    mc_type: ServerType = "VANILLA"
    mc_version: str = Field(default="LATEST", min_length=1, max_length=64)
    modpack_platform: ModpackPlatform | None = None
    modpack_project_id: str | None = Field(default=None, max_length=64)
    modpack_slug: str | None = Field(default=None, max_length=128)
    modpack_name: str | None = Field(default=None, max_length=128)
    modpack_version_id: str | None = Field(default=None, max_length=64)
    modpack_version_name: str | None = Field(default=None, max_length=128)
    keep_config_overrides: bool = False
    memory_mb: int = Field(default=2048, ge=512, le=65536)
    use_aikar_flags: bool = False
    jvm_flags_preset: JvmFlagsPreset | None = None
    mc_log_retention_days: int = Field(default=30, ge=0, le=3650)
    host_port: int | None = Field(default=None, ge=1024, le=65535)
    image: str = Field(default="itzg/minecraft-server:latest", min_length=1, max_length=128)
    auto_start: bool = False
    accept_eula: Literal[True]

    @field_validator("name")
    @classmethod
    def _validate_name(cls, value: str) -> str:
        cleaned = value.strip()
        if not cleaned:
            raise ValueError("Server name must not be empty.")
        return cleaned

    @field_validator("image")
    @classmethod
    def _validate_image(cls, value: str) -> str:
        return validate_allowed_image(value.strip())

    @model_validator(mode="after")
    def _validate_target_mode(self) -> ImportFinalizeRequest:
        if self.target_mode == "modpack":
            if not self.modpack_platform or not self.modpack_project_id:
                raise ValueError("Modpack platform and project_id are required in modpack mode.")
            if self.modpack_platform == "curseforge" and not self.modpack_slug:
                raise ValueError("CurseForge modpacks require a valid slug.")
        preset, _ = resolve_create_jvm_flags(
            self.jvm_flags_preset,
            self.use_aikar_flags,
            self.model_fields_set,
        )
        validate_jvm_preset_for_image(preset, self.image)
        return self
